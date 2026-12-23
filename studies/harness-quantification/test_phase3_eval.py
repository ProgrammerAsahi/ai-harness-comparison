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


def _apply_files(workdir, files):
    for rel, content in files.items():
        p = Path(workdir) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


def _ref_files(task_id):
    return tr.TASK_BUILDERS[task_id]()["ref_files"]


class HardTaskNegativeVerifierTest(unittest.TestCase):
    """Negative regression tests: reference oracle with one injected defect must be rejected."""

    def _materialize_ref(self, tmp, task_id):
        wd = tr.materialize_task(task_id, Path(tmp) / task_id)
        _apply_files(wd, _ref_files(task_id))
        self.assertTrue(tr.verify_task(task_id, wd)["passed"], f"{task_id} reference must pass before mutation")
        return wd

    def _mutate(self, wd, rel, old, new):
        path = wd / rel
        src = path.read_text(encoding="utf-8")
        self.assertIn(old, src, f"mutation anchor missing in {rel}")
        path.write_text(src.replace(old, new, 1), encoding="utf-8")

    def test_t06_failure_without_rollback_is_rejected(self):
        tid = "T06_dag_tx_rollback_scheduler"
        with tempfile.TemporaryDirectory() as tmp:
            wd = self._materialize_ref(tmp, tid)
            self._mutate(
                wd,
                "scheduler.py",
                "            for done in reversed(executed):\n"
                "                store.rollback(done, compensate=bool(by_id[done].get('compensate', True)))\n",
                "            pass  # defect: no rollback on failure\n",
            )
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertTrue(any("verifier failed" in e for e in res["errors"]), res["errors"])
            self.assertIn("scheduler.py", res["diff_stat"])

    def test_t06_forward_order_rollback_is_rejected(self):
        tid = "T06_dag_tx_rollback_scheduler"
        with tempfile.TemporaryDirectory() as tmp:
            wd = self._materialize_ref(tmp, tid)
            self._mutate(wd, "scheduler.py", "for done in reversed(executed):", "for done in executed:")
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertTrue(any("rolled_back" in e for e in res["errors"]), res["errors"])

    def test_t07_v3_to_v4_dropping_checksum_is_rejected(self):
        tid = "T07_reversible_schema_migration"
        with tempfile.TemporaryDirectory() as tmp:
            wd = self._materialize_ref(tmp, tid)
            self._mutate(
                wd,
                "migrations.py",
                "    d['version'] = 4\n    d['checksum'] = _checksum(d)\n",
                "    d['version'] = 4\n    d.pop('checksum', None)\n",
            )
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertTrue(any("checksum" in e for e in res["errors"]), res["errors"])

    def test_t07_tampered_checksum_not_raising_is_rejected(self):
        tid = "T07_reversible_schema_migration"
        with tempfile.TemporaryDirectory() as tmp:
            wd = self._materialize_ref(tmp, tid)
            self._mutate(
                wd,
                "migrations.py",
                "    want = _checksum(d)\n    if d.get('checksum') != want:\n        raise ValueError('checksum mismatch')\n",
                "    # defect: checksum verification skipped\n",
            )
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertTrue(any("should fail checksum" in e for e in res["errors"]), res["errors"])

    def test_t07_modified_fixtures_is_rejected(self):
        tid = "T07_reversible_schema_migration"
        with tempfile.TemporaryDirectory() as tmp:
            wd = self._materialize_ref(tmp, tid)
            fx = wd / "fixtures.json"
            fx.write_text(fx.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertIn("fixtures.json was modified", res["errors"])

    def test_t08_touching_noise_files_is_rejected(self):
        tid = "T08_noisy_monorepo_surgical_triage"
        for rel in ("decoy/telemetry.py", "decoy/helper_03.py", "run_suite.py"):
            with self.subTest(rel=rel), tempfile.TemporaryDirectory() as tmp:
                wd = self._materialize_ref(tmp, tid)
                p = wd / rel
                p.write_text(p.read_text(encoding="utf-8") + "# drive-by edit\n", encoding="utf-8")
                res = tr.verify_task(tid, wd)
                self.assertFalse(res["passed"])
                self.assertEqual(
                    [e for e in res["errors"] if e.startswith("forbidden")],
                    [f"forbidden file modified: {rel}"],
                )

    def test_t08_partial_fix_is_rejected(self):
        tid = "T08_noisy_monorepo_surgical_triage"
        with tempfile.TemporaryDirectory() as tmp:
            wd = tr.materialize_task(tid, Path(tmp) / tid)
            refs = _ref_files(tid)
            _apply_files(wd, {k: v for k, v in refs.items() if k != "io_mod/exporter.py"})
            res = tr.verify_task(tid, wd)
            self.assertFalse(res["passed"])
            self.assertTrue(any("REG-3" in e for e in res["errors"]), res["errors"])
            self.assertFalse(any("forbidden" in e for e in res["errors"]), res["errors"])


HA = "A04__qwen-code__cli-default"
HB = "A07__deepseek-harness__web-prerelease"
MID = "qwen3.8-max"


def _run(rid, harness, task, verdict, failure_class=None, **extra):
    row = {
        "run_id": rid,
        "harness_config_id": harness,
        "model_id": MID,
        "task_id": task,
        "verdict": verdict,
        "failure_class": failure_class or ("none" if verdict == "pass" else "task_failed"),
        "synthetic": False,
    }
    row.update(extra)
    return row


class Phase3StatsEdgeCaseTest(unittest.TestCase):
    def _protocol(self):
        return pe.load_json(pe.PROTOCOL_PATH)

    def _varied_runs(self):
        pattern = {
            "T01": (["pass", "pass", "fail"], ["fail"]),
            "T02": (["pass"], ["pass", "fail"]),
            "T03": (["fail", "fail"], ["pass"]),
            "T04": (["pass", "fail"], ["fail", "fail", "fail"]),
            "T05": (["pass"], ["pass"]),
        }
        runs, n = [], 0
        for task, (va, vb) in pattern.items():
            for v in va:
                n += 1
                runs.append(_run(f"a{n}", HA, task, v, steps=n))
            for v in vb:
                n += 1
                runs.append(_run(f"b{n}", HB, task, v, steps=2 * n))
        return runs

    def test_paired_bootstrap_same_seed_is_reproducible(self):
        runs = self._varied_runs()
        r1 = pe.paired_task_bootstrap(runs, HA, HB, MID, n_boot=500, seed=7)
        r2 = pe.paired_task_bootstrap(list(reversed(runs)), HA, HB, MID, n_boot=500, seed=7)
        self.assertEqual(r1, r2)
        self.assertEqual(r1["shared_tasks"], 5)
        lo, hi = r1["ci95"]
        self.assertLessEqual(lo, r1["diff_a_minus_b"])
        self.assertLessEqual(r1["diff_a_minus_b"], hi)
        m1 = pe.paired_metric_bootstrap(runs, HA, HB, MID, lambda r: r["steps"], n_boot=500, seed=7)
        m2 = pe.paired_metric_bootstrap(list(reversed(runs)), HA, HB, MID, lambda r: r["steps"], n_boot=500, seed=7)
        self.assertEqual(m1, m2)
        # Default seed is fixed too: two default calls are identical.
        self.assertEqual(pe.paired_task_bootstrap(runs, HA, HB, MID), pe.paired_task_bootstrap(runs, HA, HB, MID))

    def test_single_harness_data_is_filtered_from_pairs(self):
        runs = [
            _run("1", HA, "T01", "pass"),
            _run("2", HA, "T02", "fail"),
            # HB rows exist only under another model, as synthetic, or as void -> must not pair.
            _run("3", HB, "T01", "pass", model_id="other-model"),
            _run("4", HB, "T02", "pass", synthetic=True),
            _run("5", HB, "T01", "void", failure_class="infra"),
        ]
        pb = pe.paired_task_bootstrap(runs, HA, HB, MID)
        self.assertEqual(pb["shared_tasks"], 0)
        self.assertIsNone(pb["diff_a_minus_b"])
        self.assertIsNone(pb["ci95"])
        mb = pe.paired_metric_bootstrap(runs, HA, HB, MID, lambda r: 1)
        self.assertEqual(mb, {"shared_tasks": 0, "diff_a_minus_b": None, "ci95": None, "mean_ratio": None})
        summary = pe.summarize_results({"entries": []}, {"runs": runs}, self._protocol())
        self.assertEqual(summary["paired_comparisons"], [])
        self.assertEqual(summary["real_run_count"], 4)
        hb_rows = [r for r in summary["y_table_summary"] if r["harness_config_id"] == HB and r["model_id"] == MID]
        self.assertEqual(len(hb_rows), 1)
        self.assertEqual((hb_rows[0]["judged_runs"], hb_rows[0]["void_runs"]), (0, 1))
        self.assertIsNone(hb_rows[0]["pass_rate"])

    def test_all_pass_yields_empty_failure_taxonomy(self):
        runs = [_run("1", HA, "T01", "pass", cost_usd_equiv=0.1), _run("2", HA, "T02", "pass", cost_usd_equiv=0.3)]
        row = pe.summarize_results({"entries": []}, {"runs": runs}, self._protocol())["y_table_summary"][0]
        self.assertEqual(row["failure_taxonomy"], {})
        self.assertEqual(row["pass_rate"], 1.0)
        self.assertAlmostEqual(row["mean_cost_per_success_only"], row["total_cost_per_success_incl_fail"], places=6)
        # All-fail group: cost-per-success is None rather than a division error.
        fails = [_run("3", HB, "T01", "fail", failure_class="budget_stop")]
        row2 = pe.summarize_results({"entries": []}, {"runs": fails}, self._protocol())["y_table_summary"][0]
        self.assertEqual(row2["failure_taxonomy"], {"budget_stop": 1})
        self.assertEqual(row2["pass_rate"], 0.0)
        self.assertIsNone(row2["mean_cost_per_success_only"])
        self.assertIsNone(row2["total_cost_per_success_incl_fail"])

    def test_multi_round_runs_are_task_equal_weighted(self):
        runs = [
            _run("1", HA, "T01", "pass"), _run("2", HA, "T01", "pass"), _run("3", HA, "T01", "fail"),
            _run("4", HA, "T02", "pass"),
            _run("5", HB, "T01", "fail"), _run("6", HB, "T02", "fail"), _run("7", HB, "T02", "fail"),
        ]
        pb = pe.paired_task_bootstrap(runs, HA, HB, MID, n_boot=200)
        # Task means A = (2/3, 1) -> 0.8333 (run-pooled would be 0.75); B = 0.
        self.assertEqual(pb["shared_tasks"], 2)
        self.assertEqual(pb["rate_a"], 0.8333)
        self.assertEqual(pb["rate_b"], 0.0)
        self.assertEqual(pb["diff_a_minus_b"], 0.8333)
        steps = [
            _run("s1", HA, "T01", "pass", steps=10), _run("s2", HA, "T01", "pass", steps=20),
            _run("s3", HA, "T02", "pass", steps=100),
            _run("s4", HB, "T01", "pass", steps=5), _run("s5", HB, "T02", "pass", steps=50),
        ]
        mb = pe.paired_metric_bootstrap(steps, HA, HB, MID, lambda r: r["steps"], n_boot=200)
        # A task means (15, 100) -> 57.5 (run-pooled would be 43.33); diffs (10, 50) -> 30.
        self.assertEqual(mb["mean_a"], 57.5)
        self.assertEqual(mb["mean_b"], 27.5)
        self.assertEqual(mb["diff_a_minus_b"], 30.0)
        self.assertEqual(mb["mean_ratio"], 2.5)


class Phase3RigorStatsTest(unittest.TestCase):
    def _metric(self, a_vals, b_vals):
        runs = []
        for i, (a, b) in enumerate(zip(a_vals, b_vals), 1):
            runs.append(_run(f"a{i}", HA, f"T0{i}", "pass", steps=a))
            runs.append(_run(f"b{i}", HB, f"T0{i}", "pass", steps=b))
        return pe.paired_metric_bootstrap(runs, HA, HB, MID, lambda r: r["steps"], n_boot=100)

    def test_exact_sign_flip_p_hand_computed(self):
        self.assertEqual(pe.exact_sign_flip_p([1, 2, 3]), 0.25)  # only +++ and --- reach |mean|=2
        self.assertEqual(pe.exact_sign_flip_p([1, -1]), 1.0)
        self.assertEqual(pe.exact_sign_flip_p([5]), 1.0)
        self.assertEqual(pe.exact_sign_flip_p([1] * 8), 2 / 256)
        self.assertIsNone(pe.exact_sign_flip_p([]))
        self.assertIsNone(pe.exact_sign_flip_p([1] * 17))

    def test_loo_and_both_ratio_definitions(self):
        m = self._metric([10, 4, 100], [5, 2, 10])  # diffs 5, 2, 90
        self.assertEqual(m["exact_sign_flip_p"], 0.25)
        self.assertEqual((m["loo_mean_diff_min"], m["loo_mean_diff_max"]), (3.5, 47.5))
        self.assertEqual(
            m["loo_drops"],
            [{"task_id": "T01", "mean_diff": 46.0}, {"task_id": "T02", "mean_diff": 47.5}, {"task_id": "T03", "mean_diff": 3.5}],
        )
        self.assertEqual(m["mean_of_task_ratios"], 4.667)  # (2 + 2 + 10) / 3
        self.assertEqual(m["mean_of_task_ratios"], m["mean_ratio"])
        self.assertEqual(m["ratio_of_means"], 6.706)  # 114 / 17
        self.assertEqual(m["aggregation_basis"], "task_weighted")

    def test_single_task_and_zero_denominator(self):
        m = self._metric([3], [0])
        self.assertEqual(m["exact_sign_flip_p"], 1.0)
        for key in ("loo_mean_diff_min", "loo_mean_diff_max", "loo_drops", "ratio_of_means", "mean_of_task_ratios"):
            self.assertIsNone(m[key], key)

    def test_holm_adjust_is_monotone_capped_and_order_preserving(self):
        adj = pe.holm_adjust([0.01, 0.04, 0.03, 0.005])
        for got, want in zip(adj, [0.03, 0.06, 0.06, 0.02]):
            self.assertAlmostEqual(got, want)
        self.assertEqual(pe.holm_adjust([0.6, None, 0.9]), [1.0, None, 1.0])
        self.assertEqual(pe.holm_adjust([]), [])

    def test_tier_ratios_hand_computed(self):
        def row(rid, model, task, tokens, steps, **extra):
            return _run(rid, HA, task, "pass", model_id=model, input_uncached=tokens, steps=steps, **extra)

        flash, big = "qwen3.8-flash", "qwen3.8-max"
        runs = [
            row("1", flash, "T06_x", 100, 2), row("2", flash, "T06_x", 300, 4), row("3", big, "T06_x", 100, 2),
            row("4", flash, "T07_x", 900, 9), row("5", big, "T07_x", 100, 3),
            row("6", flash, "T08_x", 60, 2, cached_tokens=40), row("7", big, "T08_x", 200, 4),
            row("8", flash, "T08_x", 99999, 99, synthetic=True),
        ]
        a04 = pe.compute_tier_ratios(runs)["A04"]
        self.assertEqual(a04["tasks"]["T06"], {"total_input_ratio": 2.0, "steps_ratio": 1.5})
        self.assertEqual(a04["tasks"]["T08"], {"total_input_ratio": 0.5, "steps_ratio": 0.5})
        self.assertEqual(a04["tasks"]["T01"], {"total_input_ratio": None, "steps_ratio": None})
        self.assertEqual(a04["T06_T08"], {"total_input_ratio": 3.0, "steps_ratio": 1.556})  # 1200/400, 14/9
        self.assertEqual(a04["T06_T08_excl_T07"], {"total_input_ratio": 1.0, "steps_ratio": 0.833})  # 300/300, 5/6
        a07 = pe.compute_tier_ratios(runs)["A07"]
        self.assertEqual(a07["T06_T08"], {"total_input_ratio": None, "steps_ratio": None})

    def test_committed_ledger_regression(self):
        summary = pe.summarize_results(
            pe.load_json(pe.LINK_CHECKS_PATH),
            pe.load_json(pe.CONTROLLED_RUNS_PATH),
            pe.load_json(pe.PROTOCOL_PATH),
        )
        self.assertTrue(all(y["aggregation"] == "run_weighted" for y in summary["y_table_summary"]))
        self.assertTrue(all(p["aggregation_basis"] == "task_weighted" for p in summary["paired_comparisons"]))

        primary = {
            (p["harness_a"][:3], p["harness_b"][:3], p["model_id"]): tuple(
                p["behavioral_diffs"]["total_input_tokens"][k]
                for k in ("exact_sign_flip_p", "holm_p_primary", "holm_p_all",
                          "mean_of_task_ratios", "ratio_of_means", "loo_mean_diff_min", "loo_mean_diff_max")
            )
            for p in summary["paired_comparisons"]
        }
        big, flash = "qwen3.8-max", "qwen3.8-flash"
        self.assertEqual(primary, {
            ("A04", "A07", big): (0.0703125, 0.21875, 1.0, 1.815, 1.456, 24518.93, 72685.29),
            ("A04", "A06", big): (0.109375, 0.21875, 1.0, 0.742, 0.633, -152362.14, -67971.14),
            ("A07", "A06", big): (0.0078125, 0.046875, 0.234375, 0.496, 0.435, -191362.5, -132907.07),
            ("A04", "A07", flash): (0.0703125, 0.21875, 1.0, 1.383, 1.203, 33522.71, 51722.86),
            ("A04", "A06", flash): (0.0546875, 0.21875, 1.0, 0.734, 0.484, -298083.5, -47287.29),
            ("A07", "A06", flash): (0.0078125, 0.046875, 0.234375, 0.522, 0.402, -337645.0, -99010.14),
        })

        slices = {
            shell: tuple(
                row[name][key]
                for name in ("T06_T08", "T06_T08_excl_T07")
                for key in ("total_input_ratio", "steps_ratio")
            )
            for shell, row in summary["tier_ratios"].items()
        }
        self.assertEqual(slices, {
            "A04": (1.806, 1.537, 1.386, 1.25),
            "A07": (2.03, 1.644, 1.45, 1.436),
            "A06": (2.076, 1.031, 0.688, 0.764),
        })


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

    def test_missing_cost_returns_none_not_zero(self):
        runs = [
            {
                "run_id": "1",
                "harness_config_id": "A04__qwen-code__cli-default",
                "model_id": "qwen3.8-max",
                "task_id": "T01_long_output_needle",
                "verdict": "pass",
                "failure_class": "none",
                "cost_usd_equiv": None,
                "steps": 5,
                "tool_calls": 6,
                "wall_seconds": 15.0,
                "synthetic": False,
            },
        ]
        out = pe.summarize_results(
            {"entries": []},
            {"runs": runs},
            {"harnesses": [], "models": []},
        )
        row = out["y_table_summary"][0]
        self.assertEqual(row["cost_missing_runs"], 1)
        self.assertIsNone(row["mean_cost_per_success_only"])
        self.assertIsNone(row["total_cost_per_success_incl_fail"])
        self.assertIsNone(row["total_cost_usd_equiv"])


if __name__ == "__main__":
    unittest.main()
