"""MIT. Unit tests for structural_analysis.py (clustering, ARI, silhouette, perturbations, parity)."""
import unittest
from pathlib import Path

import structural_analysis as sa
import trial_distance as td

HERE = Path(__file__).resolve().parent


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


if __name__ == "__main__":
    unittest.main()
