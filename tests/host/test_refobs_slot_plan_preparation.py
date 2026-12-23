"""Host-only tests for the $02/$1D genuine-observation plan records (Round 44).

Synthetic preparation only. Nothing here executes a reference callee, touches
real BRAM/MMIO or promotes an ABI field: a dry-run that refuses with
GENUINE_EXECUTION_DISABLED / NO_APPROVED_EXECUTOR is the expected PASS.
"""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import observation_plan as OP  # noqa: E402
from refobs.contract import Limits, Refused  # noqa: E402

API_IDS = ("slot-02", "slot-1d")


class SlotPlanRecordTests(unittest.TestCase):
    def test_identity_matches_the_adapters(self):
        self.assertEqual((OP.slot_plan("slot-02").slot, OP.slot_plan("slot-02").entry),
                         (2, 0xE006))
        self.assertEqual((OP.slot_plan("slot-1d").slot, OP.slot_plan("slot-1d").entry),
                         (29, 0xE057))

    def test_unknown_api_id_is_refused(self):
        for bad in ("slot-4a", "slot-ff", None, 2):
            with self.subTest(bad=bad):
                with self.assertRaises(Refused) as ctx:
                    OP.slot_plan(bad)
                self.assertEqual(ctx.exception.code, "PLAN_UNKNOWN_SLOT")

    def test_entry_state_passes_the_runtime_preflight(self):
        for api_id in API_IDS:
            with self.subTest(api_id=api_id):
                plan = OP.slot_plan(api_id)
                self.assertEqual(plan.entry_state.slot, plan.slot)
                self.assertEqual(plan.entry_state.entry, plan.entry)
                self.assertEqual(plan.entry_state.mpr[1], 0xF8)
                self.assertTrue(plan.entry_state.p & 0x04)
                self.assertIs(OP.validate_slot_plan(plan), plan)

    def test_observation_items_cover_the_required_facts(self):
        expected = {
            "REGISTERS_ENTRY", "REGISTERS_EXIT", "FLAGS_ENTRY", "FLAGS_EXIT",
            "WORK_RAM_DELTA", "MPR_ENTRY", "MPR_EXIT", "STACK_ENTRY",
            "STACK_EXIT", "RETURN_CORRELATED", "RETURN_PROVEN",
        }
        for api_id in API_IDS:
            with self.subTest(api_id=api_id):
                plan = OP.slot_plan(api_id)
                self.assertEqual(set(plan.observation_items), expected)
                self.assertEqual(plan.observation_items, OP.OBSERVATION_ITEM_CODES)

    def test_mmio_allowlist_is_empty_and_prohibited_ranges_are_complete(self):
        for api_id in API_IDS:
            with self.subTest(api_id=api_id):
                plan = OP.slot_plan(api_id)
                self.assertEqual(plan.allowed_mmio, ())
                for address in (0x1802, 0x1804, 0x1402, 0x1403):
                    self.assertTrue(
                        any(low <= address <= high for low, high in plan.prohibited_ranges),
                        address,
                    )

    def test_post_approval_command_is_exact_and_runnable(self):
        for api_id in API_IDS:
            with self.subTest(api_id=api_id):
                plan = OP.slot_plan(api_id)
                command = plan.post_approval_command
                self.assertIs(type(command), tuple)
                self.assertEqual(command[:2], ("python3", "-c"))
                self.assertIn(repr(api_id), command[2])
                self.assertIn("dry_run_slot_plan", command[2])
                self.assertIn("slot_plan", command[2])

    def test_limits_are_the_frozen_defaults(self):
        for api_id in API_IDS:
            self.assertEqual(OP.slot_plan(api_id).limits, Limits())


class SlotPlanValidationTests(unittest.TestCase):
    def setUp(self):
        self.plan = OP.slot_plan("slot-02")

    def assert_refused(self, code, plan):
        with self.assertRaises(Refused) as ctx:
            OP.validate_slot_plan(plan)
        self.assertEqual(ctx.exception.code, code)

    def test_non_plan_is_refused(self):
        for bad in (None, {}, OP.slot_plan("slot-02").entry_state):
            with self.subTest(bad=type(bad).__name__):
                self.assert_refused("PLAN_INVALID", bad)

    def test_slot_entry_must_match_the_api_id(self):
        self.assert_refused(
            "PLAN_SLOT_ENTRY_MISMATCH", replace(self.plan, slot=29)
        )
        self.assert_refused(
            "PLAN_SLOT_ENTRY_MISMATCH", replace(self.plan, entry=0xE057)
        )

    def test_entry_preflight_rules_are_reused(self):
        cases = (
            (replace(self.plan.entry_state, sp=0x1FFF), "SP_OUT_OF_WINDOW"),
            (replace(self.plan.entry_state, sp=0x2000), "SP_BELOW_FLOOR"),
            (replace(self.plan.entry_state, mpr=(0xFF, 0x00, 0, 0, 0, 0, 0, 0)),
             "MPR1_NOT_WORK_RAM"),
            (replace(self.plan.entry_state, p=0x20), "IRQ_UNMASKED"),
        )
        for state, code in cases:
            with self.subTest(code=code):
                self.assert_refused(code, replace(self.plan, entry_state=state))
        self.assert_refused("ENTRY_STATE_MALFORMED", replace(self.plan, entry_state=None))

    def test_limits_are_checked_against_the_ceiling(self):
        self.assert_refused(
            "PLAN_LIMITS_OVER_CEILING", replace(self.plan, limits=Limits(max_calls=2))
        )
        self.assert_refused("PLAN_LIMITS_INVALID", replace(self.plan, limits={"max_calls": 1}))

    def test_observation_items_must_be_complete(self):
        self.assert_refused(
            "PLAN_ITEMS_INCOMPLETE", replace(self.plan, observation_items=("REGISTERS_ENTRY",))
        )

    def test_mmio_allowlist_must_be_empty(self):
        for allowlist in ((0x1802,), [0x1000], {0x1402}, frozenset({0x1403})):
            with self.subTest(allowlist=allowlist):
                self.assert_refused(
                    "PLAN_MMIO_NOT_EMPTY", replace(self.plan, allowed_mmio=allowlist)
                )

    def test_prohibited_ranges_must_cover_every_refused_register(self):
        for ranges in ((), ((0x1802, 0x1804),), ((0x1402, 0x1403),), None):
            with self.subTest(ranges=ranges):
                self.assert_refused(
                    "PLAN_PROHIBITED_RANGES_INCOMPLETE",
                    replace(self.plan, prohibited_ranges=ranges),
                )

    def test_command_must_be_a_non_empty_string_tuple(self):
        for command in ((), ("",), ("python3", 1), "python3 -c pass", None):
            with self.subTest(command=command):
                self.assert_refused(
                    "PLAN_COMMAND_INVALID", replace(self.plan, post_approval_command=command)
                )


class SlotPlanDryRunTests(unittest.TestCase):
    def test_dry_run_refuses_for_both_slots(self):
        for api_id in API_IDS:
            with self.subTest(api_id=api_id):
                record = OP.dry_run_slot_plan(OP.slot_plan(api_id))
                self.assertEqual(record["api_id"], api_id)
                self.assertIs(record["executed"], False)
                self.assertEqual(record["execution"], OP.GENUINE_EXECUTION_DISABLED)
                self.assertEqual(record["reason"], OP.NO_APPROVED_EXECUTOR)
                self.assertEqual(record["items"], OP.OBSERVATION_ITEM_CODES)

    def test_dry_run_never_returns_a_permission(self):
        record = OP.dry_run_slot_plan(OP.slot_plan("slot-1d"))
        for key in ("allowed", "permitted", "permit", "executor", "verified", "abi"):
            self.assertNotIn(key, record)
        self.assertNotIn("ALLOWED", json.dumps(record))

    def test_dry_run_refuses_an_invalid_plan(self):
        with self.assertRaises(Refused) as ctx:
            OP.dry_run_slot_plan(replace(OP.slot_plan("slot-02"), allowed_mmio=(0x1802,)))
        self.assertEqual(ctx.exception.code, "PLAN_MMIO_NOT_EMPTY")


class RepositoryGateStateTests(unittest.TestCase):
    """The plan's refusal tokens must match the committed gate/permit ledgers."""

    def setUp(self):
        self.permits = json.loads(
            (ROOT / "spec" / "reference_observation_permits.json").read_text(encoding="utf-8")
        )
        self.gate = json.loads(
            (ROOT / "spec" / "reference_jsr_gate.json").read_text(encoding="utf-8")
        )
        self.contracts = json.loads(
            (ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8")
        )

    def test_every_slot_stays_not_issued_without_an_approved_executor(self):
        for slot in ("2", "29"):
            with self.subTest(slot=slot):
                entry = self.permits["slots"][slot]
                self.assertEqual(entry["permit_state"], "NOT_ISSUED")
                self.assertEqual(entry["reason"], OP.NO_APPROVED_EXECUTOR)
                self.assertEqual(entry["jsr_count"], 0)
                self.assertEqual(self.gate["slots"][slot]["execution"], "BLOCKED")
                self.assertIs(self.gate["slots"][slot]["release_eligible"], False)

    def test_abi_stays_unknown(self):
        for slot in (2, 29):
            api = self.contracts["apis"][slot]
            self.assertEqual(api["mapping_status"], "HYPOTHESIS")
            self.assertEqual(api["implementation_status"], "NOT_STARTED")
            self.assertIs(api["verification"]["executed_callee"], False)
            for name, field in api["contract"].items():
                self.assertEqual(field["status"], "UNKNOWN", name)


if __name__ == "__main__":
    unittest.main()
