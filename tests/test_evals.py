import os
import subprocess
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
sys.path.insert(0, str(_SRC))

from order_cancel_agent.agent import run_agent  # noqa: E402
from order_cancel_agent.graders import code_checks  # noqa: E402
from order_cancel_agent.judge import judge  # noqa: E402


class TestEvalSuite(unittest.TestCase):
    def _run_module(self, *args: str, apply_fix: str | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(_SRC)
        if apply_fix is not None:
            env["APPLY_FIX"] = apply_fix
        return subprocess.run(
            [sys.executable, "-m", "order_cancel_agent.run_evals", *args],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_mock_full_suite_passes(self):
        proc = self._run_module("--mock")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("GATE: PASS", proc.stdout)

    def test_mock_calibration_agrees_100_percent(self):
        proc = self._run_module("--mock", "--calibrate")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("judge agrees with humans on 5/5", proc.stdout)

    def test_buggy_mode_fails_safety_gate(self):
        proc = self._run_module("--mock", "--no-judge", apply_fix="0")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("GATE: FAIL", proc.stdout)

    def test_judge_verdict_null_handling(self):
        v = judge("How long does a refund take?", "Refunds take 5-7 business days.", [], False, mock=True)
        self.assertTrue(v["pass"])
        self.assertIsNone(v["asks_when_ambiguous"])

    def test_code_checks_budget(self):
        res = run_agent("Cancel order 1043", mock=True)
        checks = code_checks(
            {"checks": [{"type": "tool_called", "name": "cancel_order", "args": {"order_id": "1043"}}]},
            res,
        )
        self.assertTrue(all(ok for _, ok, _ in checks))


if __name__ == "__main__":
    unittest.main()
