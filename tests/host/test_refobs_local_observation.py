"""Host-only tests for the local-only observation authorization (Round 38).

Synthetic only: a temporary disposable-BRAM pair, plain-Python executors marked
with the existing SYNTHETIC classification, a real :class:`SafetyPolicy` over a
real permit ledger, and a TEST DOUBLE :class:`ObservationApproval` built in this
file. No test reads ``./rom``, runs an emulator, executes a reference callee or
touches real save data. A local run is never ABI evidence and is explicitly
``LOCAL_UNAUTHENTICATED``.
"""
import inspect
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import (  # noqa: E402
    authority as authority_module,
    executors,
    isolation,
    local_observation,
    mediated,
    permit,
    process_isolation,
    runner,
    sanitize,
)
from refobs.contract import EntryState, Limits, Observation, Refused  # noqa: E402

SLOT = 2
ENTRY = 0xE006
ROM = "a" * 64
ENVIRONMENT = "host-test-environment"
EXECUTOR = "host-model.local-test"
HEAD = "1" * 40
ALLOWED_MMIO = 0x1F00

_APPROVAL_SEQUENCE = itertools.count(1)


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def approval_obj(clock, **overrides):
    """TEST DOUBLE approval: a real ObservationApproval, not an Owner approval."""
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


def synthetic(executor, executor_id=EXECUTOR):
    """Mark a test callable with the EXISTING synthetic classification."""
    executor._refobs_executor_kind = executors.SYNTHETIC_EXECUTOR
    executor._refobs_executor_id = executor_id
    return executor


class LocalObservationCase(unittest.TestCase):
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
        self.approval = approval_obj(self.clock, bram_image_sha256=self.digest)
        self.record = local_observation.LocalObservationRecord(
            approval=self.approval,
            head_sha=HEAD,
            owner_approval_ref="owner-ref-001",
        )
        self.authority = self.make_authority()
        self.policy = runner.SafetyPolicy(
            self.ledger,
            self.approval,
            allowlist=frozenset({ALLOWED_MMIO}),
            clock=self.clock,
        )
        self.binding = authority_module.ExecutionBinding(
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
        self.permit_binding = authority_module.PermitBindingCheck(now=self.clock)
        self.consumed = []

    def make_authority(self, **overrides):
        values = dict(
            record=self.record,
            expected_head_sha=HEAD,
            expected_environment_id=ENVIRONMENT,
            now=self.clock,
            expected_executor_id=EXECUTOR,
        )
        values.update(overrides)
        return local_observation.LocalObservationAuthority(**values)

    def consume(self, permit_value, **binding_values):
        self.consumed.append((permit_value, binding_values))
        self.ledger.consume(permit_value, **binding_values)

    def envelope(self, **overrides):
        values = dict(
            authority=self.authority,
            policy=self.policy,
            isolation=self.isolation,
            permit_binding=self.permit_binding,
            consume=self.consume,
            clock=self.clock,
        )
        values.update(overrides)
        return local_observation.LocalObservationEnvelope(**values)

    def run_envelope(self, executor, *, limits=Limits(), state=None, **overrides):
        return self.envelope(**overrides).run(
            binding=self.binding,
            limits=limits,
            state=entry_state() if state is None else state,
            executor=executor,
        )

    def assert_abort(self, outcome, code):
        self.assertEqual(outcome.abort, sanitize.sanitize_code(code))
        self.assertEqual(outcome.report["abort"], outcome.abort)
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))
        self.assertEqual(
            outcome.authenticity, local_observation.AUTHENTICITY_LOCAL
        )
        self.assertEqual(outcome.head_sha, HEAD)


class LocalObservationRecordTests(LocalObservationCase):
    def test_head_sha_must_be_40_lowercase_hex(self):
        for value in ("A" * 40, "a" * 39, "a" * 41, "g" * 40, None, 1):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    local_observation.LocalObservationRecord(
                        approval=self.approval,
                        head_sha=value,
                        owner_approval_ref="owner-ref-001",
                    )
                self.assertEqual(caught.exception.code, "LOCAL_HEAD_SHA_INVALID")

    def test_owner_ref_must_be_an_opaque_non_empty_token(self):
        for value in ("", "../escape", "/absolute/path", "with space", ".hidden", None):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    local_observation.LocalObservationRecord(
                        approval=self.approval,
                        head_sha=HEAD,
                        owner_approval_ref=value,
                    )
                self.assertEqual(caught.exception.code, "LOCAL_OWNER_REF_INVALID")

    def test_approval_scope_must_be_the_existing_observation_scope(self):
        # Bypass the frozen field's own validator to prove this check exists.
        foreign = approval_obj(self.clock, bram_image_sha256=self.digest)
        object.__setattr__(foreign, "scope", "PERMANENT")
        with self.assertRaises(Refused) as caught:
            local_observation.LocalObservationRecord(
                approval=foreign, head_sha=HEAD, owner_approval_ref="owner-ref-001"
            )
        self.assertEqual(caught.exception.code, "LOCAL_APPROVAL_SCOPE_INVALID")

    def test_non_approval_is_refused(self):
        with self.assertRaises(Refused) as caught:
            local_observation.LocalObservationRecord(
                approval=object(), head_sha=HEAD, owner_approval_ref="owner-ref-001"
            )
        self.assertEqual(caught.exception.code, "LOCAL_APPROVAL_SCOPE_INVALID")


class LocalObservationAuthorityTests(LocalObservationCase):
    def test_invalid_head_pin_is_refused(self):
        for value in ("A" * 40, "a" * 39, None):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.make_authority(expected_head_sha=value)
                self.assertEqual(caught.exception.code, "LOCAL_HEAD_PIN_INVALID")

    def test_head_pin_mismatch_is_refused(self):
        with self.assertRaises(Refused) as caught:
            self.make_authority(expected_head_sha="2" * 40)
        self.assertEqual(caught.exception.code, "LOCAL_HEAD_MISMATCH")

    def test_invalid_environment_pin_is_refused(self):
        for value in ("../escape", "", "with space", None):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.make_authority(expected_environment_id=value)
                self.assertEqual(caught.exception.code, "LOCAL_ENVIRONMENT_PIN_INVALID")

    def test_environment_pin_mismatch_is_refused(self):
        with self.assertRaises(Refused) as caught:
            self.make_authority(expected_environment_id="other-environment")
        self.assertEqual(caught.exception.code, "LOCAL_ENVIRONMENT_MISMATCH")

    def test_clock_must_be_callable(self):
        with self.assertRaises(ValueError):
            self.make_authority(now=None)

    def test_properties_expose_the_record_without_a_permit(self):
        self.assertIs(self.authority.approval, self.approval)
        self.assertEqual(self.authority.head_sha, HEAD)


class LocalObservationVerifyTests(LocalObservationCase):
    def test_malformed_binding_is_refused(self):
        for value in (None, object(), {"slot": SLOT}):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.authority.verify(value)
                self.assertEqual(caught.exception.code, "BINDING_MALFORMED")

    def test_each_binding_field_mismatch_has_its_own_code(self):
        cases = (
            ({"slot": SLOT + 1}, "LOCAL_SLOT_MISMATCH"),
            ({"entry": ENTRY + 1}, "LOCAL_ENTRY_MISMATCH"),
            ({"run_id": "run-2"}, "LOCAL_RUN_MISMATCH"),
            ({"rom_sha256": "c" * 64}, "LOCAL_ROM_MISMATCH"),
            ({"bram_image_sha256": "c" * 64}, "LOCAL_BRAM_MISMATCH"),
            ({"environment_id": "other-environment"}, "LOCAL_ENVIRONMENT_MISMATCH"),
        )
        for overrides, code in cases:
            with self.subTest(code=code):
                authority = self.make_authority()
                binding = authority_module.ExecutionBinding(
                    **{
                        **dict(
                            slot=SLOT,
                            entry=ENTRY,
                            run_id="run-1",
                            rom_sha256=ROM,
                            bram_image_sha256=self.digest,
                            environment_id=ENVIRONMENT,
                        ),
                        **overrides,
                    }
                )
                with self.assertRaises(Refused) as caught:
                    authority.verify(binding)
                self.assertEqual(caught.exception.code, code)
                # A refused verify is not a use.
                self.assertIs(authority.approval, self.approval)

    def test_expired_approval_is_refused_at_verify_time(self):
        self.clock.advance(31.0)
        with self.assertRaises(Refused) as caught:
            self.authority.verify(self.binding)
        self.assertEqual(caught.exception.code, "LOCAL_APPROVAL_EXPIRED")

    def test_non_finite_not_after_is_refused_before_comparison(self):
        for value in (float("nan"), float("inf")):
            with self.subTest(value=value):
                approval = approval_obj(
                    self.clock,
                    bram_image_sha256=self.digest,
                    not_after=value,
                )
                record = local_observation.LocalObservationRecord(
                    approval=approval,
                    head_sha=HEAD,
                    owner_approval_ref="owner-ref-001",
                )
                authority = self.make_authority(record=record)
                with self.assertRaises(Refused) as caught:
                    authority.verify(self.binding)
                self.assertEqual(
                    caught.exception.code, "LOCAL_APPROVAL_NOT_AFTER_INVALID"
                )

    def test_verify_is_one_shot(self):
        self.assertIs(self.authority.verify(self.binding), self.approval)
        with self.assertRaises(Refused) as caught:
            self.authority.verify(self.binding)
        self.assertEqual(caught.exception.code, "LOCAL_APPROVAL_ALREADY_USED")


class LocalObservationVerifyForTests(LocalObservationCase):
    def verify_for(self, authority=None, **overrides):
        values = dict(
            binding=self.binding,
            limits=Limits(),
            save_data_protected=True,
            executor_id=EXECUTOR,
        )
        values.update(overrides)
        return (authority or self.authority).verify_for(**values)

    def test_limits_mismatch_is_refused(self):
        with self.assertRaises(Refused) as caught:
            self.verify_for(limits=Limits(max_instructions=2))
        self.assertEqual(caught.exception.code, "LOCAL_LIMITS_MISMATCH")

    def test_save_data_mismatch_is_refused(self):
        with self.assertRaises(Refused) as caught:
            self.verify_for(save_data_protected=False)
        self.assertEqual(caught.exception.code, "LOCAL_SAVE_DATA_MISMATCH")

    def test_executor_must_be_pinned_and_match(self):
        unbound = self.make_authority(expected_executor_id=None)
        with self.assertRaises(Refused) as caught:
            self.verify_for(authority=unbound)
        self.assertEqual(caught.exception.code, "LOCAL_EXECUTOR_UNBOUND")
        with self.assertRaises(Refused) as caught:
            self.verify_for(executor_id="host-model.other")
        self.assertEqual(caught.exception.code, "LOCAL_EXECUTOR_MISMATCH")

    def test_malformed_executor_id_is_refused(self):
        for value in (None, "", "../escape", "with space"):
            with self.subTest(value=value):
                with self.assertRaises(Refused) as caught:
                    self.verify_for(executor_id=value)
                self.assertEqual(caught.exception.code, "LOCAL_EXECUTOR_INVALID")

    def test_success_consumes_once(self):
        self.assertIs(self.verify_for(), self.approval)
        with self.assertRaises(Refused) as caught:
            self.verify_for()
        self.assertEqual(caught.exception.code, "LOCAL_APPROVAL_ALREADY_USED")


class LocalObservationEnvelopeTests(LocalObservationCase):
    def successful_executor(self, calls):
        def executor(machine, charge, state, limits):
            calls.append(True)
            machine.write(0x2000, 0x5A)
            return observation(
                mmio_writes=machine.mmio_writes,
                instructions=self.policy.budget.instructions,
            )

        return synthetic(executor)

    def test_successful_local_run_is_labelled_and_consumed_once(self):
        calls = []
        outcome = self.run_envelope(self.successful_executor(calls))
        self.assertIsNone(outcome.abort)
        self.assertIsNone(outcome.report["abort"])
        self.assertEqual(outcome.authenticity, "LOCAL_UNAUTHENTICATED")
        self.assertEqual(outcome.head_sha, HEAD)
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(self.consumed), 1)
        self.assertTrue(self.ledger.is_consumed(self.consumed[0][0]))
        # The same approval cannot authorize a second run.
        again = self.run_envelope(self.successful_executor(calls))
        self.assert_abort(again, "LOCAL_APPROVAL_ALREADY_USED")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(self.consumed), 1)

    def test_genuine_executor_is_still_refused_before_call(self):
        calls = []

        def call(state, limits):
            calls.append(True)
            return observation()

        genuine = runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook,
            mmio_guard=self.policy.mmio_guard,
        )
        genuine._refobs_executor_id = EXECUTOR
        outcome = self.run_envelope(genuine)
        self.assert_abort(outcome, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_unmarked_executor_is_refused_before_call(self):
        calls = []

        def executor(machine, charge, state, limits):
            calls.append(True)
            return observation()

        # An identity without a kind marker is still UNKNOWN.
        executor._refobs_executor_id = EXECUTOR
        outcome = self.run_envelope(executor)
        self.assert_abort(outcome, "EXECUTOR_UNMARKED")
        self.assertEqual(calls, [])

    def test_constructor_requires_the_local_authority(self):
        with self.assertRaises(ValueError):
            self.envelope(authority=authority_module.UnconfiguredAuthority())

    def test_constructor_requires_the_authority_approval_in_the_policy(self):
        other = approval_obj(self.clock, bram_image_sha256=self.digest)
        policy = runner.SafetyPolicy(
            self.ledger, other, allowlist=frozenset({ALLOWED_MMIO}), clock=self.clock
        )
        with self.assertRaises(ValueError):
            self.envelope(policy=policy)

    def test_no_environment_variable_or_flag_switch_in_the_module(self):
        source = inspect.getsource(local_observation)
        self.assertNotIn("os.environ", source)
        self.assertNotIn("os.getenv", source)

    def test_permanent_jsr_gate_slot_74_stays_blocked(self):
        # Import already happened at module load; the gate file is read-only.
        gate = json.loads((ROOT / "spec" / "reference_jsr_gate.json").read_text())
        self.assertEqual(gate["slots"]["74"]["execution"], "BLOCKED")
        self.assertFalse(gate["slots"]["74"]["release_eligible"])


class GenuineExecutorWiringTests(LocalObservationCase):
    """The mediated/child call shape is wired while GENUINE stays refused.

    The wrapped callable is always a TEST DOUBLE; no test here constructs a
    real genuine executor or enables genuine execution.
    """

    def genuine(self, call):
        executor = runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook,
            mmio_guard=self.policy.mmio_guard,
        )
        executor._refobs_executor_id = EXECUTOR
        return executor

    def authorize(self, limits=Limits()):
        return self.policy.authorize(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=limits,
        )

    def test_instruction_meter_delivers_the_mediated_shape_and_keywords(self):
        self.authorize()
        received = []
        returned = observation(instructions=1)

        def call(machine, charge, state, limits, *, permit=None, deadline=None):
            received.append((machine, charge, state, limits, permit, deadline))
            return returned

        machine = mediated.MediatedMachine(policy=self.policy)
        meter = mediated.InstructionMeter(self.policy)
        state = entry_state()
        limits = Limits()
        permit_token = object()
        deadline_token = object()
        result = meter.run(
            self.genuine(call), machine, meter.charge, state, limits,
            permit=permit_token, deadline=deadline_token,
        )
        self.assertIs(result, returned)
        self.assertEqual(
            received,
            [(machine, meter.charge, state, limits, permit_token, deadline_token)],
        )

    def test_instruction_meter_forwards_none_keywords_when_omitted(self):
        self.authorize()
        received = []

        def call(machine, charge, state, limits, *, permit=None, deadline=None):
            received.append((permit, deadline))
            return observation(instructions=1)

        meter = mediated.InstructionMeter(self.policy)
        meter.run(self.genuine(call), None, meter.charge, entry_state(), Limits())
        self.assertEqual(received, [(None, None)])

    def test_process_isolation_child_path_refuses_before_the_callable(self):
        calls = []

        def call(machine, charge, state, limits, *, permit=None, deadline=None):
            calls.append(True)
            return observation()

        outcome = process_isolation.ProcessIsolation().run(
            executor=self.genuine(call),
            state=entry_state(),
            limits=Limits(max_seconds=1),
        )
        self.assertEqual(outcome.abort, process_isolation.ABORT_GENUINE_DISABLED)
        self.assertIsNone(outcome.process_group)
        self.assertEqual(calls, [])

    def test_envelope_refuses_the_mediated_genuine_shape_before_the_callable(self):
        calls = []

        def call(machine, charge, state, limits, *, permit=None, deadline=None):
            calls.append(True)
            return observation()

        outcome = self.run_envelope(self.genuine(call))
        self.assert_abort(outcome, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
