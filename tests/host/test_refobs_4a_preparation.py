"""Lane C $4A preparation tests: fixture, refusals and the local harness.

Synthetic only. The record streams and the example plan record are
hand-authored fixtures; no System Card BIOS is executed or read, no emulator
runs and no commercial media or ``./rom`` content is touched. A test double is
never ABI evidence, and no gate changes: genuine execution stays disabled, the
JSR gate stays BLOCKED, the ABI count stays 0/81 and nothing is DEV_CALLABLE.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import authority, envelope, isolation, local_4a_observe  # noqa: E402
from refobs import native_executor as ne  # noqa: E402
from refobs import observation_plan, permit, process_isolation as pi  # noqa: E402
from refobs import runner  # noqa: E402
from refobs.approval import ApprovalRecord  # noqa: E402
from refobs.authority import ExecutionBinding  # noqa: E402
from refobs.contract import EntryState, Limits, Permit, Refused  # noqa: E402
from refobs.slots.slot_4a import ENTRY, SLOT, Slot4AAdapter  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
RECORD_STREAMS = FIXTURES / "slot_4a_record_streams.json"
EXAMPLE_PLAN = FIXTURES / "slot_4a_observation_plan.example.json"
PERMIT_LEDGER = ROOT / "spec" / "reference_observation_permits.json"

WORK_RAM_MPR = (0x00, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)
ROM = "a" * 64
ENVIRONMENT = "host-test-environment"
SHORT = 5.0


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


def entry_state(**overrides):
    """A $4A/$E0DE entry that passes the runtime's ordered preflight."""
    fields = dict(
        slot=SLOT,
        entry=ENTRY,
        a=0,
        x=0,
        y=0,
        p=0x24,
        sp=0x2FFE,
        mpr=WORK_RAM_MPR,
    )
    fields.update(overrides)
    return EntryState(**fields)


def probe_entry_state(document):
    """The fixture's probe-view entry (8-bit S projection, not a preflight state)."""
    state = document["probe_entry_state"]
    return EntryState(
        slot=state["slot"],
        entry=int(state["entry"], 0),
        a=state["a"],
        x=state["x"],
        y=state["y"],
        p=state["p"],
        sp=state["sp"],
        mpr=tuple(state["mpr"]),
    )


class RecordStreamFixtureTests(unittest.TestCase):
    """The synthetic $4A record streams parse and map without any ABI claim."""

    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(RECORD_STREAMS.read_text())
        cls.entry = probe_entry_state(cls.document)

    def test_fixture_is_labelled_synthetic_and_hypothesis(self):
        document = self.document
        self.assertEqual(document["slot"], SLOT)
        self.assertEqual(int(document["entry"], 0), ENTRY)
        self.assertEqual(document["api_id"], "slot-4a")
        self.assertEqual(document["evidence"], "HYPOTHESIS")
        self.assertEqual(document["abi_status"], "UNKNOWN")
        self.assertIs(document["genuine_abi_verified"], False)
        self.assertIs(document["dev_callable"], False)
        self.assertIs(document["release_eligible"], False)
        self.assertEqual(document["execution"], "NOT_RUN")
        self.assertIn("Synthetic", document["provenance"])
        self.assertEqual(set(document["streams"]), {"entry", "exit", "return", "abort"})

    def test_every_stream_parses_as_a_complete_record_stream(self):
        for name, case in self.document["streams"].items():
            with self.subTest(stream=name):
                run = ne.parse_record_stream(case["text"])
                self.assertTrue(run.records)
                self.assertEqual(run.executed, len(run.records))

    def test_entry_stream_records_entry_without_exit_or_return(self):
        run = ne.parse_record_stream(self.document["streams"]["entry"]["text"])
        observation = run.to_observation(self.entry)
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertIsNone(observation.exit)
        self.assertIs(observation.returned, False)
        self.assertIs(observation.return_proven, False)
        self.assertEqual(observation.entry.slot, SLOT)
        self.assertEqual(observation.entry.entry, ENTRY)

    def test_exit_stream_captures_the_corroborated_return_state(self):
        run = ne.parse_record_stream(self.document["streams"]["exit"]["text"])
        observation = run.to_observation(self.entry)
        self.assertIsNone(observation.abort)
        self.assertIsNotNone(observation.exit)
        self.assertIs(observation.returned, True)
        self.assertIs(observation.return_proven, True)
        self.assertEqual(observation.return_kind, ne.RETURN_PROOF_RTS)
        classified = Slot4AAdapter().classify(observation)
        self.assertIs(classified["return_proven"], True)
        self.assertIs(classified["execution_safe"], True)

    def test_return_stream_without_corroboration_is_refused(self):
        run = ne.parse_record_stream(self.document["streams"]["return"]["text"])
        observation = run.to_observation(self.entry)
        self.assertEqual(observation.abort, ne.ABORT_RETURN_NOT_PROVEN)
        self.assertIsNone(observation.exit)
        self.assertIs(observation.return_proven, False)

    def test_abort_stream_is_a_fixed_policy_abort(self):
        run = ne.parse_record_stream(self.document["streams"]["abort"]["text"])
        observation = run.to_observation(self.entry)
        self.assertEqual(observation.abort, ne.ABORT_WRITE_UNATTRIBUTED)
        self.assertIsNone(observation.exit)
        classified = Slot4AAdapter().classify(observation)
        self.assertIs(classified["abort"], True)
        self.assertIs(classified["execution_safe"], False)


class GenuineSlot4ARefusalTests(unittest.TestCase):
    """A genuine-marked $4A executor is refused on every call path."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        directory = Path(self._tmp.name)
        self.original = directory / "save.bram"
        self.working = directory / "run.bram"
        self.original.write_bytes(b"0123456789")
        self.working.write_bytes(self.original.read_bytes())
        self.digest = isolation.sha256_file(self.working)
        self.clock = FakeClock()
        self.limits = Limits()
        self.ledger = permit.PermitLedger(
            now=self.clock,
            expected_rom_sha256=ROM,
            expected_bram_image_sha256=self.digest,
            expected_environment_id=ENVIRONMENT,
        )
        self.approval = permit.ObservationApproval(
            approval_id="approval-4a-refusal-1",
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=self.limits,
            not_after=self.clock.now + 30.0,
            save_data_protected=True,
            environment_id=ENVIRONMENT,
        )
        self.policy = runner.SafetyPolicy(
            self.ledger, self.approval, allowlist=frozenset(), clock=self.clock
        )
        self.binding = authority.ExecutionBinding(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            environment_id=ENVIRONMENT,
        )
        self.guard = isolation.BramIsolation(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        self.permit_binding = authority.PermitBindingCheck(now=self.clock)

    def consume(self, permit_value, **binding_values):
        self.ledger.consume(permit_value, **binding_values)

    def genuine(self, calls):
        def call(state, limits):
            calls.append(True)

        return runner.GenuineExecutor(
            call,
            charge_hook=self.policy.charge_hook,
            mmio_guard=self.policy.mmio_guard,
        )

    def test_envelope_refuses_genuine_4a_executor_before_call(self):
        calls = []
        outcome = envelope.ExecutionEnvelope(
            policy=self.policy,
            authority=_AcceptingAuthority(),
            isolation=self.guard,
            permit_binding=self.permit_binding,
            consume=self.consume,
            clock=self.clock,
        ).run(
            binding=self.binding,
            limits=self.limits,
            state=entry_state(),
            executor=self.genuine(calls),
        )
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_runner_refuses_genuine_4a_executor_before_call(self):
        calls = []
        outcome = runner.ReferenceRunner(
            self.policy,
            self.genuine(calls),
            consume=self.consume,
            isolation=self.guard,
            clock=self.clock,
        ).run(
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            rom_sha256=ROM,
            bram_image_sha256=self.digest,
            limits=self.limits,
            state=entry_state(),
        )
        self.assertEqual(outcome.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])

    def test_isolated_child_refuses_genuine_4a_executor_before_call(self):
        calls = []
        outcome = pi.ProcessIsolation().run(
            executor=self.genuine(calls),
            state=entry_state(),
            limits=Limits(max_seconds=SHORT),
        )
        self.assertEqual(outcome.abort, pi.ABORT_GENUINE_DISABLED)
        self.assertIsNone(outcome.process_group)
        self.assertEqual(calls, [])


class _AcceptingAuthority:
    """TEST DOUBLE: an approval source that only records the binding."""

    def verify(self, binding):
        self.binding = binding


class NativeSlot4ARefusalTests(unittest.TestCase):
    """The native path refuses the $4A entry and the unapproved mappings."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.directory = Path(self._tmp.name)
        self.probe_path = self.directory / "probe"
        self.probe_path.write_bytes(b"probe")
        self.cue = self.directory / "disc.cue"
        self.cue.write_text('FILE "synthetic.bin" BINARY\n')
        self.bios = self.directory / "synthetic-bios.bin"
        self.bios.write_bytes(b"\x00" * 256)
        self.limits = Limits(max_instructions=8)

    def native(self):
        return ne.NativeObservationExecutor(
            ne.NativeProbeExecutor(
                self.probe_path, self.bios, self.cue, budget=self.limits.max_instructions
            )
        )

    def permit(self):
        return Permit(
            permit_id="permit-4a-1",
            slot=SLOT,
            entry=ENTRY,
            run_id="run-1",
            not_after=2000.0,
            limits=self.limits,
            rom_sha256=ROM,
            bram_image_sha256="b" * 64,
            save_data_protected=True,
            environment_id=ENVIRONMENT,
        )

    def call(self, state):
        return self.native()(
            None, lambda instructions: None, state, self.limits, permit=self.permit()
        )

    def test_observed_4a_entry_state_is_refused_by_entry_pinning(self):
        # The sanitized S7 entry interface: A=X=Y=0, P=$07 (I flag clear), MPR1=$F8.
        state = EntryState(
            slot=SLOT,
            entry=ENTRY,
            a=0,
            x=0,
            y=0,
            p=0x07,
            sp=0x21FF,
            mpr=WORK_RAM_MPR,
        )
        with self.assertRaises(Refused) as caught:
            self.call(state)
        self.assertEqual(caught.exception.code, ne.ABORT_ENTRY_UNSUPPORTED)

    def test_backup_ram_mpr_is_refused(self):
        state = entry_state(p=0x04, sp=0x21FF, mpr=(0x00, 0xF8, 0x00, 0xF7, 0, 0, 0, 0))
        with self.assertRaises(Refused) as caught:
            self.call(state)
        self.assertEqual(caught.exception.code, ne.ABORT_BRAM_UNGUARDED)

    def test_hardware_page_mpr_is_refused(self):
        state = entry_state(p=0x04, sp=0x21FF, mpr=(0xFF, 0xF8, 0, 0, 0, 0, 0, 0))
        with self.assertRaises(Refused) as caught:
            self.call(state)
        self.assertEqual(caught.exception.code, ne.ABORT_HARDWARE_PAGE)

    def test_unregistered_non_synthetic_image_is_refused_before_launch(self):
        # A non-zero image is not in the module-constant synthetic registry. It
        # is an arbitrary fixture, not a System Card dump: nothing real is read.
        self.bios.write_bytes(b"\x02" * 256)
        with self.assertRaises(Refused) as caught:
            ne.NativeProbeExecutor(
                self.probe_path, self.bios, self.cue, budget=8
            ).run()
        self.assertEqual(caught.exception.code, ne.ABORT_INPUT_NOT_SYNTHETIC)


class LocalHarnessTests(unittest.TestCase):
    """The local harness prepares a plan and aborts before any executor call."""

    @classmethod
    def setUpClass(cls):
        cls.document = json.loads(EXAMPLE_PLAN.read_text())

    def inputs(self):
        document = self.document
        raw_state = document["entry_state"]
        state = EntryState(
            slot=raw_state["slot"],
            entry=raw_state["entry"],
            a=raw_state["a"],
            x=raw_state["x"],
            y=raw_state["y"],
            p=raw_state["p"],
            sp=raw_state["sp"],
            mpr=tuple(raw_state["mpr"]),
        )
        limits = Limits(**document["limits"])
        draft = document["approval_draft"]
        approval = ApprovalRecord(
            schema=draft["schema"],
            approval_id=draft["approval_id"],
            key_id=draft["key_id"],
            environment_id=draft["environment_id"],
            environment_key_fingerprint=draft["environment_key_fingerprint"],
            executor_id=draft["executor_id"],
            slot=draft["slot"],
            entry=draft["entry"],
            run_id=draft["run_id"],
            rom_sha256=draft["rom_sha256"],
            bram_image_sha256=draft["bram_image_sha256"],
            limits=Limits(
                max_calls=draft["limits"]["max_calls"],
                max_instructions=draft["limits"]["max_instructions"],
                max_seconds=draft["limits"]["max_seconds_ms"] / 1000,
            ),
            save_data_protected=draft["save_data_protected"],
            issued_at=draft["issued_at_ms"] / 1000,
            not_after=draft["not_after_ms"] / 1000,
            nonce=draft["nonce"],
        )
        preparation = observation_plan.Preparation(
            synthetic_rom_registered=document["preparation"]["synthetic_rom_registered"],
            bram_image_distinct_from_original=document["preparation"][
                "bram_image_distinct_from_original"
            ],
            environment_pinned=document["preparation"]["environment_pinned"],
            executor_identity_pinned=document["preparation"][
                "executor_identity_pinned"
            ],
            mmio_allowlist=tuple(document["preparation"]["mmio_allowlist"]),
        )
        return state, limits, approval, preparation

    def test_example_plan_record_matches_the_built_plan(self):
        state, limits, approval, preparation = self.inputs()
        plan = observation_plan.build_plan(
            entry_state=state,
            limits=limits,
            approval=approval,
            preparation=preparation,
        )
        self.assertEqual(plan.approval_draft, self.document["approval_draft"])
        self.assertEqual(
            [(condition.code, condition.satisfied) for condition in plan.preconditions],
            [(item["code"], item["satisfied"]) for item in self.document["preconditions"]],
        )
        binding = self.document["binding"]
        self.assertEqual(binding["slot"], plan.approval_draft["slot"])
        self.assertEqual(binding["entry"], plan.approval_draft["entry"])
        self.assertEqual(binding["run_id"], plan.approval_draft["run_id"])
        self.assertEqual(binding["environment_id"], plan.approval_draft["environment_id"])

    def test_example_record_is_not_a_permit_and_is_not_in_the_ledger(self):
        self.assertIs(self.document["not_a_permit"], True)
        self.assertNotIn("signature", self.document["approval_draft"])
        ledger = json.loads(PERMIT_LEDGER.read_text())
        self.assertEqual(ledger["permits_issued"], 0)
        self.assertEqual(ledger["slots"]["74"]["permit_state"], "NOT_ISSUED")
        self.assertIs(ledger["slots"]["74"]["release_eligible"], False)
        raw = PERMIT_LEDGER.read_text()
        self.assertNotIn(self.document["approval_draft"]["approval_id"], raw)
        self.assertNotIn(self.document["approval_draft"]["run_id"], raw)

    def test_prepare_builds_plan_binding_draft_and_artifact(self):
        state, limits, approval, preparation = self.inputs()
        prepared = local_4a_observe.prepare_local_observation(
            entry_state=state,
            limits=limits,
            approval=approval,
            preparation=preparation,
        )
        self.assertEqual((prepared.plan.slot, prepared.plan.entry), (SLOT, ENTRY))
        self.assertIsInstance(prepared.binding, ExecutionBinding)
        self.assertEqual(prepared.binding.slot, SLOT)
        self.assertEqual(prepared.binding.entry, ENTRY)
        self.assertEqual(prepared.approval_draft, self.document["approval_draft"])
        self.assertNotIn("signature", prepared.approval_draft)
        self.assertEqual(set(prepared.artifact), set(observation_plan.ARTIFACT_KEYS))
        self.assertEqual(
            prepared.artifact["abort"], "GENUINE_EXECUTION_DISABLED"
        )
        self.assertEqual(prepared.abort, "GENUINE_EXECUTION_DISABLED")
        self.assertFalse(hasattr(prepared, "permit"))
        self.assertFalse(hasattr(prepared, "executor"))

    def test_observe_aborts_before_the_sentinel_is_invoked(self):
        state, limits, approval, preparation = self.inputs()
        calls = []

        def sentinel(*args, **kwargs):
            calls.append(True)
            raise AssertionError("sentinel executor must not run")

        with self.assertRaises(Refused) as caught:
            local_4a_observe.observe(
                sentinel,
                entry_state=state,
                limits=limits,
                approval=approval,
                preparation=preparation,
            )
        self.assertEqual(caught.exception.code, "GENUINE_EXECUTION_DISABLED")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
