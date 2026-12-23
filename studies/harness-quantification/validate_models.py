#!/usr/bin/env python3
"""MIT. Validator and cross-table integrity checker for the §12.2/§12.3 Model Endpoint
Table (M table: data/models/endpoints-0.1.json).

Checks:
1. Schema completeness (all 6 §12.3 feature layers + valid capability states).
2. Full coverage of all 13 model families in research/volatile-facts.json.
3. Cross-table foreign-key integrity against:
   - H table (adjudication-2 short harness codes A01..D05),
   - K table (phase3 link-checks.json run_refs when state == live_verified),
   - research/private-bench/configs.json config IDs.
4. Enforces epistemic discipline: any endpoint claiming `live_verified` MUST link
   non-empty `phase3_link_check_refs` that actually exist in link-checks.json.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
MODELS_PATH = HERE / "data" / "models" / "endpoints-0.1.json"
VOLATILE_PATH = REPO_ROOT / "research" / "volatile-facts.json"
PRIVATE_CONFIGS_PATH = REPO_ROOT / "research" / "private-bench" / "configs.json"
PHASE3_K_PATH = HERE / "experiments" / "phase3-qwen-cross-harness" / "results" / "link-checks.json"
CONFIGS_DIR = HERE / "data" / "configs"

REQUIRED_CAP_KEYS = (
    "structured_tools",
    "parallel_tool_calls",
    "streaming",
    "multimodal_vision",
    "reasoning_mode",
)
ALLOWED_CAP_STATES = frozenset({"live_verified", "doc_claimed", "unknown", "unsupported"})
PASSING_K_STATES = frozenset({"min_request_ok", "multistep_ok", "target_task_ok"})
CAP_TO_REQUIRED_K = {
    "structured_tools": "K01",
    "parallel_tool_calls": "K03",
    "streaming": "K05",
    "multimodal_vision": "K07",
}
ABS_PATH_RE = re.compile(r"(?:^|[\s\"'`(\[:,;（【：、]|file://)(?:/Users/|/home/|/private/|[A-Za-z]:[\\/])")


def _reject_non_finite(token: str) -> None:
    raise ValueError(f"non-finite JSON constant not allowed: {token}")


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_non_finite)


def _has_local_path(obj: Any) -> bool:
    if isinstance(obj, str):
        return bool(ABS_PATH_RE.search(obj))
    if isinstance(obj, dict):
        return any(_has_local_path(str(k)) or _has_local_path(v) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_has_local_path(v) for v in obj)
    return False


def validate_models(
    models_path: Path = MODELS_PATH,
    volatile_path: Path = VOLATILE_PATH,
    private_configs_path: Path = PRIVATE_CONFIGS_PATH,
    phase3_k_path: Path = PHASE3_K_PATH,
    configs_dir: Path = CONFIGS_DIR,
) -> List[str]:
    issues: List[str] = []
    doc = _load(models_path)
    if not isinstance(doc, dict):
        return ["M table root must be a JSON object"]
    if _has_local_path(doc):
        issues.append("M table contains a machine-specific absolute path")

    declared_raw = doc.get("valid_capability_states")
    if (
        not isinstance(declared_raw, list)
        or not all(isinstance(s, str) for s in declared_raw)
        or len(declared_raw) != len(set(declared_raw))
        or set(declared_raw) != ALLOWED_CAP_STATES
    ):
        issues.append(f"valid_capability_states must equal {sorted(ALLOWED_CAP_STATES)}")
    effective_states = ALLOWED_CAP_STATES & set(declared_raw if isinstance(declared_raw, list) else [])

    endpoints = doc.get("endpoints")
    if not isinstance(endpoints, list):
        issues.append("endpoints must be a list")
        return issues

    # Reference sets from H, K, volatile-facts, private-bench
    known_h_codes = {p.name.split("__")[0] for p in configs_dir.glob("*.json") if "__" in p.name}
    volatile = _load(volatile_path)
    expected_families = {row[0] for row in volatile["tables"]["model-families"]["rows"]}
    pb_configs = set(_load(private_configs_path)["configs"].keys())
    k_doc = _load(phase3_k_path)
    if _has_local_path(k_doc):
        issues.append("K table link-checks.json contains a machine-specific absolute path")
    # Map passing non-synthetic run_ref -> (model_id, check_id)
    valid_run_refs: Dict[str, tuple[str, str]] = {}
    for entry in k_doc.get("entries", []):
        if entry.get("synthetic") is not False:
            continue
        model_id = entry.get("model_id")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        for check_id, rec in (entry.get("checks") or {}).items():
            if not isinstance(rec, dict):
                continue
            ref = rec.get("run_ref")
            if isinstance(ref, str) and ref and rec.get("state") in PASSING_K_STATES:
                valid_run_refs[ref] = (model_id, check_id)

    seen_ids = set()
    covered_families = set()
    for idx, ep in enumerate(endpoints):
        if not isinstance(ep, dict):
            issues.append(f"endpoints[{idx}]: entry must be a JSON object")
            continue
        eid = ep.get("endpoint_id")
        pfx = f"endpoints[{idx}] ({eid})"
        if not isinstance(eid, str) or not eid.strip() or eid in seen_ids:
            issues.append(f"{pfx}: missing or duplicate endpoint_id")
        else:
            seen_ids.add(eid)

        for req in ("model_id", "display_name", "metadata", "interface_capabilities", "io_bounds", "controllability", "billing_channel", "linked_tables"):
            if req not in ep:
                issues.append(f"{pfx}: missing top-level section {req!r}")
        for req_str in ("model_id", "display_name"):
            if req_str in ep and (not isinstance(ep[req_str], str) or not ep[req_str].strip()):
                issues.append(f"{pfx}: {req_str} must be a non-empty string")
        for req_dict in ("metadata", "interface_capabilities", "io_bounds", "controllability", "billing_channel", "linked_tables"):
            if req_dict in ep and (not isinstance(ep[req_dict], dict) or not ep[req_dict]):
                issues.append(f"{pfx}: {req_dict} must be a non-empty object")

        meta = ep.get("metadata") if isinstance(ep.get("metadata"), dict) else {}
        fam = meta.get("family")
        if not isinstance(fam, str) or fam not in expected_families:
            issues.append(f"{pfx}: metadata.family {fam!r} is missing or not in volatile-facts families")
        else:
            covered_families.add(fam)

        caps = ep.get("interface_capabilities") if isinstance(ep.get("interface_capabilities"), dict) else {}
        extra_caps = sorted(set(caps) - set(REQUIRED_CAP_KEYS))
        if extra_caps:
            issues.append(f"{pfx}: unexpected capability keys {extra_caps}")
        live_caps: List[str] = []
        for ck in REQUIRED_CAP_KEYS:
            val = caps.get(ck)
            if val not in effective_states:
                issues.append(f"{pfx}: invalid capability {ck}={val!r}")
            if val == "live_verified":
                live_caps.append(ck)

        lt = ep.get("linked_tables") if isinstance(ep.get("linked_tables"), dict) else {}
        sources = lt.get("sources")
        if not isinstance(sources, list) or not sources or not all(isinstance(s, str) and s.startswith("https://") for s in sources):
            issues.append(f"{pfx}: must list at least one primary source URL (https://)")
        assoc = lt.get("associated_harnesses", [])
        if not isinstance(assoc, list) or len(assoc) != len(set(assoc)):
            issues.append(f"{pfx}: associated_harnesses must be a list of unique harness codes")
        else:
            for hc in assoc:
                if not isinstance(hc, str) or hc not in known_h_codes:
                    issues.append(f"{pfx}: unknown harness short code {hc!r} in associated_harnesses")
        pbc = lt.get("private_bench_configs", [])
        if not isinstance(pbc, list) or len(pbc) != len(set(pbc)):
            issues.append(f"{pfx}: private_bench_configs must be a list of unique config IDs")
        else:
            for pc in pbc:
                if not isinstance(pc, str) or pc not in pb_configs:
                    issues.append(f"{pfx}: unknown private_bench_config {pc!r}")
        k_refs = lt.get("phase3_link_check_refs", [])
        if not isinstance(k_refs, list) or len(k_refs) != len(set(k_refs)):
            issues.append(f"{pfx}: phase3_link_check_refs must be a list of unique run refs")
            k_refs = []
        if live_caps and not k_refs:
            issues.append(f"{pfx}: claims live_verified without phase3_link_check_refs")
        verified_checks = set()
        ep_model_id = ep.get("model_id")
        for ref in k_refs:
            if not isinstance(ref, str) or ref not in valid_run_refs:
                issues.append(f"{pfx}: phase3_link_check_ref {ref!r} not found in link-checks.json (passing, non-synthetic)")
            else:
                ref_model, ref_check = valid_run_refs[ref]
                if ref_model != ep_model_id:
                    issues.append(f"{pfx}: phase3_link_check_ref {ref!r} belongs to model {ref_model!r}, not {ep_model_id!r}")
                else:
                    verified_checks.add(ref_check)
        for ck in live_caps:
            need_k = CAP_TO_REQUIRED_K.get(ck)
            if need_k and need_k not in verified_checks:
                issues.append(f"{pfx}: live_verified capability {ck!r} requires a passing {need_k} ref in phase3_link_check_refs")

    missing_families = sorted(expected_families - covered_families)
    if missing_families:
        issues.append(f"Missing volatile-facts model families in M table: {missing_families}")

    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate §12.3 Model Endpoint Table M")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()
    issues = validate_models()
    if issues:
        for i in issues:
            print(f"ERROR: {i}", file=sys.stderr)
        return 1
    doc = _load(MODELS_PATH)
    eps = doc["endpoints"]
    live = sum(1 for e in eps if any(e["interface_capabilities"].get(k) == "live_verified" for k in REQUIRED_CAP_KEYS))
    fams = sorted({e["metadata"]["family"] for e in eps})
    if args.summary:
        print(json.dumps({"endpoints": len(eps), "families": len(fams), "live_verified_endpoints": live, "issues": []}, ensure_ascii=False, indent=2))
    else:
        print(f"OK: M table valid ({len(eps)} endpoints across {len(fams)} families, {live} live_verified, 0 issues)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
