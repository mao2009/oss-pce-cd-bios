"""Combined integration test for PR #1307 x PR #1308 (host only).

One end-to-end scenario through :class:`refobs.envelope.ExecutionEnvelope`
composing both PRs' intents:

- #1307: a signed Ed25519 Owner approval (ephemeral TEST_ONLY key), a real
  persistent :class:`refobs.nonce_store.NonceStore`, and the structural
  ``verify_for`` entry point that binds the *actual* run values;
- #1308: the explicitly marked native record-stream executor with its
  synthetic-only BIOS registry, private memfd, instruction budget, BRAM
  isolation guard and RETURN proof.

Synthetic BIOS/CD only. The pinned-core probe is not launched here: a local
script stands in for it and emits the exact record stream the pinned probe
emits, so the whole native adapter (strict parsing, registry, memfd, budget,
return corroboration) is exercised on the host. The real pinned-core probe is
covered by ``tests/integration/test_173_native_executor.py``.

The record-stream fixtures mirror ``test_refobs_native_executor`` deliberately:
this module stays self-contained so a change here cannot silently weaken that
module's fixtures.
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import approval as approval_mod  # noqa: E402
from refobs import (  # noqa: E402
    authority,
    budget as budget_mod,
    envelope,
    isolation,
    native_executor as ne,
    nonce_store,
    permit,
    provenance,
    runner,
    sanitize,
)
from refobs.contract import EntryState, Limits, Refused  # noqa: E402

NOW = 1000.0
SLOT = ne.SLOT_1E
ENTRY = 0xE000 + 3 * ne.SLOT_1E
RUN_ID = "run-1"
ENVIRONMENT = "combined-1307-1308"
EXECUTOR = ne.NATIVE_EXECUTOR_ID
KEY_ID = "test-only-owner-key"
NONCE = "c" * 64
MPR = [0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
MEMFD_SEALING = (
    hasattr(os, "memfd_create")
    and getattr(provenance, "_F_ADD_SEALS", None) is not None
)


class FixedClock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


def entry_state(**overrides):
    values = dict(slot=SLOT, entry=ENTRY, a=0, x=0, y=0, p=0x04, sp=0x21FF,
                  mpr=tuple(MPR))
    values.update(overrides)
    return EntryState(**values)


# -- record-stream fixtures (same shape as test_refobs_native_executor) ------

def cap(*, instruction_step=True, write_trace=True, return_proof=True,
        max_instructions=64, max_record_bytes=ne.MAX_RECORD_BYTES):
    return ("CAP {\"schema\":\"%s\",\"instruction_step\":%s,\"write_trace\":%s,"
            "\"return_proof\":%s,\"max_instructions\":%d,\"max_record_bytes\":%d}"
            % (ne.NATIVE_SCHEMA, str(instruction_step).lower(),
               str(write_trace).lower(), str(return_proof).lower(),
               max_instructions, max_record_bytes))


def start(**overrides):
    values = dict(pc=ne.GUEST_BASE, sp=0xFF, a=0, x=0, y=0, p=0x04, mpr=MPR)
    values.update(overrides)
    return ("START {\"pc\":%d,\"sp\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,\"mpr\":%s}"
            % (values["pc"], values["sp"], values["a"], values["x"],
               values["y"], values["p"], values["mpr"]))


def rec(seq, *, pc=0x3E00, sp=0xFF, sp_in=None, a=0, x=0, y=0, p=0x04, mpr=None,
        cycles=4, opcode=0xA9, rts=False, rts_target=None, mpr_changed=False,
        writes=()):
    return ("REC {\"seq\":%d,\"pc\":%d,\"sp\":%d,\"sp_in\":%d,\"a\":%d,\"x\":%d,\"y\":%d,\"p\":%d,"
            "\"mpr\":%s,\"cycles\":%d,\"opcode\":%d,\"rts\":%s,"
            "\"rts_target\":%s,\"mpr_changed\":%s,\"writes\":[%s]}"
            % (seq, pc, sp, sp if sp_in is None else sp_in, a, x, y, p,
               mpr or MPR, cycles, opcode, str(rts).lower(),
               "null" if rts_target is None else str(rts_target),
               str(mpr_changed).lower(), ",".join(writes)))


def write(addr, width=1, value=0x5A, kind="memory"):
    return ("{\"addr\":%s,\"width\":%s,\"value\":%s,\"kind\":\"%s\"}"
            % ("null" if addr is None else addr,
               "null" if width is None else width,
               "null" if value is None else value, kind))


def end(*, status="ok", reason="", instructions=2, cycles=8,
        return_proven=True, return_pc=0x3E08, writes=0,
        allow_start=ne.ALLOW_START, allow_end=ne.ALLOW_END,
        mpr_changed=False, hardware_page_reachable=False):
    return ("END {\"status\":\"%s\",\"reason\":\"%s\",\"instructions\":%d,"
            "\"cycles\":%d,\"return_proven\":%s,\"return_pc\":%s,\"writes\":%d,"
            "\"allow_start\":%d,\"allow_end\":%d,\"mpr_changed\":%s,"
            "\"hardware_page_reachable\":%s}"
            % (status, reason, instructions, cycles,
               str(return_proven).lower(),
               "null" if return_pc is None else return_pc, writes,
               allow_start, allow_end, str(mpr_changed).lower(),
               str(hardware_page_reachable).lower()))


def returned_stream(max_instructions=8):
    rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True, rts_target=0x3E08,
              opcode=0x60,
              writes=[write(0x21FE, value=0x07), write(0x21FF, value=0x3E)])
    after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
    return "\n".join([cap(max_instructions=max_instructions), start(), rts, after,
                      end(instructions=2, cycles=8, writes=2,
                          return_proven=True, return_pc=0x3E08)]) + "\n"


class RecordingNonceStore:
    """Wraps the real persistent store so a test can see whether it was reached."""

    def __init__(self, store):
        self.store = store
        self.calls = []

    def consume(self, nonce, *, not_after, now=None):
        self.calls.append(nonce)
        return self.store.consume(nonce, not_after=not_after, now=now)


class CombinedEnvelopeTests(unittest.TestCase):
    """Owner approval + nonce + permit + native executor through one envelope."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.clock = FixedClock()
        self.limits = Limits(max_calls=1, max_instructions=8, max_seconds=30.0)

        self.original = self.tmp / "save.bram"
        self.working = self.tmp / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(b"0123456789")
        self.bram_digest = isolation.sha256_file(self.working)

        self.bios = self.tmp / "synthetic-bios.pce"
        self.bios.write_bytes(bytes(256))
        self.cue = self.tmp / "synthetic.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')
        self.sentinel = self.tmp / "launched"

        self.entry = entry_state()

        # TEST_ONLY ephemeral key: never stored, never an Owner key.
        self.private_key = Ed25519PrivateKey.generate()
        self.public_key = self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.registry = approval_mod.OwnerKeyRegistry([
            approval_mod.OwnerKey(
                key_id=KEY_ID, public_key=self.public_key,
                not_before=0, not_after=NOW + 1000,
            )
        ])
        self.store = RecordingNonceStore(nonce_store.NonceStore(
            self.tmp / "nonces.sqlite3", namespace="combined-test",
            clock=self.clock,
        ))

    # -- builders -----------------------------------------------------------

    def fingerprint(self, environment_id=ENVIRONMENT):
        return approval_mod.environment_key_fingerprint(
            environment_id=environment_id, key_id=KEY_ID,
            public_key=self.public_key)

    def signed(self, *, limits=None, executor_id=EXECUTOR, rom_sha256=None,
               bram_sha256=None, nonce=NONCE, environment_id=ENVIRONMENT):
        record = approval_mod.ApprovalRecord(
            approval_id="combined-approval",
            key_id=KEY_ID,
            environment_id=environment_id,
            environment_key_fingerprint=self.fingerprint(environment_id),
            executor_id=executor_id,
            slot=SLOT,
            entry=ENTRY,
            run_id=RUN_ID,
            rom_sha256=rom_sha256 or isolation.sha256_file(self.bios),
            bram_image_sha256=bram_sha256 or self.bram_digest,
            limits=limits or self.limits,
            save_data_protected=True,
            issued_at=NOW - 10,
            not_after=NOW + 30,
            nonce=nonce,
        )
        return approval_mod.SignedApproval(
            record=record,
            signature=self.private_key.sign(record.signing_bytes()).hex(),
        )

    def probe(self, *, bios=None, budget=8, stream=None, read_bios_to=None):
        """A script stand-in for the pinned probe that records every launch.

        With ``read_bios_to`` it also records the exact bytes it reads from its
        BIOS argument (``argv[1]``), so a test can tell which image executed.
        """
        script = self.tmp / "probe.py"
        read = ""
        if read_bios_to is not None:
            read = ("open(%r, 'wb').write(open(sys.argv[1], 'rb').read())\n"
                    % str(read_bios_to))
        body = (
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "open(%r, 'a').write('x')\n"
            "%s"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n"
            % (str(self.sentinel), read,
               stream or returned_stream(max_instructions=budget))
        )
        script.write_text(body)
        script.chmod(script.stat().st_mode | 0o100)
        return script

    def launches(self):
        return len(self.sentinel.read_text()) if self.sentinel.exists() else 0

    def provenance_config(self, *, signed, limits=None, path=None):
        """A provenance configuration binding the launch input actually used.

        The BIOS descriptor is the native launch input, so the manifest, the
        registry and the verified path all describe the BIOS digest.
        """
        limits = self.limits if limits is None else limits
        path = self.bios if path is None else path
        digest = isolation.sha256_file(path)
        core = "e" * 64
        manifest = provenance.ProvenanceManifest(
            schema=provenance.PROVENANCE_SCHEMA,
            probe_binary_sha256=digest,
            pinned_core_sha256=core,
            executor_id=EXECUTOR,
            rom_sha256=digest,
            environment_id=ENVIRONMENT,
            limits_digest=provenance.limits_digest(limits),
        )
        return {
            "manifest": manifest,
            "path": path,
            "registry": {digest: "reviewed"},
            "probe_binary_sha256": digest,
            "pinned_core_sha256": core,
            "approval": signed.record,
        }

    def synthetic_memfd(self, data=None):
        """A private descriptor holding a synthetic BIOS-sized image."""
        data = bytes(256) if data is None else data
        descriptor = os.memfd_create(
            "verified-input-test", getattr(os, "MFD_ALLOW_SEALING", 0))
        os.write(descriptor, data)
        os.lseek(descriptor, 0, os.SEEK_SET)
        return descriptor

    def run_envelope(self, *, signed=None, limits=None, probe_bios=None,
                     probe_budget=None, budget_factory=None, stream=None,
                     probe_script=None, isolation_guard=None,
                     provenance_config=None, native_executor=None):
        limits = limits or self.limits
        probe_bios = probe_bios or self.bios
        rom_sha256 = isolation.sha256_file(probe_bios)
        signed = signed or self.signed(limits=limits, rom_sha256=rom_sha256)
        ledger = permit.PermitLedger(
            now=self.clock,
            expected_rom_sha256=rom_sha256,
            expected_bram_image_sha256=self.bram_digest,
            expected_environment_id=ENVIRONMENT,
        )
        policy_approval = permit.ObservationApproval(
            approval_id="combined-permit-approval",
            slot=SLOT, entry=ENTRY, run_id=RUN_ID,
            rom_sha256=rom_sha256, bram_image_sha256=self.bram_digest,
            limits=limits, not_after=NOW + 30, save_data_protected=True,
            environment_id=ENVIRONMENT,
        )
        policy = runner.SafetyPolicy(
            ledger, policy_approval, clock=self.clock,
            budget_factory=budget_factory or budget_mod.Budget,
        )
        approval_authority = approval_mod.SignedApprovalAuthority(
            approval=signed,
            registry=self.registry,
            now=self.clock,
            expected_limits=limits,
            nonce_store=self.store,
        )
        binding = authority.ExecutionBinding(
            slot=SLOT, entry=ENTRY, run_id=RUN_ID,
            rom_sha256=rom_sha256, bram_image_sha256=self.bram_digest,
            environment_id=ENVIRONMENT,
        )
        script = probe_script or self.probe(
            budget=probe_budget or limits.max_instructions, stream=stream)
        native = native_executor or ne.NativeObservationExecutor(ne.NativeProbeExecutor(
            script, probe_bios, self.cue,
            budget=probe_budget or limits.max_instructions, timeout_s=30,
        ))
        guard = isolation_guard or isolation.BramIsolation(
            self.original, self.working,
            expected_original_sha256=self.bram_digest,
            expected_image_sha256=self.bram_digest,
        )
        gates = {}
        if provenance_config is not None:
            gates["provenance"] = provenance_config
        environment = envelope.ExecutionEnvelope(
            policy=policy,
            authority=approval_authority,
            isolation=guard,
            permit_binding=authority.PermitBindingCheck(now=self.clock),
            consume=lambda value, **bindings: ledger.consume(value, **bindings),
            clock=self.clock,
            **gates,
        )
        return environment.run(
            binding=binding, limits=limits, state=self.entry, executor=native
        )

    def assert_sanitized(self, outcome):
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))
        for key, value in outcome.report.items():
            if key == "abort":
                self.assertTrue(value is None or (
                    isinstance(value, str) and value.isupper()), "bad abort token")
                continue
            if key == "return_kind":
                self.assertIn(value, ("RTS", "RTI", "UNKNOWN"),
                              "bad return kind token")
                continue
            self.assertIn(type(value), (bool, int),
                          "%s leaked a non-count value" % key)
        self.assertEqual(outcome.abort, outcome.report["abort"])

    def assert_refused(self, outcome, code):
        self.assertEqual(outcome.abort, sanitize.sanitize_code(code))
        self.assertIsNotNone(outcome.abort)
        self.assert_sanitized(outcome)

    # -- positive scenario --------------------------------------------------

    def test_approved_native_run_end_to_end(self):
        outcome = self.run_envelope()

        self.assertIsNone(outcome.abort)
        self.assert_sanitized(outcome)
        self.assertTrue(outcome.report["returned"])
        self.assertTrue(outcome.report["return_proven"])
        self.assertTrue(outcome.report["exit_recorded"])
        self.assertEqual(outcome.report["instructions"], 2)
        self.assertEqual(outcome.report["ram_delta_bytes"], 2)
        self.assertEqual(outcome.report["mmio_writes"], 0)
        self.assertEqual(outcome.report["bram_delta_bytes"], 0)

        # The signed approval's nonce was consumed exactly once, through the
        # real persistent store.
        self.assertEqual(self.store.calls, [NONCE])
        self.assertFalse(self.store.store.consume(
            NONCE, not_after=NOW + 30, now=NOW))

        # The BRAM isolation guard left the original save image untouched.
        self.assertEqual(self.original.read_bytes(), b"0123456789")
        self.assertEqual(self.launches(), 1)

    # -- R-02: the verified descriptor is the executed launch input ---------

    @unittest.skipUnless(MEMFD_SEALING, "memfd sealing is unavailable")
    def test_verified_descriptor_executes_after_the_bios_path_is_replaced(self):
        observed = self.tmp / "observed.bin"
        script = self.probe(read_bios_to=observed)
        original = self.bios.read_bytes()
        replacement = b"\x07" * 256

        class SwappingNative(ne.NativeObservationExecutor):
            verified_input_fd = None

            def __call__(self, machine, charge, state, limits, permit=None,
                         deadline=None, verified_input_fd=None):
                type(self).verified_input_fd = verified_input_fd
                # The provenance descriptor is already open and sealed: replace
                # the path now. A re-open would execute the replacement.
                self.probe.bios.write_bytes(replacement)
                return super().__call__(
                    machine, charge, state, limits, permit=permit,
                    deadline=deadline, verified_input_fd=verified_input_fd)

        signed = self.signed()
        native = SwappingNative(ne.NativeProbeExecutor(
            script, self.bios, self.cue,
            budget=self.limits.max_instructions, timeout_s=30))
        outcome = self.run_envelope(
            signed=signed,
            probe_script=script,
            native_executor=native,
            provenance_config=self.provenance_config(signed=signed),
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(observed.read_bytes(), original)
        self.assertNotEqual(observed.read_bytes(), replacement)
        descriptor = SwappingNative.verified_input_fd
        self.assertIsNotNone(descriptor)
        # The envelope closed the descriptor when the run finished.
        with self.assertRaises(OSError):
            os.fstat(descriptor)

    def test_preverified_descriptor_with_a_different_digest_is_refused(self):
        descriptor = self.synthetic_memfd()
        try:
            executor = ne.NativeProbeExecutor(
                self.probe(), self.bios, self.cue, budget=8, timeout_s=30)
            with self.assertRaises(Refused) as caught:
                executor.run(
                    expected_rom_sha256="0" * 64,
                    verified_input_fd=descriptor,
                )
            self.assertEqual(caught.exception.code, ne.ABORT_ROM_MISMATCH)
            # Refusing never closes a caller-owned descriptor.
            os.fstat(descriptor)
            self.assertEqual(self.launches(), 0)
        finally:
            os.close(descriptor)

    def test_preverified_non_synthetic_descriptor_is_refused(self):
        descriptor = self.synthetic_memfd(b"\x01" * 256)
        try:
            executor = ne.NativeProbeExecutor(
                self.probe(), self.bios, self.cue, budget=8, timeout_s=30)
            with self.assertRaises(Refused) as caught:
                executor.run(verified_input_fd=descriptor)
            self.assertEqual(caught.exception.code, ne.ABORT_INPUT_NOT_SYNTHETIC)
            os.fstat(descriptor)
            self.assertEqual(self.launches(), 0)
        finally:
            os.close(descriptor)

    def test_closed_preverified_descriptor_is_refused(self):
        descriptor = self.synthetic_memfd()
        os.close(descriptor)
        executor = ne.NativeProbeExecutor(
            self.probe(), self.bios, self.cue, budget=8, timeout_s=30)
        with self.assertRaises(Refused) as caught:
            executor.run(verified_input_fd=descriptor)
        self.assertEqual(caught.exception.code, ne.ABORT_ROM_UNAVAILABLE)
        self.assertEqual(self.launches(), 0)

    # -- negatives ----------------------------------------------------------

    def test_approval_for_another_executor_identity_is_refused(self):
        outcome = self.run_envelope(
            signed=self.signed(executor_id="native-probe:other"))
        self.assert_refused(outcome, "APPROVAL_EXECUTOR_MISMATCH")
        # The identity check runs before the nonce is spent and before launch.
        self.assertEqual(self.store.calls, [])
        self.assertEqual(self.launches(), 0)

    def test_approval_limits_wider_than_the_run_are_refused(self):
        wider = Limits(max_calls=1, max_instructions=16, max_seconds=30.0)
        outcome = self.run_envelope(signed=self.signed(limits=wider))
        self.assert_refused(outcome, "APPROVAL_LIMITS_MISMATCH")
        self.assertEqual(self.store.calls, [])
        self.assertEqual(self.launches(), 0)

    def test_non_synthetic_bios_through_the_native_path_is_refused(self):
        non_synthetic = self.tmp / "non-synthetic.pce"
        non_synthetic.write_bytes(b"\x01" * 256)
        outcome = self.run_envelope(probe_bios=non_synthetic)
        self.assert_refused(outcome, ne.ABORT_INPUT_NOT_SYNTHETIC)
        self.assertFalse(outcome.report["returned"])
        self.assertEqual(self.launches(), 0)

    def test_replayed_approval_is_refused(self):
        signed = self.signed()
        first = self.run_envelope(signed=signed)
        self.assertIsNone(first.abort)
        self.assertEqual(self.launches(), 1)

        second = self.run_envelope(signed=signed)
        self.assert_refused(second, "APPROVAL_REPLAYED")
        self.assertEqual(self.store.calls, [NONCE, NONCE])
        self.assertEqual(self.launches(), 1)

    def test_native_budget_wider_than_the_permit_is_refused_before_launch(self):
        # The probe would be allowed to execute past the approved budget.
        outcome = self.run_envelope(probe_budget=self.limits.max_instructions + 1)
        self.assert_refused(outcome, ne.ABORT_BUDGET_MISMATCH)
        self.assertEqual(self.launches(), 0)

    def test_native_budget_overrun_is_refused_at_the_boundary(self):
        # The policy budget is the enforcement point for native instructions.
        # An overrun is only observable once instructions were charged, so the
        # probe stand-in necessarily runs once here; the run is still refused
        # and no observation is accepted.
        def one_instruction_budget(limits, clock):
            return budget_mod.Budget(
                Limits(max_calls=1, max_instructions=1, max_seconds=30.0),
                clock=clock,
            )

        outcome = self.run_envelope(budget_factory=one_instruction_budget)
        self.assert_refused(outcome, "BUDGET_INSTRUCTIONS")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])
        self.assertEqual(self.launches(), 1)

    def slow_probe(self, *, seconds=1.5):
        # Mirrors the probe's own kernel deadline so the test is not a measure
        # of parent scheduling under CI load.
        script = self.tmp / "slow-probe.py"
        done = self.tmp / "slow-probe.done"
        script.write_text(
            "#!/usr/bin/env python3\n"
            "import os, signal, sys, time\n"
            "open(%r, 'a').write('x')\n"
            "deadline = os.environ.get('REFORS_DEADLINE_NS')\n"
            "if deadline:\n"
            "    signal.signal(signal.SIGALRM, signal.SIG_DFL)\n"
            "    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGALRM})\n"
            "    signal.setitimer(signal.ITIMER_REAL,\n"
            "        max(int(deadline) / 1e9 - time.monotonic(), 1e-6))\n"
            "time.sleep(%r)\n"
            "open(%r, 'w').write('done')\n"
            "for line in %r.splitlines():\n"
            "    print(line, file=sys.stderr)\n"
            % (str(self.sentinel), seconds, str(done),
               returned_stream(max_instructions=8))
        )
        script.chmod(script.stat().st_mode | 0o100)
        return script

    def test_permit_deadline_stops_the_native_run(self):
        limits = Limits(max_calls=1, max_instructions=8, max_seconds=0.2)
        signed = self.signed(limits=limits)
        outcome = self.run_envelope(
            signed=signed, limits=limits, probe_script=self.slow_probe())
        self.assert_refused(outcome, "EXECUTOR_TIMEOUT")
        # The probe wants 1.5 s and would write this marker on completion. The
        # abort code and the absent marker prove enforcement; wall-clock is not
        # asserted because the parent may be descheduled after the child stop.
        self.assertFalse((self.tmp / "slow-probe.done").exists())
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])
        self.assertEqual(self.launches(), 1)

    def test_bram_protection_condition_is_checked(self):
        # The same path is not a disposable copy, so the derived save-data
        # condition is false and the signed approval (which claims true) is
        # refused before any launch.
        guard = isolation.BramIsolation(
            self.original, self.original,
            expected_original_sha256=self.bram_digest,
            expected_image_sha256=self.bram_digest,
        )
        outcome = self.run_envelope(isolation_guard=guard)
        self.assert_refused(outcome, "APPROVAL_SAVE_DATA_MISMATCH")
        self.assertEqual(self.launches(), 0)

    def test_return_proof_and_sanitize_consistency(self):
        rts = rec(1, pc=0x3E15, sp=0xFF, sp_in=0xFD, rts=True,
                  rts_target=0x3E08, opcode=0x60)
        after = rec(2, pc=0x3E08, sp=0xFF, sp_in=0xFF, cycles=4)
        stream = "\n".join([
            cap(max_instructions=8), start(), rts, after,
            end(instructions=2, cycles=8, return_proven=False,
                return_pc=None),
        ]) + "\n"
        outcome = self.run_envelope(stream=stream)
        self.assert_refused(outcome, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_faked_return_claim_is_refused_and_sanitized(self):
        stream = "\n".join([
            cap(max_instructions=8), start(), rec(1, cycles=4),
            end(instructions=1, cycles=4, return_proven=True,
                return_pc=0x3E08),
        ]) + "\n"
        outcome = self.run_envelope(stream=stream)
        self.assert_refused(outcome, "EXECUTOR_EXCEPTION")
        self.assertFalse(outcome.report["returned"])
        self.assertFalse(outcome.report["return_proven"])

    def test_missing_permit_is_refused(self):
        native = ne.NativeObservationExecutor(ne.NativeProbeExecutor(
            self.probe(), self.bios, self.cue, budget=8, timeout_s=30))
        with self.assertRaises(Refused) as caught:
            native(None, lambda instructions=1: None, self.entry, self.limits)
        self.assertEqual(caught.exception.code, "PERMIT_MALFORMED")
        self.assertEqual(self.launches(), 0)


if __name__ == "__main__":
    unittest.main()
