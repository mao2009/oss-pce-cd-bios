"""Host-model tests for the $4A observation preparation plan (Lane K).

Synthetic fixtures only. These tests build a plan, exercise every precondition,
round-trip the unsigned approval draft and reduce synthetic observations to
sanitized artifacts. No reference BIOS is executed, no ROM or media is read and
no ABI behavior is claimed.
"""
import sys
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import observation_plan as OP  # noqa: E402
from refobs.approval import ApprovalRecord  # noqa: E402
from refobs.authority import ExecutionBinding  # noqa: E402
from refobs.contract import EntryState, Limits, Observation, Refused  # noqa: E402
from refobs.slots.slot_4a import ENTRY, SLOT, Slot4AAdapter  # noqa: E402

WORK_RAM_MPR = (0xFF, 0xF8, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00)


def make_entry_state(**overrides):
    fields = {
        "slot": SLOT,
        "entry": ENTRY,
        "a": 0x11,
        "x": 0x22,
        "y": 0x33,
        "p": 0x24,  # IRQ mask (bit 2) set
        "sp": 0x2FFE,
        "mpr": WORK_RAM_MPR,
    }
    fields.update(overrides)
    return EntryState(**fields)


def make_limits(**overrides):
    fields = {"max_calls": 1, "max_instructions": 1000, "max_seconds": 30.0}
    fields.update(overrides)
    return Limits(**fields)


def make_approval(**overrides):
    fields = {
        "approval_id": "approval-4a-1",
        "key_id": "owner-key-1",
        "environment_id": "host-test-environment",
        "environment_key_fingerprint": "c" * 64,
        "executor_id": "host-model.synthetic-test",
        "slot": SLOT,
        "entry": ENTRY,
        "run_id": "run-4a-1",
        "rom_sha256": "a" * 64,
        "bram_image_sha256": "b" * 64,
        "limits": make_limits(),
        "save_data_protected": True,
        "issued_at": 1000.0,
        "not_after": 1300.0,
        "nonce": "1" * 64,
    }
    fields.update(overrides)
    return ApprovalRecord(**fields)


def make_preparation(**overrides):
    fields = {
        "synthetic_rom_registered": True,
        "bram_image_distinct_from_original": True,
        "environment_pinned": True,
        "executor_identity_pinned": True,
        "mmio_allowlist": (),
    }
    fields.update(overrides)
    return OP.Preparation(**fields)


def make_plan(**overrides):
    fields = {
        "entry_state": make_entry_state(),
        "limits": make_limits(),
        "approval": make_approval(),
        "preparation": make_preparation(),
    }
    fields.update(overrides)
    return OP.build_plan(**fields)


def make_binding(**overrides):
    fields = {
        "slot": SLOT,
        "entry": ENTRY,
        "run_id": "run-4a-1",
        "rom_sha256": "a" * 64,
        "bram_image_sha256": "b" * 64,
        "environment_id": "host-test-environment",
    }
    fields.update(overrides)
    return ExecutionBinding(**fields)


class FakeIsolation:
    """Inspectable BRAM guard stand-in: preparation only reads its facts."""

    def __init__(self, *, begun=True, original_path="/tmp/original.bram",
                 working_path="/tmp/working.bram",
                 expected_original_sha256="d" * 64,
                 expected_image_sha256="b" * 64):
        self.begun = begun
        self.original_path = original_path
        self.working_path = working_path
        self.expected_original_sha256 = expected_original_sha256
        self.expected_image_sha256 = expected_image_sha256


class SyntheticExecutor:
    """Synthetic executor: records its calls and returns a synthetic observation."""

    _refobs_executor_id = "host-model.synthetic-test"

    def __init__(self):
        self.calls = []

    def __call__(self, state, limits):
        self.calls.append((state, limits))
        return make_observation(entry=state, exit=state)


class EnvelopeDouble:
    """Duck-typed stand-in exposing only ExecutionEnvelope.run's keywords."""

    def run(self, *, binding, limits, state, executor):
        return executor(state, limits)


def make_prepared(**overrides):
    fields = {
        "plan": make_plan(),
        "approval": make_approval(),
        "binding": make_binding(),
        "limits": make_limits(),
        "executor_id": "host-model.synthetic-test",
        "adapter": Slot4AAdapter(),
        "isolation": FakeIsolation(),
    }
    fields.update(overrides)
    return OP.prepare_execution(**fields)


def make_observation(**overrides):
    fields = {
        "entry": make_entry_state(),
        "exit": make_entry_state(),
        "instructions": 12,
        "mmio_writes": (),
        "ram_delta": {0x2000: 2, 0x2001: 1},
        "bram_delta": {},
        "returned": True,
        "return_proven": False,
        "abort": None,
    }
    fields.update(overrides)
    return Observation(**fields)


def record_from_draft(draft):
    """Rebuild the unsigned ApprovalRecord from its canonical payload."""
    limits = draft["limits"]
    return ApprovalRecord(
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
            max_calls=limits["max_calls"],
            max_instructions=limits["max_instructions"],
            max_seconds=limits["max_seconds_ms"] / 1000,
        ),
        save_data_protected=draft["save_data_protected"],
        issued_at=draft["issued_at_ms"] / 1000,
        not_after=draft["not_after_ms"] / 1000,
        nonce=draft["nonce"],
    )


class PlanBuildTests(unittest.TestCase):
    def test_plan_builds_with_fixed_target_and_all_conditions_met(self):
        plan = make_plan()
        self.assertIsInstance(plan, OP.ObservationPlan)
        self.assertEqual((plan.slot, plan.entry, plan.api_id), (SLOT, ENTRY, "slot-4a"))
        self.assertEqual(plan.entry_state, make_entry_state())
        self.assertEqual(plan.limits, make_limits())
        self.assertEqual(plan.unmet_conditions(), ())
        self.assertIsInstance(plan.preconditions, tuple)
        self.assertEqual(
            tuple(condition.code for condition in plan.preconditions),
            OP.PRECONDITION_CODES,
        )
        for condition in plan.preconditions:
            self.assertIsInstance(condition, OP.Precondition)
            self.assertIs(condition.satisfied, True)

    def test_plan_is_frozen(self):
        plan = make_plan()
        with self.assertRaises(FrozenInstanceError):
            plan.slot = 2
        with self.assertRaises(FrozenInstanceError):
            plan.preconditions = ()
        with self.assertRaises(FrozenInstanceError):
            plan.preconditions[0].satisfied = False

    def test_approval_draft_is_canonical_payload_without_signature(self):
        approval = make_approval()
        plan = make_plan(approval=approval)
        self.assertEqual(plan.approval_draft, approval.canonical_payload())
        self.assertEqual(
            set(plan.approval_draft), set(approval.canonical_payload())
        )
        self.assertNotIn("signature", plan.approval_draft)

    def test_plan_holds_no_executor_or_permission(self):
        plan = make_plan()
        for value in vars(plan).values():
            self.assertNotIsInstance(value, OP.Observation)
        self.assertFalse(hasattr(plan, "executor"))
        self.assertFalse(hasattr(plan, "permit"))
        self.assertFalse(hasattr(plan, "allowed"))


class PreconditionTests(unittest.TestCase):
    def test_each_missing_precondition_is_reported(self):
        cases = {
            "SYNTHETIC_ROM_TARGET_REGISTERED": {
                "preparation": make_preparation(synthetic_rom_registered=False)
            },
            "DISPOSABLE_BRAM_IMAGE_DISTINCT": {
                "preparation": make_preparation(
                    bram_image_distinct_from_original=False
                )
            },
            "SAVE_DATA_PROTECTED": {
                "approval": make_approval(save_data_protected=False)
            },
            "ENVIRONMENT_PINNED": {
                "preparation": make_preparation(environment_pinned=False)
            },
            "EXECUTOR_IDENTITY_PINNED": {
                "preparation": make_preparation(executor_identity_pinned=False)
            },
            "MMIO_ALLOWLIST_EMPTY": {
                "preparation": make_preparation(mmio_allowlist=(0x1802,))
            },
            "SLOT_ENTRY_MATCH_ADAPTER": {
                "approval": make_approval(slot=2, entry=0xE006)
            },
        }
        self.assertEqual(set(cases), set(OP.PRECONDITION_CODES) - {
            "SLOT_4A_ADAPTER_AVAILABLE"
        })
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assertEqual(make_plan(**overrides).unmet_conditions(), (code,))

    def test_unavailable_adapter_is_reported(self):
        class UnavailableAdapter:
            slot = SLOT
            entry = ENTRY
            api_id = "slot-other"

            def input_domain(self):
                return {}

            def validate_inputs(self, values):
                return {}

            def classify(self, observation):
                return {}

        with mock.patch.object(OP, "Slot4AAdapter", UnavailableAdapter):
            plan = make_plan()
        self.assertEqual(plan.unmet_conditions(), ("SLOT_4A_ADAPTER_AVAILABLE",))

    def test_adapter_without_required_method_is_unavailable(self):
        class MissingClassify:
            slot = SLOT
            entry = ENTRY
            api_id = "slot-4a"

            def input_domain(self):
                return {}

            def validate_inputs(self, values):
                return {}

        with mock.patch.object(OP, "Slot4AAdapter", MissingClassify):
            plan = make_plan()
        self.assertEqual(plan.unmet_conditions(), ("SLOT_4A_ADAPTER_AVAILABLE",))

    def test_non_empty_allowlist_is_unmet(self):
        for allowlist in ((0x1000,), [0x1802], {0x1402}, frozenset({0x1403})):
            with self.subTest(allowlist=allowlist):
                plan = make_plan(
                    preparation=make_preparation(mmio_allowlist=allowlist)
                )
                self.assertEqual(plan.unmet_conditions(), ("MMIO_ALLOWLIST_EMPTY",))

    def test_malformed_allowlist_is_unmet_not_accepted(self):
        for allowlist in (None, "0x1000", 3, object()):
            with self.subTest(allowlist=allowlist):
                plan = make_plan(
                    preparation=make_preparation(mmio_allowlist=allowlist)
                )
                self.assertEqual(plan.unmet_conditions(), ("MMIO_ALLOWLIST_EMPTY",))

    def test_truthy_non_bool_fact_does_not_satisfy(self):
        for value in (1, "yes", [True]):
            with self.subTest(value=value):
                plan = make_plan(
                    preparation=make_preparation(synthetic_rom_registered=value)
                )
                self.assertEqual(
                    plan.unmet_conditions(), ("SYNTHETIC_ROM_TARGET_REGISTERED",)
                )


class EntryAndLimitsValidationTests(unittest.TestCase):
    def assert_refused(self, code, **overrides):
        with self.assertRaises(Refused) as caught:
            make_plan(**overrides)
        self.assertEqual(caught.exception.code, code)

    def test_entry_preflight_rules_are_reused(self):
        cases = (
            (make_entry_state(sp=0x1FFF), "SP_OUT_OF_WINDOW"),
            (make_entry_state(sp=0x2000), "SP_BELOW_FLOOR"),
            (make_entry_state(mpr=(0xFF, 0x00, 0, 0, 0, 0, 0, 0)), "MPR1_NOT_WORK_RAM"),
            (make_entry_state(p=0x20), "IRQ_UNMASKED"),
            (make_entry_state(slot=2), "ENTRY_SLOT_MISMATCH"),
            (make_entry_state(entry=0xE000), "ENTRY_POINT_MISMATCH"),
            (None, "ENTRY_STATE_MALFORMED"),
        )
        for entry_state, code in cases:
            with self.subTest(code=code):
                self.assert_refused(code, entry_state=entry_state)

    def test_limits_above_ceiling_are_refused(self):
        for limits in (
            Limits(max_calls=2),
            Limits(max_instructions=1_000_001),
            Limits(max_seconds=300.001),
        ):
            with self.subTest(limits=limits):
                self.assert_refused(
                    "PLAN_LIMITS_OVER_CEILING",
                    limits=limits,
                    approval=make_approval(limits=limits),
                )

    def test_documented_ceiling_is_accepted(self):
        limits = Limits(max_calls=1, max_instructions=1_000_000, max_seconds=300.0)
        plan = make_plan(limits=limits, approval=make_approval(limits=limits))
        self.assertEqual(plan.limits, limits)
        self.assertEqual(plan.unmet_conditions(), ())

    def test_malformed_limits_are_refused(self):
        self.assert_refused("PLAN_LIMITS_INVALID", limits={"max_calls": 1})

    def test_limits_must_match_the_approval(self):
        self.assert_refused(
            "PLAN_LIMITS_MISMATCH", limits=make_limits(max_instructions=999)
        )

    def test_malformed_approval_and_preparation_are_refused(self):
        self.assert_refused("PLAN_APPROVAL_INVALID", approval={})
        self.assert_refused("PLAN_PREPARATION_INVALID", preparation={})


class ApprovalDraftTests(unittest.TestCase):
    def test_draft_reconstructs_into_a_valid_approval_record(self):
        approval = make_approval()
        draft = make_plan(approval=approval).approval_draft
        record = record_from_draft(draft)
        self.assertIsInstance(record, ApprovalRecord)
        self.assertEqual(record, approval)

    def test_signing_bytes_are_stable_and_canonical(self):
        approval = make_approval()
        draft = make_plan(approval=approval).approval_draft
        first = record_from_draft(draft).signing_bytes()
        self.assertEqual(first, record_from_draft(draft).signing_bytes())
        self.assertEqual(first, approval.signing_bytes())
        # Key insertion order cannot change the signed bytes.
        shuffled = dict(reversed(list(draft.items())))
        self.assertEqual(record_from_draft(shuffled).signing_bytes(), first)

    def test_draft_is_unsigned(self):
        draft = make_plan().approval_draft
        self.assertNotIn("signature", draft)
        self.assertNotIn("signed_approval", draft)


class ArtifactTests(unittest.TestCase):
    def test_artifact_has_fixed_keys_and_safe_value_types(self):
        artifact = OP.observation_artifact(make_observation())
        self.assertEqual(tuple(artifact), OP.ARTIFACT_KEYS)
        self.assertEqual(set(artifact), set(OP.ARTIFACT_KEYS))
        for key, value in artifact.items():
            self.assertIn(type(value), (bool, int, str, type(None)), key)

    def test_artifact_reduces_state_and_ram_to_summaries(self):
        observation = make_observation(
            entry=make_entry_state(
                a=0xDE,
                x=0xAD,
                y=0xBE,
                p=0xFC,
                sp=0x2ABC,
                mpr=(0x90, 0xF8, 0x91, 0x92, 0x93, 0x94, 0x95, 0x96),
            ),
            exit=make_entry_state(
                a=0xEF,
                x=0xBC,
                y=0xCD,
                p=0xF4,
                sp=0x2AC0,
                mpr=(0x90, 0xF8, 0x91, 0x92, 0x93, 0x94, 0x95, 0x97),
            ),
            mmio_writes=((0xBEEF, 1),),
            ram_delta={0x5A5A: 0xA5, 0x5A5B: 0xA5, 0x5A60: 0xA5},
            bram_delta={0x1234: 0x56},
        )
        artifact = OP.observation_artifact(observation)
        self.assertIs(artifact["entry_recorded"], True)
        self.assertIs(artifact["exit_recorded"], True)
        self.assertIs(artifact["irq_mask_entry"], True)
        self.assertIs(artifact["irq_mask_exit"], True)
        self.assertIs(artifact["mpr_changed"], True)
        self.assertEqual(artifact["mpr_changed_pages"], 1)
        self.assertEqual(artifact["ram_changed_entries"], 3)
        self.assertEqual(artifact["ram_changed_regions"], 2)
        self.assertEqual(artifact["bram_changed_entries"], 1)

        rendered = repr(artifact)
        for token in (
            "5A5A", "23130", "A5", "165", "1234", "4660", "BEEF", "48879",
            "DE", "222", "AD", "173", "BE", "190", "FC", "252", "F4",
            "244", "2ABC", "10940", "90", "96", "97",
        ):
            self.assertNotIn(token, rendered)

    def test_artifact_of_malformed_outcome_is_total_and_safe(self):
        bad = Observation(
            entry=None,
            exit=object(),
            instructions=-1,
            mmio_writes=None,
            ram_delta=object(),
            bram_delta=None,
            returned="yes",
            return_proven=1,
            abort=object(),
        )
        for outcome in (None, object(), "observation", 7):
            with self.subTest(outcome=type(outcome).__name__):
                artifact = OP.observation_artifact(outcome)
                self.assertEqual(tuple(artifact), OP.ARTIFACT_KEYS)
                self.assertEqual(artifact["abort"], "OBSERVATION_MISSING")

        artifact = OP.observation_artifact(bad)
        self.assertEqual(tuple(artifact), OP.ARTIFACT_KEYS)
        self.assertEqual(artifact["abort"], "ABORT")

    def test_capture_state_of_malformed_observation_is_default(self):
        state = OP.capture_state(None)
        self.assertEqual(tuple(state), OP.STATE_KEYS)
        self.assertIs(state["entry_recorded"], False)
        self.assertIs(state["exit_recorded"], False)
        self.assertIsNone(state["mpr_changed"])


class ReturnEvidenceTests(unittest.TestCase):
    def test_proven_rts_is_still_classified_as_rts(self):
        observation = make_observation(
            returned=True, return_proven=True, exit=make_entry_state(), abort=None,
            return_kind=OP.RETURN_PROVEN_RTS,
        )
        self.assertEqual(OP.return_evidence(observation), OP.RETURN_PROVEN_RTS)
        artifact = OP.observation_artifact(observation)
        self.assertEqual(artifact["return_kind"], OP.RETURN_PROVEN_RTS)
        self.assertIs(artifact["return_proven"], True)

    def test_proven_rti_is_never_classified_as_rts(self):
        observation = make_observation(
            returned=True, return_proven=True, exit=make_entry_state(), abort=None,
            return_kind=OP.RETURN_PROVEN_RTI,
        )
        kind = OP.return_evidence(observation)
        self.assertEqual(kind, OP.RETURN_PROVEN_RTI)
        self.assertNotEqual(kind, OP.RETURN_PROVEN_RTS)
        artifact = OP.observation_artifact(observation)
        self.assertEqual(artifact["return_kind"], OP.RETURN_PROVEN_RTI)
        self.assertIs(artifact["return_proven"], True)

    def test_proven_return_without_a_recorded_kind_keeps_the_proof(self):
        observation = make_observation(
            returned=True, return_proven=True, exit=make_entry_state(), abort=None,
            return_kind=None,
        )
        self.assertEqual(OP.return_evidence(observation), OP.RETURN_UNKNOWN)
        artifact = OP.observation_artifact(observation)
        self.assertEqual(artifact["return_kind"], OP.RETURN_UNKNOWN)
        self.assertIs(artifact["return_proven"], True)

    def test_unrecorded_kind_is_never_guessed_as_rts(self):
        # No kind token can promote a return that the observation does not prove.
        for overrides in (
            {"returned": True, "return_proven": False},
            {"returned": False, "return_proven": True},
        ):
            with self.subTest(overrides=overrides):
                observation = make_observation(
                    **dict({"exit": make_entry_state(), "abort": None,
                            "return_kind": OP.RETURN_PROVEN_RTS}, **overrides)
                )
                self.assertEqual(OP.return_evidence(observation), OP.RETURN_UNKNOWN)
                self.assertIs(
                    OP.observation_artifact(observation)["return_proven"], False
                )

    def test_observation_contract_validates_the_return_kind(self):
        for value in (None, "RTS", "RTI"):
            with self.subTest(value=value):
                self.assertEqual(
                    make_observation(return_kind=value).return_kind, value
                )
        for value in ("UNKNOWN", "rts", 1, True, object()):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    make_observation(return_kind=value)

    def test_unproven_return_is_never_marked_proven(self):
        cases = {
            "correlated but not proven": {
                "returned": True, "return_proven": False,
            },
            "proven claim without exit": {
                "returned": True, "return_proven": True, "exit": None,
            },
            "proven claim with a malformed exit record": {
                "returned": True, "return_proven": True, "exit": object(),
            },
            "proven claim without correlation": {
                "returned": False, "return_proven": True,
            },
            "proven claim after abort": {
                "returned": True, "return_proven": True,
                "abort": "EXECUTOR_EXCEPTION",
            },
            "truthy non-bool correlation": {
                "returned": 1, "return_proven": True,
            },
            "truthy non-bool proof": {
                "returned": True, "return_proven": 1,
            },
        }
        for label, overrides in cases.items():
            with self.subTest(label=label):
                observation = make_observation(
                    **dict({"exit": make_entry_state(), "abort": None}, **overrides)
                )
                self.assertEqual(
                    OP.return_evidence(observation), OP.RETURN_UNKNOWN
                )
                self.assertIs(
                    OP.observation_artifact(observation)["return_proven"], False
                )

    def test_rti_and_irq_entry_are_unknown(self):
        # These observations carry no return kind and no return proof: an RTI or
        # an IRQ/NMI entry is indistinguishable from any other unproven return.
        for observation in (
            make_observation(returned=True, return_proven=False),
            make_observation(entry=make_entry_state(p=0x20), exit=None),
            make_observation(entry=make_entry_state(p=0x00), exit=None),
        ):
            with self.subTest(observation=observation):
                self.assertEqual(
                    OP.return_evidence(observation), OP.RETURN_UNKNOWN
                )

    def test_non_observation_is_unknown(self):
        for value in (None, object(), "RTS", {"return_proven": True}):
            with self.subTest(value=value):
                self.assertEqual(OP.return_evidence(value), OP.RETURN_UNKNOWN)


class PrepareExecutionTests(unittest.TestCase):
    def assert_refused(self, code, **overrides):
        with self.assertRaises(Refused) as caught:
            make_prepared(**overrides)
        self.assertEqual(caught.exception.code, code)

    def test_preparation_succeeds_when_everything_matches(self):
        binding = make_binding()
        limits = make_limits()
        prepared = make_prepared(binding=binding, limits=limits)
        self.assertIsInstance(prepared, OP.PreparedObservation)
        self.assertEqual(prepared.binding, binding)
        self.assertEqual(prepared.limits, limits)
        self.assertEqual(prepared.state, make_entry_state())
        self.assertEqual(prepared.executor_id, "host-model.synthetic-test")
        with self.assertRaises(FrozenInstanceError):
            prepared.limits = limits

    def test_non_plan_is_refused(self):
        for plan in (None, {}, make_plan().approval_draft):
            with self.subTest(plan=type(plan).__name__):
                self.assert_refused("PLAN_INVALID", plan=plan)

    def test_each_unmet_precondition_is_refused_first(self):
        cases = {
            "SYNTHETIC_ROM_TARGET_REGISTERED": {
                "preparation": make_preparation(synthetic_rom_registered=False)
            },
            "DISPOSABLE_BRAM_IMAGE_DISTINCT": {
                "preparation": make_preparation(
                    bram_image_distinct_from_original=False
                )
            },
            "SAVE_DATA_PROTECTED": {
                "approval": make_approval(save_data_protected=False)
            },
            "ENVIRONMENT_PINNED": {
                "preparation": make_preparation(environment_pinned=False)
            },
            "EXECUTOR_IDENTITY_PINNED": {
                "preparation": make_preparation(executor_identity_pinned=False)
            },
            "MMIO_ALLOWLIST_EMPTY": {
                "preparation": make_preparation(mmio_allowlist=(0x1802,))
            },
            "SLOT_ENTRY_MATCH_ADAPTER": {
                "approval": make_approval(slot=2, entry=0xE006)
            },
        }
        for code, overrides in cases.items():
            with self.subTest(code=code):
                self.assert_refused(code, plan=make_plan(**overrides))

    def test_unavailable_adapter_precondition_is_refused_first(self):
        class UnavailableAdapter:
            slot = SLOT
            entry = ENTRY
            api_id = "slot-other"

            def input_domain(self):
                return {}

            def validate_inputs(self, values):
                return {}

            def classify(self, observation):
                return {}

        with mock.patch.object(OP, "Slot4AAdapter", UnavailableAdapter):
            plan = make_plan()
        self.assert_refused("SLOT_4A_ADAPTER_AVAILABLE", plan=plan)

    def test_adapter_identity_must_match_the_plan(self):
        class WrongAdapter:
            def __init__(self, **fields):
                self.__dict__.update(fields)

        cases = (
            WrongAdapter(slot=0x02, entry=ENTRY, api_id="slot-4a"),
            WrongAdapter(slot=SLOT, entry=0xE006, api_id="slot-4a"),
            WrongAdapter(slot=SLOT, entry=ENTRY, api_id="slot-other"),
            object(),
        )
        for adapter in cases:
            with self.subTest(adapter=type(adapter).__name__):
                self.assert_refused("PLAN_ADAPTER_MISMATCH", adapter=adapter)

    def test_approval_must_agree_with_the_plan_draft(self):
        cases = (
            (make_approval(slot=2), "APPROVAL_SLOT_MISMATCH"),
            (make_approval(entry=0xE006), "APPROVAL_ENTRY_MISMATCH"),
            (make_approval(run_id="run-other"), "APPROVAL_RUN_MISMATCH"),
            (make_approval(rom_sha256="e" * 64), "APPROVAL_ROM_SHA256_MISMATCH"),
            (
                make_approval(bram_image_sha256="f" * 64),
                "APPROVAL_BRAM_SHA256_MISMATCH",
            ),
            (
                make_approval(limits=make_limits(max_instructions=999)),
                "APPROVAL_LIMITS_MISMATCH",
            ),
            (
                make_approval(executor_id="host-model.other"),
                "APPROVAL_EXECUTOR_MISMATCH",
            ),
            (make_approval(nonce="2" * 64), "APPROVAL_DRAFT_MISMATCH"),
            ({}, "PLAN_APPROVAL_INVALID"),
        )
        for approval, code in cases:
            with self.subTest(code=code):
                self.assert_refused(code, approval=approval)

    def test_binding_must_agree_with_the_plan_draft(self):
        cases = (
            (make_binding(slot=2), "BINDING_SLOT_MISMATCH"),
            (make_binding(entry=0xE006), "BINDING_ENTRY_MISMATCH"),
            (make_binding(run_id="run-other"), "BINDING_RUN_MISMATCH"),
            (make_binding(rom_sha256="e" * 64), "BINDING_ROM_SHA256_MISMATCH"),
            (
                make_binding(bram_image_sha256="f" * 64),
                "BINDING_BRAM_SHA256_MISMATCH",
            ),
            ({}, "PLAN_BINDING_INVALID"),
        )
        for binding, code in cases:
            with self.subTest(code=code):
                self.assert_refused(code, binding=binding)

    def test_limits_and_executor_id_must_agree_with_the_plan(self):
        self.assert_refused(
            "APPROVAL_LIMITS_MISMATCH", limits=make_limits(max_instructions=999)
        )
        self.assert_refused("PLAN_LIMITS_INVALID", limits={"max_calls": 1})
        self.assert_refused(
            "APPROVAL_EXECUTOR_MISMATCH", executor_id="host-model.other"
        )

    def test_isolation_must_be_begun_disposable_and_pinned(self):
        cases = (
            (FakeIsolation(begun=False), "BRAM_ISOLATION_NOT_STARTED"),
            (
                FakeIsolation(
                    original_path="/tmp/same.bram", working_path="/tmp/same.bram"
                ),
                "BRAM_NOT_DISPOSABLE_COPY",
            ),
            (FakeIsolation(expected_original_sha256=None), "BRAM_ISOLATION_UNPINNED"),
            (FakeIsolation(expected_image_sha256="c" * 64), "BRAM_ISOLATION_MISMATCH"),
            (object(), "BRAM_ISOLATION_MISSING"),
        )
        for isolation, code in cases:
            with self.subTest(code=code):
                self.assert_refused(code, isolation=isolation)

    def test_preparation_never_calls_an_executor(self):
        from refobs import envelope, runner

        with mock.patch.object(runner.ReferenceRunner, "run") as runner_run:
            with mock.patch.object(
                envelope.ExecutionEnvelope, "run"
            ) as envelope_run:
                make_prepared()
        runner_run.assert_not_called()
        envelope_run.assert_not_called()

    def test_envelope_kwargs_are_exactly_the_envelope_keywords(self):
        prepared = make_prepared()
        executor = SyntheticExecutor()
        kwargs = prepared.envelope_kwargs(executor)
        self.assertEqual(tuple(kwargs), OP.ENVELOPE_KEYWORDS)
        self.assertEqual(
            set(kwargs), {"binding", "limits", "state", "executor"}
        )
        self.assertEqual(kwargs["binding"], make_binding())
        self.assertEqual(kwargs["limits"], make_limits())
        self.assertEqual(kwargs["state"], make_entry_state())
        self.assertIs(kwargs["executor"], executor)

    def test_prepared_fields_are_sufficient_for_an_envelope_double(self):
        prepared = make_prepared()
        executor = SyntheticExecutor()
        observation = EnvelopeDouble().run(**prepared.envelope_kwargs(executor))
        self.assertIsInstance(observation, Observation)
        self.assertEqual(executor.calls, [(make_entry_state(), make_limits())])
        self.assertEqual(
            tuple(OP.observation_artifact(observation)), OP.ARTIFACT_KEYS
        )

    def test_envelope_kwargs_refuses_a_missing_executor_identity(self):
        class AnonymousExecutor:
            def __call__(self, state, limits):
                return make_observation(entry=state, exit=state)

        with self.assertRaises(Refused) as caught:
            make_prepared().envelope_kwargs(AnonymousExecutor())
        self.assertEqual(caught.exception.code, "EXECUTOR_IDENTITY_MISSING")

    def test_envelope_kwargs_refuses_executor_substitution(self):
        class OtherExecutor(SyntheticExecutor):
            _refobs_executor_id = "host-model.other"

        with self.assertRaises(Refused) as caught:
            make_prepared().envelope_kwargs(OtherExecutor())
        self.assertEqual(caught.exception.code, "EXECUTOR_IDENTITY_MISMATCH")

    def test_envelope_kwargs_does_not_call_the_executor(self):
        executor = mock.Mock()
        executor._refobs_executor_id = "host-model.synthetic-test"
        make_prepared().envelope_kwargs(executor)
        executor.assert_not_called()


class NoExecutionTests(unittest.TestCase):
    def test_plan_and_artifact_never_call_an_executor(self):
        from refobs import envelope, runner

        with mock.patch.object(runner.ReferenceRunner, "run") as runner_run:
            with mock.patch.object(
                envelope.ExecutionEnvelope, "run"
            ) as envelope_run:
                plan = make_plan()
                OP.observation_artifact(make_observation())
                OP.return_evidence(make_observation())
                plan.unmet_conditions()
        runner_run.assert_not_called()
        envelope_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
