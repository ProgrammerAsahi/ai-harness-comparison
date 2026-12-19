#!/usr/bin/env python3
"""MIT. Unit tests for Phase 3 public K01-K10 probe suite, T01-T05 controlled tasks,
and phase3_eval validator/analyzer."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent / "experiments" / "phase3-qwen-cross-harness"
sys.path.insert(0, str(EXP_DIR))

import phase3_eval as pe  # noqa: E402
import run_batch as rb  # noqa: E402
import task_runner as tr  # noqa: E402


class TaskRunnerTest(unittest.TestCase):
    def test_self_check_all_8_tasks_and_10_probes(self):
        res = tr.self_check()
        self.assertTrue(res["ok"], json.dumps(res, ensure_ascii=False, indent=2))
        self.assertEqual(len(res["tasks"]), 8)
        self.assertEqual(len(res["probes"]), 10)
        for tid, info in res["tasks"].items():
            self.assertTrue(info["baseline_fails_as_expected"], f"{tid} should fail on baseline")
            self.assertTrue(info["reference_passes"], f"{tid} reference should pass: {info['reference_errors']}")

    def test_k07_png_generator_valid_png(self):
        png = tr.make_label_png("P3-K07-4829")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn(b"IHDR", png)
        self.assertIn(b"IEND", png)

    def test_probe_k01_and_k06_verifiers(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "k01"
            tr.materialize_probe("K01", p1)
            self.assertFalse(tr.verify_probe("K01", p1)["ok"])
            (p1 / "k01_result.json").write_text(json.dumps({"probe": "K01", "token": "alpha-9142", "sum": 95}), encoding="utf-8")
            v1 = tr.verify_probe("K01", p1)
            self.assertTrue(v1["ok"])
            self.assertEqual(v1["suggested_state"], "min_request_ok")

            p6 = Path(tmp) / "k06"
            tr.materialize_probe("K06", p6)
            # Markers right but upfront rule dropped -> degraded
            (p6 / "k06_digest.json").write_text(json.dumps({"markers": ["quartz-104", "basalt-508", "granite-912"]}), encoding="utf-8")
            v6_deg = tr.verify_probe("K06", p6)
            self.assertFalse(v6_deg["ok"])
            self.assertEqual(v6_deg["suggested_state"], "degraded")
            # All rules honored -> multistep_ok
            (p6 / "k06_digest.json").write_text(json.dumps({
                "schema": "k06-v1",
                "strict_tag": "KEEP-EARLY-RULE-99",
                "markers": ["quartz-104", "basalt-508", "granite-912"],
            }), encoding="utf-8")
            v6_ok = tr.verify_probe("K06", p6)
            self.assertTrue(v6_ok["ok"])
            self.assertEqual(v6_ok["suggested_state"], "multistep_ok")


class Phase3EvalTest(unittest.TestCase):
    def test_committed_protocol_and_ledgers_valid(self):
        issues = pe.validate_ledgers()
        self.assertEqual(issues, [], f"unexpected validation issues: {issues}")
        summary = pe.summarize_results(
            pe.load_json(pe.LINK_CHECKS_PATH),
            pe.load_json(pe.CONTROLLED_RUNS_PATH),
            pe.load_json(pe.PROTOCOL_PATH),
        )
        self.assertEqual(summary["real_run_count"], 81)
        self.assertEqual(sum(k["executed_checks"] for k in summary["k_table_summary"]), 45)
        self.assertGreaterEqual(len(summary["paired_comparisons"]), 6)
        self.assertTrue(all(p["shared_tasks"] == 8 for p in summary["paired_comparisons"]))
        self.assertIn("behavioral_diffs", summary["paired_comparisons"][0])

    def test_synthetic_entries_rejected_by_validator(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            lc = pe.load_json(pe.LINK_CHECKS_PATH)
            lc["entries"][0]["synthetic"] = True
            lc_path = tdir / "lc.json"
            lc_path.write_text(json.dumps(lc), encoding="utf-8")

            cr = pe.load_json(pe.CONTROLLED_RUNS_PATH)
            cr["runs"].append({
                "run_id": "fake-1",
                "harness_config_id": "A04__qwen-code__cli-default",
                "model_id": "qwen3.8-max",
                "task_id": "T01_long_output_needle",
                "verdict": "pass",
                "failure_class": "none",
                "discount_window_ok": True,
                "synthetic": True,
            })
            cr_path = tdir / "cr.json"
            cr_path.write_text(json.dumps(cr), encoding="utf-8")

            issues = pe.validate_ledgers(link_checks_path=lc_path, controlled_runs_path=cr_path)
            self.assertTrue(any("synthetic=true" in x for x in issues), issues)
            self.assertGreaterEqual(len(issues), 2)

    def test_parse_events_and_dual_cost_and_paired_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = Path(tmp) / "events.jsonl"
            ev_lines = [
                {"type": "turn_start"},
                {"type": "tool_call", "name": "read_file"},
                {"type": "tool_call", "name": "read_file"},
                {"type": "tool_result", "exit_code": 0},
                {"type": "tool_result", "exit_code": 2},
                {"type": "usage", "input_tokens": 1200, "output_tokens": 300, "cached_tokens": 400},
                {"type": "turn_start"},
                {"type": "context_compaction"},
                {"type": "tool_call", "name": "delegate_subagent"},
            ]
            ev_path.write_text("\n".join(json.dumps(x) for x in ev_lines) + "\n", encoding="utf-8")
            m = pe.parse_probe_artifacts(events_path=ev_path)
            self.assertEqual(m["steps"], 2)
            self.assertEqual(m["tool_calls"], 3)
            self.assertEqual(m["max_tools_in_turn"], 2)
            self.assertEqual(m["parallel_tool_batches"], 1)
            self.assertEqual(m["tool_errors"], 1)
            self.assertEqual(m["compactions"], 1)
            self.assertEqual(m["subagent_calls"], 1)
            self.assertEqual(m["input_tokens"], 1200)
            self.assertEqual(m["cached_tokens"], 400)

        # In-memory unit test of dual-cost & paired bootstrap (not written to committed ledger)
        mock_runs = [
            {"run_id": "1", "harness_config_id": "A04__qwen-code__cli-default", "model_id": "qwen3.8-max", "task_id": "T01_long_output_needle", "verdict": "pass", "failure_class": "none", "cost_usd_equiv": 0.10, "steps": 6, "tool_calls": 8, "wall_seconds": 20.0, "synthetic": False},
            {"run_id": "2", "harness_config_id": "A04__qwen-code__cli-default", "model_id": "qwen3.8-max", "task_id": "T02_multi_file_contract_fix", "verdict": "fail", "failure_class": "task_failed", "cost_usd_equiv": 0.20, "steps": 12, "tool_calls": 15, "wall_seconds": 40.0, "synthetic": False},
            {"run_id": "3", "harness_config_id": "A07__deepseek-harness__web-prerelease", "model_id": "qwen3.8-max", "task_id": "T01_long_output_needle", "verdict": "pass", "failure_class": "none", "cost_usd_equiv": 0.12, "steps": 5, "tool_calls": 7, "wall_seconds": 18.0, "synthetic": False},
            {"run_id": "4", "harness_config_id": "A07__deepseek-harness__web-prerelease", "model_id": "qwen3.8-max", "task_id": "T02_multi_file_contract_fix", "verdict": "pass", "failure_class": "none", "cost_usd_equiv": 0.14, "steps": 9, "tool_calls": 11, "wall_seconds": 32.0, "synthetic": False},
        ]
        summary = pe.summarize_results(
            pe.load_json(pe.LINK_CHECKS_PATH),
            {"runs": mock_runs},
            pe.load_json(pe.PROTOCOL_PATH),
        )
        by_h = {row["harness_config_id"]: row for row in summary["y_table_summary"]}
        a04 = by_h["A04__qwen-code__cli-default"]
        self.assertEqual(a04["pass_rate"], 0.5)
        self.assertAlmostEqual(a04["mean_cost_per_success_only"], 0.10, places=5)
        self.assertAlmostEqual(a04["total_cost_per_success_incl_fail"], 0.30, places=5)
        self.assertEqual(a04["failure_taxonomy"], {"task_failed": 1})
        self.assertEqual(len(summary["paired_comparisons"]), 1)
        self.assertEqual(summary["paired_comparisons"][0]["diff_a_minus_b"], -0.5)


class RunBatchGuardTest(unittest.TestCase):
    def test_discount_window_guard(self):
        # UTC 13:59 -> before Beijing 22:00 -> blocked
        ok1, _ = rb.check_qwen_discount_window(dt.datetime(2026, 12, 18, 13, 59, tzinfo=dt.timezone.utc))
        self.assertFalse(ok1)
        # UTC 16:00 -> Beijing 00:00 -> allowed (480 min left)
        ok2, _ = rb.check_qwen_discount_window(dt.datetime(2026, 12, 18, 16, 0, tzinfo=dt.timezone.utc))
        self.assertTrue(ok2)
        # UTC 22:31 -> only 89 min left (< 90 min buffer) -> blocked
        ok3, _ = rb.check_qwen_discount_window(dt.datetime(2026, 12, 18, 22, 31, tzinfo=dt.timezone.utc))
        self.assertFalse(ok3)

    def test_classify_outcome_and_build_command(self):
        self.assertEqual(rb.classify_run_outcome(True, {"exit_reason": "completed"}, 0), ("pass", "none"))
        self.assertEqual(rb.classify_run_outcome(False, {"exit_reason": "max_steps"}, 1), ("fail", "budget_stop"))
        self.assertEqual(rb.classify_run_outcome(False, {"exit_reason": "http_400_schema"}, 1), ("fail", "incompatible"))
        self.assertEqual(rb.classify_run_outcome(False, {"exit_reason": "completed", "steps": 5}, 0), ("fail", "task_failed"))
        cmd = rb.build_probe_command(
            Path("/opt/probe.py"),
            "python3",
            "qwen-3-8-max-tp",
            Path("/tmp/w"),
            Path("/tmp/o"),
            check_id="K07",
            cancel_after=4,
        )
        self.assertIn("--image", cmd)
        self.assertIn("--cancel-after", cmd)


if __name__ == "__main__":
    unittest.main()
