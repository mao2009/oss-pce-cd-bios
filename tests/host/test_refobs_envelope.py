"""Host-only tests for the execution envelope (Issue #173/#1289).

Synthetic only: a temporary disposable-BRAM pair, plain-Python executors, a
real :class:`SafetyPolicy` over a real permit ledger, and a TEST DOUBLE
authority defined only in this file. No test reads ``./rom``, runs an emulator,
executes a reference callee or touches real save data. A test double is never
ABI evidence.

Every executor carries the explicit synthetic marker
(``runner.SYNTHETIC_EXECUTOR``): an unmarked callable is ``UNKNOWN`` and is
refused, exactly as in the runner. The one deliberate ``sys.settrace(None)``
below belongs to the sticky charge-hook test; the meter now refuses a lost
trace, so ordinary tests do not clear tracing.
"""
import itertools
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import authority, envelope, isolation, nonce_store, permit, runner, sanitize  # noqa: E402
from refobs import process_isolation as pi  # noqa: E402
from refobs.contract import EntryState, Limits, Observation, Refused  # noqa: E402
from refobs.hardstop import HardStopTimeout  # noqa: E402

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
ENVIRONMENT = "host-test-environment"
ALLOWED_MMIO = 0x1F00


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


_APPROVAL_SEQUENCE = itertools.count(1)


def approval_obj(clock, **overrides):
    values = dict(
        approval_id="approval-%d" % next(_APPROVAL_SEQUENCE),
        slot=SLOT,
        entry=ENTRY,
        run_id="run-1",
        rom_sha256=ROM,
        bram_image_sha256="b" * 64,
        limits=Limits(),
        not_after=clock.now + 30.0,
        save_data_protected=True,
        environment_id=ENVIRONMENT,
        scope=permit.APPROVAL_SCOPE,
    )
    values.update(overrides)
    return permit.ObservationApproval(**values)


def entry_state(**overrides):
    values = dict(
        slot=SLOT,
        entry=ENTRY,
        a=0,
        x=0,
        y=0,
        p=0x04,
        sp=0x2100,
        mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
    )
    values.update(overrides)
    return EntryState(**values)


def observation(**overrides):
    values = dict(
        entry=entry_state(),
        exit=entry_state(sp=0x2102),
        instructions=10,
        mmio_writes=(),
        ram_delta={},
        bram_delta={},
        returned=True,
        return_proven=False,
        abort=None,
    )
    values.update(overrides)
    return Observation(**values)


def identified(executor, executor_id="host-model.synthetic-test"):
    """Mark a test callable synthetic and give it an executor identity."""
    executor = synthetic(executor)
    executor._refobs_executor_id = executor_id
    return executor


def synthetic(executor):
    """Mark a test callable as synthetic without overriding a real marker."""
    try:
        current = getattr(executor, "_refobs_executor_kind", None)
    except Exception:
        return executor
    if current is None:
        try:
            executor._refobs_executor_kind = runner.SYNTHETIC_EXECUTOR
        except Exception:
            pass
    return executor


class TestDoubleAuthority:
    """TEST DOUBLE ONLY -- not an approval source and never ABI evidence.

    It stands in for a future trusted Owner-approval source so the checks after
    the authority boundary can be exercised. It is defined only in this file.
    """

    def __init__(self):
        self.verified = []

    def verify(self, binding):
        if not isinstance(binding, authority.ExecutionBinding):
            raise Refused("BINDING_MALFORMED")
        self.verified.append(binding)


class UnchargedPolicy:
    """TEST DOUBLE: a real policy whose in-flight charge is discarded.

    It models an executor that reports instructions without ever charging the
    budget, so the envelope's charge cross-check can be exercised.
    """

    def __init__(self, policy):
        self._policy = policy

    def __getattr__(self, name):
        return getattr(self._policy, name)

    def charge(self, instructions=1):
        return None


class ExecutionEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.original = Path(self._tmp.name) / "save.bram"
        self.working = Path(self._tmp.name) / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.digest = isolation.sha256_file(self.working)
        self.clock = FakeClock()
        self.ledger = permit.PermitLedger(
            now=self.clock,
            expected_rom_sha256=ROM,
            expected_bram_image_sha256=self.digest,
            expected_environment_id=ENVIRONMENT,
        )
        self.policy = runner.SafetyPolicy(
            self.ledger,
            approval_obj(self.clock, bram_image_sha256=self.digest),
            allowlist=frozenset({ALLOWED_MMIO}),
            clock=self.clock,
        )
        self.binding = authority.ExecutionBinding(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            environment_id=ENVIRONMENT,
        )
        self.isolation = isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        self.permit_binding = authority.PermitBindingCheck(now=self.clock)
        self.consumed = []

    def consume(self, permit_value, **binding_values):
        self.consumed.append((permit_value, binding_values))
        self.ledger.consume(permit_value, **binding_values)

    def policy_for(self, *, limits=Limits(), **approval_overrides):
        values = dict(bram_image_sha256=self.digest)
        values.update(approval_overrides)
        return runner.SafetyPolicy(
            self.ledger,
            approval_obj(self.clock, limits=limits, **values),
            allowlist=frozenset({ALLOWED_MMIO}),
            clock=self.clock,
        )

    def envelope(self, **overrides):
        values = dict(
            policy=self.policy,
            authority=TestDoubleAuthority(),
            isolation=self.isolation,
            permit_binding=self.permit_binding,
            consume=self.consume,
            clock=self.clock,
        )
        values.update(overrides)
        return envelope.ExecutionEnvelope(**values)

    def run_envelope(self, executor, *, limits=Limits(), state=None, **overrides):
        return self.envelope(**overrides).run(
            binding=self.binding,
            limits=limits,
            state=entry_state() if state is None else state,
            executor=synthetic(executor),
        )

    def assert_abort(self, outcome, code):
        """The published abort is the sanitized form of the internal code."""
        self.assertEqual(outcome.abort, sanitize.sanitize_code(code))
        self.assertEqual(outcome.report["abort"], outcome.abort)
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))

    # -- authority boundary -------------------------------------------------

    def test_default_authority_refuses_and_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        outcome = self.run_envelope(
            executor, authority=authority.UnconfiguredAuthority()
        )
        self.assert_abort(outcome, "TRUSTED_APPROVAL_UNAVAILABLE")
        self.assertEqual(calls, [])
        self.assertEqual(self.consumed, [])
        # No authorize happened, so no budget exists: the authority ran first.
        self.assertIsNone(self.policy.budget)

    # -- the valid path -----------------------------------------------------

    def test_all_valid_runs_and_cross_checks_pass(self):
        seen = []

        def executor(machine, charge, state, limits):
            machine.write(0x2000, 0x5A)
            machine.write(ALLOWED_MMIO, 0x01)
            seen.append((machine.read(0x2000), machine.mmio_writes))
            return observation(
                mmio_writes=machine.mmio_writes,
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assertIsNone(outcome.abort)
        self.assertIsNone(outcome.report["abort"])
        self.assertEqual(seen, [(0x5A, ((ALLOWED_MMIO, 1),))])
        self.assertEqual(len(self.consumed), 1)
        consumed_permit, binding_values = self.consumed[0]
        self.assertEqual(
            set(binding_values),
            {"slot", "entry", "run_id", "rom_sha256", "bram_image_sha256",
             "environment_id", "limits"},
        )
        self.assertEqual(binding_values["slot"], SLOT)
        self.assertEqual(binding_values["entry"], ENTRY)
        self.assertEqual(binding_values["run_id"], "run-1")
        self.assertEqual(binding_values["rom_sha256"], ROM)
        self.assertEqual(binding_values["bram_image_sha256"], self.digest)
        self.assertEqual(binding_values["environment_id"], ENVIRONMENT)
        self.assertEqual(binding_values["limits"], Limits())
        self.assertTrue(self.ledger.is_consumed(consumed_permit))
        self.assertTrue(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    # -- fail-closed ordering: zero calls ----------------------------------

    def test_approval_binding_mismatch_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        policy = self.policy_for(slot=SLOT + 1)
        outcome = self.run_envelope(executor, policy=policy)
        self.assert_abort(outcome, "APPROVAL_SLOT_MISMATCH")
        self.assertEqual(calls, [])

    def test_diverted_environment_calls_nothing(self):
        # A permit is bound to one execution environment; a different binding
        # is refused before the executor can run.
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        diverted = replace(self.binding, environment_id="other-environment")
        outcome = self.envelope().run(
            binding=diverted,
            limits=Limits(),
            state=entry_state(),
            executor=synthetic(executor),
        )
        self.assert_abort(outcome, "BINDING_ENVIRONMENT_MISMATCH")
        self.assertEqual(calls, [])
        self.assertEqual(self.consumed, [])
        self.assertEqual(self.consumed, [])

    def test_expired_permit_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        late_check = authority.PermitBindingCheck(now=FakeClock(2000.0))
        outcome = self.run_envelope(executor, permit_binding=late_check)
        self.assert_abort(outcome, "BINDING_PERMIT_EXPIRED")
        self.assertEqual(calls, [])
        self.assertEqual(self.consumed, [])

    def test_missing_isolation_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        outcome = self.run_envelope(executor, isolation=None)
        self.assert_abort(outcome, "BINDING_ISOLATION_MALFORMED")
        self.assertEqual(calls, [])
        self.assertEqual(self.consumed, [])

    def test_isolation_hash_mismatch_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        guard = isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256="c" * 64,
        )
        outcome = self.run_envelope(executor, isolation=guard)
        self.assert_abort(outcome, "BINDING_ISOLATION_IMAGE_MISMATCH")
        self.assertEqual(calls, [])
        self.assertEqual(self.consumed, [])

    def test_save_data_unprotected_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        policy = self.policy_for(save_data_protected=False)
        outcome = self.run_envelope(executor, policy=policy)
        self.assert_abort(outcome, "PERMIT_SAVE_DATA_NOT_PROTECTED")
        self.assertEqual(calls, [])

    def test_reused_permit_calls_nothing(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation(instructions=self.policy.budget.instructions)

        first = self.run_envelope(executor)
        self.assertIsNone(first.abort)
        self.assertEqual(len(calls), 1)
        used_permit = self.consumed[0][0]
        with mock.patch.object(self.policy, "authorize", return_value=used_permit):
            second = self.run_envelope(executor)
        self.assert_abort(second, "PERMIT_ALREADY_CONSUMED")
        self.assertEqual(len(calls), 1)

    # -- mediated machine, meter and deadline ------------------------------

    def test_forbidden_mmio_is_refused_before_recording(self):
        machines = []

        def executor(machine, charge, state, limits):
            machines.append(machine)
            machine.write(0x1802, 0xFF)
            return observation()

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "MMIO_FORBIDDEN")
        self.assertEqual(machines[0].mmio_writes, ())
        self.assertEqual(machines[0].ram_writes, ())

    def test_endless_executor_is_stopped_by_the_hard_deadline(self):
        limits = Limits(max_seconds=0.1)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            time.sleep(5)
            return observation()

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_deadline_is_not_swallowed_by_an_exception_handler(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            end = time.monotonic() + 1.0
            while time.monotonic() < end:
                try:
                    time.sleep(0.01)
                except Exception:
                    pass
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_swallowed_first_timeout_still_aborts(self):
        # A blocking call executes almost no lines, so the wall-clock deadline
        # is the only possible trigger, even on a fast CI host.
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)
        caught = []

        def executor(machine, charge, state, limits):
            try:
                time.sleep(5)
            except BaseException:
                caught.append(True)
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")
        self.assertEqual(caught, [True])

    def test_swallowed_timeout_then_valid_observation_is_a_timeout(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)
        caught = []

        def executor(machine, charge, state, limits):
            try:
                time.sleep(5)
            except HardStopTimeout:
                caught.append(True)
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")
        self.assertEqual(caught, [True])
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_swallowed_timeout_then_refused_is_a_timeout(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            try:
                time.sleep(5)
            except HardStopTimeout:
                raise Refused("MMIO_FORBIDDEN")

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_swallowed_timeout_then_exception_is_a_timeout(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            try:
                time.sleep(5)
            except HardStopTimeout:
                raise RuntimeError("late failure")

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_clock_past_the_limit_without_a_signal_is_a_timeout(self):
        limits = Limits(max_seconds=0.3)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            # The monotonic clock passes the limit; no SIGALRM has fired.
            self.clock.now += 1.0
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_timeout_does_not_hide_a_changed_bram_image(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            self.working.write_bytes(b"012345678X")
            time.sleep(5)
            return observation()

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "BRAM_CHANGED")
        self.assertFalse(outcome.report["returned"])

    def test_timeout_does_not_hide_a_bram_verification_refusal(self):
        limits = Limits(max_seconds=0.05)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            time.sleep(5)
            return observation()

        with mock.patch.object(
            self.isolation,
            "verify_after",
            side_effect=Refused("BRAM_ISOLATION_MISMATCH"),
        ):
            outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "BRAM_ISOLATION_MISMATCH")

    def test_budget_overrun_is_stopped_by_the_meter(self):
        limits = Limits(max_instructions=50)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            total = 0
            for index in range(100000):
                total += index
            return observation(instructions=total)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "BUDGET_INSTRUCTIONS")

    def test_swallowed_budget_refusal_cannot_report_a_successful_return(self):
        limits = Limits(max_instructions=50)
        policy = self.policy_for(limits=limits)
        caught = []

        def executor(machine, charge, state, limits):
            try:
                total = 0
                for index in range(100000):
                    total += index
            except Refused:
                caught.append(True)
            # A valid-looking self-report that matches the exhausted budget.
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "BUDGET_INSTRUCTIONS")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])
        self.assertEqual(caught, [True])

    def test_charge_hook_refusal_is_sticky_after_a_swallowed_refusal(self):
        limits = Limits(max_instructions=50)
        policy = self.policy_for(limits=limits)
        caught = []

        def executor(machine, charge, state, limits):
            # Drop the line tracer so only the explicit charge hook can see the
            # exhausted budget, then swallow the refusal and report a
            # valid-looking instruction total that matches the budget.
            sys.settrace(None)
            while True:
                try:
                    charge(1)
                except Refused:
                    caught.append(True)
                    break
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assertEqual(caught, [True])
        self.assert_abort(outcome, "BUDGET_INSTRUCTIONS")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    # -- executor classification and the meter authority (R-02/R-04) ------

    def test_unmarked_executor_is_refused_not_treated_as_synthetic(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        outcome = self.envelope().run(
            binding=self.binding,
            limits=Limits(),
            state=entry_state(),
            executor=executor,
        )
        self.assert_abort(outcome, "EXECUTOR_UNMARKED")
        self.assertEqual(calls, [])

    def test_spoofed_executor_marker_is_unknown(self):
        calls = []

        class Spoof:
            _refobs_executor_kind = "SYNTHETIC"

            def __call__(self, machine, charge, state, limits):
                calls.append(True)
                return observation()

        outcome = self.run_envelope(Spoof())
        self.assert_abort(outcome, "EXECUTOR_UNMARKED")
        self.assertEqual(calls, [])

    def test_executor_marker_that_raises_is_unknown(self):
        calls = []

        class Raising:
            @property
            def _refobs_executor_kind(self):
                raise RuntimeError("untrusted marker")

            def __call__(self, machine, charge, state, limits):
                calls.append(True)
                return observation()

        outcome = self.run_envelope(Raising())
        self.assert_abort(outcome, "EXECUTOR_UNMARKED")
        self.assertEqual(calls, [])

    def test_trace_cleared_mid_run_is_refused(self):
        def executor(machine, charge, state, limits):
            sys.settrace(None)
            total = sum(range(10))
            return observation(instructions=total)

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "INSTRUCTION_TRACE_LOST")
        self.assertFalse(outcome.report["returned"])

    def test_self_reported_count_is_replaced_by_the_meter(self):
        def executor(machine, charge, state, limits):
            return observation(instructions=0)

        outcome = self.run_envelope(executor)
        self.assertIsNone(outcome.abort)
        self.assertGreater(outcome.report["instructions"], 0)

    # -- process isolation on the formal call path (R-01/R-03) ------------

    def _processing_executor(self):
        def executor(machine, charge, state, limits):
            machine.write(ALLOWED_MMIO, 0x01)
            return observation(
                mmio_writes=machine.mmio_writes,
                instructions=0,
            )

        return executor

    def test_process_isolation_runs_the_executor_under_child_enforcement(self):
        outcome = self.run_envelope(
            self._processing_executor(), process_isolation=pi.ProcessIsolation()
        )
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.report["returned"])
        self.assertEqual(outcome.report["mmio_writes"], 1)

    def test_process_isolation_deadline_is_reported(self):
        limits = Limits(max_seconds=0.1)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            time.sleep(5)
            return observation()

        outcome = self.run_envelope(
            executor,
            policy=policy,
            limits=limits,
            process_isolation=pi.ProcessIsolation(),
        )
        self.assert_abort(outcome, pi.ABORT_DEADLINE)
        self.assertFalse(outcome.report["returned"])

    def test_process_isolation_child_enforces_the_instruction_budget(self):
        limits = Limits(max_instructions=20)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            total = 0
            for index in range(100000):
                total += index
            return observation(instructions=total)

        outcome = self.run_envelope(
            executor,
            policy=policy,
            limits=limits,
            process_isolation=pi.ProcessIsolation(),
        )
        self.assert_abort(outcome, "BUDGET_INSTRUCTIONS")

    def test_process_isolation_child_enforces_the_mmio_preblock(self):
        def executor(machine, charge, state, limits):
            machine.write(0x1802, 0xFF)
            return observation()

        outcome = self.run_envelope(
            executor, process_isolation=pi.ProcessIsolation()
        )
        self.assert_abort(outcome, "MMIO_FORBIDDEN")

    def test_process_isolation_child_cannot_fake_its_instruction_count(self):
        def executor(machine, charge, state, limits):
            return observation(instructions=1_000_000)

        outcome = self.run_envelope(
            executor, process_isolation=pi.ProcessIsolation()
        )
        self.assertIsNone(outcome.abort)
        self.assertLess(outcome.report["instructions"], 1_000_000)

    # -- restored cross-checks --------------------------------------------

    def test_unreported_charge_aborts(self):
        policy = UnchargedPolicy(self.policy)

        def executor(machine, charge, state, limits):
            charge(5)
            return observation(instructions=5)

        outcome = self.run_envelope(executor, policy=policy)
        self.assert_abort(outcome, "INSTRUCTION_CHARGE_MISSING")

    def test_unperformed_mmio_report_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(
                mmio_writes=((ALLOWED_MMIO, 1),),
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "MMIO_WRITES_MISMATCH")

    def test_non_sequence_mmio_report_is_malformed(self):
        def executor(machine, charge, state, limits):
            return observation(mmio_writes=object())

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "OBSERVATION_MALFORMED")

    def test_instruction_count_mismatch_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(instructions=999_999)

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "INSTRUCTION_COUNT_MISMATCH")

    def test_abort_observation_clears_return_claims(self):
        def executor(machine, charge, state, limits):
            return observation(
                returned=True,
                return_proven=True,
                abort="MMIO_FORBIDDEN",
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_return_proven_without_return_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(
                returned=False,
                return_proven=True,
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "RETURN_PROVEN_WITHOUT_RETURN")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_return_proven_without_exit_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(
                returned=True,
                return_proven=True,
                exit=None,
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "RETURN_PROVEN_WITHOUT_EXIT")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_return_without_exit_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(
                returned=True,
                return_proven=False,
                exit=None,
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "RETURN_WITHOUT_EXIT")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_unmasked_exit_irq_aborts(self):
        def executor(machine, charge, state, limits):
            return observation(
                exit=entry_state(p=0x00),
                instructions=self.policy.budget.instructions,
            )

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "IRQ_UNMASKED_AFTER_RUN")
        self.assertFalse(outcome.report["returned"])

    def test_changed_bram_copy_aborts_after_the_run(self):
        def executor(machine, charge, state, limits):
            self.working.write_bytes(b"012345678X")
            return observation(instructions=self.policy.budget.instructions)

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "BRAM_CHANGED")
        self.assertFalse(outcome.report["returned"])

    def test_changed_bram_original_aborts_after_the_run(self):
        def executor(machine, charge, state, limits):
            self.original.write_bytes(b"XXXXXXXXXX")
            return observation(instructions=self.policy.budget.instructions)

        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "BRAM_ORIGINAL_CHANGED")

    # -- post-run isolation verification (R-post-01 / R-post-02) -------------

    def _quick_executor(self, policy):
        def executor(machine, charge, state, limits):
            return observation(instructions=policy.budget.instructions)

        return executor

    def test_post_run_bram_check_is_not_charged_to_the_executor_deadline(self):
        # R-post-01: the executor ends inside the limit; the BRAM re-check runs
        # afterwards and must not turn the run into EXECUTOR_TIMEOUT.
        limits = Limits(max_seconds=1.0)
        policy = self.policy_for(limits=limits)
        verify_after = self.isolation.verify_after

        def slow_verify():
            self.clock.now += 2.0
            return verify_after()

        with mock.patch.object(self.isolation, "verify_after", side_effect=slow_verify):
            outcome = self.run_envelope(
                self._quick_executor(policy), policy=policy, limits=limits
            )
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.report["returned"])

    def test_post_run_bram_check_does_not_hide_a_real_timeout(self):
        # The clock overrun happens during the executor, so freezing the elapsed
        # time at block exit must keep the timeout.
        limits = Limits(max_seconds=0.3)
        policy = self.policy_for(limits=limits)

        def executor(machine, charge, state, limits):
            self.clock.now += 1.0
            return observation(instructions=policy.budget.instructions)

        outcome = self.run_envelope(executor, policy=policy, limits=limits)
        self.assert_abort(outcome, "EXECUTOR_TIMEOUT")

    def test_isolation_report_returning_none_is_a_fixed_abort(self):
        # R-post-02: an invalid return value must not escape as AttributeError.
        policy = self.policy_for()
        with mock.patch.object(self.isolation, "verify_after", return_value=None):
            outcome = self.run_envelope(self._quick_executor(policy), policy=policy)
        self.assert_abort(outcome, "BRAM_CHECK_MALFORMED")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_isolation_report_with_non_boolean_flags_is_a_fixed_abort(self):
        policy = self.policy_for()
        malformed = mock.Mock(original_unchanged="no", image_unchanged=True)
        with mock.patch.object(self.isolation, "verify_after", return_value=malformed):
            outcome = self.run_envelope(self._quick_executor(policy), policy=policy)
        self.assert_abort(outcome, "BRAM_CHECK_MALFORMED")
        self.assertFalse(outcome.report["returned"])

    def test_isolation_report_is_read_only_once(self):
        # A property that flips between validation and use must not hide a
        # changed image: the validated values are the ones acted on.
        class FlippingReport:
            def __init__(self):
                self.reads = 0

            @property
            def original_unchanged(self):
                self.reads += 1
                return self.reads > 1

            @property
            def image_unchanged(self):
                return True

        policy = self.policy_for()
        report = FlippingReport()
        with mock.patch.object(self.isolation, "verify_after", return_value=report):
            outcome = self.run_envelope(self._quick_executor(policy), policy=policy)
        self.assert_abort(outcome, "BRAM_ORIGINAL_CHANGED")
        self.assertFalse(outcome.report["returned"])

    def test_isolation_report_whose_attribute_raises_is_a_fixed_abort(self):
        class RaisingReport:
            @property
            def original_unchanged(self):
                raise RuntimeError("boom")

        policy = self.policy_for()
        with mock.patch.object(self.isolation, "verify_after", return_value=RaisingReport()):
            outcome = self.run_envelope(self._quick_executor(policy), policy=policy)
        self.assert_abort(outcome, "BRAM_CHECK_EXCEPTION")

    # -- no production path -------------------------------------------------

    def test_genuine_marked_executor_is_refused_before_call(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        executor = runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook,
            mmio_guard=self.policy.mmio_guard,
        )
        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_genuine_execution_is_still_disabled(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        executor = runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook,
            mmio_guard=self.policy.mmio_guard,
        )
        outcome = runner.ReferenceRunner(
            self.policy,
            executor,
            consume=self.consume,
            isolation=self.isolation,
            clock=self.clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=Limits(),
            state=entry_state(),
        )
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    # -- construction -------------------------------------------------------

    def test_constructor_rejects_malformed_arguments(self):
        base = dict(
            policy=self.policy,
            authority=TestDoubleAuthority(),
            isolation=self.isolation,
            permit_binding=self.permit_binding,
            consume=self.consume,
            clock=self.clock,
        )
        for name, value in (
            ("policy", object()),
            ("authority", object()),
            ("permit_binding", object()),
            ("consume", None),
            ("clock", None),
        ):
            with self.subTest(name=name):
                values = dict(base)
                values[name] = value
                with self.assertRaises(ValueError):
                    envelope.ExecutionEnvelope(**values)
        missing = dict(base)
        del missing["consume"]
        with self.assertRaises(TypeError):
            envelope.ExecutionEnvelope(**missing)


    def test_verify_for_receives_the_actual_run_values(self):
        auth = StructuralAuthority()
        limits = Limits(max_calls=1, max_instructions=1234, max_seconds=12.5)
        executor = identified(
            lambda machine, charge, state, limits: observation(),
            executor_id="host-model.other",
        )
        outcome = self.run_envelope(
            executor,
            limits=limits,
            authority=auth,
            policy=self.policy_for(limits=limits),
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(auth.verify_calls, [])
        self.assertEqual(len(auth.calls), 1)
        checked_binding, checked_limits, checked_save_data, checked_executor = auth.calls[0]
        self.assertEqual(checked_binding, self.binding)
        self.assertEqual(checked_limits, limits)
        # Identity, not just equality: the envelope hands over the very object
        # it authorizes/consumes with, never a constructor-pinned copy.
        self.assertIs(checked_limits, limits)
        self.assertIs(checked_save_data, True)
        self.assertEqual(checked_executor, "host-model.other")

    def test_verify_is_used_when_the_authority_has_no_structural_entry_point(self):
        auth = TestDoubleAuthority()
        outcome = self.run_envelope(
            lambda machine, charge, state, limits: observation(), authority=auth
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(len(auth.verified), 1)

    def test_authority_nonce_store_refusal_is_surfaced(self):
        auth = StructuralAuthority(refusal="NONCE_STORE_BUSY")
        outcome = self.run_envelope(
            identified(lambda machine, charge, state, limits: observation()),
            authority=auth,
        )
        self.assertEqual(outcome.abort, "NONCE_STORE_BUSY")
        self.assertEqual(outcome.report["abort"], "NONCE_STORE_BUSY")

    def test_missing_executor_identity_refuses_before_authorize(self):
        auth = StructuralAuthority()
        outcome = self.run_envelope(
            lambda machine, charge, state, limits: observation(),
            authority=auth,
        )
        self.assert_abort(outcome, "EXECUTOR_IDENTITY_MISSING")
        self.assertEqual(auth.calls, [])
        self.assertIsNone(self.policy.budget)

    def test_unprotected_save_data_is_reported_as_false(self):
        auth = StructuralAuthority()
        unprotected = type("Unprotected", (), {})()
        outcome = self.run_envelope(
            identified(lambda machine, charge, state, limits: observation()),
            authority=auth,
            isolation=unprotected,
        )
        self.assertEqual(len(auth.calls), 1)
        self.assertIs(auth.calls[0][2], False)
        self.assertIsNotNone(outcome.abort)

    def test_authority_mismatch_refuses_before_permit_and_consume(self):
        auth = StructuralAuthority(refusal="APPROVAL_LIMITS_MISMATCH")
        outcome = self.run_envelope(
            identified(lambda machine, charge, state, limits: observation()),
            authority=auth,
        )
        self.assert_abort(outcome, "APPROVAL_LIMITS_MISMATCH")
        self.assertEqual(self.consumed, [])
        self.assertIsNone(self.policy.budget)

    def test_a_consumed_nonce_is_never_returned_after_a_later_refusal(self):
        # Failure contract: reaching the authority spends the approval. A later
        # refusal (here an over-ceiling limit) does not refund the nonce, so the
        # retry is refused as a replay instead of executing twice.
        store = nonce_store.NonceStore(
            Path(self._tmp.name) / "nonces.sqlite3",
            namespace="envelope-test",
            clock=self.clock,
        )
        auth = ConsumingAuthority(store, "3" * 64, not_after=self.clock.now + 30)
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        first = self.run_envelope(
            identified(executor),
            authority=auth,
            limits=Limits(max_calls=2),
        )
        self.assert_abort(first, "PERMIT_LIMITS_OVER_CEILING")
        second = self.run_envelope(identified(executor), authority=auth)
        self.assert_abort(second, "APPROVAL_REPLAYED")
        self.assertEqual(calls, [])


class StructuralAuthority:
    """TEST DOUBLE: records the structural entry point's arguments."""

    def __init__(self, *, refusal=None):
        self.calls = []
        self.verify_calls = []
        self.refusal = refusal

    def verify(self, binding):
        self.verify_calls.append(binding)

    def verify_for(self, binding, *, limits, save_data_protected, executor_id):
        self.calls.append((binding, limits, save_data_protected, executor_id))
        if self.refusal is not None:
            raise Refused(self.refusal)


class ConsumingAuthority:
    """TEST DOUBLE: one persistent nonce, consumed through the real store."""

    def __init__(self, store, nonce, *, not_after=1030.0):
        self._store = store
        self._nonce = nonce
        self._not_after = not_after

    def verify(self, binding):
        raise Refused("APPROVAL_VERIFY_USED")

    def verify_for(self, binding, *, limits, save_data_protected, executor_id):
        if not self._store.consume(self._nonce, not_after=self._not_after):
            raise Refused("APPROVAL_REPLAYED")


if __name__ == "__main__":
    unittest.main()
