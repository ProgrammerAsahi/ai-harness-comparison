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


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def validate_models(
    models_path: Path = MODELS_PATH,
    volatile_path: Path = VOLATILE_PATH,
    private_configs_path: Path = PRIVATE_CONFIGS_PATH,
    phase3_k_path: Path = PHASE3_K_PATH,
    configs_dir: Path = CONFIGS_DIR,
) -> List[str]:
    issues: List[str] = []
    doc = _load(models_path)
    valid_states = set(doc.get("valid_capability_states", []))
    endpoints = doc.get("endpoints", [])

    # Reference sets from H, K, volatile-facts, private-bench
    known_h_codes = {p.name.split("__")[0] for p in configs_dir.glob("*.json")}
    volatile = _load(volatile_path)
    expected_families = {row[0] for row in volatile["tables"]["model-families"]["rows"]}
    pb_configs = set(_load(private_configs_path)["configs"].keys())
    k_doc = _load(phase3_k_path)
    valid_run_refs = {
        rec["run_ref"]
        for entry in k_doc.get("entries", [])
        for rec in entry.get("checks", {}).values()
        if rec.get("run_ref")
    }

    seen_ids = set()
    covered_families = set()
    for idx, ep in enumerate(endpoints):
        pfx = f"endpoints[{idx}] ({ep.get('endpoint_id')})"
        eid = ep.get("endpoint_id")
        if not eid or eid in seen_ids:
            issues.append(f"{pfx}: missing or duplicate endpoint_id")
        seen_ids.add(eid)

        for req in ("model_id", "display_name", "metadata", "interface_capabilities", "io_bounds", "controllability", "billing_channel", "linked_tables"):
            if req not in ep:
                issues.append(f"{pfx}: missing top-level section {req!r}")

        fam = ep.get("metadata", {}).get("family")
        if fam:
            covered_families.add(fam)

        caps = ep.get("interface_capabilities", {})
        has_live = False
        for ck in REQUIRED_CAP_KEYS:
            val = caps.get(ck)
            if val not in valid_states:
                issues.append(f"{pfx}: invalid capability {ck}={val!r}")
            if val == "live_verified":
                has_live = True

        lt = ep.get("linked_tables", {})
        if not lt.get("sources"):
            issues.append(f"{pfx}: must list at least one primary source URL")
        for hc in lt.get("associated_harnesses", []):
            if hc not in known_h_codes:
                issues.append(f"{pfx}: unknown harness short code {hc!r} in associated_harnesses")
        for pc in lt.get("private_bench_configs", []):
            if pc not in pb_configs:
                issues.append(f"{pfx}: unknown private_bench_config {pc!r}")
        k_refs = lt.get("phase3_link_check_refs", [])
        if has_live and not k_refs:
            issues.append(f"{pfx}: claims live_verified without phase3_link_check_refs")
        for ref in k_refs:
            if ref not in valid_run_refs:
                issues.append(f"{pfx}: phase3_link_check_ref {ref!r} not found in link-checks.json")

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
    live = sum(1 for e in eps if "live_verified" in e["interface_capabilities"].values())
    fams = sorted({e["metadata"]["family"] for e in eps})
    if args.summary:
        print(json.dumps({"endpoints": len(eps), "families": len(fams), "live_verified_endpoints": live, "issues": []}, ensure_ascii=False, indent=2))
    else:
        print(f"OK: M table valid ({len(eps)} endpoints across {len(fams)} families, {live} live_verified, 0 issues)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
