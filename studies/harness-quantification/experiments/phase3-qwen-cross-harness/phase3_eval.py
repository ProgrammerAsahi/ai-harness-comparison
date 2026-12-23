#!/usr/bin/env python3
"""MIT. Phase 3 validator, trajectory parser, and paired empirical evaluator
for Direction 2 (K01-K10 link checks) and Direction 3 (cross-harness controlled tasks).

Methodology guardrails (report.md §12.2, §12.4, §12.5, §13.4-§13.7):
- Strictly separates real runs from synthetic test fixtures (rejects synthetic=true
  in committed real result ledgers).
- Preserves full denominator with explicit failure taxonomy (task_failed, budget_stop,
  infra_error, incompatible, interrupted).
- Computes task-paired success differences with task-level cluster bootstrap 95% CI (§13.5).
- Reports dual cost metrics (§13.6): mean cost per successful run AND total cost
  including failures divided by successful runs.
- Never emits an overall cross-product winner ranking.
"""
import argparse
import itertools
import json
import math
import random
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
STUDY_ROOT = HERE.parent.parent
SCHEMA_PATH = STUDY_ROOT / "data" / "schema" / "model-link-check-0.1.json"
PROTOCOL_PATH = HERE / "protocol.json"
LINK_CHECKS_PATH = HERE / "results" / "link-checks.json"
CONTROLLED_RUNS_PATH = HERE / "results" / "controlled-runs.json"

VALID_VERDICTS = ("pass", "fail", "void")
VALID_FAILURE_CLASSES = (
    "none",
    "task_failed",
    "budget_stop",
    "infra_error",
    "incompatible",
    "interrupted",
)

SIGN_FLIP_MAX_TASKS = 16
PRIMARY_METRIC = "total_input_tokens"
TIER_MODELS = ("qwen3.8-flash", "qwen3.8-max")  # (numerator, denominator)
TIER_SHELLS = ("A04", "A07", "A06")
TIER_TASKS = tuple(f"T{i:02d}" for i in range(1, 9))
TIER_SLICES = {"T06_T08": ("T06", "T07", "T08"), "T06_T08_excl_T07": ("T06", "T08")}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_probe_artifacts(
    events_path: Optional[Path] = None,
    summary_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Parse orchestrator events.jsonl and summary.json into normalized §12.5 behavioral metrics."""
    metrics: Dict[str, Any] = {
        "steps": 0,
        "tool_calls": 0,
        "parallel_tool_batches": 0,
        "max_tools_in_turn": 0,
        "tool_errors": 0,
        "compactions": 0,
        "retries": 0,
        "subagent_calls": 0,
        "input_tokens": 0,
        "input_uncached": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "cached_tokens": 0,
        "cache_write_tokens": 0,
        "wall_seconds": 0.0,
        "exit_reason": "unknown",
    }

    if events_path and events_path.exists():
        tools_per_step: Dict[int, int] = defaultdict(int)
        synthetic_step = 0
        for raw_line in events_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            etype = str(ev.get("type") or ev.get("event") or "").lower()
            if etype in ("step", "turn_start", "step_start", "assistant_turn", "llm_request"):
                step_n = ev.get("n") if isinstance(ev.get("n"), int) else (synthetic_step + 1)
                synthetic_step = max(synthetic_step, step_n)
                metrics["steps"] = max(metrics["steps"], synthetic_step)
            elif etype in ("tool_call", "tool_use", "function_call"):
                metrics["tool_calls"] += 1
                step_key = ev.get("step") if isinstance(ev.get("step"), int) else synthetic_step
                tools_per_step[step_key] += 1
                tname = str(ev.get("tool") or ev.get("name") or "").lower()
                if any(k in tname for k in ("subagent", "task", "delegate")):
                    metrics["subagent_calls"] += 1
            elif etype in ("tool_result", "tool_error", "error"):
                is_err = etype in ("tool_error", "error") or bool(ev.get("is_error")) or (
                    isinstance(ev.get("exit_code"), int) and ev.get("exit_code") != 0
                )
                if is_err:
                    metrics["tool_errors"] += 1
            elif "compact" in etype or "summariz" in etype:
                metrics["compactions"] += 1
            elif etype == "rate_limit" or "retry" in etype or ev.get("status_code") in (429, 502, 503):
                metrics["retries"] += 1
            elif etype in ("step_usage", "usage", "token_usage", "turn_end"):
                u = ev.get("usage") if isinstance(ev.get("usage"), dict) else ev
                if isinstance(u, dict):
                    inc = int(u.get("input_uncached") or 0)
                    crd = int(u.get("cache_read") or u.get("cached_tokens") or u.get("cache_read_tokens") or 0)
                    cwr = int(u.get("cache_write") or u.get("cache_write_tokens") or 0)
                    inp = int(u.get("input_tokens") or u.get("prompt_tokens") or (inc + crd + cwr))
                    metrics["input_uncached"] += inc
                    metrics["cached_tokens"] += crd
                    metrics["cache_write_tokens"] += cwr
                    metrics["input_tokens"] += inp
                    metrics["output_tokens"] += int(u.get("output") or u.get("output_tokens") or u.get("completion_tokens") or 0)
                    metrics["reasoning_tokens"] += int(u.get("reasoning") or u.get("reasoning_tokens") or 0)
        if tools_per_step:
            metrics["max_tools_in_turn"] = max(tools_per_step.values())
            metrics["parallel_tool_batches"] = sum(1 for c in tools_per_step.values() if c >= 2)

    if summary_path and summary_path.exists():
        s = load_json(summary_path)
        if s.get("steps") is not None:
            metrics["steps"] = int(s["steps"])
        if s.get("tool_calls_count") is not None:
            metrics["tool_calls"] = int(s["tool_calls_count"])
        elif s.get("tool_calls") is not None:
            metrics["tool_calls"] = int(s["tool_calls"])
        if s.get("error_count") is not None and metrics["tool_errors"] == 0:
            metrics["tool_errors"] = int(s["error_count"])
        for k in ("tool_errors", "compactions", "retries"):
            if s.get(k) is not None and metrics[k] == 0:
                metrics[k] = int(s[k])
        u = s.get("usage_total") if isinstance(s.get("usage_total"), dict) else s
        if isinstance(u, dict):
            has_orch_usage = any(u.get(k) is not None for k in ("input_uncached", "cache_read", "output"))
            if has_orch_usage:
                inc = int(u.get("input_uncached") or 0)
                crd = int(u.get("cache_read") or 0)
                cwr = int(u.get("cache_write") or 0)
                metrics["input_uncached"] = inc
                metrics["cached_tokens"] = crd
                metrics["cache_write_tokens"] = cwr
                metrics["input_tokens"] = inc + crd + cwr
                metrics["output_tokens"] = int(u.get("output") or 0)
                metrics["reasoning_tokens"] = int(u.get("reasoning") or 0)
            else:
                if u.get("input_tokens") is not None:
                    metrics["input_tokens"] = int(u["input_tokens"])
                if u.get("output_tokens") is not None:
                    metrics["output_tokens"] = int(u["output_tokens"])
                cached = u.get("cached_tokens") if u.get("cached_tokens") is not None else u.get("cache_read_tokens")
                if cached is not None:
                    metrics["cached_tokens"] = int(cached)
                if u.get("input_tokens") is not None:
                    metrics["input_uncached"] = max(0, metrics["input_tokens"] - metrics["cached_tokens"])
            if u.get("api_equiv_usd") is not None:
                metrics["api_equiv_usd"] = float(u["api_equiv_usd"])
            elif u.get("usd") is not None:
                metrics["api_equiv_usd"] = float(u["usd"])
        for wk in ("elapsed_s", "wall_seconds", "duration_s"):
            if s.get(wk) is not None:
                metrics["wall_seconds"] = float(s[wk])
                break
        for rk in ("exit_reason", "stop_reason", "status"):
            if s.get(rk):
                metrics["exit_reason"] = str(s[rk])
                break
        if s.get("reason"):
            metrics["reason_detail"] = str(s["reason"])
        if s.get("harness_version"):
            metrics["harness_version"] = str(s["harness_version"])
        if s.get("model_reported"):
            metrics["model_reported"] = str(s["model_reported"])
        if s.get("cancel_triggered") is not None:
            metrics["cancel_triggered"] = bool(s["cancel_triggered"])
        if s.get("cancel_latency_s") is not None:
            metrics["cancel_latency_s"] = float(s["cancel_latency_s"])

    return metrics


def validate_ledgers(
    schema_path: Path = SCHEMA_PATH,
    protocol_path: Path = PROTOCOL_PATH,
    link_checks_path: Path = LINK_CHECKS_PATH,
    controlled_runs_path: Path = CONTROLLED_RUNS_PATH,
) -> List[str]:
    """Validate protocol, K-table link checks, and Y-table controlled runs."""
    issues: List[str] = []
    schema = load_json(schema_path)
    valid_states = {s["id"] for s in schema["states"]}
    valid_checks = [c["id"] for c in schema["checks"]]

    protocol = load_json(protocol_path)
    known_harnesses = {h["harness_config_id"] for h in protocol["harnesses"]}
    known_models = {m["model_id"] for m in protocol["models"]}
    known_tasks = {t["task_id"] for t in protocol["controlled_tasks"]}

    # Validate K-table
    lc = load_json(link_checks_path)
    seen_pairs = set()
    for idx, entry in enumerate(lc.get("entries", [])):
        prefix = f"link-checks.entries[{idx}]"
        if entry.get("synthetic") is True:
            issues.append(f"{prefix}: synthetic=true entry is forbidden in committed real ledger")
        hid = entry.get("harness_config_id")
        mid = entry.get("model_id")
        if hid not in known_harnesses:
            issues.append(f"{prefix}: unknown harness_config_id={hid!r}")
        if mid not in known_models:
            issues.append(f"{prefix}: unknown model_id={mid!r}")
        pair_key = (hid, mid, entry.get("provider_channel"))
        if pair_key in seen_pairs:
            issues.append(f"{prefix}: duplicate pair {pair_key}")
        seen_pairs.add(pair_key)
        checks = entry.get("checks", {})
        missing = [cid for cid in valid_checks if cid not in checks]
        if missing:
            issues.append(f"{prefix}: missing checks {missing}")
        for cid, rec in checks.items():
            if cid not in valid_checks:
                issues.append(f"{prefix}.checks.{cid}: unknown check_id")
            st = rec.get("state")
            if st not in valid_states:
                issues.append(f"{prefix}.checks.{cid}: invalid state {st!r}")
            if st in ("min_request_ok", "multistep_ok", "target_task_ok", "degraded", "incompatible") and not rec.get("run_ref"):
                issues.append(f"{prefix}.checks.{cid}: executed state {st!r} requires non-empty run_ref")

    # Validate Y-table
    cr = load_json(controlled_runs_path)
    seen_runs = set()
    for idx, run in enumerate(cr.get("runs", [])):
        prefix = f"controlled-runs.runs[{idx}]"
        if run.get("synthetic") is True:
            issues.append(f"{prefix}: synthetic=true run is forbidden in committed real ledger")
        rid = run.get("run_id")
        if not rid or rid in seen_runs:
            issues.append(f"{prefix}: missing or duplicate run_id={rid!r}")
        seen_runs.add(rid)
        if run.get("harness_config_id") not in known_harnesses:
            issues.append(f"{prefix}: unknown harness_config_id={run.get('harness_config_id')!r}")
        if run.get("model_id") not in known_models:
            issues.append(f"{prefix}: unknown model_id={run.get('model_id')!r}")
        if run.get("task_id") not in known_tasks:
            issues.append(f"{prefix}: unknown task_id={run.get('task_id')!r}")
        verdict = run.get("verdict")
        fclass = run.get("failure_class")
        if verdict not in VALID_VERDICTS:
            issues.append(f"{prefix}: invalid verdict={verdict!r}")
        if fclass not in VALID_FAILURE_CLASSES:
            issues.append(f"{prefix}: invalid failure_class={fclass!r}")
        if verdict == "pass" and fclass != "none":
            issues.append(f"{prefix}: verdict=pass must have failure_class='none'")
        if verdict == "fail" and fclass == "none":
            issues.append(f"{prefix}: verdict=fail must specify a non-'none' failure_class")
        if run.get("discount_window_ok") is not True:
            issues.append(f"{prefix}: real qwen-tp run must record discount_window_ok=true")

    return issues


def paired_task_bootstrap(
    runs: List[Dict[str, Any]],
    harness_a: str,
    harness_b: str,
    model_id: str,
    n_boot: int = 2000,
    seed: int = 20261218,
) -> Dict[str, Any]:
    """Task-level cluster bootstrap for paired success-rate difference (A - B) on shared tasks (§13.5)."""
    by_task_a: Dict[str, List[int]] = defaultdict(list)
    by_task_b: Dict[str, List[int]] = defaultdict(list)
    for r in runs:
        if r.get("synthetic") is True or r.get("model_id") != model_id or r.get("verdict") == "void":
            continue
        val = 1 if r.get("verdict") == "pass" else 0
        if r.get("harness_config_id") == harness_a:
            by_task_a[r["task_id"]].append(val)
        elif r.get("harness_config_id") == harness_b:
            by_task_b[r["task_id"]].append(val)

    shared_tasks = sorted(set(by_task_a) & set(by_task_b))
    if not shared_tasks:
        return {
            "harness_a": harness_a,
            "harness_b": harness_b,
            "model_id": model_id,
            "shared_tasks": 0,
            "diff_a_minus_b": None,
            "ci95": None,
        }

    # Task-level mean success rates (equal weight per task)
    task_diffs = [
        (sum(by_task_a[t]) / len(by_task_a[t])) - (sum(by_task_b[t]) / len(by_task_b[t]))
        for t in shared_tasks
    ]
    obs_diff = sum(task_diffs) / len(task_diffs)
    rng = random.Random(seed)
    k = len(shared_tasks)
    samples = []
    for _ in range(n_boot):
        picked = [task_diffs[rng.randrange(k)] for _ in range(k)]
        samples.append(sum(picked) / k)
    samples.sort()
    lo = samples[int(0.025 * (n_boot - 1))]
    hi = samples[int(0.975 * (n_boot - 1))]
    return {
        "harness_a": harness_a,
        "harness_b": harness_b,
        "model_id": model_id,
        "shared_tasks": k,
        "rate_a": round(sum(sum(by_task_a[t]) / len(by_task_a[t]) for t in shared_tasks) / k, 4),
        "rate_b": round(sum(sum(by_task_b[t]) / len(by_task_b[t]) for t in shared_tasks) / k, 4),
        "diff_a_minus_b": round(obs_diff, 4),
        "ci95": [round(lo, 4), round(hi, 4)],
    }


def exact_sign_flip_p(diffs: List[float]) -> Optional[float]:
    """Two-sided exact sign-flip p-value for the mean of paired task differences.

    Enumerates all 2^k sign assignments. Returns None for k == 0 or k > SIGN_FLIP_MAX_TASKS.
    """
    k = len(diffs)
    if k == 0 or k > SIGN_FLIP_MAX_TASKS:
        return None
    threshold = abs(sum(diffs) / k) - 1e-9
    hits = sum(
        1
        for signs in itertools.product((-1, 1), repeat=k)
        if abs(sum(s * d for s, d in zip(signs, diffs)) / k) >= threshold
    )
    return hits / 2 ** k


def holm_adjust(p_values: List[Optional[float]]) -> List[Optional[float]]:
    """Holm-Bonferroni adjusted p-values in input order; None entries are not part of the family."""
    order = sorted((i for i, p in enumerate(p_values) if p is not None), key=lambda i: p_values[i])
    adjusted: List[Optional[float]] = [None] * len(p_values)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(order) - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def compute_tier_ratios(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-shell flash/max ratios of total input tokens and steps, per task and for T06-T08 slices.

    Runs are averaged within (shell, model, task) first; slice ratios are ratios of the summed
    task means. A ratio is None if a required task is missing for either model or max sums to 0.
    """
    cells: Dict[Tuple[str, str, str], List[Tuple[float, float]]] = defaultdict(list)
    for r in runs:
        if r.get("synthetic") is True or r.get("verdict") == "void":
            continue
        key = (r["harness_config_id"].split("__")[0], r["model_id"], r["task_id"].split("_")[0])
        total_input = (r.get("input_uncached") or 0) + (r.get("cached_tokens") or 0)
        cells[key].append((float(total_input), float(r.get("steps") or 0)))

    def ratios(shell: str, tasks: Tuple[str, ...]) -> Dict[str, Optional[float]]:
        out: Dict[str, Optional[float]] = {}
        for idx, name in enumerate(("total_input_ratio", "steps_ratio")):
            sums = []
            for mid in TIER_MODELS:
                groups = [cells.get((shell, mid, t)) for t in tasks]
                sums.append(sum(statistics.mean(x[idx] for x in g) for g in groups) if all(groups) else None)
            num, den = sums
            out[name] = round(num / den, 3) if num is not None and den else None
        return out

    result: Dict[str, Any] = {}
    for shell in TIER_SHELLS:
        row: Dict[str, Any] = {"tasks": {t: ratios(shell, (t,)) for t in TIER_TASKS}}
        for name, tasks in TIER_SLICES.items():
            row[name] = ratios(shell, tasks)
        result[shell] = row
    return result


def paired_metric_bootstrap(
    runs: List[Dict[str, Any]],
    harness_a: str,
    harness_b: str,
    model_id: str,
    metric_fn,
    n_boot: int = 2000,
    seed: int = 20261218,
) -> Dict[str, Any]:
    """Task-level cluster bootstrap for continuous behavioral/resource metric difference (A - B)."""
    by_task_a: Dict[str, List[float]] = defaultdict(list)
    by_task_b: Dict[str, List[float]] = defaultdict(list)
    for r in runs:
        if r.get("synthetic") is True or r.get("model_id") != model_id or r.get("verdict") == "void":
            continue
        val = float(metric_fn(r))
        if r.get("harness_config_id") == harness_a:
            by_task_a[r["task_id"]].append(val)
        elif r.get("harness_config_id") == harness_b:
            by_task_b[r["task_id"]].append(val)

    shared_tasks = sorted(set(by_task_a) & set(by_task_b))
    if not shared_tasks:
        return {"shared_tasks": 0, "diff_a_minus_b": None, "ci95": None, "mean_ratio": None}

    diffs = []
    ratios = []
    means_a = []
    means_b = []
    for t in shared_tasks:
        ma = statistics.mean(by_task_a[t])
        mb = statistics.mean(by_task_b[t])
        means_a.append(ma)
        means_b.append(mb)
        diffs.append(ma - mb)
        if mb > 0:
            ratios.append(ma / mb)
    obs = statistics.mean(diffs)
    rng = random.Random(seed)
    k = len(shared_tasks)
    samples = sorted(
        sum(diffs[rng.randrange(k)] for _ in range(k)) / k
        for _ in range(n_boot)
    )
    # Leave-one-task-out mean differences (needs at least 2 tasks).
    loo = [statistics.mean(diffs[:i] + diffs[i + 1 :]) for i in range(k)] if k >= 2 else []
    mean_ratio = round(statistics.mean(ratios), 3) if ratios else None
    sum_b = sum(means_b)
    return {
        "shared_tasks": k,
        "mean_a": round(statistics.mean(statistics.mean(by_task_a[t]) for t in shared_tasks), 2),
        "mean_b": round(statistics.mean(statistics.mean(by_task_b[t]) for t in shared_tasks), 2),
        "diff_a_minus_b": round(obs, 2),
        "ci95": [round(samples[int(0.025 * (n_boot - 1))], 2), round(samples[int(0.975 * (n_boot - 1))], 2)],
        "mean_ratio": mean_ratio,
        "mean_of_task_ratios": mean_ratio,
        "ratio_of_means": round(sum(means_a) / sum_b, 3) if sum_b != 0 else None,
        "exact_sign_flip_p": exact_sign_flip_p(diffs),
        "loo_mean_diff_min": round(min(loo), 2) if loo else None,
        "loo_mean_diff_max": round(max(loo), 2) if loo else None,
        "loo_drops": [{"task_id": t, "mean_diff": round(v, 2)} for t, v in zip(shared_tasks, loo)] if loo else None,
        "aggregation_basis": "task_weighted",
    }


def summarize_results(
    link_checks: Dict[str, Any],
    controlled_runs: Dict[str, Any],
    protocol: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute K-table status summary and Y-table empirical statistics."""
    k_summary = []
    for entry in link_checks.get("entries", []):
        if entry.get("synthetic") is True:
            continue
        counts = Counter(rec["state"] for rec in entry["checks"].values())
        executed = sum(
            counts[s]
            for s in ("min_request_ok", "multistep_ok", "target_task_ok", "degraded", "incompatible")
        )
        k_summary.append({
            "harness_config_id": entry["harness_config_id"],
            "harness_version": entry.get("harness_version"),
            "model_id": entry["model_id"],
            "executed_checks": executed,
            "total_checks": len(entry["checks"]),
            "state_counts": dict(sorted(counts.items())),
        })

    real_runs = [r for r in controlled_runs.get("runs", []) if r.get("synthetic") is not True]
    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in real_runs:
        grouped[(r["harness_config_id"], r["model_id"])].append(r)

    y_summary = []
    for (hid, mid), group in sorted(grouped.items()):
        judged = [r for r in group if r["verdict"] != "void"]
        passed = [r for r in judged if r["verdict"] == "pass"]
        failures = Counter(r["failure_class"] for r in judged if r["verdict"] == "fail")
        cost_missing = sum(1 for r in judged if r.get("cost_usd_equiv") is None)
        if cost_missing == 0:
            total_cost = sum(float(r["cost_usd_equiv"]) for r in judged)
            pass_cost = sum(float(r["cost_usd_equiv"]) for r in passed)
        else:
            total_cost = None
            pass_cost = None
        steps = [int(r.get("steps") or 0) for r in judged]
        walls = [float(r.get("wall_seconds") or 0.0) for r in judged]
        tools = [int(r.get("tool_calls") or 0) for r in judged]
        in_unc = [int(r.get("input_uncached") or 0) for r in judged]
        cache_rd = [int(r.get("cached_tokens") or 0) for r in judged]
        tot_in = [u + c for u, c in zip(in_unc, cache_rd)]
        outs = [int(r.get("output_tokens") or 0) for r in judged]
        reas = [int(r.get("reasoning_tokens") or 0) for r in judged]
        hit_rates = [c / (u + c) for u, c in zip(in_unc, cache_rd) if (u + c) > 0]
        y_summary.append({
            "harness_config_id": hid,
            "model_id": mid,
            "aggregation": "run_weighted",
            "total_runs": len(group),
            "judged_runs": len(judged),
            "void_runs": len(group) - len(judged),
            "passed_runs": len(passed),
            "pass_rate": round(len(passed) / len(judged), 4) if judged else None,
            "failure_taxonomy": dict(sorted(failures.items())),
            "cost_missing_runs": cost_missing,
            "mean_cost_per_success_only": round(pass_cost / len(passed), 5) if (passed and pass_cost is not None) else None,
            "total_cost_per_success_incl_fail": round(total_cost / len(passed), 5) if (passed and total_cost is not None) else None,
            "total_cost_usd_equiv": round(total_cost, 5) if total_cost is not None else None,
            "mean_steps": round(statistics.mean(steps), 2) if steps else None,
            "median_steps": statistics.median(steps) if steps else None,
            "mean_tool_calls": round(statistics.mean(tools), 2) if tools else None,
            "median_tool_calls": statistics.median(tools) if tools else None,
            "mean_wall_seconds": round(statistics.mean(walls), 2) if walls else None,
            "median_wall_seconds": round(statistics.median(walls), 2) if walls else None,
            "mean_input_uncached": round(statistics.mean(in_unc), 1) if in_unc else None,
            "mean_cache_read": round(statistics.mean(cache_rd), 1) if cache_rd else None,
            "mean_total_input_tokens": round(statistics.mean(tot_in), 1) if tot_in else None,
            "mean_cache_hit_rate": round(statistics.mean(hit_rates), 4) if hit_rates else None,
            "mean_output_tokens": round(statistics.mean(outs), 1) if outs else None,
            "mean_reasoning_tokens": round(statistics.mean(reas), 1) if reas else None,
            "total_compactions": sum(int(r.get("compactions") or 0) for r in judged),
        })

    # Pairwise paired bootstrap on pass rate & behavioral/resource metrics
    h_ids = [h["harness_config_id"] for h in protocol["harnesses"]]
    paired = []
    for m in protocol["models"]:
        mid = m["model_id"]
        for i, ha in enumerate(h_ids):
            for hb in h_ids[i + 1 :]:
                pb = paired_task_bootstrap(real_runs, ha, hb, mid)
                if pb["shared_tasks"] > 0:
                    pb["behavioral_diffs"] = {
                        "steps": paired_metric_bootstrap(real_runs, ha, hb, mid, lambda r: r.get("steps") or 0),
                        "wall_seconds": paired_metric_bootstrap(real_runs, ha, hb, mid, lambda r: r.get("wall_seconds") or 0.0),
                        "total_input_tokens": paired_metric_bootstrap(
                            real_runs, ha, hb, mid, lambda r: (r.get("input_uncached") or 0) + (r.get("cached_tokens") or 0)
                        ),
                        "input_uncached": paired_metric_bootstrap(real_runs, ha, hb, mid, lambda r: r.get("input_uncached") or 0),
                        "output_tokens": paired_metric_bootstrap(real_runs, ha, hb, mid, lambda r: r.get("output_tokens") or 0),
                    }
                    pb["aggregation_basis"] = "task_weighted"
                    paired.append(pb)

    # Holm families span every comparison in this summary (all models and harness pairs):
    # holm_p_all covers all metrics, holm_p_primary only the primary metric.
    all_cells = [cell for pb in paired for cell in pb["behavioral_diffs"].values()]
    primary_cells = [pb["behavioral_diffs"][PRIMARY_METRIC] for pb in paired]
    for field, cells in (("holm_p_all", all_cells), ("holm_p_primary", primary_cells)):
        for cell, adj in zip(cells, holm_adjust([c.get("exact_sign_flip_p") for c in cells])):
            cell[field] = adj

    return {
        "k_table_summary": k_summary,
        "y_table_summary": y_summary,
        "paired_comparisons": paired,
        "tier_ratios": compute_tier_ratios(real_runs),
        "real_run_count": len(real_runs),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate and analyze Phase 3 K/Y ledgers")
    ap.add_argument("--summary", action="store_true", help="Print JSON summary after validation")
    ap.add_argument("--check", action="store_true", help="Validate ledgers only (exit 1 on issues)")
    args = ap.parse_args()

    issues = validate_ledgers()
    if issues:
        for item in issues:
            print(f"ERROR: {item}", file=sys.stderr)
        return 1
    if args.check and not args.summary:
        print("OK: phase3 protocol and ledgers valid (0 issues)")
        return 0
    summary = summarize_results(
        load_json(LINK_CHECKS_PATH),
        load_json(CONTROLLED_RUNS_PATH),
        load_json(PROTOCOL_PATH),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
