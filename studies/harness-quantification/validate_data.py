#!/usr/bin/env python3
"""MIT. Validate the pilot-coding data under data/ against data/schema/fields.json.

Checks field IDs and types, legal values, conditional fields (report §5.5), how status and
evidence fit together (§4.2, §8.1), evidence kinds, private-bench references, and that
rounds, configs, codings and adapters refer to each other. Prints errors only; exit 1 on any.
Every field carries a "definition"; many carry "facets" (sub-dimensions). fields.json also holds the general rules
(R1..R10) coders read first. All are shape-checked and facets are checked in codings.

  python3 studies/harness-quantification/validate_data.py              real data + templates
  python3 studies/harness-quantification/validate_data.py --fixtures   also the synthetic fixtures
  python3 studies/harness-quantification/validate_data.py --write-templates
"""
import argparse
import copy
import datetime as dt
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

STUDY = Path(__file__).resolve().parent
REPO = STUDY.parent.parent
DATA = STUDY / "data"
SCHEMA_PATH = DATA / "schema/fields.json"
FIXTURES = DATA / "fixtures/synthetic"
BENCH_DIR = REPO / "research/private-bench"
CATALOG_PATH = REPO / "research/catalog.json"

CONFIG_SCHEMA, CODING_SCHEMA, ADAPTER_SCHEMA = "config-0.1", "coding-0.1", "adapter-0.1"
ROLES = {
    "core": "第一轮核心样本",
    "control_same_origin_pair": "同源一对（Pi 与 Step Code）",
    "control_editor_host": "编辑器宿主对照",
    "control_resident_gateway": "常驻网关对照",
    "holdout": "没参与码本修订、用来检验码本的配置",
    "recode": "已在前一批编过、换现行码本重编的配置；配置记录仍归原批次",
}
# Words that would point at single private-bench tasks; never allowed near a bench reference.
BENCH_FORBIDDEN = ("题目", "题号", "单题", "题面", "评分细则", "task_id", "bench_task", "task id", "rubric")
ABS_PATH = re.compile(
    r"(?:^|[\s\"'`(\[:,;（【：、]|file://)"
    r"(?:/Users/|/home/(?!(?:node|dify)(?:/|[\s\"'`）】；，。]|$))|/private/|[A-Za-z]:[\\/])"
)
SHA40 = re.compile(r"/[0-9a-f]{40}(/|$)")
LINES = re.compile(r"^L([1-9]\d*)(?:-L([1-9]\d*))?$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2})?)?$")
CODER_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
CONFIG_ID = re.compile(r"^[A-Z]\d{2}__[a-z0-9-]+__[a-z0-9-]+$")
ADAPTER_ID = re.compile(r"^[A-Z]\d{2}__[a-z0-9-]+__[a-z0-9-]+__[a-z0-9.-]+__[a-z0-9-]+$")
BENCH_REF = re.compile(r"^([a-z0-9][a-z0-9-]*)\.([a-z-]+)$")

CARD_KEYS = {"evidence_kind", "source_url", "locator", "lines", "retrieved_at", "content_sha256", "version",
             "configuration_scope", "environment", "run_id", "bench_ref", "bench_config", "note"}
CODER_KEYS = {"id", "model", "prompt_version", "coded_at"}
CONFIG_KEYS = {"schema_version", "synthetic", "config_id", "round", "tool_id", "product", "view", "version_or_commit",
               "mode", "representative_rationale", "entrypoint", "install_method", "permission_mode",
               "subagents_enabled", "enabled_extensions", "operating_system", "model_policy", "evidence_cutoff",
               "environment_premises", "evidence", "note"}
# General rule R1: the branch of environment-dependent defaults that every coder follows for this configuration.
PREMISE_KEYS = ("account_tier", "default_model", "host_os", "workspace", "trust", "credentials", "other")
CODING_KEYS = {"schema_version", "codebook_version", "synthetic", "round", "config_id", "coder", "independent",
               "evidence_cutoff", "fields"}
ENTRY_KEYS = {"status", "value", "unknown_reason", "value_note", "evidence", "confidence", "coder_note",
              "review_status", "vocabulary_proposals", "facets"}
ADAPTER_KEYS = {"schema_version", "synthetic", "adapter_id", "round", "config_id", "coder", "model_endpoint",
                "access_path", "access_path_evidence", "adapter_configuration", "capability_checks",
                "private_bench_refs", "evidence_cutoff", "note"}
ENDPOINT_KEYS = {"model_id", "provider", "channel", "endpoint_version", "parameters"}
CHECK_KEYS = {"state", "failure_reason", "evidence", "note"}
ROUND_KEYS = {"round", "synthetic", "codebook_version", "coders", "independence", "tools", "note"}
ROUND_CODER_KEYS = {"id", "model_family", "dispatch"}
ROUND_TOOL_KEYS = {"tool_id", "product", "role", "config_id", "evidence_entry"}

DOC_STATES = {"doc_declared"}
RUN_STATES = {"minimal_request_verified", "multistep_verified", "target_task_verified"}
FAIL_STATES = {"incompatible", "partially_degraded", "environment_limited"}


class Context:
    def __init__(self, schema=None, synthetic=False, bench_dir=BENCH_DIR, catalog_path=CATALOG_PATH, repo=REPO):
        self.schema = schema or json.loads(SCHEMA_PATH.read_text())
        self.fields = {f["id"]: f for f in self.schema["fields"]}
        self.enums = self.schema["enums"]
        self.synthetic = synthetic
        self.bench_dir = bench_dir
        self.repo = repo
        self.catalog = {t["id"]: t["name"] for t in json.loads(catalog_path.read_text())}
        configs = bench_dir / "configs.json"
        self.bench_configs = json.loads(configs.read_text())["configs"] if configs.exists() else {}


VERSION_RE = re.compile(r"fields-(\d+)\.(\d+)")
GATE = (0, 12)  # first codebook version with the hard closed-source and gate-consistency rules
CANDIDATE_KEYS = {"supersedes", "status"}  # optional top-level keys beyond the active codebook's
TRUNK_KEYS = ("id", "group", "question", "answer_type_label", "type", "condition", "absent_value", "levels", "range")


def parse_schema_version(version):
    """'fields-0.12' -> (0, 12); raises ValueError for anything else."""
    m = VERSION_RE.fullmatch(version) if isinstance(version, str) else None
    if not m:
        raise ValueError(f"schema_version must look like fields-<major>.<minor>, not {version!r}")
    return int(m.group(1)), int(m.group(2))


def is_gated(schema):
    try:
        return parse_schema_version(schema.get("schema_version")) >= GATE
    except ValueError:
        return False


def _str_set(x):
    """The string members of a list; anything else counts as empty (type errors are reported by check_value)."""
    return {v for v in x if isinstance(v, str)} if isinstance(x, list) else set()


def _is_str(x, allow_empty=False):
    return isinstance(x, str) and (allow_empty or x.strip() != "")


def _reject_non_finite(token):
    raise ValueError(f"non-finite JSON constant not allowed: {token}")


def _date(x):
    if not isinstance(x, str) or not DATE.match(x):
        return None
    try:
        if "T" in x:
            return dt.datetime.fromisoformat(x.replace("Z", "+00:00")).date()
        return dt.date.fromisoformat(x)
    except ValueError:
        return None


def _keys(obj, allowed, required, where, errors):
    if not isinstance(obj, dict):
        errors.append(f"{where}: expected an object")
        return False
    extra, missing = set(obj) - allowed, set(required) - set(obj)
    if extra:
        errors.append(f"{where}: unexpected keys {sorted(extra)}")
    if missing:
        errors.append(f"{where}: missing keys {sorted(missing)}")
    return not missing


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def check_no_local_paths(obj, where, errors):
    for s in _strings(obj):
        if ABS_PATH.search(s):
            errors.append(f"{where}: contains a machine-specific absolute path: {s[:60]!r}")
            return


def check_synthetic_flag(rec, where, ctx, errors):
    flag = rec.get("synthetic")
    if not isinstance(flag, bool):
        errors.append(f"{where}: 'synthetic' must be true or false")
    elif ctx.synthetic and not flag:
        errors.append(f"{where}: fixture records must be marked synthetic: true")
    elif not ctx.synthetic and flag:
        errors.append(f"{where}: synthetic data is not allowed in the real data directories")


def check_tool(tool_id, product, where, ctx, errors):
    if ctx.synthetic:
        if not (isinstance(tool_id, str) and re.fullmatch(r"Z\d{2}", tool_id)):
            errors.append(f"{where}: synthetic tool_id must be Z00–Z99 (reserved range)")
        if not (isinstance(product, str) and "合成" in product):
            errors.append(f"{where}: synthetic product name must contain 合成")
        return
    if tool_id not in ctx.catalog:
        errors.append(f"{where}: tool_id {tool_id!r} is not in research/catalog.json")
    elif product != ctx.catalog[tool_id]:
        errors.append(f"{where}: product {product!r} differs from catalog name {ctx.catalog[tool_id]!r}")


def check_coder(coder, where, errors):
    if not _keys(coder, CODER_KEYS, CODER_KEYS, f"{where}.coder", errors):
        return
    if not (isinstance(coder["id"], str) and CODER_ID.match(coder["id"])):
        errors.append(f"{where}.coder.id: use lowercase letters, digits and hyphens")
    for k in ("model", "prompt_version"):
        if not _is_str(coder[k]):
            errors.append(f"{where}.coder.{k}: required (report §14.1 keeps model and prompt versions)")
    if not _date(coder["coded_at"]):
        errors.append(f"{where}.coder.coded_at: ISO date required")


def check_bench_ref(card, where, ctx, errors, tool_id=None):
    ref = card.get("bench_ref")
    m = BENCH_REF.match(ref) if isinstance(ref, str) else None
    if not m:
        errors.append(f"{where}: bench_ref must be '<campaign>.<table>'")
        return
    campaign, table = m.groups()
    if table not in ctx.enums["private_bench_tables"]:
        errors.append(f"{where}: unknown private-bench table {table!r}")
    path = ctx.bench_dir / f"{campaign}.json"
    if campaign == "configs" or not path.exists():
        errors.append(f"{where}: research/private-bench/{campaign}.json does not exist")
        return
    data = json.loads(path.read_text())
    if data.get("synthetic") and not ctx.synthetic:
        errors.append(f"{where}: {campaign} is a synthetic campaign; real records cannot cite it")
    bench_config = card.get("bench_config")
    if bench_config is not None:
        if bench_config not in ctx.bench_configs:
            errors.append(f"{where}: bench_config {bench_config!r} is not in research/private-bench/configs.json")
        elif bench_config not in [c.get("id") for c in data.get("configs", [])]:
            errors.append(f"{where}: campaign {campaign} has no configuration {bench_config!r}")
        elif tool_id and not ctx.synthetic and ctx.bench_configs[bench_config].get("tool") != tool_id:
            errors.append(f"{where}: bench_config {bench_config!r} belongs to another tool")


def check_bench_wording(obj, where, errors):
    for s in _strings(obj):
        low = s.lower()
        hit = next((w for w in BENCH_FORBIDDEN if w in low), None)
        if hit:
            errors.append(f"{where}: private-bench material must not mention single tasks ({hit!r})")
            return


def check_evidence(card, where, ctx, errors, cutoff=None, allowed=None, tool_id=None):
    if not _keys(card, CARD_KEYS, {"evidence_kind", "retrieved_at"}, where, errors):
        return None
    kind = card["evidence_kind"]
    if kind not in ctx.enums["evidence_kind"]:
        errors.append(f"{where}: unknown evidence_kind {kind!r}")
        return None
    if allowed is not None and kind not in allowed:
        errors.append(f"{where}: evidence_kind {kind!r} is not allowed here")
    when = _date(card["retrieved_at"])
    if not when:
        errors.append(f"{where}: retrieved_at must be an ISO date or datetime")
    elif cutoff and when > cutoff:
        errors.append(f"{where}: retrieved_at is after the record's evidence_cutoff")
    if "content_sha256" in card and not re.fullmatch(r"[0-9a-f]{64}", str(card["content_sha256"])):
        errors.append(f"{where}: content_sha256 must be 64 lowercase hex characters")
    url = card.get("source_url")
    if kind != "private_bench_aggregate" and url is not None and not str(url).startswith("https://"):
        errors.append(f"{where}: source_url must be an https URL")
    need = {
        "source_path": ("source_url", "locator", "lines"),
        "official_doc": ("source_url", "locator"),
        "default_release": ("source_url", "version"),
        "account_check": ("locator", "environment"),
        "observed_run": ("run_id", "environment"),
        "private_bench_aggregate": ("bench_ref",),
    }[kind]
    for k in need:
        if not _is_str(card.get(k)):
            errors.append(f"{where}: {kind} needs {k}")
    if kind == "source_path":
        if _is_str(url) and not SHA40.search(url):
            errors.append(f"{where}: source_path URL must pin a full 40-character commit SHA")
        if _is_str(card.get("lines")) and not LINES.match(card["lines"]):
            errors.append(f"{where}: lines must look like L12 or L12-L40")
    if kind == "private_bench_aggregate":
        for k in ("source_url", "locator", "lines", "run_id"):
            if k in card:
                errors.append(f"{where}: private_bench_aggregate cites only bench_ref (and bench_config), not {k}")
        check_bench_ref(card, where, ctx, errors, tool_id)
        check_bench_wording(card, where, errors)
    elif "bench_ref" in card or "bench_config" in card:
        errors.append(f"{where}: bench_ref/bench_config belong only to private_bench_aggregate")
    return kind


def check_value(field, value, where, errors):
    vocab = {v["id"] for v in field.get("vocabulary", [])}
    t = field["type"]
    if t in ("nominal", "ordinal"):
        allowed = vocab if t == "nominal" else set(field.get("levels", []))
        if not isinstance(value, str) or value not in allowed:
            errors.append(f"{where}: value {value!r} is not in the {t} vocabulary")
    elif t in ("set", "conditional_set"):
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            errors.append(f"{where}: {t} value must be a list of vocabulary ids")
            return
        if len(set(value)) != len(value):
            errors.append(f"{where}: duplicate values in set")
        bad = [v for v in value if v not in vocab]
        if bad:
            errors.append(f"{where}: values {bad} are not in the vocabulary (propose them in vocabulary_proposals)")
    elif t == "numeric":
        lo, hi = field["range"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            errors.append(f"{where}: numeric value must lie in {field['range']}")
    else:
        errors.append(f"{where}: schema type {t!r} is not supported")


def _same(field, a, b):
    if field["type"] in ("set", "conditional_set") and isinstance(a, list) and isinstance(b, list):
        if all(isinstance(x, str) for x in a + b):
            return set(a) == set(b)
    return a == b


def check_entry(field, entry, where, ctx, errors, cutoff):
    if not _keys(entry, ENTRY_KEYS, {"status", "value", "evidence"}, where, errors):
        return
    status, value, evidence = entry["status"], entry["value"], entry["evidence"]
    if status not in ctx.enums["status"]:
        errors.append(f"{where}: status {status!r} is not one of {sorted(ctx.enums['status'])}")
        return
    if not isinstance(evidence, list):
        errors.append(f"{where}: evidence must be a list")
        evidence = []
    check_facets(field, entry, where, errors)
    allowed = set(ctx.enums["evidence_kind"]) - {"private_bench_aggregate"}
    kinds = []
    for i, card in enumerate(evidence):
        kind = check_evidence(card, f"{where}.evidence[{i}]", ctx, errors, cutoff)
        if kind == "private_bench_aggregate":
            errors.append(f"{where}.evidence[{i}]: private-bench aggregates are not mechanism evidence (report §4.2)")
        elif kind in allowed:
            kinds.append(kind)
    reason = entry.get("unknown_reason")
    if status != "unknown" and reason is not None:
        errors.append(f"{where}: unknown_reason is only for status unknown")
    if status in ("known", "known_absent"):
        if not kinds:
            errors.append(f"{where}: {status} needs at least one evidence card")
        if entry.get("confidence") not in ctx.enums["confidence"]:
            errors.append(f"{where}: {status} needs confidence {sorted(ctx.enums['confidence'])}")
        if value is None:
            errors.append(f"{where}: {status} needs a value")
            return
        check_value(field, value, where, errors)
        has_absent = "absent_value" in field
        is_absent = has_absent and _same(field, value, field["absent_value"])
        if status == "known" and is_absent:
            errors.append(f"{where}: value means the mechanism is absent; use status known_absent")
        note = entry.get("value_note")
        if isinstance(note, str) and note.lstrip().startswith(("推断：", "推断:", "借自：", "借自:")) and entry.get("confidence") != "low":
            errors.append(f"{where}: an inference/borrowed reading from documentation (value_note 推断：/借自：) has confidence low (general rule R6)")
        facets = entry.get("facets")
        if isinstance(facets, dict) and facets.get("unresolved") and entry.get("confidence") == "high":
            errors.append(f"{where}: with unresolved members, confidence is medium at most (general rule R7)")
        if status == "known_absent" and not has_absent:
            errors.append(f"{where}: {field['id']} has no absent value; record the category with status known")
        elif status == "known_absent" and not is_absent:
            errors.append(f"{where}: known_absent value must be {field['absent_value']!r}")
    elif status == "unknown":
        if value is not None:
            errors.append(f"{where}: unknown must not carry a value")
        if entry.get("confidence") is not None:
            errors.append(f"{where}: unknown must not carry confidence")
        if reason not in ctx.enums["unknown_reason"]:
            errors.append(f"{where}: unknown needs unknown_reason {sorted(ctx.enums['unknown_reason'])}")
        if reason == "conflicting_sources" and len(kinds) < 2:
            errors.append(f"{where}: conflicting_sources needs the conflicting evidence cards (at least two)")
        if reason == "vocabulary_gap" and not entry.get("vocabulary_proposals"):
            errors.append(f"{where}: vocabulary_gap needs a vocabulary proposal (general rule R7)")
    elif status == "not_applicable":
        if value is not None:
            errors.append(f"{where}: not_applicable must not carry a value")
        if entry.get("confidence") is not None:
            errors.append(f"{where}: not_applicable must not carry confidence")
        if entry.get("evidence"):
            errors.append(f"{where}: not_applicable must not carry evidence")
        if entry.get("vocabulary_proposals"):
            errors.append(f"{where}: not_applicable must not carry vocabulary_proposals")
        if "condition" not in field:
            errors.append(f"{where}: {field['id']} has no precondition, so it cannot be not_applicable")
    if "confidence" in entry and entry["confidence"] is not None and entry["confidence"] not in ctx.enums["confidence"]:
        errors.append(f"{where}: confidence must be one of {sorted(ctx.enums['confidence'])}")
    if "review_status" in entry and entry["review_status"] not in ctx.enums["review_status"]:
        errors.append(f"{where}: review_status must be one of {sorted(ctx.enums['review_status'])}")
    for k in ("value_note", "coder_note"):
        if k in entry and entry[k] is not None and not isinstance(entry[k], str):
            errors.append(f"{where}: {k} must be text")
    proposals = entry.get("vocabulary_proposals", [])
    if not isinstance(proposals, list) or not all(
            isinstance(p, dict) and set(p) == {"value", "definition"} and _is_str(p["value"]) and _is_str(p["definition"])
            for p in proposals):
        errors.append(f"{where}: vocabulary_proposals must be a list of {{value, definition}}")


def check_conditions(fields_rec, where, ctx, errors):
    for fid, field in ctx.fields.items():
        cond = field.get("condition")
        if not cond or fid not in fields_rec or cond["field"] not in fields_rec:
            continue
        gate, dep = fields_rec[cond["field"]], fields_rec[fid]
        if not isinstance(gate, dict) or not isinstance(dep, dict):
            continue
        g_status, d_status = gate.get("status"), dep.get("status")
        if g_status in ("known", "known_absent"):
            holds = gate.get("value") == cond["equals"]
            if holds and d_status == "not_applicable":
                errors.append(f"{where}.{fid}: {cond['field']}={cond['equals']}, so {fid} must be coded, not not_applicable")
            if not holds and d_status != "not_applicable":
                errors.append(f"{where}.{fid}: {cond['field']} is not {cond['equals']!r}, so {fid} must be not_applicable")
        elif g_status == "unknown" and d_status != "unknown":
            errors.append(f"{where}.{fid}: {cond['field']} is unknown, so {fid} must also be unknown")
        elif g_status == "not_applicable" and d_status != "not_applicable":
            errors.append(f"{where}.{fid}: {cond['field']} is not_applicable, so {fid} must also be not_applicable")


# ---------- adopted definitions and facets (fields.json "definition", "facets"; report §5.2) ----------

DEFINITION_KEYS = {"question_rule", "scope_rule", "absent_rule", "unknown_rule", "distance_rule"}
DEFINED_VOCAB_KEYS = {"id", "label", "criterion", "example"}
FACET_KEYS = {"id", "label", "type", "vocabulary_from", "vocabulary", "subset_of_value", "excludes_value",
              "complement_of", "in_distance", "rule", "optional", "required", "known_only", "exclusive_values"}
GENERAL_RULE_KEYS = {"id", "title", "rule"}
FACET_TYPES = {"set", "nominal"}
TOOL_ID_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]\d{2}(?![A-Za-z0-9])")


def pilot_tool_ids(root=DATA):
    """Tool ids of the real coding rounds: codebook examples must not name them (both coders would copy the answer)."""
    ids = set()
    for p in sorted((root / "rounds").glob("*.json")):
        rnd = json.loads(p.read_text(encoding="utf-8"))
        if not rnd.get("synthetic"):
            ids.update(t.get("tool_id") for t in rnd.get("tools", []))
    return ids - {None}


def _tied(facet):
    """A facet that only makes sense next to a non-empty value."""
    return bool(facet.get("subset_of_value") or facet.get("excludes_value"))


def check_definitions(schema, sample_ids=None):
    """Shape checks for the fields that carry a definition, criteria with examples, or facets; returns errors."""
    errors = []
    sample_ids = pilot_tool_ids() if sample_ids is None else set(sample_ids)
    rules = schema.get("general_rules")
    if not (isinstance(rules, list) and rules and all(
            isinstance(r, dict) and set(r) == GENERAL_RULE_KEYS and all(_is_str(v) for v in r.values()) for r in rules)):
        errors.append(f"fields.json: general_rules must list rules as {sorted(GENERAL_RULE_KEYS)} text")
    elif [r["id"] for r in rules] != [f"R{i}" for i in range(1, len(rules) + 1)]:
        errors.append("fields.json: general_rules ids must run R1, R2, ... in order")
    for f in schema["fields"]:
        where = f"fields.json {f['id']}"
        if "definition" not in f:
            errors.append(f"{where}: every field carries a definition")
        if "proposed" in f or "needs_definition" in f:
            errors.append(f"{where}: drafts are not kept in the codebook; adopt the definition or remove it")
        definition = f.get("definition")
        if definition is not None and not (isinstance(definition, dict) and set(definition) == DEFINITION_KEYS
                                           and all(_is_str(v) for v in definition.values())):
            errors.append(f"{where}: definition must give {sorted(DEFINITION_KEYS)} as text")
        detailed = [v for v in f["vocabulary"] if set(v) != {"id", "label"}]
        if (definition is not None or detailed) and len(detailed) != len(f["vocabulary"]):
            errors.append(f"{where}: a defined field gives criterion and example for every value")
        for i, item in enumerate(detailed):
            if set(item) != DEFINED_VOCAB_KEYS or not all(_is_str(item[k]) for k in DEFINED_VOCAB_KEYS):
                errors.append(f"{where}.vocabulary[{i}]: id, label, criterion and example must be text")
                continue
            named = sorted(set(TOOL_ID_RE.findall(item["example"])) & sample_ids)
            if named:
                errors.append(f"{where}.vocabulary[{i}]: example names tools under coding {named}; "
                              "use tools outside the round or an unnamed description")
        facets = f.get("facets", [])
        if not isinstance(facets, list):
            errors.append(f"{where}: facets must be a list")
            continue
        seen = set()
        for i, facet in enumerate(facets):
            w = f"{where}.facets[{i}]"
            if not _keys(facet, FACET_KEYS, {"id", "label", "type", "in_distance", "rule"}, w, errors):
                continue
            if facet["id"] in seen:
                errors.append(f"{w}: duplicate facet id {facet['id']!r}")
            if facet["type"] not in FACET_TYPES:
                errors.append(f"{w}: facet type must be one of {sorted(FACET_TYPES)} (no new answer types)")
            if not isinstance(facet["in_distance"], bool):
                errors.append(f"{w}: in_distance must be true or false")
            if "optional" in facet and facet["optional"] is not True:
                errors.append(f"{w}: optional is either true or left out")
            for flag in ("required", "known_only"):
                if flag in facet and not isinstance(facet[flag], bool):
                    errors.append(f"{w}: {flag} must be true or false")
            own = facet.get("vocabulary")
            if "exclusive_values" in facet:
                ex = facet["exclusive_values"]
                source = f["vocabulary"] if facet.get("vocabulary_from") == "value" else own
                vocab = [x.get("id") for x in source if isinstance(x, dict)] if isinstance(source, list) else []
                if not (facet["type"] == "set" and isinstance(ex, list) and ex and all(isinstance(x, str) for x in ex)
                        and len(set(ex)) == len(ex) and all(x in vocab for x in ex)):
                    errors.append(f"{w}: exclusive_values must be a non-empty list of unique ids from a set facet's vocabulary")
            if (facet.get("vocabulary_from") == "value") == (own is not None):
                errors.append(f"{w}: give exactly one of vocabulary_from: \"value\" or an own vocabulary")
            if own is not None and not (isinstance(own, list) and own and all(
                    isinstance(x, dict) and set(x) == {"id", "label"} for x in own)):
                errors.append(f"{w}: own vocabulary must be a non-empty list of {{id, label}}")
            for flag in ("subset_of_value", "excludes_value"):
                if facet.get(flag) and not (facet.get("vocabulary_from") == "value"):
                    errors.append(f"{w}: {flag} needs vocabulary_from: \"value\"")
            if facet.get("subset_of_value") and (facet["type"] != "set" or f["type"] not in ("set", "conditional_set")):
                errors.append(f"{w}: subset_of_value applies to a set facet of a set field")
            if "complement_of" in facet:
                refs = facet["complement_of"]
                if not (isinstance(refs, list) and refs and facet.get("subset_of_value")
                        and all(r in seen for r in refs)):
                    errors.append(f"{w}: complement_of lists earlier facets of this field and needs subset_of_value")
            seen.add(facet["id"])
    return errors


def check_facets(field, entry, where, errors):
    """Facets of one coding entry: which may be filled for this status, vocabulary, and their ties to value."""
    declared = {fc["id"]: fc for fc in field.get("facets", [])}
    facets = entry.get("facets")
    if not declared:
        if facets is not None:
            errors.append(f"{where}: {field['id']} has no facets")
        return
    if facets is None:
        facets = {}
    if not isinstance(facets, dict):
        errors.append(f"{where}.facets: expected an object keyed by facet id")
        return
    extra = sorted(set(facets) - set(declared))
    if extra:
        errors.append(f"{where}.facets: {extra} are not facets of {field['id']} (declared: {sorted(declared)})")
    status, value = entry.get("status"), entry.get("value")
    main_vocab = {v["id"] for v in field["vocabulary"]}
    for fid, fc in declared.items():
        w, fv = f"{where}.facets.{fid}", facets.get(fid)
        strict = bool(fc.get("required") and fc.get("known_only"))  # the key is there in every status
        if strict:
            if fid not in facets:
                errors.append(f"{w}: missing; this facet is required, write null when it does not apply or is unknown")
                continue
            if status != "known":
                if fv is not None:
                    errors.append(f"{w}: stays null when status is {status}")
                continue
        if not (status == "known" or (status == "known_absent" and not _tied(fc))):
            if fv is not None:
                errors.append(f"{w}: stays null when status is {status}")
            continue
        if fid not in facets:
            if not fc.get("optional"):
                errors.append(f"{w}: missing; write null when this layer is unknown")
            continue
        if fv is None:  # this layer is unknown
            continue
        vocab = main_vocab if fc.get("vocabulary_from") == "value" else {v["id"] for v in fc.get("vocabulary", [])}
        if fc["type"] == "nominal":
            if not isinstance(fv, str) or fv not in vocab:
                errors.append(f"{w}: {fv!r} is not in the facet vocabulary")
            elif fc.get("excludes_value") and fv == value:
                errors.append(f"{w}: must not repeat the main value")
            continue
        if not isinstance(fv, list) or not all(isinstance(x, str) for x in fv) or len(set(fv)) != len(fv):
            errors.append(f"{w}: set facet must be a list of unique ids")
            continue
        bad = [x for x in fv if x not in vocab]
        if bad:
            errors.append(f"{w}: values {bad} are not in the facet vocabulary")
        if len(fv) > 1 and set(fv) & _str_set(fc.get("exclusive_values")):
            errors.append(f"{w}: {sorted(set(fv) & _str_set(fc['exclusive_values']))} cannot be combined with other values")
        if fc.get("subset_of_value") and isinstance(value, list) and not set(fv) <= _str_set(value):
            errors.append(f"{w}: must be a subset of value")
        if fc.get("excludes_value") and isinstance(value, str) and value in fv:
            errors.append(f"{w}: must not repeat the main value")
        if fc.get("excludes_value") and isinstance(value, list) and set(fv) & _str_set(value):
            errors.append(f"{w}: must not repeat members of value")
    for fid, fc in declared.items():  # e.g. F12 mode_unknown: every value sits in hard_stop, soft_notice or mode_unknown
        refs = fc.get("complement_of")
        parts = [facets.get(r) for r in refs or []]
        if not refs or status != "known" or not isinstance(value, list):
            continue
        got = facets.get(fid)
        if not all(isinstance(x, list) for x in parts):
            known_union = {x for part in parts if isinstance(part, list) for x in part if isinstance(x, str)}
            if isinstance(got, list) and (set(x for x in got if isinstance(x, str)) & known_union):
                errors.append(f"{where}.facets.{fid}: must not overlap with known members of {refs}")
            continue
        rest = _str_set(value) - {x for part in parts for x in part if isinstance(x, str)}
        if got is None:
            if rest:
                errors.append(f"{where}.facets.{fid}: must list the values in none of {refs}: {sorted(rest)}")
        elif isinstance(got, list) and set(x for x in got if isinstance(x, str)) != rest:
            errors.append(f"{where}.facets.{fid}: must list exactly the values in none of {refs}: {sorted(rest)}")


# ---------- hard rules from fields-0.12 ----------

def check_gate_rules(fields_rec, where, errors):
    """L5-L7: consistency across F25-F28, for one coding or one merged adjudication."""
    get = lambda fid: fields_rec.get(fid) if isinstance(fields_rec.get(fid), dict) else {}
    f25, f26, f28 = get("F25"), get("F26"), get("F28")
    present = f25.get("status") == "known" and f25.get("value") == "present"
    if present and (f26.get("status") == "known_absent" or f26.get("value") == []):
        errors.append(f"{where}.F26: F25 is present, so F26 cannot be absent or empty (L5)")
    if f25.get("status") == "unknown":
        for fid in ("F26", "F27", "F28"):
            dep = get(fid)
            if dep.get("status") == "unknown" and dep.get("unknown_reason") != f25.get("unknown_reason"):
                errors.append(f"{where}.{fid}: unknown_reason must equal F25's {f25.get('unknown_reason')!r} (L6)")
    if f28.get("status") in ("known", "known_absent") and "cancel_propagation" not in _str_set(f28.get("value")):
        facets = f28.get("facets") if isinstance(f28.get("facets"), dict) else {}
        for fc in ("cancel_depth", "cancel_coverage"):
            if facets.get(fc) is not None:
                errors.append(f"{where}.F28.{fc}: must be null without cancel_propagation (L7)")


def check_closed_source_rules(fields_rec, cfg, where, errors):
    """L1, L2 (no implementation evidence) and the narrow L3 (markers that open value_note are canonical)."""
    closed = is_closed_core_config(cfg)
    for fid, entry in sorted(fields_rec.items()):
        if not isinstance(entry, dict):
            continue
        note = entry.get("value_note")
        note = note if isinstance(note, str) else ""  # a wrong type is reported by check_entry
        if note.lstrip().startswith(("推断：", "推断:", "借自：", "借自:")) and not note.startswith(("推断：", "借自：")):
            errors.append(f"{where}.{fid}: value_note markers are written 推断： or 借自： with nothing before them (L3)")
        if not closed or entry.get("status") not in ("known", "known_absent"):
            continue
        cards = entry.get("evidence") if isinstance(entry.get("evidence"), list) else []
        if any(isinstance(c, dict) and c.get("evidence_kind") == LINT_CLOSED_KIND and not _is_doc_only_source_card(c)
               for c in cards):
            continue
        if entry.get("confidence") != "low":
            errors.append(f"{where}.{fid}: without implementation evidence, confidence must be low (L1)")
        if not note.startswith("推断："):
            errors.append(f"{where}.{fid}: without implementation evidence, value_note starts with 推断： (L2)")


def validate_config(rec, where, ctx):
    errors = []
    if not _keys(rec, CONFIG_KEYS, CONFIG_KEYS - {"note"}, where, errors):
        return errors
    check_synthetic_flag(rec, where, ctx, errors)
    if rec["schema_version"] != CONFIG_SCHEMA:
        errors.append(f"{where}: schema_version must be {CONFIG_SCHEMA}")
    if not (isinstance(rec["config_id"], str) and CONFIG_ID.match(rec["config_id"])):
        errors.append(f"{where}: config_id must look like A01__product-slug__variant")
    elif not rec["config_id"].startswith(f"{rec['tool_id']}__"):
        errors.append(f"{where}: config_id must start with the tool_id")
    check_tool(rec["tool_id"], rec["product"], where, ctx, errors)
    if rec["view"] not in ctx.enums["config_view"]:
        errors.append(f"{where}: view must be one of {sorted(ctx.enums['config_view'])}")
    if rec["mode"] != "local":
        errors.append(f"{where}: the pilot only codes local configurations (mode: local)")
    for k in ("round", "version_or_commit", "representative_rationale", "entrypoint", "install_method",
              "permission_mode", "operating_system", "model_policy"):
        if not _is_str(rec[k]):
            errors.append(f"{where}: {k} is required")
    if rec["subagents_enabled"] is not None and not isinstance(rec["subagents_enabled"], bool):
        errors.append(f"{where}: subagents_enabled must be true, false or null (unknown)")
    if not isinstance(rec["enabled_extensions"], list) or not all(_is_str(x) for x in rec["enabled_extensions"]):
        errors.append(f"{where}: enabled_extensions must be a list of names ([] when none)")
    premises = rec["environment_premises"]
    if not (isinstance(premises, dict) and set(premises) == set(PREMISE_KEYS)
            and all(_is_str(premises[k], allow_empty=(k == "other")) for k in PREMISE_KEYS)):
        errors.append(f"{where}: environment_premises must give {list(PREMISE_KEYS)} as text (other may be empty)")
    cutoff = _date(rec["evidence_cutoff"])
    if not cutoff:
        errors.append(f"{where}: evidence_cutoff must be an ISO date")
    evidence = rec["evidence"] if isinstance(rec["evidence"], list) else []
    if not evidence:
        errors.append(f"{where}: evidence must list the cards behind version, entrypoint and install method")
    allowed = set(ctx.enums["evidence_kind"]) - {"private_bench_aggregate"}
    for i, card in enumerate(evidence):
        check_evidence(card, f"{where}.evidence[{i}]", ctx, errors, cutoff, allowed)
    check_no_local_paths(rec, where, errors)
    return errors


def validate_coding(rec, where, ctx, cfg=None):
    """cfg is the coding's config record; codebooks from fields-0.12 cannot be checked without it."""
    errors = []
    if not _keys(rec, CODING_KEYS, CODING_KEYS, where, errors):
        return errors
    check_synthetic_flag(rec, where, ctx, errors)
    if rec["schema_version"] != CODING_SCHEMA:
        errors.append(f"{where}: schema_version must be {CODING_SCHEMA}")
    if rec["codebook_version"] != ctx.schema["schema_version"]:
        errors.append(f"{where}: codebook_version must be {ctx.schema['schema_version']}")
    if rec["independent"] is not True:
        errors.append(f"{where}: pilot codings must be independent (independent: true)")
    check_coder(rec["coder"], where, errors)
    cutoff = _date(rec["evidence_cutoff"])
    if not cutoff:
        errors.append(f"{where}: evidence_cutoff must be an ISO date")
    fields_rec = rec["fields"]
    if not isinstance(fields_rec, dict):
        errors.append(f"{where}: fields must be an object keyed by field id")
        return errors
    unknown_ids = sorted(set(fields_rec) - set(ctx.fields))
    missing = sorted(set(ctx.fields) - set(fields_rec))
    if unknown_ids:
        errors.append(f"{where}: unknown field ids {unknown_ids}")
    if missing:
        errors.append(f"{where}: missing field ids {missing}")
    for fid in sorted(set(fields_rec) & set(ctx.fields)):
        check_entry(ctx.fields[fid], fields_rec[fid], f"{where}.{fid}", ctx, errors, cutoff)
    check_conditions(fields_rec, where, ctx, errors)
    if is_gated(ctx.schema):
        if isinstance(cfg, dict):
            check_closed_source_rules(fields_rec, cfg, where, errors)
        else:
            errors.append(f"{where}: no config record, so the closed-source rules cannot be checked")
        check_gate_rules(fields_rec, where, errors)
    check_no_local_paths(rec, where, errors)
    return errors


def validate_adapter(rec, where, ctx, tool_id=None):
    errors = []
    if not _keys(rec, ADAPTER_KEYS, ADAPTER_KEYS - {"note"}, where, errors):
        return errors
    check_synthetic_flag(rec, where, ctx, errors)
    if rec["schema_version"] != ADAPTER_SCHEMA:
        errors.append(f"{where}: schema_version must be {ADAPTER_SCHEMA}")
    if not (isinstance(rec["adapter_id"], str) and ADAPTER_ID.match(rec["adapter_id"])):
        errors.append(f"{where}: adapter_id must look like <config_id>__<model-slug>__<access-path>")
    elif isinstance(rec["config_id"], str) and not rec["adapter_id"].startswith(rec["config_id"] + "__"):
        errors.append(f"{where}: adapter_id must start with its config_id")
    check_coder(rec["coder"], where, errors)
    cutoff = _date(rec["evidence_cutoff"])
    if not cutoff:
        errors.append(f"{where}: evidence_cutoff must be an ISO date")
    ep = rec["model_endpoint"]
    if _keys(ep, ENDPOINT_KEYS, ENDPOINT_KEYS, f"{where}.model_endpoint", errors):
        for k in ("model_id", "provider", "channel"):
            if not _is_str(ep[k]):
                errors.append(f"{where}.model_endpoint.{k}: required (exact model id, provider, channel)")
        if not isinstance(ep["endpoint_version"], str):
            errors.append(f"{where}.model_endpoint.endpoint_version: text ('' when the channel has none)")
        if not isinstance(ep["parameters"], dict):
            errors.append(f"{where}.model_endpoint.parameters: object")
    mechanism = set(ctx.enums["evidence_kind"]) - {"private_bench_aggregate"}
    if rec["access_path"] not in ctx.enums["access_path"]:
        errors.append(f"{where}: access_path must be one of {sorted(ctx.enums['access_path'])}")
    if not isinstance(rec["access_path_evidence"], list):
        errors.append(f"{where}: access_path_evidence must be a list")
        path_cards = []
    else:
        path_cards = rec["access_path_evidence"]
    if not (_is_str(rec["adapter_configuration"]) or isinstance(rec["adapter_configuration"], dict)):
        errors.append(f"{where}: adapter_configuration must be non-empty text or an object")
    for i, card in enumerate(path_cards):
        check_evidence(card, f"{where}.access_path_evidence[{i}]", ctx, errors, cutoff, mechanism - {"observed_run"})
    if rec["access_path"] in ("native", "official_compatible") and not path_cards:
        errors.append(f"{where}: {rec['access_path']} needs official evidence in access_path_evidence")
    if rec["access_path"] == "author_suggested_trial" and not _is_str(rec.get("note")):
        errors.append(f"{where}: author_suggested_trial needs a note saying who suggested it and why")
    checks = rec["capability_checks"]
    if not isinstance(checks, dict):
        errors.append(f"{where}: capability_checks must be an object keyed by check id")
        checks = {}
    expected = set(ctx.enums["capability_check"])
    if set(checks) != expected:
        errors.append(f"{where}: capability_checks must list exactly {sorted(expected)}")
    for cid in sorted(set(checks) & expected):
        c, w = checks[cid], f"{where}.capability_checks.{cid}"
        if not _keys(c, CHECK_KEYS, CHECK_KEYS - {"note"}, w, errors):
            continue
        state = c["state"]
        if state not in ctx.enums["check_state"]:
            errors.append(f"{w}: state must be one of {sorted(ctx.enums['check_state'])}")
            continue
        if not isinstance(c["evidence"], list):
            errors.append(f"{w}: evidence must be a list")
            cards = []
        else:
            cards = c["evidence"]
        kinds = [check_evidence(card, f"{w}.evidence[{i}]", ctx, errors, cutoff, mechanism)
                 for i, card in enumerate(cards)]
        if state in DOC_STATES and not any(k in ("official_doc", "source_path", "default_release") for k in kinds):
            errors.append(f"{w}: doc_declared needs official_doc, source_path or default_release evidence")
        if state in RUN_STATES and "observed_run" not in kinds:
            errors.append(f"{w}: {state} needs observed_run evidence; this round runs nothing")
        if state in FAIL_STATES:
            if not _is_str(c["failure_reason"]):
                errors.append(f"{w}: {state} needs failure_reason")
            if not cards:
                errors.append(f"{w}: {state} needs evidence")
        elif c["failure_reason"] is not None:
            errors.append(f"{w}: failure_reason only for incompatible / partially_degraded / environment_limited")
        if state == "unverified" and cards:
            errors.append(f"{w}: unverified must not carry evidence; use doc_declared or a failure state")
    refs = rec["private_bench_refs"] if isinstance(rec["private_bench_refs"], list) else None
    if refs is None:
        errors.append(f"{where}: private_bench_refs must be a list ([] when none)")
    for i, card in enumerate(refs or []):
        check_evidence(card, f"{where}.private_bench_refs[{i}]", ctx, errors, cutoff,
                       {"private_bench_aggregate"}, tool_id)
    check_bench_wording(rec, where, errors)
    check_no_local_paths(rec, where, errors)
    return errors


def validate_round(rec, where, ctx):
    errors = []
    if not _keys(rec, ROUND_KEYS, ROUND_KEYS - {"note"}, where, errors):
        return errors
    check_synthetic_flag(rec, where, ctx, errors)
    if rec["codebook_version"] != ctx.schema["schema_version"]:
        errors.append(f"{where}: codebook_version must be {ctx.schema['schema_version']}")
    if not _is_str(rec["round"]):
        errors.append(f"{where}: round name is required")
    if not _is_str(rec["independence"]):
        errors.append(f"{where}: independence rule is required")
    coders = rec["coders"] if isinstance(rec["coders"], list) else []
    if len(coders) < 2:
        errors.append(f"{where}: the pilot needs at least two independent coders")
    seen_coders = set()
    for i, c in enumerate(coders):
        if _keys(c, ROUND_CODER_KEYS, ROUND_CODER_KEYS, f"{where}.coders[{i}]", errors):
            if not (isinstance(c["id"], str) and CODER_ID.match(c["id"])):
                errors.append(f"{where}.coders[{i}].id: lowercase letters, digits and hyphens")
            elif c["id"] in seen_coders:
                errors.append(f"{where}.coders[{i}].id: duplicate coder {c['id']!r}")
            else:
                seen_coders.add(c["id"])
            for fk in ("model_family", "dispatch"):
                if not _is_str(c[fk]):
                    errors.append(f"{where}.coders[{i}].{fk}: required non-empty text")
    seen = set()
    seen_configs = set()
    if not isinstance(rec["tools"], list) or not rec["tools"]:
        errors.append(f"{where}: tools must be a non-empty list")
        tools_list = []
    else:
        tools_list = rec["tools"]
    repo_root = ctx.repo.resolve()
    for i, t in enumerate(tools_list):
        w = f"{where}.tools[{i}]"
        if not _keys(t, ROUND_TOOL_KEYS, ROUND_TOOL_KEYS, w, errors):
            continue
        if t["tool_id"] in seen:
            errors.append(f"{w}: duplicate tool {t['tool_id']}")
        seen.add(t["tool_id"])
        check_tool(t["tool_id"], t["product"], w, ctx, errors)
        if t["role"] not in ROLES:
            errors.append(f"{w}: role must be one of {sorted(ROLES)}")
        if t["config_id"] is not None:
            if not (isinstance(t["config_id"], str) and CONFIG_ID.match(t["config_id"])):
                errors.append(f"{w}: config_id must be null (not chosen yet) or a config id")
            elif t["config_id"] in seen_configs:
                errors.append(f"{w}: duplicate config_id {t['config_id']}")
            else:
                seen_configs.add(t["config_id"])
        if not isinstance(t["evidence_entry"], list):
            errors.append(f"{w}: evidence_entry must be a list")
            entries_list = []
        else:
            entries_list = t["evidence_entry"]
        for entry in entries_list:
            if not _is_str(entry):
                errors.append(f"{w}: evidence_entry item must be non-empty text")
                continue
            path, _, key = entry.partition("#")
            if not path or path.startswith("/"):
                errors.append(f"{w}: evidence entry {entry!r} must be a repo-relative path")
                continue
            target = (ctx.repo / path).resolve()
            if not target.is_relative_to(repo_root):
                errors.append(f"{w}: evidence entry {entry!r} escapes repository root")
                continue
            if ctx.synthetic:
                continue
            if not target.is_file():
                errors.append(f"{w}: evidence entry {entry} does not exist")
            elif key and target.suffix == ".json":
                try:
                    payload = json.loads(target.read_text(), parse_constant=_reject_non_finite)
                except (OSError, ValueError) as exc:
                    errors.append(f"{w}: evidence entry {entry} unreadable JSON ({exc})")
                else:
                    if not isinstance(payload, dict) or key not in payload:
                        errors.append(f"{w}: evidence entry {entry} has no key {key}")
    check_no_local_paths(rec, where, errors)
    return errors


def _load(path, errors):
    try:
        return json.loads(path.read_text(), parse_constant=_reject_non_finite)
    except (OSError, ValueError) as exc:
        errors.append(f"{path.name}: cannot read JSON ({exc})")
        return None


def validate_tree(root, ctx):
    """Validate rounds/, configs/, codings/<coder>/ and adapters/<coder>/ under root and their links."""
    errors, rel = [], (lambda p: str(p.relative_to(root)))
    rounds, configs = {}, {}
    for p in sorted((root / "rounds").glob("*.json")):
        rec = _load(p, errors)
        if rec is None:
            continue
        errors += validate_round(rec, rel(p), ctx)
        if rec.get("round") != p.stem:
            errors.append(f"{rel(p)}: file name must equal round")
        rounds[p.stem] = rec
    for p in sorted((root / "configs").glob("*.json")):
        rec = _load(p, errors)
        if rec is None:
            continue
        errors += validate_config(rec, rel(p), ctx)
        if rec.get("config_id") != p.stem:
            errors.append(f"{rel(p)}: file name must equal config_id")
        configs[p.stem] = rec
        rnd = rounds.get(rec.get("round"))
        if rnd is None:
            errors.append(f"{rel(p)}: round {rec.get('round')!r} has no rounds/<round>.json")
        else:
            tool = next((t for t in rnd.get("tools", []) if t.get("tool_id") == rec.get("tool_id")), None)
            if tool is None:
                errors.append(f"{rel(p)}: tool {rec.get('tool_id')} is not listed in round {rec.get('round')}")
            elif tool.get("config_id") not in (None, p.stem):
                errors.append(f"{rel(p)}: round {rec.get('round')} names {tool.get('config_id')} for this tool")
    for name, rnd in rounds.items():
        for t in rnd.get("tools", []):
            if isinstance(t, dict) and t.get("config_id") and t["config_id"] not in configs:
                errors.append(f"rounds/{name}.json: config {t['config_id']} has no configs/ record")

    def owner(p, rec, kind):
        coder = (rec.get("coder") or {}).get("id") if isinstance(rec.get("coder"), dict) else None
        if coder != p.parent.name:
            errors.append(f"{rel(p)}: {kind} sits under {p.parent.name}/ but coder.id is {coder!r}")
        cfg = configs.get(rec.get("config_id"))
        if cfg is None:
            errors.append(f"{rel(p)}: config {rec.get('config_id')!r} has no configs/ record")
            return None
        rnd = rounds.get(rec.get("round"), {})
        # A recode round codes a config again under the current codebook; the config record keeps its first round.
        recode = any(isinstance(t, dict) and t.get("config_id") == rec.get("config_id") and t.get("role") == "recode"
                     for t in rnd.get("tools", []))
        if rec.get("round") != cfg.get("round") and not recode:
            errors.append(f"{rel(p)}: round differs from its config's round")
        if coder not in [c.get("id") for c in rnd.get("coders", []) if isinstance(c, dict)]:
            errors.append(f"{rel(p)}: coder {coder!r} is not listed in round {rec.get('round')}")
        return cfg

    for p in sorted((root / "codings").glob("*/*.json")):
        rec = _load(p, errors)
        if rec is None:
            continue
        cid = rec.get("config_id") if isinstance(rec, dict) else None
        errors += validate_coding(rec, rel(p), ctx, configs.get(cid) if isinstance(cid, str) else None)
        if rec.get("config_id") != p.stem:
            errors.append(f"{rel(p)}: file name must equal config_id")
        # subagents_enabled only states whether the product's subagent or delegation feature is on in this
        # configuration; F25 also counts other paths (timers, external events, agents launched over a public
        # protocol), so it is not tied to that flag (fields-0.8).
        owner(p, rec, "coding")
    for p in sorted((root / "adapters").glob("*/*.json")):
        rec = _load(p, errors)
        if rec is None:
            continue
        cfg = configs.get(rec.get("config_id")) or {}
        errors += validate_adapter(rec, rel(p), ctx, cfg.get("tool_id"))
        if rec.get("adapter_id") != p.stem:
            errors.append(f"{rel(p)}: file name must equal adapter_id")
        owner(p, rec, "adapter")
    for sub in ("configs", "rounds"):
        for p in (root / sub).glob("*/**/*.json") if (root / sub).exists() else []:
            errors.append(f"{rel(p)}: nested files are not read; keep {sub}/ flat")
    for sub in ("codings", "adapters"):
        base = root / sub
        if base.exists():
            for p in sorted(base.rglob("*.json")):
                if len(p.relative_to(base).parts) != 2:
                    errors.append(f"{rel(p)}: {sub}/ files must sit exactly at {sub}/<coder>/<id>.json")
    return errors


# ---------- templates ----------

def _blank_card():
    return {"evidence_kind": "", "source_url": "", "locator": "", "lines": "", "retrieved_at": "",
            "configuration_scope": "", "note": ""}


def make_templates(schema):
    blank_coder = {"id": "", "model": "", "prompt_version": "", "coded_at": ""}
    config = {k: "" for k in ("schema_version", "config_id", "round", "tool_id", "product", "view",
                              "version_or_commit", "mode", "representative_rationale", "entrypoint",
                              "install_method", "permission_mode", "operating_system", "model_policy",
                              "evidence_cutoff", "note")}
    config.update({"schema_version": CONFIG_SCHEMA, "synthetic": False, "view": "configured", "mode": "local",
                   "subagents_enabled": None, "enabled_extensions": [], "evidence": [_blank_card()],
                   "environment_premises": dict.fromkeys(PREMISE_KEYS, "")})
    entry = {"status": None, "value": None, "unknown_reason": None, "value_note": "", "evidence": [],
             "confidence": None, "coder_note": "", "review_status": "single_review", "vocabulary_proposals": []}

    def blank(field):
        e = copy.deepcopy(entry)
        if any(not fc.get("optional") for fc in field.get("facets", [])):  # right after value, read together
            e = {k: v for key, val in e.items()
                 for k, v in ([(key, val), ("facets", {fc["id"]: None for fc in field["facets"]
                                                       if not fc.get("optional")})]
                              if key == "value" else [(key, val)])}
        return e
    coding = {"schema_version": CODING_SCHEMA, "codebook_version": schema["schema_version"], "synthetic": False,
              "round": "", "config_id": "", "coder": dict(blank_coder), "independent": True,
              "evidence_cutoff": "", "fields": {f["id"]: blank(f) for f in schema["fields"]}}
    check = {"state": "unverified", "failure_reason": None, "evidence": [], "note": ""}
    adapter = {"schema_version": ADAPTER_SCHEMA, "synthetic": False, "adapter_id": "", "round": "", "config_id": "",
               "coder": dict(blank_coder),
               "model_endpoint": {"model_id": "", "provider": "", "channel": "", "endpoint_version": "",
                                  "parameters": {}},
               "access_path": "", "access_path_evidence": [_blank_card()], "adapter_configuration": "",
               "capability_checks": {c: dict(check) for c in schema["enums"]["capability_check"]},
               "private_bench_refs": [], "evidence_cutoff": "", "note": ""}
    return {"config.template.json": config, "coding.template.json": coding, "adapter.template.json": adapter}


def check_templates(schema, folder=DATA / "templates"):
    errors = []
    for name, expected in make_templates(schema).items():
        path = folder / name
        if not path.exists() or json.loads(path.read_text()) != expected:
            errors.append(f"templates/{name}: out of date; run validate_data.py --write-templates")
    return errors


# ---------- advisory lint (read-only, non-breaking on frozen rounds) ----------

LINT_CLOSED_KIND = "source_path"
_INFER_VARIANT_RE = re.compile(r"^.{0,10}推断(?!：)")
_DOC_ONLY_SOURCE_RE = re.compile(
    r"(?:^|/)(?:README|CHANGELOG|LICENSE|SECURITY|CONTRIBUTING)(?:\.[a-z0-9]+)?$|\.(?:md|mdx|txt|rst)$",
    re.IGNORECASE,
)


def is_closed_config(cfg):
    """True when the configuration record has no source_path evidence card (historical 14-config cohort)."""
    if not isinstance(cfg, dict):
        return False
    return not any(
        isinstance(e, dict) and e.get("evidence_kind") == LINT_CLOSED_KIND
        for e in cfg.get("evidence", [])
    )


def _is_doc_only_source_card(card):
    url, locator = (v if isinstance(v, str) else "" for v in (card.get("source_url"), card.get("locator")))
    try:
        url_path = urlsplit(url).path
    except ValueError:
        url_path = ""
    if url_path and _DOC_ONLY_SOURCE_RE.search(url_path):
        return True
    loc = re.split(r"[\s（(›·,:]", locator.strip())[0]
    return bool(loc and _DOC_ONLY_SOURCE_RE.search(loc))


def is_closed_core_config(cfg):
    """True when the execution core is closed-source (no code source_path, or explicitly marked closed).

    Catches configs like A01 whose only source_path cards point to public CHANGELOG/README markdown files.
    """
    if not isinstance(cfg, dict):
        return False
    vis = cfg.get("core_source_visibility")
    if vis == "closed":
        return True
    if vis == "open":
        return False
    cards = cfg.get("evidence")
    src_cards = [
        e for e in (cards if isinstance(cards, list) else [])
        if isinstance(e, dict) and e.get("evidence_kind") == LINT_CLOSED_KIND
    ]
    return not any(not _is_doc_only_source_card(c) for c in src_cards)


def lint_coding(rec, cfg, where, ctx):
    """Advisory lint findings on a single coding record against its config."""
    findings = []
    if not isinstance(rec, dict) or not isinstance(rec.get("fields"), dict):
        return findings
    fields = rec["fields"]
    closed = is_closed_core_config(cfg)
    for fid, entry in sorted(fields.items()):
        if not isinstance(entry, dict) or fid not in ctx.fields:
            continue
        st = entry.get("status")
        note = entry.get("value_note") or ""
        conf = entry.get("confidence")
        ev = entry.get("evidence") if isinstance(entry.get("evidence"), list) else []
        has_src = any(isinstance(c, dict) and c.get("evidence_kind") == LINT_CLOSED_KIND for c in ev)
        if st in ("known", "known_absent"):
            note = note if isinstance(note, str) else ""
            if closed and not has_src:
                if conf != "low":
                    findings.append(f"LINT L1 {where}.{fid}: closed config without source_path has confidence={conf!r} (expected 'low')")
                if not note.startswith("推断："):
                    findings.append(f"LINT L2 {where}.{fid}: closed config without source_path lacks '推断：' prefix")
            if isinstance(note, str) and not note.startswith("推断：") and _INFER_VARIANT_RE.match(note):
                findings.append(f"LINT L3 {where}.{fid}: value_note uses non-standard inference prefix variant")

    f06, f23 = fields.get("F06"), fields.get("F23")
    if isinstance(f06, dict) and isinstance(f23, dict):
        s06, s23 = f06.get("status"), f23.get("status")
        if s06 in ("known", "known_absent") and s23 in ("known", "known_absent"):
            v06 = _str_set(f06.get("value")) if s06 == "known" else set()
            v23 = _str_set(f23.get("value")) if s23 == "known" else set()
            if "container" in v06 and "container_policy" not in v23:
                findings.append(f"LINT L4a {where}: F06 includes 'container' but F23 omits 'container_policy'")
            if "container_policy" in v23 and "container" not in v06:
                extra = " (F06 is known_absent)" if s06 == "known_absent" else ""
                findings.append(f"LINT L4b {where}: F23 includes 'container_policy' but F06 omits 'container'{extra}")

    f25, f26 = fields.get("F25"), fields.get("F26")
    if isinstance(f25, dict):
        if f25.get("status") == "known" and f25.get("value") == "present" and isinstance(f26, dict):
            if f26.get("status") == "known_absent" or f26.get("value") == []:
                findings.append(f"LINT L5 {where}.F26: F25 is present but F26 is absent/empty")
        if f25.get("status") == "unknown":
            r25 = f25.get("unknown_reason")
            for dep in ("F26", "F27", "F28"):
                fe = fields.get(dep)
                if isinstance(fe, dict) and fe.get("status") == "unknown" and fe.get("unknown_reason") != r25:
                    findings.append(f"LINT L6 {where}.{dep}: unknown_reason={fe.get('unknown_reason')!r} differs from F25 ({r25!r})")

    f28 = fields.get("F28")
    if isinstance(f28, dict) and f28.get("status") in ("known", "known_absent"):
        v28 = _str_set(f28.get("value")) if f28.get("status") == "known" else set()
        fac28 = f28.get("facets") if isinstance(f28.get("facets"), dict) else {}
        if "cancel_propagation" not in v28:
            for fc in ("cancel_depth", "cancel_coverage"):
                if fac28.get(fc) is not None:
                    findings.append(f"LINT L7 {where}.F28.{fc}: non-null ({fac28.get(fc)!r}) without cancel_propagation")
    return findings


def lint_tree(root, ctx, study_root=None):
    """Advisory lint across data/codings (and optional batches/ archive consistency)."""
    root = Path(root)
    study_root = Path(study_root) if study_root is not None else root.parent
    rel = lambda p: str(p.relative_to(root))
    configs = {}
    for p in sorted((root / "configs").glob("*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(rec, dict) and "config_id" in rec:
                configs[rec["config_id"]] = rec
        except (OSError, json.JSONDecodeError):
            pass

    findings = []
    cur_rounds = set()
    by_cfg = {}
    for p in sorted((root / "codings").glob("*/*.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict):
            continue
        cid = rec.get("config_id")
        rnd = rec.get("round")
        if rnd:
            cur_rounds.add(rnd)
        ver = rec.get("codebook_version")
        by_cfg.setdefault(cid, []).append((p.parent.name, rnd, ver if isinstance(ver, str) else repr(ver)))
        findings += lint_coding(rec, configs.get(cid), rel(p), ctx)

    if len(cur_rounds) > 1:
        findings.append(f"LINT L8 codings: multiple rounds present in data/codings: {sorted(cur_rounds)}")
    for cid, entries in sorted(by_cfg.items()):
        if len({r for _, r, _ in entries}) > 1:
            findings.append(f"LINT L8 codings/{cid}: coders disagree on round ({entries})")
        if len({v for _, _, v in entries}) > 1:
            findings.append(f"LINT L8 codings/{cid}: coders disagree on codebook_version ({entries})")

    batches = study_root / "batches"
    if batches.is_dir():
        for bdir in sorted(batches.iterdir()):
            if not bdir.is_dir():
                continue
            if bdir.name in cur_rounds:
                findings.append(f"LINT L8 codings: active round {bdir.name!r} duplicates archived batches/{bdir.name}")
            for sub in sorted(bdir.iterdir()):
                if not sub.is_dir() or sub.name == "adjudications":
                    continue
                for p in sorted(sub.glob("*.json")):
                    try:
                        rec = json.loads(p.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if isinstance(rec, dict) and "round" in rec and rec["round"] != bdir.name:
                        findings.append(f"LINT L8 batches/{bdir.name}/{sub.name}/{p.name}: round={rec['round']!r} != folder {bdir.name!r}")
    return findings


def _trunk(schema):
    return [({k: f[k] for k in TRUNK_KEYS if k in f}, [v["id"] for v in f["vocabulary"]]) for f in schema["fields"]]


def check_candidate(path, active, registry=None):
    """Errors in a candidate codebook: its own shape, the frozen trunk of the active one, templates. Writes nothing."""
    errors = []
    schema = _load(Path(path), errors)
    if errors:
        return errors
    name = Path(path).name
    try:
        ver = schema.get("schema_version")
        if parse_schema_version(ver) <= parse_schema_version(active["schema_version"]):
            errors.append(f"{name}: schema_version must be newer than {active['schema_version']}")
        import schema_registry as sr
        if ver in sr.TAKEN_VERSIONS:
            errors.append(f"{name}: schema_version {ver!r} is already taken by a {sr.TAKEN_VERSIONS[ver]} codebook")
        reg = registry if registry is not None else sr.load_registry(DATA.parent)
        if ver in reg.by_version and (set(reg.by_version[ver].roles) & {sr.PILOT, sr.HISTORICAL, sr.ACTIVE}):
            errors.append(f"{name}: schema_version {ver!r} conflicts with existing registered roles {reg.by_version[ver].roles}")
        extra = sorted(set(schema) - set(active) - CANDIDATE_KEYS)
        missing = sorted(set(active) - set(schema))
        if extra or missing:
            errors.append(f"{name}: unexpected top-level keys {extra}, missing {missing}")
        errors += check_definitions(schema)
        for key in ("groups", "conditional_groups", "enums"):
            if schema.get(key) != active.get(key):
                errors.append(f"{name}: {key} differs from the active codebook")
        if _trunk(schema) != _trunk(active):
            errors.append(f"{name}: main fields (id, order, question, type, condition, vocabulary ids) differ from the active codebook")
        template = make_templates(schema)["coding.template.json"]["fields"]
        for f in schema["fields"]:
            want = {fc["id"] for fc in f.get("facets", []) if not fc.get("optional")}
            if set(template[f["id"]].get("facets", {})) != want:
                errors.append(f"{name}: template for {f['id']} does not list its required facets")
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        errors.append(f"{name}: malformed codebook ({type(exc).__name__}: {exc})")
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fixtures", action="store_true", help="also validate data/fixtures/synthetic")
    ap.add_argument("--write-templates", action="store_true", help="regenerate data/templates from the schema")
    ap.add_argument("--lint", action="store_true", help="print advisory lint findings without failing")
    ap.add_argument("--lint-strict", action="store_true", help="fail if advisory lint findings are present")
    ap.add_argument("--check-candidate", type=Path, metavar="PATH",
                    help="only check a candidate codebook against the active one; writes nothing")
    args = ap.parse_args(argv)
    ctx = Context()
    if args.check_candidate:
        errors = check_candidate(args.check_candidate, ctx.schema)
        for e in errors:
            print(e)
        return 1 if errors else 0
    if args.write_templates:
        (DATA / "templates").mkdir(exist_ok=True)
        for name, body in make_templates(ctx.schema).items():
            (DATA / "templates" / name).write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n")
    errors = check_definitions(ctx.schema) + check_templates(ctx.schema) + validate_tree(DATA, ctx)
    if args.fixtures:
        errors += [f"fixtures/synthetic/{e}" for e in validate_tree(FIXTURES, Context(ctx.schema, synthetic=True))]
    for e in errors:
        print(e)
    lints = lint_tree(DATA, ctx, study_root=DATA.parent) if (args.lint or args.lint_strict) else []
    for l in lints:
        print(l)
    return 1 if (errors or (args.lint_strict and lints)) else 0


if __name__ == "__main__":
    sys.exit(main())
