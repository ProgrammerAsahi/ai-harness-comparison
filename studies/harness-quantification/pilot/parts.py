"""Helper for pilot coding cards: one coder codes one config in three parts (field groups ABC, DEF, GHI).

  python3 studies/harness-quantification/pilot/parts.py brief <groups> [--schema PATH]
  python3 studies/harness-quantification/pilot/parts.py check <part.json> [--schema PATH]
  python3 studies/harness-quantification/pilot/parts.py merge <coder> <config_id> <model> <prompt_version> [dry]
                                                        [--schema PATH] [--round ROUND] [--card-version VER]
                                                        [--output-dir DIR] [--dry]

Run from the repository root. merge reads <parts>/<coder>/<config_id>/<groups>.json, where <parts> is the
PILOT_PARTS environment variable or, by default, tmp/quant-pilot/parts (not in Git). Frozen historical rounds
cannot be overwritten via merge.
"""
import argparse
import copy
import datetime
import json
import os
import sys
import tempfile
from pathlib import Path

STUDY = Path(__file__).resolve().parents[1]
REPO = STUDY.parents[1]
sys.path.insert(0, str(STUDY))
import validate_data as vd  # noqa: E402

PARTS = Path(os.environ.get("PILOT_PARTS") or REPO / "tmp/quant-pilot/parts").resolve()
SPLIT = ("ABC", "DEF", "GHI")
FROZEN_ROUNDS = frozenset({
    "pilot-1", "pilot-2",
    "batch-1", "batch-2", "batch-3", "batch-4", "batch-5",
    "recode-1", "recode-2",
})


def _load_context(schema=None):
    if schema is None:
        return vd.Context()
    if isinstance(schema, vd.Context):
        return schema
    if isinstance(schema, dict):
        return vd.Context(schema)
    return vd.Context(json.loads(Path(schema).read_text(encoding="utf-8")))


def _blank_record(ctx):
    """Build a blank coding record in memory from ctx.schema so candidate schemas never mix with disk templates."""
    return copy.deepcopy(vd.make_templates(ctx.schema)["coding.template.json"])


def _safe_segment(value, label):
    if not isinstance(value, str) or not value.strip() or "/" in value or "\\" in value or ".." in value:
        return f"invalid {label}: {value!r}"
    return None


def group_fields(ctx, groups):
    return [f for f in ctx.schema["fields"] if f["group"] in groups]


def brief(groups, schema=None):
    ctx = _load_context(schema)
    s = ctx.schema
    print(f"码本 {s['schema_version']}，字段组 {groups}")
    print("\n状态：", json.dumps(s.get("statuses", s["enums"].get("status")), ensure_ascii=False))
    for key in ("unknown_reason", "confidence", "evidence_kind"):
        if key in s["enums"]:
            print(f"{key}：", json.dumps(s["enums"][key], ensure_ascii=False))
    print("子维度总则：", s["facet_rule"])
    print("\n总则（先读；字段定义里写“总则 Rn”的指这里）：")
    for r in s.get("general_rules", []):
        print(f"  {r['id']} {r['title']}：{r['rule']}")
    for g in s["groups"]:
        if g["id"] not in groups:
            continue
        print(f"\n## {g['id']} {g.get('label', g.get('name', ''))}")
        for f in group_fields(ctx, g["id"]):
            print(f"\n### {f['id']} {f['question']}　类型：{f['answer_type_label']}（{f['type']}）")
            print("编码说明：", f["coding_hint"])
            if "absent_value" in f:
                print("已知不存在时：", "status=known_absent，value=" + json.dumps(f["absent_value"], ensure_ascii=False))
            elif f["type"] == "nominal":
                print("已知不存在时：本字段没有“无”这个取值，不能用 known_absent")
            else:
                print("已知不存在时：status=known_absent，value=[]")
            if "condition" in f:
                print("条件：", json.dumps(f["condition"], ensure_ascii=False))
            for k, v in (f.get("definition") or {}).items():
                print(f"{k}：{v}")
            print("词表：")
            for v in f["vocabulary"]:
                extra = f"｜判定：{v['criterion']}｜例：{v['example']}" if "criterion" in v else ""
                print(f"  - {v['id']}　{v['label']}{extra}")
            for fc in f.get("facets", []):
                vocab = "本字段词表" if fc.get("vocabulary_from") == "value" else "／".join(
                    f"{x['id']}（{x['label']}）" for x in fc["vocabulary"])
                ties = "；必须是 value 的子集" if fc.get("subset_of_value") else ""
                ties += "；不含主取值" if fc.get("excludes_value") else ""
                ties += "；可选，没有时可以不写这个键" if fc.get("optional") else ""
                ties += "；必填，非 known 或未知时写 null" if (fc.get("required") and fc.get("known_only")) else ""
                print(f"  子维度 {fc['id']}　{fc['label']}（{fc['type']}；取值：{vocab}{ties}）：{fc['rule']}")
    tpl = _blank_record(ctx)
    ids = [f["id"] for f in group_fields(ctx, groups)]
    print("\n空白记录（每个字段一条，键名和顺序照此）：")
    print(json.dumps({ids[0]: tpl["fields"][ids[0]]}, ensure_ascii=False))
    with_facets = {i: tpl["fields"][i]["facets"] for i in ids if "facets" in tpl["fields"][i]}
    if with_facets:
        print("带子维度的字段，facets 键：", json.dumps(with_facets, ensure_ascii=False))
    print("证据小卡：", json.dumps(vd._blank_card(), ensure_ascii=False))
    print("本部分要交的字段：", " ".join(ids))


def check_part(path, ctx=None, quiet=False, schema=None):
    ctx = ctx or _load_context(schema)
    errors = []
    part = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("config_id", "coder", "groups", "fields"):
        if key not in part:
            return [f"{path}: missing key {key!r}"], part
    if not isinstance(part["groups"], str) or part["groups"] not in SPLIT:
        return [f"{path}: groups must be one of {SPLIT}"], part
    if not isinstance(part["fields"], dict):
        return [f"{path}: fields must be an object"], part
    for meta_key in ("round", "schema_version", "codebook_version", "prompt_version"):
        if meta_key in part and (not isinstance(part[meta_key], str) or not part[meta_key].strip()):
            errors.append(f"{path}: {meta_key} must be a non-empty string when present")
    part_schema = part.get("schema_version") or part.get("codebook_version")
    if isinstance(part_schema, str) and part_schema != ctx.schema["schema_version"]:
        errors.append(
            f"{path}: schema_version {part_schema!r} does not match active context {ctx.schema['schema_version']!r}"
        )
    want = [f["id"] for f in group_fields(ctx, part["groups"])]
    got = part["fields"]
    if sorted(got) != sorted(want):
        errors.append(f"{path}: fields must be exactly {want}; missing {sorted(set(want) - set(got))}, "
                      f"extra {sorted(set(got) - set(want))}")
    cutoff = datetime.date.today()
    for fid in sorted(set(got) & set(want)):
        vd.check_entry(ctx.fields[fid], got[fid], fid, ctx, errors, cutoff)
    if "G" in part["groups"] and all(i in got for i in ("F25", "F26", "F27", "F28")):
        vd.check_conditions(got, "G", ctx, errors)
        if vd.is_gated(ctx.schema):
            vd.check_gate_rules(got, "G", errors)
    vd.check_no_local_paths(part, str(path), errors)
    if not quiet:
        print("\n".join(errors) if errors else f"OK {path}: {len(got)} fields")
    return errors, part


def _existing_file_round(path: Path):
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("round") if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _atomic_write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def merge(
    coder,
    config_id,
    model,
    prompt_version,
    dry=None,
    *,
    schema=None,
    round_name=None,
    card_version=None,
    output_dir=None,
):
    errors = []
    for bad in (_safe_segment(coder, "coder"), _safe_segment(config_id, "config_id")):
        if bad:
            errors.append(bad)
    if errors:
        print("\n".join(errors))
        return 1

    ctx = _load_context(schema)
    rec = _blank_record(ctx)
    today = datetime.date.today().isoformat()
    config_path = vd.DATA / "configs" / f"{config_id}.json"
    if not config_path.exists():
        print(f"missing config {config_path}")
        return 1
    config = json.loads(config_path.read_text(encoding="utf-8"))
    target_round = round_name or os.environ.get("PILOT_ROUND") or config["round"]
    effective_prompt = card_version or prompt_version

    rec.update(
        round=target_round,
        config_id=config_id,
        codebook_version=ctx.schema["schema_version"],
        evidence_cutoff=today,
        coder={"id": coder, "model": model, "prompt_version": effective_prompt, "coded_at": today},
    )

    out = (Path(output_dir) / coder / f"{config_id}.json") if output_dir else (vd.DATA / "codings" / coder / f"{config_id}.json")
    if not dry:
        if target_round in FROZEN_ROUNDS:
            errors.append(f"refusing to write frozen round {target_round!r} to {out}")
        existing_round = _existing_file_round(out)
        if existing_round in FROZEN_ROUNDS:
            errors.append(f"refusing to overwrite existing frozen round {existing_round!r} file at {out}")

    written_fields = set()
    seen_part_rounds = set()
    seen_part_schemas = set()
    seen_part_prompts = set()
    for groups in SPLIT:
        path = PARTS / coder / config_id / f"{groups}.json"
        if not path.exists():
            errors.append(f"missing part {path}")
            continue
        errs, part = check_part(path, ctx, quiet=True)
        errors += errs
        if part.get("config_id") != config_id or part.get("coder") != coder:
            errors.append(f"{path}: config_id or coder does not match")
        if part.get("groups") != groups:
            errors.append(f"{path}: groups must match filename {groups!r}")
        if "round" in part and isinstance(part["round"], str):
            seen_part_rounds.add(part["round"])
            if part["round"] != target_round:
                errors.append(f"{path}: part round {part['round']!r} does not match target round {target_round!r}")
        p_schema = part.get("schema_version") or part.get("codebook_version")
        if isinstance(p_schema, str):
            seen_part_schemas.add(p_schema)
        if "prompt_version" in part and isinstance(part["prompt_version"], str):
            seen_part_prompts.add(part["prompt_version"])
            if part["prompt_version"] != effective_prompt:
                errors.append(
                    f"{path}: part prompt_version {part['prompt_version']!r} does not match {effective_prompt!r}"
                )
        fields = part.get("fields", {})
        if not isinstance(fields, dict):
            continue
        overlap = written_fields & fields.keys()
        if overlap:
            errors.append(f"{path}: repeated fields {sorted(overlap)}")
        written_fields.update(fields)
        if not errs and part.get("groups") == groups and not overlap:
            rec["fields"].update(fields)

    if len(seen_part_rounds) > 1:
        errors.append(f"mismatched part rounds across splits: {sorted(seen_part_rounds)}")
    if len(seen_part_schemas) > 1:
        errors.append(f"mismatched part schema_version across splits: {sorted(seen_part_schemas)}")
    if len(seen_part_prompts) > 1:
        errors.append(f"mismatched part prompt_version across splits: {sorted(seen_part_prompts)}")

    if not errors:
        errors = vd.validate_coding(rec, f"{coder}/{config_id}", ctx, config)
    if errors:
        print("\n".join(errors))
        return 1
    if dry:
        print(f"dry run OK: {coder}/{config_id} would validate ({len(rec['fields'])} fields)")
        return 0
    _atomic_write_text(out, json.dumps(rec, ensure_ascii=False, indent=2) + "\n")
    try:
        shown = out.relative_to(REPO)
    except ValueError:
        shown = out
    print(f"wrote {shown}")
    return 0


def _build_parser():
    ap = argparse.ArgumentParser(description="Helper for 3-split pilot coding cards (ABC, DEF, GHI).")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_brief = sub.add_parser("brief")
    p_brief.add_argument("groups")
    p_brief.add_argument("--schema", default=None)

    p_check = sub.add_parser("check")
    p_check.add_argument("path")
    p_check.add_argument("--schema", default=None)

    p_merge = sub.add_parser("merge")
    p_merge.add_argument("coder")
    p_merge.add_argument("config_id")
    p_merge.add_argument("model")
    p_merge.add_argument("prompt_version")
    p_merge.add_argument("dry_pos", nargs="?", default=None)
    p_merge.add_argument("--dry", action="store_true")
    p_merge.add_argument("--schema", default=None)
    p_merge.add_argument("--round", dest="round_name", default=None)
    p_merge.add_argument("--card-version", default=None)
    p_merge.add_argument("--output-dir", default=None)
    return ap


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    ns = _build_parser().parse_args()
    if ns.cmd == "brief":
        brief(ns.groups, schema=ns.schema)
    elif ns.cmd == "check":
        sys.exit(1 if check_part(ns.path, schema=ns.schema)[0] else 0)
    elif ns.cmd == "merge":
        sys.exit(
            merge(
                ns.coder,
                ns.config_id,
                ns.model,
                ns.prompt_version,
                dry=ns.dry or ns.dry_pos,
                schema=ns.schema,
                round_name=ns.round_name,
                card_version=ns.card_version,
                output_dir=ns.output_dir,
            )
        )
