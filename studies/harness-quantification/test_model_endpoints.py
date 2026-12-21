#!/usr/bin/env python3
"""MIT. Unit tests for the §12.3 Model Endpoint Table M and cross-table validator."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import validate_models as vm  # noqa: E402


class ModelEndpointsTest(unittest.TestCase):
    def test_committed_m_table_is_valid_and_covers_all_13_families(self):
        issues = vm.validate_models()
        self.assertEqual(issues, [], f"unexpected M table issues: {issues}")
        doc = json.loads(vm.MODELS_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(doc["endpoints"]), 20)
        fams = {e["metadata"]["family"] for e in doc["endpoints"]}
        self.assertEqual(len(fams), 13)

    def test_live_verified_without_k_ref_is_rejected(self):
        doc = json.loads(vm.MODELS_PATH.read_text(encoding="utf-8"))
        # Pick an endpoint without phase3_link_check_refs and falsely claim live_verified
        for ep in doc["endpoints"]:
            if not ep["linked_tables"]["phase3_link_check_refs"]:
                ep["interface_capabilities"]["structured_tools"] = "live_verified"
                break
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "m.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            issues = vm.validate_models(models_path=p)
            self.assertTrue(any("phase3_link_check_refs" in x for x in issues), issues)

    def test_unknown_harness_or_family_gap_is_rejected(self):
        doc = json.loads(vm.MODELS_PATH.read_text(encoding="utf-8"))
        doc["endpoints"][0]["linked_tables"]["associated_harnesses"].append("Z99")
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "m.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            issues = vm.validate_models(models_path=p)
            self.assertTrue(any("Z99" in x for x in issues), issues)


class ModelEndpointsNegativeTest(unittest.TestCase):
    """Negative boundary checks: each mutated copy of the committed M table must be rejected."""

    def _load_doc(self):
        return json.loads(vm.MODELS_PATH.read_text(encoding="utf-8"))

    def _issues(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "m.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            return vm.validate_models(models_path=p)

    def test_duplicate_endpoint_id_is_rejected(self):
        doc = self._load_doc()
        dup_id = doc["endpoints"][0]["endpoint_id"]
        doc["endpoints"][1]["endpoint_id"] = dup_id
        issues = self._issues(doc)
        self.assertTrue(any("endpoints[1]" in x and "duplicate endpoint_id" in x for x in issues), issues)
        self.assertFalse(any("endpoints[0]" in x and "duplicate" in x for x in issues), issues)

    def test_missing_or_empty_endpoint_id_is_rejected(self):
        for value in (None, ""):
            with self.subTest(value=value):
                doc = self._load_doc()
                if value is None:
                    del doc["endpoints"][0]["endpoint_id"]
                else:
                    doc["endpoints"][0]["endpoint_id"] = value
                issues = self._issues(doc)
                self.assertTrue(any("missing or duplicate endpoint_id" in x for x in issues), issues)

    def test_invalid_or_missing_capability_state_is_rejected(self):
        doc = self._load_doc()
        doc["endpoints"][0]["interface_capabilities"]["streaming"] = "probably_works"
        del doc["endpoints"][1]["interface_capabilities"]["reasoning_mode"]
        issues = self._issues(doc)
        self.assertTrue(any("endpoints[0]" in x and "streaming='probably_works'" in x for x in issues), issues)
        self.assertTrue(any("endpoints[1]" in x and "reasoning_mode=None" in x for x in issues), issues)

    def test_state_outside_declared_vocabulary_is_rejected(self):
        doc = self._load_doc()
        used = doc["endpoints"][0]["interface_capabilities"]["structured_tools"]
        doc["valid_capability_states"] = [s for s in doc["valid_capability_states"] if s != used]
        issues = self._issues(doc)
        self.assertTrue(any(f"structured_tools={used!r}" in x for x in issues), issues)

    def test_missing_required_sections_are_rejected(self):
        for section in ("model_id", "display_name", "io_bounds", "controllability", "billing_channel"):
            with self.subTest(section=section):
                doc = self._load_doc()
                del doc["endpoints"][0][section]
                issues = self._issues(doc)
                self.assertTrue(any(f"missing top-level section {section!r}" in x for x in issues), issues)

    def test_missing_sources_and_unknown_refs_are_rejected(self):
        doc = self._load_doc()
        lt = doc["endpoints"][0]["linked_tables"]
        lt["sources"] = []
        lt.setdefault("private_bench_configs", []).append("no-such-config")
        lt.setdefault("phase3_link_check_refs", []).append("runs/does-not-exist")
        issues = self._issues(doc)
        self.assertTrue(any("at least one primary source URL" in x for x in issues), issues)
        self.assertTrue(any("no-such-config" in x for x in issues), issues)
        self.assertTrue(any("'runs/does-not-exist' not found in link-checks.json" in x for x in issues), issues)

    def test_family_coverage_gap_is_rejected(self):
        doc = self._load_doc()
        fam = doc["endpoints"][0]["metadata"]["family"]
        doc["endpoints"] = [e for e in doc["endpoints"] if e["metadata"]["family"] != fam]
        issues = self._issues(doc)
        self.assertTrue(any("Missing volatile-facts model families" in x and fam in x for x in issues), issues)


if __name__ == "__main__":
    unittest.main()
