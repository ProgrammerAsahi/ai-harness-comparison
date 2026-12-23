"""MIT. Acceptance tests: check_all also validates adjudications archived under batches/*/adjudications (synthetic tree only)."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import adjudicate as adj
from test_adjudicate import CID, SCHEMA, adjudication, pair

OLD_ROUND, NEW_ROUND = "recode-9", "recode-10"
NEW_CODERS = ("gpt", "gemini")


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def old_pair():
    """The synthetic opus/gpt pair (F01 and F04 differ), coded in the archived round."""
    _, p = pair()[CID]
    return {c: dict(p[c], round=OLD_ROUND) for c in adj.CODERS}


def new_pair():
    """A later gpt/gemini pair in data/codings that differs only on F01."""
    _, p = pair()[CID]
    gpt = dict(copy.deepcopy(p["gpt"]), round=NEW_ROUND)
    gem = dict(copy.deepcopy(p["opus"]), round=NEW_ROUND)
    gem["fields"]["F04"] = copy.deepcopy(gpt["fields"]["F04"])
    for rec in (gpt, gem):
        rec["fields"]["F01"]["facets"] = {"secondary_modes": None}
    return {"gpt": gpt, "gemini": gem}


def old_record():
    """A valid adjudication-1 record of the archived opus/gpt pair."""
    rec = adjudication({CID: (OLD_ROUND, old_pair())})
    rec["codings"] = {c: OLD_ROUND for c in adj.CODERS}
    return rec


def new_record():
    """A valid adjudication-0.2 record of the gpt/gemini pair in data/codings."""
    e = new_pair()["gpt"]["fields"]["F01"]
    return {"schema_version": adj.SCHEMA_VERSION_V2, "synthetic": False, "round": "adjudication-2",
            "config_id": CID, "codebook_version": SCHEMA["schema_version"],
            "codings": {c: NEW_ROUND for c in NEW_CODERS}, "adjudicated_at": "2026-12-16",
            "readers": {"r1": "Model A 1.0", "r2": "Model B 2.0"},
            "fields": {"F01": {"choice": "gpt", "status": e["status"], "value": e["value"],
                               "unknown_reason": e.get("unknown_reason"), "settled_by": "readers_agree",
                               "picks": {"r1": "gpt", "r2": "gpt"}, "rationale": "依据配置记录的入口判。",
                               "evidence": ""}},
            "facets": {}}


def build_root(root, archived, current=None, archive_round="adjudication-1", name=f"{CID}.json"):
    """Old codings archived in batches/, new codings in data/codings, adjudications in both places."""
    write(root / "data" / "schema" / "fields.json", SCHEMA)
    write(root / "data" / "rounds" / f"{NEW_ROUND}.json", {"round": NEW_ROUND, "coders": [{"id": c} for c in NEW_CODERS]})
    for c, rec in old_pair().items():
        write(root / "batches" / OLD_ROUND / c / f"{CID}.json", rec)
    for c, rec in new_pair().items():
        write(root / "data" / "codings" / c / f"{CID}.json", rec)
    (root / "data" / "adjudications").mkdir(parents=True, exist_ok=True)
    if current is not None:
        write(root / "data" / "adjudications" / f"{CID}.json", current)
    if archived is not None:
        write(root / "batches" / archive_round / "adjudications" / name, archived)


class ArchivedAdjudications(unittest.TestCase):
    def check(self, archived, current=None, **kw):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            build_root(root, archived, current, **kw)
            return adj.check_all(root)

    def test_fixture_records_are_valid_on_their_own(self):
        self.assertEqual(adj.check_adjudication(old_record(), {CID: (OLD_ROUND, old_pair())}, adj.vd.Context(SCHEMA)), [])
        self.assertEqual(adj.check_adjudication(new_record(), {CID: (NEW_ROUND, new_pair())}, adj.vd.Context(SCHEMA)), [])

    def test_valid_archive_and_current_records_pass_together(self):
        self.assertEqual(self.check(old_record(), new_record()), [])

    def test_valid_archive_alone_passes(self):
        self.assertEqual(self.check(old_record()), [])

    def test_broken_archived_record_is_reported(self):
        bad = old_record()
        bad["fields"]["F01"]["choice"] = "opus"
        errs = self.check(bad, new_record())
        self.assertTrue(any("F01" in e and "must equal opus" in e for e in errs), errs)

    def test_archived_record_missing_a_disagreement_is_reported(self):
        bad = old_record()
        del bad["fields"]["F04"]
        errs = self.check(bad, new_record())
        self.assertTrue(any("exactly the disagreements" in e for e in errs), errs)

    def test_archived_record_checked_against_its_own_rounds_not_latest(self):
        # The archived record names the opus/gpt recode-9 pair; checking it against the latest
        # gpt/gemini pair would wrongly demand F04 be dropped. Pointing it at rounds that do not
        # exist must be reported instead of passing silently.
        bad = old_record()
        bad["codings"] = {"opus": "recode-77", "gpt": "recode-77"}
        errs = self.check(bad, new_record())
        self.assertTrue(errs, "archived record naming missing rounds must not pass")

    def test_archived_file_name_must_equal_config_id(self):
        errs = self.check(old_record(), new_record(), name="Z99__other__cli-default.json")
        self.assertTrue(any("file name must equal config_id" in e for e in errs), errs)

    def test_archived_unknown_codebook_is_reported(self):
        bad = old_record()
        bad["codebook_version"] = "fields-9.99"
        errs = self.check(bad, new_record())
        self.assertTrue(any("fields-9.99" in e and "neither current nor archived" in e for e in errs), errs)

    def test_archived_v2_record_is_checked(self):
        # an earlier adjudication-0.2 round archived as well; a valid one passes, a bad round name fails
        ok = new_record()
        self.assertEqual(self.check(ok, None, archive_round="adjudication-7"), [])
        bad = copy.deepcopy(ok)
        bad["round"] = "recode-7"
        errs = self.check(bad, None, archive_round="adjudication-7")
        self.assertTrue(any("must start with 'adjudication-'" in e for e in errs), errs)

    def test_broken_current_record_still_reported_with_archive_present(self):
        bad = new_record()
        bad["fields"]["F01"]["choice"] = "gemini"
        errs = self.check(old_record(), bad)
        self.assertTrue(any("must equal gemini" in e for e in errs), errs)

    def test_only_adjudications_folders_are_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            build_root(root, old_record(), new_record())
            write(root / "batches" / "adjudication-1" / "notes" / "scratch.json", {"not": "a record"})
            write(root / "batches" / OLD_ROUND / "crosscheck.json", {"not": "a record"})
            self.assertEqual(adj.check_all(root), [])

    def test_hardened_local_path_coder_choice_and_malformed_guards(self):
        # 1. Local personal path in evidence rejected; container path /home/dify/ allowed
        bad_path = new_record()
        bad_path["fields"]["F01"]["evidence"] = "见（/home/alice/private.log）"
        errs = self.check(None, bad_path)
        self.assertTrue(any("absolute path" in e for e in errs), errs)
        ok_path = new_record()
        ok_path["fields"]["F01"]["evidence"] = "容器内（/home/dify/<binding_id>）"
        self.assertEqual(self.check(None, ok_path), [])

        # 2. Malformed fields list & unhashable codebook_version return errors without crashing
        bad_fields = new_record()
        bad_fields["fields"] = []
        errs = self.check(None, bad_fields)
        self.assertTrue(any("fields must be an object" in e for e in errs), errs)
        bad_ver = new_record()
        bad_ver["codebook_version"] = ["fields-0.11"]
        errs = self.check(None, bad_ver)
        self.assertTrue(any("neither current nor archived" in e for e in errs), errs)

        # 3. Coder choice with mismatched unknown_reason is rejected
        bad_reason = new_record()
        bad_reason["fields"]["F01"]["unknown_reason"] = "closed_source"
        errs = self.check(None, bad_reason)
        self.assertTrue(any("unknown_reason" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
