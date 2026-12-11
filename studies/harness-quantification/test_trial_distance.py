"""MIT. Unit tests for the trial structural distance rules (report sections 5.5, 7, 8)."""
import json
import tempfile
import unittest
from pathlib import Path

from trial_distance import adjudicated, agreed, distance, latest_codings, spearman

SCHEMA = json.loads((Path(__file__).parent / "data" / "schema" / "fields.json").read_text(encoding="utf-8"))
FIELDS = {f["id"]: f for f in SCHEMA["fields"]}


def coding(**over):
    """All fields known and equal-by-default; G group absent unless overridden."""
    out = {}
    for fid, f in FIELDS.items():
        first = f["vocabulary"][0]["id"]
        out[fid] = {"status": "known", "value": first if f["type"] == "nominal" else [first]}
    out["F25"] = {"status": "known", "value": "absent"}
    for fid in ("F26", "F27", "F28"):
        out[fid] = {"status": "not_applicable"}
    out.update(over)
    return out


class TrialDistance(unittest.TestCase):
    def test_identical_codings_are_zero_with_full_coverage(self):
        r = distance(coding(), coding(), SCHEMA)
        self.assertEqual(r["d_obs"], 0)
        self.assertAlmostEqual(r["coverage"], 1)

    def test_gate_mismatch_costs_the_whole_group_once(self):
        present = coding(F25={"status": "known", "value": "present"},
                         F26={"status": "known", "value": []}, F27={"status": "known", "value": []},
                         F28={"status": "known", "value": []})
        for g in (0.5, 0.75, 1.0):
            r = distance(coding(), present, SCHEMA, g)
            self.assertAlmostEqual(r["d_obs"], g / 9)
            self.assertAlmostEqual(r["coverage"], 1)

    def test_unknown_gate_makes_group_unknown_and_widens_bounds(self):
        r = distance(coding(), coding(F25={"status": "unknown"}), SCHEMA)
        self.assertAlmostEqual(r["coverage"], 8 / 9)
        self.assertEqual(r["groups"]["G"], 0)
        self.assertAlmostEqual(r["bounds"][1] - r["bounds"][0], 1 / 9)

    def test_sets_use_jaccard_and_empty_sets_agree(self):
        v = [x["id"] for x in FIELDS["F03"]["vocabulary"]][:2]
        r = distance(coding(F03={"status": "known", "value": v}), coding(F03={"status": "known", "value": v[:1]}), SCHEMA)
        self.assertAlmostEqual(r["d_obs"], 0.5 / 36)
        r = distance(coding(F03={"status": "known_absent", "value": []}), coding(F03={"status": "known_absent", "value": []}), SCHEMA)
        self.assertEqual(r["d_obs"], 0)

    def test_agreed_keeps_only_matching_fields(self):
        a, b = coding(), coding(F01={"status": "known", "value": FIELDS["F01"]["vocabulary"][1]["id"]}, F02={"status": "unknown"})
        c = agreed(a, b, SCHEMA)
        self.assertEqual(c["F01"]["status"], "unknown")
        self.assertEqual(c["F02"]["status"], "unknown")
        self.assertEqual(c["F03"], {"status": "known", "value": a["F03"]["value"]})
        self.assertEqual(c["F26"]["status"], "not_applicable")

    def test_adjudicated_takes_record_fields_and_keeps_the_rest(self):
        a = coding()
        v1 = FIELDS["F01"]["vocabulary"][1]["id"]
        rec = {"fields": {"F01": {"choice": "gpt", "status": "known", "value": v1, "settled_by": "lead"},
                          "F02": {"choice": "neither", "status": "unknown", "value": None, "unknown_reason": "not_found"}}}
        c = adjudicated(a, rec)
        self.assertEqual(c["F01"], {"status": "known", "value": v1})
        self.assertEqual(c["F02"], {"status": "unknown", "value": None})
        self.assertEqual(c["F03"], {"status": "known", "value": a["F03"]["value"]})
        self.assertEqual(adjudicated(a, None)["F01"], {"status": "known", "value": a["F01"]["value"]})

    def test_latest_codings_order_batches_then_recodes_then_current(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)

            def put(folder, cid, rnd):
                for c in ("opus", "gpt"):
                    (root / folder / c).mkdir(parents=True, exist_ok=True)
                    (root / folder / c / f"{cid}.json").write_text(json.dumps({"round": rnd}), encoding="utf-8")

            put("batches/batch-2", "Z1", "batch-2")
            put("batches/batch-10", "Z1", "batch-10")
            put("batches/batch-2", "Z2", "batch-2")
            put("batches/recode-1", "Z2", "recode-1")
            put("batches/batch-2", "Z3", "batch-2")
            put("batches/recode-1", "Z3", "recode-1")
            put("data/codings", "Z3", "recode-2")
            got = {cid: rnd for cid, (rnd, _) in latest_codings(root).items()}
            self.assertEqual(got, {"Z1": "batch-10", "Z2": "recode-1", "Z3": "recode-2"})

    def test_latest_codings_and_compute_support_non_opus_coder_pairs(self):
        from trial_distance import compute, round_coders
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "data" / "schema").mkdir(parents=True)
            (root / "data" / "schema" / "fields.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            (root / "data" / "rounds").mkdir(parents=True)
            (root / "data" / "rounds" / "recode-2.json").write_text(
                json.dumps({"round": "recode-2", "coders": [{"id": "gpt"}, {"id": "gemini"}]}), encoding="utf-8")
            (root / "data" / "configs").mkdir(parents=True)
            (root / "data" / "adjudications").mkdir(parents=True)
            v1 = FIELDS["F01"]["vocabulary"][1]["id"]
            for cid, differ in (("Z01__a__cli", False), ("Z02__b__cli", True)):
                (root / "data" / "configs" / f"{cid}.json").write_text(
                    json.dumps({"product": cid, "evidence": [{"evidence_kind": "source_path"}]}), encoding="utf-8")
                for c, over in (("gpt", {}), ("gemini", {"F01": {"status": "known", "value": v1}} if differ else {})):
                    p = root / "data" / "codings" / c / f"{cid}.json"
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(json.dumps({"round": "recode-2", "codebook_version": SCHEMA["schema_version"],
                                             "fields": coding(**over)}), encoding="utf-8")
            # stale adjudication from an earlier opus/gpt round must not be applied to recode-2
            (root / "data" / "adjudications" / "Z02__b__cli.json").write_text(
                json.dumps({"codings": {"opus": "batch-1", "gpt": "batch-1"}, "fields": {}}), encoding="utf-8")
            self.assertEqual(round_coders(root / "data" / "codings", root=root), ("gpt", "gemini"))
            res = compute(root)
            self.assertEqual(res["coders"], ("gpt", "gemini"))
            self.assertEqual(res["variants"], ("gpt", "gemini", "agreed"))
            self.assertEqual(len(res["pairs"]), 1)

    def test_spearman_handles_ties(self):
        self.assertAlmostEqual(spearman([1, 2, 2, 3], [1, 2, 2, 3]), 1)
        self.assertAlmostEqual(spearman([1, 2, 3], [3, 2, 1]), -1)


if __name__ == "__main__":
    unittest.main()
