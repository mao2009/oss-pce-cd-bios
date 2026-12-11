"""Issue #1059: per-case execution result state model (host-only).

These tests pin the separation between case execution results, BB verification
states, and genuine ABI / Reference-JSR / release gates.  No emulator or BIOS
bytes are involved.
"""
import unittest

from tools.blackbox_case_result import (
    BLOCKED_ABI,
    BLOCKED_ENVIRONMENT,
    BLOCKED_IMPLEMENTATION,
    CASE_RESULT_STATES,
    CaseResultError,
    FAIL,
    LEDGER_ACCEPTED_STATES,
    MANIFEST_REQUIRED_STATES,
    NOT_APPLICABLE,
    NOT_RUN,
    PASS,
    PROMOTION_FLAGS,
    classify_runner_result,
    is_pass,
    parse_state,
    promotion_effects,
    requires_blocked_reason,
    validate_ledger_state,
)


class CaseResultStateModelTests(unittest.TestCase):
    def test_state_set_is_exactly_the_issue_1059_model(self):
        self.assertEqual(CASE_RESULT_STATES, (
            "PASS", "FAIL", "NOT_RUN", "NOT_APPLICABLE",
            "BLOCKED_ABI", "BLOCKED_IMPLEMENTATION", "BLOCKED_ENVIRONMENT",
        ))
        self.assertEqual(len(CASE_RESULT_STATES), len(set(CASE_RESULT_STATES)))

    def test_only_explicit_pass_is_pass(self):
        self.assertTrue(is_pass(PASS))
        for state in CASE_RESULT_STATES:
            if state != PASS:
                self.assertFalse(is_pass(state), state)
        for bad in (None, "", "pass", "MAYBE", ["PASS"], True, 1):
            self.assertFalse(is_pass(bad), bad)

    def test_missing_or_unknown_state_is_rejected_never_pass(self):
        for bad in (None, "", "pass", "MAYBE", ["PASS"], True, 1):
            with self.subTest(bad=bad):
                with self.assertRaises(CaseResultError):
                    parse_state(bad)

    def test_blocked_states_require_blocked_reason(self):
        for state in (BLOCKED_ABI, BLOCKED_IMPLEMENTATION, BLOCKED_ENVIRONMENT):
            self.assertTrue(requires_blocked_reason(state), state)
        for state in (PASS, FAIL, NOT_RUN, NOT_APPLICABLE):
            self.assertFalse(requires_blocked_reason(state), state)

    def test_no_case_result_promotes_abi_jsr_or_release(self):
        for state in CASE_RESULT_STATES:
            effects = promotion_effects(state)
            self.assertEqual(set(effects), set(PROMOTION_FLAGS))
            self.assertTrue(all(v is False for v in effects.values()), state)
        # Even a case-level PASS has no genuine ABI/release promotion effect.
        self.assertFalse(promotion_effects(PASS)["genuine_abi_verified"])
        self.assertFalse(promotion_effects(PASS)["reference_jsr_execution"])
        self.assertFalse(promotion_effects(PASS)["release_eligible"])

    def test_ledger_accepts_non_manifest_states_only(self):
        self.assertEqual(set(LEDGER_ACCEPTED_STATES),
                         {NOT_RUN, NOT_APPLICABLE, BLOCKED_ABI, BLOCKED_IMPLEMENTATION, BLOCKED_ENVIRONMENT})
        self.assertEqual(set(MANIFEST_REQUIRED_STATES), {PASS, FAIL})
        for state in LEDGER_ACCEPTED_STATES:
            self.assertEqual(validate_ledger_state(state), state)
        for state in MANIFEST_REQUIRED_STATES:
            with self.assertRaises(CaseResultError):
                validate_ledger_state(state)

    def test_ledger_rejection_does_not_echo_unknown_value(self):
        with self.assertRaises(CaseResultError) as ctx:
            validate_ledger_state("SECRET\x00STATE")
        self.assertNotIn("SECRET", str(ctx.exception))


class RunnerResultClassificationTests(unittest.TestCase):
    def test_legacy_statuses_map_without_promotion(self):
        self.assertEqual(classify_runner_result("PASS"), PASS)
        self.assertEqual(classify_runner_result("FAIL"), FAIL)
        self.assertEqual(classify_runner_result("NOT_RUN"), NOT_RUN)
        self.assertEqual(classify_runner_result("NOT_APPLICABLE"), NOT_APPLICABLE)

    def test_blocked_codes_keep_their_distinction(self):
        self.assertEqual(classify_runner_result("BLOCKED", "BLOCKED_ABI"), BLOCKED_ABI)
        self.assertEqual(classify_runner_result("BLOCKED", "BLOCKED_IMPLEMENTATION"), BLOCKED_IMPLEMENTATION)
        self.assertEqual(classify_runner_result("BLOCKED", "BLOCKED_ENVIRONMENT"), BLOCKED_ENVIRONMENT)
        self.assertEqual(classify_runner_result("BLOCKED", "BLOCKED_RUN_LIMIT"), BLOCKED_ENVIRONMENT)
        self.assertEqual(
            classify_runner_result("BLOCKED", "BLOCKED_EXPERIMENTAL_IMAGE: bank1 dispatcher outside seam"),
            BLOCKED_IMPLEMENTATION,
        )
        # Generic harness/capability block is an environment block, never PASS.
        self.assertEqual(classify_runner_result("BLOCKED"), BLOCKED_ENVIRONMENT)
        self.assertEqual(classify_runner_result("BLOCKED", "pinned-core capability missing"), BLOCKED_ENVIRONMENT)

    def test_unknown_runner_status_rejected_never_pass(self):
        for bad in (None, "", "OK", "SKIP", "pass"):
            with self.subTest(bad=bad):
                with self.assertRaises(CaseResultError):
                    classify_runner_result(bad)

    def test_unhashable_runner_status_rejected_as_case_result_error(self):
        for bad in ([], {}, ["PASS"]):
            with self.subTest(bad=bad):
                with self.assertRaises(CaseResultError):
                    classify_runner_result(bad)

    def test_blocked_state_is_not_pass(self):
        for state in (BLOCKED_ABI, BLOCKED_IMPLEMENTATION, BLOCKED_ENVIRONMENT):
            self.assertFalse(is_pass(state), state)


if __name__ == "__main__":
    unittest.main()
