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
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))

from geargrafx_api import compile_probe  # noqa: E402
from refobs import native_executor as ne  # noqa: E402
from refobs.contract import EntryState, Limits  # noqa: E402

BIOS_BYTES = 256 * 1024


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


if __name__ == "__main__":
    unittest.main()
