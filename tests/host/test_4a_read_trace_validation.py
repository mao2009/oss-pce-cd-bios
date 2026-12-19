"""Behavioral negative tests for the $4A read-trace driver verdict.

The driver's check_read_trace() is the fail-closed gate between a probe output
and "success". These tests feed it synthetic records (no emulator, no media) and
require every invalid, incomplete or ill-correlated observation to be a failure.
They are host-model tests of the checker, not a genuine read-trace measurement.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_4a_read_trace as driver  # noqa: E402

MISSING = object()

# Literal probe-shaped records. Field names, value encodings and the armed-range
# text are copied from what the C++ probe prints ("region:lo-hi" joined by ","
# inside ONE array element, integer counters, boolean JSON flags) -- NOT from
# driver.READ_REGION_RANGES, so a wrong driver constant cannot make this fixture
# agree with itself. In all-regions mode the probe arms WRAM, CD-ROM RAM and
# backup RAM; the stack page is a subset of WRAM and is armed only by the
# stack selector, never in addition.
PRODUCER_ARMED_ALL = "wram:0000-1fff,cdram:0000-ffff,bram:0000-07ff"


def producer_run(cycle, **overrides):
    """One RUN record exactly as the probe prints it (all fields, valid values)."""
    run = {
        "name": "budget", "cycle": cycle, "step": 80000000, "pc": 0xE1A5,
        "a": 104, "x": 131, "y": 0, "p": 0, "sp": 250,
        "mpr": [255, 248, 128, 129, 130, 131, 132, 0],
        "scsi_phase": 1, "scsi_signals": 0, "load_sector": 3, "load_count": 1,
        "cd_irq_active": 0, "cd_irq_enabled": 0,
        "reason": "budget", "halt_confirmed": False, "halted_after_step": -1,
        "halt_confirmation_steps": 0, "halt_confirmation_required": 64,
        "apicall_truncated": False, "apicall_dropped": 0, "apicall_total": 1,
        "apicall_recorded": 1, "apicall_capacity": 64,
        "apicall_table_total": 1, "apicall_nontable_total": 0,
        "apicall_filtered": 0, "watch_slot": 74, "watch_dropped": 0,
        "watch_unmatched": 0, "watch_matched": 1, "watch_anomaly": 0,
        "watch_resync": 0, "apicall_coverage_scope": "watched-slot",
        "apicall_valid_start": -1, "apicall_valid_end": -1,
        "apicall_coverage": "filtered",
        "detector_valid_over_full_range": True, "table_complete": True,
        "read_trace_valid": True, "read_region": "all",
        "read_armed": [PRODUCER_ARMED_ALL],
        "read_positive_control": True, "read_positive_control_done": True,
        "read_positive_control_steps": 8000000, "read_hit_instructions": 1,
        "read_dropped": 0, "read_capacity": 4096, "read_calls": 1,
        "read_calls_with_reads": 1, "read_calls_without_reads": 0,
        "read_calls_unterminated": 0, "read_nested": False,
        "read_arm_failed": False, "read_disarm_failed": False,
        "read_overflow": False, "read_attr_failed": False,
        "apicall_table_hist": [0],
    }
    run.update(overrides)
    return run


def producer_apicall(cycle, **overrides):
    call = {
        "cycle": cycle, "step": 4200, "seq": 0, "record_index": 0,
        "capacity": 64, "caller_pc": 0x301D, "entry_pc": 0xE0DE,
        "in_table": True, "slot": 74, "sp_before": 250, "sp_after": 248,
        "sp_delta": 2, "caller_a": 0, "caller_x": 0, "caller_y": 0,
        "caller_p": 0, "stack_check": "MATCH", "return_matches_caller": True,
        "idr": 0, "irr": 0, "mpr": [255, 248, 128, 129, 130, 131, 132, 0],
    }
    call.update(overrides)
    return call


def producer_return(cycle, **overrides):
    ret = {
        "cycle": cycle, "step": 4210, "seq": 0, "ret_pc": 0x3020,
        "ret_delta": 1, "ret_kind": "correlated", "a": 104, "x": 131,
        "y": 0, "p": 0, "sp": 250,
        "mpr": [255, 248, 128, 129, 130, 131, 132, 0],
        "reads": [{"step": 4209, "pc": 0xFEBE, "opcode_pc": 0xFEBE,
                   "mpr": [255, 248, 128, 129, 130, 131, 132, 0]}],
        "read_valid": True, "read_positive_control": True, "read_nested": False,
        "read_armed": [PRODUCER_ARMED_ALL], "read_hit_instructions": 1,
        "read_recorded": 1, "read_dropped": 0,
    }
    ret.update(overrides)
    return ret


def producer_output(**overrides):
    """A complete, valid probe output in the real output shape (host model only)."""
    output = {
        "CAP": [{"instruction_step": True, "bios_loaded": True,
                 "caller_scope": "wram_payload", "loader": "LoadBiosFromBuffer(syscard)+LoadMedia(cue)",
                 "cdrom_hardware": True, "cdrom_media": True, "disc_given": True,
                 "drive_ready": True, "detector_valid_over_full_range": True}],
        "RUN": [producer_run("cold"), producer_run("warm")],
        "APICALL": [producer_apicall("cold"), producer_apicall("warm")],
        "RETURN": [producer_return("cold"), producer_return("warm")],
    }
    for tag, value in overrides.items():
        output[tag] = value
    return output


def apply_fields(record, fields):
    for key, value in (fields or {}).items():
        if value is MISSING:
            record.pop(key, None)
        else:
            record[key] = value
    return record


def records(cycles=("cold", "warm"), trace_valid=True, positive=True, calls=1, returns=1,
            ret_valid=True, ret_kind="correlated", reads=None, watch_slot=74,
            call_seqs=None, return_seqs=None, call_fields=None, return_fields=None,
            **run_fields):
    """Synthetic probe output; every field is overridable for one negative case.

    call_seqs/return_seqs override the per-cycle seq lists (default 0..calls-1
    and 0..returns-1), so a mismatch or a missing record is expressible without
    changing the rest of the shape. call_fields/return_fields apply to every
    APICALL/RETURN record; MISSING removes a field. **run_fields applies to every
    RUN record. The defaults are a fully valid observation.
    """
    if reads is None:
        reads = [{"step": 1, "pc": 0xFEBE, "opcode_pc": 0xFEBE, "mpr": [0] * 8}]
    runs = []
    apicalls = []
    returns_rec = []
    for cycle in cycles:
        cycle_calls = list(call_seqs if call_seqs is not None else range(calls))
        cycle_returns = list(return_seqs if return_seqs is not None else range(returns))
        region = run_fields.get("read_region", "all")
        armed = ",".join(driver.READ_REGION_RANGES.get(region, ("wram:0000-1fff",)))
        run = {
            "cycle": cycle,
            "read_trace_valid": trace_valid,
            "read_positive_control": positive,
            "read_positive_control_done": True,
            "watch_slot": watch_slot,
            "watch_dropped": 0, "watch_unmatched": 0,
            "watch_anomaly": 0, "watch_resync": 0,
            "apicall_dropped": 0,
            "apicall_recorded": len(cycle_calls),
            "read_region": region,
            "read_armed": [armed],
            "read_hit_instructions": len(reads) * len(cycle_returns),
            "read_dropped": 0,
            "read_capacity": 4096,
            "read_calls": len(cycle_returns),
            "read_calls_with_reads": sum(1 for _ in cycle_returns if reads),
            "read_calls_without_reads": sum(1 for _ in cycle_returns if not reads),
            "read_calls_unterminated": 0,
            "read_nested": False,
            "read_arm_failed": False,
            "read_disarm_failed": False,
            "read_overflow": False,
            "read_attr_failed": False,
        }
        runs.append(apply_fields(run, run_fields))
        for seq in cycle_calls:
            apicalls.append(apply_fields({"cycle": cycle, "seq": seq}, call_fields))
        for seq in cycle_returns:
            ret = {
                "cycle": cycle, "seq": seq, "read_valid": ret_valid, "ret_kind": ret_kind,
                "reads": reads, "read_positive_control": positive, "read_nested": False,
                "read_armed": [armed], "read_recorded": len(reads),
                "read_dropped": 0, "read_hit_instructions": len(reads),
            }
            returns_rec.append(apply_fields(ret, return_fields))
    return {"RUN": runs, "APICALL": apicalls, "RETURN": returns_rec}


class CheckReadTraceTests(unittest.TestCase):
    def test_valid_observation_passes(self):
        self.assertEqual(driver.check_read_trace(records()), [])

    # --- cycle and record-shape validation (P1-1) ---

    def test_missing_cycle_is_a_failure(self):
        failures = driver.check_read_trace(records(cycles=("cold",)))
        self.assertTrue(any("missing warm cycle" in item for item in failures))

    def test_wrong_watch_slot_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_slot=73))
        self.assertTrue(any("watch_slot is not 74" in item for item in failures))

    def test_watch_slot_wrong_type_is_a_failure(self):
        failures = driver.check_read_trace(records(watch_slot="74"))
        self.assertTrue(any("watch_slot is not 74" in item for item in failures))

    def test_unknown_run_cycle_is_a_failure(self):
        failures = driver.check_read_trace(records(cycles=("cold", "warm", "bogus")))
        self.assertTrue(any("unknown cycle 'bogus'" in item for item in failures))

    def test_duplicate_run_cycle_is_a_failure(self):
        rec = records()
        rec["RUN"].append(dict(rec["RUN"][0]))
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("duplicate RUN cycle records" in item for item in failures))

    def test_orphan_apicall_without_run_is_a_failure(self):
        rec = records(cycles=("cold",))
        rec["APICALL"].append({"cycle": "warm", "seq": 0})
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("APICALL record has no RUN" in item for item in failures))

    def test_orphan_return_without_run_is_a_failure(self):
        rec = records(cycles=("cold",))
        rec["RETURN"].append({"cycle": "warm", "seq": 0, "read_valid": True,
                              "ret_kind": "correlated", "reads": [],
                              "read_positive_control": True, "read_nested": False,
                              "read_armed": ["wram:0000-1fff"], "read_recorded": 0,
                              "read_dropped": 0, "read_hit_instructions": 0})
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("RETURN record has no RUN" in item for item in failures))

    def test_unknown_record_tag_is_a_failure(self):
        rec = records()
        rec["BOGUS"] = []
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("unknown record tag 'BOGUS'" in item for item in failures))

    def test_shared_probe_auxiliary_tags_empty_pass(self):
        # E.run_probe always returns every known tag; the real probe output
        # carries these as empty lists when the features are off.
        rec = records()
        for tag in driver.AUX_RECORD_TAGS:
            rec[tag] = []
        self.assertEqual(driver.check_read_trace(rec), [])

    def test_shared_probe_auxiliary_tags_nonempty_fail(self):
        for tag in driver.AUX_RECORD_TAGS:
            with self.subTest(tag=tag):
                rec = records()
                rec[tag] = [{"unvalidated": 1}]
                failures = driver.check_read_trace(rec)
                self.assertTrue(any(f"unexpected {tag} records" in item for item in failures))

    def test_run_not_a_list_is_a_failure(self):
        rec = records()
        rec["RUN"] = {}
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("RUN is not a list" in item for item in failures))

    def test_non_object_record_is_a_failure(self):
        rec = records()
        rec["RUN"].append("not an object")
        rec["RETURN"].append("not an object")
        failures = driver.check_read_trace(rec)
        self.assertTrue(any("RUN[2]: record is not an object" in item for item in failures))
        self.assertTrue(any("RETURN[2]: record is not an object" in item for item in failures))

    def test_records_not_an_object_is_a_failure(self):
        self.assertEqual(driver.check_read_trace([]), ["records is not an object"])

    # --- seq validation (P1-2) ---

    def test_missing_apicall_seq_is_a_failure(self):
        failures = driver.check_read_trace(records(call_fields={"seq": MISSING}))
        self.assertTrue(any("APICALL[0]: seq is missing" in item for item in failures))

    def test_missing_return_seq_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"seq": MISSING}))
        self.assertTrue(any("RETURN[0]: seq is missing" in item for item in failures))

    def test_invalid_seq_values_are_failures(self):
        # None/bool/string/float/negative are malformed; none may crash the checker.
        for value in (None, True, False, "0", 0.0, -1):
            for field in ("call_fields", "return_fields"):
                with self.subTest(value=value, field=field):
                    failures = driver.check_read_trace(records(**{field: {"seq": value}}))
                    self.assertTrue(any("is not a non-negative int" in item for item in failures))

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

    # --- exact-zero counters (P1-3) ---

    def test_counters_reject_missing_invalid_and_nonzero_values(self):
        counters = driver.ZERO_COUNTERS
        values = (MISSING, None, True, "0", 0.0, -1, 1)
        for counter in counters:
            for value in values:
                with self.subTest(counter=counter, value=value):
                    failures = driver.check_read_trace(records(**{counter: value}))
                    self.assertTrue(any(counter in item for item in failures))

    # --- read totals / recorded / dropped consistency ---

    def test_run_read_hit_total_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(read_hit_instructions=9))
        self.assertTrue(any("read_hit_instructions=9 != sum of RETURN hits" in item
                            for item in failures))

    def test_run_read_calls_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(read_calls=2))
        self.assertTrue(any("read_calls=2 != RETURN records=1" in item for item in failures))

    def test_run_read_calls_split_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(read_calls_with_reads=0,
                                                   read_calls_without_reads=0))
        self.assertTrue(any("read_calls=1 !=" in item for item in failures))

    def test_run_read_calls_unterminated_nonzero_is_a_failure(self):
        failures = driver.check_read_trace(records(read_calls_unterminated=1))
        self.assertTrue(any("read_calls_unterminated=1" in item for item in failures))

    def test_run_read_dropped_nonzero_is_a_failure(self):
        failures = driver.check_read_trace(records(read_dropped=1))
        self.assertTrue(any("read_dropped=1" in item for item in failures))

    def test_return_read_recorded_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_recorded": 2}))
        self.assertTrue(any("read_recorded=2 != len(reads)=1" in item for item in failures))

    def test_return_read_hit_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_hit_instructions": 5}))
        self.assertTrue(any("read_hit_instructions=5 !=" in item for item in failures))

    def test_return_read_dropped_nonzero_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_dropped": 1,
                                                                  "read_hit_instructions": 2}))
        self.assertTrue(any("read_dropped=1" in item for item in failures))

    def test_apicall_recorded_mismatch_is_a_failure(self):
        failures = driver.check_read_trace(records(apicall_recorded=2))
        self.assertTrue(any("apicall_recorded=2 != APICALL records=1" in item
                            for item in failures))

    def test_apicall_recorded_missing_is_a_failure(self):
        failures = driver.check_read_trace(records(apicall_recorded=MISSING))
        self.assertTrue(any("apicall_recorded is missing" in item for item in failures))

    def test_apicall_recorded_wrong_type_is_a_failure(self):
        # bool is an int subclass, so True would otherwise compare equal to 1 and
        # None/"1"/1.0 would silently skip the comparison.
        for value in (None, True, False, "1", 1.0, -1):
            with self.subTest(value=value):
                failures = driver.check_read_trace(records(apicall_recorded=value))
                self.assertTrue(any("apicall_recorded" in item for item in failures))

    # --- read machinery flags / positive control / validity contradictions ---

    def test_invalid_trace_is_a_failure(self):
        failures = driver.check_read_trace(records(trace_valid=False))
        self.assertTrue(any("read_trace_valid" in item for item in failures))

    def test_failed_positive_control_is_a_failure(self):
        failures = driver.check_read_trace(records(positive=False))
        self.assertTrue(any("positive control" in item for item in failures))

    def test_positive_control_without_done_is_a_failure(self):
        failures = driver.check_read_trace(records(read_positive_control_done=False))
        self.assertTrue(any("read_positive_control_done is not true" in item
                            for item in failures))

    def test_return_positive_control_false_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_positive_control": False}))
        self.assertTrue(any("positive control" in item for item in failures))

    def test_run_read_nested_is_a_failure(self):
        failures = driver.check_read_trace(records(read_nested=True))
        self.assertTrue(any("read_nested=True is not false" in item for item in failures))

    def test_run_read_arm_failed_is_a_failure(self):
        failures = driver.check_read_trace(records(read_arm_failed=True))
        self.assertTrue(any("read_arm_failed=True is not false" in item for item in failures))

    def test_run_read_disarm_failed_is_a_failure(self):
        failures = driver.check_read_trace(records(read_disarm_failed=True))
        self.assertTrue(any("read_disarm_failed=True is not false" in item for item in failures))

    def test_run_read_overflow_is_a_failure(self):
        failures = driver.check_read_trace(records(read_overflow=True))
        self.assertTrue(any("read_overflow=True is not false" in item for item in failures))

    def test_run_read_attr_failed_is_a_failure(self):
        failures = driver.check_read_trace(records(read_attr_failed=True))
        self.assertTrue(any("read_attr_failed=True is not false" in item for item in failures))

    def test_return_nested_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_nested": True}))
        self.assertTrue(any("read_nested=True is not false" in item for item in failures))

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

    # --- armed ranges vs observation configuration ---

    def test_read_armed_mismatch_with_region_is_a_failure(self):
        failures = driver.check_read_trace(records(read_armed=["wram:0000-1fff"]))
        self.assertTrue(any("does not match read_region=all" in item for item in failures))

    def test_unknown_read_region_is_a_failure(self):
        failures = driver.check_read_trace(records(read_region="bogus"))
        self.assertTrue(any("is not a known selector" in item for item in failures))

    def test_return_armed_partial_subset_of_run_is_a_failure(self):
        # A subset check would accept this: the RETURN armed only WRAM while the
        # RUN armed three regions, so a silently missing region would pass.
        failures = driver.check_read_trace(records(
            read_armed=[PRODUCER_ARMED_ALL],
            return_fields={"read_armed": ["wram:0000-1fff"]}))
        self.assertTrue(any("does not match the RUN read_armed" in item for item in failures))

    def test_return_armed_superset_of_run_is_a_failure(self):
        failures = driver.check_read_trace(records(
            return_fields={"read_armed": [PRODUCER_ARMED_ALL + ",stack:0100-01ff"]}))
        self.assertTrue(any("does not match the RUN read_armed" in item for item in failures))

    def test_missing_return_read_armed_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"read_armed": MISSING}))
        self.assertTrue(any("read_armed is not a non-empty list" in item for item in failures))
        self.assertTrue(any("does not match the RUN read_armed" in item for item in failures))

    def test_missing_read_armed_is_a_failure(self):
        failures = driver.check_read_trace(records(read_armed=MISSING))
        self.assertTrue(any("read_armed is not a non-empty list" in item for item in failures))

    def test_malformed_read_armed_is_a_failure(self):
        failures = driver.check_read_trace(records(read_armed=["nonsense"]))
        self.assertTrue(any("is not a region range" in item for item in failures))

    # --- read hit entries ---

    def test_read_entry_requires_mpr(self):
        reads = [{"step": 1, "pc": 0xFEBE, "opcode_pc": 0xFEBE}]
        failures = driver.check_read_trace(records(reads=reads))
        self.assertTrue(any("mpr is not a list of 8 ints" in item for item in failures))

    def test_read_entry_pc_mismatch_is_a_failure(self):
        reads = [{"step": 1, "pc": 0x100, "opcode_pc": 0x200, "mpr": [0] * 8}]
        failures = driver.check_read_trace(records(reads=reads))
        self.assertTrue(any("opcode_pc=512 != pc=256" in item for item in failures))

    def test_read_entry_missing_step_is_a_failure(self):
        reads = [{"pc": 0xFEBE, "opcode_pc": 0xFEBE, "mpr": [0] * 8}]
        failures = driver.check_read_trace(records(reads=reads))
        self.assertTrue(any("step is missing" in item for item in failures))

    def test_reads_not_a_list_is_a_failure(self):
        failures = driver.check_read_trace(records(return_fields={"reads": "nope"}))
        self.assertTrue(any("reads is not a list" in item for item in failures))

    def test_empty_records_are_a_failure(self):
        self.assertNotEqual(driver.check_read_trace({}), [])

    def test_no_reads_does_not_make_an_invalid_trace_success(self):
        # A window with no read entries must not bypass an invalid machinery flag.
        failures = driver.check_read_trace(records(trace_valid=False, reads=[]))
        self.assertNotEqual(failures, [])


class ProducerShapedFixtureTests(unittest.TestCase):
    """Positive/negative cases on a fixture in the real probe output shape."""

    def test_producer_shaped_observation_passes(self):
        self.assertEqual(driver.check_read_trace(producer_output()), [])

    def test_all_mode_selector_is_the_producer_armed_set(self):
        # The driver's expectation must be the probe's actual arming, not a
        # hand-maintained list: this compares against the literal producer text.
        self.assertEqual(set(driver.READ_REGION_RANGES["all"]),
                         set(PRODUCER_ARMED_ALL.split(",")))

    def test_all_mode_does_not_expect_the_stack_range(self):
        # The stack page is inside the WRAM range; arming both would install two
        # overlapping hooks for one address.
        self.assertNotIn("stack:0100-01ff", driver.READ_REGION_RANGES["all"])
        run = producer_run("cold", read_armed=[PRODUCER_ARMED_ALL + ",stack:0100-01ff"])
        failures = driver.check_read_trace(producer_output(RUN=[run, producer_run("warm")]))
        self.assertTrue(any("does not match read_region=all" in item for item in failures))

    def test_producer_shaped_return_armed_missing_region_is_a_failure(self):
        ret = producer_return("cold", read_armed=["wram:0000-1fff,cdram:0000-ffff"])
        failures = driver.check_read_trace(producer_output(RETURN=[ret, producer_return("warm")]))
        self.assertTrue(any("does not match the RUN read_armed" in item for item in failures))

    def test_producer_shaped_missing_apicall_recorded_is_a_failure(self):
        run = producer_run("cold")
        run.pop("apicall_recorded")
        failures = driver.check_read_trace(producer_output(RUN=[run, producer_run("warm")]))
        self.assertTrue(any("apicall_recorded is missing" in item for item in failures))

    def test_producer_shaped_string_apicall_recorded_is_a_failure(self):
        run = producer_run("cold", apicall_recorded="1")
        failures = driver.check_read_trace(producer_output(RUN=[run, producer_run("warm")]))
        self.assertTrue(any("apicall_recorded='1' is not an int" in item for item in failures))


if __name__ == "__main__":
    unittest.main()
