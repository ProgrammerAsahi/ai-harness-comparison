"""Phase A isolated rehearsal tests for fields-0.12 archival, rollback, and write guards.

All tests operate strictly inside tempfile.TemporaryDirectory with zero writes to the live repository.
"""
import contextlib
import copy
import importlib.util
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

STUDY = Path(__file__).resolve().parent
REPO = STUDY.parents[1]
if str(STUDY) not in sys.path:
    sys.path.insert(0, str(STUDY))
if str(REPO / "research") not in sys.path:
    sys.path.insert(0, str(REPO / "research"))

import build_quantification_explorer as bqe  # noqa: E402
import published_dataset as pd_mod  # noqa: E402
import trial_distance as td  # noqa: E402
import validate_data as vd  # noqa: E402

_PARTS_SPEC = importlib.util.spec_from_file_location("pilot_parts_phase_a_rehearsal", STUDY / "pilot/parts.py")
parts = importlib.util.module_from_spec(_PARTS_SPEC)
_PARTS_SPEC.loader.exec_module(parts)


def _snapshot_dir(folder: Path) -> dict[str, bytes]:
    out = {}
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            out[p.relative_to(folder).as_posix()] = p.read_bytes()
    return out


def _make_archived_study_copy(tmp_root: Path) -> Path:
    """Copy the live study data into tmp_root and simulate Phase B archival layout."""
    dst = tmp_root / "study"
    shutil.copytree(STUDY / "data", dst / "data")
    shutil.copytree(STUDY / "batches", dst / "batches")
    shutil.copytree(STUDY / "pilot", dst / "pilot")

    # Move recode-2 codings -> batches/recode-2/{gpt,gemini}/ and copy fields-0.11.json alongside
    recode2_dir = dst / "batches" / "recode-2"
    recode2_dir.mkdir(parents=True, exist_ok=True)
    for coder in ("gpt", "gemini"):
        src_coder = dst / "data" / "codings" / coder
        shutil.move(str(src_coder), str(recode2_dir / coder))
        src_coder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dst / "data" / "schema" / "fields.json", recode2_dir / "fields-0.11.json")

    # Move adjudication-2 -> batches/adjudication-2/adjudications/
    adj2_dir = dst / "batches" / "adjudication-2" / "adjudications"
    adj2_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(dst / "data" / "adjudications"), str(adj2_dir))
    (dst / "data" / "adjudications").mkdir(parents=True, exist_ok=True)
    return dst


class PhaseBArchivalRehearsalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp_root = Path(cls._tmp.name)
        cls.archived_study = _make_archived_study_copy(cls.tmp_root)
        cls.schema_011 = json.loads((STUDY / "data" / "schema" / "fields.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_trial_distance_matches_live_on_archived_adjudication_1_and_2(self):
        for adj_name in ("adjudication-1", "adjudication-2"):
            with self.subTest(adjudication=adj_name):
                live = td.compute(root=STUDY, adjudication=adj_name)
                arch = td.compute(root=self.archived_study, adjudication=adj_name)
                self.assertEqual(live["ids"], arch["ids"])
                self.assertEqual(len(arch["ids"]), 52)
                self.assertIn("adjudicated", arch["variants"])
                self.assertEqual(len(arch["pairs"]), 1326)
                for lp, ap in zip(live["pairs"], arch["pairs"]):
                    self.assertEqual((lp["a"], lp["b"], lp["kind"]), (ap["a"], ap["b"], ap["kind"]))
                    for gate_cost in td.GATE_COSTS:
                        lv = lp["adjudicated", gate_cost]
                        av = ap["adjudicated", gate_cost]
                        self.assertAlmostEqual(lv["d_obs"], av["d_obs"], delta=1e-12)
                        self.assertAlmostEqual(lv["coverage"], av["coverage"], delta=1e-12)
                        self.assertAlmostEqual(lv["bounds"][0], av["bounds"][0], delta=1e-12)
                        self.assertAlmostEqual(lv["bounds"][1], av["bounds"][1], delta=1e-12)
                        self.assertEqual(lv["groups"], av["groups"])

    def test_published_release_loader_matches_live_under_archived_overrides(self):
        manifest_path = STUDY / "data" / "releases" / "adjudication-2-0.11.json"
        live_rel = pd_mod.load_published_release(manifest_path, root_dir=STUDY)
        arch_rel = pd_mod.load_published_release(
            self.archived_study / "data" / "releases" / "adjudication-2-0.11.json",
            root_dir=self.archived_study,
            path_overrides={
                "data/codings/": "batches/recode-2/",
                "data/adjudications/": "batches/adjudication-2/adjudications/",
                "data/schema/fields.json": "batches/recode-2/fields-0.11.json",
            },
        )
        self.assertEqual(live_rel["merged_records"], arch_rel["merged_records"])
        self.assertEqual(live_rel["distance_projection"], arch_rel["distance_projection"])

    def test_explorer_build_from_archived_layout_matches_live_core_and_evidence(self):
        out_dir = self.tmp_root / "explorer-arch-out"
        manifest = bqe.write_explorer_bundle(
            output_dir=out_dir,
            schema_path=self.archived_study / "batches" / "recode-2" / "fields-0.11.json",
            configs_dir=self.archived_study / "data" / "configs",
            codings_dir=self.archived_study / "batches" / "recode-2",
            adjudications_dir=self.archived_study / "batches" / "adjudication-2" / "adjudications",
        )
        live_manifest = json.loads((STUDY / "explorer-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["meta"], live_manifest["meta"])
        self.assertEqual(manifest["core_sha256"], live_manifest["core_sha256"])
        self.assertEqual(manifest["html_sha256"], live_manifest["html_sha256"])
        self.assertEqual(manifest["evidence_manifest"], live_manifest["evidence_manifest"])

    def test_phase_b_manifest_regeneration_and_default_explorer_rebuild_under_012_active_schema(self):
        # Simulate Phase B: active fields.json promoted to fields-0.12 while data/codings and
        # data/adjudications are empty and 0.11 data lives under batches/.
        with tempfile.TemporaryDirectory() as d:
            arch = _make_archived_study_copy(Path(d))
            shutil.copy2(arch / "data" / "schema" / "fields-0.12.json", arch / "data" / "schema" / "fields.json")
            overrides = {
                "data/schema/fields.json": "batches/recode-2/fields-0.11.json",
                "data/codings/": "batches/recode-2/",
                "data/adjudications/": "batches/adjudication-2/adjudications/",
            }
            live_manifest = json.loads((STUDY / "explorer-manifest.json").read_text(encoding="utf-8"))

            # 1. Regenerating the 0.11 release manifest from archived paths succeeds & verifies hashes
            with self.assertRaisesRegex(ValueError, "path_overrides"):
                pd_mod.build_release_manifest(
                    root_dir=arch, path_overrides={**overrides, "unused/key": "../escape"}
                )
            rebuilt = pd_mod.build_release_manifest(root_dir=arch, path_overrides=overrides)
            self.assertEqual(rebuilt["schema"]["path"], "batches/recode-2/fields-0.11.json")
            self.assertEqual(rebuilt["schema_version"], "fields-0.11")
            self.assertEqual(len(rebuilt["configs"]), 52)
            self.assertTrue(rebuilt["configs"][0]["codings"]["gpt"]["path"].startswith("batches/recode-2/gpt/"))
            self.assertTrue(
                rebuilt["configs"][0]["adjudication"]["path"].startswith("batches/adjudication-2/adjudications/")
            )

            # 2. Explorer rebuild via original manifest + path_overrides matches live bundle byte-for-byte
            out1 = Path(d) / "explorer-override-out"
            m1 = bqe.write_explorer_bundle(
                output_dir=out1,
                manifest_path=arch / "data" / "releases" / "adjudication-2-0.11.json",
                root_dir=arch,
                path_overrides=overrides,
            )
            self.assertEqual(m1["core_sha256"], live_manifest["core_sha256"])
            self.assertEqual(m1["html_sha256"], live_manifest["html_sha256"])
            self.assertEqual(m1["evidence_manifest"], live_manifest["evidence_manifest"])

            # 3. With archived-path manifest stored in data/releases/, default root_dir rebuild
            # (no explicit schema/dirs/overrides) ignores active 0.12 schema & empty codings/
            (arch / "data" / "releases" / "adjudication-2-0.11.json").write_text(
                pd_mod.manifest_text(rebuilt), encoding="utf-8"
            )
            out2 = Path(d) / "explorer-default-out"
            m2 = bqe.write_explorer_bundle(output_dir=out2, root_dir=arch)
            self.assertEqual(m2["core_sha256"], live_manifest["core_sha256"])
            self.assertEqual(m2["html_sha256"], live_manifest["html_sha256"])
            self.assertEqual(m2["evidence_manifest"], live_manifest["evidence_manifest"])


class ExplorerAtomicAndFailureGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out_dir = self.root / "out"
        self.out_dir.mkdir()
        (self.out_dir / "explorer-data").mkdir()
        (self.out_dir / "explorer.html").write_text("OLD_HTML", encoding="utf-8")
        (self.out_dir / "explorer-core.js").write_text("OLD_CORE", encoding="utf-8")
        (self.out_dir / "explorer-manifest.json").write_text('{"old":true}\n', encoding="utf-8")
        (self.out_dir / "explorer-data" / "a01.js").write_text("OLD_EV_A01", encoding="utf-8")
        self.before = _snapshot_dir(self.out_dir)

    def test_empty_configs_refused_without_touching_existing_output(self):
        empty_cfg = self.root / "empty-configs"
        empty_cfg.mkdir()
        with self.assertRaisesRegex(RuntimeError, "0 configs"):
            bqe.write_explorer_bundle(
                output_dir=self.out_dir,
                configs_dir=empty_cfg,
                codings_dir=STUDY / "data" / "codings",
                adjudications_dir=STUDY / "data" / "adjudications",
            )
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

    def test_partial_or_missing_coder_refused_without_touching_existing_output(self):
        cod_dir = self.root / "partial-codings"
        shutil.copytree(STUDY / "data" / "codings" / "gpt", cod_dir / "gpt")
        (cod_dir / "gemini").mkdir(parents=True)
        with self.assertRaisesRegex(RuntimeError, "Missing coding or adjudication"):
            bqe.write_explorer_bundle(
                output_dir=self.out_dir,
                configs_dir=STUDY / "data" / "configs",
                codings_dir=cod_dir,
                adjudications_dir=STUDY / "data" / "adjudications",
            )
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

    def test_missing_one_of_52_adjudications_refused_without_touching_output(self):
        adj_dir = self.root / "missing-one-adj"
        shutil.copytree(STUDY / "data" / "adjudications", adj_dir)
        next(sorted(adj_dir.glob("*.json")).__iter__()).unlink()
        with self.assertRaisesRegex(RuntimeError, "Missing coding or adjudication"):
            bqe.write_explorer_bundle(
                output_dir=self.out_dir,
                configs_dir=STUDY / "data" / "configs",
                codings_dir=STUDY / "data" / "codings",
                adjudications_dir=adj_dir,
            )
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

    def test_duplicate_short_code_refused_before_writing(self):
        cfg_dir = self.root / "dup-configs"
        cfg_dir.mkdir()
        src = STUDY / "data" / "configs" / "A01__claude-code__cli-default.json"
        shutil.copy2(src, cfg_dir / "A01__claude-code__cli-default.json")
        shutil.copy2(src, cfg_dir / "A01__claude-code__alt-entry.json")
        with self.assertRaisesRegex(RuntimeError, "Duplicate short code 'A01'"):
            bqe.write_explorer_bundle(
                output_dir=self.out_dir,
                configs_dir=cfg_dir,
                codings_dir=STUDY / "data" / "codings",
                adjudications_dir=STUDY / "data" / "adjudications",
            )
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

    def test_mid_stage_failure_rolls_back_and_leaves_existing_output_intact(self):
        def boom(_stage_dir: Path):
            raise OSError("simulated disk error during staging")

        with self.assertRaisesRegex(OSError, "simulated disk error"):
            bqe.write_explorer_bundle(output_dir=self.out_dir, stage_hook=boom)
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

    def test_mid_swap_failure_restores_all_backed_up_files_and_directory(self):
        real_replace = bqe.os.replace
        # Case 1: fail right when placing new explorer-data (after old explorer-data moved to backup)
        def fail_on_ev_place(src, dst):
            if ".explorer-stage-" in str(src) and Path(dst) == self.out_dir / "explorer-data":
                raise OSError("simulated swap failure on explorer-data")
            return real_replace(src, dst)

        with patch.object(bqe.os, "replace", side_effect=fail_on_ev_place):
            with self.assertRaisesRegex(OSError, "simulated swap failure on explorer-data"):
                bqe.write_explorer_bundle(output_dir=self.out_dir)
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)

        # Case 2: fail mid-way through top-level file swap (after explorer-data and explorer-core.js already replaced)
        def fail_on_html_place(src, dst):
            if ".explorer-stage-" in str(src) and Path(dst) == self.out_dir / "explorer.html":
                raise OSError("simulated swap failure on explorer.html")
            return real_replace(src, dst)

        with patch.object(bqe.os, "replace", side_effect=fail_on_html_place):
            with self.assertRaisesRegex(OSError, "simulated swap failure on explorer.html"):
                bqe.write_explorer_bundle(output_dir=self.out_dir)
        self.assertEqual(_snapshot_dir(self.out_dir), self.before)


class PartsWriteGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = "Z90__synthetic-a__local-default"
        self.coder = "coder-a"
        self.context = vd.Context(bench_dir=self.root / "bench")
        fixtures = vd.FIXTURES
        self.fields = json.loads((fixtures / "codings" / self.coder / f"{self.config}.json").read_text())["fields"]
        self.ids = {g: [f["id"] for f in parts.group_fields(self.context, g)] for g in parts.SPLIT}
        self.data = self.root / "data"
        (self.data / "configs").mkdir(parents=True)
        (self.data / "codings" / self.coder).mkdir(parents=True)
        (self.data / "configs" / f"{self.config}.json").write_bytes(
            (fixtures / "configs" / f"{self.config}.json").read_bytes()
        )
        self.parts_dir = self.root / "parts"
        for target, name, value in (
            (parts, "PARTS", self.parts_dir),
            (parts, "REPO", self.root),
            (parts.vd, "DATA", self.data),
            (parts.vd, "Context", lambda *a, **kw: vd.Context(*a, **kw) if a or kw else self.context),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        for g in parts.SPLIT:
            self._write_part(g)

    def _write_part(self, group, **extra):
        rec = {
            "coder": self.coder,
            "config_id": self.config,
            "groups": group,
            "fields": {fid: copy.deepcopy(self.fields[fid]) for fid in self.ids[group]},
        }
        rec.update(extra)
        p = self.parts_dir / self.coder / self.config / f"{group}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rec), encoding="utf-8")
        return p

    def test_refuses_frozen_round_target_and_frozen_existing_file(self):
        out_file = self.data / "codings" / self.coder / f"{self.config}.json"
        sentinel = json.dumps({"round": "recode-2", "sentinel": True})
        out_file.write_text(sentinel, encoding="utf-8")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc1 = parts.merge(self.coder, self.config, "m", "v13", round_name="recode-2")
        self.assertEqual(rc1, 1)
        self.assertIn("frozen round", buf.getvalue())
        self.assertEqual(out_file.read_text(encoding="utf-8"), sentinel)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = parts.merge(self.coder, self.config, "m", "v13", round_name="recode-3")
        self.assertEqual(rc2, 1)
        self.assertIn("overwrite existing frozen round", buf2.getvalue())
        self.assertEqual(out_file.read_text(encoding="utf-8"), sentinel)

    def test_refuses_mismatched_round_schema_or_prompt_across_parts(self):
        new_out = self.root / "new-round-out"
        self._write_part("ABC", round="recode-3", schema_version="fields-0.11", prompt_version="v13")
        self._write_part("DEF", round="recode-2", schema_version="fields-0.11", prompt_version="v13")
        self._write_part("GHI", round="recode-3", schema_version="fields-0.12", prompt_version="v12")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = parts.merge(
                self.coder, self.config, "m", "v13", round_name="recode-3", output_dir=new_out
            )
        self.assertEqual(rc, 1)
        self.assertFalse((new_out / self.coder / f"{self.config}.json").exists())

    def test_succeeds_in_isolated_new_round_dir_and_dry_writes_nothing(self):
        new_out = self.root / "new-round-out"
        for g in parts.SPLIT:
            self._write_part(g, round="recode-3", schema_version="fields-0.11", prompt_version="v13")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_dry = parts.merge(
                self.coder, self.config, "m", "v13", dry=True, round_name="recode-3", output_dir=new_out
            )
        self.assertEqual(rc_dry, 0)
        self.assertFalse(new_out.exists())

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc_real = parts.merge(
                self.coder, self.config, "m", "v13", round_name="recode-3", output_dir=new_out
            )
        self.assertEqual(rc_real, 0)
        written = json.loads((new_out / self.coder / f"{self.config}.json").read_text(encoding="utf-8"))
        self.assertEqual(written["round"], "recode-3")
        self.assertEqual(written["fields"], self.fields)


if __name__ == "__main__":
    unittest.main()
