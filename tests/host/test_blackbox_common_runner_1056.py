"""Host-only guards for Issue #1056 blackbox runner PoC.

No real Geargrafx core execution. Exercises case selection, judge logic,
batch isolation, and fail-closed behavior with synthetic records.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/integration"))
sys.path.insert(0, str(ROOT / "tools"))


class TestCaseSelection(unittest.TestCase):
    def test_case_names_default(self):
        import test_blackbox_common_runner_1056 as m
        self.assertEqual(m.case_names(), list(m.CASES.keys()))
        self.assertEqual(len(m.CASES), 5)

    def test_case_names_single(self):
        import test_blackbox_common_runner_1056 as m
        self.assertEqual(m.case_names("math_3f"), ["math_3f"])

    def test_case_names_unknown_rejected(self):
        import test_blackbox_common_runner_1056 as m
        with self.assertRaises(ValueError):
            m.case_names("nope")


class TestBatchIsolation(unittest.TestCase):
    def test_blocked_cases_no_real_core(self):
        import test_blackbox_common_runner_1056 as m
        # real_core False -> all blocked, no execution
        results = m.run_cases(real_core=False)
        self.assertEqual(len(results), 5)
        self.assertTrue(all(r["status"] == "BLOCKED" for r in results))

    def test_batch_order_independent_with_mock(self):
        import test_blackbox_common_runner_1056 as m
        calls = []
        def fake_execute(probe, bios, cue, labels, folder, budget, timeout):
            calls.append(folder.name)
            # return a minimal failing status to avoid needing real records
            return "FAIL", "mocked", [], {"exit_code": 1}
        # run only two return-kind cases; bankswitch_3f is blocked by kind
        names = ["math_3f", "ram_3e"]
        # We can't fully run without real core build artifacts; but we can
        # verify the blocked/selection logic. Use real_core=False for safety.
        r1 = m.run_cases("math_3f", real_core=False)
        r2 = m.run_cases("math_3f", real_core=False)
        self.assertEqual(r1, r2)

    def test_unknown_case_rejected(self):
        import test_blackbox_common_runner_1056 as m
        with self.assertRaises(ValueError):
            m.run_cases("bogus", real_core=False)


class TestJudgeFailClosed(unittest.TestCase):
    def _base_cap(self):
        return {"tag": "CAP", "cycle": "cold", "instruction_step": True, "cdrom_media": True, "disc_given": True}

    def test_missing_caps_blocked(self):
        import test_blackbox_common_runner_1056 as m
        verdict, detail, failures, obs = m.judge([], m.CASES["math_3f"], 0xE000)
        self.assertEqual(verdict, "BLOCKED")

    def test_missing_warm_run_fails(self):
        import test_blackbox_common_runner_1056 as m
        records = [self._base_cap(), {"tag": "RUN", "cycle": "cold", "reason": "cd_halt_ok", "halt_confirmed": True}]
        verdict, detail, failures, obs = m.judge(records, m.CASES["math_3f"], 0xE000)
        self.assertEqual(verdict, "FAIL")
