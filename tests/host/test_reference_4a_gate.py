"""Host safety tests for the R5 Wave1 limited $4A observation gate (Issue #1016).

Synthetic only: exercises ``tools/reference_4a_gate.py`` (pure functions plus ``--check`` CLI).
No emulator, no reference BIOS and no reference JSR are involved. Genuine $4A execution stays
BLOCKED; these tests never attempt it (adapter path for slot $4A does not exist).
"""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import reference_4a_gate as W
import reference_jsr_gate as G

GENERATION = "R5W1-test-generation"
PERMIT = {
    "schema": W.PERMIT_SCHEMA,
    "slot": "$4A",
    "api_id": "slot-4a",
    "entry": "0xE0DE",
    "generation": GENERATION,
    "purpose": W.PURPOSE,
    "max_calls": 2,
    "max_instructions": 1000,
    "max_seconds": 30,
    "run_id": "run-1",
    "not_after": 1000,
    "save_data_protected": True,
}

CALL = {"expected_generation": GENERATION, "calls_used": 0, "now": 100,
        "elapsed_seconds": 1, "instructions_executed": 10, "stack_ok": True}


def valid_permit(**overrides):
    permit = dict(PERMIT)
    permit.update(overrides)
    return permit


class Wave1GateTest(unittest.TestCase):
    def test_no_permit_deny(self):
        verdict = W.evaluate(None, **CALL)
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("NO_PERMIT", verdict["reasons"])

    def test_valid_permit_4a_limited_observe_never_allowed(self):
        verdict = W.evaluate(valid_permit(), **CALL)
        self.assertEqual(verdict["decision"], "LIMITED_OBSERVE")
        self.assertEqual(verdict["reasons"], [])
        self.assertEqual((verdict["slot"], verdict["candidate_entry"]), ("$4A", "0xE0DE"))
        # Temporary observation is not permission and moves no tally.
        self.assertIs(verdict["execution_permitted"], False)
        self.assertEqual(verdict["runner"], "NONE")
        self.assertEqual(verdict["jsr_count"], 0)
        self.assertEqual(verdict["release_eligible"], False)
        self.assertNotIn("ALLOWED", json.dumps(verdict))
        self.assertTrue(W.is_limited_observe(verdict["decision"]))
        self.assertFalse(G.is_execution_permitted(verdict["decision"]))

    def test_non_4a_permit_deny(self):
        for field, value in (("slot", "$01"), ("slot", "$1E"), ("api_id", "slot-1e"),
                             ("api_id", "slot-01"), ("entry", "0xE05A"), ("entry", "0xE003")):
            with self.subTest(field=field, value=value):
                verdict = W.evaluate(valid_permit(**{field: value}), **CALL)
                self.assertEqual(verdict["decision"], "DENY")

    def test_generation_mismatch_deny(self):
        verdict = W.evaluate(valid_permit(), **{**CALL, "expected_generation": "other-generation"})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("GENERATION_MISMATCH", verdict["reasons"])

    def test_over_count_deny(self):
        verdict = W.evaluate(valid_permit(max_calls=1), **{**CALL, "calls_used": 1})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("OVER_COUNT", verdict["reasons"])
        run = W.Wave1Run(valid_permit(max_calls=1), expected_generation=GENERATION, now=100)
        first = run.observe_call(now=100, elapsed_seconds=1, instructions_executed=10, stack_ok=True)
        self.assertEqual(first["decision"], "LIMITED_OBSERVE")
        second = run.observe_call(now=100, elapsed_seconds=1, instructions_executed=10, stack_ok=True)
        self.assertEqual(second["decision"], "DENY")
        self.assertIn("OVER_COUNT", second["reasons"])

    def test_timeout_stop(self):
        verdict = W.evaluate(valid_permit(), **{**CALL, "elapsed_seconds": 31})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("TIMEOUT_STOP", verdict["reasons"])

    def test_instructions_over_budget_stop(self):
        verdict = W.evaluate(valid_permit(), **{**CALL, "instructions_executed": 1001})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("INSTRUCTIONS_OVER_BUDGET", verdict["reasons"])

    def test_bad_stack_stop(self):
        for stack_ok in (False, None, 0, "yes"):
            with self.subTest(stack_ok=stack_ok):
                verdict = W.evaluate(valid_permit(), **{**CALL, "stack_ok": stack_ok})
                self.assertEqual(verdict["decision"], "DENY")
                self.assertIn("BAD_STACK_STOP", verdict["reasons"])

    def test_post_expiry_deny(self):
        verdict = W.evaluate(valid_permit(), **{**CALL, "now": 1001})
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("EXPIRED", verdict["reasons"])

    def test_per_run_invalidation_deny(self):
        run = W.Wave1Run(valid_permit(), expected_generation=GENERATION, now=100)
        run.invalidate()
        verdict = run.observe_call(now=100, elapsed_seconds=1, instructions_executed=10, stack_ok=True)
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("RUN_INVALIDATED", verdict["reasons"])

    def test_caller_flags_and_tampering_cannot_bypass(self):
        tampers = [
            {"allow": True},
            {"execution": "ALLOWED"},
            {"gate_allowed": True},
            {"slot": "$4a"},
            {"api_id": "SLOT-4A"},
            {"entry": "0xe0de"},
            {"purpose": "observation"},
            {"generation": ""},
            {"max_calls": True},
            {"max_calls": 0},
            {"max_calls": 999},
            {"max_instructions": 0},
            {"max_seconds": 0},
            {"save_data_protected": False},
            {"save_data_protected": 1},
            {"run_id": ""},
            {"not_after": "later"},
        ]
        for extra in tampers:
            with self.subTest(extra=extra):
                permit = valid_permit()
                permit.update(extra)
                verdict = W.evaluate(permit, **CALL)
                self.assertEqual(verdict["decision"], "DENY")
        # Unrecognized fields are refused, not ignored.
        permit = valid_permit(safety_gate_approved=True)
        verdict = W.evaluate(permit, **CALL)
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("UNRECOGNIZED_PERMIT_FIELD", verdict["reasons"])

    def test_no_private_data_in_logs(self):
        secret_hash = "9f3c" * 8  # 32 synthetic hex chars, fits the generation field limit
        secret_path = "/tmp/secret-local/bios.pce"
        secret_bytes = "deadbeef-private-bytes"
        permit = valid_permit(generation="gen-" + secret_hash, run_id="run-" + secret_bytes)
        verdict = W.evaluate(permit, expected_generation="other-" + secret_hash,
                             calls_used=0, now=100, elapsed_seconds=1,
                             instructions_executed=10, stack_ok=True)
        line = W.sanitized_summary(verdict, calls_used=0, max_calls=permit["max_calls"])
        for secret in (secret_hash, secret_path, secret_bytes):
            self.assertNotIn(secret, line)
            self.assertNotIn(secret, json.dumps(verdict))
        # The verdict itself never echoes the generation or run identifiers.
        self.assertNotIn("gen-", json.dumps(verdict))
        self.assertIn("GENERATION_MISMATCH", line)
        # Even a directly adversarial config must not leak through the log renderer.
        hostile = {"decision": secret_hash, "reasons": [secret_path, secret_bytes, 123]}
        hostile_line = W.sanitized_summary(hostile)
        for secret in (secret_hash, secret_path, secret_bytes):
            self.assertNotIn(secret, hostile_line)

    def test_permanent_allow_deny_and_release_gate_unchanged(self):
        # Permanent ledger: still exactly the committed single BLOCKED slot record.
        ledger, contracts = G.load()
        # Slot 1 stays the committed baseline; any added slot row must stay BLOCKED.
        self.assertIn("1", ledger["slots"])
        self.assertEqual(ledger["slots"]["1"]["candidate_entry"], "0xE003")
        for slot, row in ledger["slots"].items():
            self.assertEqual(row["execution"], "BLOCKED", slot)
            self.assertFalse(row["release_eligible"], slot)
        records = [G.resolve(slot, ledger, contracts) for slot in range(len(contracts["apis"]))]
        self.assertEqual(len(records), 81)
        allowed = [r for r in records if G.is_execution_permitted(r["execution"])]
        self.assertEqual(allowed, [])
        self.assertTrue(all(r["execution_permitted"] is False for r in records))
        self.assertTrue(all(r["jsr_count"] == 0 for r in records))
        self.assertTrue(all(r["release_eligible"] is False for r in records))
        # Slot $4A is still refused by the permanent gate before any bios access.
        with self.assertRaises(G.GateRefused):
            G.require_allowed("slot-4a")
        # Wave1 verdicts never read as permanent permission.
        verdict = W.evaluate(valid_permit(), **CALL)
        self.assertFalse(G.is_execution_permitted(verdict["decision"]))
        # Release gate still refuses (no release-gate change in this PR).
        sys.path.insert(0, str(ROOT))
        from tools.build_rom import ReleaseBlocked, release_gate
        with self.assertRaises(ReleaseBlocked):
            release_gate(set())

    def test_permanent_gate_bypass_is_denied_not_trusted(self):
        with mock.patch.object(G, "require_allowed", return_value={"execution": "ALLOWED"}):
            verdict = W.evaluate(valid_permit(), **CALL)
        self.assertEqual(verdict["decision"], "DENY")
        self.assertIn("PERMANENT_GATE_BYPASS_FORBIDDEN", verdict["reasons"])

    def test_cli_fails_closed_with_exit_3(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "reference_4a_gate.py"), "--check"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, W.EXIT_BLOCKED)
        self.assertIn("BLOCKED", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("ALLOWED", result.stdout)

    def test_nonfinite_expiry_and_time_deny(self):
        # A non-finite not_after must not disable run-scoped expiry.
        for not_after in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(not_after=not_after):
                verdict = W.evaluate(valid_permit(not_after=not_after), **CALL)
                self.assertEqual(verdict["decision"], "DENY")
                self.assertIn("EXPIRY_INVALID", verdict["reasons"])
        # Non-finite observation time is undecidable and must deny.
        for now in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(now=now):
                verdict = W.evaluate(valid_permit(), **{**CALL, "now": now})
                self.assertEqual(verdict["decision"], "DENY")
        # Non-finite budgets are refused, not clamped.
        for field in ("max_seconds",):
            for bad in (float("inf"), float("-inf"), float("nan")):
                with self.subTest(field=field, bad=bad):
                    verdict = W.evaluate(valid_permit(**{field: bad}), **CALL)
                    self.assertEqual(verdict["decision"], "DENY")
                    self.assertIn("BUDGET_INVALID", verdict["reasons"])

    def test_hostile_uppercase_and_counters_redacted(self):
        # Uppercase-shaped hostile strings must not pass the log renderer.
        hostile = {"decision": "DENY",
                   "reasons": ["API_KEY", "PASSWORD", "PERMIT_MISSING_/tmp/x",
                                 "UNRECOGNIZED_PERMIT_FIELD_evil", "GENERATION_MISMATCH"]}
        line = W.sanitized_summary(hostile)
        for secret in ("API_KEY", "PASSWORD", "/tmp/x", "evil"):
            self.assertNotIn(secret, line)
        self.assertIn("REDACTED", line)
        self.assertIn("GENERATION_MISMATCH", line)
        # The variable permit-field prefix collapses to its fixed base code.
        self.assertIn("UNRECOGNIZED_PERMIT_FIELD", line)
        self.assertNotIn("UNRECOGNIZED_PERMIT_FIELD_evil", line)
        # Fixed-schema missing-field codes still render.
        fixed = {"decision": "DENY", "reasons": ["PERMIT_MISSING_generation"]}
        self.assertIn("PERMIT_MISSING_generation", W.sanitized_summary(fixed))
        # Non-numeric counters are never rendered verbatim.
        for bad in ("SECRET", "/tmp/x", -1, 1.5, None):
            with self.subTest(bad=bad):
                line = W.sanitized_summary({"decision": "DENY", "reasons": ["DENY"]},
                                           calls_used=bad, max_calls=bad)
                self.assertNotIn(str(bad), line.replace("REDACTED", ""))
        # Well-formed counters still render.
        line = W.sanitized_summary({"decision": "DENY", "reasons": ["DENY"]},
                                   calls_used=1, max_calls=2)
        self.assertIn("calls=1/2", line)

    def test_malformed_permit_inputs_deny(self):
        for permit in ([], "permit", 74, {"schema": W.PERMIT_SCHEMA}):
            with self.subTest(permit=permit):
                verdict = W.evaluate(permit, **CALL)
                self.assertEqual(verdict["decision"], "DENY")
        verdict = W.evaluate(valid_permit(), expected_generation="", calls_used=-1,
                             now=float("nan"), elapsed_seconds=-1,
                             instructions_executed=-1, stack_ok=True)
        self.assertEqual(verdict["decision"], "DENY")


if __name__ == "__main__":
    unittest.main()
