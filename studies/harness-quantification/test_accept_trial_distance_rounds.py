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


if __name__ == "__main__":
    unittest.main()
