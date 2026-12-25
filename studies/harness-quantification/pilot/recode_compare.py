"""Compare a recode round with the batches its configs were first coded in.

  python3 studies/harness-quantification/pilot/recode_compare.py [round]      # default: recode-1
  python3 studies/harness-quantification/pilot/recode_compare.py --base-round recode-2 --target-round recode-3 [--target-current] [--json]

The explicit form compares two named rounds over the configs both actually coded, reading each
from batches/<round>/ (the target from data/codings/ only with --target-current). A missing
folder is an error, never a silent fallback; codings whose internal round differs are left out
and listed with the other unpaired configs; same-id coders whose model or prompt_version changed
are flagged; and when the codebook versions differ only the main field values are compared.

For each config the round lists with role "recode", three pairs are compared field by field with
compare_codings.compare_pair under the current codebook: the two original codings (archived in
batches/<original round>/), the two new codings (data/codings/ while the round is current,
batches/<round>/ once a codebook revision has archived it), and each coder's new coding against
its own original. Fields are split into those whose definition the latest codebook revision touched
(REVISED) and the rest. Agreement counts the same outcomes as compare_codings.py and has no chance
correction. compare_round computes and returns the numbers; main only prints them. Run from the
repository root.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from compare_codings import compare_pair  # noqa: E402
from trial_distance import round_coders  # noqa: E402

# fields whose definitions or values each codebook revision touched (definition-decisions-*.md)
REVISED = set("F04 F05 F06 F09 F10 F11 F12 F13 F16 F19 F21 F22 F23 F25 F26 F27 F28 F30 F33 F34 F35 F36".split())
REVISED_011 = set("F03 F04 F11 F12 F19 F20 F21 F23 F24 F25 F28 F31 F32 F33 F36".split())
REVISED_BY_ROUND = {"recode-1": REVISED, "recode-2": REVISED_011}
AGREE = ("agree_value", "agree_unknown", "agree_not_applicable")


def load(p):
    return json.loads(p.read_text(encoding="utf-8"))


def compare_round(name="recode-1", root=None, revised=None, base_round=None, target_round=None, **kw):
    """Compare one recode round with the batches its configs were first coded in.

    root is the study directory (studies/harness-quantification), read only; it defaults to the
    repository's own study directory, so tests can pass a temporary one. Returns
    {"rows": [...], "per_field": {fid: [configs agreeing in the original batch,
    configs agreeing in this round]}, "new_coders": [c1, c2], "revised": [...]}.
    Each row is one config: config_id, first_round (the original batch name), the original pair's
    and the new pair's agreement rates, each new coder's new-vs-own-original agreement rate (None
    when that coder did not code the original batch), and the (agreements, fields) split between
    the revised and the other fields in both rounds.

    Passing base_round and target_round (both, or neither) switches to compare_rounds: an
    explicit two-round comparison over the configs both rounds actually coded; extra keyword
    arguments go to it.
    """
    if base_round is not None or target_round is not None:
        if base_round is None or target_round is None:
            raise ValueError("base_round and target_round must be given together")
        return compare_rounds(base_round, target_round, root=root, revised=revised, **kw)
    if kw:
        raise TypeError(f"unexpected arguments without base_round/target_round: {sorted(kw)}")
    root = HERE if root is None else Path(root)
    data = root / "data"
    schema = load(data / "schema" / "fields.json")
    rnd = load(data / "rounds" / f"{name}.json")
    rev_fields = set(revised) if revised is not None else REVISED_BY_ROUND.get(name, REVISED)
    archived = root / "batches" / name
    newbase = archived if len(round_coders(archived, name, root)) >= 2 else data / "codings"
    new_coders = round_coders(newbase, name, root)[:2]
    rows, per_field = [], defaultdict(lambda: [0, 0])
    for t in rnd["tools"]:
        if t.get("role") != "recode":
            continue
        cid = t["config_id"]
        first = load(data / "configs" / f"{cid}.json")["round"]
        old_dir = root / "batches" / first
        old_coders = round_coders(old_dir, first, root)[:2]
        old = {c: load(old_dir / c / f"{cid}.json") for c in old_coders}
        new = {c: load(newbase / c / f"{cid}.json") for c in new_coders}
        po = compare_pair(schema, old[old_coders[0]], old[old_coders[1]])
        pn = compare_pair(schema, new[new_coders[0]], new[new_coders[1]])
        selfs = {c: (compare_pair(schema, new[c], old[c])["agreement_rate"] if c in old else None)
                 for c in new_coders}
        split = {}
        for tag, pair in (("old", po), ("new", pn)):
            for rev in (True, False):
                part = [r for r in pair["rows"] if (r["field"] in rev_fields) == rev]
                split[tag, rev] = (sum(r["outcome"] in AGREE for r in part), len(part))
        for a, b in zip(po["rows"], pn["rows"]):
            per_field[a["field"]][0] += a["outcome"] in AGREE
            per_field[a["field"]][1] += b["outcome"] in AGREE
        row = {
            "config_id": cid,
            "first_round": first,
            "original": po["agreement_rate"],
            "new": pn["agreement_rate"],
            "self": selfs,
            "revised_old": split["old", True],
            "revised_new": split["new", True],
            "other_old": split["old", False],
            "other_new": split["new", False],
        }
        for c, rate in selfs.items():
            row[f"{c}_self"] = rate
        rows.append(row)
    return {"rows": rows, "per_field": dict(per_field), "new_coders": list(new_coders), "revised": sorted(rev_fields)}


MAIN_ONLY_NOTE = ("codebook versions differ between the rounds: only the main field values are compared; "
                  "sub-dimensions (facets) added or gates tightened by the newer codebook are not counted as "
                  "main-value revisions")
SAME_NAME_NOTE = "same coder id with a different model or prompt is not a same-model retest"


def round_dir(root, name, current=False):
    """Where round `name`'s codings are: batches/<name>/, or data/codings/ only when current=True.

    Never falls back silently: a missing archive raises ValueError instead of reading the active tree.
    """
    folder = Path(root) / ("data/codings" if current else f"batches/{name}")
    if not folder.is_dir() or not any(folder.glob("*/*.json")):
        where = "active data/codings/" if current else f"archived batches/{name}/"
        raise ValueError(f"round {name!r}: no codings in {where} (not falling back to another folder)")
    return folder


def _read_round(folder, name, root):
    """Ordered coders and {config: {coder: record}} for round `name`, plus rejected files."""
    coders = list(round_coders(folder, name, root))
    recs, rejected = defaultdict(dict), []
    for coder in coders:
        for p in sorted((folder / coder).glob("*.json")):
            try:
                rec = load(p)
            except (OSError, ValueError) as exc:
                rejected.append({"config_id": p.stem, "coder": coder, "round": name,
                                 "reason": "unreadable", "detail": str(exc)})
                continue
            if not isinstance(rec, dict) or rec.get("round") != name:
                got = rec.get("round") if isinstance(rec, dict) else None
                rejected.append({"config_id": p.stem, "coder": coder, "round": name, "reason": "round_mismatch",
                                 "detail": f"internal round {got!r} != requested {name!r}"})
                continue
            if rec.get("config_id") != p.stem:
                rejected.append({"config_id": p.stem, "coder": coder, "round": name, "reason": "config_mismatch",
                                 "detail": f"internal config_id {rec.get('config_id')!r}"})
                continue
            recs[p.stem][coder] = rec
    return coders, recs, rejected


def _coder_profile(recs, coder):
    models, prompts = set(), set()
    for by_coder in recs.values():
        c = (by_coder.get(coder) or {}).get("coder") or {}
        models.add(c.get("model"))
        prompts.add(c.get("prompt_version"))
    return {"model": sorted(models, key=str), "prompt_version": sorted(prompts, key=str)}


def _main_only(schema):
    return {**schema, "fields": [{k: v for k, v in f.items() if k != "facets"} for f in schema["fields"]]}


def compare_rounds(base_round, target_round, root=None, revised=None, schema=None, target_current=False,
                   base_current=False):
    """Compare two explicitly named rounds over the configs both actually coded.

    Each round is read from batches/<round>/ (or data/codings/ when *_current is set explicitly);
    a missing folder raises ValueError rather than reading another one. Every coding's internal
    round must equal the requested name; files that do not are left out and listed in "unpaired".
    The first two coders of each round form its pair. Returns the compare_round row layout plus
    "unpaired" (config_id, reason, detail), "coder_changes" for same-id coders whose model or
    prompt_version changed, "codebook_versions" per round, and "main_only" (True when the rounds
    used different codebook versions; facets are then left out so only the main fields count).
    Raises ValueError when no config has a complete pair in both rounds.
    """
    root = HERE if root is None else Path(root)
    data = root / "data"
    if schema is None:
        schema = load(data / "schema" / "fields.json")
    elif not isinstance(schema, dict):
        schema = load(Path(schema))
    if base_round == target_round and base_current == target_current:
        raise ValueError(f"base and target are the same round {base_round!r}")
    base_dir = round_dir(root, base_round, base_current)
    target_dir = round_dir(root, target_round, target_current)
    base_coders, base_recs, rejected_b = _read_round(base_dir, base_round, root)
    target_coders, target_recs, rejected_t = _read_round(target_dir, target_round, root)
    bpair, tpair = base_coders[:2], target_coders[:2]
    if len(bpair) < 2 or len(tpair) < 2:
        raise ValueError(f"need two coders in each round; {base_round}: {bpair}, {target_round}: {tpair}")
    rev_fields = set(revised) if revised is not None else REVISED_BY_ROUND.get(target_round, set())

    unpaired = [{"config_id": r["config_id"], "reason": r["reason"],
                 "detail": f"{r['round']}/{r['coder']}: {r['detail']}"} for r in rejected_b + rejected_t]
    rejected_ids = {u["config_id"] for u in unpaired}
    paired = []
    for cid in sorted(set(base_recs) | set(target_recs) | rejected_ids):
        b, t = base_recs.get(cid, {}), target_recs.get(cid, {})
        b_ok, t_ok = all(c in b for c in bpair), all(c in t for c in tpair)
        if b_ok and t_ok:
            paired.append(cid)
            continue
        if cid in rejected_ids:
            continue  # already listed with its round/content reason
        if not b and not t:
            continue
        if not b:
            reason, detail = "only_in_target", f"no {base_round} coding"
        elif not t:
            reason, detail = "only_in_base", f"no {target_round} coding"
        elif not b_ok:
            reason, detail = "missing_coder_in_base", f"{base_round} lacks {[c for c in bpair if c not in b]}"
        else:
            reason, detail = "missing_coder_in_target", f"{target_round} lacks {[c for c in tpair if c not in t]}"
        unpaired.append({"config_id": cid, "reason": reason, "detail": detail})
    if not paired:
        raise ValueError(f"no config has a complete coder pair in both {base_round} and {target_round}")

    versions = {}
    for name, recs in ((base_round, base_recs), (target_round, target_recs)):
        versions[name] = sorted({r.get("codebook_version") for cid in paired for r in recs[cid].values()}, key=str)
    main_only = versions[base_round] != versions[target_round] or len(versions[base_round]) > 1 \
        or len(versions[target_round]) > 1
    cmp_schema = _main_only(schema) if main_only else schema

    coder_changes = []
    for c in (c for c in target_coders if c in base_coders):
        before, after = _coder_profile(base_recs, c), _coder_profile(target_recs, c)
        if before != after:
            coder_changes.append({"coder": c, base_round: before, target_round: after, "note": SAME_NAME_NOTE})

    rows, per_field = [], defaultdict(lambda: [0, 0])
    for cid in paired:
        old, new = base_recs[cid], target_recs[cid]
        po = compare_pair(cmp_schema, old[bpair[0]], old[bpair[1]])
        pn = compare_pair(cmp_schema, new[tpair[0]], new[tpair[1]])
        selfs = {c: (compare_pair(cmp_schema, new[c], old[c])["agreement_rate"] if c in old else None)
                 for c in tpair}
        split = {}
        for tag, pair in (("old", po), ("new", pn)):
            for rev in (True, False):
                part = [r for r in pair["rows"] if (r["field"] in rev_fields) == rev]
                split[tag, rev] = (sum(r["outcome"] in AGREE for r in part), len(part))
        for a, b in zip(po["rows"], pn["rows"]):
            per_field[a["field"]][0] += a["outcome"] in AGREE
            per_field[a["field"]][1] += b["outcome"] in AGREE
        row = {"config_id": cid, "first_round": base_round, "original": po["agreement_rate"],
               "new": pn["agreement_rate"], "self": selfs,
               "revised_old": split["old", True], "revised_new": split["new", True],
               "other_old": split["old", False], "other_new": split["new", False]}
        for c, rate in selfs.items():
            row[f"{c}_self"] = rate
        rows.append(row)
    return {"base_round": base_round, "target_round": target_round,
            "base_coders": list(bpair), "new_coders": list(tpair),
            "rows": rows, "per_field": dict(per_field), "revised": sorted(rev_fields),
            "compared_fields": [f["id"] for f in cmp_schema["fields"]],
            "unpaired": sorted(unpaired, key=lambda u: (u["config_id"], u["reason"])),
            "coder_changes": coder_changes, "codebook_versions": versions, "main_only": main_only,
            "notes": [MAIN_ONLY_NOTE] if main_only else []}


def _print_result(result):
    rows, per_field = result["rows"], result["per_field"]
    c1, c2 = result["new_coders"]
    rev_fields = set(result["revised"])
    pct = lambda x: "-" if x is None else f"{100 * x:.0f}"
    print(f"config | first round | original pair | new pair | change | {c1} new vs old | {c2} new vs old | revised fields old->new | other fields old->new")
    for r in rows:
        print(f"{r['config_id']} | {r['first_round']} | {pct(r['original'])} | {pct(r['new'])} | "
              f"{100 * (r['new'] - r['original']):+.0f} | {pct(r[f'{c1}_self'])} | {pct(r[f'{c2}_self'])} | "
              f"{r['revised_old'][0]}/{r['revised_old'][1]} -> {r['revised_new'][0]}/{r['revised_new'][1]} | "
              f"{r['other_old'][0]}/{r['other_old'][1]} -> {r['other_new'][0]}/{r['other_new'][1]}")
    k = len(rows)
    def mean_self(c):
        vals = [r[f"{c}_self"] for r in rows if r[f"{c}_self"] is not None]
        return f"{100 * sum(vals) / len(vals):.1f}" if vals else "-"
    print(f"mean over {k}: original {100 * sum(r['original'] for r in rows) / k:.1f}, "
          f"new {100 * sum(r['new'] for r in rows) / k:.1f}, "
          f"{c1} self {mean_self(c1)}, {c2} self {mean_self(c2)}")
    print("field | configs agreeing, original -> new")
    for fid in sorted(per_field, key=lambda f: (per_field[f][1] - per_field[f][0], f)):
        a, b = per_field[fid]
        if a != b:
            print(f"{fid}{'*' if fid in rev_fields else ''} | {a} -> {b}")
    for note in result.get("notes", []):
        print(f"note: {note}")
    for ch in result.get("coder_changes", []):
        b, t = result["base_round"], result["target_round"]
        print(f"coder {ch['coder']} changed: {b} {ch[b]} -> {t} {ch[t]} ({ch['note']})")
    for u in result.get("unpaired", []):
        print(f"unpaired {u['config_id']}: {u['reason']} ({u['detail']})")


def main(name=None, argv=None):
    """CLI. main("recode-1") keeps the original call; main(argv=[...]) parses options.

    Returns 0 on success and 2 when an explicit comparison cannot be made (missing archive,
    round-name mismatch leaving no pair, only one of --base-round/--target-round given).
    """
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("round", nargs="?", default="recode-1", help="recode round (default recode-1)")
    ap.add_argument("--base-round", help="explicit base round (read from batches/<round>/)")
    ap.add_argument("--target-round", help="explicit target round (read from batches/<round>/)")
    ap.add_argument("--target-current", action="store_true",
                    help="read the target round from the active data/codings/ instead of its archive")
    ap.add_argument("--schema", help="codebook JSON to compare under (default data/schema/fields.json)")
    ap.add_argument("--root", help="study directory (default: this repository's)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of the table")
    args = ap.parse_args([name] if name is not None and argv is None else (argv or []))
    try:
        if args.base_round is not None or args.target_round is not None:
            result = compare_round(root=args.root, base_round=args.base_round, target_round=args.target_round,
                                   schema=args.schema, target_current=args.target_current)
        else:
            if args.target_current or args.schema:
                raise ValueError("--target-current and --schema need --base-round and --target-round")
            result = compare_round(args.round, root=args.root)
    except (ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        _print_result(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(argv=sys.argv[1:]))
