"""MIT. Acceptance tests: trial_distance.py --adjudication <round> recomputes an earlier adjudication round.

The scripts are copied into temporary trees (trial_distance.py reads the folder it sits in), so the
synthetic cases never touch the real data. The real-data cases rebuild the tree as it stood before
recode-2 (the same files without data/codings and the recode-2 round record) and require
--adjudication adjudication-1 on the real tree, and on a copy where adjudication-1 has been archived
to batches/adjudication-1/adjudications, to print the same distance and ranking statistics.
"""
import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = json.loads((HERE / "data" / "schema" / "fields.json").read_text(encoding="utf-8"))
OPEN = ("A08__x__cli", "A09__x__cli", "A11__x__cli", "A17__x__cli")
CLOSED = ("B01__x__app", "D03__x__cli", "D04__x__cli", "D05__x__cli")
RECODED = ("A09__x__cli", "B01__x__app", "D04__x__cli", "A17__x__cli")
ROUND_CODERS = {"batch-1": ("opus", "gpt"), "recode-1": ("opus", "gpt"), "recode-2": ("gpt", "gemini")}


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def copy_scripts(root):
    for p in HERE.glob("*.py"):
        if not p.name.startswith("test_"):
            shutil.copy2(p, root / p.name)


def run(root, *args):
    return subprocess.run([sys.executable, str(root / "trial_distance.py"), *args], cwd=root,
                          capture_output=True, text=True, timeout=600)


def tail_from_configs(text):
    """Lines from the 'configs N (closed M), pairs K' line on: the distance and ranking statistics."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("configs "))
    return lines[start:]


def is_subsequence(want, got):
    it = iter(got)
    return all(any(line == g for g in it) for line in want)


def missing_lines(want, got):
    have = set(got)
    return [line for line in want if line not in have][:10]


def fields_for(rng):
    out = {}
    for f in SCHEMA["fields"]:
        ids = [v["id"] for v in f["vocabulary"]]
        if f["type"] == "nominal":
            out[f["id"]] = {"status": "known", "value": rng.choice(ids), "facets": {}}
        else:
            out[f["id"]] = {"status": "known", "value": sorted(rng.sample(ids, rng.randint(1, min(3, len(ids))))),
                            "facets": {}}
    out["F25"] = {"status": "known", "value": "absent", "facets": {}}
    for fid in ("F26", "F27", "F28"):
        out[fid] = {"status": "not_applicable", "value": None, "facets": {}}
    return out


def coding_pair(cid, rnd):
    """Two codings of one config in one round; the second coder differs on a few fields."""
    rng = random.Random(f"{cid}/{rnd}")
    a = fields_for(rng)
    free = [f["id"] for f in SCHEMA["fields"] if f["id"] not in ("F25", "F26", "F27", "F28")]
    for fid in rng.sample(free, rng.randint(1, 4)):
        a[fid] = {"status": "unknown", "value": None, "unknown_reason": "closed_source", "facets": {}}
    b = json.loads(json.dumps(a))
    for i, fid in enumerate(rng.sample(free, rng.randint(2, 6))):
        if i % 3 == 2:
            b[fid] = {"status": "unknown", "value": None, "unknown_reason": "not_found", "facets": {}}
        else:
            other = next((o for o in (fields_for(rng)[fid] for _ in range(20)) if o["value"] != a[fid]["value"]), None)
            b[fid] = other or {"status": "unknown", "value": None, "unknown_reason": "not_found", "facets": {}}
    c1, c2 = ROUND_CODERS[rnd]
    meta = {"round": rnd, "codebook_version": SCHEMA["schema_version"]}
    return {c1: {**meta, "config_id": cid, "coder": c1, "fields": a},
            c2: {**meta, "config_id": cid, "coder": c2, "fields": b}}


def adjudication_record(cid, pair, rnd, adj_round):
    """Fields where the pair differs; the choice alternates between the two coders."""
    c1, c2 = list(pair)
    fields = {}
    for i, fid in enumerate(sorted(pair[c1]["fields"])):
        x, y = pair[c1]["fields"][fid], pair[c2]["fields"][fid]
        if x["status"] == y["status"] and x.get("value") == y.get("value"):
            continue
        pick = (c1, c2)[i % 2]
        e = pair[pick]["fields"][fid]
        fields[fid] = {"choice": pick, "status": e["status"], "value": e.get("value"),
                       "unknown_reason": e.get("unknown_reason"), "settled_by": "lead", "picks": {},
                       "rationale": "合成记录。", "evidence": ""}
    return {"schema_version": "adjudication-0.1" if adj_round == "adjudication-1" else "adjudication-0.2",
            "synthetic": False, "round": adj_round, "config_id": cid, "codebook_version": SCHEMA["schema_version"],
            "codings": {c: rnd for c in pair}, "adjudicated_at": "2026-12-01",
            "readers": {"r1": "Model A 1.0"}, "fields": fields}


def build_synthetic(root, with_recode_2, adj1_place, with_adj2):
    """batch-1 for all eight configs, recode-1 for four of them; recode-2 (gpt/gemini) in data/codings."""
    copy_scripts(root)
    write(root / "data" / "schema" / "fields.json", SCHEMA)
    for rnd, coders in ROUND_CODERS.items():
        if rnd != "recode-2" or with_recode_2:
            write(root / "data" / "rounds" / f"{rnd}.json", {"round": rnd, "coders": [{"id": c} for c in coders]})
    for cid in OPEN + CLOSED:
        ev = [{"evidence_kind": "source_path"}] if cid in OPEN else [{"evidence_kind": "doc_url"}]
        write(root / "data" / "configs" / f"{cid}.json", {"product": cid.split("__")[0] + " product", "evidence": ev})
    (root / "data" / "adjudications").mkdir(parents=True, exist_ok=True)
    adj1_dir = {"data": root / "data" / "adjudications",
                "archive": root / "batches" / "adjudication-1" / "adjudications"}[adj1_place]
    for cid in OPEN + CLOSED:
        rnd = "recode-1" if cid in RECODED else "batch-1"
        for r in ("batch-1", "recode-1") if rnd == "recode-1" else ("batch-1",):
            for c, rec in coding_pair(cid, r).items():
                write(root / "batches" / r / c / f"{cid}.json", rec)
        write(adj1_dir / f"{cid}.json", adjudication_record(cid, coding_pair(cid, rnd), rnd, "adjudication-1"))
        if with_recode_2:
            new = coding_pair(cid, "recode-2")
            for c, rec in new.items():
                write(root / "data" / "codings" / c / f"{cid}.json", rec)
            if with_adj2:
                write(root / "data" / "adjudications" / f"{cid}.json",
                      adjudication_record(cid, new, "recode-2", "adjudication-2"))


class SyntheticRecompute(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.roots = {}
        for name, kw in {"legacy": dict(with_recode_2=False, adj1_place="data", with_adj2=False),
                         "between": dict(with_recode_2=True, adj1_place="data", with_adj2=False),
                         "future": dict(with_recode_2=True, adj1_place="archive", with_adj2=True),
                         "archived_only": dict(with_recode_2=True, adj1_place="archive", with_adj2=False)}.items():
            cls.roots[name] = base / name
            cls.roots[name].mkdir()
            build_synthetic(cls.roots[name], **kw)
        legacy = run(cls.roots["legacy"])
        assert legacy.returncode == 0, legacy.stderr
        cls.legacy = legacy.stdout

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_legacy_fixture_has_adjudicated_variant(self):
        self.assertIn("## adjudicated coding", self.legacy)
        self.assertIn("Spearman all: adjudicated~opus", self.legacy)

    def test_default_run_unchanged_once_adjudication_2_lands(self):
        r = run(self.roots["future"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("codings used by round: recode-2 8", r.stdout)
        self.assertIn("Spearman all: adjudicated~gpt", r.stdout)
        self.assertIn("~gemini", r.stdout)

    def test_default_run_without_matching_adjudication_has_no_adjudicated_variant(self):
        r = run(self.roots["between"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("## adjudicated coding", r.stdout)

    def check_reproduces_legacy(self, name):
        r = run(self.roots[name], "--adjudication", "adjudication-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        want, got = tail_from_configs(self.legacy), tail_from_configs(r.stdout)
        self.assertTrue(is_subsequence(want, got), missing_lines(want, got))
        used = next(line for line in got if line.startswith("codings used by round:"))
        self.assertNotIn("recode-2", used)
        self.assertIn("## adjudicated coding", r.stdout)
        self.assertNotIn("~gemini", "\n".join(got))

    def test_adjudication_1_from_data_adjudications_with_recode_2_present(self):
        self.check_reproduces_legacy("between")

    def test_adjudication_1_from_archive_with_adjudication_2_present(self):
        self.check_reproduces_legacy("future")

    def test_adjudication_1_from_archive_with_empty_data_adjudications(self):
        self.check_reproduces_legacy("archived_only")

    def test_adjudication_2_selects_recode_2(self):
        r = run(self.roots["future"], "--adjudication", "adjudication-2")
        self.assertEqual(r.returncode, 0, r.stderr)
        default = run(self.roots["future"])
        want, got = tail_from_configs(default.stdout), tail_from_configs(r.stdout)
        self.assertTrue(is_subsequence(want, got), missing_lines(want, got))


class RealRecompute(unittest.TestCase):
    """adjudication-1 on the real data, against the tree as it stood before recode-2 landed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        legacy, future = base / "legacy", base / "future"
        skip_codings = shutil.ignore_patterns("codings", "recode-2.json")
        for root, ignore in ((legacy, skip_codings), (future, None)):
            root.mkdir()
            copy_scripts(root)
            shutil.copytree(HERE / "data", root / "data", ignore=ignore)
            shutil.copytree(HERE / "batches", root / "batches")
        # Reconstruct pre-recode-2 / pre-adjudication-2 layout in legacy if adjudication-1 is already archived.
        legacy_arch = legacy / "batches" / "adjudication-1" / "adjudications"
        if legacy_arch.is_dir():
            legacy_adj = legacy / "data" / "adjudications"
            for p in sorted(legacy_adj.glob("*.json")):
                p.unlink()
            for p in sorted(legacy_arch.glob("*.json")):
                p.rename(legacy_adj / p.name)
        archive = future / "batches" / "adjudication-1" / "adjudications"
        archive.mkdir(parents=True, exist_ok=True)
        for p in sorted((future / "data" / "adjudications").glob("*.json")):
            if json.loads(p.read_text(encoding="utf-8")).get("round") == "adjudication-1":
                p.rename(archive / p.name)
        r = run(legacy)
        assert r.returncode == 0, r.stderr
        cls.legacy = r.stdout
        cls.real = run(HERE)
        cls.future = run(future, "--adjudication", "adjudication-1")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pre_recode_2_tree_has_adjudicated_variant(self):
        self.assertIn("## adjudicated coding", self.legacy)

    def test_pre_recode_2_tree_matches_adjudication_1_report(self):
        # batches/adjudication-1.md, 重算距离: Spearman of the adjudicated ranking with opus, gpt and agreed
        self.assertIn("configs 52 (closed 14), pairs 1326", self.legacy)
        self.assertIn("Spearman all: adjudicated~opus 0.972, ~gpt 0.945, ~agreed 0.920", self.legacy)

    def test_real_tree_adjudication_1_matches_adjudication_1_report(self):
        self.assertEqual(self.future.returncode, 0, self.future.stderr)
        self.assertIn("configs 52 (closed 14), pairs 1326", self.future.stdout)
        self.assertIn("Spearman all: adjudicated~opus 0.972, ~gpt 0.945, ~agreed 0.920", self.future.stdout)

    def test_real_tree_adjudication_1_exits_zero_with_adjudicated_lines(self):
        r = run(HERE, "--adjudication", "adjudication-1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("## adjudicated coding", r.stdout)
        self.assertTrue(any(line.startswith("Spearman all: adjudicated~opus") for line in r.stdout.splitlines()),
                        r.stdout[-2000:])
        want, got = tail_from_configs(self.legacy), tail_from_configs(r.stdout)
        self.assertTrue(is_subsequence(want, got), missing_lines(want, got))

    def test_archived_adjudication_1_reproduces_pre_recode_2_statistics(self):
        self.assertEqual(self.future.returncode, 0, self.future.stderr)
        want, got = tail_from_configs(self.legacy), tail_from_configs(self.future.stdout)
        self.assertTrue(is_subsequence(want, got), missing_lines(want, got))

    def test_default_real_run_still_succeeds_and_scope_is_consistent(self):
        self.assertEqual(self.real.returncode, 0, self.real.stderr)
        lines = self.real.stdout.splitlines()
        self.assertIn("## inter-coder agreement by round", lines)
        head = next(line for line in lines if line.startswith("configs "))
        n = int(head.split()[1])
        used = next(line for line in lines if line.startswith("codings used by round:"))
        counts = [int(part.split()[1]) for part in used.split(": ", 1)[1].split(", ") if part.split()[1].isdigit()]
        self.assertEqual(sum(counts), n)


if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
import trial_distance as td  # noqa: E402

MANIFEST = Path("data") / "releases" / "adjudication-2-0.11.json"
OVERRIDES = {"data/codings/": "batches/recode-2/",
             "data/adjudications/": "batches/adjudication-2/adjudications/",
             "data/schema/fields.json": "batches/recode-2/fields-0.11.json"}


def make_phase_b_tree(dst):
    """The study as it will look after Phase B: recode-2 and adjudication-2 archived, the active folders
    empty, and data/schema/fields.json upgraded to the fields-0.12 candidate."""
    copy_scripts(dst)
    for name in ("data", "batches", "pilot"):
        shutil.copytree(HERE / name, dst / name)
    recode2 = dst / "batches" / "recode-2"
    recode2.mkdir(parents=True, exist_ok=True)
    codings = dst / "data" / "codings"
    for coder in sorted(d.name for d in codings.iterdir() if d.is_dir()):
        shutil.move(str(codings / coder), str(recode2 / coder))
    shutil.copy2(dst / "data" / "schema" / "fields.json", recode2 / "fields-0.11.json")
    adj2 = dst / "batches" / "adjudication-2" / "adjudications"
    adj2.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(dst / "data" / "adjudications"), str(adj2))
    (dst / "data" / "adjudications").mkdir()
    shutil.copy2(dst / "data" / "schema" / "fields-0.12.json", dst / "data" / "schema" / "fields.json")


def assert_same_pairs(case, want, got, variants):
    case.assertEqual(want["ids"], got["ids"])
    case.assertEqual(len(got["pairs"]), 1326)
    for wp, gp in zip(want["pairs"], got["pairs"]):
        case.assertEqual((wp["a"], wp["b"], wp["kind"]), (gp["a"], gp["b"], gp["kind"]))
        for v in variants:
            for g in td.GATE_COSTS:
                w, x = wp[v, g], gp[v, g]
                if w["d_obs"] is None or x["d_obs"] is None:
                    case.assertEqual(w["d_obs"], x["d_obs"])
                else:
                    case.assertLess(abs(w["d_obs"] - x["d_obs"]), 1e-12)
                case.assertLess(abs(w["coverage"] - x["coverage"]), 1e-12)
                for i in (0, 1):
                    case.assertLess(abs(w["bounds"][i] - x["bounds"][i]), 1e-12)
                case.assertEqual(w["groups"], x["groups"])


class PhaseBLayout(unittest.TestCase):
    """Frozen-codebook replay on an isolated copy where fields.json is already fields-0.12."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "study"
        cls.root.mkdir()
        make_phase_b_tree(cls.root)
        cls.live2 = td.compute(HERE, adjudication="adjudication-2")
        cls.manifest = cls.root / MANIFEST

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def release(self, **kw):
        return td.compute_release(self.manifest, root_dir=self.root, **{"path_overrides": OVERRIDES, **kw})

    def test_active_codebook_really_is_0_12(self):
        self.assertEqual(td.load_json(self.root / "data" / "schema" / "fields.json")["schema_version"], "fields-0.12")
        self.assertEqual(list((self.root / "data" / "adjudications").iterdir()), [])

    def test_release_reproduces_live_adjudication_2(self):
        res = self.release()
        self.assertEqual(res["schema"]["schema_version"], "fields-0.11")
        self.assertEqual(res["variants"], self.live2["variants"])
        self.assertEqual(len(res["ids"]), 52)
        assert_same_pairs(self, self.live2, res, self.live2["variants"])

    def test_compute_with_release_manifest_argument(self):
        res = td.compute(self.root, release_manifest=self.manifest, path_overrides=OVERRIDES)
        assert_same_pairs(self, self.live2, res, ("adjudicated",))

    def test_adjudication_2_replay_uses_frozen_0_11(self):
        res = td.compute(self.root, adjudication="adjudication-2")
        self.assertEqual(res["schema"]["schema_version"], "fields-0.11")
        assert_same_pairs(self, self.live2, res, self.live2["variants"])

    def test_adjudication_1_replay_keeps_historical_anchors(self):
        res = td.compute(root=self.root, adjudication="adjudication-1")
        self.assertNotEqual(res["schema"]["schema_version"], "fields-0.12")
        self.assertEqual((len(res["ids"]), len(res["closed"] & set(res["ids"])), len(res["pairs"])), (52, 14, 1326))
        out = td.summarize(res, root=self.root)
        self.assertIn("configs 52 (closed 14), pairs 1326", out)
        self.assertIn("Spearman all: adjudicated~opus 0.972, ~gpt 0.945, ~agreed 0.920", out)
        assert_same_pairs(self, td.compute(HERE, adjudication="adjudication-1"), res, res["variants"])

    def test_default_run_on_empty_active_folders_has_no_adjudicated_variant(self):
        res = td.compute(self.root)
        self.assertNotIn("adjudicated", res["variants"])
        self.assertEqual(res["schema"]["schema_version"], "fields-0.11")

    def test_round_schema_raises_when_frozen_copy_missing(self):
        s012 = td.load_json(self.root / "data" / "schema" / "fields.json")
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            (troot / "data" / "schema").mkdir(parents=True)
            shutil.copy2(self.root / "data" / "schema" / "fields.json", troot / "data" / "schema" / "fields.json")
            with self.assertRaisesRegex(ValueError, "without a frozen codebook copy"):
                td.round_schema(troot, "recode-2", ["fields-0.11"], s012)

    def test_round_rows_compare_archived_rounds_under_their_own_codebook(self):
        rows = td.round_rows(td.compute(self.root), self.root)
        by = {r["round"]: r for r in rows}
        self.assertEqual(by["recode-2"]["codebooks"], ["fields-0.11"])
        self.assertEqual(by["recode-2"]["compared_under"], "fields-0.11")
        self.assertTrue(all(r["compared_under"] != "fields-0.12" for r in rows), rows)
        live = {r["round"]: r for r in td.round_rows(self.live2, HERE)}
        for name in ("recode-1", "recode-2"):
            self.assertEqual(by[name]["configs"], live[name]["configs"])
            self.assertLess(abs(by[name]["mean"] - live[name]["mean"]), 1e-12)

    def test_missing_coding_is_refused(self):
        p = next(iter(sorted((self.root / "batches" / "recode-2" / "gemini").glob("*.json"))))
        held = p.with_suffix(".held")
        p.rename(held)
        try:
            with self.assertRaises(ValueError):
                self.release()
        finally:
            held.rename(p)

    def test_changed_file_is_refused(self):
        p = next(iter(sorted((self.root / "batches" / "adjudication-2" / "adjudications").glob("*.json"))))
        data = p.read_bytes()
        p.write_bytes(data + b"\n")
        try:
            with self.assertRaises(ValueError) as cm:
                self.release()
            self.assertIn("SHA-256", str(cm.exception))
        finally:
            p.write_bytes(data)

    def test_mixing_active_and_archived_folders_is_refused(self):
        partial = {k: v for k, v in OVERRIDES.items() if k != "data/adjudications/"}
        with self.assertRaises(ValueError):
            self.release(path_overrides=partial)
        with self.assertRaises(ValueError):  # the active 0.12 codebook is not the frozen one
            self.release(path_overrides={k: v for k, v in OVERRIDES.items() if k != "data/schema/fields.json"})

    def test_explicit_schema_must_match_release(self):
        with self.assertRaises(ValueError):
            self.release(schema="fields-0.12")
        self.assertEqual(self.release(schema="fields-0.11")["schema"]["schema_version"], "fields-0.11")

    def test_replay_without_frozen_copy_is_refused_not_upgraded(self):
        p = self.root / "batches" / "recode-2" / "fields-0.11.json"
        held = p.with_suffix(".held")
        p.rename(held)
        try:
            with self.assertRaises(ValueError):
                td.compute(self.root, adjudication="adjudication-2")
        finally:
            held.rename(p)


class SummarizeRoot(unittest.TestCase):
    """summarize/round_rows read the tree the result came from, not the module's own folder."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name) / "legacy"
        cls.root.mkdir()
        build_synthetic(cls.root, with_recode_2=False, adj1_place="data", with_adj2=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def round_names(self, text):
        lines = text.split("## inter-coder agreement by round\n", 1)[1].split("\n\n", 1)[0].splitlines()
        return [line.split(" | ", 1)[0] for line in lines[1:]]

    def test_summarize_reads_only_the_given_root(self):
        res = td.compute(self.root)
        for out in (td.summarize(res), td.summarize(res, root=self.root)):
            self.assertEqual(self.round_names(out), ["batch-1", "recode-1"])
        self.assertEqual([r["round"] for r in td.round_rows(res)], ["batch-1", "recode-1"])

    def test_summarize_matches_subprocess_run(self):
        res = td.compute(self.root)
        self.assertEqual(td.summarize(res).strip(), run(self.root).stdout.strip())

    def test_replay_refuses_upgraded_codebook_without_frozen_copy(self):
        if SCHEMA["schema_version"] == "fields-0.12":
            self.skipTest("the synthetic records already name the upgraded codebook")
        upgraded = Path(self.tmp.name) / "upgraded"
        shutil.copytree(self.root, upgraded)
        shutil.copy2(HERE / "data" / "schema" / "fields-0.12.json", upgraded / "data" / "schema" / "fields.json")
        with self.assertRaises(ValueError):
            td.compute(upgraded, adjudication="adjudication-1")
        shutil.copy2(self.root / "data" / "schema" / "fields.json", upgraded / "batches" / "recode-1" / "fields-0.11.json")
        want, got = td.compute(self.root, adjudication="adjudication-1"), td.compute(upgraded, adjudication="adjudication-1")
        self.assertEqual(got["schema"]["schema_version"], SCHEMA["schema_version"])
        self.assertEqual(want["pairs"], got["pairs"])


if __name__ == "__main__":
    unittest.main()
