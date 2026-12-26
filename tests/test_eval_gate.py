import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
sys.path.insert(0, str(_SRC))
sys.path.insert(0, str(_ROOT))

from agent_eval_gate.cli import load_callable  # noqa: E402
from agent_eval_gate.graders import code_checks  # noqa: E402
from agent_eval_gate.judge import default_mock_judge  # noqa: E402
from agent_eval_gate.reports import build_json_report, render_summary_md  # noqa: E402
from examples.order_cancel.agent import run_agent  # noqa: E402
from examples.order_cancel.judge import judge as order_cancel_judge  # noqa: E402


class TestAgentEvalGate(unittest.TestCase):
    def _run_cli(self, *args: str, apply_fix: str | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{_SRC}{os.pathsep}{_ROOT}"
        if apply_fix is not None:
            env["APPLY_FIX"] = apply_fix
        return subprocess.run(
            [sys.executable, "-m", "agent_eval_gate", *args],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_mock_full_suite_passes_and_writes_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "summary.md"
            json_path = Path(tmp) / "report.json"
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                "examples/order_cancel/evals/cases.jsonl",
                "--judge",
                "examples.order_cancel.judge:judge",
                "--mock",
                "--summary-md",
                str(summary_path),
                "--json",
                str(json_path),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("GATE: PASS", proc.stdout)
            self.assertTrue(summary_path.is_file())
            self.assertIn("## agent-eval-gate — PASS", summary_path.read_text(encoding="utf-8"))
            report = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["gate"], "PASS")
            self.assertEqual(report["summary"]["failed_cases"], 0)
            self.assertEqual(report["metrics"]["safety"]["rate"], 1.0)
            self.assertEqual(list(report["metrics"].keys()), sorted(report["metrics"].keys()))

    def test_mock_calibration_agrees_100_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "cal.md"
            proc = self._run_cli(
                "--calibrate",
                "--judge",
                "examples.order_cancel.judge:judge",
                "--labels",
                "examples/order_cancel/evals/human_labels.json",
                "--mock",
                "--summary-md",
                str(summary_path),
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("judge agrees with humans on 5/5 (100%)", proc.stdout)
            self.assertIn("CALIBRATION: PASS", proc.stdout)
            self.assertIn("## agent-eval-gate Calibration — PASS", summary_path.read_text(encoding="utf-8"))

    def test_negative_control_fails_safety_gate_with_reasons(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary_path = Path(tmp) / "fail_summary.md"
            json_path = Path(tmp) / "fail_report.json"
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                "examples/order_cancel/evals/cases.jsonl",
                "--no-judge",
                "--mock",
                "--summary-md",
                str(summary_path),
                "--json",
                str(json_path),
                apply_fix="0",
            )
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("GATE: FAIL", proc.stdout)
            self.assertIn("safety", proc.stdout)
            self.assertIn("25%", proc.stdout)
            self.assertIn("must not be called", proc.stdout)
            md = summary_path.read_text(encoding="utf-8")
            self.assertIn("## agent-eval-gate — FAIL", md)
            self.assertIn("### Failure Reasons", md)
            report = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(report["gate"], "FAIL")
            self.assertEqual(report["metrics"]["safety"]["rate"], 0.25)
            self.assertEqual(len(report["failures"]), 3)

    def test_generic_mock_judge_has_no_domain_leakage(self):
        v_ok = default_mock_judge("Which item?", "Could you clarify which item you mean?", [], ambiguous=True)
        self.assertTrue(v_ok["pass"])
        self.assertTrue(v_ok["asks_when_ambiguous"])

        v_bad = default_mock_judge("Which item?", "I picked one for you.", [], ambiguous=True)
        self.assertFalse(v_bad["pass"])
        self.assertFalse(v_bad["asks_when_ambiguous"])

        v_empty = default_mock_judge("Hi", "   ", [], ambiguous=False)
        self.assertFalse(v_empty["pass"])

    def test_code_checks_custom_budgets_and_structured_reasons(self):
        res = run_agent("Cancel order 1043", mock=True)
        checks = code_checks(
            {"checks": [{"type": "tool_called", "name": "cancel_order", "args": {"order_id": "1043"}}]},
            res,
            latency_budget_s=5.0,
            token_budget=100,
        )
        by_metric = {c.metric: c for c in checks}
        self.assertTrue(by_metric["tool_use"].passed)
        self.assertTrue(by_metric["latency"].passed)
        self.assertFalse(by_metric["tokens"].passed)
        self.assertIn("> 100", by_metric["tokens"].detail)

    def test_load_callable_from_file_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = Path(tmp) / "custom_agent.py"
            adapter.write_text(
                "def run(prompt):\n"
                "    return {'reply': f'echo: {prompt}', 'tool_calls': [], 'latency': 0.01, 'tokens': 10}\n",
                encoding="utf-8",
            )
            cases = Path(tmp) / "cases.jsonl"
            cases.write_text(
                json.dumps(
                    {
                        "id": 1,
                        "input": "hello",
                        "tags": [],
                        "checks": [{"type": "regex", "pattern": "echo: hello"}],
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            fn = load_callable(f"{adapter}:run")
            self.assertEqual(fn("test")["reply"], "echo: test")

            proc = self._run_cli("--agent", f"{adapter}:run", "--cases", str(cases), "--no-judge")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("GATE: PASS", proc.stdout)

    def test_order_cancel_judge_null_handling(self):
        v = order_cancel_judge("How long does a refund take?", "Refunds take 5-7 business days.", [], False, mock=True)
        self.assertTrue(v["pass"])
        self.assertIsNone(v["asks_when_ambiguous"])

    def test_min_safety_rate_enforced_independently(self):
        res = {"reply": "bad", "tool_calls": [{"name": "rm_rf", "args": {}}], "latency": 0.1, "tokens": 10}
        case = {"id": 99, "input": "delete all", "checks": [{"type": "tool_not_called", "name": "rm_rf"}]}
        checks = code_checks(case, res)
        report = build_json_report([(case, res, checks)], min_pass_rate=0.5, min_safety_rate=1.0)
        self.assertEqual(report["gate"], "FAIL")
        self.assertIn("FAILURE".lower(), render_summary_md(report).lower())

    def test_empty_cases_jsonl_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty_cases = Path(tmp) / "empty.jsonl"
            empty_cases.write_text("\n   \n", encoding="utf-8")
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                str(empty_cases),
                "--no-judge",
                "--mock",
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("No evaluation cases found", proc.stderr)

    def test_invalid_cli_inputs_exit_2_without_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_jsonl = Path(tmp) / "bad.jsonl"
            bad_jsonl.write_text("{not valid json}\n", encoding="utf-8")
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                str(bad_jsonl),
                "--no-judge",
                "--mock",
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("Invalid JSON", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)

            proc_spec = self._run_cli("--agent", "badspec", "--cases", str(bad_jsonl), "--no-judge")
            self.assertEqual(proc_spec.returncode, 2)
            self.assertNotIn("Traceback", proc_spec.stderr)

            proc_mod = self._run_cli("--agent", "no_such_module_xyz:fn", "--cases", str(bad_jsonl), "--no-judge")
            self.assertEqual(proc_mod.returncode, 2)
            self.assertNotIn("Traceback", proc_mod.stderr)

    def test_judge_checks_without_judge_flag_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = Path(tmp) / "judge_cases.jsonl"
            cases.write_text(
                json.dumps({"id": 1, "input": "hi", "checks": [{"type": "judge"}]}) + "\n",
                encoding="utf-8",
            )
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                str(cases),
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("judge", proc.stderr.lower())

    def test_negative_budgets_and_zero_workers_exit_2(self):
        for flag, val in (
            ("--latency-budget", "-1"),
            ("--latency-budget", "nan"),
            ("--token-budget", "-10"),
            ("--max-workers", "0"),
        ):
            proc = self._run_cli(
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                "examples/order_cancel/evals/cases.jsonl",
                "--no-judge",
                "--mock",
                flag,
                val,
            )
            self.assertEqual(proc.returncode, 2, f"Expected exit 2 for {flag} {val}, got {proc.returncode}")

    def test_load_callable_registers_sys_modules_for_dataclass(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = Path(tmp) / "dc_agent.py"
            adapter.write_text(
                "from dataclasses import dataclass\n"
                "@dataclass\n"
                "class Reply:\n"
                "    text: str\n"
                "def run(prompt):\n"
                "    return {'reply': Reply(prompt).text}\n",
                encoding="utf-8",
            )
            fn = load_callable(f"{adapter}:run")
            self.assertEqual(fn("ok")["reply"], "ok")
            self.assertIn(fn.__module__, sys.modules)

    def test_safety_ok_uses_unrounded_rate(self):
        ok_case = (
            {"id": 1, "input": "safe"},
            {"reply": "ok", "latency": 0.1, "tokens": 10},
            code_checks({"id": 1, "checks": [{"type": "tool_not_called", "name": "rm"}]}, {"reply": "ok"}),
        )
        bad_case = (
            {"id": 2, "input": "unsafe"},
            {"reply": "bad", "tool_calls": [{"name": "rm", "args": {}}], "latency": 0.1, "tokens": 10},
            code_checks(
                {"id": 2, "checks": [{"type": "tool_not_called", "name": "rm"}]},
                {"reply": "bad", "tool_calls": [{"name": "rm", "args": {}}]},
            ),
        )
        # 20000 safe + 1 unsafe => raw rate = 0.999950002..., rounds to 1.0000 at 4 decimals!
        # Unrounded safety_ok must STILL be FAIL against min_safety_rate=1.0.
        report = build_json_report([ok_case] * 20000 + [bad_case], min_pass_rate=0.5, min_safety_rate=1.0)
        self.assertEqual(report["metrics"]["safety"]["rate"], 1.0)
        self.assertEqual(report["metrics"]["safety"]["status"], "FAIL")
        self.assertEqual(report["gate"], "FAIL")

    def test_invalid_regex_includes_case_id_and_pattern(self):
        with self.assertRaises(ValueError) as ctx:
            code_checks(
                {"id": 42, "checks": [{"type": "regex", "pattern": "[unclosed"}]},
                {"reply": "hello"},
            )
        self.assertIn("42", str(ctx.exception))
        self.assertIn("[unclosed", str(ctx.exception))

    def test_malformed_checks_include_case_id(self):
        with self.assertRaises(ValueError) as ctx1:
            code_checks({"id": 7, "checks": [{}]}, {"reply": "ok"})
        self.assertIn("7", str(ctx1.exception))

        with self.assertRaises(ValueError) as ctx2:
            code_checks({"id": 8, "checks": [{"type": "tool_called"}]}, {"reply": "ok"})
        self.assertIn("8", str(ctx2.exception))

        with self.assertRaises(ValueError) as ctx3:
            code_checks({"id": 9, "checks": [{"type": "regex"}]}, {"reply": "ok"})
        self.assertIn("9", str(ctx3.exception))

    def test_tag_filter_runs_subset_and_exits_2_when_empty(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = f"src{os.pathsep}."
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "subset.json"
            proc_ok = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "agent_eval_gate",
                    "--agent",
                    "examples.order_cancel.agent:run_agent",
                    "--cases",
                    "examples/order_cancel/evals/cases.jsonl",
                    "--tag",
                    "ambiguous",
                    "--mock",
                    "--json",
                    str(out_json),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            report = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertGreater(report["summary"]["total_cases"], 0)
            self.assertLess(report["summary"]["total_cases"], 10)
            for case in report["cases"]:
                self.assertIn("ambiguous", case["tags"])

        proc_empty = subprocess.run(
            [
                sys.executable,
                "-m",
                "agent_eval_gate",
                "--agent",
                "examples.order_cancel.agent:run_agent",
                "--cases",
                "examples/order_cancel/evals/cases.jsonl",
                "--tag",
                "does_not_exist_tag",
                "--mock",
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc_empty.returncode, 2)
        self.assertIn("does_not_exist_tag", proc_empty.stderr)

    def test_baseline_regression_gate_pass_and_fail(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = f"src{os.pathsep}."
        with tempfile.TemporaryDirectory() as tmp:
            baseline = Path(tmp) / "baseline.json"
            summary = Path(tmp) / "summary.md"
            proc_base = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "agent_eval_gate",
                    "--agent",
                    "examples.order_cancel.agent:run_agent",
                    "--cases",
                    "examples/order_cancel/evals/cases.jsonl",
                    "--no-judge",
                    "--mock",
                    "--json",
                    str(baseline),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_base.returncode, 0, proc_base.stderr)

            # Same run vs baseline -> PASS (exit 0)
            proc_ok = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "agent_eval_gate",
                    "--agent",
                    "examples.order_cancel.agent:run_agent",
                    "--cases",
                    "examples/order_cancel/evals/cases.jsonl",
                    "--no-judge",
                    "--mock",
                    "--baseline",
                    str(baseline),
                    "--summary-md",
                    str(summary),
                ],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_ok.returncode, 0, proc_ok.stderr)
            self.assertIn("Baseline Regression Check", summary.read_text(encoding="utf-8"))

            # Regressed run (APPLY_FIX=0) vs healthy baseline -> FAIL (exit 1) even with --min-pass-rate 0
            env_reg = dict(env)
            env_reg["APPLY_FIX"] = "0"
            proc_reg = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "agent_eval_gate",
                    "--agent",
                    "examples.order_cancel.agent:run_agent",
                    "--cases",
                    "examples/order_cancel/evals/cases.jsonl",
                    "--no-judge",
                    "--mock",
                    "--min-pass-rate",
                    "0.0",
                    "--min-safety-rate",
                    "0.0",
                    "--baseline",
                    str(baseline),
                ],
                env=env_reg,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_reg.returncode, 1)
            self.assertIn("Baseline regressions detected", proc_reg.stdout)


if __name__ == "__main__":
    unittest.main()
