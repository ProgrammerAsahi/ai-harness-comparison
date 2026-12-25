#!/usr/bin/env python3
"""MIT. Compare independent codings of the same configuration, field by field.

For every configuration coded by two or more coders, each coder pair is compared on all
codebook fields. Output: per-pair agreement rates and a per-field disagreement summary,
ordered by field so the codebook can be revised where coders part ways (report §14.1).
When a set field differs, each row and each pair counts the relation: a_subset / b_subset
(one side lists only a subset of the other's members), overlap, or disjoint.
Codings are validated first; invalid data stops the comparison.

  python3 studies/harness-quantification/compare_codings.py [--config ID ...] [--coders a,b] [--json]
  python3 studies/harness-quantification/compare_codings.py --fixtures     synthetic fixtures
  python3 studies/harness-quantification/compare_codings.py --round recode-1 [--codings-dir DIR | --current] [--schema PATH]

--round keeps only codings whose internal round field equals the request (others are listed as
excluded) and requires archived batches/<round>/ unless --current or --codings-dir is given;
--codings-dir reads an explicit folder; --current explicitly reads active data/codings/;
--schema compares under another codebook. In these explicit modes an empty result exits non-zero,
and each pair compares a non-optional facet only when both coders recorded its key on that config
(an explicit null counts as collected and unknown; an absent key is masked as not collected).
"""
import argparse
import itertools
import json
import sys
from collections import defaultdict
from pathlib import Path

from validate_data import DATA, FIXTURES, Context, validate_tree

KNOWN = ("known", "known_absent")


def _norm(field, value):
    return sorted(value) if field["type"] in ("set", "conditional_set") and isinstance(value, list) else value


def compare_entry(field, a, b):
    """Classify one field for one coder pair."""
    sa, sb = a["status"], b["status"]
    out = {"field": field["id"]}
    if sa in KNOWN and sb in KNOWN:
        va, vb = _norm(field, a["value"]), _norm(field, b["value"])
        if va == vb:
            out["outcome"] = "agree_value"
        else:
            out["outcome"] = "value_differs"
            if isinstance(va, list):
                union = set(va) | set(vb)
                out["jaccard_distance"] = round(1 - len(set(va) & set(vb)) / len(union), 4) if union else 0.0
                if isinstance(vb, list):
                    sa, sb = set(va), set(vb)
                    # an empty side is a proper subset of the non-empty one
                    out["set_relation"] = ("a_subset" if sa < sb else
                                           "b_subset" if sb < sa else
                                           "overlap" if sa & sb else "disjoint")
        facets = {}
        for fc in field.get("facets", []):
            fa, fb = (a.get("facets") or {}).get(fc["id"]), (b.get("facets") or {}).get(fc["id"])
            if fc.get("optional"):  # left out means "nothing to list"; compared only when someone listed something
                fa, fb = fa or [], fb or []
                if not fa and not fb:
                    continue
            if fa is None or fb is None:
                facets[fc["id"]] = "both_unknown" if fa is None and fb is None else "one_unknown"
            else:
                same = sorted(fa) == sorted(fb) if isinstance(fa, list) and isinstance(fb, list) else fa == fb
                facets[fc["id"]] = "agree" if same else "differs"
        if facets:
            out["facets"] = facets
    elif sa == sb == "unknown":
        out["outcome"] = "agree_unknown"
        if a.get("unknown_reason") != b.get("unknown_reason"):
            out["reason_differs"] = True
    elif sa == sb == "not_applicable":
        out["outcome"] = "agree_not_applicable"
    else:
        out["outcome"] = "status_differs"
    return out


def compare_pair(schema, rec_a, rec_b):
    fields = {f["id"]: f for f in schema["fields"]}
    rows = [compare_entry(fields[fid], rec_a["fields"][fid], rec_b["fields"][fid]) for fid in fields]
    n = len(rows)
    count = defaultdict(int)
    relations = {name: 0 for name in ("a_subset", "b_subset", "overlap", "disjoint")}
    for r in rows:
        count[r["outcome"]] += 1
        if "set_relation" in r:
            relations[r["set_relation"]] += 1
    agree = count["agree_value"] + count["agree_unknown"] + count["agree_not_applicable"]
    both_known = count["agree_value"] + count["value_differs"]
    return {
        "fields": n,
        "outcomes": {k: v for k, v in sorted(count.items()) if v},
        "agreement_rate": round(agree / n, 4),
        "known_agreement_rate": round(count["agree_value"] / both_known, 4) if both_known else None,
        "both_known": both_known,
        "set_relations": relations,
        "rows": rows,
    }


def _show(entry):
    if entry["status"] in KNOWN:
        return json.dumps(entry["value"], ensure_ascii=False)
    if entry["status"] == "unknown":
        return f"unknown({entry.get('unknown_reason')})"
    return entry["status"]


FACET_OUTCOMES = ("agree", "differs", "one_unknown", "both_unknown")


def resolve_codings_dir(root, round_name=None, codings_dir=None, use_active=False):
    """The folder holding <coder>/<config>.json for a comparison, and whether it is the active tree.

    An explicit codings_dir wins; use_active explicitly selects active <root>/codings/. With only
    round_name, archived batches/<round>/ next to the data root is required — if it is missing,
    raise ValueError rather than silently falling back to active <root>/codings/.
    """
    root = Path(root)
    active = root / "codings"
    if codings_dir is not None and use_active:
        raise ValueError("cannot combine codings_dir with --current / use_active")
    if codings_dir is not None:
        folder = Path(codings_dir)
        if not folder.is_dir():
            raise ValueError(f"codings directory does not exist: {folder}")
        return folder, folder.resolve() == active.resolve()
    if use_active:
        if not active.is_dir():
            raise ValueError(f"active codings directory does not exist: {active}")
        return active, True
    if round_name is not None:
        archived = root.parent / "batches" / round_name
        if archived.is_dir():
            return archived, False
        raise ValueError(
            f"archived codings directory does not exist for round {round_name!r}: {archived} "
            "(not falling back to active codings/; pass --current or --codings-dir to read active codings)"
        )
    return active, True


def pair_collected_facets(schema, rec_a, rec_b):
    """For one coder pair, split declared facets on both-known fields into (keep, uncollected).

    A non-optional facet is collected on a pair only when both coders recorded its key in
    entry["facets"] (an explicit null value still counts as collected and produces both_unknown /
    one_unknown; an absent key means that coder did not collect the facet on this config).
    Optional facets (such as 'unresolved') treat omission as empty and are kept whenever either
    side recorded the key.
    """
    keep, uncollected = set(), set()
    fields_a = rec_a.get("fields") or {}
    fields_b = rec_b.get("fields") or {}
    for f in schema["fields"]:
        fid = f["id"]
        ea, eb = fields_a.get(fid), fields_b.get(fid)
        if not isinstance(ea, dict) or not isinstance(eb, dict):
            continue
        if ea.get("status") not in KNOWN or eb.get("status") not in KNOWN:
            continue
        fa = ea.get("facets") if isinstance(ea.get("facets"), dict) else {}
        fb = eb.get("facets") if isinstance(eb.get("facets"), dict) else {}
        for fc in f.get("facets", []):
            key = (fid, fc["id"])
            if fc.get("optional"):
                if fc["id"] in fa or fc["id"] in fb:
                    keep.add(key)
            elif fc["id"] in fa and fc["id"] in fb:
                keep.add(key)
            else:
                uncollected.add(key)
    return keep, uncollected


def masked_schema(schema, keep):
    """A copy of schema whose facets are limited to the (field id, facet id) pairs in keep."""
    fields = []
    for f in schema["fields"]:
        g = dict(f)
        if "facets" in f:
            g["facets"] = [fc for fc in f["facets"] if (f["id"], fc["id"]) in keep]
        fields.append(g)
    return {**schema, "fields": fields}


def _well_formed(rec, schema):
    """Why a coding read from an unvalidated folder cannot be compared, or None."""
    if not isinstance(rec, dict) or not isinstance(rec.get("config_id"), str):
        return "missing config_id"
    if not isinstance(rec.get("coder"), dict) or not isinstance(rec["coder"].get("id"), str):
        return "missing coder.id"
    fields = rec.get("fields")
    if not isinstance(fields, dict):
        return "missing fields"
    missing = [f["id"] for f in schema["fields"]
               if not isinstance(fields.get(f["id"]), dict) or "status" not in fields[f["id"]]]
    return f"fields without a status: {', '.join(missing)}" if missing else None


def compare_tree(root, ctx, configs=None, coders=None, round_name=None, codings_dir=None, schema=None,
                 use_active=False):
    """Compare every config coded by two or more coders.

    With no keyword beyond configs/coders this is the original behaviour: validate root, compare
    root/codings/ under ctx.schema. round_name, codings_dir, schema and use_active make the
    comparison explicit (see resolve_codings_dir): files whose internal round differs from
    round_name are left out and listed in "excluded"; each pair compares a non-optional facet only
    when both coders recorded its key on that config (so a sub-dimension uncollected on a config
    is listed in facets_not_compared instead of being counted as both_unknown, while an explicit
    null value still counts as collected and unknown); and each pair also carries facet_outcomes,
    facets_not_compared, and main_value_differs.
    """
    explicit = round_name is not None or codings_dir is not None or schema is not None or use_active
    try:
        folder, active = resolve_codings_dir(root, round_name, codings_dir, use_active=use_active)
    except ValueError as exc:
        return None, [str(exc)]
    if active:
        errors = validate_tree(root, ctx)
        if errors:
            return None, errors
    cmp_schema = schema if schema is not None else ctx.schema
    by_config, excluded = defaultdict(dict), []
    for p in sorted(folder.glob("*/*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            if not explicit:
                raise
            excluded.append({"file": f"{p.parent.name}/{p.name}", "reason": f"unreadable JSON ({exc})"})
            continue
        if explicit:
            problem = _well_formed(rec, cmp_schema)
            if problem:
                excluded.append({"file": f"{p.parent.name}/{p.name}", "reason": problem})
                continue
            if round_name is not None and rec.get("round") != round_name:
                excluded.append({"file": f"{p.parent.name}/{p.name}", "config_id": rec["config_id"],
                                 "coder": rec["coder"]["id"], "reason": "round_mismatch",
                                 "detail": f"internal round {rec.get('round')!r} != requested {round_name!r}"})
                continue
        if configs and rec["config_id"] not in configs:
            continue
        if coders and rec["coder"]["id"] not in coders:
            continue
        by_config[rec["config_id"]][rec["coder"]["id"]] = rec
    masked_out = set()
    pairs, per_field = [], defaultdict(lambda: {"compared": 0, "agree": 0, "status_differs": 0, "value_differs": 0,
                                                 "reason_differs": 0, "facet_compared": 0, "facet_differs": 0,
                                                 "cases": [], "proposals": []})
    for cid, recs in sorted(by_config.items()):
        for ca, cb in itertools.combinations(sorted(recs), 2):
            pair_schema = cmp_schema
            pair_uncollected = set()
            if explicit:
                keep, pair_uncollected = pair_collected_facets(cmp_schema, recs[ca], recs[cb])
                masked_out |= pair_uncollected
                pair_schema = masked_schema(cmp_schema, keep)
            result = compare_pair(pair_schema, recs[ca], recs[cb])
            pair = {"config_id": cid, "coders": [ca, cb], **{k: v for k, v in result.items() if k != "rows"}}
            if explicit:
                fo = {k: 0 for k in FACET_OUTCOMES}
                for row in result["rows"]:
                    for outcome in row.get("facets", {}).values():
                        fo[outcome] += 1
                pair["facet_outcomes"] = fo
                pair["facets_not_compared"] = [f"{fid}.{fc}" for fid, fc in sorted(pair_uncollected)]
                pair["main_value_differs"] = (result["outcomes"].get("status_differs", 0)
                                              + result["outcomes"].get("value_differs", 0))
            pairs.append(pair)
            for row in result["rows"]:
                fid, s = row["field"], per_field[row["field"]]
                s["compared"] += 1
                if row["outcome"].startswith("agree"):
                    s["agree"] += 1
                else:
                    s[row["outcome"]] += 1
                    case = {"config_id": cid, ca: _show(recs[ca]["fields"][fid]), cb: _show(recs[cb]["fields"][fid]),
                            "outcome": row["outcome"]}
                    if "jaccard_distance" in row:
                        case["jaccard_distance"] = row["jaccard_distance"]
                    if "set_relation" in row:
                        case["set_relation"] = row["set_relation"]
                    s["cases"].append(case)
                for facet_id, outcome in row.get("facets", {}).items():
                    s["facet_compared"] += 1
                    if outcome in ("differs", "one_unknown"):
                        s["facet_differs"] += 1
                        show = lambda c: json.dumps((recs[c]["fields"][fid].get("facets") or {}).get(facet_id),
                                                    ensure_ascii=False)
                        s["cases"].append({"config_id": cid, "facet": facet_id, ca: show(ca), cb: show(cb),
                                           "outcome": f"facet_{outcome}"})
                if row.get("reason_differs"):
                    s["reason_differs"] += 1
                    s["cases"].append({"config_id": cid, ca: _show(recs[ca]["fields"][fid]),
                                       cb: _show(recs[cb]["fields"][fid]), "outcome": "unknown_reason_differs"})
        for coder, rec in sorted(recs.items()):
            for fid, entry in rec["fields"].items():
                for prop in (entry.get("vocabulary_proposals", []) if isinstance(entry, dict) else []):
                    per_field[fid]["proposals"].append({"config_id": cid, "coder": coder, **prop})
    fields_out = []
    for f in cmp_schema["fields"]:
        s = per_field.get(f["id"])
        if not s:
            continue
        fields_out.append({"field": f["id"], "question": f["question"],
                           "agreement_rate": round(s["agree"] / s["compared"], 4) if s["compared"] else None, **s})
    out = {"pairs": pairs, "fields": fields_out,
           "note": "Agreement counts equal statuses and equal values; both-unknown is counted as agreement on status "
                   "but reported separately, because it carries no shared evidence (report §8.1). Facets are "
                   "compared only where both coders know the value, and are counted apart from field agreement."}
    if explicit:
        out.update({
            "round": round_name,
            "codings_dir": str(folder),
            "schema_version": cmp_schema.get("schema_version"),
            "excluded": excluded,
            "unpaired": sorted(cid for cid, recs in by_config.items() if len(recs) < 2),
            "facets_not_compared": [f"{fid}.{fc}" for fid, fc in sorted(masked_out)],
        })
    return out, []


def render_text(result):
    out = ["# Pair agreement"]
    for p in result["pairs"]:
        o = p["outcomes"]
        known = "n/a" if p["known_agreement_rate"] is None else f"{p['known_agreement_rate']:.0%}"
        out.append(f"{p['config_id']}  {p['coders'][0]} vs {p['coders'][1]}: agreement {p['agreement_rate']:.0%} "
                   f"({p['fields']} fields); both known {p['both_known']}, agreeing {known}; "
                   f"both unknown {o.get('agree_unknown', 0)}; status differs {o.get('status_differs', 0)}; "
                   f"value differs {o.get('value_differs', 0)}")
        sr = p["set_relations"]
        out.append(f"  set relations: a_subset {sr['a_subset']}, b_subset {sr['b_subset']}, "
                   f"overlap {sr['overlap']}, disjoint {sr['disjoint']}")
    out += ["", "# Fields with disagreements or proposals (codebook revision list)"]
    shown = 0
    for f in result["fields"]:
        if not f["cases"] and not f["proposals"] and not f["reason_differs"]:
            continue
        shown += 1
        facets = f"; facets differ {f['facet_differs']} of {f['facet_compared']}" if f["facet_compared"] else ""
        out.append(f"{f['field']} {f['question']}: agreement {f['agreement_rate']:.0%} over {f['compared']}; "
                   f"status differs {f['status_differs']}, value differs {f['value_differs']}, "
                   f"unknown reasons differ {f['reason_differs']}{facets}")
        for c in f["cases"]:
            detail = ", ".join(f"{k}={v}" for k, v in c.items() if k not in ("config_id", "outcome"))
            out.append(f"  - {c['config_id']} {c['outcome']}: {detail}")
        for p in f["proposals"]:
            out.append(f"  + proposal by {p['coder']} on {p['config_id']}: {p['value']} — {p['definition']}")
    if not shown:
        out.append("(none)")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", action="append", help="limit to these config ids")
    ap.add_argument("--coders", help="comma-separated coder ids to compare")
    ap.add_argument("--fixtures", action="store_true", help="compare the synthetic fixtures instead of real data")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--round", help="compare only codings whose internal round is this one "
                                    "(requires archived batches/<round>/ unless --current or --codings-dir is given)")
    ap.add_argument("--codings-dir", help="read <coder>/<config>.json from this folder instead")
    ap.add_argument("--current", action="store_true",
                    help="explicitly read active data/codings/ instead of archived batches/<round>/")
    ap.add_argument("--schema", help="codebook JSON to compare under (default: data/schema/fields.json)")
    args = ap.parse_args(argv)
    root = FIXTURES if args.fixtures else DATA
    ctx = Context(synthetic=args.fixtures)
    schema = None
    if args.schema:
        try:
            schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
            if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
                raise ValueError("no 'fields' list")
        except (OSError, ValueError) as exc:
            print(f"Error: cannot read schema {args.schema}: {exc}", file=sys.stderr)
            return 2
    explicit = args.round is not None or args.codings_dir is not None or args.schema is not None or args.current
    result, errors = compare_tree(root, ctx, args.config, args.coders.split(",") if args.coders else None,
                                  round_name=args.round, codings_dir=args.codings_dir, schema=schema,
                                  use_active=args.current)
    if errors:
        print("Validation failed; fix these before comparing:", *errors, sep="\n")
        return 1
    if not result["pairs"]:
        if explicit:
            where = result.get("codings_dir")
            print(f"Error: no configuration has a complete pair of codings in {where}"
                  + (f" for round {args.round}" if args.round else "")
                  + f" ({len(result.get('excluded', []))} file(s) excluded).", file=sys.stderr)
            for e in result.get("excluded", []):
                print(f"  excluded {e['file']}: {e['reason']}" + (f" ({e['detail']})" if "detail" in e else ""),
                      file=sys.stderr)
            return 1
        print("No configuration has two codings yet.")
        return 0
    for e in result.get("excluded", []):
        print(f"Warning: excluded {e['file']}: {e['reason']}" + (f" ({e['detail']})" if "detail" in e else ""),
              file=sys.stderr)
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else render_text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
