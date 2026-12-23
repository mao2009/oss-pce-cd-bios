"""Host guard for slot $02 (CD_BASE) in the normal DEV image (Round 48 lane B).

No callee is run and no ROM is built. The guard pins the current linked state
(re-pinned for the linked $02 CD_BASE override + G5 table redirect; the old
absence assertions recorded the pre-link state): $02 is a linked DEV wrapper
(ABI UNVERIFIED / PROJECT_SPEC_ONLY, not DEV_CALLABLE), the reference-JSR gate
stays BLOCKED and no ABI field is promoted. It reads the same sources the
build and the gate read.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
import reference_jsr_gate  # noqa: E402

SLOT = 2
ENTRY = 0xE006
API_ID = "slot-02"


def _contracts():
    return json.loads((ROOT / "spec" / "api_contracts.json").read_text(encoding="utf-8"))


def _permits():
    return json.loads(
        (ROOT / "spec" / "reference_observation_permits.json").read_text(encoding="utf-8")
    )


class Slot02DevImageGuard(unittest.TestCase):
    def setUp(self):
        self.overrides = build_rom.overrides()
        self.table = build_rom.render_table(build_rom.load_slots(), set(self.overrides))

    def test_override_is_the_linked_dev_wrapper_only(self):
        self.assertIn(SLOT, self.overrides)
        self.assertTrue((ROOT / "src" / "overrides" / "slot_02.s").exists())
        ledger = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
        self.assertIs(False, ledger["release_eligible"])
        entry = next(s for s in ledger["slots"] if s["id"] == SLOT)
        self.assertEqual(entry["implementation"]["source"], "src/overrides/slot_02.s")
        # Linked DEV body, but no approval and no reference-ABI claim.
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertEqual(entry["approval"], {"approved_by": None, "review_ref": None})
        self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")

    def test_table_entry_targets_the_linked_wrapper(self):
        # The table dispatches to the override; the non-returning fallback no
        # longer carries a $02 stub.
        self.assertIn("    jmp api_slot_02\n", self.table)
        self.assertNotIn("api_slot_02:\n    ldx #$02", self.table)

    def test_fallback_loop_has_no_return(self):
        tail = self.table.split("api_unimplemented:", 1)[1]
        self.assertIn("@halt:\n    bra @halt", tail)
        self.assertNotIn("rts", tail.lower())
        self.assertNotIn("rti", tail.lower())

    def test_jsr_gate_stays_blocked_and_never_permits(self):
        ledger, contracts = reference_jsr_gate.load()
        record = reference_jsr_gate.resolve(SLOT, ledger, contracts)
        self.assertEqual(record["execution"], "BLOCKED")
        self.assertIs(record["execution_permitted"], False)
        self.assertIs(record["release_eligible"], False)
        self.assertEqual(record["jsr_count"], 0)
        self.assertEqual(record["candidate_entry"].lower(), hex(ENTRY))
        self.assertEqual(record["runner"], "NONE")
        with self.assertRaises(reference_jsr_gate.GateRefused):
            reference_jsr_gate.require_allowed(API_ID)

    def test_no_abi_promotion(self):
        api = _contracts()["apis"][SLOT]
        self.assertEqual(api["slot"], SLOT)
        self.assertEqual(api["candidate_entry"].lower(), hex(ENTRY))
        self.assertEqual(api["mapping_status"], "HYPOTHESIS")
        self.assertEqual(api["implementation_status"], "NOT_STARTED")
        self.assertIs(api["verification"]["executed_callee"], False)
        self.assertEqual(api["verification"]["status"], "NOT_RUN")
        for name, field in api["contract"].items():
            self.assertEqual(field["status"], "UNKNOWN", name)
            self.assertEqual(field["value"], "UNKNOWN", name)

    def test_no_permit_is_issued(self):
        slot = _permits()["slots"][str(SLOT)]
        self.assertEqual(slot["permit_state"], "NOT_ISSUED")
        self.assertEqual(slot["jsr_count"], 0)
        self.assertEqual(slot["reason"], "NO_APPROVED_EXECUTOR")
        self.assertEqual(slot["execution"], "BLOCKED")
        self.assertIs(slot["release_eligible"], False)


if __name__ == "__main__":
    unittest.main()
