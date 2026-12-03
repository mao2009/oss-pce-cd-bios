"""RED->GREEN coverage for the R3 $4A per-run state fix (Issue #1027)."""
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import geargrafx_reference_adapter as adapter
import reference_4a_gate as W
import reference_jsr_gate as G


GENERATION = "R3-red-green-generation"


def make_permit(run_id, **overrides):
    permit = {
        "schema": W.PERMIT_SCHEMA,
        "slot": "$4A",
        "api_id": "slot-4a",
        "entry": "0xE0DE",
        "generation": GENERATION,
        "purpose": W.PURPOSE,
        "max_calls": 2,
        "max_instructions": 1000,
        "max_seconds": 30,
        "run_id": run_id,
        "not_after": 1000,
        "save_data_protected": True,
    }
    permit.update(overrides)
    return permit


def valid_call(run_id, **overrides):
    cfg = {
        "api_id": "slot-4a",
        "permit": make_permit(run_id, **{k: v for k, v in overrides.items()
                                         if k not in ("now", "elapsed_seconds",
                                                      "instructions_executed", "stack_ok",
                                                      "expected_generation")}),
        "expected_generation": overrides.get("expected_generation", GENERATION),
        "now": overrides.get("now", 100),
        "elapsed_seconds": overrides.get("elapsed_seconds", 1),
        "instructions_executed": overrides.get("instructions_executed", 10),
        "stack_ok": overrides.get("stack_ok", True),
    }
    return cfg


class A4RunStateRedGreenTests(unittest.TestCase):
    def setUp(self):
        adapter.reset_4a_runs()

    def assert_refused(self, cfg, *expected_reasons):
        with self.assertRaises(ValueError) as ctx:
            adapter.observe_4a(cfg)
        message = str(ctx.exception)
        for reason in expected_reasons:
            self.assertIn(reason, message)
        return message

    def test_permit_absent_raises(self):
        cfg = valid_call("absent")
        cfg["permit"] = None
        self.assert_refused(cfg, "NO_PERMIT")

    def test_other_slot_raises(self):
        cfg = valid_call("other-slot", slot="$1E")
        self.assert_refused(cfg, "SLOT_MISMATCH")

    def test_generation_mismatch_raises(self):
        cfg = valid_call("gen-mismatch", expected_generation="other-generation")
        self.assert_refused(cfg, "GENERATION_MISMATCH")

    def test_same_permit_reuse_raises(self):
        cfg = valid_call("same-permit", max_calls=1)
        first = adapter.observe_4a(cfg)
        self.assertEqual(first["status"], "LIMITED_OBSERVE")
        # Old stateless logic would return LIMITED_OBSERVE again; new run state denies.
        self.assert_refused(cfg, "OVER_COUNT")

    def test_over_count_raises(self):
        cfg = valid_call("over-count", max_calls=1)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        self.assert_refused(cfg, "OVER_COUNT")

    def test_expiry_raises(self):
        cfg = valid_call("expiry", now=1001)
        self.assert_refused(cfg, "EXPIRED")

    def test_invalidate_then_reuse_raises(self):
        cfg = valid_call("invalidate")
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        adapter.invalidate_4a_run(cfg)
        self.assert_refused(cfg, "RUN_INVALIDATED")

    def test_now_regression_raises(self):
        cfg = valid_call("now-reg")
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        reg = valid_call("now-reg", now=99)
        self.assert_refused(reg, "TIME_REGRESSION")

    def test_elapsed_regression_raises(self):
        cfg = valid_call("elapsed-reg")
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        reg = valid_call("elapsed-reg", elapsed_seconds=0)
        self.assert_refused(reg, "ELAPSED_REGRESSION")

    def test_instructions_regression_raises(self):
        cfg = valid_call("instr-reg")
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        reg = valid_call("instr-reg", instructions_executed=9)
        self.assert_refused(reg, "INSTRUCTION_REGRESSION")

    def test_missing_telemetry_raises(self):
        cfg = {
            "api_id": "slot-4a",
            "permit": make_permit("missing-telemetry"),
            "expected_generation": GENERATION,
        }
        self.assert_refused(cfg, "TIME_UNDECIDABLE", "COUNT_UNDECIDABLE",
                            "BAD_STACK_STOP")

    def test_stack_mismatch_raises(self):
        cfg = valid_call("stack-mismatch", stack_ok=False)
        self.assert_refused(cfg, "BAD_STACK_STOP")

    def test_malformed_permit_raises(self):
        cfg = valid_call("malformed")
        cfg["permit"] = {"schema": W.PERMIT_SCHEMA}
        self.assert_refused(cfg, "PERMIT_MISSING_")

    def test_unhashable_generation_fails_closed(self):
        # R3 reviewer P1: unhashable generation must raise ValueError (fail-closed),
        # never TypeError from the run-state cache lookup.
        for bad_generation in ([GENERATION], {"gen": GENERATION}, {GENERATION}):
            cfg = valid_call("unhashable-gen")
            cfg["permit"]["generation"] = bad_generation
            with self.assertRaises(ValueError):
                adapter.observe_4a(cfg)
            # invalidate path must likewise fail closed, not crash.
            adapter.invalidate_4a_run(cfg)

    def test_compile_probe_never_called(self):
        cfg = valid_call("no-probe")
        with mock.patch.object(adapter, "compile_probe",
                               side_effect=AssertionError("probe reached")) as probe:
            result = adapter.observe_4a(cfg)
            self.assertEqual(result["status"], "LIMITED_OBSERVE")
            probe.assert_not_called()

    def test_no_bios_path_access(self):
        # No bios_path key at all: the adapter must reach the gate verdict without
        # opening or resolving any BIOS file.
        cfg = valid_call("no-bios")
        self.assertNotIn("bios_path", cfg)
        result = adapter.observe_4a(cfg)
        self.assertEqual(result["status"], "LIMITED_OBSERVE")
        self.assertIs(result["execution_permitted"], False)

    def test_permanent_reference_jsr_still_deny(self):
        with self.assertRaises(G.GateRefused):
            G.require_allowed("slot-4a")

    def test_cache_hit_rejects_mismatched_expected_generation(self):
        cfg = valid_call("cache-gen", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("cache-gen", max_calls=2,
                         expected_generation="other-generation")
        self.assert_refused(bad, "expected_generation")

    def test_cache_hit_rejects_mutated_permit(self):
        cfg = valid_call("cache-permit", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("cache-permit", max_calls=2)
        bad["permit"]["save_data_protected"] = False
        self.assert_refused(bad, "permit")

    def test_cache_hit_rejects_mutated_permit_budget(self):
        cfg = valid_call("cache-budget", max_calls=3)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("cache-budget", max_calls=3)
        bad["permit"]["max_calls"] = 99
        self.assert_refused(bad, "permit")

    def test_invalidate_rejects_mismatched_identity(self):
        cfg = valid_call("inv-mismatch", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("inv-mismatch", max_calls=2,
                         expected_generation="other-generation")
        with self.assertRaises(ValueError):
            adapter.invalidate_4a_run(bad)

    def test_concurrent_consumption_respects_max_calls(self):
        cfg = valid_call("concurrent", max_calls=1)
        results = []
        errors = []
        barrier = threading.Barrier(2)

        def worker(now):
            local = valid_call("concurrent", max_calls=1, now=now,
                               elapsed_seconds=now / 100, instructions_executed=now)
            try:
                barrier.wait(timeout=5)
                results.append(adapter.observe_4a(local))
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=worker, args=(100,))
        t2 = threading.Thread(target=worker, args=(101,))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        limited = [r for r in results if r.get("status") == "LIMITED_OBSERVE"]
        self.assertEqual(len(limited), 1)
        self.assertEqual(len(errors) + len(limited), 2)

    def test_cache_hit_rejects_type_equal_save_data_protected(self):
        cfg = valid_call("type-sdp", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("type-sdp", max_calls=2)
        bad["permit"]["save_data_protected"] = 1  # True == 1 but invalid type
        with self.assertRaises(ValueError):
            adapter.observe_4a(bad)

    def test_cache_hit_rejects_type_equal_max_calls_float(self):
        cfg = valid_call("type-mc", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("type-mc", max_calls=2)
        bad["permit"]["max_calls"] = 2.0  # 2 == 2.0 but invalid type
        with self.assertRaises(ValueError):
            adapter.observe_4a(bad)

    def test_cache_hit_rejects_type_equal_max_instructions_float(self):
        cfg = valid_call("type-mi", max_calls=2)
        self.assertEqual(adapter.observe_4a(cfg)["status"], "LIMITED_OBSERVE")
        bad = valid_call("type-mi", max_calls=2)
        bad["permit"]["max_instructions"] = 1000.0
        with self.assertRaises(ValueError):
            adapter.observe_4a(bad)


if __name__ == "__main__":
    unittest.main()
