"""Behavioral negative tests for the $4A read-trace driver verdict.

The driver's check_read_trace() is the fail-closed gate between a probe output
and "success". These tests feed it synthetic records (no emulator, no media) and
require every invalid, incomplete or ill-correlated observation to be a failure.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_4a_read_trace as driver  # noqa: E402


def records(cycles=("cold", "warm"), trace_valid=True, positive=True, calls=1, returns=1,
            ret_valid=True, ret_kind="correlated", reads=None, watch_slot=74,
            call_seqs=None, return_seqs=None, **run_fields):
    """Synthetic probe output; every field is overridable for one negative case.

    call_seqs/return_seqs override the per-cycle seq lists (default 0..calls-1
    and 0..returns-1), so a mismatch or a missing record is expressible without
    changing the rest of the shape.
    """
    if reads is None:
        reads = [{"step": 1, "pc": 0xFEBE, "opcode_pc": 0xFEBE, "mpr": [0] * 8}]
    runs = []
    apicalls = []
    returns_rec = []
    for cycle in cycles:
        run = {"cycle": cycle, "read_trace_valid": trace_valid,
               "read_positive_control": positive, "watch_slot": watch_slot,
               "watch_dropped": 0, "watch_unmatched": 0, "watch_anomaly": 0,
               "watch_resync": 0, "apicall_dropped": 0}
        run.update(run_fields)
        runs.append(run)
        for seq in (call_seqs if call_seqs is not None else range(calls)):
            apicalls.append({"cycle": cycle, "seq": seq})
        for seq in (return_seqs if return_seqs is not None else range(returns)):
            returns_rec.append({"cycle": cycle, "seq": seq, "read_valid": ret_valid,
                                "ret_kind": ret_kind, "reads": reads})
    return {"RUN": runs, "APICALL": apicalls, "RETURN": returns_rec}


class CheckReadTraceTests(unittest.TestCase):
    def test_valid_observation_passes(self):
        self.assertEqual(driver.check_read_trace(records()), [])

    def test_missing_cycle_is_a_failure(self):
        failures = driver.check_read_trace(records(cycles=("cold",)))
        self.assertTrue(any("missing warm cycle" in item for item in failures))

    def test_wrong_watch_slot_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_slot=73))
        self.assertTrue(any("watch_slot is not 74" in item for item in failures))

    def test_seq_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(call_seqs=[0], return_seqs=[1]))
        self.assertTrue(any("RETURN seq=1 has no APICALL" in item for item in failures))
        self.assertTrue(any("APICALL seq=0 has no RETURN" in item for item in failures))

    def test_missing_return_record_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=2, returns=1))
        self.assertTrue(any("APICALL seq=1 has no RETURN" in item for item in failures))

    def test_missing_apicall_record_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=1, returns=2))
        self.assertTrue(any("RETURN seq=1 has no APICALL" in item for item in failures))

    def test_duplicate_seq_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=2, returns=2,
                                                   call_seqs=[0, 0], return_seqs=[0, 0]))
        self.assertTrue(any("duplicate APICALL seq=0" in item for item in failures))
        self.assertTrue(any("duplicate RETURN seq=0" in item for item in failures))

    def test_dropped_watch_record_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_dropped=1))
        self.assertTrue(any("watch_dropped=1" in item for item in failures))

    def test_unmatched_watch_record_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_unmatched=1))
        self.assertTrue(any("watch_unmatched=1" in item for item in failures))

    def test_anomaly_watch_record_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_anomaly=1))
        self.assertTrue(any("watch_anomaly=1" in item for item in failures))

    def test_resync_watch_record_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_resync=1))
        self.assertTrue(any("watch_resync=1" in item for item in failures))

    def test_dropped_apicall_is_a_failure(self):
        failures = driver.check_read_trace(records(apicall_dropped=1))
        self.assertTrue(any("apicall_dropped=1" in item for item in failures))

    def test_invalid_trace_is_a_failure(self):
        failures = driver.check_read_trace(records(trace_valid=False))
        self.assertTrue(any("read_trace_valid" in item for item in failures))

    def test_failed_positive_control_is_a_failure(self):
        failures = driver.check_read_trace(records(positive=False))
        self.assertTrue(any("positive control" in item for item in failures))

    def test_zero_observed_calls_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=0, returns=0))
        self.assertTrue(any("zero observed $4A calls" in item for item in failures))

    def test_zero_observed_returns_is_a_failure(self):
        failures = driver.check_read_trace(records(calls=0, returns=0))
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
