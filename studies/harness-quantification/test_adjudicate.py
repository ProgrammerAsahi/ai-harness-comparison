"""MIT. Unit tests for adjudicating the coders' disagreements (synthetic records only, plus the real tree)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import adjudicate as adj
import validate_data as vd

SCHEMA = json.loads((Path(__file__).parent / "data" / "schema" / "fields.json").read_text(encoding="utf-8"))
CTX = vd.Context(SCHEMA)
CID = "Z01__synthetic__cli-default"


def record(coder, **over):
    fields = {}
    for fid, f in CTX.fields.items():
        first = f["vocabulary"][0]["id"]
        fields[fid] = {"status": "known", "value": first if f["type"] == "nominal" else [first], "facets": {}}
    fields["F25"] = {"status": "known", "value": "absent", "facets": {}}
    for fid in ("F26", "F27", "F28"):
        fields[fid] = {"status": "not_applicable", "value": None, "facets": {}}
    for fid, e in over.items():
        fields[fid] = {"facets": {}, **e}
    return {"round": "batch-9", "codebook_version": SCHEMA["schema_version"], "fields": fields}


def second_value(fid):
    f = CTX.fields[fid]
    v = f["vocabulary"][1]["id"]
    return v if f["type"] == "nominal" else [v]


def pair():
    a = record("opus")
    b = record("gpt", F01={"status": "known", "value": second_value("F01")},
               F04={"status": "unknown", "value": None, "unknown_reason": "closed_source"})
    return {CID: ("batch-9", {"opus": a, "gpt": b})}


def adjudication(codings, **over):
    _, p = codings[CID]
    rec = {"schema_version": adj.SCHEMA_VERSION, "synthetic": False, "round": adj.ROUND, "config_id": CID,
           "codebook_version": SCHEMA["schema_version"], "codings": {"opus": "batch-9", "gpt": "batch-9"},
           "adjudicated_at": "2026-11-24", "readers": {"r1": "Model A 1.0", "r2": "Model B 2.0"}, "fields": {}}
    for fid, coder in (("F01", "gpt"), ("F04", "opus")):
        e = p[coder]["fields"][fid]
        rec["fields"][fid] = {"choice": coder, "status": e["status"], "value": e["value"],
                              "unknown_reason": e.get("unknown_reason"), "settled_by": "readers_agree",
                              "picks": {"r1": coder, "r2": coder}, "rationale": "依据配置记录的入口判。", "evidence": ""}
    rec["fields"].update(over)
    return rec


class Adjudicate(unittest.TestCase):
    def test_disagreements_and_blinding(self):
        codings = pair()
        _, p = codings[CID]
        self.assertEqual(adj.disagreements(SCHEMA, p["opus"], p["gpt"]), ["F01", "F04"])
        inputs = adj.blind_inputs(SCHEMA, codings, seed=1)
        labels, files = inputs[CID]
        self.assertEqual(sorted(labels.values()), ["gpt", "opus"])
        self.assertEqual(sorted(files["甲"]["fields"]), ["F01", "F04"])
        self.assertNotIn("opus", json.dumps(files, ensure_ascii=False))
        same = {CID: ("batch-9", {"opus": p["opus"], "gpt": copy.deepcopy(p["opus"])})}
        self.assertEqual(adj.blind_inputs(SCHEMA, same, seed=1), {})

    def test_reading_checks(self):
        labels, files = adj.blind_inputs(SCHEMA, pair(), seed=1)[CID]
        ok = {"config_id": CID, "items": [
            {"field": "F01", "pick": "甲", "status": None, "value": None, "rationale": "x", "evidence": ""},
            {"field": "F04", "pick": "neither", "status": "known", "value": second_value("F04"),
             "unknown_reason": None, "rationale": "y", "evidence": ""}]}
        self.assertEqual(adj.check_reading(ok, CID, files, CTX), [])
        bad = copy.deepcopy(ok)
        bad["items"][0].update(status="known_absent", value=[])
        bad["items"][1].update(unknown_reason=files["乙"]["fields"]["F04"].get("unknown_reason"),
                               status=files["乙"]["fields"]["F04"]["status"], value=files["乙"]["fields"]["F04"]["value"])
        errs = adj.check_reading(bad, CID, files, CTX)
        self.assertTrue(any("differ from" in e for e in errs), errs)
        self.assertTrue(any("equals one coder" in e for e in errs), errs)
        short = {"config_id": CID, "items": ok["items"][:1]}
        self.assertTrue(any("no item for" in e for e in adj.check_reading(short, CID, files, CTX)))
        wrong = copy.deepcopy(ok)
        wrong["items"][1].update(status="known", value=["no_such_value"], unknown_reason=None)
        self.assertTrue(any("vocabulary" in e for e in adj.check_reading(wrong, CID, files, CTX)))

    def test_unblind_and_settle(self):
        labels, files = adj.blind_inputs(SCHEMA, pair(), seed=1)[CID]
        r1 = {"config_id": CID, "items": [{"field": "F01", "pick": "甲", "rationale": "x"},
                                          {"field": "F04", "pick": "乙", "rationale": "x"}]}
        r2 = {"config_id": CID, "items": [{"field": "F01", "pick": "甲", "rationale": "y"},
                                          {"field": "F04", "pick": "甲", "rationale": "y"}]}
        u1, u2 = (adj.unblind(r, labels, files, CTX) for r in (r1, r2))
        self.assertEqual(u1["F01"]["pick"], labels["甲"])
        agreed, open_ = adj.settle(u1, u2, CTX)
        self.assertEqual(list(agreed), ["F01"])
        self.assertEqual(open_, ["F04"])

    def test_adjudication_record_checks(self):
        codings = pair()
        self.assertEqual(adj.check_adjudication(adjudication(codings), codings, CTX), [])
        rec = adjudication(codings)
        del rec["fields"]["F04"]
        self.assertTrue(any("exactly the disagreements" in e for e in adj.check_adjudication(rec, codings, CTX)))
        rec = adjudication(codings)
        rec["fields"]["F01"]["choice"] = "opus"
        self.assertTrue(any("must equal opus" in e for e in adj.check_adjudication(rec, codings, CTX)))
        rec = adjudication(codings)
        rec["fields"]["F01"]["picks"] = {"r1": "gpt", "r2": "opus"}
        self.assertTrue(any("readers_agree" in e for e in adj.check_adjudication(rec, codings, CTX)))
        rec = adjudication(codings)
        rec["fields"]["F01"].update(settled_by="third_reader", picks={"r1": "gpt", "r2": "opus", "r3": "gpt"})
        rec["readers"]["r3"] = "Model C 3.0"
        self.assertEqual(adj.check_adjudication(rec, codings, CTX), [])
        rec = adjudication(codings)
        rec["codings"]["gpt"] = "batch-1"
        self.assertTrue(any("rounds of the latest" in e for e in adj.check_adjudication(rec, codings, CTX)))

    def test_merged_record_keeps_conditions(self):
        _, p = pair()[CID]
        present = {"status": "known", "value": "present"}
        b = copy.deepcopy(p["gpt"])
        b["fields"]["F25"] = {**present, "facets": {}}
        for fid in ("F26", "F27", "F28"):
            b["fields"][fid] = {"status": "unknown", "value": None, "unknown_reason": "not_found", "facets": {}}
        codings = {CID: ("batch-9", {"opus": p["opus"], "gpt": b})}
        rec = adjudication(codings)
        rec["fields"]["F25"] = {"choice": "gpt", **present, "unknown_reason": None, "settled_by": "lead",
                                "picks": {}, "rationale": "x", "evidence": ""}
        for fid in ("F26", "F27", "F28"):
            rec["fields"][fid] = {"choice": "opus", "status": "not_applicable", "value": None, "unknown_reason": None,
                                  "settled_by": "lead", "picks": {}, "rationale": "x", "evidence": ""}
        errs = adj.check_adjudication(rec, codings, CTX)
        self.assertTrue(any("must be coded" in e for e in errs), errs)
        merged = adj.merged_fields(p["opus"], adjudication(pair()))
        self.assertEqual(merged["F01"]["value"], second_value("F01"))

    def test_codebooks_include_archived_copies(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "data" / "schema").mkdir(parents=True)
            (root / "batches" / "recode-9").mkdir(parents=True)
            old = dict(SCHEMA, schema_version="fields-0.1")
            (root / "batches" / "recode-9" / "fields-0.1.json").write_text(json.dumps(old), encoding="utf-8")
            (root / "data" / "schema" / "fields.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            self.assertEqual(sorted(adj.codebooks(root)), sorted({"fields-0.1", SCHEMA["schema_version"]}))

    def test_real_adjudications_are_valid(self):
        self.assertEqual(adj.check_all(), [])

    def test_v2_dynamic_coders_and_facet_adjudication(self):
        # F01 has required facet secondary_modes (excludes_value); F12 has hard_stop/soft_notice/mode_unknown
        f12_v = [v["id"] for v in CTX.fields["F12"]["vocabulary"][:2]]
        f01_v0 = CTX.fields["F01"]["vocabulary"][0]["id"]
        f01_v1 = CTX.fields["F01"]["vocabulary"][1]["id"]
        f01_v2 = CTX.fields["F01"]["vocabulary"][2]["id"]
        # Both coders agree on F01 main value (f01_v0) but disagree on secondary_modes facet;
        # they disagree on F12 main value (f12_v vs f12_v[:1]).
        gpt = record("gpt",
                     F01={"status": "known", "value": f01_v0, "facets": {"secondary_modes": [f01_v1]}},
                     F12={"status": "known", "value": f12_v,
                          "facets": {"hard_stop": f12_v, "soft_notice": [], "mode_unknown": []}})
        gpt["round"] = "recode-2"
        gem = record("gemini",
                     F01={"status": "known", "value": f01_v0, "facets": {"secondary_modes": [f01_v2]}},
                     F12={"status": "known", "value": f12_v[:1],
                          "facets": {"hard_stop": f12_v[:1], "soft_notice": [], "mode_unknown": []}})
        gem["round"] = "recode-2"
        codings = {CID: ("recode-2", {"gpt": gpt, "gemini": gem})}

        self.assertEqual(adj.disagreements(SCHEMA, gpt, gem), ["F12"])
        self.assertEqual(adj.facet_disagreements(SCHEMA, gpt, gem), {"F01": ["secondary_modes"]})

        labels, files = adj.blind_inputs(SCHEMA, codings, seed=3, include_facets=True)[CID]
        self.assertEqual(sorted(labels.values()), ["gemini", "gpt"])
        self.assertEqual(files["甲"]["main_fields"], ["F12"])
        self.assertEqual(files["甲"]["facet_fields"], {"F01": ["secondary_modes"]})
        self.assertNotIn("gemini", json.dumps(files, ensure_ascii=False))

        r1 = {"config_id": CID,
              "items": [{"field": "F12", "pick": "甲", "rationale": "x"}],
              "facet_items": [{"field": "F01", "facet": "secondary_modes", "pick": "乙", "rationale": "y"}]}
        self.assertEqual(adj.check_reading(r1, CID, files, CTX), [])
        bad_r = copy.deepcopy(r1)
        bad_r["facet_items"][0].update(pick="neither", value=["no_such_mode"])
        self.assertTrue(any("vocabulary" in e for e in adj.check_reading(bad_r, CID, files, CTX)))
        r2 = {"config_id": CID,
              "items": [{"field": "F12", "pick": "甲", "rationale": "x2"}],
              "facet_items": [{"field": "F01", "facet": "secondary_modes", "pick": "甲", "rationale": "y2"}]}
        u1f, u2f = (adj.unblind_facets(r, labels, files, CTX) for r in (r1, r2))
        af, of = adj.settle_facets(u1f, u2f, CTX)
        self.assertEqual(af, {})
        self.assertEqual(of, [("F01", "secondary_modes")])

        # Build a valid adjudication-0.2 record where F12 picks gemini and F01.secondary_modes picks gpt
        v2 = {
            "schema_version": adj.SCHEMA_VERSION_V2, "synthetic": False, "round": "adjudication-2",
            "config_id": CID, "codebook_version": SCHEMA["schema_version"],
            "codings": {"gpt": "recode-2", "gemini": "recode-2"},
            "adjudicated_at": "2026-12-16",
            "readers": {"r1": "MiMo V2.6 Pro", "r2": "Qwen4-Max"},
            "fields": {
                "F12": {"choice": "gemini", "status": "known", "value": f12_v[:1], "unknown_reason": None,
                        "settled_by": "readers_agree", "picks": {"r1": "gemini", "r2": "gemini"},
                        "rationale": "按条目实证判。", "evidence": ""},
            },
            "facets": {
                "F01": {
                    "secondary_modes": {
                        "choice": "gpt", "value": [f01_v1], "settled_by": "readers_agree",
                        "picks": {"r1": "gpt", "r2": "gpt"}, "rationale": "按次模式判。", "evidence": "",
                    }
                }
            },
        }
        self.assertEqual(adj.check_adjudication(v2, codings, CTX), [])

        # Missing required facet disagreement is caught
        missing_f = copy.deepcopy(v2)
        missing_f["facets"] = {}
        self.assertTrue(any("missing differing facets" in e for e in adj.check_adjudication(missing_f, codings, CTX)))

        # Stale facet after main-field 'neither' change (e.g. hard_stop still has dropped member) is caught
        stale = copy.deepcopy(v2)
        f12_v3 = CTX.fields["F12"]["vocabulary"][2]["id"]
        stale["fields"]["F12"].update(choice="neither", value=[f12_v3], settled_by="lead", picks={})
        errs = adj.check_adjudication(stale, codings, CTX)
        self.assertTrue(any("subset of value" in e or "complement" in e or "hard_stop" in e for e in errs), errs)

        # Updating F12 facets alongside main-field 'neither' makes it pass cleanly
        fixed = copy.deepcopy(stale)
        fixed["facets"]["F12"] = {
            "hard_stop": {"choice": "neither", "value": [f12_v3], "settled_by": "lead", "picks": {},
                          "rationale": "同步更新子维度。", "evidence": ""},
            "soft_notice": {"choice": "neither", "value": [], "settled_by": "lead", "picks": {},
                            "rationale": "无软提示。", "evidence": ""},
            "mode_unknown": {"choice": "neither", "value": [], "settled_by": "lead", "picks": {},
                             "rationale": "均已确定。", "evidence": ""},
        }
        self.assertEqual(adj.check_adjudication(fixed, codings, CTX), [])

    def test_check_all_keeps_adjudication_1_valid_when_recode_2_lands_in_data_codings(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "data" / "schema").mkdir(parents=True)
            (root / "data" / "schema" / "fields.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            _, p = pair()[CID]
            for c in ("opus", "gpt"):
                f = root / "batches" / "batch-9" / c / f"{CID}.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(p[c]), encoding="utf-8")
            # Now recode-2 (gpt + gemini) lands in data/codings
            for c in ("gpt", "gemini"):
                f = root / "data" / "codings" / c / f"{CID}.json"
                f.parent.mkdir(parents=True, exist_ok=True)
                rec = dict(p["gpt"], round="recode-2")
                f.write_text(json.dumps(rec), encoding="utf-8")
            # Existing adjudication-1 record for batch-9 (opus/gpt) must still validate cleanly
            (root / "data" / "adjudications").mkdir(parents=True)
            (root / "data" / "adjudications" / f"{CID}.json").write_text(
                json.dumps(adjudication(pair())), encoding="utf-8")
            self.assertEqual(adj.check_all(root), [])

    def test_merged_fields_drops_other_coders_facets_when_chosen_coder_has_none(self):
        codings = pair()
        _, p = codings[CID]
        p["opus"]["fields"]["F03"]["value"] = ["budget"]
        p["opus"]["fields"]["F03"]["facets"] = {"unresolved": ["user_interrupt"]}
        p["gpt"]["fields"]["F03"]["value"] = ["budget", "user_interrupt"]
        p["gpt"]["fields"]["F03"].pop("facets", None)
        merged = adj.merged_fields(p["opus"], {
            "fields": {"F03": {"choice": "gpt", "status": "known", "value": ["budget", "user_interrupt"]}},
        }, pair=p)
        self.assertNotIn("facets", merged["F03"])

    def test_coupled_facet_allows_third_reader_only_pick(self):
        codings = pair()
        _, p = codings[CID]
        for fid in ("F01", "F04"):
            p["gpt"]["fields"][fid] = copy.deepcopy(p["opus"]["fields"][fid])
        f12_vals = [v["id"] for v in CTX.fields["F12"]["vocabulary"][:3]]
        p["opus"]["fields"]["F12"]["value"] = [f12_vals[0]]
        p["opus"]["fields"]["F12"]["facets"] = {"hard_stop": [f12_vals[0]], "soft_notice": [], "mode_unknown": []}
        p["gpt"]["fields"]["F12"]["value"] = [f12_vals[1]]
        p["gpt"]["fields"]["F12"]["facets"] = {"hard_stop": [f12_vals[1]], "soft_notice": [], "mode_unknown": []}
        rec = {
            "schema_version": adj.SCHEMA_VERSION_V2, "synthetic": False, "round": "adjudication-2",
            "config_id": CID, "codebook_version": SCHEMA["schema_version"],
            "codings": {"opus": "batch-9", "gpt": "batch-9"}, "adjudicated_at": "2026-12-14",
            "readers": {"r1": "M1", "r2": "M2", "r3": "M3"},
            "fields": {
                "F12": {
                    "choice": "neither", "status": "known", "value": [f12_vals[2]], "unknown_reason": None,
                    "settled_by": "third_reader", "picks": {"r1": "opus", "r2": "gpt", "r3": "neither"},
                    "rationale": "第三读者改判。", "evidence": "",
                }
            },
            "facets": {
                "F12": {
                    "hard_stop": {"choice": "neither", "value": [f12_vals[2]], "settled_by": "third_reader",
                                  "picks": {"r3": "neither"}, "rationale": "连带调整。", "evidence": ""},
                    "soft_notice": {"choice": "neither", "value": [], "settled_by": "third_reader",
                                    "picks": {"r3": "neither"}, "rationale": "连带调整。", "evidence": ""},
                    "mode_unknown": {"choice": "neither", "value": [], "settled_by": "third_reader",
                                     "picks": {"r3": "neither"}, "rationale": "连带调整。", "evidence": ""},
                }
            },
        }
        self.assertEqual(adj.check_adjudication(rec, codings, CTX), [])


if __name__ == "__main__":
    unittest.main()
