"""MIT. Unit tests for model_coupling_analysis.py and model-link-check-0.1.json."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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


FIELD_TYPES = {"F09": "nominal", "F10": "set", "F11": "set", "F12": "set", "F14": "set", "F25": "nominal"}
SCHEMA = {
    "schema_version": "synthetic-0",
    "fields": [{"id": fid, "type": kind, "question": f"Q {fid}"} for fid, kind in FIELD_TYPES.items()],
}
FMAP = {f["id"]: f for f in SCHEMA["fields"]}
UNKNOWN = {"status": "unknown"}
TOP_LEVEL_KEYS = {
    "meta", "marginals", "risk_buckets", "subspace_decoupling",
    "private_bench_bipartite", "private_bench_harness_profiles",
}
RISK_KEYS = (
    "vendor_locked_sdk", "non_native_tool_wire", "no_failover_single_fixed",
    "multi_model_role_graph", "truncation_only_context", "no_hard_budget_or_unknown",
)


def known(value):
    return {"status": "known", "value": value}


def fields(**overrides):
    """A config that triggers no risk flag; override single fields per case."""
    base = {
        "F09": known("own_adapter"),
        "F10": known(["native"]),
        "F11": known(["failover"]),
        "F12": known(["turn_cap"]),
        "F14": known(["summarization"]),
        "F25": known("absent"),
    }
    base.update(overrides)
    return base


def record(code, **overrides):
    return {"code": code, "product": f"P-{code}", "closed": False, "fields": fields(**overrides)}


def write_configs(directory, specs):
    """specs: iterable of (tool, model)."""
    path = Path(directory) / "configs.json"
    path.write_text(json.dumps({"configs": {
        f"c{i}": {"tool": t, "harness": f"H-{t}", "model": m} for i, (t, m) in enumerate(specs)
    }}), encoding="utf-8")
    return path


def run_synthetic(records, dist=None, cov=None, bench=()):
    """run_analysis over in-memory records and a hand-written full-structure distance matrix."""
    n = len(records)
    if dist is None:
        # Distinct values keep Spearman defined; the mid range triggers neither pair list.
        dist = [[0.3 + 0.001 * (i + j) for j in range(n)] for i in range(n)]
    cov = cov or [[1.0] * n for _ in range(n)]
    with tempfile.TemporaryDirectory() as tmp:
        bench_dir = Path(tmp) / "research" / "private-bench"
        bench_dir.mkdir(parents=True)
        write_configs(bench_dir, bench)
        with mock.patch.object(mca.sa, "load_adjudicated_dataset", return_value=(SCHEMA, records)), \
                mock.patch.object(mca.sa, "build_distance_matrix", return_value=(dist, cov, None, None)):
            return mca.run_analysis(Path(tmp), Path(tmp))


class ModelChainDistanceTests(unittest.TestCase):
    def test_identical_unknown_and_partial_coverage(self):
        a = fields()
        self.assertEqual(mca.model_chain_distance(a, fields(), FMAP), (0.0, 1.0))

        blank = fields(**{f: UNKNOWN for f in mca.MODEL_CHAIN_FIELDS})
        self.assertEqual(mca.model_chain_distance(blank, a, FMAP), (None, 0.0))
        self.assertEqual(mca.model_chain_distance(a, blank, FMAP), (None, 0.0))

        # Unknown on either side drops that field from both numerator and denominator.
        left = fields(F09=UNKNOWN, F10=known(["text_parsing"]))
        right = fields(F11=UNKNOWN)
        d, cov = mca.model_chain_distance(left, right, FMAP)
        self.assertAlmostEqual(cov, 3 / 5)
        self.assertAlmostEqual(d, 1 / 3)

    def test_mixed_nominal_and_set_differences_ignore_other_fields(self):
        left = fields(F10=known(["native", "text_parsing"]), F11=known(["a", "b"]), F14=known([]))
        right = fields(F09=known("vendor_sdk"), F11=known(["b", "a"]), F14=known([]), F25=known("present"))
        d, cov = mca.model_chain_distance(left, right, FMAP)
        # F09 nominal=1, F10 Jaccard=0.5, F11 order-insensitive=0, F12=0, F14 both empty=0; F25 excluded.
        self.assertEqual(cov, 1.0)
        self.assertAlmostEqual(d, 1.5 / 5)


class RiskBucketTests(unittest.TestCase):
    def assert_buckets(self, res, expected):
        self.assertEqual(tuple(res["risk_buckets"]), RISK_KEYS)
        for key in RISK_KEYS:
            codes = expected.get(key, [])
            self.assertEqual(res["risk_buckets"][key], {"count": len(codes), "codes": codes}, key)

    def test_each_bucket_positive_cases(self):
        res = run_synthetic([
            record("V1", F09=known("vendor_sdk")),
            record("W1", F10=known(["text_parsing"])),
            record("W2", F10=known(["native", "protocol_translation"])),
            record("W3", F10=known(["script_dispatch"])),
            record("S1", F11=known(["single_fixed"])),
            record("M1", F25=known("present"), F11=known(["per_role"])),
            record("M2", F25=known("present"), F11=known(["failover", "model_selected_delegation"])),
            record("T1", F14=known(["truncation"])),
            record("B1", F12={"status": "known_absent", "value": []}),
            record("B2", F12=UNKNOWN),
        ])
        self.assert_buckets(res, {
            "vendor_locked_sdk": ["V1"],
            "non_native_tool_wire": ["W1", "W2", "W3"],
            "no_failover_single_fixed": ["S1"],
            "multi_model_role_graph": ["M1", "M2"],
            "truncation_only_context": ["T1"],
            "no_hard_budget_or_unknown": ["B1", "B2"],
        })

    def test_near_misses_are_not_flagged(self):
        records = [
            record("N0"),
            record("N1", F09=UNKNOWN),
            record("N2", F11=known(["single_fixed", "failover"])),
            record("N3", F25=known("present"), F11=known(["failover"])),
            record("N4", F25=known("absent"), F11=known(["per_role"])),
            record("N5", F25=UNKNOWN, F11=known(["model_selected_delegation"])),
            record("N6", F14=known(["truncation", "summarization"])),
            record("N7", F10=UNKNOWN, F11=UNKNOWN, F14=UNKNOWN),
        ]
        res = run_synthetic(records, bench=[(r["code"], "M1") for r in records])
        self.assert_buckets(res, {})
        self.assertEqual([p["flags"] for p in res["private_bench_harness_profiles"]], [[]] * len(records))

    def test_one_config_can_carry_several_flags(self):
        res = run_synthetic([
            record("X1", F09=known("vendor_sdk"), F10=known(["text_parsing"]), F11=known(["per_role"]),
                   F12=UNKNOWN, F14=known(["truncation"]), F25=known("present")),
            record("X2"),
            record("X3"),  # a single pair would leave Spearman undefined
        ], bench=[("X1", "M1")])
        (profile,) = res["private_bench_harness_profiles"]
        self.assertEqual(profile["code"], "X1")
        # single_fixed and per_role are mutually exclusive here, so five of six apply.
        self.assertEqual(profile["flags"], [k for k in RISK_KEYS if k != "no_failover_single_fixed"])


class BipartiteEdgeCaseTests(unittest.TestCase):
    def test_empty_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = mca.analyze_bipartite_configs(write_configs(tmp, []))
        self.assertEqual(res["total_configs"], 0)
        self.assertEqual(res["connected_components"], 0)
        self.assertFalse(res["is_graph_connected"])
        self.assertEqual(res["min_bridges_to_connect"], 0)
        self.assertEqual(res["shared_models_across_harnesses"], {})
        self.assertEqual(res["components"], [])
        self.assertEqual(res["published_real_aggregates"], [])

    def test_components_and_bridge_convergence(self):
        specs = [("A03", "M3"), ("A01", "M1"), ("A02", "M2"), ("A01", "M1")]
        with tempfile.TemporaryDirectory() as tmp:
            res = mca.analyze_bipartite_configs(write_configs(tmp, specs))
            self.assertEqual([c["harness_codes"] for c in res["components"]], [["A01"], ["A02"], ["A03"]])
            self.assertEqual([c["config_count"] for c in res["components"]], [2, 1, 1])
            self.assertEqual(res["unique_models"], 3)
            # A repeated model within one harness is not "shared".
            self.assertEqual(res["shared_models_across_harnesses"], {})

            for bridges, count in (([("A02", "M1")], 2), ([("A02", "M1"), ("A03", "M2")], 1)):
                res = mca.analyze_bipartite_configs(write_configs(tmp, specs + bridges))
                self.assertEqual(res["connected_components"], count)
                self.assertEqual(res["min_bridges_to_connect"], count - 1)
        (comp,) = res["components"]
        self.assertEqual(comp["harnesses"], ["A01 H-A01", "A02 H-A02", "A03 H-A03"])
        self.assertEqual(comp["models"], ["M1", "M2", "M3"])
        self.assertEqual(comp["config_count"], 6)

    def test_only_non_synthetic_sibling_json_counts_as_real(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_configs(tmp, [("A01", "M1")])
            (Path(tmp) / "syn.json").write_text('{"synthetic": true}', encoding="utf-8")
            (Path(tmp) / "notes.txt").write_text("not json", encoding="utf-8")
            self.assertEqual(mca.analyze_bipartite_configs(path)["published_real_aggregates"], [])

            (Path(tmp) / "z-unmarked.json").write_text("{}", encoding="utf-8")
            (Path(tmp) / "a-real.json").write_text('{"synthetic": false}', encoding="utf-8")
            self.assertEqual(
                mca.analyze_bipartite_configs(path)["published_real_aggregates"],
                ["a-real.json", "z-unmarked.json"],
            )


class SubspaceDecouplingTests(unittest.TestCase):
    FAR = {"F09": known("vendor_sdk"), "F10": known(["x"]), "F11": known(["y"])}  # d_chain 0.6 vs base

    def test_spearman_is_rank_based_and_low_coverage_pairs_are_skipped(self):
        records = [record("A"), record("B", F09=known("vendor_sdk")), record("C", **self.FAR)]
        # d_chain: AB=0.2, AC=0.6, BC=0.4. Monotone, non-linear d_structure must give rho=+/-1.
        for (ab, ac, bc), rho in (((0.30, 0.50, 0.31), 1.0), ((0.50, 0.30, 0.49), -1.0)):
            dist = [[0, ab, ac], [ab, 0, bc], [ac, bc, 0]]
            sd = run_synthetic(records, dist)["subspace_decoupling"]
            self.assertEqual(sd["spearman_structure_vs_model_chain"], rho)
            self.assertEqual(sd["median_d_model_chain"], 0.4)

        # D shares only 3/5 chain fields with everyone, so its three pairs are not evaluated.
        records.append(record("D", F09=UNKNOWN, F10=UNKNOWN))
        sd = run_synthetic(records)["subspace_decoupling"]
        self.assertEqual(sd["evaluated_pairs_cov_ge_80pct"], 3)

    def test_divergent_pairs_thresholds_and_sort_order(self):
        records = [record("D", **self.FAR), record("B"), record("C", **self.FAR), record("A")]
        dist = [[0.4] * 4 for _ in range(4)]
        cov = [[1.0] * 4 for _ in range(4)]

        def put(i, j, d, c=1.0):
            dist[i][j] = dist[j][i] = d
            cov[i][j] = cov[j][i] = c

        put(0, 1, 0.25)       # D-B gap .35, d_structure exactly on the threshold
        put(0, 3, 0.10)       # D-A gap .50
        put(1, 2, 0.10, 0.9)  # B-C gap .50, full coverage exactly on the threshold
        put(2, 3, 0.10, 0.89)  # C-A excluded by full coverage
        sd = run_synthetic(records, dist, cov)["subspace_decoupling"]
        pairs = sd["structurally_close_but_chain_far"]
        self.assertEqual([(p["a"], p["b"], p["gap"]) for p in pairs],
                         [("B", "C", 0.5), ("D", "A", 0.5), ("D", "B", 0.35)])

        put(0, 1, 0.2501)
        sd = run_synthetic(records, dist, cov)["subspace_decoupling"]
        self.assertEqual(len(sd["structurally_close_but_chain_far"]), 2)

    def test_divergent_pairs_are_truncated_to_top_ten(self):
        records = [record(f"L{i}") for i in range(4)]
        records += [record(f"R{i}", **self.FAR) for i in range(3)]
        dist = [[0.1] * 7 for _ in range(7)]
        for i in range(4):
            for j in range(4, 7):
                dist[i][j] = dist[j][i] = 0.001 * (i * 3 + j)
        pairs = run_synthetic(records, dist)["subspace_decoupling"]["structurally_close_but_chain_far"]
        self.assertEqual(len(pairs), 10)
        self.assertEqual((pairs[0]["a"], pairs[0]["b"]), ("L0", "R0"))
        gaps = [p["gap"] for p in pairs]
        self.assertEqual(gaps, sorted(gaps, reverse=True))


class CliJsonTests(unittest.TestCase):
    def test_json_output_is_parseable_with_all_top_level_keys(self):
        # -B keeps the child from writing __pycache__ into the repository.
        proc = subprocess.run(
            [sys.executable, "-B", str(HERE / "model_coupling_analysis.py"), "--json"],
            capture_output=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=True,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(set(out), TOP_LEVEL_KEYS)
        self.assertEqual(set(out["risk_buckets"]), set(RISK_KEYS))


if __name__ == "__main__":
    unittest.main()
