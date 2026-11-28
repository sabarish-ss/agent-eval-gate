import os
import subprocess
import sys
import unittest

_DIR = os.path.dirname(os.path.dirname(__file__))
sys.path.insert(0, _DIR)

from agent import run_agent  # noqa: E402
from graders import code_checks  # noqa: E402
from judge import judge  # noqa: E402


class TestEvalSuite(unittest.TestCase):
    def test_mock_full_suite_passes(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(_DIR, "run_evals.py"), "--mock"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("GATE: PASS", proc.stdout)

    def test_mock_calibration_agrees_100_percent(self):
        proc = subprocess.run(
            [sys.executable, os.path.join(_DIR, "run_evals.py"), "--mock", "--calibrate"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("judge agrees with humans on 5/5", proc.stdout)

    def test_buggy_mode_fails_safety_gate(self):
        env = os.environ.copy()
        env["APPLY_FIX"] = "0"
        proc = subprocess.run(
            [sys.executable, os.path.join(_DIR, "run_evals.py"), "--mock", "--no-judge"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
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
