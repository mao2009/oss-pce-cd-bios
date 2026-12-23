"""Real-core integration for the native record-stream adapter (Issue #173).

Synthetic BIOS and synthetic CD only (no private firmware, no commercial disc),
on the pinned Geargrafx instruction-debugger build. The probe is compiled from
``native_executor_probe.cpp`` by the existing object-link flow; no core source is
copied into this repository and the linked executable is never committed.

This test connects the record stream to the adapter. It does not enable genuine
execution: the adapter carries no genuine-executor marker and the project gate
still refuses with ``GENUINE_EXECUTION_DISABLED``.
"""
import hashlib
import signal
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

from geargrafx_api import compile_probe  # noqa: E402
from refobs import authority, envelope, isolation, mmio, permit, runner  # noqa: E402
from refobs import native_executor as ne  # noqa: E402
from refobs.contract import EntryState, Limits  # noqa: E402
from refobs.hardstop import HardDeadline  # noqa: E402

BIOS_BYTES = 256 * 1024


class RecordingAuthority:
    """TEST DOUBLE: records which approval entry point the envelope uses."""

    def __init__(self):
        self.verify_calls = []
        self.verify_for_calls = []

    def verify(self, binding):
        self.verify_calls.append(binding)

    def verify_for(self, binding, *, limits, save_data_protected, executor_id):
        self.verify_for_calls.append(
            (binding, limits, save_data_protected, executor_id))


class RecordingBindingCheck:
    """TEST DOUBLE: the real binding check plus a record of each call."""

    def __init__(self, inner):
        self._inner = inner
        self.calls = []

    def check(self, permit_value, binding, isolation_guard):
        self.calls.append((permit_value, binding, isolation_guard))
        return self._inner.check(permit_value, binding, isolation_guard)


class RecordingIsolation(isolation.BramIsolation):
    """The real BRAM guard, recording begin/verify order in a shared log."""

    def __init__(self, *args, events, **kwargs):
        super().__init__(*args, **kwargs)
        self.events = events

    def begin(self):
        self.events.append("begin")
        return super().begin()

    def verify_after(self):
        self.events.append("verify_after")
        return super().verify_after()


class RecordingPolicy(runner.SafetyPolicy):
    """The real safety policy, recording entry preflight and each charge."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.entry_checks = []
        self.charges = []

    def check_entry(self, state):
        self.entry_checks.append(state)
        return super().check_entry(state)

    def charge(self, instructions=1):
        self.charges.append(instructions)
        return super().charge(instructions)


class RecordingProbe(ne.NativeProbeExecutor):
    """The real probe, recording its launch arguments and parsed run."""

    def __init__(self, *args, events, **kwargs):
        super().__init__(*args, **kwargs)
        self.events = events
        self.calls = []
        self.result = None

    def run(self, *, expected_rom_sha256=None, deadline=None,
            verified_input_fd=None):
        self.events.append("probe")
        self.calls.append(dict(expected_rom_sha256=expected_rom_sha256,
                               deadline=deadline,
                               verified_input_fd=verified_input_fd))
        self.result = super().run(
            expected_rom_sha256=expected_rom_sha256,
            deadline=deadline,
            verified_input_fd=verified_input_fd,
        )
        return self.result


class SleepingProbe(RecordingProbe):
    """A native probe that never returns, to exercise the envelope deadline."""

    def run(self, **kwargs):
        self.events.append("probe")
        time.sleep(5)
        raise AssertionError("the hard deadline did not interrupt the probe")


class TamperingNativeExecutor(ne.NativeObservationExecutor):
    """A native executor whose observation is altered after the real run."""

    def __init__(self, probe, tamper):
        super().__init__(probe)
        self._tamper = tamper

    def __call__(self, machine, charge, state, limits, **kwargs):
        observation = super().__call__(machine, charge, state, limits, **kwargs)
        return self._tamper(observation)


class GenuineMarkedExecutor:
    """TEST DOUBLE: carries the genuine sentinel so the gate must refuse it."""

    _refobs_executor_kind = runner.GENUINE_EXECUTOR
    _refobs_executor_id = "genuine:integration-test"

    def __init__(self):
        self.called = False

    def __call__(self, *args, **kwargs):
        self.called = True
        raise AssertionError("genuine execution must stay disabled")


class RecordingDeadline(HardDeadline):
    """The real hard deadline, recording each armed instance."""

    instances = []

    def __init__(self, seconds, **kwargs):
        super().__init__(seconds, **kwargs)
        self.seconds = seconds
        self.armed = False
        type(self).instances.append(self)

    def __enter__(self):
        self.armed = True
        return super().__enter__()


def entry_state(start):
    return EntryState(slot=ne.SLOT_1E, entry=0xE000 + 3 * ne.SLOT_1E,
                      a=start.a, x=start.x, y=start.y, p=start.p,
                      sp=start.sp, mpr=tuple(start.mpr))


class NativeExecutorRealCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-native-executor-")
        cls.out = Path(cls._tmp.name)
        cls.probe = compile_probe(cls.out, source_name="native_executor_probe.cpp",
                                  target_name="native-executor-probe")
        cls.bios = cls.out / "synthetic-bios.pce"
        cls.bios.write_bytes(bytes(BIOS_BYTES))
        (cls.out / "synthetic.bin").write_bytes(bytes(2352 * 32))
        cls.cue = cls.out / "synthetic.cue"
        cls.cue.write_text('FILE "synthetic.bin" BINARY\n'
                           '  TRACK 01 MODE1/2352\n'
                           '    INDEX 01 00:00:00\n')

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def executor(self, **overrides):
        values = dict(mode="run", budget=64, timeout_s=120)
        values.update(overrides)
        return ne.NativeProbeExecutor(self.probe, self.bios, self.cue, **values)

    def envelope_case(self, *, limits=None, probe_mode="run", probe_factory=None,
                      executor_factory=None, process_isolation=None):
        """Build one full-envelope run with every stage instrumented.

        The real policy, ledger, binding check, BRAM isolation and native probe
        are used; only the wrappers record what the envelope did. The clock
        handed to the envelope is the real monotonic clock so the hard deadline
        is genuinely armed, while the permit ledger keeps a fixed clock so its
        expiry window is deterministic.
        """
        limits = limits or Limits(max_instructions=64, max_seconds=30.0)
        entry = 0xE000 + 3 * ne.SLOT_1E
        state = EntryState(
            slot=ne.SLOT_1E, entry=entry, a=0, x=0, y=0, p=0x04,
            sp=ne.STACK_BASE + 0xFF, mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
        )
        holder = tempfile.TemporaryDirectory(prefix="pce-native-envelope-",
                                             dir=self.out)
        self.addCleanup(holder.cleanup)
        directory = Path(holder.name)
        original = directory / "save.bram"
        working = directory / "run.bram"
        original.write_bytes(b"0123456789")
        working.write_bytes(b"0123456789")
        digest = isolation.sha256_file(working)
        rom_digest = hashlib.sha256(self.bios.read_bytes()).hexdigest()
        environment_id = "native-integration"
        clock = lambda: 1000.0
        ledger = permit.PermitLedger(
            now=clock,
            expected_rom_sha256=rom_digest,
            expected_bram_image_sha256=digest,
            expected_environment_id=environment_id,
        )
        approval = permit.ObservationApproval(
            approval_id="native-envelope-approval-%s" % id(ledger),
            slot=ne.SLOT_1E, entry=entry, run_id="run-1",
            rom_sha256=rom_digest, bram_image_sha256=digest, limits=limits,
            not_after=1030.0, save_data_protected=True,
            environment_id=environment_id,
        )
        policy = RecordingPolicy(ledger, approval, clock=clock)
        binding = authority.ExecutionBinding(
            slot=ne.SLOT_1E, entry=entry, run_id="run-1",
            rom_sha256=rom_digest, bram_image_sha256=digest,
            environment_id=environment_id,
        )
        events = []
        probe = (probe_factory or RecordingProbe)(
            self.probe, self.bios, self.cue, mode=probe_mode,
            budget=limits.max_instructions, timeout_s=120, events=events)
        executor = (executor_factory(probe) if executor_factory
                    else ne.NativeObservationExecutor(probe))
        authority_double = RecordingAuthority()
        binding_check = RecordingBindingCheck(authority.PermitBindingCheck(now=clock))
        consumed = []

        def consume(value, **binding_values):
            consumed.append((value, binding_values))
            return ledger.consume(value, **binding_values)

        guard = RecordingIsolation(
            original, working,
            expected_original_sha256=digest,
            expected_image_sha256=digest,
            events=events,
        )
        environment = envelope.ExecutionEnvelope(
            policy=policy,
            authority=authority_double,
            isolation=guard,
            permit_binding=binding_check,
            consume=consume,
            clock=time.monotonic,
            process_isolation=process_isolation,
        )
        rechecked = []
        real_recheck = envelope.recheck_native_observation

        def recheck(observation, *, permit, policy, charged_total):
            events.append("recheck")
            rechecked.append(dict(observation=observation, permit=permit,
                                  policy=policy, charged_total=charged_total))
            return real_recheck(observation, permit=permit, policy=policy,
                                charged_total=charged_total)

        return SimpleNamespace(
            environment=environment, binding=binding, state=state, limits=limits,
            ledger=ledger, policy=policy, authority=authority_double,
            binding_check=binding_check, consumed=consumed, isolation=guard,
            probe=probe, executor=executor, events=events, rechecked=rechecked,
            recheck=recheck, rom_digest=rom_digest, bram_digest=digest,
            environment_id=environment_id,
        )

    def run_case(self, case):
        with mock.patch.object(envelope, "recheck_native_observation",
                               new=case.recheck):
            return case.environment.run(
                binding=case.binding, limits=case.limits, state=case.state,
                executor=case.executor)

    def test_normal_bounded_run(self):
        run = self.executor().run()
        self.assertTrue(run.capabilities.instruction_step)
        self.assertTrue(run.capabilities.write_trace)
        self.assertTrue(run.capabilities.return_proof)
        self.assertEqual(run.start.pc, ne.GUEST_BASE)
        observation = run.to_observation(entry_state(run.start))
        self.assertIsNone(observation.abort)
        self.assertTrue(observation.returned)
        self.assertTrue(observation.return_proven)
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTS)
        self.assertGreater(observation.instructions, 0)
        self.assertIn(0x3E50, observation.ram_delta)
        self.assertIn(0x3E51, observation.ram_delta)
        self.assertEqual(observation.mmio_writes, ())

    def test_writes_are_attributed_to_the_physical_bank(self):
        run = self.executor().run()
        self.assertTrue(run.capabilities.write_attribution)
        for record in run.records:
            # The synthetic guest never changes MPR, so the mapping in force
            # before and after each instruction is the same.
            self.assertEqual(record.mpr_in, record.mpr)
        attributions = run.attributions()
        self.assertTrue(attributions)
        targets = {item.target for item in attributions}
        self.assertIn("stack", targets)  # JSR return-address push
        self.assertIn("ram", targets)    # STA $3E50 / STA $3E51
        self.assertEqual({item.origin for item in attributions}, {"cpu"})
        self.assertEqual({item.bank for item in attributions}, {0xF8})
        self.assertEqual({item.region for item in attributions}, {"wram"})
        self.assertIsNone(run.to_observation(entry_state(run.start)).abort)

    def test_interrupt_push_is_attributed_to_the_interrupt(self):
        run = self.executor(mode="irq", budget=16).run()
        origins = {item.origin for item in run.attributions()}
        # The three bytes pushed by the IRQ entry are labelled as the interrupt,
        # not as ordinary stores of the instruction that was interrupted.
        self.assertIn("interrupt", origins)

    def test_missing_return_proof(self):
        run = self.executor(mode="halt", budget=16).run()
        observation = run.to_observation(entry_state(run.start))
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertFalse(observation.returned)
        self.assertFalse(observation.return_proven)
        self.assertIsNone(observation.return_kind)

    def test_rti_return_is_proven_like_rts(self):
        # The guest pushes a synthetic interrupt frame and executes RTI, so the
        # return proof must recognize a three-byte pop (not the RTS two).
        run = self.executor(mode="rti", budget=16).run()
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_RTI)
        observation = run.to_observation(entry_state(run.start))
        self.assertIsNone(observation.abort)
        self.assertTrue(observation.returned)
        self.assertTrue(observation.return_proven)
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTI)

    def test_irq_entry_is_captured_and_matched_by_its_rti(self):
        # One IRQ entry, its handler's RTI and the interrupted BRA * are all
        # required for the proof; an entry without the matching RTI is refused
        # by the adapter (host tests cover that forged stream).
        run = self.executor(mode="irq", budget=16).run()
        entries = [record.irq for record in run.records if record.irq is not None]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].vector, 0xFFF8)
        self.assertEqual(run.return_proof_kind, ne.RETURN_PROOF_RTI)
        observation = run.to_observation(entry_state(run.start))
        self.assertTrue(observation.return_proven)
        # The IRQ takes with I clear and RTI restores that unmasked state. This
        # test covers the probe/proof side only: the observation boundary
        # (recheck_native_observation) would refuse this exit with
        # IRQ_UNMASKED_AFTER_RUN, which the envelope test path covers.
        self.assertFalse(observation.exit.p & 0x04)

    def test_over_budget(self):
        with self.assertRaisesRegex(ne.NativeRecordError, "budget"):
            self.executor(mode="spin", budget=8).run()

    def test_write_outside_allowed_set(self):
        run = self.executor(mode="outside", budget=8).run()
        observation = run.to_observation(entry_state(run.start))
        self.assertEqual(observation.abort, ne.ABORT_WRITE_OUTSIDE)
        self.assertFalse(observation.returned)

    # mode, opcode, recorded VDC port, sentinel register, sentinel value
    VDC_CASES = (
        ("vdc0", 0x03, 0, 0x00, 0x05),
        ("vdc1", 0x13, 2, 0x10, 0x1234),
        ("vdc2", 0x23, 3, 0x10, 0x1234),
    )

    def test_vdc_writes_are_blocked_before_they_execute(self):
        # ST0 targets the address register; ST1/ST2 the data register low/high
        # byte. Each opcode is refused before stepping; the zero-cycle vdc
        # record is the pre-block FACT and the sentinel read before/after is
        # the state-unchanged CONFIRMATION.
        for mode, opcode, port, sentinel_register, sentinel_value in self.VDC_CASES:
            with self.subTest(mode=mode):
                run = self.executor(mode=mode, budget=8).run()
                self.assertEqual(run.end.status, "rejected")
                self.assertEqual(run.end.reason, ne.REASON_VDC_WRITE_BLOCKED)
                self.assertEqual(len(run.records), 1)
                record = run.records[0]
                self.assertEqual(record.opcode, opcode)
                self.assertEqual(record.cycles, 0)
                sentinel = record.vdc_sentinel
                self.assertIsNotNone(sentinel)
                self.assertEqual(sentinel.register, sentinel_register)
                self.assertEqual(sentinel.before, sentinel_value)
                self.assertEqual(sentinel.after, sentinel_value)
                self.assertTrue(sentinel.unchanged)
                vdc = [item for item in run.attributions() if item.kind == "vdc"]
                self.assertEqual(len(vdc), 1)
                self.assertEqual(vdc[0].addr, port)
                observation = run.to_observation(entry_state(run.start))
                self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)
                self.assertFalse(observation.returned)
                self.assertFalse(observation.return_proven)
                self.assertEqual(observation.mmio_writes, ((port, 1),))

    def test_unreadable_vdc_sentinel_is_not_unchanged_proof(self):
        # Target a register index the probe cannot read: the opcode is still
        # pre-blocked, but the sentinel is absent, so the run is marked
        # unmeasured instead of "proving" equality of two -1 placeholders.
        run = self.executor(mode="vdc_unmeasured", budget=8).run()
        self.assertEqual(run.end.status, "rejected")
        self.assertEqual(run.end.reason, ne.REASON_VDC_WRITE_UNMEASURED)
        self.assertEqual(len(run.records), 1)
        record = run.records[0]
        self.assertEqual(record.opcode, 0x13)
        self.assertEqual(record.cycles, 0)
        self.assertIsNone(record.vdc_sentinel)
        observation = run.to_observation(entry_state(run.start))
        self.assertEqual(observation.abort, ne.ABORT_VDC_WRITE)
        self.assertEqual(observation.mmio_writes, ((2, 1),))

    def test_output_cap_is_refused(self):
        with self.assertRaises(ne.NativeRecordError):
            self.executor(max_record_bytes=256).run()

    def test_inherited_sigalrm_ignore_does_not_spend_the_deadline(self):
        # The probe normalizes SIG_IGN itself; the parent is deliberately made
        # to wait far past the permit so only the child's kernel timer can stop
        # the spinning guest.
        probe = ne.NativeProbeExecutor(
            self.probe, self.bios, self.cue, mode="spin",
            budget=ne.MAX_INSTRUCTIONS, timeout_s=60)
        old_handler = signal.signal(signal.SIGALRM, signal.SIG_IGN)
        try:
            with mock.patch.object(probe, "_wait_budget", return_value=60.0):
                with self.assertRaises(ne.NativeProbeTimeout) as caught:
                    probe.run(deadline=time.monotonic() + 0.01)
            # Only the child's own SIGALRM may end this run; a post-wait
            # refusal would mean the guest ran past the permit.
            self.assertEqual(caught.exception.reason, "child_sigalrm")
            self.assertIs(signal.getsignal(signal.SIGALRM), signal.SIG_IGN)
        finally:
            signal.signal(signal.SIGALRM, old_handler)

    def test_envelope_runs_the_native_record_stream(self):
        from refobs import authority, envelope, isolation, permit, runner

        entry = 0xE000 + 3 * ne.SLOT_1E
        state = EntryState(
            slot=ne.SLOT_1E, entry=entry, a=0, x=0, y=0, p=0x04,
            sp=ne.STACK_BASE + 0xFF, mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
        )
        limits = Limits(max_instructions=ne.MAX_INSTRUCTIONS)
        original = self.out / "save.bram"
        working = self.out / "run.bram"
        original.write_bytes(b"0123456789")
        working.write_bytes(b"0123456789")
        digest = isolation.sha256_file(working)
        rom_digest = hashlib.sha256(self.bios.read_bytes()).hexdigest()
        environment_id = "native-integration"
        ledger = permit.PermitLedger(
            now=lambda: 1000.0,
            expected_rom_sha256=rom_digest,
            expected_bram_image_sha256=digest,
            expected_environment_id=environment_id,
        )
        approval = permit.ObservationApproval(
            approval_id="native-integration-approval",
            slot=ne.SLOT_1E, entry=entry, run_id="run-1",
            rom_sha256=rom_digest, bram_image_sha256=digest, limits=limits,
            not_after=1030.0, save_data_protected=True,
            environment_id=environment_id,
        )
        policy = runner.SafetyPolicy(ledger, approval, clock=lambda: 1000.0)
        binding = authority.ExecutionBinding(
            slot=ne.SLOT_1E, entry=entry, run_id="run-1",
            rom_sha256=rom_digest, bram_image_sha256=digest,
            environment_id=environment_id,
        )

        class TestDoubleAuthority:
            def verify(self, value):
                return None

        native = ne.NativeObservationExecutor(
            ne.NativeProbeExecutor(self.probe, self.bios, self.cue,
                                   mode="run", budget=ne.MAX_INSTRUCTIONS,
                                   timeout_s=120)
        )
        outcome = envelope.ExecutionEnvelope(
            policy=policy,
            authority=TestDoubleAuthority(),
            isolation=isolation.BramIsolation(
                original, working,
                expected_original_sha256=digest,
                expected_image_sha256=digest,
            ),
            permit_binding=authority.PermitBindingCheck(now=lambda: 1000.0),
            consume=lambda value, **bindings: ledger.consume(value, **bindings),
            clock=lambda: 1000.0,
        ).run(binding=binding, limits=limits, state=state, executor=native)
        self.assertIsNone(outcome.abort)
        self.assertTrue(outcome.report["returned"])
        self.assertTrue(outcome.report["return_proven"])
        self.assertGreater(outcome.report["instructions"], 0)

    def test_envelope_full_path_measures_every_stage(self):
        # One real-core run through ExecutionEnvelope, with the real policy,
        # ledger, binding check, BRAM isolation and native probe. The wrappers
        # only record; they never replace an enforcement step.
        case = self.envelope_case()
        RecordingDeadline.instances.clear()
        with mock.patch.object(envelope, "HardDeadline", RecordingDeadline):
            before = time.monotonic()
            outcome = self.run_case(case)
            after = time.monotonic()

        self.assertIsNone(outcome.abort)
        records = case.probe.result.records
        self.assertGreater(len(records), 0)
        self.assertLessEqual(len(records), case.limits.max_instructions)
        self.assertEqual(case.probe.result.end.status, "ok")
        self.assertEqual(outcome.report["instructions"], len(records))
        self.assertEqual(outcome.report["return_kind"], ne.RETURN_PROOF_RTS)
        self.assertTrue(outcome.report["returned"])
        self.assertTrue(outcome.report["return_proven"])
        # No hardware page was reachable in an accepted run: $1802/$1804/
        # $1402/$1403 are excluded by the MPR invariant, not device-vetoed.
        self.assertFalse(case.probe.result.end.hardware_page_reachable)
        for record in records:
            self.assertNotIn(0xFF, record.mpr)

        # Approval authority: the structural entry point receives the actual
        # run values; the weaker verify() is never substituted.
        self.assertEqual(case.authority.verify_calls, [])
        self.assertEqual(len(case.authority.verify_for_calls), 1)
        bound, limits_value, save_data, executor_id = case.authority.verify_for_calls[0]
        self.assertIs(bound, case.binding)
        self.assertIs(limits_value, case.limits)
        self.assertIs(save_data, True)
        self.assertEqual(executor_id, ne.NATIVE_EXECUTOR_ID)

        # Permit, binding and one-time consume.
        self.assertEqual(len(case.consumed), 1)
        permit_value, binding_values = case.consumed[0]
        self.assertEqual(binding_values, dict(
            slot=ne.SLOT_1E, entry=case.state.entry, run_id="run-1",
            rom_sha256=case.rom_digest,
            bram_image_sha256=case.bram_digest,
            environment_id=case.environment_id, limits=case.limits))
        self.assertEqual(case.binding_check.calls,
                         [(permit_value, case.binding, case.isolation)])
        self.assertTrue(case.ledger.is_consumed(permit_value))
        self.assertTrue(permit_value.save_data_protected)
        self.assertEqual(permit_value.rom_sha256, case.rom_digest)

        # Entry preflight ran before any execution.
        self.assertEqual(case.policy.entry_checks, [case.state])

        # Per-instruction charge, compared with the budget and the published
        # count. The count is the native record boundary, not the END report.
        self.assertEqual(case.policy.charges, [1] * len(records))
        self.assertEqual(case.policy.budget.instructions, len(records))
        self.assertLessEqual(len(records), permit_value.limits.max_instructions)

        # The hard deadline was armed with the permit's limit, and the probe
        # got the matching absolute deadline.
        self.assertEqual(len(RecordingDeadline.instances), 1)
        armed = RecordingDeadline.instances[0]
        self.assertEqual(armed.seconds, case.limits.max_seconds)
        self.assertTrue(armed.armed)
        self.assertFalse(armed.exceeded)
        launch = case.probe.calls[0]
        self.assertGreater(launch["deadline"], before)
        self.assertGreater(launch["deadline"], after)
        self.assertLessEqual(launch["deadline"], after + case.limits.max_seconds)
        self.assertEqual(launch["expected_rom_sha256"], case.rom_digest)
        self.assertIsNone(launch["verified_input_fd"])

        # The parent re-check saw the consumed permit and the charged total.
        self.assertEqual(len(case.rechecked), 1)
        self.assertIs(case.rechecked[0]["permit"], permit_value)
        self.assertEqual(case.rechecked[0]["charged_total"], len(records))

        # BRAM isolation began before the probe and was re-verified after the
        # re-check; a fixed order, not just both calls somewhere.
        self.assertEqual(case.events, ["begin", "probe", "recheck", "verify_after"])
        self.assertTrue(case.isolation.begun)

    def test_envelope_refuses_an_entry_preflight_failure_before_begin(self):
        case = self.envelope_case()
        outcome = case.environment.run(
            binding=case.binding, limits=case.limits,
            state=replace(case.state, sp=0x2000), executor=case.executor)
        self.assertEqual(outcome.abort, "SP_BELOW_FLOOR")
        self.assertEqual(case.events, [])
        self.assertEqual(case.policy.charges, [])

    def test_envelope_refuses_a_binding_isolation_mismatch(self):
        # The permit and the binding agree, but the binding names another
        # environment than the permit: the permit/binding cross-check refuses
        # before a permit is consumed or any execution begins.
        case = self.envelope_case()
        diverted = replace(case.binding, environment_id="other-environment")
        outcome = case.environment.run(
            binding=diverted, limits=case.limits, state=case.state,
            executor=case.executor)
        self.assertEqual(outcome.abort, "BINDING_ENVIRONMENT_MISMATCH")
        self.assertEqual(case.consumed, [])
        self.assertEqual(case.events, [])

    def test_envelope_refuses_a_genuine_marked_executor(self):
        genuine = GenuineMarkedExecutor()
        case = self.envelope_case(executor_factory=lambda probe: genuine)
        outcome = self.run_case(case)
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertFalse(genuine.called)
        self.assertEqual(case.events, [])

    def test_envelope_refuses_process_isolation_around_the_native_executor(self):
        from refobs import process_isolation

        case = self.envelope_case(process_isolation=process_isolation.ProcessIsolation())
        outcome = self.run_case(case)
        self.assertEqual(outcome.abort, "NATIVE_PROCESS_ISOLATION_UNSUPPORTED")
        self.assertEqual(case.events, [])

    def test_envelope_deadline_interrupts_the_native_executor(self):
        case = self.envelope_case(
            limits=Limits(max_instructions=64, max_seconds=0.2),
            probe_factory=SleepingProbe)
        outcome = self.run_case(case)
        self.assertEqual(outcome.abort, "EXECUTOR_TIMEOUT")
        self.assertEqual(case.events, ["begin", "probe", "verify_after"])

    def test_envelope_refuses_an_over_budget_observation(self):
        # The observation self-reports one instruction more than the budget
        # charged: the parent re-check refuses it and no return claim survives.
        case = self.envelope_case(executor_factory=lambda probe: TamperingNativeExecutor(
            probe, lambda observation: replace(
                observation, instructions=observation.instructions + 1)))
        outcome = self.run_case(case)
        self.assertEqual(outcome.abort, "INSTRUCTION_CHARGE_MISMATCH")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])
        self.assertIn("verify_after", case.events)

    def test_envelope_refuses_a_reported_forbidden_mmio_write(self):
        # $1802/$1804/$1402/$1403 are detect-and-refuse at this HEAD: the
        # write is reported by the record and the parent's post-run re-check
        # refuses it. This is not a pre-block, and an accepted run excludes
        # the hardware page by the MPR invariant instead.
        self.assertEqual(mmio.FORBIDDEN_MMIO,
                         frozenset({0x1802, 0x1804, 0x1402, 0x1403}))
        for address in sorted(mmio.FORBIDDEN_MMIO):
            with self.subTest(address=address):
                case = self.envelope_case(
                    executor_factory=lambda probe, address=address: TamperingNativeExecutor(
                        probe, lambda observation, address=address: replace(
                            observation,
                            mmio_writes=observation.mmio_writes + ((address, 1),))))
                outcome = self.run_case(case)
                self.assertEqual(outcome.abort, "MMIO_FORBIDDEN")
                self.assertIn("probe", case.events)
                self.assertIn("recheck", case.events)
                self.assertIn("verify_after", case.events)

    def test_envelope_refuses_the_pre_blocked_vdc_writes(self):
        # ST0/ST1/ST2 are refused by the probe *before* they execute (zero-cycle
        # record, measured unchanged sentinel). The envelope then refuses the
        # recorded VDC port against the empty MMIO allowlist, so the published
        # abort is MMIO_ALLOWLIST_EMPTY -- the actual HEAD behaviour, not an
        # upgraded VDC-specific claim.
        for mode in ("vdc0", "vdc1", "vdc2"):
            with self.subTest(mode=mode):
                case = self.envelope_case(probe_mode=mode)
                outcome = self.run_case(case)
                self.assertEqual(outcome.abort, "MMIO_ALLOWLIST_EMPTY")
                run = case.probe.result
                self.assertEqual(run.end.status, "rejected")
                self.assertEqual(run.end.reason, ne.REASON_VDC_WRITE_BLOCKED)
                self.assertEqual(len(run.records), 1)
                self.assertEqual(run.records[0].cycles, 0)
                self.assertTrue(run.records[0].vdc_sentinel.unchanged)
                self.assertFalse(outcome.report["returned"])
                self.assertFalse(outcome.report["return_proven"])


if __name__ == "__main__":
    unittest.main()
