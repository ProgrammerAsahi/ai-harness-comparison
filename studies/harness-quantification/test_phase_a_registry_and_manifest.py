"""MIT. Unit tests for schema_registry.py, published_dataset.py and the frozen adjudication-2-0.11 manifest.

Every change happens in a temporary copy of the study; the repository itself is only read.
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import published_dataset as pd
import schema_registry as sr
import trial_distance as td

HERE = Path(__file__).resolve().parent
MANIFEST = "data/releases/adjudication-2-0.11.json"
ARCHIVE = {"data/codings/": "batches/recode-2/", "data/adjudications/": "batches/adjudication-2/adjudications/",
           "data/schema/fields.json": "batches/recode-2/fields-0.11.json"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in Path(root).rglob("*") if p.is_file()}


def copy_study(root, release=False):
    """Codebooks only, or with `release` also the modules and every input of the manifest."""
    paths = [p for _, pattern in sr.ROLE_GLOBS for p in HERE.glob(pattern)]
    if release:
        m = read(HERE / MANIFEST)
        refs = [m["round_record"], m["coding_card"]]
        for row in m["configs"]:
            refs += [row["config"], row["adjudication"], *row["codings"].values()]
        paths += [HERE / MANIFEST, *(HERE / r["path"] for r in refs), *HERE.glob("*.py")]
    for p in paths:
        dest = root / p.relative_to(HERE)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)


class TempStudy(unittest.TestCase):
    release = False

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        copy_study(self.root, self.release)


class Versions(unittest.TestCase):
    def test_numeric_order(self):
        names = [f"fields-{v}" for v in ("0.5", "0.9", "0.11", "0.12", "0.13", "1.0")]
        self.assertEqual(sorted(reversed(names), key=sr.parse_schema_version), names)
        self.assertEqual(sr.parse_schema_version("fields-0.12"), (0, 12))

    def test_rejects_everything_else(self):
        for bad in (None, 12, 0.12, True, b"fields-0.12", [], {}, "", "fields-", "fields-0", "fields-0.1.2", "fields--1.0",
                    "fields-0.-1", "fields-0.012", "fields-0.12\n", " fields-0.12", "fields-０.12", "config-0.1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sr.parse_schema_version(bad)


class RegistryTest(TempStudy):
    def candidate(self, version="fields-0.12", name="fields-0.12.json"):
        write(self.root / "data/schema" / name, dict(read(HERE / "data/schema/fields.json"), schema_version=version))

    def test_roles_and_indexes(self):
        reg = sr.load_registry(self.root)
        self.assertEqual(reg.active.schema_version, "fields-0.11")
        self.assertEqual([e.schema_version for e in reg.with_role("pilot")], ["fields-0.2", "fields-0.3", "fields-0.4"])
        self.assertEqual([e.schema_version for e in reg.with_role("historical")], [f"fields-0.{n}" for n in range(5, 11)])
        self.assertEqual([e.schema_version for e in reg.with_role("candidate")], ["fields-0.12"])
        self.assertEqual(sr.check_candidate_invariance(reg.active.schema, reg.get("fields-0.12").schema, reg), [])
        self.assertEqual(reg.get("fields-0.2").paths, ("pilot/round1/fields-0.2.json",))
        self.assertIs(reg.by_sha256[reg.active.sha256], reg.active)

    def test_same_number_different_content(self):
        write(self.root / "batches/recode-2/fields-0.11.json", dict(read(HERE / "data/schema/fields.json"), status="x"))
        with self.assertRaisesRegex(ValueError, "fields-0.11.*different content"):
            sr.load_registry(self.root)

    def test_identical_copies_are_merged(self):
        copy_ = self.root / "batches/recode-2/fields-0.11.json"
        copy_.parent.mkdir(parents=True)
        copy_.write_text(json.dumps(read(HERE / "data/schema/fields.json"), sort_keys=True), encoding="utf-8")
        reg = sr.load_registry(self.root)
        self.assertEqual(reg.active.roles, ("active", "historical"))
        self.assertEqual(len(reg.active.paths), 2)

    def test_renamed_archive_keeps_its_inner_version(self):
        folder = self.root / "batches/recode-1"
        (folder / "fields-0.10.json").rename(folder / "fields-old.json")
        reg = sr.load_registry(self.root)
        self.assertEqual(reg.get("fields-0.10").paths, ("batches/recode-1/fields-old.json",))

    def test_candidate_cannot_take_a_pilot_number(self):
        self.candidate("fields-0.2")
        with self.assertRaises(ValueError):
            sr.load_registry(self.root)
        # not even as an exact copy, or where the pilot folder is missing
        shutil.copy2(self.root / "pilot/round1/fields-0.2.json", self.root / "data/schema/fields-0.12.json")
        with self.assertRaisesRegex(ValueError, "taken by a pilot"):
            sr.load_registry(self.root)
        shutil.rmtree(self.root / "pilot")
        with self.assertRaisesRegex(ValueError, "taken by a pilot"):
            sr.load_registry(self.root)

    def test_candidate_is_never_active(self):
        self.candidate()
        reg = sr.load_registry(self.root)
        self.assertEqual(reg.active.schema_version, "fields-0.11")
        self.assertEqual(reg.get("fields-0.12").roles, ("candidate",))
        with self.assertRaisesRegex(ValueError, "not been promoted"):
            sr.admit_round_schema("new_round", "recode-3", "fields-0.12", reg)
        (self.root / "data/schema/fields.json").unlink()
        with self.assertRaisesRegex(ValueError, "active"):
            sr.load_registry(self.root)

    def test_admission(self):
        reg = sr.load_registry(self.root)
        ok = [("new_round", "recode-3", "fields-0.11"), ("published_release", "recode-2", "fields-0.11"),
              ("historical_replay", "pilot-1", "fields-0.2"), ("historical_replay", "pilot-1", "fields-0.3"),
              ("historical_replay", "batch-1", "fields-0.5"), ("historical_replay", "batch-1", "fields-0.11"),
              ("historical_replay", "adjudication-1", "fields-0.10")]
        bad = [("new_round", "recode-3", "fields-0.10"), ("new_round", "recode-3", "fields-0.13"),
               ("new_round", "recode-2", "fields-0.11"), ("new_round", "", "fields-0.11"), ("new_round", "recode-3", None),
               ("published_release", "recode-2", "fields-0.10"), ("published_release", "batch-1", "fields-0.5"),
               ("historical_replay", "batch-1", "fields-0.6"), ("historical_replay", "recode-3", "fields-0.11"),
               ("historical_replay", "adjudication-1", "fields-0.11"), ("other", "recode-3", "fields-0.11")]
        for case in ok:
            with self.subTest(ok=case):
                self.assertIsNone(sr.admit_round_schema(*case, reg))
        for case in bad:
            with self.subTest(bad=case), self.assertRaises(ValueError):
                sr.admit_round_schema(*case, reg)

    def test_history_tables_match_the_files(self):
        files = [p for base in ("batches", "pilot", "data") for p in HERE.glob(f"{base}/**/[A-D][0-9][0-9]__*.json")]
        seen = {}
        for rec in map(read, files):
            if "codebook_version" in rec and not rec.get("synthetic"):
                seen.setdefault(rec["round"], set()).add(rec["codebook_version"])
        for name, versions in sr.HISTORICAL_ROUNDS.items():
            with self.subTest(round=name):
                self.assertEqual(seen[name], set(versions))
        for name in sr.SCOPE_RECORD_ROUNDS:
            self.assertEqual(read(HERE / f"data/rounds/{name}.json")["codebook_version"], sr.SCOPE_RECORD_VERSION)
        records = list(HERE.glob("batches/adjudication-1/adjudications/*.json"))
        self.assertEqual(len(records), sr.ADJUDICATION_COVERAGE["adjudication-1"]["records"])


class Invariance(unittest.TestCase):
    def setUp(self):
        self.active = read(HERE / "data/schema/fields.json")
        self.new = dict(copy.deepcopy(self.active), schema_version="fields-0.12")

    def check(self):
        return sr.check_candidate_invariance(self.active, self.new)

    def test_clean_candidate(self):
        self.new["fields"][0]["definition"]["scope_rule"] += "（补充）"
        self.new["fields"][9]["facets"].append({"id": "edit_contract", "type": "set"})
        self.new["fields"][1]["vocabulary"].reverse()  # ids are compared as a set
        self.assertEqual(self.check(), [])

    def test_every_main_field_is_guarded(self):
        for i, field in enumerate(self.active["fields"]):
            for change in ({"question": "x"}, {"type": "ordinal"}, {"condition": {"field": "F01"}}, {"absent_value": "x"},
                           {"id": "F99"}, {"vocabulary": field["vocabulary"][1:]}):
                with self.subTest(field=field["id"], change=list(change)):
                    self.new["fields"][i] = {**field, **change}
                    self.assertTrue(self.check())
            self.new["fields"][i] = copy.deepcopy(field)
        self.assertEqual(self.check(), [])

    def test_groups_and_budget(self):
        for change in (lambda s: s["groups"].reverse(), lambda s: s["groups"].pop(),
                       lambda s: s["groups"][0]["fields"].reverse(), lambda s: s["groups"][0].update(weight=0.5),
                       lambda s: s["conditional_groups"][0]["gate_cost"].update(candidates=[1])):
            self.new = dict(copy.deepcopy(self.active), schema_version="fields-0.12")
            change(self.new)
            self.assertTrue(self.check())

    def test_version(self):
        for version in ("fields-0.11", "fields-0.9", "fields-0.2", "draft", None):
            self.new["schema_version"] = version
            self.assertTrue(self.check(), version)
        # taken although greater than the (here older) active version
        self.active["schema_version"], self.new["schema_version"] = "fields-0.1", "fields-0.2"
        self.assertIn("taken by a pilot", " ".join(self.check()))

    def test_malformed_input_is_reported(self):
        for bad in (None, [], {}, {"schema_version": "fields-0.12", "groups": None, "fields": [1]}):
            self.assertTrue(sr.check_candidate_invariance(self.active, bad))


class FrozenManifest(unittest.TestCase):
    maxDiff = None

    def test_file_is_exactly_what_the_generator_builds(self):
        before = snapshot(HERE / "data")
        want = pd.manifest_text(pd.build_release_manifest(HERE))
        self.assertEqual((HERE / MANIFEST).read_text(encoding="utf-8"), want)
        self.assertEqual(snapshot(HERE / "data"), before)

    def test_loads_in_place(self):
        result = pd.load_published_release(HERE / MANIFEST)
        self.assertEqual(result["manifest"]["counts"], {"configs": 52, "codings": 104, "adjudications": 52})
        self.assertEqual(len(result["merged_records"]), 52)
        statuses = set()
        for cid, rec in result["merged_records"].items():
            for fid, e in rec["fields"].items():
                projected = result["distance_projection"][cid]["fields"][fid]
                self.assertEqual(projected, {"status": e["status"], "value": e["value"]})
                statuses.add(projected["status"])
                if e["source"] == "neither":
                    self.assertIsNone(e["confidence"])
                elif e["source"] != "agreed":
                    self.assertEqual(e["confidence"], e["coders"][e["source"]]["confidence"])
        self.assertLessEqual({"known", "known_absent", "unknown"}, statuses)

    def test_projection_reproduces_trial_distance(self):
        result = pd.load_published_release(HERE / MANIFEST)
        proj, merged = result["distance_projection"], result["merged_records"]
        a, b = list(proj)[:2]
        fields = {c: td.adjudicated(merged[c]["fields"], None) for c in (a, b)}
        self.assertEqual(td.distance(proj[a]["fields"], proj[b]["fields"], result["schema"]),
                         td.distance(fields[a], fields[b], result["schema"]))
        proj[a]["fields"]["F03"]["value"] = "changed"  # the views share nothing
        self.assertNotEqual(merged[a]["fields"]["F03"]["value"], "changed")

    def test_cli_passes_in_place(self):
        r = subprocess.run([sys.executable, str(HERE / "published_dataset.py"), "--check-manifest"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class ReleaseCopy(TempStudy):
    release = True

    def load(self, **kw):
        return pd.load_published_release(self.root / MANIFEST, **kw)

    def edit(self, rel, change):
        obj = read(self.root / rel)
        change(obj)
        write(self.root / rel, obj)

    def test_cli_writes_nothing(self):
        before = snapshot(self.root)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        r = subprocess.run([sys.executable, str(self.root / "published_dataset.py"), "--check-manifest"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(snapshot(self.root), before)  # not even bytecode

    def test_missing_files(self):
        row = read(self.root / MANIFEST)["configs"][3]
        for ref in (row["codings"]["gemini"], row["adjudication"]):
            path = self.root / ref["path"]
            data = path.read_bytes()
            path.unlink()
            for verify in (True, False):
                with self.assertRaisesRegex(ValueError, ref["path"]):
                    self.load(verify_hashes=verify)
            path.write_bytes(data)
        self.load()

    def test_single_byte(self):
        path = self.root / read(self.root / MANIFEST)["configs"][0]["codings"]["gpt"]["path"]
        path.write_bytes(path.read_bytes()[:-1] + b" ")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.load()
        self.load(verify_hashes=False)
        r = subprocess.run([sys.executable, str(self.root / "published_dataset.py"), "--check-manifest"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn(path.stem, r.stderr)

    def test_mixed_versions(self):
        row = read(self.root / MANIFEST)["configs"][0]
        for rel, key, value in ((row["codings"]["gpt"]["path"], "codebook_version", "fields-0.10"),
                                (row["adjudication"]["path"], "codebook_version", "fields-0.10"),
                                (row["config"]["path"], "schema_version", "config-0.2"),
                                ("data/schema/fields.json", "schema_version", "fields-0.12")):
            data = (self.root / rel).read_bytes()
            self.edit(rel, lambda rec: rec.update({key: value}))
            with self.subTest(file=rel), self.assertRaisesRegex(ValueError, value):
                self.load(verify_hashes=False)
            (self.root / rel).write_bytes(data)

    def test_bad_manifests(self):
        good = (self.root / MANIFEST).read_bytes()
        cases = {
            "duplicate short_code": lambda m: m["configs"][1].update(short_code=m["configs"][0]["short_code"]),
            "duplicate config_id": lambda m: m["configs"].__setitem__(1, m["configs"][0]),
            "counts": lambda m: m["configs"].pop(),
            "inside the study": lambda m: m["schema"].update(path="../fields.json"),
            "coders": lambda m: m["coders"].reverse(),
        }
        for message, change in cases.items():
            self.edit(MANIFEST, change)
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.load()
            (self.root / MANIFEST).write_bytes(good)

    def test_later_rename_keeps_the_frozen_name(self):
        row = read(self.root / MANIFEST)["configs"][0]
        self.edit(row["config"]["path"], lambda rec: rec.update(product="Renamed"))
        rec = self.load(verify_hashes=False)["merged_records"][row["config_id"]]
        self.assertEqual(rec["product_name"], row["product_name"])

    def test_generator_never_replaces_a_frozen_manifest(self):
        self.assertEqual(pd.write_release_manifest(self.root), self.root / MANIFEST)
        self.edit(MANIFEST, lambda m: m.update(release_id="other"))
        with self.assertRaisesRegex(ValueError, "not overwritten"):
            pd.write_release_manifest(self.root)

    def test_archive_layout(self):
        want = self.load()
        for old, new in ARCHIVE.items():
            (self.root / new).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(self.root / old, self.root / new)
        for folder in ("codings", "adjudications"):
            (self.root / "data" / folder).mkdir()
        with self.assertRaises(ValueError):
            self.load()
        before = snapshot(self.root)
        got = self.load(path_overrides=ARCHIVE)
        self.assertEqual(snapshot(self.root), before)
        for view in ("merged_records", "distance_projection"):
            self.assertEqual(list(got[view]), list(want[view]))
            self.assertEqual(len(got[view]), 52)
            for cid in want[view]:
                with self.subTest(view=view, config=cid):
                    self.assertEqual(got[view][cid], want[view][cid])

    def test_overrides_match_whole_segments_and_the_longest_prefix(self):
        o = {"data/cod": "x", "data/codings/": "a/", "data/codings/gpt": "b"}
        self.assertEqual(pd._relocate("data/codings/gpt/A.json", o), "b/A.json")
        self.assertEqual(pd._relocate("data/codings/gemini/A.json", o), "a/gemini/A.json")
        with self.assertRaises(ValueError):
            self.load(path_overrides={"data/codings/": "../elsewhere/"})


if __name__ == "__main__":
    unittest.main()
