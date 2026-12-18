#!/usr/bin/env python3
"""MIT. Turnkey batch driver for Phase 3 Direction 2 (K01-K10 probes) and
Direction 3 (T01-T05 controlled cross-harness tasks) using the orchestrator's
controlled `harness_probe.py` wrapper.

Enforces:
- Strict UTC 14:00-24:00 (Beijing 22:00-08:00) qwen-tp 40%-off window guard
  with >= 90 minutes remaining before opening any new live run.
- Isolated temporary workspaces materialized via task_runner.py.
- Deterministic verification & normalized ingestion into results/link-checks.json
  and results/controlled-runs.json (never writes personal paths or synthetic=true).
"""
import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import phase3_eval as pe  # noqa: E402
import task_runner as tr  # noqa: E402

HARNESS_SHORT_MAP = {
    "A04": "A04__qwen-code__cli-default",
    "A07": "A07__deepseek-harness__web-prerelease",
    "A06": "A06__mimo-code__cli-default",
}


def check_qwen_discount_window(
    now_utc: Optional[dt.datetime] = None,
    min_remaining_minutes: int = 90,
) -> Tuple[bool, str]:
    """Return (allowed, reason) for starting a new qwen-tp 40%-off nighttime run."""
    now = now_utc or dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    now_utc_dt = now.astimezone(dt.timezone.utc)
    hour = now_utc_dt.hour
    minute = now_utc_dt.minute
    minutes_since_midnight = hour * 60 + minute
    start_m = 14 * 60  # UTC 14:00 = Beijing 22:00
    end_m = 24 * 60    # UTC 24:00 = Beijing 08:00
    if minutes_since_midnight < start_m:
        return False, f"UTC {now_utc_dt:%H:%M} is before discount window 14:00-24:00 UTC"
    remaining = end_m - minutes_since_midnight
    if remaining < min_remaining_minutes:
        return False, f"UTC {now_utc_dt:%H:%M} has only {remaining} min left (< {min_remaining_minutes} min buffer)"
    return True, f"UTC {now_utc_dt:%H:%M} ok ({remaining} min left in 14:00-24:00 UTC window)"


def build_probe_command(
    probe_script: Path,
    orch_python: str,
    config_id: str,
    workdir: Path,
    out_dir: Path,
    *,
    check_id: Optional[str] = None,
    max_steps: int = 20,
    max_seconds: int = 600,
    max_api_equiv_usd: Optional[float] = None,
    cancel_after: Optional[int] = None,
    use_systemd_uv: bool = False,
    use_systemd_python: bool = False,
    orch_dir: Optional[Path] = None,
) -> List[str]:
    if use_systemd_python:
        cmd = [
            "systemd-run", "--user", "--wait", "--collect", "--pipe", "-p", "Delegate=yes", "--",
            orch_python, str(probe_script),
        ]
    elif use_systemd_uv:
        base_dir = orch_dir or probe_script.resolve().parents[1]
        cmd = [
            "systemd-run", "--user", "--wait", "--collect", "--pipe", "-p", "Delegate=yes", "--",
            "uv", "run", "--directory", str(base_dir), "python", str(probe_script),
        ]
    else:
        cmd = [orch_python, str(probe_script)]
    cmd.extend([
        "--config", config_id,
        "--workdir", str(workdir),
        "--prompt-file", str(workdir / "PROMPT.md"),
        "--max-steps", str(max_steps),
        "--max-seconds", str(max_seconds),
        "--out-dir", str(out_dir),
    ])
    if max_api_equiv_usd is not None:
        cmd.extend(["--max-api-equiv-usd", f"{max_api_equiv_usd:.2f}"])
    if check_id == "K07":
        cmd.extend(["--image", str(workdir / "label_k07.png")])
    if cancel_after is not None:
        cmd.extend(["--cancel-after", str(cancel_after)])
    return cmd


def is_admission_busy(returncode: int, stderr: str) -> bool:
    return returncode == 2 and any(k in stderr for k in ("拒绝：并发", "per_project", "pz-admit", "并发"))


def classify_run_outcome(
    passed: bool,
    metrics: Dict[str, Any],
    returncode: int,
) -> Tuple[str, str]:
    """Map verifier result + probe summary exit_reason into (verdict, failure_class)."""
    if passed:
        return "pass", "none"
    reason = (str(metrics.get("exit_reason") or "") + " " + str(metrics.get("reason_detail") or "")).lower()
    if any(k in reason for k in ("budget", "max_steps", "max_tokens", "timeout", "time_limit", "max_seconds", "limit_exceeded")):
        return "fail", "budget_stop"
    if any(k in reason for k in ("cancel", "interrupt", "sigint", "sigterm")):
        return "fail", "interrupted"
    if any(k in reason for k in ("incompat", "schema", "protocol", "400", "unsupported")):
        return "fail", "incompatible"
    if any(k in reason for k in ("infra", "429", "502", "503", "network", "sandbox", "auth")):
        return "fail", "infra_error"
    if returncode != 0 and metrics.get("steps", 0) == 0:
        return "fail", "infra_error"
    return "fail", "task_failed"


def update_link_check_ledger(
    harness_config_id: str,
    model_id: str,
    check_id: str,
    state: str,
    evidence: str,
    run_ref: str,
    harness_version: Optional[str] = None,
    adapter_config: Optional[str] = None,
    ledger_path: Path = pe.LINK_CHECKS_PATH,
) -> None:
    lc = pe.load_json(ledger_path)
    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for entry in lc["entries"]:
        if entry["harness_config_id"] == harness_config_id and entry["model_id"] == model_id:
            if harness_version:
                entry["harness_version"] = harness_version
            if adapter_config:
                entry["adapter_config"] = adapter_config
            entry["checked_at"] = now_iso
            entry["checks"][check_id] = {
                "state": state,
                "evidence": evidence,
                "run_ref": run_ref,
            }
            ledger_path.write_text(json.dumps(lc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return
    raise KeyError(f"Entry not found in link-checks.json for ({harness_config_id}, {model_id})")


def append_controlled_run(
    record: Dict[str, Any],
    ledger_path: Path = pe.CONTROLLED_RUNS_PATH,
) -> None:
    cr = pe.load_json(ledger_path)
    existing = {r["run_id"]: idx for idx, r in enumerate(cr["runs"])}
    if record["run_id"] in existing:
        cr["runs"][existing[record["run_id"]]] = record
    else:
        cr["runs"].append(record)
    ledger_path.write_text(json.dumps(cr, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Phase 3 probes or controlled tasks via harness_probe.py")
    ap.add_argument("--mode", choices=("probes", "tasks"), required=True)
    ap.add_argument("--harness", choices=sorted(HARNESS_SHORT_MAP), required=True)
    ap.add_argument("--config", required=True, help="Orchestrator config ID, e.g. qwen-3-8-max-tp")
    ap.add_argument("--model", choices=("qwen3.8-max", "qwen3.8-flash"), required=True)
    ap.add_argument("--harness-version", default=None)
    ap.add_argument("--probe-script", type=Path, required=True)
    ap.add_argument("--orch-python", default=sys.executable)
    ap.add_argument("--systemd-uv", action="store_true", help="Wrap probe via systemd-run --user --wait --collect --pipe -p Delegate=yes -- uv run")
    ap.add_argument("--systemd-python", action="store_true", help="Wrap probe via systemd-run --user --wait --collect --pipe -p Delegate=yes -- <orch-python>")
    ap.add_argument("--max-api-equiv-usd", type=float, default=None)
    ap.add_argument("--ids", nargs="*", default=None, help="Subset of K01..K10 or T01..T05 IDs")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--start-repeat", type=int, default=1)
    ap.add_argument("--out-root", type=Path, default=Path("/tmp/phase3-runs"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    allowed, msg = check_qwen_discount_window()
    if not allowed and not args.dry_run:
        print(f"BLOCKED (discount window): {msg}", file=sys.stderr)
        return 2
    print(f"Window check: {msg}")

    h_config_id = HARNESS_SHORT_MAP[args.harness]
    protocol = pe.load_json(pe.PROTOCOL_PATH)
    task_caps = {t["task_id"]: t["caps"] for t in protocol["controlled_tasks"]}

    if args.mode == "probes":
        ids = args.ids or sorted(tr.PROBE_SPECS)
        for cid in ids:
            run_tag = f"{args.harness}-{args.model}-{cid}"
            wdir = args.out_root / run_tag / "work"
            odir = args.out_root / run_tag / "out"
            max_steps = 3 if cid == "K10" else 15
            max_secs = 240 if cid != "K06" else 420
            cancel_after = 6 if cid == "K04" else None
            cmd = build_probe_command(
                args.probe_script,
                args.orch_python,
                args.config,
                wdir,
                odir,
                check_id=cid,
                max_steps=max_steps,
                max_seconds=max_secs,
                max_api_equiv_usd=args.max_api_equiv_usd or 0.8,
                cancel_after=cancel_after,
                use_systemd_uv=args.systemd_uv,
                use_systemd_python=args.systemd_python,
            )
            if args.dry_run:
                print("DRY-RUN:", " ".join(cmd))
                continue
            tr.materialize_probe(cid, wdir)
            odir.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(cmd, capture_output=True, text=True)
            if is_admission_busy(proc.returncode, proc.stderr):
                print(f"[{cid}] ADMIT_BUSY (not recorded as incompatible): {proc.stderr.strip()}", file=sys.stderr)
                return 3
            summary_path = odir / "summary.json"
            if proc.returncode == 2 and not summary_path.exists():
                print(f"[{cid}] PROBE_PREFLIGHT_ERROR (not recorded as incompatible): {proc.stderr.strip()}", file=sys.stderr)
                return 4
            events_path = odir / "events.jsonl"
            metrics = pe.parse_probe_artifacts(events_path=events_path, summary_path=summary_path)
            verify_dir = (odir / "workspace-after") if (odir / "workspace-after").is_dir() else wdir
            ver = tr.verify_probe(cid, verify_dir, summary_path=summary_path, metrics=metrics)
            h_ver = args.harness_version or metrics.get("harness_version")
            evidence = (
                f"rc={proc.returncode}; status={metrics['exit_reason']}; steps={metrics['steps']}; "
                f"tools={metrics['tool_calls']}; max_parallel={metrics['max_tools_in_turn']}; "
                f"errors={metrics['tool_errors']}; compactions={metrics['compactions']}; "
                f"in_uncached={metrics['input_uncached']}; cache_read={metrics['cached_tokens']}; "
                f"out={metrics['output_tokens']}; reasoning={metrics['reasoning_tokens']}; "
                f"wall={metrics['wall_seconds']}s; notes={'; '.join(ver['notes']) or 'ok'}"
            )
            update_link_check_ledger(
                harness_config_id=h_config_id,
                model_id=args.model,
                check_id=cid,
                state=ver["suggested_state"],
                evidence=evidence,
                run_ref=f"phase3:{run_tag}",
                harness_version=h_ver,
                adapter_config=f"orch:{args.config}",
            )
            print(f"[{cid}] {ver['suggested_state']} | {evidence}")
    else:
        ids = args.ids or sorted(tr.TASK_BUILDERS)
        for tid in ids:
            caps = task_caps[tid]
            for rep in range(args.start_repeat, args.start_repeat + args.repeats):
                run_id = f"{args.harness}-{args.model}-{tid}-r{rep}"
                wdir = args.out_root / run_id / "work"
                odir = args.out_root / run_id / "out"
                cmd = build_probe_command(
                    args.probe_script,
                    args.orch_python,
                    args.config,
                    wdir,
                    odir,
                    max_steps=int(caps["steps"]),
                    max_seconds=int(caps["minutes"]) * 60,
                    max_api_equiv_usd=args.max_api_equiv_usd or float(caps["api_usd_equiv"]),
                    use_systemd_uv=args.systemd_uv,
                    use_systemd_python=args.systemd_python,
                )
                if args.dry_run:
                    print("DRY-RUN:", " ".join(cmd))
                    continue
                ok_win, win_msg = check_qwen_discount_window()
                if not ok_win:
                    print(f"STOPPING before {run_id}: {win_msg}", file=sys.stderr)
                    return 2
                tr.materialize_task(tid, wdir)
                odir.mkdir(parents=True, exist_ok=True)
                proc = subprocess.run(cmd, capture_output=True, text=True)
                if is_admission_busy(proc.returncode, proc.stderr):
                    print(f"[{run_id}] ADMIT_BUSY (stopping batch cleanly): {proc.stderr.strip()}", file=sys.stderr)
                    return 3
                summary_path = odir / "summary.json"
                if proc.returncode == 2 and not summary_path.exists():
                    print(f"[{run_id}] PROBE_PREFLIGHT_ERROR (stopping batch cleanly): {proc.stderr.strip()}", file=sys.stderr)
                    return 4
                events_path = odir / "events.jsonl"
                metrics = pe.parse_probe_artifacts(events_path=events_path, summary_path=summary_path)
                verify_dir = (odir / "workspace-after") if (odir / "workspace-after").is_dir() else wdir
                ver = tr.verify_task(tid, verify_dir)
                verdict, fclass = classify_run_outcome(ver["passed"], metrics, proc.returncode)
                cost_usd = float(metrics.get("api_equiv_usd") or 0.0)
                if cost_usd == 0.0 and summary_path.exists():
                    s_obj = pe.load_json(summary_path)
                    u_obj = s_obj.get("usage_total") if isinstance(s_obj.get("usage_total"), dict) else {}
                    cost_usd = float(u_obj.get("api_equiv_usd") or s_obj.get("cost_usd_equiv") or s_obj.get("api_usd") or 0.0)
                record = {
                    "run_id": run_id,
                    "harness_config_id": h_config_id,
                    "harness_version": args.harness_version or metrics.get("harness_version") or "unknown",
                    "model_id": args.model,
                    "model_reported": metrics.get("model_reported"),
                    "adapter_config": f"orch:{args.config}",
                    "task_id": tid,
                    "repeat_idx": rep,
                    "verdict": verdict,
                    "failure_class": fclass,
                    "steps": metrics["steps"],
                    "tool_calls": metrics["tool_calls"],
                    "parallel_tool_batches": metrics["parallel_tool_batches"],
                    "max_tools_in_turn": metrics["max_tools_in_turn"],
                    "tool_errors": metrics["tool_errors"],
                    "compactions": metrics["compactions"],
                    "retries": metrics["retries"],
                    "input_tokens": metrics["input_tokens"],
                    "input_uncached": metrics["input_uncached"],
                    "output_tokens": metrics["output_tokens"],
                    "reasoning_tokens": metrics["reasoning_tokens"],
                    "cached_tokens": metrics["cached_tokens"],
                    "wall_seconds": metrics["wall_seconds"],
                    "cost_usd_equiv": cost_usd,
                    "exit_reason": metrics["exit_reason"],
                    "verifier_errors": ver["errors"][:3],
                    "discount_window_ok": True,
                    "checked_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "synthetic": False,
                }
                append_controlled_run(record)
                print(f"[{run_id}] {verdict} ({fclass}) | steps={metrics['steps']} wall={metrics['wall_seconds']}s cost=${cost_usd:.4f}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
