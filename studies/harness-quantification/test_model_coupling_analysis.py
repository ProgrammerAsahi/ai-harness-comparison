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
import published_dataset as pd
from test_structural_analysis import archived_release, snapshot_tree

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


class RandomFieldReferenceTests(unittest.TestCase):
    RECORDS = [record("A"), record("B", F09=known("vendor_sdk")), record("C", **SubspaceDecouplingTests.FAR)]
    DIST = [[0, 0.30, 0.50], [0.30, 0, 0.31], [0.50, 0.31, 0]]

    def reference(self, observed, **kw):
        return mca.random_field_reference(self.RECORDS, SCHEMA, self.DIST, observed, **kw)

    def test_full_pool_subset_is_the_whole_space(self):
        # All six fields drawn every time: d = 1/6, 3/6, 2/6 for AB, AC, BC, the same order as DIST.
        res = self.reference(1.0, subset_size=6, n_draws=4)
        self.assertEqual((res["spearman_p05"], res["spearman_median"], res["spearman_p95"]), (1.0, 1.0, 1.0))
        self.assertEqual((res["defined_draws"], res["median_evaluated_pairs"]), (4, 3))
        self.assertEqual(res["observed_percentile"], 0.5)  # all ties
        self.assertEqual(self.reference(0.2, subset_size=6, n_draws=4)["observed_percentile"], 0.0)

    def test_seeded_and_undefined_draws_are_counted(self):
        # One-field subsets on F12 / F14 / F25 have no variance, so their rho is undefined.
        a, b = (self.reference(0.5, subset_size=1, n_draws=30, seed=3) for _ in range(2))
        self.assertEqual(a, b)
        self.assertTrue(0 < a["defined_draws"] < 30)
        self.assertIsNone(self.reference(None, n_draws=2)["observed_percentile"])
        with self.assertRaises(ValueError):
            self.reference(0.5, n_draws=0)

    def test_low_coverage_pairs_skipped(self):
        records = self.RECORDS + [record("D", F09=UNKNOWN, F10=UNKNOWN)]
        dist = [[0.1 * (i + j) for j in range(4)] for i in range(4)]
        res = mca.random_field_reference(records, SCHEMA, dist, 0.5, subset_size=6, n_draws=1)
        self.assertEqual(res["median_evaluated_pairs"], 3)


class ChainVsRemainingTests(unittest.TestCase):
    def test_chain_fields_do_not_leak_into_the_remaining_distance(self):
        schema = {
            "fields": SCHEMA["fields"] + [{"id": "X", "type": "set"}],
            "groups": [{"id": "C", "fields": ["F09", "F10", "F11", "F12"]}, {"id": "D", "fields": ["F14", "X"]}],
        }

        def rec(code, x, **kw):
            r = record(code, **kw)
            r["fields"]["X"] = known(x)
            return r
        far = SubspaceDecouplingTests.FAR
        # d_chain AB, AC, BC = .2, .6, .4 and Jaccard distance on X = 1/2, 2/3, 1/3.
        res = mca.chain_vs_remaining_fields(
            [rec("A", ["p"]), rec("B", ["p", "q"], F09=known("vendor_sdk")), rec("C", ["p", "q", "r"], **far)], schema)
        self.assertEqual(res["remaining_groups"], ["D"])
        self.assertEqual(res["remaining_field_count"], 2)
        self.assertEqual(res["evaluated_pairs"], 3)
        self.assertEqual(res["spearman_model_chain_vs_remaining"], 0.5)

    def test_schema_without_remaining_groups(self):
        res = mca.chain_vs_remaining_fields([record("A"), record("B")], SCHEMA)
        self.assertEqual(res["evaluated_pairs"], 0)
        self.assertIsNone(res["spearman_model_chain_vs_remaining"])


class BipartiteGraphSummaryTests(unittest.TestCase):
    def test_empty_tree_and_duplicate_edges(self):
        empty = mca.summarize_bipartite_graph([])
        self.assertEqual((empty["node_count"], empty["edge_count"], empty["connected_components"],
                          empty["independent_cycles"], empty["components"]), (0, 0, 0, 0, []))
        g = mca.summarize_bipartite_graph([("H1", "M1"), ("H1", "M1"), ("H2", "M1"), ("H3", "M3")])
        self.assertEqual((g["config_count"], g["edge_count"], g["connected_components"], g["independent_cycles"]),
                         (4, 3, 2, 0))
        self.assertEqual([c["structure"] for c in g["components"]], ["tree", "single_harness"])
        self.assertEqual([c["config_count"] for c in g["components"]], [3, 1])

    def test_cycle_is_isolated_from_attached_branches(self):
        square = [("H1", "M1"), ("H1", "M2"), ("H2", "M1"), ("H2", "M2")]
        g = mca.summarize_bipartite_graph(square + [("H2", "M3"), ("H3", "M3")])
        self.assertEqual((g["connected_components"], g["independent_cycles"]), (1, 1))
        (comp,) = g["components"]
        self.assertEqual(comp["structure"], "cyclic")
        self.assertEqual(comp["cycle_subgraphs"], [{
            "harness_codes": ["H1", "H2"], "models": ["M1", "M2"], "edge_count": 4, "independent_cycles": 1}])

    def test_two_cycles_joined_by_a_bridge_stay_separate(self):
        left = [(h, m) for h in ("H1", "H2") for m in ("M1", "M2")]
        right = [(h, m) for h in ("H3", "H4") for m in ("M3", "M4")]
        (comp,) = mca.summarize_bipartite_graph(left + right + [("H2", "M3")])["components"]
        self.assertEqual(comp["independent_cycles"], 2)
        self.assertEqual([s["harness_codes"] for s in comp["cycle_subgraphs"]], [["H1", "H2"], ["H3", "H4"]])

    def test_published_status_filters_edges_and_ignores_synthetic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_configs(tmp, [("A01", "M1"), ("A02", "M1"), ("A03", "M3")])  # c0, c1, c2
            (Path(tmp) / "real.json").write_text(json.dumps({"synthetic": False, "configs": [
                {"id": "c0", "status": "published"}, {"id": "c1", "status": "insufficient"},
                {"id": "gone", "status": "published"}]}), encoding="utf-8")
            (Path(tmp) / "syn.json").write_text(json.dumps({"synthetic": True, "configs": [
                {"id": "c2", "status": "published"}]}), encoding="utf-8")
            res = mca.analyze_bipartite_configs(path)
        design, pub = res["design_graph"], res["published_data_graph"]
        self.assertEqual((design["config_count"], pub["config_count"]), (3, 1))
        self.assertEqual(pub["unpublished_configs"], ["c1", "c2"])
        self.assertEqual(pub["harnesses_without_published_edges"], ["A02", "A03"])
        self.assertEqual(pub["models_without_published_edges"], ["M3"])
        self.assertEqual(pub["design_components_without_published_edges"], [["A03"]])
        self.assertEqual([c["published_edge_count"] for c in design["components"]], [1, 0])


class RealDataRobustnessTests(unittest.TestCase):
    """Default draws and seed (200 / 42) on committed data; inputs must stay untouched."""
    maxDiff = None

    @staticmethod
    def snapshot():
        files = [p for base in (HERE, ROOT / "research" / "private-bench") for p in base.rglob("*")
                 if p.is_file() and "__pycache__" not in p.parts]
        return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for p in files}

    @classmethod
    def setUpClass(cls):
        cls.before = cls.snapshot()
        cls.result = mca.run_analysis(HERE, ROOT)
        cls.after = cls.snapshot()

    def test_no_write_side_effects_and_deterministic(self):
        self.assertEqual(self.before, self.after)
        self.assertEqual(mca.run_analysis(HERE, ROOT), self.result)

    def test_archived_release_matches_all_live_results(self):
        with archived_release() as (root, overrides):
            before = snapshot_tree(root)
            result = mca.run_analysis(manifest_path=pd.manifest_path_for(root), path_overrides=overrides)
            self.assertEqual(result, self.result)
            self.assertEqual(snapshot_tree(root), before)

    def test_archived_release_rejects_missing_adjudication(self):
        with archived_release() as (root, overrides):
            decision = next((root / "batches/adjudication-2/adjudications").glob("*.json"))
            decision.unlink()
            with self.assertRaisesRegex(ValueError, rf"{decision.name}: cannot read file"):
                mca.run_analysis(root_dir=root, path_overrides=overrides)

    def test_random_reference_pinned(self):
        sd = self.result["subspace_decoupling"]
        self.assertEqual(sd["spearman_structure_vs_model_chain"], 0.4212)
        self.assertEqual(sd["evaluated_pairs_cov_ge_80pct"], 1157)
        self.assertEqual(sd["random_field_reference"], {
            "draws": 200, "defined_draws": 200, "seed": 42, "subset_size": 5, "field_pool_size": 36,
            "median_evaluated_pairs": 1215.0,
            "spearman_median": 0.658, "spearman_p05": 0.4815, "spearman_p95": 0.7866,
            "observed_model_chain_spearman": 0.4212, "observed_percentile": 0.01,
        })

    def test_chain_vs_remaining_pinned(self):
        self.assertEqual(self.result["subspace_decoupling"]["chain_vs_remaining_fields"], {
            "excluded_fields": ["F09", "F10", "F11", "F12", "F14"], "remaining_field_count": 31,
            "remaining_groups": ["A", "B", "D", "E", "F", "G", "H", "I"], "evaluated_pairs": 1157,
            "spearman_model_chain_vs_remaining": 0.2347,
        })

    def test_design_and_published_graphs(self):
        bp = self.result["private_bench_bipartite"]
        design, pub = bp["design_graph"], bp["published_data_graph"]
        keys = ("config_count", "harness_count", "model_count", "node_count", "edge_count",
                "connected_components", "independent_cycles")
        self.assertEqual([design[k] for k in keys], [25, 8, 19, 27, 22, 6, 1])
        self.assertEqual([pub[k] for k in keys], [22, 7, 16, 23, 19, 5, 1])
        for g in (design, pub):
            self.assertEqual(g["independent_cycles"], g["edge_count"] - g["node_count"] + g["connected_components"])
            cyclic = [c for c in g["components"] if c["structure"] == "cyclic"]
            self.assertEqual([c["harness_codes"] for c in cyclic], [["A04", "A05", "A07"]])
            self.assertEqual(cyclic[0]["cycle_subgraphs"], [{
                "harness_codes": ["A05", "A07"], "models": ["Kimi For Coding", "Kimi K3（256K）"],
                "edge_count": 4, "independent_cycles": 1}])
        self.assertEqual(pub["unpublished_configs"], ["gemini-3-1-pro", "mimo-flash-free", "step-5-preview-free"])
        self.assertEqual(pub["harnesses_without_published_edges"], ["A08"])
        self.assertEqual(pub["design_components_without_published_edges"], [["A08"]])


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
