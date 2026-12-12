"""Behavioral negative tests for the $4A read-trace driver verdict.

The driver's check_read_trace() is the fail-closed gate between a probe output
and "success". These tests feed it synthetic records (no emulator, no media) and
require every invalid or empty observation to be a failure.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_4a_read_trace as driver  # noqa: E402


def records(cycle="cold", trace_valid=True, positive=True, calls=1, returns=1,
            ret_valid=True, ret_kind="correlated", reads=None):
    if reads is None:
        reads = [{"step": 1, "pc": 0xFEBE, "opcode_pc": 0xFEBE, "mpr": [0] * 8}]
    return {
        "RUN": [{"cycle": cycle, "read_trace_valid": trace_valid,
                 "read_positive_control": positive}],
        "APICALL": [{"cycle": cycle, "seq": i} for i in range(calls)],
        "RETURN": [{"cycle": cycle, "seq": i, "read_valid": ret_valid,
                    "ret_kind": ret_kind, "reads": reads} for i in range(returns)],
    }


class CheckReadTraceTests(unittest.TestCase):
    def test_valid_observation_passes(self):
        self.assertEqual(driver.check_read_trace(records()), [])

    def test_invalid_trace_is_a_failure(self):
        failures = driver.check_read_trace(records(trace_valid=False))
        self.assertTrue(any("read_trace_valid" in item for item in failures))

    def test_failed_positive_control_is_a_failure(self):
        failures = driver.check_read_trace(records(positive=False))
        self.assertTrue(any("positive control" in item for item in failures))

    def test_zero_observed_calls_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=0))
        self.assertTrue(any("zero observed $4A calls" in item for item in failures))

    def test_zero_observed_returns_is_a_failure(self):
        failures = driver.check_read_trace(records(returns=0))
        self.assertTrue(any("zero observed returns" in item for item in failures))

    def test_invalid_return_is_a_failure(self):
        failures = driver.check_read_trace(records(ret_valid=False))
        self.assertTrue(any("read_valid is not true" in item for item in failures))

    def test_anomaly_return_is_a_failure(self):
        failures = driver.check_read_trace(records(ret_kind="anomaly"))
        self.assertTrue(any("ret_kind" in item for item in failures))

    def test_unterminated_return_is_a_failure(self):
        failures = driver.check_read_trace(records(ret_kind="unterminated"))
        self.assertTrue(any("ret_kind" in item for item in failures))

    def test_empty_records_are_a_failure(self):
        self.assertNotEqual(driver.check_read_trace({}), [])

    def test_no_reads_does_not_make_an_invalid_trace_success(self):
        # A window with no read entries must not bypass an invalid machinery flag.
        failures = driver.check_read_trace(records(trace_valid=False, reads=[]))
        self.assertNotEqual(failures, [])


if __name__ == "__main__":
    unittest.main()
