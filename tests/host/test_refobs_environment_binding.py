"""Host-only tests for execution-environment binding (Issue #173).

Synthetic only: fake clock, in-memory permits and a test-double isolation pin.
No test reads ``./rom``, runs an emulator, executes a reference callee or
touches real save data. A permit is bookkeeping, never ABI evidence.
"""
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import authority, permit  # noqa: E402
from refobs.contract import Limits, Permit, Refused  # noqa: E402

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
BRAM = "b" * 64
ORIGINAL = "c" * 64
ENVIRONMENT = "local-linux-x86_64"


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def make_ledger(*, environment=ENVIRONMENT, clock=None):
    return permit.PermitLedger(
        now=clock or FakeClock(),
        expected_rom_sha256=ROM,
        expected_bram_image_sha256=BRAM,
        expected_environment_id=environment,
    )


def approval(**overrides):
    values = dict(
        approval_id="approval-1",
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        limits=Limits(),
        not_after=1030.0,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return permit.ObservationApproval(**values)


def issue(ledger, approval_value=None):
    approval_value = approval_value or approval()
    return ledger.issue(
        slot=approval_value.slot,
        entry=approval_value.entry,
        run_id=approval_value.run_id,
        rom_sha256=approval_value.rom_sha256,
        bram_image_sha256=approval_value.bram_image_sha256,
        limits=approval_value.limits,
        approval=approval_value,
    )


def permit_obj(**overrides):
    values = dict(
        permit_id="permit-test",
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        not_after=1e9,
        limits=Limits(),
        rom_sha256=ROM,
        bram_image_sha256=BRAM,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
    )
    values.update(overrides)
    return Permit(**values)


class IsolationPin:
    """TEST DOUBLE: only the pinned digests, never a file or a run."""

    def __init__(self, image=BRAM, original=ORIGINAL):
        self.expected_image_sha256 = image
        self.expected_original_sha256 = original


class LedgerEnvironmentBindingTests(unittest.TestCase):
    def assert_refused(self, code, callable_, *args, **kwargs):
        with self.assertRaises(Refused) as caught:
            callable_(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_issued_permit_carries_the_approved_environment(self):
        p = issue(make_ledger())
        self.assertEqual(p.environment_id, ENVIRONMENT)

    def test_unconfigured_environment_is_fail_closed(self):
        for environment in (None, "", "not a token", "../escape"):
            with self.subTest(environment=environment):
                ledger = make_ledger(environment=environment)
                self.assert_refused("PERMIT_ENVIRONMENT_UNPINNED", issue, ledger)

    def test_unconfigured_environment_refuses_consume_of_a_valid_permit(self):
        clock = FakeClock()
        p = issue(make_ledger(clock=clock))
        ledger = make_ledger(clock=clock, environment=None)
        with mock.patch.object(ledger, "_permits", {p.permit_id: p}):
            self.assert_refused("PERMIT_ENVIRONMENT_UNPINNED", ledger.consume, p)

    def test_approval_environment_is_validated_and_must_match(self):
        cases = (
            ("", "APPROVAL_ENVIRONMENT_INVALID"),
            ("../escape", "APPROVAL_ENVIRONMENT_INVALID"),
            (None, "APPROVAL_ENVIRONMENT_INVALID"),
            ("other-environment", "APPROVAL_ENVIRONMENT_MISMATCH"),
        )
        for environment, code in cases:
            with self.subTest(environment=environment):
                self.assert_refused(
                    code, issue, make_ledger(), approval(environment_id=environment)
                )

    def test_consume_rejects_a_diverted_environment_without_consuming(self):
        ledger = make_ledger()
        p = issue(ledger)
        self.assert_refused(
            "PERMIT_ENVIRONMENT_MISMATCH", ledger.consume, p,
            environment_id="other-environment",
        )
        self.assertFalse(ledger.is_consumed(p))
        self.assertIs(ledger.consume(p, environment_id=ENVIRONMENT), p)
        self.assertTrue(ledger.is_consumed(p))
        # Reuse is still refused after a successful consume.
        self.assert_refused("PERMIT_ALREADY_CONSUMED", ledger.consume, p)

    def test_consume_checks_the_pin_even_without_a_caller_environment(self):
        ledger = make_ledger()
        p = issue(ledger)
        with mock.patch.object(ledger, "_expected_environment_id", "other-environment"):
            self.assert_refused("PERMIT_ENVIRONMENT_MISMATCH", ledger.consume, p)
        self.assertFalse(ledger.is_consumed(p))

    def test_another_ledger_cannot_consume_the_permit(self):
        p = issue(make_ledger())
        other = make_ledger()
        self.assert_refused("PERMIT_UNKNOWN", other.consume, p)

    def test_mutant_environment_check_is_detected(self):
        # The pin is enforced on consume even when the caller passes no
        # environment, so blinding the check must be observable.
        ledger = make_ledger()
        p = issue(ledger)

        def assertion():
            with self.assertRaises(Refused):
                ledger.consume(p)

        with mock.patch.object(ledger, "_expected_environment_id", "other-environment"), \
                mock.patch.object(ledger, "_check_environment_id", lambda value: None):
            with self.assertRaises(AssertionError):
                assertion()

class PermitBindingEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.checker = authority.PermitBindingCheck(now=FakeClock())
        self.binding = authority.ExecutionBinding(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=BRAM,
            environment_id=ENVIRONMENT,
        )
        self.isolation = IsolationPin()

    def assert_refused(self, code, p, binding=None):
        with self.assertRaises(Refused) as caught:
            self.checker.check(p, binding or self.binding, self.isolation)
        self.assertEqual(caught.exception.code, code)

    def test_matching_environment_passes(self):
        self.checker.check(permit_obj(), self.binding, self.isolation)

    def test_diverted_binding_environment_refuses(self):
        other = replace(self.binding, environment_id="other-environment")
        self.assert_refused("BINDING_ENVIRONMENT_MISMATCH", permit_obj(), other)

    def test_malformed_permit_environment_refuses(self):
        for environment in ("", "not a token", None):
            with self.subTest(environment=environment):
                self.assert_refused(
                    "BINDING_ENVIRONMENT_INVALID",
                    permit_obj(environment_id=environment),
                )


if __name__ == "__main__":
    unittest.main()
