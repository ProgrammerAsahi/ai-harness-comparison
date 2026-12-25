"""Unit tests for advisory lint rules (L1-L10) and boundary guards in validate_data, adjudicate, and trial_distance."""
import contextlib
import copy
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import adjudicate as adj
import trial_distance as td
import validate_data as vd

HERE = Path(__file__).resolve().parent
CTX = vd.Context()


def _minimal_coding(cid="Z99__demo__cli-default", rnd="recode-2"):
    rec = vd.make_templates(CTX.schema)["coding.template.json"]
    rec["synthetic"] = True
    rec["round"] = rnd
    rec["config_id"] = cid
    rec["coder"] = {"id": "gpt", "model": "demo", "prompt_version": "v1", "coded_at": "2026-12-16"}
    rec["evidence_cutoff"] = "2026-12-16"
    for f in CTX.schema["fields"]:
        fid = f["id"]
        rec["fields"][fid]["status"] = "unknown"
        rec["fields"][fid]["value"] = None
        rec["fields"][fid]["unknown_reason"] = "not_found"
        rec["fields"][fid]["value_note"] = ""
        rec["fields"][fid]["confidence"] = None
    return rec


def _closed_config(cid="Z99__demo__cli-default"):
    return {
        "config_id": cid,
        "evidence": [{"evidence_kind": "official_doc", "locator": "docs"}],
    }


def _open_config(cid="Z99__demo__cli-default"):
    return {
        "config_id": cid,
        "evidence": [{"evidence_kind": "source_path", "locator": "src/main.py"}],
    }


class ValidateDataLintTests(unittest.TestCase):
    def test_l1_l2_closed_config_requires_low_and_prefix(self):
        rec = _minimal_coding()
        rec["fields"]["F03"].update({
            "status": "known",
            "value": ["model_end_signal"],
            "unknown_reason": None,
            "confidence": "high",
            "value_note": "文档写明模型结束即停",
            "evidence": [{"evidence_kind": "official_doc"}],
        })
        closed_hits = vd.lint_coding(rec, _closed_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L1" in h and ".F03:" in h for h in closed_hits), closed_hits)
        self.assertTrue(any("LINT L2" in h and ".F03:" in h for h in closed_hits), closed_hits)
        open_hits = vd.lint_coding(rec, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertFalse(any("LINT L1" in h or "LINT L2" in h for h in open_hits), open_hits)

    def test_is_closed_core_config_catches_doc_only_source_path(self):
        doc_only_cfg = {
            "config_id": "Z99__demo__cli-default",
            "evidence": [
                {"evidence_kind": "source_path", "locator": "CHANGELOG.md", "source_url": "https://example.com/repo/blob/abc/CHANGELOG.md#L10"},
                {"evidence_kind": "source_path", "locator": "mods/README.md（表）", "source_url": "https://example.com/repo/blob/abc/mods/README.md#L1"},
            ],
        }
        self.assertFalse(vd.is_closed_config(doc_only_cfg))
        self.assertTrue(vd.is_closed_core_config(doc_only_cfg))
        self.assertFalse(vd.is_closed_core_config(_open_config()))
        self.assertTrue(vd.is_closed_core_config({"config_id": "Z99", "core_source_visibility": "closed", "evidence": [{"evidence_kind": "source_path", "locator": "src/a.py"}]}))

        rec = _minimal_coding()
        rec["fields"]["F03"].update({
            "status": "known",
            "value": ["model_end_signal"],
            "unknown_reason": None,
            "confidence": "high",
            "value_note": "文档写明模型结束即停",
            "evidence": [{"evidence_kind": "official_doc"}],
        })
        hits = vd.lint_coding(rec, doc_only_cfg, "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L1" in h and ".F03:" in h for h in hits), hits)
        self.assertTrue(any("LINT L2" in h and ".F03:" in h for h in hits), hits)

    def test_l1_closed_known_absent_also_flagged(self):
        rec = _minimal_coding()
        rec["fields"]["F25"].update({
            "status": "known_absent",
            "value": "absent",
            "unknown_reason": None,
            "confidence": "medium",
            "value_note": "推断：文档说明无子代理",
            "evidence": [{"evidence_kind": "official_doc"}],
        })
        hits = vd.lint_coding(rec, _closed_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L1" in h and ".F25:" in h for h in hits), hits)
        self.assertFalse(any("LINT L2" in h and ".F25:" in h for h in hits), hits)

    def test_l3_inference_prefix_variant_flagged(self):
        rec = _minimal_coding()
        rec["fields"]["F09"].update({
            "status": "known",
            "value": "protocol_gateway",
            "unknown_reason": None,
            "confidence": "low",
            "value_note": "厂商云端；推断走网关",
            "evidence": [{"evidence_kind": "official_doc"}],
        })
        hits = vd.lint_coding(rec, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L3" in h and ".F09:" in h for h in hits), hits)

    def test_l4_container_linkage_both_directions(self):
        rec = _minimal_coding()
        rec["fields"]["F06"].update({"status": "known", "value": ["container"], "unknown_reason": None, "confidence": "high"})
        rec["fields"]["F23"].update({"status": "known", "value": ["application_check"], "unknown_reason": None, "confidence": "high"})
        hits_a = vd.lint_coding(rec, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L4a" in h for h in hits_a), hits_a)

        rec["fields"]["F06"].update({"status": "known_absent", "value": []})
        rec["fields"]["F23"].update({"status": "known", "value": ["container_policy"]})
        hits_b = vd.lint_coding(rec, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L4b" in h and "known_absent" in h for h in hits_b), hits_b)

    def test_l5_l6_l7_gate_and_cancel_facets(self):
        rec = _minimal_coding()
        rec["fields"]["F25"].update({"status": "known", "value": "present", "unknown_reason": None, "confidence": "high"})
        rec["fields"]["F26"].update({"status": "known_absent", "value": [], "unknown_reason": None, "confidence": "high"})
        rec["fields"]["F28"].update({
            "status": "known",
            "value": ["synchronous_return"],
            "unknown_reason": None,
            "confidence": "high",
            "facets": {"cancel_depth": "whole_tree", "cancel_coverage": None},
        })
        hits = vd.lint_coding(rec, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L5" in h for h in hits), hits)
        self.assertTrue(any("LINT L7" in h and "cancel_depth" in h for h in hits), hits)

        rec2 = _minimal_coding()
        rec2["fields"]["F25"].update({"status": "unknown", "value": None, "unknown_reason": "closed_source"})
        rec2["fields"]["F27"].update({"status": "unknown", "value": None, "unknown_reason": "not_found"})
        hits2 = vd.lint_coding(rec2, _open_config(), "codings/gpt/Z99.json", CTX)
        self.assertTrue(any("LINT L6" in h and ".F27:" in h for h in hits2), hits2)

    def test_main_lint_non_breaking_vs_strict_on_real_tree(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc_lint = vd.main(["--lint"])
            rc_strict = vd.main(["--lint-strict"])
        self.assertEqual(rc_lint, 0)
        self.assertEqual(rc_strict, 1)
        self.assertIn("LINT L1", buf.getvalue())


class AdjudicateGuardAndLintTests(unittest.TestCase):
    def test_check_all_reports_malformed_json_and_non_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data" / "schema").mkdir(parents=True)
            shutil.copy2(HERE / "data" / "schema" / "fields.json", root / "data" / "schema" / "fields.json")
            (root / "data" / "adjudications").mkdir(parents=True)
            (root / "data" / "codings").mkdir(parents=True)
            (root / "data" / "adjudications" / "bad.json").write_text("{broken json", encoding="utf-8")
            (root / "data" / "adjudications" / "arr.json").write_text("[1, 2, 3]\n", encoding="utf-8")
            errs = adj.check_all(root)
            self.assertTrue(any("bad.json: invalid JSON" in e for e in errs), errs)
            self.assertTrue(any("arr.json: expected a JSON object" in e for e in errs), errs)

    def test_lint_all_real_tree_has_no_l9_or_l10_hits(self):
        # All 52 adjudication-2 records and 51 archived adjudication-1 records should have 0 L9/L10 findings.
        self.assertEqual(adj.lint_all(HERE), [])

    def test_controlled_011_lint_becomes_012_hard_error(self):
        cfg = _closed_config()
        ctx011 = vd.Context(CTX.schema, synthetic=True)
        rec011 = _minimal_coding("Z99__demo__cli-default")
        rec011["fields"]["F01"].update({
            "status": "known", "value": "model_loop", "unknown_reason": None,
            "confidence": "medium", "value_note": "普通说明未加推断前缀",
            "evidence": [{
                "evidence_kind": "official_doc", "source_url": "https://example.com/docs",
                "locator": "docs.md", "lines": "1-10", "retrieved_at": "2026-12-01", "note": "doc",
            }],
        })
        self.assertEqual(vd.validate_coding(rec011, "Z99", ctx011, cfg), [])
        lint_hits = vd.lint_coding(rec011, cfg, "Z99", ctx011)
        self.assertTrue(any("LINT L1" in h for h in lint_hits), lint_hits)

        s012 = json.loads((HERE / "data" / "schema" / "fields-0.12.json").read_text(encoding="utf-8"))
        ctx012 = vd.Context(s012, synthetic=True)
        rec012 = copy.deepcopy(rec011)
        rec012["codebook_version"] = "fields-0.12"
        rec012["fields"]["F10"]["facets"] = {"edit_contract": None}
        errs012 = vd.validate_coding(rec012, "Z99", ctx012, cfg)
        self.assertTrue(any("(L1)" in e for e in errs012), errs012)
        self.assertTrue(any("(L2)" in e for e in errs012), errs012)

    def test_lint_all_covers_archived_adjudication_2_plus_adjudication_1_when_active_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(HERE / "data", root / "data")
            shutil.copytree(HERE / "batches", root / "batches")
            # Simulate Phase B archival with empty active data/codings and data/adjudications
            r2 = root / "batches" / "recode-2"
            r2.mkdir(parents=True, exist_ok=True)
            for c in ("gpt", "gemini"):
                shutil.move(str(root / "data" / "codings" / c), str(r2 / c))
                (root / "data" / "codings" / c).mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / "data" / "schema" / "fields.json", r2 / "fields-0.11.json")
            # Upgrade active fields.json to fields-0.12 to test active-upgrade + empty-active archival together
            shutil.copy2(root / "data" / "schema" / "fields-0.12.json", root / "data" / "schema" / "fields.json")
            a2 = root / "batches" / "adjudication-2" / "adjudications"
            a2.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(root / "data" / "adjudications"), str(a2))
            (root / "data" / "adjudications").mkdir(parents=True, exist_ok=True)

            self.assertEqual(len(list(a2.glob("*.json"))), 52)
            self.assertEqual(len(list((root / "batches" / "adjudication-1" / "adjudications").glob("*.json"))), 51)
            self.assertEqual(adj.check_all(root), [])
            self.assertEqual(adj.lint_all(root), [])

            # Inject a controlled L10 lint hit on an archived adjudication-2 record to prove lint_all scans it
            target_a2 = None
            for cand in sorted(a2.glob("*.json")):
                obj = json.loads(cand.read_text(encoding="utf-8"))
                if obj.get("fields"):
                    target_a2 = (cand, obj)
                    break
            self.assertIsNotNone(target_a2)
            cand_path, cand_obj = target_a2
            first_fid = next(iter(cand_obj["fields"]))
            cand_obj["fields"][first_fid]["settled_by"] = "third_reader"
            cand_obj["fields"][first_fid]["picks"] = {"r1": "gpt", "r2": "gpt", "r3": "gemini"}
            cand_path.write_text(json.dumps(cand_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            lint_hits = adj.lint_all(root)
            self.assertTrue(any("LINT L10" in h and cand_path.stem in h for h in lint_hits), lint_hits)

            # Tamper one archived adjudication-2 file to prove check_all still scans all 52 archived records
            cand_path.write_text("{broken json", encoding="utf-8")
            errs = adj.check_all(root)
            self.assertTrue(any(cand_path.name in e and "invalid JSON" in e for e in errs), errs)

    def test_lint_adjudication_catches_l9_and_l10(self):
        g = _minimal_coding("Z99__demo__cli-default")
        m = _minimal_coding("Z99__demo__cli-default")
        g["fields"]["F36"].update({
            "status": "known", "value": ["blocking_approval", "resumable_todo"],
            "unknown_reason": None, "confidence": "high", "facets": {"block_kind": ["question"]},
        })
        m["fields"]["F36"].update({
            "status": "known", "value": ["blocking_approval"],
            "unknown_reason": None, "confidence": "high", "facets": {"block_kind": None},
        })
        rec = {
            "schema_version": adj.SCHEMA_VERSION_V2,
            "synthetic": False,
            "round": "adjudication-2",
            "config_id": "Z99__demo__cli-default",
            "codebook_version": CTX.schema["schema_version"],
            "codings": {"gpt": "recode-2", "gemini": "recode-2"},
            "adjudicated_at": "2026-12-16",
            "readers": {"r1": "m1", "r2": "m2", "r3": "m3"},
            "fields": {
                "F36": {
                    "choice": "neither",
                    "status": "known",
                    "value": ["blocking_approval", "message_notification"],
                    "unknown_reason": None,
                    "settled_by": "third_reader",
                    "picks": {"r1": "gpt", "r2": "gpt", "r3": "neither"},
                    "rationale": "demo",
                    "evidence": "",
                }
            },
        }
        findings = adj.lint_adjudication(rec, {"Z99__demo__cli-default": ("recode-2", {"gpt": g, "gemini": m})}, CTX)
        self.assertTrue(any("LINT L9" in x and "F36.block_kind" in x for x in findings), findings)
        self.assertTrue(any("LINT L10" in x and "identical first two picks" in x for x in findings), findings)


class TrialDistanceGuardTests(unittest.TestCase):
    def test_early_as_of_batch_1_handles_missing_related_pairs(self):
        res = td.compute(HERE, as_of="batch-1")
        out = td.summarize(res)
        self.assertIn("not in scope", out)
        self.assertIn("A09-A17", out)

    def test_load_round_codings_skips_mismatched_round_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for c in ("gpt", "gemini"):
                (root / "batches" / "batch-2" / c).mkdir(parents=True)
            good_g = _minimal_coding("Z90__good__cli", rnd="batch-2")
            good_m = copy.deepcopy(good_g)
            bad_g = _minimal_coding("Z91__bad__cli", rnd="batch-1")
            bad_m = copy.deepcopy(bad_g)
            for cid, g, m in (("Z90__good__cli", good_g, good_m), ("Z91__bad__cli", bad_g, bad_m)):
                (root / "batches" / "batch-2" / "gpt" / f"{cid}.json").write_text(json.dumps(g), encoding="utf-8")
                (root / "batches" / "batch-2" / "gemini" / f"{cid}.json").write_text(json.dumps(m), encoding="utf-8")
            loaded = td.load_round_codings(root / "batches" / "batch-2", "batch-2", root)
            self.assertIn("Z90__good__cli", loaded)
            self.assertNotIn("Z91__bad__cli", loaded)


if __name__ == "__main__":
    unittest.main()
