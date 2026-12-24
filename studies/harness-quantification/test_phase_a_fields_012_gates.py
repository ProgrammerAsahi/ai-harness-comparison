"""MIT. Unit tests for the fields-0.12 candidate codebook and its version gates. Synthetic data only."""
import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import adjudicate as adj
import validate_data as vd
from test_adjudicate import CID, record as coder_record

STUDY = Path(__file__).resolve().parent
CANDIDATE = STUDY / "data/schema/fields-0.12.json"
NEW = json.loads(CANDIDATE.read_text(encoding="utf-8"))
OLD = json.loads(vd.SCHEMA_PATH.read_text(encoding="utf-8"))
CFG_ID = "Z90__synthetic-a__local-default"
CFG = json.loads((vd.FIXTURES / f"configs/{CFG_ID}.json").read_text(encoding="utf-8"))
DOC = {"evidence_kind": "official_doc", "source_url": "https://example.invalid/doc", "locator": "x",
       "retrieved_at": "2026-10-01"}
CLOSED = {**CFG, "evidence": [DOC]}
OPEN = {**CFG, "evidence": [{"evidence_kind": "source_path", "locator": "src/a.py",
                             "source_url": "https://example.invalid/blob/src/a.py"}]}


def field(schema, fid):
    return next(f for f in schema["fields"] if f["id"] == fid)


def entry(value, status="known", **over):
    return {"status": status, "value": value, "evidence": [dict(DOC)], "confidence": "low",
            "value_note": "推断：合成。", **over}


def coding_errors(schema, mutate, cfg=CLOSED):
    """Errors that validate_coding reports for the fixture coding after `mutate`."""
    rec = json.loads((vd.FIXTURES / f"codings/coder-a/{CFG_ID}.json").read_text(encoding="utf-8"))
    rec["codebook_version"] = schema["schema_version"]
    for e in rec["fields"].values():
        if e["status"] in ("known", "known_absent"):
            e.update(confidence="low", value_note="推断：合成。", evidence=[dict(DOC)])
    if schema is NEW:
        rec["fields"]["F10"].setdefault("facets", {}).setdefault("edit_contract", None)
    mutate(rec["fields"])
    return vd.validate_coding(rec, "x", vd.Context(schema, synthetic=True), cfg)


class Versions(unittest.TestCase):
    def test_numeric_order_and_malformed(self):
        parsed = [vd.parse_schema_version(f"fields-{v}") for v in ("0.5", "0.9", "0.11", "0.12", "0.13", "1.0")]
        self.assertEqual(parsed, sorted(parsed))
        self.assertEqual([p >= vd.GATE for p in parsed], [False] * 3 + [True] * 3)
        for bad in (None, 12, [], {}, "fields-x", "0.12"):
            with self.assertRaises(ValueError):
                vd.parse_schema_version(bad)


class Candidate(unittest.TestCase):
    def test_passes_without_writing(self):
        before = {p: p.read_bytes() for p in (STUDY / "data").rglob("*.json")}
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(vd.main(["--check-candidate", str(CANDIDATE)]), 0, out.getvalue())
        self.assertEqual(before, {p: p.read_bytes() for p in (STUDY / "data").rglob("*.json")})

    def test_default_run_never_reads_it(self):
        real = Path.read_text

        def read(path, *a, **kw):
            self.assertNotEqual(path.name, CANDIDATE.name)
            return real(path, *a, **kw)
        with mock.patch.object(Path, "read_text", read), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(vd.main([]), 0)

    def test_config_0_1_rejects_new_keys(self):
        ctx = vd.Context(NEW, synthetic=True)
        for key in ("dataflow_profile", "deployment_tenancy", "core_source_visibility"):
            self.assertTrue(any(key in e for e in vd.validate_config({**CFG, key: "x"}, "x", ctx)), key)


class EditContract(unittest.TestCase):
    def errors(self, status, facets, schema=NEW):
        value = {"known": ["native_structured"], "known_absent": []}.get(status)
        e = entry(value, status)
        if status == "unknown":
            e = {"status": status, "value": None, "unknown_reason": "not_found", "evidence": []}
        if facets is not None:
            e["facets"] = facets
        return [x for x in coding_errors(schema, lambda f: f.update(F10=e)) if "F10" in x]

    def test_matrix(self):
        for status in ("known", "known_absent", "unknown"):
            self.assertTrue(self.errors(status, {}), status)
            self.assertEqual(self.errors(status, {"edit_contract": None}), [], status)
        for status in ("known_absent", "unknown"):
            self.assertTrue(self.errors(status, {"edit_contract": []}), status)
        for value in ([], ["shell_only"], ["whole_file_rewrite", "symbol_or_ast_edit"]):
            self.assertEqual(self.errors("known", {"edit_contract": value}), [], value)
        self.assertTrue(self.errors("known", {"edit_contract": ["shell_only", "whole_file_rewrite"]}))

    def test_0_11_accepts_empty_facets(self):
        self.assertEqual(self.errors("known_absent", {}, OLD), [])


class HardRules(unittest.TestCase):
    def assertGated(self, mutate, needle, cfg=CLOSED):
        self.assertFalse([e for e in coding_errors(OLD, mutate, cfg) if needle in e])
        self.assertTrue([e for e in coding_errors(NEW, mutate, cfg) if needle in e], needle)

    def known_fid(self):
        rec = json.loads((vd.FIXTURES / f"codings/coder-a/{CFG_ID}.json").read_text(encoding="utf-8"))
        return next(k for k, e in rec["fields"].items() if e["status"] == "known")

    def test_l1_l2_l3(self):
        fid = self.known_fid()
        self.assertGated(lambda f: f[fid].update(confidence="medium"), "(L1)")
        self.assertGated(lambda f: f[fid].update(value_note="文档。"), "(L2)")
        readme = {"evidence_kind": "source_path", "locator": "README.md", "lines": "L1",
                  "source_url": "https://example.invalid/blob/" + "0" * 40 + "/README.md", "retrieved_at": "2026-10-01"}
        self.assertGated(lambda f: f[fid].update(value_note="文档。", evidence=[readme]), "(L2)")
        for note in ("推断:x", "借自:x", " 推断：x"):
            self.assertGated(lambda f: f[fid].update(value_note=note), "(L3)", OPEN)
        self.assertEqual(coding_errors(NEW, lambda f: f[fid].update(value_note="由源码可推断。"), OPEN), [])

    def test_l5_l6_l7(self):
        present = entry("present")
        absent = entry([], "known_absent")
        self.assertGated(lambda f: f.update(F25=present, F26=absent), "(L5)")
        gap = lambda reason: {"status": "unknown", "value": None, "unknown_reason": reason, "evidence": []}
        self.assertFalse([e for e in coding_errors(NEW, lambda f: f.update(F25=present, F26=gap("not_found")))
                          if "(L5)" in e])
        self.assertGated(lambda f: f.update(F25=gap("closed_source"), F26=gap("not_found"), F27=gap("closed_source"),
                                            F28=gap("closed_source")), "(L6)")
        f28 = entry(["synchronous_return"], facets={"cancel_depth": "whole_tree", "cancel_coverage": None})
        self.assertGated(lambda f: f.update(F25=present, F28=f28), "(L7)")

    def test_config_required_and_bad_types(self):
        self.assertTrue(any("config record" in e for e in coding_errors(NEW, lambda f: None, None)))
        fid = self.known_fid()
        self.assertTrue(any("value_note" in e for e in coding_errors(NEW, lambda f: f[fid].update(value_note=5))))
        for fid in ("F06", "F23", "F28"):
            self.assertTrue(coding_errors(NEW, lambda f: f.update({fid: entry([["x"]])})), fid)


def coder(name, **over):
    rec = coder_record(name, **over)
    rec["codebook_version"] = "fields-0.12"
    rec["fields"]["F10"].setdefault("facets", {}).setdefault("edit_contract", None)
    return rec


def settled(status, value, reason=None, choice="neither"):
    return {"choice": choice, "status": status, "value": value, "unknown_reason": reason, "settled_by": "lead",
            "picks": {}, "rationale": "x", "evidence": ""}


def adjudication(fields, facets=None):
    return {"schema_version": adj.SCHEMA_VERSION_V2, "synthetic": False, "round": "adjudication-9", "config_id": CID,
            "codebook_version": "fields-0.12", "codings": {"gpt": "batch-9", "gemini": "batch-9"},
            "adjudicated_at": "2026-12-20", "readers": {"r1": "Model A 1.0"}, "fields": fields, "facets": facets or {}}


def check(gpt, gemini, rec):
    """Errors with either coder listed first."""
    recs = {"gpt": gpt, "gemini": gemini}
    ctx = vd.Context(NEW)
    return [adj.check_adjudication(rec, {CID: ("batch-9", {c: recs[c] for c in order})}, ctx)
            for order in (("gpt", "gemini"), ("gemini", "gpt"))]


class Adjudication(unittest.TestCase):
    def pair(self):
        side = lambda v, e: entry([v], facets={"edit_contract": [e]})
        return (coder("gpt", F10=side("native_structured", "shell_only")),
                coder("gemini", F10=side("text_parsing", "whole_file_rewrite")))

    def test_neither_needs_explicit_edit_contract(self):
        rec = adjudication({"F10": settled("known", ["protocol_translation"])})
        for errors in check(*self.pair(), rec):
            self.assertTrue(any("edit_contract" in e for e in errors), errors)
        rec["facets"] = {"F10": {"edit_contract": {"choice": "neither", "value": ["symbol_or_ast_edit"],
                                                   "settled_by": "lead", "picks": {}, "rationale": "x",
                                                   "evidence": ""}}}
        self.assertEqual(check(*self.pair(), rec), [[], []])

    def test_merged_gate_rules(self):
        group = lambda creator: {"F25": {"status": "known", "value": "present"},
                                 "F26": {"status": "known", "value": [creator]},
                                 "F27": {"status": "known", "value": ["messages"], "facets": {"start_context": None}},
                                 "F28": {"status": "known", "value": ["synchronous_return"],
                                         "facets": {"cancel_depth": None, "cancel_coverage": None}}}
        rec = adjudication({"F26": settled("known_absent", [])})
        for errors in check(coder("gpt", **group("user")), coder("gemini", **group("workflow")), rec):
            self.assertTrue(any("(L5)" in e for e in errors), errors)


class CommandLine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "data/schema").mkdir(parents=True)
        shutil.copy2(vd.SCHEMA_PATH, self.root / "data/schema/fields.json")

    def write(self, path, obj):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")

    def run_main(self, *args):
        with mock.patch.object(adj, "HERE", self.root), contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch.object(adj.prepare_pairs, "__defaults__", (self.root,)):
            code = adj.main(list(map(str, args)))
        return code, out.getvalue()

    def test_check_lint_reports_non_string_version(self):
        self.write(f"data/adjudications/{CID}.json", {**adjudication({}), "codebook_version": ["fields-0.12"]})
        errors = adj.check_all(self.root) + adj.lint_all(self.root)
        self.assertTrue(any("codebook" in e and CID in e for e in errors), errors)

    def test_prepare_refusals(self):
        code, out = self.run_main("prepare", self.root / "blind")
        self.assertEqual(code, 1, out)
        for name in ("gpt", "gemini"):
            self.write(f"data/codings/{name}/{CID}.json", coder(name))
        code, out = self.run_main("prepare", self.root / "blind", "--schema", CANDIDATE)
        self.assertEqual(code, 1, out)
        self.assertIn("--with-facets", out)
        (self.root / "full").mkdir()
        (self.root / "full/old.json").write_text("{}", encoding="utf-8")
        code, out = self.run_main("prepare", self.root / "full", "--with-facets", "--schema", CANDIDATE)
        self.assertEqual(code, 1, out)
        self.assertIn("--force", out)

    def test_prepare_rejects_non_string_and_malformed_codebook_version(self):
        schema_011 = json.loads(vd.SCHEMA_PATH.read_text(encoding="utf-8"))
        for bad_ver in (["fields-0.12"], {"v": "0.12"}, None, 12, "not-a-version"):
            with self.subTest(bad_ver=bad_ver):
                for name in ("gpt", "gemini"):
                    rec = coder(name)
                    if name == "gpt":
                        rec["codebook_version"] = bad_ver
                    self.write(f"data/codings/{name}/{CID}.json", rec)
                with self.assertRaises(ValueError):
                    adj.prepare_pairs(schema_011, with_facets=False, root=self.root)

    def test_check_candidate_rejects_pilot_taken_version(self):
        schema_011 = json.loads(vd.SCHEMA_PATH.read_text(encoding="utf-8"))
        cand02 = self.root / "fields-0.2.json"
        cand02.write_text(json.dumps({**schema_011, "schema_version": "fields-0.2"}, ensure_ascii=False), encoding="utf-8")
        active01 = {**schema_011, "schema_version": "fields-0.1"}
        errors = vd.check_candidate(cand02, active01)
        self.assertTrue(any("taken by a pilot" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
