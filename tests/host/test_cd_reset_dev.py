"""Host guard for the project-defined DEV CD_RESET service (slot $01, entry $E003, Issue #10).

Checks the DEV implementation ledger, the generated jump-table dispatch, the source
contract and the non-promotion rules. No emulator, no reference BIOS, no ./rom media.

The implementation is a project-defined DEV contract (docs/01-cd-reset-contract.md):
it is NOT genuine System Card ABI and NOT DEV_CALLABLE. The reference contract in
spec/api_contracts.json slot 1 must stay unverified, the release gate must refuse,
and the ledger row must stay NOT_READY with no approval.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
import dev_implementations  # noqa: E402

SLOT = 0x01
ENTRY = 0xE003
SOURCE = ROOT / "src/overrides/slot_01.s"
DOC = ROOT / "docs/01-cd-reset-contract.md"
CONTRACTS = json.loads((ROOT / "spec/api_contracts.json").read_text(encoding="utf-8"))
LEDGER = json.loads((ROOT / "spec/dev_implementations.json").read_text(encoding="utf-8"))
SLOTS = json.loads((ROOT / "spec/api_slots.json").read_text(encoding="utf-8"))["slots"]


def slot_entry(ledger, slot):
    return next(e for e in ledger["slots"] if e["id"] == slot)


class LedgerGuardTests(unittest.TestCase):
    def test_ledger_row_is_not_ready_with_no_approval(self):
        row = slot_entry(LEDGER, SLOT)
        self.assertEqual(row["state"], "NOT_READY")
        self.assertEqual(row["approval"], {"approved_by": None, "review_ref": None})
        self.assertNotEqual(row["abi_contract"]["status"], "VERIFIED")
        self.assertEqual(row["implementation"]["source"], "src/overrides/slot_01.s")
        self.assertTrue(SOURCE.is_file())

    def test_ledger_is_internally_consistent(self):
        problems = dev_implementations.validate(LEDGER, SLOTS, set(build_rom.overrides(ROOT)))
        self.assertEqual(problems, [])

    def test_no_abi_promotion_in_the_reference_ledger(self):
        api = CONTRACTS["apis"][SLOT]
        self.assertEqual((api["candidate_name"], api["candidate_entry"]), ("CD_RESET", "0xE003"))
        self.assertEqual(api["verification"]["status"], "NOT_RUN")
        self.assertFalse(api["verification"]["executed_callee"])
        self.assertEqual(api["provenance_status"], "PENDING")
        for field, claim in api["contract"].items():
            self.assertIn(claim["status"], ("UNKNOWN", "HYPOTHESIS"), field)

    def test_release_gate_still_refuses(self):
        with self.assertRaises(build_rom.ReleaseBlocked):
            build_rom.release_gate(set(range(81)))
        with self.assertRaises(build_rom.ReleaseBlocked):
            build_rom.release_gate(set(build_rom.overrides(ROOT)))


class DispatchTests(unittest.TestCase):
    def test_slot_is_linked_and_dispatched(self):
        overridden = set(build_rom.overrides(ROOT))
        self.assertIn(SLOT, overridden)
        table = build_rom.render_table(build_rom.load_slots(), overridden)
        lines = table.splitlines()
        entry_lines = [line for line in lines if line.strip().startswith("jmp api_slot_")]
        self.assertEqual(entry_lines[SLOT].strip(), "jmp api_slot_01")
        self.assertIn(".import api_slot_01", lines)
        self.assertNotIn("api_slot_01:\n    ldx #$01", table)
        self.assertEqual(0xE000 + 3 * SLOT, ENTRY)

    def test_g5_excludes_the_dev_only_body(self):
        # G5 keeps the fallback stub so every G5 pin stays byte-identical; the
        # normal DEV ROM still links the body.
        self.assertIn(SLOT, build_rom.G5_EXCLUDABLE_API_SLOTS)
        self.assertNotIn(SLOT, build_rom.G5_REQUIRED_API_SLOTS)


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.text = SOURCE.read_text(encoding="utf-8")
        self.code = "\n".join(line.split(";", 1)[0] for line in self.text.splitlines())

    def test_preserves_registers_and_masks_irq(self):
        for token in ("php", "sei", "phx", "phy", "plx", "ply", "plp", "ora #$00", "rts"):
            self.assertRegex(self.code, rf"(?m)^\s*{re.escape(token)}\s*$")
        self.assertNotRegex(self.code, r"(?m)^\s*tam\s+#\$02\b")  # MPR1 is never written
        self.assertNotRegex(self.code, r"(?m)^\s*cli\s*$")

    def test_hardware_access_and_bounded_poll(self):
        self.assertIn("sta $1804", self.code)
        self.assertIn("lda $1800", self.code)
        self.assertIn("and #$F8", self.code)
        self.assertIn("tam #$01", self.code)
        # The bus-free wait is a 16-bit X:Y counter with two back-edges, never a self-branch.
        self.assertEqual(len(re.findall(r"(?m)^\s*bne\s+@poll\s*$", self.code)), 2)
        labels = re.findall(r"(?m)^(@\w+):\s*\n\s*(bra|jmp)\s+\1\s*$", self.code)
        self.assertEqual(labels, [])

    def test_contract_doc_states_the_return_convention_and_the_unknowns(self):
        text = " ".join(DOC.read_text(encoding="utf-8").split())
        for phrase in ("A = 0", "A = 1", "UNKNOWN", "NOT genuine System Card ABI", "MPR1", "work RAM"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
