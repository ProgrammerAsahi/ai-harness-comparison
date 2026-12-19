"""MIT. Unit tests for model_coupling_analysis.py and model-link-check-0.1.json."""
import json
import tempfile
import unittest
from pathlib import Path

import model_coupling_analysis as mca

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


class ModelCouplingTests(unittest.TestCase):
    def test_bipartite_disconnected_vs_connected_synthetic(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "configs.json"
            p.write_text(json.dumps({
                "configs": {
                    "c1": {"tool": "A01", "harness": "H1", "model": "M1"},
                    "c2": {"tool": "A02", "harness": "H2", "model": "M2"},
                }
            }), encoding="utf-8")
            dis = mca.analyze_bipartite_configs(p)
            self.assertEqual(dis["connected_components"], 2)
            self.assertFalse(dis["is_graph_connected"])
            self.assertEqual(dis["min_bridges_to_connect"], 1)

            # Adding 1 bridging config (A02 + M1) connects both components
            p.write_text(json.dumps({
                "configs": {
                    "c1": {"tool": "A01", "harness": "H1", "model": "M1"},
                    "c2": {"tool": "A02", "harness": "H2", "model": "M2"},
                    "c3": {"tool": "A02", "harness": "H2", "model": "M1"},
                }
            }), encoding="utf-8")
            con = mca.analyze_bipartite_configs(p)
            self.assertEqual(con["connected_components"], 1)
            self.assertTrue(con["is_graph_connected"])
            self.assertEqual(con["min_bridges_to_connect"], 0)
            self.assertEqual(con["shared_models_across_harnesses"], {"M1": ["A01", "A02"]})

    def test_real_dataset_and_private_bench_configs_audit(self):
        res = mca.run_analysis(HERE, ROOT)
        self.assertEqual(res["meta"]["config_count"], 52)
        self.assertEqual(len(res["marginals"]), 5)
        bp = res["private_bench_bipartite"]
        self.assertEqual(bp["total_configs"], 25)
        self.assertEqual(bp["unique_harnesses"], 8)
        self.assertEqual(bp["connected_components"], 6)
        self.assertFalse(bp["is_graph_connected"])
        self.assertEqual(bp["min_bridges_to_connect"], 5)
        self.assertEqual(bp["shared_models_across_harnesses"], {
            "Kimi K3（256K）": ["A05", "A07"],
            "Kimi For Coding": ["A05", "A07"],
            "Qwen3.8-27B（本机）": ["A04", "A07"],
        })
        self.assertEqual(bp["published_real_aggregates"], ["pilot-2.json"])
        self.assertLess(res["subspace_decoupling"]["spearman_structure_vs_model_chain"], 0.6)

    def test_model_link_check_schema_well_formed(self):
        spec = json.loads((HERE / "data" / "schema" / "model-link-check-0.1.json").read_text(encoding="utf-8"))
        self.assertEqual(spec["schema_version"], "model-link-check-0.1")
        self.assertEqual(len(spec["checks"]), 10)
        self.assertEqual([c["id"] for c in spec["checks"]], [f"K{i:02d}" for i in range(1, 11)])
        state_ids = {s["id"] for s in spec["states"]}
        self.assertTrue({"unverified", "doc_claimed", "min_request_ok", "multistep_ok", "target_task_ok", "degraded", "incompatible", "env_limited"}.issubset(state_ids))


if __name__ == "__main__":
    unittest.main()
