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


if __name__ == "__main__":
    unittest.main()
