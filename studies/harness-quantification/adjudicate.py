#!/usr/bin/env python3
"""MIT. Adjudicating the two coders' disagreements on each config's latest coding.

Fields where compare_codings finds the two codings different (status or value) are adjudicated
under the current codebook; adjudication-0.2 (--with-facets) also adjudicates differing facets
and validates merged facets with validate_data.check_facets. Two readers judge each config blind:
the coders appear as 甲 and 乙 in a random order. Where the two readers settle on the same status
and value the field is settled; otherwise a third reader, or the research lead, decides. The
record in data/adjudications/<config_id>.json names the coder chosen (or "neither"), who settled
it and why. It is not a rating of any tool.

  python3 studies/harness-quantification/adjudicate.py prepare OUTDIR [--seed N] [--with-facets] [--force]
  python3 studies/harness-quantification/adjudicate.py check

prepare reads only the round in data/codings, which every config must have coded twice; from fields-0.12 it needs
--with-facets. --schema PATH (both commands) loads a named codebook, e.g. a candidate; nothing else picks one up.
"""
import argparse
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare_codings as cc  # noqa: E402
import trial_distance as td  # noqa: E402
import validate_data as vd  # noqa: E402

ADJ = HERE / "data" / "adjudications"
SCHEMA_VERSION = "adjudication-0.1"
SCHEMA_VERSION_V2 = "adjudication-0.2"
SCHEMA_VERSIONS = (SCHEMA_VERSION, SCHEMA_VERSION_V2)
ROUND = "adjudication-1"
AGREE = ("agree_value", "agree_unknown", "agree_not_applicable")
CODERS = td.CODERS
CHOICES = CODERS + ("neither",)
SETTLED = ("readers_agree", "third_reader", "lead")
LABELS = ("甲", "乙")
TOP_KEYS = {"schema_version", "synthetic", "round", "config_id", "codebook_version", "codings",
            "adjudicated_at", "readers", "fields", "note"}
TOP_KEYS_V2 = TOP_KEYS | {"facets"}
FIELD_KEYS = {"choice", "status", "value", "unknown_reason", "settled_by", "picks", "rationale", "evidence"}
FACET_FIELD_KEYS = {"choice", "value", "settled_by", "picks", "rationale", "evidence"}
ITEM_KEYS = {"field", "pick", "status", "value", "unknown_reason", "rationale", "evidence"}
FACET_ITEM_KEYS = {"field", "facet", "pick", "value", "rationale", "evidence"}


def _pair_coders(rec):
    """Ordered pair of coder ids present in one config's coding dict."""
    coders = list(rec)
    if len(coders) >= 2:
        return tuple(coders[:2])
    return tuple(coders)


def _facet_spec(field, facet_id):
    return next((fc for fc in field.get("facets", []) if fc["id"] == facet_id), None)


def _norm_facet(fc, val):
    if fc.get("optional") and val is None:
        return []
    if fc["type"] == "set" and isinstance(val, list) and all(isinstance(x, str) for x in val):
        return sorted(val)
    return val


def same_facet(fc, x, y):
    return _norm_facet(fc, x) == _norm_facet(fc, y)


def disagreements(schema, a, b):
    """Field ids where two coding records differ in status or value."""
    return [r["field"] for r in cc.compare_pair(schema, a, b)["rows"] if r["outcome"] not in AGREE]


def facet_disagreements(schema, a, b):
    """field_id -> [facet_id, ...] where main status/value agree (both known) but facets differ."""
    out = {}
    for row in cc.compare_pair(schema, a, b)["rows"]:
        if row["outcome"] != "agree_value":
            continue
        bad = [fc_id for fc_id, outcome in row.get("facets", {}).items() if outcome in ("differs", "one_unknown")]
        if bad:
            out[row["field"]] = bad
    return out


def same(field, x, y):
    """Same status and value (sets compared as sets)."""
    if x.get("status") != y.get("status"):
        return False
    return vd._same(field, x.get("value"), y.get("value"))


def check_facet_light(field, fc, val, where, errors):
    """Shape and vocabulary check for one facet reading (None means unknown)."""
    if val is None:
        return
    vocab = ({v["id"] for v in field["vocabulary"]} if fc.get("vocabulary_from") == "value"
             else {v["id"] for v in fc.get("vocabulary", [])})
    if fc["type"] == "nominal":
        if not isinstance(val, str) or val not in vocab:
            errors.append(f"{where}: {val!r} is not in the facet vocabulary")
        return
    if not isinstance(val, list) or not all(isinstance(x, str) for x in val) or len(set(val)) != len(val):
        errors.append(f"{where}: set facet must be a list of unique ids")
        return
    bad = [x for x in val if x not in vocab]
    if bad:
        errors.append(f"{where}: values {bad} are not in the facet vocabulary")
    alone = sorted(set(val) & set(fc.get("exclusive_values", [])))
    if alone and len(val) > 1:
        errors.append(f"{where}: {alone} cannot be combined with other values")


def _strict_facets(field):
    """Facets declared required + known_only (from fields-0.12): never inherited, null unless status is known."""
    return [fc for fc in field.get("facets", []) if fc.get("required") and fc.get("known_only")]


def check_light(field, status, value, reason, ctx, where, errors):
    """Shape of a status/value pair without evidence cards (a reader's or lead's own reading)."""
    if status not in ctx.enums["status"]:
        errors.append(f"{where}: status {status!r} is not one of {sorted(ctx.enums['status'])}")
        return
    if status != "unknown" and reason is not None:
        errors.append(f"{where}: unknown_reason is only for status unknown")
    if status in ("known", "known_absent"):
        if value is None:
            errors.append(f"{where}: {status} needs a value")
            return
        n = len(errors)
        vd.check_value(field, value, where, errors)
        if len(errors) > n:
            return
        is_absent = "absent_value" in field and vd._same(field, value, field["absent_value"])
        if status == "known" and is_absent:
            errors.append(f"{where}: value means the mechanism is absent; use status known_absent")
        if status == "known_absent" and not is_absent:
            errors.append(f"{where}: known_absent needs the field's absent value")
    elif status == "unknown":
        if value is not None:
            errors.append(f"{where}: unknown must not carry a value")
        if reason not in ctx.enums["unknown_reason"]:
            errors.append(f"{where}: unknown needs unknown_reason {sorted(ctx.enums['unknown_reason'])}")
    elif status == "not_applicable":
        if value is not None:
            errors.append(f"{where}: not_applicable must not carry a value")
        if "condition" not in field:
            errors.append(f"{where}: {field['id']} has no precondition, so it cannot be not_applicable")


def blind_inputs(schema, codings, seed, include_facets=False):
    """config_id -> ({label: coder}, {label: blinded record}); only configs with disagreements."""
    rng = random.Random(seed)
    out = {}
    for cid in sorted(codings):
        _, rec = codings[cid]
        coders = _pair_coders(rec)
        if len(coders) < 2:
            continue
        ca, cb = coders
        diff = disagreements(schema, rec[ca], rec[cb])
        fdiff = facet_disagreements(schema, rec[ca], rec[cb]) if include_facets else {}
        if not diff and not fdiff:
            continue
        pair = list(coders)
        rng.shuffle(pair)
        labels = dict(zip(LABELS, pair))
        keep = [f["id"] for f in schema["fields"] if f["id"] in set(diff) | set(fdiff)]
        files = {}
        for lab, coder in labels.items():
            body = {"config_id": cid, "coder": f"编码者{lab}",
                    "codebook_version": rec[coder]["codebook_version"],
                    "fields": {f: rec[coder]["fields"][f] for f in keep}}
            if include_facets:
                body["main_fields"] = diff
                body["facet_fields"] = fdiff
            files[lab] = body
        out[cid] = (labels, files)
    return out


def check_reading(reading, cid, blinded, ctx):
    """Errors in one reader's blinded answer for one config."""
    errors, where = [], f"{cid} reading"
    if not isinstance(reading, dict) or reading.get("config_id") != cid or not isinstance(reading.get("items"), list):
        return [f"{where}: needs config_id {cid} and an items list"]
    has_facets = "facet_fields" in blinded["甲"]
    want = set(blinded["甲"]["main_fields"]) if has_facets else set(blinded["甲"]["fields"])
    seen = set()
    main_neither = set()
    read_status = {}  # status this reader settles on per main field
    for i, it in enumerate(reading["items"]):
        w = f"{where}.items[{i}]"
        if not isinstance(it, dict) or not {"field", "pick", "rationale"} <= set(it) or set(it) - ITEM_KEYS:
            errors.append(f"{w}: keys must be within {sorted(ITEM_KEYS)} and include field, pick, rationale")
            continue
        fid = it["field"]
        if fid not in want or fid in seen:
            errors.append(f"{w}: field {fid!r} is not one to adjudicate, or repeated")
            continue
        seen.add(fid)
        if not vd._is_str(it.get("rationale")):
            errors.append(f"{w}: rationale must be text")
        field = ctx.fields[fid]
        pick = it["pick"]
        if pick in LABELS:
            read_status[fid] = blinded[pick]["fields"][fid].get("status")
            if it.get("status") is not None and not same(field, it, blinded[pick]["fields"][fid]):
                errors.append(f"{w}: status/value differ from 编码者{pick}'s; leave them null or pick neither")
        elif pick == "neither":
            read_status[fid] = it.get("status")
            main_neither.add(fid)
            check_light(field, it.get("status"), it.get("value"), it.get("unknown_reason"), ctx, w, errors)
            if any(same(field, it, blinded[lab]["fields"][fid]) for lab in LABELS):
                errors.append(f"{w}: neither, but the reading equals one coder's")
        else:
            errors.append(f"{w}: pick must be 甲, 乙 or neither")
    if want - seen:
        errors.append(f"{where}: no item for {sorted(want - seen)}")
    if has_facets:
        want_facets = {(fid, fc_id) for fid, fcs in blinded["甲"]["facet_fields"].items() for fc_id in fcs}
        fitems = reading.get("facet_items", [])
        if not isinstance(fitems, list):
            errors.append(f"{where}: facet_items must be a list")
            return errors
        seen_facets = set()
        for i, it in enumerate(fitems):
            w = f"{where}.facet_items[{i}]"
            if not isinstance(it, dict) or not {"field", "facet", "pick", "rationale"} <= set(it) or set(it) - FACET_ITEM_KEYS:
                errors.append(f"{w}: keys must be within {sorted(FACET_ITEM_KEYS)} and include field, facet, pick, rationale")
                continue
            fid, fc_id = it["field"], it["facet"]
            key = (fid, fc_id)
            field = ctx.fields.get(fid)
            fc = _facet_spec(field, fc_id) if field else None
            if fc is None or (key not in want_facets and fid not in want) or key in seen_facets:
                errors.append(f"{w}: facet {fid}.{fc_id} is not one to adjudicate, or repeated")
                continue
            seen_facets.add(key)
            if not vd._is_str(it.get("rationale")):
                errors.append(f"{w}: rationale must be text")
            pick = it["pick"]
            if pick in LABELS:
                cval = (blinded[pick]["fields"][fid].get("facets") or {}).get(fc_id)
                if "value" in it and it["value"] is not None and not same_facet(fc, it["value"], cval):
                    errors.append(f"{w}: value differs from 编码者{pick}'s; leave it null or pick neither")
            elif pick == "neither":
                if "value" not in it:
                    errors.append(f"{w}: neither needs an explicit value (or null for unknown)")
                else:
                    check_facet_light(field, fc, it["value"], w, errors)
                    if fid not in main_neither and any(
                            same_facet(fc, it["value"], (blinded[lab]["fields"][fid].get("facets") or {}).get(fc_id))
                            for lab in LABELS):
                        errors.append(f"{w}: neither, but the facet reading equals one coder's")
            else:
                errors.append(f"{w}: pick must be 甲, 乙 or neither")
            if fc in _strict_facets(field) and pick in LABELS + ("neither",):
                got = (it.get("value") if pick == "neither"
                       else (blinded[pick]["fields"][fid].get("facets") or {}).get(fc_id))
                status = read_status.get(fid, blinded["甲"]["fields"][fid].get("status"))
                if status != "known" and got is not None:
                    errors.append(f"{w}: {fc_id} stays null when status is {status}")
        if want_facets - seen_facets:
            missing = [f"{fid}.{fc_id}" for fid, fc_id in sorted(want_facets - seen_facets)]
            errors.append(f"{where}: no facet_item for {missing}")
    return errors


def unblind(reading, labels, blinded, ctx):
    """field -> {pick: coder|neither, status, value, unknown_reason, rationale, evidence}."""
    out = {}
    for it in reading["items"]:
        fid, pick = it["field"], it["pick"]
        if pick in LABELS:
            src = blinded[pick]["fields"][fid]
            row = {"pick": labels[pick], "status": src["status"], "value": src["value"],
                   "unknown_reason": src.get("unknown_reason")}
        else:
            row = {"pick": "neither", "status": it["status"], "value": it.get("value"),
                   "unknown_reason": it.get("unknown_reason")}
        row["rationale"], row["evidence"] = it["rationale"], it.get("evidence", "")
        out[fid] = row
    return out


def unblind_facets(reading, labels, blinded, ctx):
    """(field, facet) -> {pick: coder|neither, value, rationale, evidence}."""
    out = {}
    for it in reading.get("facet_items", []):
        fid, fc_id, pick = it["field"], it["facet"], it["pick"]
        if pick in LABELS:
            val = (blinded[pick]["fields"][fid].get("facets") or {}).get(fc_id)
            row = {"pick": labels[pick], "value": val}
        else:
            row = {"pick": "neither", "value": it.get("value")}
        row["rationale"], row["evidence"] = it["rationale"], it.get("evidence", "")
        out[(fid, fc_id)] = row
    return out


def settle(first, second, ctx):
    """Fields both readers settled the same way, and fields left for a third reader."""
    agreed, open_ = {}, []
    for fid in sorted(first):
        if same(ctx.fields[fid], first[fid], second[fid]):
            agreed[fid] = first[fid]
        else:
            open_.append(fid)
    return agreed, open_


def settle_facets(first, second, ctx):
    """(field, facet) pairs both readers settled the same way, and pairs left for a third reader."""
    agreed, open_ = {}, []
    for key in sorted(set(first) | set(second)):
        if key not in first or key not in second:
            open_.append(key)
            continue
        fid, fc_id = key
        fc = _facet_spec(ctx.fields[fid], fc_id)
        if same_facet(fc, first[key]["value"], second[key]["value"]):
            agreed[key] = first[key]
        else:
            open_.append(key)
    return agreed, open_


def merged_fields(rec_a, adj, pair=None, fields=None):
    """Status/value (and facets when present) per field after adjudication.

    Give `fields` (id -> definition) from fields-0.12: unknown_reason is then kept, and a required known_only
    facet of a "neither" field comes only from the adjudication, never from the coder listed first."""
    def start(e):
        entry = {"status": e["status"], "value": e.get("value")}
        if fields and e.get("unknown_reason") is not None:
            entry["unknown_reason"] = e["unknown_reason"]
        return entry

    out = {}
    for fid, e in rec_a["fields"].items():
        entry = start(e)
        if "facets" in e:
            entry["facets"] = dict(e["facets"]) if isinstance(e["facets"], dict) else e["facets"]
        out[fid] = entry
    for fid, e in adj["fields"].items():
        entry = start(e)
        choice = e.get("choice")
        if pair and choice in pair:
            if "facets" in pair[choice]["fields"][fid]:
                src_f = pair[choice]["fields"][fid]["facets"]
                entry["facets"] = dict(src_f) if isinstance(src_f, dict) else src_f
        elif "facets" in out[fid]:
            entry["facets"] = ({} if e["status"] in ("unknown", "not_applicable", "known_absent")
                               else dict(out[fid]["facets"] or {}))
        if fields and choice not in (pair or ()) and fid in fields:
            for fc in _strict_facets(fields[fid]):
                entry.setdefault("facets", {})[fc["id"]] = None
        out[fid] = entry
    for fid, fdict in (adj.get("facets") or {}).items():
        if fid not in out:
            continue
        cur = dict(out[fid].get("facets") or {})
        for fc_id, fe in fdict.items():
            cur[fc_id] = fe.get("value")
        out[fid]["facets"] = cur
    return out


def _check_picks_settled(choice, picks, settled, readers, choices, where, errors, allow_coupled_third=False):
    if not isinstance(picks, dict) or set(picks) - set(readers) or not all(p in choices for p in picks.values()):
        errors.append(f"{where}: picks maps reader ids to {choices}")
        picks = {}
    if settled not in SETTLED:
        errors.append(f"{where}: settled_by must be one of {SETTLED}")
    elif settled == "readers_agree" and (len(picks) < 2 or set(picks.values()) != {choice}):
        errors.append(f"{where}: readers_agree needs two readers who both picked {choice}")
    elif settled == "third_reader":
        min_picks = 1 if allow_coupled_third else 3
        if len(picks) < min_picks or list(picks.values())[-1] != choice:
            need = "at least one pick" if allow_coupled_third else "three picks"
            errors.append(f"{where}: third_reader needs {need}, the last equal to the choice")


def check_adjudication(rec, codings, ctx):
    """Errors in one data/adjudications record against its coding pair."""
    if not isinstance(rec, dict):
        return ["adjudications/<non-object>: expected an object"]
    cid = rec.get("config_id")
    if not isinstance(cid, str) or not cid:
        return ["adjudications/<invalid-config-id>: config_id must be a non-empty string"]
    where = f"adjudications/{cid}"
    errors = []
    sv = rec.get("schema_version")
    for key in ("schema_version", "codebook_version"):
        if key in rec and not isinstance(rec[key], str):
            return [f"{where}: {key} must be a string, not {rec[key]!r}"]
    strict = vd.is_gated(ctx.schema)
    is_v2 = sv == SCHEMA_VERSION_V2
    top_keys = TOP_KEYS_V2 if is_v2 else TOP_KEYS
    if set(rec) - top_keys or not TOP_KEYS - {"note"} <= set(rec):
        return [f"{where}: keys must be {sorted(top_keys)} (note{' and facets' if is_v2 else ''} optional)"]
    if cid not in codings:
        return [f"{where}: no latest coding for this config"]
    rnd, pair = codings[cid]
    coders = _pair_coders(pair)
    choices = coders + ("neither",)
    if sv not in SCHEMA_VERSIONS or rec["synthetic"] is not False:
        errors.append(f"{where}: schema_version must be one of {SCHEMA_VERSIONS}, synthetic false")
    if sv == SCHEMA_VERSION and rec["round"] != ROUND:
        errors.append(f"{where}: schema_version {SCHEMA_VERSION}, round {ROUND}, synthetic false")
    elif is_v2 and not (isinstance(rec["round"], str) and rec["round"].startswith("adjudication-")):
        errors.append(f"{where}: round must start with 'adjudication-'")
    if rec["codebook_version"] != ctx.schema["schema_version"]:
        errors.append(f"{where}: adjudicated under {rec['codebook_version']}, but checked against {ctx.schema['schema_version']}")
    expected_rounds = {c: pair[c]["round"] for c in coders}
    if rec["codings"] != expected_rounds:
        errors.append(f"{where}: codings must name the rounds of the latest codings {expected_rounds}")
    if vd._date(rec["adjudicated_at"]) is None:
        errors.append(f"{where}: adjudicated_at must be a date")
    readers = rec["readers"]
    if not isinstance(readers, dict) or not readers or not all(vd._is_str(k) and vd._is_str(v) for k, v in readers.items()):
        errors.append(f"{where}: readers maps reader ids to specific model names")
        readers = {}
    ca, cb = coders
    want = disagreements(ctx.schema, pair[ca], pair[cb])
    if not isinstance(rec["fields"], dict):
        errors.append(f"{where}: fields must be an object keyed by field id")
        fields = {}
    else:
        fields = rec["fields"]
        if sorted(fields) != sorted(want):
            errors.append(f"{where}: fields must be exactly the disagreements {sorted(want)}")
    for fid, e in sorted(fields.items()):
        w = f"{where}.{fid}"
        if fid not in ctx.fields or not isinstance(e, dict) or set(e) != FIELD_KEYS:
            errors.append(f"{w}: keys must be {sorted(FIELD_KEYS)}")
            continue
        field = ctx.fields[fid]
        choice, picks = e["choice"], e["picks"]
        if not isinstance(choice, str):
            errors.append(f"{w}: choice must be a string in {choices}")
            continue
        check_light(field, e["status"], e["value"], e["unknown_reason"], ctx, w, errors)
        if choice in coders:
            if not same(field, e, pair[choice]["fields"][fid]):
                errors.append(f"{w}: status/value must equal {choice}'s coding")
            elif e["unknown_reason"] != pair[choice]["fields"][fid].get("unknown_reason"):
                errors.append(f"{w}: unknown_reason must equal {choice}'s coding")
        elif choice == "neither":
            if any(same(field, e, pair[c]["fields"][fid]) for c in coders):
                errors.append(f"{w}: neither, but the reading equals a coder's")
        else:
            errors.append(f"{w}: choice must be one of {choices}")
        _check_picks_settled(choice, picks, e["settled_by"], readers, choices, w, errors)
        if strict and choice == "neither" and e["status"] == "known":
            given = rec.get("facets") if isinstance(rec.get("facets"), dict) else {}
            given = given.get(fid) if isinstance(given.get(fid), dict) else {}
            for fc in _strict_facets(field):
                if fc["id"] not in given:
                    errors.append(f"{w}: neither + known needs {fc['id']} adjudicated explicitly (adjudication-0.2 facets)")
        if not vd._is_str(e["rationale"]) or not isinstance(e["evidence"], str):
            errors.append(f"{w}: rationale and evidence are text")
    if is_v2:
        want_facets = facet_disagreements(ctx.schema, pair[ca], pair[cb])
        facets_rec = rec.get("facets", {})
        if not isinstance(facets_rec, dict):
            errors.append(f"{where}.facets: must be an object keyed by field id")
            facets_rec = {}
        for fid, req_fcs in sorted(want_facets.items()):
            got_fcs = facets_rec.get(fid) if isinstance(facets_rec.get(fid), dict) else {}
            missing = [fc_id for fc_id in req_fcs if fc_id not in got_fcs]
            if missing:
                errors.append(f"{where}.facets.{fid}: missing differing facets {missing}")
        for fid, fdict in sorted(facets_rec.items()):
            if fid not in ctx.fields or not isinstance(fdict, dict):
                errors.append(f"{where}.facets.{fid}: unknown field or non-object")
                continue
            field = ctx.fields[fid]
            for fc_id, fe in sorted(fdict.items()):
                w = f"{where}.facets.{fid}.{fc_id}"
                fc = _facet_spec(field, fc_id)
                if fc is None:
                    errors.append(f"{w}: unknown facet {fc_id!r} for {fid}")
                    continue
                if fid not in fields and fc_id not in want_facets.get(fid, []):
                    errors.append(f"{w}: facet did not disagree and main field was not adjudicated")
                    continue
                if not isinstance(fe, dict) or set(fe) != FACET_FIELD_KEYS:
                    errors.append(f"{w}: keys must be {sorted(FACET_FIELD_KEYS)}")
                    continue
                choice = fe["choice"]
                if choice in coders:
                    cval = (pair[choice]["fields"][fid].get("facets") or {}).get(fc_id)
                    if not same_facet(fc, fe["value"], cval):
                        errors.append(f"{w}: value must equal {choice}'s facet coding")
                elif choice == "neither":
                    if fid not in fields and any(
                            same_facet(fc, fe["value"], (pair[c]["fields"][fid].get("facets") or {}).get(fc_id))
                            for c in coders):
                        errors.append(f"{w}: neither, but the facet reading equals a coder's")
                else:
                    errors.append(f"{w}: choice must be one of {choices}")
                if fc in _strict_facets(field):
                    check_facet_light(field, fc, fe["value"], w, errors)
                coupled = fid in fields and fc_id not in want_facets.get(fid, [])
                _check_picks_settled(choice, fe["picks"], fe["settled_by"], readers, choices, w, errors,
                                     allow_coupled_third=coupled)
                if not vd._is_str(fe["rationale"]) or not isinstance(fe["evidence"], str):
                    errors.append(f"{w}: rationale and evidence are text")
    if strict and not is_v2:  # 0.1 records cannot settle facets, so differing strict ones have no decision
        for fid, fc_ids in sorted(facet_disagreements(ctx.schema, pair[ca], pair[cb]).items()):
            differing = [fc["id"] for fc in _strict_facets(ctx.fields[fid]) if fc["id"] in fc_ids]
            if differing:
                errors.append(f"{where}.{fid}: differing {differing} need adjudication-0.2")
    vd.check_no_local_paths(rec, where, errors)
    if not errors:
        merged = merged_fields(pair[ca], rec, pair=pair, fields=ctx.fields if strict else None)
        vd.check_conditions(merged, where, ctx, errors)
        if is_v2:
            touched = sorted(set(fields) | set((rec.get("facets") or {}).keys()))
            for fid in touched:
                if ctx.fields[fid].get("facets"):
                    vd.check_facets(ctx.fields[fid], merged[fid], f"{where}.{fid}", errors)
        else:
            touched = []
        if strict:
            for fid, field in ctx.fields.items():
                declared = _strict_facets(field)
                if declared and fid in merged and fid not in touched:
                    have = merged[fid].get("facets")
                    have = have if isinstance(have, dict) else {}
                    only = {**merged[fid], "facets": {fc["id"]: have[fc["id"]] for fc in declared if fc["id"] in have}}
                    vd.check_facets({**field, "facets": declared}, only, f"{where}.{fid}", errors)
            vd.check_gate_rules(merged, where, errors)
    return errors


def load_schema(path):
    """A codebook named with --schema; ValueError says what is wrong with it."""
    try:
        schema = td.load_json(path)
        if not isinstance(schema, dict):
            raise ValueError("expected a JSON object")
        vd.parse_schema_version(schema.get("schema_version"))
        problems = vd.check_definitions(schema)
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"--schema {Path(path).name}: {exc}") from None
    if problems:
        raise ValueError(f"--schema {Path(path).name}: {problems[0]}")
    return schema


def codebooks(root=HERE, extra=None):
    """schema_version -> schema: the current fields.json, the copies archived with earlier rounds, and `extra`
    (a codebook the caller named explicitly)."""
    out = {}
    for p in sorted((root / "batches").glob("*/fields-*.json")) + [root / "data" / "schema" / "fields.json"]:
        s = td.load_json(p)
        out[s["schema_version"]] = s
    if extra:
        out[extra["schema_version"]] = extra
    return out


def _codings_for_record(rec, latest, round_cache, root):
    """Resolve the coding pair named by rec['codings'], falling back to latest_codings."""
    cid = rec.get("config_id") if isinstance(rec, dict) else None
    ref = rec.get("codings") if isinstance(rec, dict) else None
    if not (isinstance(cid, str) and cid and isinstance(ref, dict) and len(ref) >= 2):
        return latest
    pair = {}
    for coder, rnd in ref.items():
        if not isinstance(rnd, str):
            return latest
        if rnd not in round_cache:
            round_cache[rnd] = td.codings_for_round(rnd, root)
        cfg_recs = round_cache[rnd].get(cid, {})
        if coder not in cfg_recs:
            return latest
        pair[coder] = cfg_recs[coder]
    return {cid: (next(iter(ref.values())), pair)}


def check_all(root=HERE, schema=None):
    root = Path(root)
    books = codebooks(root, schema)
    ctxs = {}
    latest = td.latest_codings(root)
    round_cache = {}
    errors = []
    paths = sorted((root / "data" / "adjudications").glob("*.json"))
    paths += sorted((root / "batches").glob("*/adjudications/*.json"))
    for p in paths:
        try:
            rec = td.load_json(p)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            errors.append(f"adjudications/{p.name}: invalid JSON ({exc})")
            continue
        if not isinstance(rec, dict):
            errors.append(f"adjudications/{p.name}: expected a JSON object")
            continue
        if rec.get("config_id") != p.stem:
            errors.append(f"adjudications/{p.name}: file name must equal config_id")
        ver = rec.get("codebook_version")
        if not isinstance(ver, str) or ver not in books:
            errors.append(f"adjudications/{p.name}: codebook {ver!r} is neither current nor archived under batches/")
            continue
        if ver not in ctxs:
            ctxs[ver] = vd.Context(books[ver])
        codings = _codings_for_record(rec, latest, round_cache, root)
        errors += check_adjudication(rec, codings, ctxs[ver])
    return errors


def lint_adjudication(rec, codings, ctx):
    """Advisory lint findings for one adjudication record (does not fail hard validation)."""
    if not isinstance(rec, dict):
        return []
    cid = rec.get("config_id")
    where = f"adjudications/{cid}"
    findings = []
    if cid not in codings:
        return findings
    _, pair = codings[cid]
    coders = _pair_coders(pair)
    is_v2 = rec.get("schema_version") == SCHEMA_VERSION_V2
    fields = rec.get("fields") if isinstance(rec.get("fields"), dict) else {}
    facets_rec = rec.get("facets") if isinstance(rec.get("facets"), dict) else {}
    for fid, e in sorted(fields.items()):
        if not isinstance(e, dict) or fid not in ctx.fields:
            continue
        picks = e.get("picks") if isinstance(e.get("picks"), dict) else {}
        if e.get("settled_by") == "third_reader" and "r1" in picks and "r2" in picks and picks["r1"] == picks["r2"]:
            findings.append(f"LINT L10 {where}.{fid}: third_reader has identical first two picks ({picks['r1']})")
        if is_v2 and e.get("choice") == "neither" and e.get("status") == "known":
            req_fcs = [fc["id"] for fc in ctx.fields[fid].get("facets", []) if not fc.get("optional")]
            got_fcs = facets_rec.get(fid) if isinstance(facets_rec.get(fid), dict) else {}
            ca, cb = coders
            for fc_id in req_fcs:
                va = (pair[ca]["fields"][fid].get("facets") or {}).get(fc_id)
                vb = (pair[cb]["fields"][fid].get("facets") or {}).get(fc_id)
                fc = _facet_spec(ctx.fields[fid], fc_id)
                if fc is not None and not same_facet(fc, va, vb) and fc_id not in got_fcs:
                    findings.append(f"LINT L9 {where}.{fid}.{fc_id}: main field is neither with differing coder facets, but facet is not explicitly adjudicated")
    if is_v2:
        for fid, fdict in sorted(facets_rec.items()):
            if fid not in ctx.fields or not isinstance(fdict, dict):
                continue
            for fc_id, fe in sorted(fdict.items()):
                if not isinstance(fe, dict):
                    continue
                fc = _facet_spec(ctx.fields[fid], fc_id)
                picks = fe.get("picks") if isinstance(fe.get("picks"), dict) else {}
                if fe.get("settled_by") == "third_reader" and "r1" in picks and "r2" in picks and picks["r1"] == picks["r2"]:
                    findings.append(f"LINT L10 {where}.facets.{fid}.{fc_id}: third_reader has identical first two picks ({picks['r1']})")
                if fc is not None and fid in fields and fe.get("choice") == "neither":
                    if any(same_facet(fc, fe.get("value"), (pair[c]["fields"][fid].get("facets") or {}).get(fc_id)) for c in coders):
                        findings.append(f"LINT L10 {where}.facets.{fid}.{fc_id}: coupled facet marked neither but equals a coder's value")
    return findings


def lint_all(root=HERE, schema=None):
    """Advisory lint across current and archived adjudication records."""
    root = Path(root)
    books = codebooks(root, schema)
    ctxs = {}
    latest = td.latest_codings(root)
    round_cache = {}
    findings = []
    seen = {}
    paths = sorted((root / "data" / "adjudications").glob("*.json"))
    paths += sorted((root / "batches").glob("*/adjudications/*.json"))
    for p in paths:
        try:
            rec = td.load_json(p)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict):
            continue
        key = (repr(rec.get("round")), repr(rec.get("config_id")))
        if key in seen and seen[key] != rec:
            findings.append(f"LINT L10 adjudications/{p.name}: duplicate (round, config_id)={key} with differing content")
        seen[key] = rec
        ver = rec.get("codebook_version")
        if not isinstance(ver, str) or ver not in books or not isinstance(rec.get("config_id"), str):
            continue  # check_all reports these
        if ver not in ctxs:
            ctxs[ver] = vd.Context(books[ver])
        codings = _codings_for_record(rec, latest, round_cache, root)
        findings += lint_adjudication(rec, codings, ctxs[ver])
    return findings


def prepare_pairs(schema, with_facets, root=HERE):
    """The coding pairs of the round in data/codings; ValueError unless every config there has a complete pair."""
    folder = root / "data" / "codings"
    cids = {p.stem for p in folder.glob("*/*.json")}
    pairs = td.load_round_codings(folder, root=root) if cids else {}
    if not cids or cids - set(pairs):
        raise ValueError(f"data/codings has no complete coding pair for {sorted(cids - set(pairs)) or 'any config'}")
    records = [r for _, rec in pairs.values() for r in rec.values()]
    rounds = set()
    versions = set()
    for r in records:
        rnd = r.get("round")
        if not isinstance(rnd, str) or not rnd.strip():
            raise ValueError(f"coding has invalid round {rnd!r}")
        rounds.add(rnd)
        ver = r.get("codebook_version")
        vd.parse_schema_version(ver)  # raises ValueError on non-string or malformed version
        versions.add(ver)
    if len(rounds) != 1:
        raise ValueError("data/codings mixes rounds, so there is no complete pair for one target round")
    if vd.is_gated(schema) or any(vd.is_gated({"schema_version": v}) for v in versions):
        if versions != {schema["schema_version"]}:
            raise ValueError(f"codings use {sorted(versions)} but the codebook is {schema['schema_version']} (see --schema)")
        if not with_facets:
            raise ValueError("from fields-0.12 adjudication needs facets; pass --with-facets")
    return pairs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="write blinded 甲/乙 inputs per config and labels.json")
    p.add_argument("outdir", type=Path)
    p.add_argument("--seed", type=int, default=20261124)
    p.add_argument("--with-facets", action="store_true", help="include facet disagreements for adjudication-0.2")
    c = sub.add_parser("check", help="validate data/adjudications")
    c.add_argument("--lint", action="store_true", help="also print advisory lint findings without failing")
    c.add_argument("--lint-strict", action="store_true", help="fail if advisory lint findings are present")
    p.add_argument("--force", action="store_true", help="write into a non-empty OUTDIR")
    for cmd in (p, c):
        cmd.add_argument("--schema", type=Path, help="load this codebook explicitly")
    args = ap.parse_args(argv)
    try:
        named = load_schema(args.schema) if args.schema else None
    except ValueError as exc:
        print(exc)
        return 1
    if args.cmd == "check":
        errors = check_all(schema=named)
        for e in errors:
            print(e)
        lints = lint_all(schema=named) if (args.lint or args.lint_strict) else []
        for l in lints:
            print(l)
        return 1 if (errors or (args.lint_strict and lints)) else 0
    schema = named or td.load_json(HERE / "data" / "schema" / "fields.json")
    try:
        pairs = prepare_pairs(schema, args.with_facets)
        if args.outdir.exists() and not args.force and (not args.outdir.is_dir() or any(args.outdir.iterdir())):
            raise ValueError(f"{args.outdir} is not an empty directory; choose a new one or pass --force")
    except (OSError, ValueError) as exc:
        print(f"prepare: {exc}")
        return 1
    inputs = blind_inputs(schema, pairs, args.seed, include_facets=args.with_facets)
    args.outdir.mkdir(parents=True, exist_ok=True)
    labels = {}
    for cid, (lab, files) in inputs.items():
        d = args.outdir / cid
        d.mkdir(parents=True, exist_ok=True)
        for name, body in files.items():
            (d / f"{name}.json").write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        labels[cid] = lab
    (args.outdir / "labels.json").write_text(json.dumps(labels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.with_facets:
        n_main = sum(len(f["甲"]["main_fields"]) for _, f in inputs.values())
        n_fac = sum(sum(len(v) for v in f["甲"]["facet_fields"].values()) for _, f in inputs.values())
        print(f"{len(inputs)} configs, {n_main} fields, {n_fac} facets")
    else:
        print(f"{len(inputs)} configs, {sum(len(f['甲']['fields']) for _, f in inputs.values())} fields")
    return 0


if __name__ == "__main__":
    sys.exit(main())
