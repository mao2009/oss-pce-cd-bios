"""Synthetic end-to-end verification of the $4A observation path.

Issues #1016/#84/#1297, Round 42 Lane E. One flow composes the real Round
40-41 connection modules around :class:`~refobs.envelope.ExecutionEnvelope`:
the $4A preparation plan, an environment challenge issued by a
``ChallengeIssuer``, an ephemeral Owner-signed approval loaded from the same
document shape the offline CLI writes, a permit ledger, an anchored SQLite
nonce store, provenance for a synthetic 256 KiB zero-filled BIOS and disposable
BRAM isolation. The callee is a SYNTHETIC-marked test executor; nothing
executes a reference BIOS.

Synthetic only: no ``./rom`` media, no emulator, no commercial disc. The
ephemeral Ed25519 key, the registry and the nonce databases live in a temporary
directory and are discarded. A test double is never ABI evidence, and no gate
is changed: genuine execution stays disabled and the JSR gate stays BLOCKED.
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import (  # noqa: E402
    Ed25519PrivateKey,
)

from refobs import approval, approval_file, authority, challenge, envelope  # noqa: E402
from refobs import environment, generation_anchor, isolation, nonce_store  # noqa: E402
from refobs import observation_plan, permit, provenance, runner, sanitize  # noqa: E402
from refobs.contract import EntryState, Limits, Observation, Refused  # noqa: E402
from refobs.slots.slot_4a import Slot4AAdapter  # noqa: E402

SLOT = 0x4A
ENTRY = 0xE0DE
ENVIRONMENT = "e2e-synthetic-environment"
SECRET = b"test-only-e2e-environment-secret"
CORE = "c" * 64
EXECUTOR_ID = "host-model:e2e-synthetic"
BIOS_SIZE = 256 * 1024


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def entry_state():
    """A $4A/$E0DE entry that passes the runtime's ordered preflight."""
    return EntryState(
        slot=SLOT,
        entry=ENTRY,
        a=0,
        x=0,
        y=0,
        p=0x04,
        sp=0x2100,
        mpr=(0x00, 0xF8, 0, 0, 0, 0, 0, 0),
    )


class SyntheticExecutor:
    """TEST DOUBLE: SYNTHETIC-marked callee returning a bounded observation.

    It writes only mediated work RAM, so the machine's MMIO record stays empty
    and the envelope's post-run cross-checks can pass honestly. The return kind
    is a parameter: an unproven return or an RTI is never coerced to RTS.
    """

    _refobs_executor_kind = runner.SYNTHETIC_EXECUTOR
    _refobs_executor_id = EXECUTOR_ID

    def __init__(self, *, return_kind="RTS", return_proven=True, captured=None,
                 on_call=None):
        self._return_kind = return_kind
        self._return_proven = return_proven
        self._captured = captured
        self._on_call = on_call

    def __call__(self, machine, charge, state, limits):
        if self._on_call is not None:
            self._on_call(machine, charge, state, limits)
        machine.write(0x2000, 0xA5)
        observation = Observation(
            entry=state,
            exit=replace(state, sp=state.sp - 2),
            instructions=0,
            mmio_writes=machine.mmio_writes,
            ram_delta={0x2000: 0xA5},
            bram_delta={},
            returned=True,
            return_proven=self._return_proven,
            abort=None,
            return_kind=self._return_kind,
        )
        if self._captured is not None:
            self._captured.append(observation)
        return observation


class SentinelExecutor(SyntheticExecutor):
    """TEST DOUBLE: records any call and fails the test if it is ever run."""

    def __init__(self, calls):
        super().__init__()
        self.calls = calls

    def __call__(self, machine, charge, state, limits):
        self.calls.append(True)
        raise AssertionError("sentinel executor must not run")


class LaunchChallengeGate:
    """Real challenge/response verification exposed as the envelope's gate.

    It proves an environment secret for the exact launch binding, spends the
    challenge nonce once and marks the issuance consumed. It never authorizes a
    run by itself.
    """

    def __init__(self, *, challenge_value, response, issuer, replay_store, now,
                 environment_id=ENVIRONMENT, secret=SECRET):
        self._challenge = challenge_value
        self._response = response
        self._issuer = issuer
        self._replay_store = replay_store
        self._now = now
        self._environment_id = environment_id
        self._secret = secret

    def verify(self, binding):
        return challenge.verify_for_launch(
            self._challenge,
            self._response,
            binding=binding,
            environment_id=self._environment_id,
            secret_lookup=lambda environment_id: self._secret,
            now=self._now(),
            replay_store=self._replay_store,
            issuer=self._issuer,
        )


class SyntheticMeasurementProvider:
    """TEST DOUBLE: clearly-labelled synthetic hardware measurement.

    Only ``HARDWARE_MEASUREMENT`` evidence can support CONTROLLED; the source
    name says ``synthetic`` so this is never mistaken for real hardware proof.
    """

    def __init__(self, *, environment_id=ENVIRONMENT):
        self.environment_id = environment_id
        self.calls = []

    def evidence_for(self, *, environment_id, hazard):
        self.calls.append((environment_id, hazard))
        if environment_id != self.environment_id:
            return ()
        return (
            environment.EnvironmentEvidence(
                environment_id=environment_id,
                kind=environment.HARDWARE_MEASUREMENT,
                source="synthetic-host-measurement",
                digest=hashlib.sha256(
                    ("synthetic:%s" % hazard).encode("ascii")
                ).hexdigest(),
            ),
        )


class E2EWorld:
    """Every real component of one synthetic $4A observation, in a temp dir."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.clock = FakeClock()
        self.run_id = "e2e-run-1"
        self.limits = Limits()
        self.state = entry_state()

        # The synthetic 256 KiB zero-filled BIOS is both the ROM digest and the
        # verified launch input.
        self.bios = self.directory / "synthetic-bios.bin"
        self.bios.write_bytes(b"\x00" * BIOS_SIZE)
        self.rom_sha256 = isolation.sha256_file(self.bios)

        # Disposable BRAM copy: the working image is a distinct path from the
        # original save image and both are pinned by digest.
        self.original = self.directory / "save.bram"
        self.working = self.directory / "run.bram"
        self.original.write_bytes(b"\x5a" * 512)
        self.working.write_bytes(self.original.read_bytes())
        self.bram_sha256 = isolation.sha256_file(self.working)

        self.binding = authority.ExecutionBinding(
            slot=SLOT,
            entry=ENTRY,
            run_id=self.run_id,
            rom_sha256=self.rom_sha256,
            bram_image_sha256=self.bram_sha256,
            environment_id=ENVIRONMENT,
        )

        # Ephemeral Owner key, a real registry file, and a CLI-shaped signed
        # approval document loaded through the strict adapter.
        self.private_key = Ed25519PrivateKey.generate()
        public_key = self.private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        self.key_id = "e2e-owner-key"
        self.registry = self._registry(public_key)
        self.record = self._record(public_key)
        self.signed = self._sign_and_load()
        self.record = self.signed.record

        self.anchor = generation_anchor.InMemoryAnchor()
        self.store = nonce_store.NonceStore(
            self.directory / "approval-nonces.sqlite3",
            namespace="owner-approval",
            clock=self.clock,
            anchor=self.anchor,
        )
        self.authority = approval.SignedApprovalAuthority(
            approval=self.signed,
            registry=self.registry,
            now=self.clock,
            expected_limits=self.limits,
            nonce_store=self.store,
            expected_save_data_protected=True,
            expected_executor_id=EXECUTOR_ID,
        )

        self.observation_approval = permit.ObservationApproval(
            approval_id="e2e-observation-approval-1",
            slot=SLOT,
            entry=ENTRY,
            run_id=self.run_id,
            rom_sha256=self.rom_sha256,
            bram_image_sha256=self.bram_sha256,
            limits=self.limits,
            not_after=self.clock.now + 30.0,
            save_data_protected=True,
            environment_id=ENVIRONMENT,
        )
        self.ledger = permit.PermitLedger(
            now=self.clock,
            expected_rom_sha256=self.rom_sha256,
            expected_bram_image_sha256=self.bram_sha256,
            expected_environment_id=ENVIRONMENT,
        )
        self.policy = runner.SafetyPolicy(
            self.ledger,
            self.observation_approval,
            allowlist=frozenset(),
            clock=self.clock,
        )
        self.consumed = []

        self.issuer = challenge.ChallengeIssuer()
        self.challenge = self.issuer.issue(
            environment_id=ENVIRONMENT,
            now=self.clock.now,
            ttl_seconds=10,
            binding=self.binding,
            nonce_factory=lambda size: b"\x11" * size,
        )
        self.response = challenge.EnvironmentResponder(SECRET).respond(
            self.challenge
        )
        self.challenge_replays = nonce_store.NonceStore(
            self.directory / "challenge-nonces.sqlite3",
            namespace="env-challenge",
            clock=self.clock,
        )
        self.challenge_gate = LaunchChallengeGate(
            challenge_value=self.challenge,
            response=self.response,
            issuer=self.issuer,
            replay_store=self.challenge_replays,
            now=lambda: self.clock.now + 1.0,
        )
        self.environment_provider = SyntheticMeasurementProvider()

        self.provenance = self.provenance_config()
        self.current_envelope = None

        # The $4A preparation plan and its envelope inputs. A first isolation
        # guard is begun only for ``prepare_execution``'s structural checks;
        # the run uses a fresh guard.
        preparation = observation_plan.Preparation(
            synthetic_rom_registered=True,
            bram_image_distinct_from_original=True,
            environment_pinned=True,
            executor_identity_pinned=True,
            mmio_allowlist=(),
        )
        self.plan = observation_plan.build_plan(
            entry_state=self.state,
            limits=self.limits,
            approval=self.record,
            preparation=preparation,
        )
        prepare_guard = self.isolation_guard()
        prepare_guard.begin()
        self.prepared = observation_plan.prepare_execution(
            self.plan,
            approval=self.record,
            binding=self.binding,
            limits=self.limits,
            executor_id=EXECUTOR_ID,
            adapter=Slot4AAdapter(),
            isolation=prepare_guard,
        )
        prepare_guard.verify_after()

    def _registry(self, public_key):
        path = self.directory / "owner-keys.json"
        path.write_text(json.dumps({
            "schema": approval.REGISTRY_SCHEMA,
            "keys": [{
                "key_id": self.key_id,
                "public_key": public_key.hex(),
                "not_before": self.clock.now - 10.0,
                "not_after": self.clock.now + 100.0,
            }],
        }))
        return approval.OwnerKeyRegistry.load(path)

    def _record(self, public_key):
        return approval.ApprovalRecord(
            approval_id="e2e-approval-1",
            key_id=self.key_id,
            environment_id=ENVIRONMENT,
            environment_key_fingerprint=approval.environment_key_fingerprint(
                environment_id=ENVIRONMENT,
                key_id=self.key_id,
                public_key=public_key,
            ),
            executor_id=EXECUTOR_ID,
            slot=SLOT,
            entry=ENTRY,
            run_id=self.run_id,
            rom_sha256=self.rom_sha256,
            bram_image_sha256=self.bram_sha256,
            limits=self.limits,
            save_data_protected=True,
            issued_at=self.clock.now,
            not_after=self.clock.now + 30.0,
            nonce=os.urandom(32).hex(),
        )

    def _sign_and_load(self):
        path = self.directory / "signed-approval.json"
        document = {
            "record": self.record.canonical_payload(),
            "signature": self.private_key.sign(self.record.signing_bytes()).hex(),
        }
        path.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n")
        return approval_file.load_signed_approval(path)

    def isolation_guard(self):
        return isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.bram_sha256,
            expected_image_sha256=self.bram_sha256,
        )

    def provenance_config(self, *, manifest_probe=None, registry=None):
        return {
            "manifest": provenance.ProvenanceManifest(
                schema=provenance.PROVENANCE_SCHEMA,
                probe_binary_sha256=(
                    self.rom_sha256 if manifest_probe is None else manifest_probe
                ),
                pinned_core_sha256=CORE,
                executor_id=EXECUTOR_ID,
                rom_sha256=self.rom_sha256,
                environment_id=ENVIRONMENT,
                limits_digest=provenance.limits_digest(self.limits),
            ),
            "path": self.bios,
            "registry": (
                {self.rom_sha256: "synthetic-zero-bios"}
                if registry is None else registry
            ),
            "probe_binary_sha256": self.rom_sha256,
            "pinned_core_sha256": CORE,
            "approval": self.record,
        }

    def consume(self, permit_value, **binding_values):
        self.consumed.append((permit_value, binding_values))
        self.ledger.consume(permit_value, **binding_values)

    def run(self, executor=None, **overrides):
        executor = SyntheticExecutor() if executor is None else executor
        values = dict(
            policy=self.policy,
            authority=self.authority,
            isolation=self.isolation_guard(),
            permit_binding=authority.PermitBindingCheck(now=self.clock),
            consume=self.consume,
            clock=self.clock,
            challenge=self.challenge_gate,
            environment_provider=self.environment_provider,
            environment_id=ENVIRONMENT,
            provenance=self.provenance,
            production=True,
            nonce_store=self.store,
        )
        values.update(overrides)
        self.current_envelope = envelope.ExecutionEnvelope(**values)
        return self.current_envelope.run(
            **self.prepared.envelope_kwargs(executor)
        )


class EndToEnd4ATests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.world = E2EWorld(self._tmp.name)

    def assert_abort(self, outcome, code):
        self.assertEqual(outcome.abort, sanitize.sanitize_code(code))
        self.assertEqual(outcome.report["abort"], outcome.abort)
        self.assertEqual(set(outcome.report), set(sanitize.REPORT_KEYS))

    def assert_refused_before_executor(self, code, **overrides):
        calls = []
        outcome = self.world.run(SentinelExecutor(calls), **overrides)
        self.assert_abort(outcome, code)
        self.assertEqual(calls, [])
        return outcome

    # -- the full flow ------------------------------------------------------

    def test_full_synthetic_4a_flow_runs_and_releases_its_resources(self):
        # The $4A preparation plan is fully satisfied for this run.
        self.assertEqual(self.world.plan.slot, SLOT)
        self.assertEqual(self.world.plan.entry, ENTRY)
        self.assertEqual(self.world.plan.unmet_conditions(), ())
        self.assertEqual(self.world.prepared.executor_id, EXECUTOR_ID)

        captured = []
        observed = []

        def on_call(machine, charge, state, limits):
            descriptor = self.world.current_envelope.verified_input_fd
            observed.append((descriptor, os.fstat(descriptor).st_size))

        outcome = self.world.run(
            SyntheticExecutor(captured=captured, on_call=on_call)
        )

        # Sanitized report: fixed keys and a proven RTS return.
        self.assertIsNone(outcome.abort)
        report = outcome.report
        self.assertEqual(set(report), set(sanitize.REPORT_KEYS))
        self.assertEqual(report["return_kind"], "RTS")
        self.assertTrue(report["returned"])
        self.assertTrue(report["return_proven"])
        self.assertTrue(report["exit_recorded"])
        self.assertEqual(report["mmio_writes"], 0)

        # Permit issued by the ledger and consumed exactly once.
        self.assertEqual(len(self.world.consumed), 1)
        consumed_permit, binding_values = self.world.consumed[0]
        self.assertTrue(self.world.ledger.is_consumed(consumed_permit))
        self.assertEqual(binding_values["slot"], SLOT)
        self.assertEqual(binding_values["entry"], ENTRY)
        self.assertEqual(binding_values["environment_id"], ENVIRONMENT)

        # Teardown: challenge issuance spent, Owner nonce consumed, descriptor
        # closed, BRAM original untouched.
        with self.assertRaises(Refused) as caught:
            self.world.issuer.check(self.world.challenge)
        self.assertEqual(caught.exception.code, "CHALLENGE_ISSUER_CONSUMED")
        self.assertFalse(self.world.store.consume(
            self.world.record.nonce,
            not_after=self.world.record.not_after,
            now=self.world.clock.now,
        ))
        descriptor, size = observed[0]
        self.assertEqual(size, BIOS_SIZE)
        with self.assertRaises(OSError):
            os.fstat(descriptor)
        self.assertIsNone(self.world.current_envelope.verified_input_fd)
        self.assertEqual(
            isolation.sha256_file(self.world.original),
            self.world.bram_sha256,
        )

        # Evidence generation: a fixed-key artifact only.
        artifact = observation_plan.observation_artifact(captured[0])
        self.assertEqual(set(artifact), set(observation_plan.ARTIFACT_KEYS))
        self.assertEqual(artifact["return_kind"], "RTS")
        self.assertTrue(artifact["return_proven"])
        self.assertIsNone(artifact["abort"])

    # -- refusal paths, each before the executor ----------------------------

    def test_replayed_approval_is_refused_before_the_executor(self):
        first = self.world.run(SyntheticExecutor())
        self.assertIsNone(first.abort)
        self.assert_refused_before_executor("APPROVAL_REPLAYED")

    def test_wrong_environment_is_refused_before_the_executor(self):
        self.assert_refused_before_executor(
            "ENVIRONMENT_BINDING_MISMATCH", environment_id="other-environment"
        )

    def test_provenance_digest_mismatch_is_refused_before_the_executor(self):
        self.assert_refused_before_executor(
            "PROVENANCE_PROBE_MISMATCH",
            provenance=self.world.provenance_config(manifest_probe="0" * 64),
        )

    def test_unregistered_target_is_refused_before_the_executor(self):
        self.assert_refused_before_executor(
            "PROVENANCE_TARGET_UNREGISTERED",
            provenance=self.world.provenance_config(registry=frozenset()),
        )

    def test_missing_production_gate_is_refused_before_the_executor(self):
        for overrides, code in (
            ({"challenge": None}, "CHALLENGE_REQUIRED"),
            ({"provenance": None}, "PROVENANCE_REQUIRED"),
            (
                {"environment_provider": None, "environment_id": None},
                "ENVIRONMENT_PROVIDER_UNAVAILABLE",
            ),
        ):
            with self.subTest(code=code):
                self.assert_refused_before_executor(code, **overrides)

    def test_replayed_challenge_is_refused_before_the_executor(self):
        # Spend the challenge once outside the envelope, then replay it.
        self.world.challenge_gate.verify(self.world.binding)
        self.assert_refused_before_executor("CHALLENGE_ISSUER_CONSUMED")

    # -- return-kind honesty (the executor does run) -----------------------

    def test_unproven_return_is_never_reported_as_rts(self):
        outcome = self.world.run(
            SyntheticExecutor(return_kind="RTS", return_proven=False)
        )
        self.assertIsNone(outcome.abort)
        self.assertFalse(outcome.report["return_proven"])
        self.assertEqual(outcome.report["return_kind"], "UNKNOWN")

    def test_rti_return_is_reported_as_rti_never_rts(self):
        outcome = self.world.run(
            SyntheticExecutor(return_kind="RTI", return_proven=True)
        )
        self.assertIsNone(outcome.abort)
        self.assertEqual(outcome.report["return_kind"], "RTI")
        self.assertNotEqual(outcome.report["return_kind"], "RTS")


if __name__ == "__main__":
    unittest.main()
