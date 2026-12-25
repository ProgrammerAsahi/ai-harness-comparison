"""MIT. Unit tests for structural_analysis.py (clustering, ARI, silhouette, perturbations, parity).

Sections:
  * StructuralMathTests            - original smoke / parity tests on the real dataset.
  * PairDistanceSyntheticTests     - distance invariants, gate-cost monotonicity, group weights (LOO).
  * FacetDistanceTests             - --with-facets field blending (F01 / F12 / F21).
  * ClusteringEdgeCaseTests        - UPGMA, cut, silhouette, ARI, pearson, top-k on boundary inputs.
  * ClusterSignatureTests          - enrichment / missing-data handling of cluster_signature.
  * ClosedCoreStratificationTests  - validate_data closed vs closed-core helpers used for stratification.
  * RealDatasetRegressionTests     - read-only, deterministic invariants on the 52 real configs.
  * QuarterGateTests               - f25_quarter_gate scenario on hand-computed pairs.
  * RobustnessSyntheticTests       - code kernel, dispute resampling, mask transplant, category control.
  * RobustnessRealDataTests        - pinned results of those checks on the 52 real configs.
"""
import copy
import hashlib
import itertools
import json
import math
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import published_dataset as pd
import structural_analysis as sa
import trial_distance as td
import validate_data as vd

HERE = Path(__file__).resolve().parent
EPS = 1e-9


# --------------------------------------------------------------------------------------
# Synthetic schema / records helpers
# --------------------------------------------------------------------------------------

def synthetic_schema():
    """Three equal-weight groups; group B holds the gate (F25) and its dependents (F26-F28)."""
    return {
        "schema_version": "synthetic-test",
        "groups": [
            {"id": "A", "name": "basic", "fields": ["X", "Y"]},
            {"id": "B", "name": "gated", "fields": [td.GATE, *td.DEPENDENTS]},
            {"id": "C", "name": "facets", "fields": ["F01", "F12", "F21"]},
        ],
        "fields": [
            {"id": "X", "type": "nominal", "vocabulary": [{"id": "x1", "label": "X one"}, {"id": "x2", "label": "X two"}]},
            {"id": "Y", "type": "set", "vocabulary": [{"id": "y1", "label": "Y one"}, {"id": "y2", "label": "Y two"}]},
            {"id": td.GATE, "type": "nominal", "vocabulary": [{"id": "present", "label": "有"}, {"id": "absent", "label": "无"}]},
            {"id": td.DEPENDENTS[0], "type": "nominal"},
            {"id": td.DEPENDENTS[1], "type": "set"},
            {"id": td.DEPENDENTS[2], "type": "nominal"},
            {"id": "F01", "type": "nominal"},
            {"id": "F12", "type": "nominal"},
            {"id": "F21", "type": "nominal"},
        ],
    }


def known(value, facets=None):
    out = {"status": "known", "value": value}
    if facets is not None:
        out["facets"] = facets
    return out


def unknown():
    return {"status": "unknown", "value": None}


def absent(value=None):
    return {"status": "known_absent", "value": value}


def base_fields(**overrides):
    fields = {
        "X": known("x1"),
        "Y": known(["y1"]),
        td.GATE: known("present"),
        td.DEPENDENTS[0]: known("a"),
        td.DEPENDENTS[1]: known(["s1"]),
        td.DEPENDENTS[2]: known("m"),
        "F01": known("model_loop", {"secondary_modes": []}),
        "F12": known("budget", {"hard_stop": []}),
        "F21": known("ask", {"default_edit": "ask", "default_command": "ask",
                              "default_outside_write": "deny", "default_network": "ask"}),
    }
    fields.update(overrides)
    return fields


def as_record(fields, code="A01", cat="A", closed=False):
    return {"id": code, "code": code, "cat": cat, "product": code, "closed": closed,
            "closed_core": closed, "known_count": sum(1 for v in fields.values() if v["status"] in sa.KNOWN),
            "fields": fields}


def block_matrix(sizes, within, between):
    """Distance matrix of contiguous blocks. `between[(a, b)]` gives distance for block pair a<b."""
    labels = [b for b, s in enumerate(sizes) for _ in range(s)]
    n = len(labels)
    dist = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            a, b = labels[i], labels[j]
            dist[i][j] = within if a == b else between[(min(a, b), max(a, b))]
    return dist, labels


def snapshot_tree(root):
    """(relative path -> (size, mtime_ns)) for every file under root, excluding __pycache__."""
    snap = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for name in filenames:
            p = Path(dirpath) / name
            st = p.stat()
            snap[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns)
    return snap


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


@contextmanager
def archived_release():
    """Copy the frozen inputs into a study tree laid out as after Phase B."""
    overrides = {
        "data/codings/": "batches/recode-2/",
        "data/adjudications/": "batches/adjudication-2/adjudications/",
        "data/schema/fields.json": "batches/recode-2/fields-0.11.json",
    }
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for src, dst in (("data/configs", "data/configs"),
                         ("data/codings/gpt", "batches/recode-2/gpt"),
                         ("data/codings/gemini", "batches/recode-2/gemini"),
                         ("data/adjudications", overrides["data/adjudications/"])):
            shutil.copytree(HERE / src, root / dst)
        manifest = pd.manifest_path_for().relative_to(HERE)
        for src, dst in ((manifest, manifest),
                         ("data/rounds/recode-2.json", "data/rounds/recode-2.json"),
                         ("pilot/coding-card.md", "pilot/coding-card.md"),
                         ("data/schema/fields.json", overrides["data/schema/fields.json"]),
                         ("data/schema/fields-0.12.json", "data/schema/fields.json")):
            target = root / dst
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / src, target)
        for folder in ("data/codings", "data/adjudications"):
            (root / folder).mkdir()
        yield root, overrides


# --------------------------------------------------------------------------------------
# Original tests
# --------------------------------------------------------------------------------------

class StructuralMathTests(unittest.TestCase):
    def test_upgma_silhouette_and_ari_on_two_clean_clusters(self):
        # 4 points: {0,1} close (0.1), {2,3} close (0.1), between-cluster = 0.9
        dist = [
            [0.0, 0.1, 0.9, 0.9],
            [0.1, 0.0, 0.9, 0.9],
            [0.9, 0.9, 0.0, 0.1],
            [0.9, 0.9, 0.1, 0.0],
        ]
        merges, coph = sa.upgma_clustering(dist)
        self.assertEqual(len(merges), 3)
        labels, groups = sa.cut_upgma(4, merges, 2)
        self.assertEqual(groups, [[0, 1], [2, 3]])
        self.assertAlmostEqual(sa.silhouette_score(dist, labels), (0.9 - 0.1) / 0.9, places=9)
        self.assertAlmostEqual(sa.adjusted_rand_index(labels, [1, 1, 0, 0]), 1.0, places=9)
        self.assertAlmostEqual(sa.pearson(sa.upper_triangle(dist), sa.upper_triangle(coph)), 1.0, places=9)

    def test_pair_distance_matches_trial_distance_on_real_sample(self):
        schema, records = sa.load_adjudicated_dataset(HERE)
        self.assertEqual(len(records), 52)
        # Check parity on first 8 configs across all 3 gate costs
        for i in range(8):
            for j in range(i + 1, 8):
                for g in td.GATE_COSTS:
                    ref = td.distance(records[i]["fields"], records[j]["fields"], schema, g)
                    got = sa.pair_distance(records[i]["fields"], records[j]["fields"], schema, gate_cost=g)
                    self.assertAlmostEqual(got["d_obs"], ref["d_obs"], places=9)
                    self.assertAlmostEqual(got["coverage"], ref["coverage"], places=9)
                    self.assertAlmostEqual(got["bounds"][0], ref["bounds"][0], places=9)
                    self.assertAlmostEqual(got["bounds"][1], ref["bounds"][1], places=9)

    def test_run_analysis_deterministic_and_coherent_on_real_data(self):
        r1 = sa.run_analysis(HERE, mc_draws=40, seed=42)
        r2 = sa.run_analysis(HERE, mc_draws=40, seed=42)
        self.assertEqual(r1, r2)
        self.assertEqual(r1["meta"]["config_count"], 52)
        self.assertEqual(r1["meta"]["pair_count"], 1326)
        self.assertGreater(r1["clustering"]["cophenetic_r_all52"], 0.8)
        self.assertEqual(len(r1["perturbations"]["leave_one_group_out"]), 9)
        self.assertEqual(len(r1["facet_experiments"]), 4)
        self.assertIsNotNone(r1["clustering"]["core_subclusters"])


# --------------------------------------------------------------------------------------
# 1. Distance-matrix invariants and gate cost
# --------------------------------------------------------------------------------------

class PairDistanceSyntheticTests(unittest.TestCase):
    def setUp(self):
        self.schema = synthetic_schema()

    def test_identical_records_have_zero_distance_full_coverage(self):
        f = base_fields()
        r = sa.pair_distance(f, copy.deepcopy(f), self.schema)
        self.assertAlmostEqual(r["d_obs"], 0.0, places=12)
        self.assertAlmostEqual(r["coverage"], 1.0, places=12)
        self.assertAlmostEqual(r["bounds"][0], 0.0, places=12)
        self.assertAlmostEqual(r["bounds"][1], 0.0, places=12)

    def test_hand_computed_distance_and_bounds(self):
        # Group A: X differs (1.0), Y {y1} vs {y1,y2} -> jaccard diff 0.5 => group mean 0.75
        # Group B/C identical => 0. Equal group weight 1/3 => d = 0.25, coverage 1.
        left = base_fields()
        right = base_fields(X=known("x2"), Y=known(["y1", "y2"]))
        r = sa.pair_distance(left, right, self.schema)
        self.assertAlmostEqual(r["d_obs"], 0.75 / 3, places=12)
        self.assertAlmostEqual(r["coverage"], 1.0, places=12)
        # Make Y unknown on one side: coverage drops by 1/6, contribution = 1/6 (X only)
        right["Y"] = unknown()
        r = sa.pair_distance(left, right, self.schema)
        self.assertAlmostEqual(r["coverage"], 1 - 1 / 6, places=12)
        self.assertAlmostEqual(r["bounds"][0], 1 / 6, places=12)
        self.assertAlmostEqual(r["bounds"][1], 1 / 6 + 1 / 6, places=12)
        self.assertAlmostEqual(r["d_obs"], (1 / 6) / (5 / 6), places=12)

    def test_all_unknown_yields_none_and_matrix_maps_to_one(self):
        left = {k: unknown() for k in base_fields()}
        right = base_fields()
        r = sa.pair_distance(left, right, self.schema)
        self.assertIsNone(r["d_obs"])
        self.assertEqual(r["coverage"], 0.0)
        self.assertEqual(tuple(r["bounds"]), (0.0, 1.0))
        dist, cov, bmin, bmax = sa.build_distance_matrix([as_record(left), as_record(right, "A02")], self.schema)
        self.assertEqual(dist[0][1], 1.0)
        self.assertEqual(dist[1][0], 1.0)
        self.assertEqual(cov[0][1], 0.0)
        self.assertEqual((bmin[0][1], bmax[0][1]), (0.0, 1.0))

    def test_gate_mismatch_cost_values_and_monotonicity(self):
        # Only the gate differs (present vs absent). Gate group contributes gw * cost with full group coverage.
        left = base_fields()
        right = base_fields(**{td.GATE: known("absent")})
        prev = -1.0
        for cost in td.GATE_COSTS:
            r = sa.pair_distance(left, right, self.schema, gate_cost=cost)
            self.assertAlmostEqual(r["coverage"], 1.0, places=12)
            self.assertAlmostEqual(r["d_obs"], cost / 3, places=12)
            self.assertGreater(r["d_obs"], prev)
            prev = r["d_obs"]
        self.assertEqual(td.GATE_COSTS, (0.5, 0.75, 1.0))
        self.assertEqual(sa.DEFAULT_GATE, 0.75)
        # Boundaries of the cost: 0 => gate is free, 1 => maximal (equivalent to a full-group mismatch)
        self.assertAlmostEqual(sa.pair_distance(left, right, self.schema, gate_cost=0.0)["d_obs"], 0.0, places=12)
        self.assertAlmostEqual(sa.pair_distance(left, right, self.schema, gate_cost=1.0)["d_obs"], 1 / 3, places=12)

    def test_gate_cost_irrelevant_when_gate_agrees_or_unknown(self):
        both_absent_l = base_fields(**{td.GATE: known("absent"), td.DEPENDENTS[0]: known("zzz")})
        both_absent_r = base_fields(**{td.GATE: known("absent")})
        gate_unknown = base_fields(**{td.GATE: unknown()})
        for left, right in ((both_absent_l, both_absent_r), (base_fields(), gate_unknown)):
            vals = {c: sa.pair_distance(left, right, self.schema, gate_cost=c) for c in td.GATE_COSTS}
            for c in td.GATE_COSTS:
                self.assertEqual(vals[c], vals[0.75])
        # Both absent: dependents ignored entirely, group fully covered with zero contribution
        r = sa.pair_distance(both_absent_l, both_absent_r, self.schema)
        self.assertAlmostEqual(r["d_obs"], 0.0, places=12)
        self.assertAlmostEqual(r["coverage"], 1.0, places=12)
        # Gate unknown: whole gate group uncovered
        r = sa.pair_distance(base_fields(), gate_unknown, self.schema)
        self.assertAlmostEqual(r["coverage"], 2 / 3, places=12)

    def test_both_present_uses_dependents_with_partial_coverage(self):
        left = base_fields()
        right = base_fields(**{td.DEPENDENTS[0]: known("b"), td.DEPENDENTS[2]: unknown()})
        r = sa.pair_distance(left, right, self.schema)
        fw = (1 / 3) / 4
        self.assertAlmostEqual(r["coverage"], 1 - fw, places=12)
        self.assertAlmostEqual(r["bounds"][0], fw * 1.0, places=12)
        self.assertAlmostEqual(r["d_obs"], fw / (1 - fw), places=12)

    def test_matches_trial_distance_on_synthetic_pairs(self):
        variants = [
            base_fields(),
            base_fields(X=known("x2")),
            base_fields(**{td.GATE: known("absent")}),
            base_fields(Y=unknown(), **{td.DEPENDENTS[1]: known(["s1", "s2"])}),
            base_fields(**{td.GATE: unknown(), "F01": absent()}),
        ]
        for a, b in itertools.combinations(variants, 2):
            for g in td.GATE_COSTS:
                ref = td.distance(a, b, self.schema, g)
                got = sa.pair_distance(a, b, self.schema, gate_cost=g)
                self.assertAlmostEqual(got["d_obs"], ref["d_obs"], places=12)
                self.assertAlmostEqual(got["coverage"], ref["coverage"], places=12)
                self.assertAlmostEqual(got["bounds"][0], ref["bounds"][0], places=12)

    def test_matrix_symmetry_diagonal_and_ranges(self):
        recs = [
            as_record(base_fields(), "A01"),
            as_record(base_fields(X=known("x2"), Y=unknown()), "A02"),
            as_record(base_fields(**{td.GATE: known("absent")}), "B01", "B"),
            as_record(base_fields(F12=unknown(), F21=unknown(), F01=unknown()), "C01", "C"),
        ]
        dist, cov, bmin, bmax = sa.build_distance_matrix(recs, self.schema)
        n = len(recs)
        for i in range(n):
            self.assertEqual(dist[i][i], 0.0)
            for j in range(n):
                self.assertEqual(dist[i][j], dist[j][i])
                self.assertEqual(cov[i][j], cov[j][i])
                self.assertTrue(0.0 <= dist[i][j] <= 1.0)
                self.assertTrue(0.0 <= cov[i][j] <= 1.0 + EPS)
                if i != j:
                    self.assertLessEqual(bmin[i][j], dist[i][j] + EPS)
                    self.assertLessEqual(dist[i][j], bmax[i][j] + EPS)

    def test_group_weights_equal_reproduce_default_and_invariance_to_scale(self):
        left, right = base_fields(), base_fields(X=known("x2"), **{td.GATE: known("absent")})
        ref = sa.pair_distance(left, right, self.schema)
        for scale in (1.0, 3.0, 0.01):
            got = sa.pair_distance(left, right, self.schema, group_weights={g: scale for g in "ABC"})
            self.assertAlmostEqual(got["d_obs"], ref["d_obs"], places=12)
            self.assertAlmostEqual(got["coverage"], ref["coverage"], places=12)

    def test_zero_and_negative_weights(self):
        left, right = base_fields(), base_fields(X=known("x2"))
        r = sa.pair_distance(left, right, self.schema, group_weights={"A": 0, "B": 0, "C": 0})
        self.assertEqual(r, {"d_obs": None, "coverage": 0.0, "bounds": (0.0, 1.0)})
        # Negative weights are clamped to 0
        r_neg = sa.pair_distance(left, right, self.schema, group_weights={"A": -5, "B": 1, "C": 1})
        r_zero = sa.pair_distance(left, right, self.schema, group_weights={"A": 0, "B": 1, "C": 1})
        self.assertEqual(r_neg, r_zero)
        # Missing keys default to weight 0
        self.assertEqual(sa.pair_distance(left, right, self.schema, group_weights={"B": 1, "C": 1}), r_zero)

    def test_leave_one_group_out_drops_exactly_that_group(self):
        # Difference only lives in group A => dropping A yields 0, dropping B or C amplifies to 0.5*...
        left, right = base_fields(), base_fields(X=known("x2"))
        full = sa.pair_distance(left, right, self.schema)["d_obs"]
        self.assertAlmostEqual(full, (0.5) / 3, places=12)
        drop_a = sa.pair_distance(left, right, self.schema, group_weights={"A": 0, "B": 1, "C": 1})
        self.assertAlmostEqual(drop_a["d_obs"], 0.0, places=12)
        self.assertAlmostEqual(drop_a["coverage"], 1.0, places=12)
        for g in ("B", "C"):
            w = {"A": 1, "B": 1, "C": 1, g: 0}
            self.assertAlmostEqual(sa.pair_distance(left, right, self.schema, group_weights=w)["d_obs"], 0.25, places=12)
        # Only-A weight isolates that group's mean field difference
        only_a = sa.pair_distance(left, right, self.schema, group_weights={"A": 1})
        self.assertAlmostEqual(only_a["d_obs"], 0.5, places=12)

    def test_loo_coverage_renormalises_over_remaining_groups(self):
        left = base_fields(F01=unknown(), F12=unknown(), F21=unknown())
        right = base_fields(X=known("x2"))
        full = sa.pair_distance(left, right, self.schema)
        self.assertAlmostEqual(full["coverage"], 2 / 3, places=12)
        drop_c = sa.pair_distance(left, right, self.schema, group_weights={"A": 1, "B": 1})
        self.assertAlmostEqual(drop_c["coverage"], 1.0, places=12)
        # Dropping the fully unknown group does not change the observed distance (renormalised)
        self.assertAlmostEqual(drop_c["d_obs"], full["d_obs"], places=12)


# --------------------------------------------------------------------------------------
# --with-facets
# --------------------------------------------------------------------------------------

class FacetDistanceTests(unittest.TestCase):
    def setUp(self):
        self.schema = synthetic_schema()
        self.fmap = {f["id"]: f for f in self.schema["fields"]}

    def fd(self, fid, x, y, mode):
        return sa.field_diff_with_facets(self.fmap[fid], x, y, mode)

    def test_unknown_returns_none_any_mode(self):
        for mode in (None, "f01", "f12", "f21", "all"):
            self.assertIsNone(self.fd("F12", unknown(), known("budget", {"hard_stop": []}), mode))

    def test_no_mode_equals_base_field_diff(self):
        x = known("budget", {"hard_stop": ["a"]})
        y = known("other", {"hard_stop": ["b"]})
        self.assertEqual(self.fd("F12", x, y, None), td.field_diff(self.fmap["F12"], x, y))

    def test_f12_hard_stop_blend(self):
        x = known("budget", {"hard_stop": ["a", "b"]})
        y = known("budget", {"hard_stop": ["b", "c"]})
        # base 0, jaccard diff = 1 - 1/3
        self.assertAlmostEqual(self.fd("F12", x, y, "f12"), 0.5 * (2 / 3), places=12)
        self.assertAlmostEqual(self.fd("F12", x, y, "all"), 0.5 * (2 / 3), places=12)
        # Inactive mode for this field => base only
        self.assertEqual(self.fd("F12", x, y, "f01"), 0.0)
        self.assertEqual(self.fd("F12", x, y, "f21"), 0.0)
        # Both empty facet sets => jaccard 0
        e = known("budget", {"hard_stop": []})
        self.assertEqual(self.fd("F12", e, e, "f12"), 0.0)
        # Non-list facet => fallback to base
        bad = known("other", {"hard_stop": None})
        self.assertEqual(self.fd("F12", x, bad, "f12"), 1.0)

    def test_f01_secondary_modes_blend(self):
        x = known("model_loop", {"secondary_modes": ["plan"]})
        y = known("workflow", {"secondary_modes": []})
        self.assertAlmostEqual(self.fd("F01", x, y, "f01"), 0.7 * 1.0 + 0.3 * 1.0, places=12)
        y2 = known("model_loop", {"secondary_modes": ["plan", "review"]})
        self.assertAlmostEqual(self.fd("F01", x, y2, "f01"), 0.3 * 0.5, places=12)
        no_facets = known("model_loop")
        self.assertEqual(self.fd("F01", x, no_facets, "f01"), 0.0)

    def test_f21_default_subkeys_average_only_shared(self):
        x = known("ask", {"default_edit": "ask", "default_command": "deny", "default_network": None})
        y = known("ask", {"default_edit": "ask", "default_command": "ask", "default_network": "ask"})
        # Shared non-null keys: edit (same), command (diff) => mean 0.5; base 0 => 0.25
        self.assertAlmostEqual(self.fd("F21", x, y, "f21"), 0.25, places=12)
        none_shared = known("deny", {})
        self.assertEqual(self.fd("F21", x, none_shared, "f21"), 1.0)

    def test_facet_values_bounded_and_only_touch_focus_fields(self):
        x = known("v1", {"hard_stop": ["a"], "secondary_modes": ["p"], "default_edit": "ask"})
        y = known("v2", {"hard_stop": ["b"], "secondary_modes": ["q"], "default_edit": "deny"})
        for fid in ("F01", "F12", "F21", "X"):
            for mode in (None, "f01", "f12", "f21", "all"):
                d = self.fd(fid, x, y, mode)
                self.assertTrue(0.0 <= d <= 1.0)
        for mode in ("f01", "f12", "f21", "all"):
            self.assertEqual(self.fd("X", known("x1", {"hard_stop": ["a"]}), known("x1", {"hard_stop": ["b"]}), mode), 0.0)

    def test_facet_matrix_preserves_coverage_and_none_mode_equals_baseline(self):
        recs = [
            as_record(base_fields(), "A01"),
            as_record(base_fields(F12=known("budget", {"hard_stop": ["t"]})), "A02"),
            as_record(base_fields(F01=known("model_loop", {"secondary_modes": ["x"]}), Y=unknown()), "A03"),
        ]
        base = sa.build_distance_matrix(recs, self.schema)
        self.assertEqual(sa.build_distance_matrix(recs, self.schema, facet_mode=None), base)
        for mode in ("f01", "f12", "f21", "all"):
            dist, cov, _, _ = sa.build_distance_matrix(recs, self.schema, facet_mode=mode)
            self.assertEqual(cov, base[1])
            for i in range(3):
                self.assertEqual(dist[i][i], 0.0)
                for j in range(3):
                    self.assertEqual(dist[i][j], dist[j][i])
        # A01 vs A02 differ only in F12.hard_stop -> only f12/all moves the distance
        f12 = sa.build_distance_matrix(recs, self.schema, facet_mode="f12")[0]
        f01 = sa.build_distance_matrix(recs, self.schema, facet_mode="f01")[0]
        self.assertEqual(base[0][0][1], 0.0)
        self.assertAlmostEqual(f12[0][1], (1 / 3) * (1 / 3) * 0.5, places=12)
        self.assertEqual(f01[0][1], 0.0)


# --------------------------------------------------------------------------------------
# 2. UPGMA / silhouette / ARI edge cases
# --------------------------------------------------------------------------------------

class ClusteringEdgeCaseTests(unittest.TestCase):
    def test_single_point(self):
        merges, coph = sa.upgma_clustering([[0.0]])
        self.assertEqual(merges, [])
        self.assertEqual(coph, [[0.0]])
        labels, groups = sa.cut_upgma(1, merges, 1)
        self.assertEqual((labels, groups), ([0], [[0]]))
        self.assertEqual(sa.silhouette_score([[0.0]], labels), 0.0)
        self.assertEqual(sa.adjusted_rand_index([0], [5]), 1.0)
        self.assertEqual(sa.adjusted_rand_index([], []), 1.0)

    def test_two_points(self):
        merges, coph = sa.upgma_clustering([[0.0, 0.4], [0.4, 0.0]])
        self.assertEqual(merges, [{"id": 2, "left": 0, "right": 1, "height": 0.4, "members": [0, 1]}])
        self.assertEqual(coph, [[0.0, 0.4], [0.4, 0.0]])
        self.assertEqual(sa.cut_upgma(2, merges, 2), ([0, 1], [[0], [1]]))
        self.assertEqual(sa.cut_upgma(2, merges, 1), ([0, 0], [[0, 1]]))
        # Two singletons => silhouette 0 by convention
        self.assertEqual(sa.silhouette_score([[0.0, 0.4], [0.4, 0.0]], [0, 1]), 0.0)

    def test_invalid_k_raises(self):
        merges, _ = sa.upgma_clustering([[0.0, 1.0], [1.0, 0.0]])
        for k in (0, -1, 3):
            with self.assertRaises(ValueError):
                sa.cut_upgma(2, merges, k)

    def test_all_identical_points_deterministic_tie_breaking(self):
        n = 5
        dist = [[0.0] * n for _ in range(n)]
        merges, coph = sa.upgma_clustering(dist)
        self.assertEqual(len(merges), n - 1)
        self.assertTrue(all(m["height"] == 0.0 for m in merges))
        # Ties are resolved by the lexicographically smallest (cluster id) pair
        self.assertEqual([(m["left"], m["right"]) for m in merges], [(0, 1), (2, 3), (4, 5), (6, 7)])
        self.assertEqual(sa.upgma_clustering(dist), (merges, coph))
        self.assertIsNone(sa.pearson(sa.upper_triangle(dist), sa.upper_triangle(coph)))
        for k in range(1, n + 1):
            labels, groups = sa.cut_upgma(n, merges, k)
            self.assertEqual(len(groups), k)
            self.assertEqual(sorted(i for g in groups for i in g), list(range(n)))
            self.assertEqual(sa.silhouette_score(dist, labels), 0.0)

    def test_single_cluster_and_all_singletons_silhouette(self):
        dist, _ = block_matrix([2, 2], 0.1, {(0, 1): 0.9})
        self.assertEqual(sa.silhouette_score(dist, [0, 0, 0, 0]), 0.0)
        self.assertEqual(sa.silhouette_score(dist, [0, 1, 2, 3]), 0.0)

    def test_silhouette_bounds_and_bad_partition_negative(self):
        dist, truth = block_matrix([2, 2], 0.1, {(0, 1): 0.9})
        good = sa.silhouette_score(dist, truth)
        bad = sa.silhouette_score(dist, [0, 1, 0, 1])
        self.assertTrue(-1.0 <= bad < 0.0 < good <= 1.0)
        # a_i = 0.9, b_i = (0.1 + 0.9) / 2 = 0.5 -> (0.5 - 0.9) / 0.9
        self.assertAlmostEqual(bad, (0.5 - 0.9) / 0.9, places=12)

    def test_three_separable_clusters(self):
        dist, truth = block_matrix([3, 2, 3], 0.1, {(0, 1): 0.5, (0, 2): 0.9, (1, 2): 0.9})
        merges, coph = sa.upgma_clustering(dist)
        heights = [m["height"] for m in merges]
        self.assertEqual(heights, sorted(heights))  # UPGMA heights are monotone
        self.assertEqual(merges[-1]["members"], list(range(8)))
        labels3, groups3 = sa.cut_upgma(8, merges, 3)
        self.assertEqual(groups3, [[0, 1, 2], [3, 4], [5, 6, 7]])
        self.assertAlmostEqual(sa.adjusted_rand_index(labels3, truth), 1.0, places=12)
        self.assertGreater(sa.silhouette_score(dist, labels3), 0.7)
        # k=2 joins the two closest blocks (0 & 1)
        _, groups2 = sa.cut_upgma(8, merges, 2)
        self.assertEqual(groups2, [[0, 1, 2, 3, 4], [5, 6, 7]])
        self.assertAlmostEqual(merges[-2]["height"], 0.5, places=12)
        self.assertAlmostEqual(merges[-1]["height"], 0.9, places=12)
        # Cophenetic matrix is ultrametric and symmetric
        n = 8
        for i, j, k in itertools.product(range(n), repeat=3):
            self.assertLessEqual(coph[i][j], max(coph[i][k], coph[k][j]) + EPS)
        for i in range(n):
            self.assertEqual(coph[i][i], 0.0)
            for j in range(n):
                self.assertEqual(coph[i][j], coph[j][i])
        self.assertGreater(sa.pearson(sa.upper_triangle(dist), sa.upper_triangle(coph)), 0.99)

    def test_upgma_average_linkage_height(self):
        # 0,1 merge at 0.2; then {0,1} vs 2 is average of 0.6 and 1.0 = 0.8
        dist = [[0.0, 0.2, 0.6], [0.2, 0.0, 1.0], [0.6, 1.0, 0.0]]
        merges, coph = sa.upgma_clustering(dist)
        self.assertAlmostEqual(merges[0]["height"], 0.2, places=12)
        self.assertAlmostEqual(merges[1]["height"], 0.8, places=12)
        self.assertEqual((merges[1]["left"], merges[1]["right"]), (2, 3))
        self.assertAlmostEqual(coph[0][2], 0.8, places=12)
        self.assertAlmostEqual(coph[1][2], 0.8, places=12)

    def test_ari_known_values_and_invariances(self):
        self.assertAlmostEqual(sa.adjusted_rand_index([0, 0, 1, 1], [1, 1, 0, 0]), 1.0, places=12)
        self.assertAlmostEqual(sa.adjusted_rand_index([0, 0, 1, 1], [0, 1, 0, 1]), -0.5, places=12)
        a = [0, 0, 0, 1, 1, 2, 2, 2]
        b = [0, 0, 1, 1, 1, 2, 2, 0]
        ab = sa.adjusted_rand_index(a, b)
        self.assertAlmostEqual(ab, sa.adjusted_rand_index(b, a), places=12)
        relabel = {0: "z", 1: "y", 2: "x"}
        self.assertAlmostEqual(ab, sa.adjusted_rand_index([relabel[x] for x in a], b), places=12)
        self.assertLess(ab, 1.0)
        self.assertGreaterEqual(ab, -1.0)
        # Hand-computed: nij pairs = C(2,2)+C(1,2)+C(2,2)+C(2,2)+... see contingency
        # contingency: (0,0)=2,(0,1)=1,(1,1)=2,(2,2)=2,(2,0)=1 -> sum_nij=3
        # a sizes 3,2,3 -> 3+1+3=7 ; b sizes 3,3,2 -> 3+3+1=7 ; total=28
        exp = 7 * 7 / 28
        self.assertAlmostEqual(ab, (3 - exp) / (7 - exp), places=12)

    def test_ari_degenerate_partitions_return_zero(self):
        # Both trivial (one cluster) or both all-singleton: denominator vanishes => 0.0 by convention
        self.assertEqual(sa.adjusted_rand_index([0, 0, 0], [1, 1, 1]), 0.0)
        self.assertEqual(sa.adjusted_rand_index([0, 1, 2], [2, 1, 0]), 0.0)
        # One trivial vs informative partition => 0 (expected index equals index)
        self.assertAlmostEqual(sa.adjusted_rand_index([0, 0, 0, 0], [0, 0, 1, 1]), 0.0, places=12)

    def test_pearson_and_upper_triangle(self):
        self.assertIsNone(sa.pearson([], []))
        self.assertIsNone(sa.pearson([1.0], [2.0]))
        self.assertIsNone(sa.pearson([1.0, 1.0], [1.0, 2.0]))
        self.assertAlmostEqual(sa.pearson([1, 2, 3], [3, 2, 1]), -1.0, places=12)
        self.assertAlmostEqual(sa.pearson([1, 2, 3], [2, 4, 6]), 1.0, places=12)
        mat = [[0, 1, 2], [1, 0, 3], [2, 3, 0]]
        self.assertEqual(sa.upper_triangle(mat), [1, 2, 3])
        self.assertEqual(sa.upper_triangle([[0]]), [])

    def test_top_k_neighbours_tie_breaking_and_exclusion(self):
        dist = [[0.0, 0.5, 0.5, 0.1], [0.5, 0.0, 0.2, 0.5], [0.5, 0.2, 0.0, 0.5], [0.1, 0.5, 0.5, 0.0]]
        top = sa.top_k_neighbours(dist, 3)
        self.assertEqual(top[0], [3, 1, 2])
        self.assertEqual(top[1], [2, 0, 3])
        for i, row in enumerate(top):
            self.assertNotIn(i, row)
        self.assertEqual(sa.top_k_neighbours(dist, 10)[0], [3, 1, 2])
        # Float noise below 1e-12 is treated as a tie and resolved by index
        noisy = [[0.0, 0.3 + 1e-14, 0.3], [0.3 + 1e-14, 0.0, 0.1], [0.3, 0.1, 0.0]]
        self.assertEqual(sa.top_k_neighbours(noisy, 1)[0], [1])


# --------------------------------------------------------------------------------------
# 3. cluster_signature and missing-data diagnostics
# --------------------------------------------------------------------------------------

class ClusterSignatureTests(unittest.TestCase):
    def setUp(self):
        self.schema = synthetic_schema()

    def test_enriched_token_and_absent_label(self):
        recs = [
            as_record(base_fields(X=known("x2"), Y=absent([])), "A01"),
            as_record(base_fields(X=known("x2"), Y=absent([])), "A02"),
            as_record(base_fields(X=known("x1")), "A03"),
            as_record(base_fields(X=known("x1")), "A04"),
        ]
        sig = sa.cluster_signature([0, 1], recs, self.schema, top_n=10)
        labels = {s["label"] for s in sig}
        self.assertIn("X=X two", labels)
        self.assertIn("Y=已知不存在", labels)
        for s in sig:
            self.assertGreaterEqual(s["in_rate"], 0.6)
            self.assertGreaterEqual(s["lift"], 0.30)
            self.assertAlmostEqual(s["lift"], round(s["in_rate"] - s["out_rate"], 3), places=3)
        # Sorted by (-lift, -in_rate, field, token)
        keys = [(-s["lift"], -s["in_rate"], s["field"], s["token"]) for s in sig]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(sa.cluster_signature([0, 1], recs, self.schema, top_n=1)), 1)

    def test_whole_population_and_high_missing(self):
        recs = [as_record(base_fields(), f"A0{i}") for i in range(3)]
        self.assertEqual(sa.cluster_signature([0, 1, 2], recs, self.schema), [])
        # In-group values fully unknown for X => X cannot yield a signature even if out-group differs
        recs = [
            as_record(base_fields(X=unknown()), "A01"),
            as_record(base_fields(X=unknown()), "A02"),
            as_record(base_fields(X=known("x1")), "A03"),
        ]
        self.assertFalse(any(s["field"] == "X" for s in sa.cluster_signature([0, 1], recs, self.schema)))
        # Out-group fully unknown => no comparison possible either
        recs = [
            as_record(base_fields(X=known("x2")), "A01"),
            as_record(base_fields(X=unknown()), "A02"),
        ]
        self.assertFalse(any(s["field"] == "X" for s in sa.cluster_signature([0], recs, self.schema)))

    def test_low_variance_field_never_signature(self):
        # Every config shares identical values => lift 0 for every token => no signatures
        recs = [as_record(base_fields(), f"A0{i}") for i in range(5)]
        self.assertEqual(sa.cluster_signature([0, 1], recs, self.schema), [])

    def test_missing_rate_reduces_in_rate_denominator(self):
        # 2 of 3 in-group known with token, 1 unknown => in_rate 1.0 (unknowns excluded)
        recs = [
            as_record(base_fields(X=known("x2")), "A01"),
            as_record(base_fields(X=known("x2")), "A02"),
            as_record(base_fields(X=unknown()), "A03"),
            as_record(base_fields(X=known("x1")), "A04"),
        ]
        sig = [s for s in sa.cluster_signature([0, 1, 2], recs, self.schema) if s["field"] == "X"]
        self.assertEqual(len(sig), 1)
        self.assertEqual((sig[0]["in_rate"], sig[0]["out_rate"], sig[0]["lift"]), (1.0, 0.0, 1.0))

    def test_known_count_counts_only_known_statuses(self):
        f = base_fields(X=unknown(), Y=absent([]), F01={"status": "not_applicable", "value": None})
        self.assertEqual(as_record(f)["known_count"], len(f) - 2)
        self.assertEqual(sa.KNOWN, ("known", "known_absent"))


# --------------------------------------------------------------------------------------
# Closed-core stratification helpers
# --------------------------------------------------------------------------------------

class ClosedCoreStratificationTests(unittest.TestCase):
    def test_closed_and_closed_core_predicates(self):
        src = lambda url, loc="": {"evidence_kind": "source_path", "source_url": url, "locator": loc}
        doc = {"evidence_kind": "official_doc", "source_url": "https://example.com/docs"}
        no_src = {"evidence": [doc]}
        code_src = {"evidence": [src("https://github.com/o/r/blob/main/src/loop.ts")]}
        doc_only_src = {"evidence": [src("https://github.com/o/r/blob/main/CHANGELOG.md")]}
        self.assertTrue(vd.is_closed_config(no_src))
        self.assertTrue(vd.is_closed_core_config(no_src))
        self.assertFalse(vd.is_closed_config(code_src))
        self.assertFalse(vd.is_closed_core_config(code_src))
        # A source_path card pointing only at docs counts as open for the 14-config cohort, closed for the core
        self.assertFalse(vd.is_closed_config(doc_only_src))
        self.assertTrue(vd.is_closed_core_config(doc_only_src))
        # Explicit visibility overrides evidence inference
        self.assertTrue(vd.is_closed_core_config({**code_src, "core_source_visibility": "closed"}))
        self.assertFalse(vd.is_closed_core_config({**no_src, "core_source_visibility": "open"}))
        for bad in (None, [], "x"):
            self.assertFalse(vd.is_closed_config(bad))
            self.assertFalse(vd.is_closed_core_config(bad))


# --------------------------------------------------------------------------------------
# 4. Real 52-config dataset: read-only regression invariants
# --------------------------------------------------------------------------------------

class RealDatasetRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot_tree(HERE)
        cls.schema, cls.records = sa.load_adjudicated_dataset(HERE)
        cls.mats = {g: sa.build_distance_matrix(cls.records, cls.schema, gate_cost=g) for g in td.GATE_COSTS}
        cls.base = cls.mats[sa.DEFAULT_GATE]
        cls.result = sa.run_analysis(HERE, mc_draws=8, seed=7)
        cls.after = snapshot_tree(HERE)

    def test_no_write_side_effects(self):
        self.assertEqual(self.before, self.after)

    def test_loaded_dataset_shape(self):
        self.assertEqual(len(self.records), 52)
        ids = [r["id"] for r in self.records]
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), 52)
        self.assertEqual(len(self.schema["groups"]), 9)
        field_ids = {f["id"] for f in self.schema["fields"]}
        for r in self.records:
            self.assertEqual(r["code"], r["id"].split("__")[0])
            self.assertIn(r["cat"], "ABCD")
            self.assertTrue(field_ids <= set(r["fields"]))
            self.assertEqual(r["known_count"], sum(1 for v in r["fields"].values() if v["status"] in sa.KNOWN))
            self.assertIsInstance(r["closed"], bool)
            self.assertIsInstance(r["closed_core"], bool)

    def test_reload_is_deterministic(self):
        schema2, records2 = sa.load_adjudicated_dataset(HERE)
        self.assertEqual(digest(records2), digest(self.records))
        self.assertEqual(sa.build_distance_matrix(records2, schema2), self.base)

    def test_matrix_invariants(self):
        dist, cov, bmin, bmax = self.base
        n = 52
        for i in range(n):
            self.assertEqual(dist[i][i], 0.0)
            for j in range(i + 1, n):
                self.assertEqual(dist[i][j], dist[j][i])
                self.assertEqual(cov[i][j], cov[j][i])
                self.assertTrue(0.0 <= dist[i][j] <= 1.0)
                self.assertTrue(0.0 < cov[i][j] <= 1.0 + EPS)
                self.assertTrue(-EPS <= bmin[i][j] <= dist[i][j] + EPS)
                self.assertTrue(dist[i][j] - EPS <= bmax[i][j] <= 1.0 + EPS)

    def test_gate_cost_monotone_and_only_touches_f25_mismatches(self):
        lo, mid, hi = (self.mats[g][0] for g in td.GATE_COSTS)
        covs = [self.mats[g][1] for g in td.GATE_COSTS]
        self.assertEqual(covs[0], covs[1])
        self.assertEqual(covs[1], covs[2])
        gate = sa.GATE
        changed = mismatched = 0
        for i in range(52):
            for j in range(i + 1, 52):
                self.assertLessEqual(lo[i][j], mid[i][j] + EPS)
                self.assertLessEqual(mid[i][j], hi[i][j] + EPS)
                gi, gj = self.records[i]["fields"][gate], self.records[j]["fields"][gate]
                mm = gi["status"] in sa.KNOWN and gj["status"] in sa.KNOWN and \
                    (gi["value"] == "present") != (gj["value"] == "present")
                mismatched += mm
                if abs(hi[i][j] - lo[i][j]) > EPS:
                    changed += 1
                    self.assertTrue(mm)
                elif not mm:
                    self.assertAlmostEqual(lo[i][j], hi[i][j], places=12)
        self.assertEqual(changed, mismatched)
        self.assertEqual(self.result["perturbations"]["gate_cost"]["f25_mismatched_pairs"], mismatched)

    def test_meta_and_closed_stratification_consistent(self):
        meta = self.result["meta"]
        closed = sum(1 for r in self.records if r["closed"])
        self.assertEqual(meta["closed_count"], closed)
        self.assertEqual(meta["open_count"], 52 - closed)
        self.assertEqual(meta["codebook_version"], self.schema["schema_version"])
        self.assertEqual((meta["mc_draws"], meta["seed"]), (8, 7))
        cs = self.result["cohort_stats"]
        self.assertEqual(cs["all"]["pairs"], 1326)
        self.assertEqual(cs["open_open"]["pairs"] + cs["open_closed"]["pairs"] + cs["closed_closed"]["pairs"], 1326)
        self.assertEqual(cs["closed_closed"]["pairs"], closed * (closed - 1) // 2)
        self.assertEqual(cs["open_closed"]["pairs"], closed * (52 - closed))
        for row in cs.values():
            self.assertLessEqual(row["d_obs_min"], row["d_obs_median"])
            self.assertLessEqual(row["d_obs_median"], row["d_obs_max"])
            self.assertTrue(0.0 <= row["cov_min"] <= row["cov_median"] <= 1.0)
        # closed_core flags agree with the config files
        for r in self.records:
            cfg = json.loads((HERE / "data" / "configs" / f"{r['id']}.json").read_text(encoding="utf-8"))
            self.assertEqual(r["closed"], vd.is_closed_config(cfg))
            self.assertEqual(r["closed_core"], vd.is_closed_core_config(cfg))
        self.assertGreaterEqual(sum(r["closed_core"] for r in self.records), 1)
        ub = self.result["perturbations"]["unknown_bounds"]
        self.assertEqual(ub["unambiguous_top1_open"] + ub["unambiguous_top1_closed"], ub["unambiguous_top1_all"])

    def test_loo_rows_match_direct_recomputation(self):
        rows = self.result["perturbations"]["leave_one_group_out"]
        self.assertEqual({r["dropped_group"] for r in rows}, {g["id"] for g in self.schema["groups"]})
        self.assertEqual([r["spearman_vs_full"] for r in rows], sorted(r["spearman_vs_full"] for r in rows))
        base_vec = sa.upper_triangle(self.base[0])
        base_top1 = [r[0] for r in sa.top_k_neighbours(self.base[0], 1)]
        for row in rows:
            self.assertTrue(-1.0 <= row["spearman_vs_full"] <= 1.0)
            self.assertTrue(0.0 <= row["top1_same_rate"] <= 1.0)
            self.assertLessEqual(row["cluster_ari"], 1.0)
            self.assertAlmostEqual(row["top1_same_rate"], round(row["top1_same_count"] / 52, 4), places=9)
        # Recompute one row directly
        row = rows[0]
        gw = {g["id"]: (0.0 if g["id"] == row["dropped_group"] else 1.0) for g in self.schema["groups"]}
        d_sub = sa.build_distance_matrix(self.records, self.schema, group_weights=gw)[0]
        self.assertEqual(round(td.spearman(base_vec, sa.upper_triangle(d_sub)), 4), row["spearman_vs_full"])
        sub_top1 = [r[0] for r in sa.top_k_neighbours(d_sub, 1)]
        self.assertEqual(sum(a == b for a, b in zip(sub_top1, base_top1)), row["top1_same_count"])

    def test_facet_experiments_consistent(self):
        modes = [f["mode"] for f in self.result["facet_experiments"]]
        self.assertEqual(modes, ["f12", "f01", "f21", "all"])
        base_cov = self.base[1]
        for exp in self.result["facet_experiments"]:
            fd, fcov, _, _ = sa.build_distance_matrix(self.records, self.schema, facet_mode=exp["mode"])
            self.assertEqual(fcov, base_cov)
            self.assertTrue(0.0 <= exp["mean_abs_shift"] <= exp["max_abs_shift"] <= 1.0)
            self.assertTrue(0 <= exp["top1_flips"] <= 52)
            self.assertLessEqual(exp["cluster_ari"], 1.0)
            self.assertLessEqual(len(exp["largest_shifts"]), 5)
            for i in range(52):
                self.assertEqual(fd[i][i], 0.0)
                for j in range(i + 1, 52):
                    self.assertEqual(fd[i][j], fd[j][i])
                    self.assertTrue(0.0 <= fd[i][j] <= 1.0)

    def test_clustering_outputs_consistent(self):
        cl = self.result["clustering"]
        self.assertEqual([r["k"] for r in cl["k_evaluations"]], list(range(2, 9)))
        for row in cl["k_evaluations"]:
            self.assertEqual(sum(row["sizes"]), 52)
            self.assertEqual(len(row["sizes"]), row["k"])
            self.assertTrue(-1.0 <= row["silhouette"] <= 1.0)
            self.assertLessEqual(row["ari_vs_category"], 1.0)
        best = max((r for r in cl["k_evaluations"] if 4 <= r["k"] <= 7), key=lambda r: r["silhouette"])
        self.assertEqual(cl["selected_k"], best["k"])
        fams = cl["families"]
        self.assertEqual(len(fams), cl["selected_k"])
        codes = [c for f in fams for c in f["codes"]]
        self.assertEqual(sorted(codes), sorted(r["code"] for r in self.records))
        self.assertTrue(-1.0 <= cl["cophenetic_r_all52"] <= 1.0)
        self.assertLessEqual(cl["open38_vs_all52_ari"], 1.0)
        sub = cl["core_subclusters"]
        self.assertEqual(sub["parent_size"], max(f["size"] for f in fams))
        self.assertEqual(sum(s["size"] for s in sub["subfamilies"]), sub["parent_size"])
        # UPGMA on the real matrix: monotone heights & deterministic
        merges, coph = sa.upgma_clustering(self.base[0])
        heights = [m["height"] for m in merges]
        self.assertTrue(all(a <= b + EPS for a, b in zip(heights, heights[1:])))
        self.assertEqual(sa.upgma_clustering(self.base[0]), (merges, coph))
        self.assertEqual(round(sa.pearson(sa.upper_triangle(self.base[0]), sa.upper_triangle(coph)), 4),
                         cl["cophenetic_r_all52"])

    def test_monte_carlo_seeded_reproducible_and_json_serialisable(self):
        again = sa.run_analysis(HERE, mc_draws=8, seed=7)
        self.assertEqual(digest(again), digest(self.result))
        mc = self.result["perturbations"]["weight_monte_carlo"]
        self.assertEqual(mc["draws"], 8)
        self.assertTrue(mc["spearman_min"] <= mc["spearman_p05"] <= mc["spearman_median"] <= 1.0)
        self.assertTrue(0.0 <= mc["mean_top1_stability"] <= 1.0)
        self.assertTrue(0.0 <= mc["mean_top3_retention"] <= 1.0)
        json.dumps(self.result, ensure_ascii=False)
        self.assertFalse(math.isnan(mc["spearman_median"]))


# --------------------------------------------------------------------------------------
# 5. Coding error, gate structure and missingness checks
# --------------------------------------------------------------------------------------

class QuarterGateTests(unittest.TestCase):
    """Synthetic schema: three groups of weight 1/3, so F25 alone weighs 1/12 and F26-F28 3/12."""

    def setUp(self):
        self.schema = synthetic_schema()

    def quarter(self, left, right, **kw):
        return sa.pair_distance(left, right, self.schema, gate_mode=sa.F25_QUARTER_GATE, **kw)

    def test_mismatch_keeps_a_quarter_and_removes_dependents_from_denominator(self):
        absent_gate = base_fields(**{td.GATE: known("absent")})
        r = self.quarter(base_fields(), absent_gate)
        self.assertAlmostEqual(r["d_obs"], (1 / 12) / (9 / 12), places=12)
        self.assertAlmostEqual(r["coverage"], 1.0, places=12)
        self.assertAlmostEqual(r["bounds"][0], r["d_obs"], places=12)
        self.assertAlmostEqual(r["bounds"][1], r["d_obs"], places=12)
        self.assertEqual(self.quarter(base_fields(), absent_gate, gate_cost=0.1), r)
        # A genuinely unknown field (weight 2/12) still lowers coverage over the applicable 9/12.
        absent_gate["Y"] = unknown()
        r = self.quarter(base_fields(), absent_gate)
        self.assertAlmostEqual(r["coverage"], 7 / 9, places=12)
        self.assertAlmostEqual(r["d_obs"], 1 / 7, places=12)
        self.assertAlmostEqual(r["bounds"][1], 1 / 9 + 2 / 9, places=12)

    def test_both_absent_shrinks_the_shared_agreement(self):
        left = base_fields(X=known("x2"), **{td.GATE: known("absent")})
        right = base_fields(**{td.GATE: known("absent")})
        self.assertAlmostEqual(sa.pair_distance(left, right, self.schema)["d_obs"], 1 / 6, places=12)
        self.assertAlmostEqual(self.quarter(left, right)["d_obs"], (1 / 6) / (9 / 12), places=12)

    def test_both_present_or_unknown_gate_equal_baseline(self):
        for right in (base_fields(X=known("x2"), **{td.DEPENDENTS[0]: known("b")}),
                      base_fields(X=known("x2"), **{td.GATE: unknown()})):
            self.assertEqual(self.quarter(base_fields(), right), sa.pair_distance(base_fields(), right, self.schema))

    def test_unknown_mode_rejected(self):
        with self.assertRaises(ValueError):
            sa.pair_distance(base_fields(), base_fields(), self.schema, gate_mode="typo")


class RobustnessSyntheticTests(unittest.TestCase):
    def setUp(self):
        self.schema = synthetic_schema()
        self.records = [
            as_record(base_fields(), "A01"),
            as_record(base_fields(X=known("x2")), "A02"),
            as_record(base_fields(X=known("x2"), Y=known(["y2"])), "A03"),
            as_record(base_fields(**{td.GATE: known("absent")}), "B01", "B"),
            as_record(base_fields(F01=unknown(), Y=absent([]), **{td.GATE: unknown()}), "B02", "B"),
            as_record(base_fields(F12=known("other"), **{td.DEPENDENTS[1]: known(["s1", "s2"])}), "C01", "C"),
        ]

    def dispute(self, index, field, a, b):
        return {"index": index, "field": field, "outcome": "value_differs", "a": a, "b": b}

    def test_kernel_matches_build_distance_matrix_exactly(self):
        kernel = sa.FieldCodeKernel(self.schema)
        dist, cov = kernel.matrices(kernel.encode(self.records))
        self.assertEqual((dist, cov), sa.build_distance_matrix(self.records, self.schema)[:2])
        # Pairs without any shared known field follow the same 1.0 convention.
        blank = [as_record({fid: unknown() for fid in base_fields()}), self.records[0]]
        kernel = sa.FieldCodeKernel(self.schema)
        self.assertEqual(kernel.matrices(kernel.encode(blank)), sa.build_distance_matrix(blank, self.schema)[:2])

    def test_resampling_without_real_disagreement_changes_nothing(self):
        same = self.dispute(0, "X", known("x1"), known("x1"))
        for disputes in ([], [same]):
            res = sa.coding_dispute_resampling(self.records, self.schema, disputes, n_draws=5)
            self.assertEqual(res["disputed_field_count"], len(disputes))
            for key in ("spearman_median", "spearman_p05", "spearman_min", "mean_top1_retention",
                        "mean_top3_retention", "cluster_ari_median", "cluster_ari_min"):
                self.assertEqual(res[key], 1.0, key)

    def test_resampling_picks_raw_coder_entries(self):
        disputes = [self.dispute(0, "X", known("x2"), known("x1")),
                    self.dispute(3, td.GATE, known("present"), unknown())]
        base_vec = sa.upper_triangle(sa.build_distance_matrix(self.records, self.schema)[0])
        for pick, side in ((0.0, "a"), (0.99, "b")):
            swapped = copy.deepcopy(self.records)
            for d in disputes:
                swapped[d["index"]]["fields"][d["field"]] = d[side]
            expected = td.spearman(base_vec, sa.upper_triangle(sa.build_distance_matrix(swapped, self.schema)[0]))
            with mock.patch.object(sa.random, "Random") as rng:
                rng.return_value.random.return_value = pick
                res = sa.coding_dispute_resampling(self.records, self.schema, disputes, n_draws=1)
            self.assertEqual(res["spearman_median"], round(expected, 4))
            self.assertLess(res["spearman_median"], 1.0)

    def test_resampling_is_seeded_and_leaves_records_alone(self):
        disputes = [self.dispute(i, "X", known("x1"), known("x2")) for i in range(6)]
        before = digest(self.records)
        runs = [sa.coding_dispute_resampling(self.records, self.schema, disputes, n_draws=7, seed=s) for s in (1, 1, 2)]
        self.assertEqual(runs[0], runs[1])
        self.assertNotEqual({**runs[0], "seed": None}, {**runs[2], "seed": None})
        self.assertEqual(digest(self.records), before)
        with self.assertRaises(ValueError):
            sa.coding_dispute_resampling(self.records, self.schema, disputes, n_draws=0)

    def test_mask_transplant_hand_computed(self):
        # The open configs differ only in X; the single closed config does not disclose X.
        opened = [as_record(base_fields(X=known(x)), f"A0{i}") for i, x in enumerate(("x1", "x2", "x1", "x2"))]
        closed = as_record(base_fields(X=unknown()), "B01", "B", closed=True)
        before = digest(opened)
        res = sa.closed_mask_transplant(opened + [closed], self.schema, n_draws=3)
        self.assertEqual((res["open_count"], res["closed_mask_count"], res["mask_size_range"]), (4, 1, [1, 1]))
        self.assertEqual(res["d_median_before"], round(1 / 6, 4))
        self.assertEqual((res["d_median_after"], res["share_draws_median_lower"]), (0.0, 1.0))
        self.assertEqual((res["coverage_median_before"], res["coverage_median_after"]), (1.0, round(5 / 6, 4)))
        self.assertIsNone(res["spearman_median"])  # every masked distance is 0, ranks are undefined
        # Top-1 before: 2, 3, 0, 1. After masking everything ties and the lowest index wins: 1, 0, 0, 0.
        self.assertEqual(res["mean_top1_retention"], 0.25)
        self.assertEqual(res["mean_top3_retention"], 1.0)
        self.assertEqual(digest(opened), before)

    def test_mask_transplant_null_mask_and_missing_cohorts(self):
        opened = self.records[:4]
        full = as_record(base_fields(), "B09", "B", closed=True)
        res = sa.closed_mask_transplant(opened + [full], self.schema, n_draws=2)
        self.assertEqual((res["d_median_shift"], res["share_draws_median_lower"]), (0.0, 0.0))
        self.assertEqual((res["spearman_min"], res["mean_top1_retention"], res["mean_top3_retention"]), (1.0, 1.0, 1.0))
        self.assertIsNone(sa.closed_mask_transplant(opened, self.schema, n_draws=2))
        self.assertIsNone(sa.closed_mask_transplant([opened[0], full], self.schema, n_draws=2))

    def test_category_control_ignores_other_categories(self):
        recs = [as_record(base_fields(), c, c[0], closed) for c, closed in
                (("B01", False), ("B02", False), ("B03", True), ("B04", True), ("A01", True))]
        dist = [[0.9] * 5 for _ in range(5)]
        cov = [[0.1] * 5 for _ in range(5)]
        for i, j, d, c in ((0, 1, 0.5, 1.0), (2, 3, 0.2, 0.6), (0, 2, 0.3, 0.8), (0, 3, 0.4, 0.8), (1, 2, 0.4, 0.8), (1, 3, 0.5, 0.7)):
            dist[i][j] = dist[j][i] = d
            cov[i][j] = cov[j][i] = c
        res = sa.category_visibility_control(recs, dist, cov, "B")
        self.assertEqual((res["open_count"], res["closed_count"]), (2, 2))
        self.assertEqual(res["open_open"], {"pairs": 1, "d_obs_median": 0.5, "cov_median": 1.0, "cov_min": 1.0})
        self.assertEqual(res["open_closed"], {"pairs": 4, "d_obs_median": 0.4, "cov_median": 0.8, "cov_min": 0.7})
        self.assertEqual(res["closed_closed"], {"pairs": 1, "d_obs_median": 0.2, "cov_median": 0.6, "cov_min": 0.6})
        self.assertEqual(res["closed_minus_open_d_median"], -0.3)
        empty = sa.category_visibility_control(recs, dist, cov, "D")
        self.assertEqual(empty["open_open"], {"pairs": 0, "d_obs_median": None, "cov_median": None, "cov_min": None})
        self.assertIsNone(empty["closed_minus_open_d_median"])


class RobustnessRealDataTests(unittest.TestCase):
    """Default draws and seed (200 / 100 / 42); no file may change while they run."""
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.before = snapshot_tree(HERE)
        cls.schema, cls.records = sa.load_adjudicated_dataset(HERE)
        cls.disputes = sa.load_coder_disputes(HERE, cls.records, cls.schema)
        cls.result = sa.run_analysis(HERE, mc_draws=1)
        cls.after = snapshot_tree(HERE)

    def test_no_write_side_effects(self):
        self.assertEqual(self.before, self.after)

    def test_kernel_parity_on_real_records(self):
        kernel = sa.FieldCodeKernel(self.schema)
        self.assertEqual(kernel.matrices(kernel.encode(self.records)),
                         sa.build_distance_matrix(self.records, self.schema)[:2])

    def test_disputes_are_exactly_the_adjudicated_main_fields(self):
        found = {(self.records[d["index"]]["id"], d["field"]) for d in self.disputes}
        settled = {(r["id"], fid) for r in self.records for fid in json.loads(
            (HERE / "data" / "adjudications" / f"{r['id']}.json").read_text(encoding="utf-8"))["fields"]}
        self.assertEqual(len(self.disputes), 424)
        self.assertEqual(found, settled)

    def test_missing_coding_is_an_error(self):
        with self.assertRaises(RuntimeError):
            sa.load_coder_disputes(HERE, [{"id": "Z99__none"}], self.schema)

    def test_archived_release_matches_live_data_and_all_results(self):
        with archived_release() as (root, overrides):
            before = snapshot_tree(root)
            schema, records = sa.load_adjudicated_dataset(root_dir=root, path_overrides=overrides)
            self.assertEqual((schema, records), (self.schema, self.records))
            self.assertEqual(sa.load_coder_disputes(None, records, schema, root_dir=root,
                                                    path_overrides=overrides), self.disputes)
            self.assertEqual(sa.run_analysis(root_dir=root, path_overrides=overrides, mc_draws=1), self.result)
            self.assertEqual(snapshot_tree(root), before)

    def test_archived_release_rejects_changed_or_missing_coding(self):
        with archived_release() as (root, overrides):
            coding = next((root / "batches/recode-2/gpt").glob("*.json"))
            coding.write_bytes(coding.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                sa.run_analysis(root_dir=root, path_overrides=overrides, mc_draws=1)
            coding.unlink()
            with self.assertRaisesRegex(ValueError, rf"{coding.name}: cannot read file"):
                sa.run_analysis(root_dir=root, path_overrides=overrides, mc_draws=1)

    def test_archived_release_rejects_a_shortened_manifest(self):
        with archived_release() as (root, overrides):
            path = pd.manifest_path_for(root)
            manifest = json.loads(path.read_text(encoding="utf-8"))
            manifest["configs"].pop()
            manifest["counts"] = {"configs": 51, "codings": 102, "adjudications": 51}
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "counts of release"):
                sa.run_analysis(root_dir=root, path_overrides=overrides, mc_draws=1)

    def test_coding_dispute_resampling_pinned(self):
        self.assertEqual(self.result["perturbations"]["coding_dispute_resampling"], {
            "round": "recode-2", "coders": ["gpt", "gemini"], "draws": 200, "seed": 42,
            "disputed_field_count": 424, "disputed_by_outcome": {"value_differs": 366, "status_differs": 58},
            "configs_with_disputes": 52,
            "spearman_median": 0.9572, "spearman_p05": 0.9492, "spearman_min": 0.9452,
            "mean_top1_retention": 0.5922, "mean_top3_retention": 0.6348,
            "cluster_k": 4, "cluster_ari_median": 0.8195, "cluster_ari_p05": 0.608, "cluster_ari_min": 0.5368,
        })

    def test_quarter_gate_pinned(self):
        self.assertEqual(self.result["perturbations"]["gate_cost"]["f25_quarter_gate"], {
            "scenario": "f25_quarter_gate", "pairs_with_dependents_removed": 372,
            "spearman_vs_baseline": 0.997, "top1_retention": 0.9808, "top3_retention": 0.9487,
            "cluster_k": 4, "cluster_ari": 1.0,
        })

    def test_k2_silhouette_reported_without_changing_selection(self):
        cl = self.result["clustering"]
        # k=2 and k=3 score higher than the selected k=4: the selection rule only looks at 4..7.
        self.assertEqual({r["k"]: r["silhouette"] for r in cl["k_evaluations"]}, {
            2: 0.3331, 3: 0.343, 4: 0.2929, 5: 0.2561, 6: 0.2044, 7: 0.1827, 8: 0.1753})
        self.assertEqual(cl["selected_k"], 4)

    def test_published_baseline_values_unchanged(self):
        cl = self.result["clustering"]
        self.assertEqual((cl["selected_k"], cl["cophenetic_r_all52"], cl["open38_vs_all52_ari"]), (4, 0.8642, 0.9003))
        cs = self.result["cohort_stats"]
        self.assertEqual((cs["open_open"]["d_obs_median"], cs["closed_closed"]["d_obs_median"]), (0.4338, 0.3))

    def test_missingness_controls_pinned(self):
        controls = self.result["missingness_controls"]
        self.assertEqual(controls["closed_mask_transplant"], {
            "draws": 100, "seed": 42, "open_count": 38, "closed_mask_count": 14,
            "mask_size_median": 5.5, "mask_size_range": [0, 16],
            "d_median_before": 0.4338, "d_median_after": 0.4143,
            "d_median_after_p05": 0.4032, "d_median_after_p95": 0.4233,
            "d_median_shift": -0.0195, "share_draws_median_lower": 1.0,
            "coverage_median_before": 1.0, "coverage_median_after": 0.8056, "pairs_without_coverage": 0,
            "spearman_median": 0.9626, "spearman_min": 0.9448,
            "mean_top1_retention": 0.6658, "mean_top3_retention": 0.6753,
        })
        self.assertEqual(controls["category_b_visibility"], {
            "category": "B", "open_count": 6, "closed_count": 13,
            "open_open": {"pairs": 15, "d_obs_median": 0.4306, "cov_median": 0.9722, "cov_min": 0.8333},
            "open_closed": {"pairs": 78, "d_obs_median": 0.3983, "cov_median": 0.8333, "cov_min": 0.4444},
            "closed_closed": {"pairs": 78, "d_obs_median": 0.2946, "cov_median": 0.7778, "cov_min": 0.4444},
            "closed_minus_open_d_median": -0.1359,
        })

    def test_coverage_and_bounds_clamped_to_unit_interval(self):
        _, cov, bmin, bmax = sa.build_distance_matrix(self.records, self.schema)
        n = len(cov)
        for i in range(n):
            for j in range(n):
                self.assertLessEqual(cov[i][j], 1.0)
                self.assertLessEqual(bmin[i][j], bmax[i][j] + 1e-15)
                self.assertLessEqual(bmax[i][j], 1.0)


if __name__ == "__main__":
    unittest.main()
