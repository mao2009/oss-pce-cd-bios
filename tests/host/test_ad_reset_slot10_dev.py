"""Host guard for the project-defined DEV AD_RESET service (slot $10, entry $E030, Issue #25).

Checks the DEV implementation ledger, the generated jump-table dispatch, the
source contract and the non-promotion rules. No emulator, no reference BIOS,
no ./rom media.

The implementation is a project-defined DEV contract: it is NOT genuine System
Card ABI and NOT DEV_CALLABLE. The reference contract in
spec/api_contracts.json slot 16 must stay unverified, the release gate must
refuse, and the ledger row must stay NOT_READY with no approval.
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

SLOT = 0x10
ENTRY = 0xE030
SOURCE = ROOT / "src/overrides/slot_10.s"
DOC = ROOT / "docs/10-ad-reset-contract.md"
CONTRACTS = json.loads((ROOT / "spec/api_contracts.json").read_text(encoding="utf-8"))
LEDGER = json.loads((ROOT / "spec/dev_implementations.json").read_text(encoding="utf-8"))
SLOTS = json.loads((ROOT / "spec/api_slots.json").read_text(encoding="utf-8"))["slots"]

STATUS_MASK = 0x8D


def slot_entry(ledger, slot):
    return next(e for e in ledger["slots"] if e["id"] == slot)


class AdpcmResetModel:
    """Model of the DEV contract only: bounded reset-to-idle, no ABI claim."""

    def __init__(self):
        self.control = 0x00

    def call(self, status):
        self.control = 0x80                 # reset, play bit clear
        remaining = status & STATUS_MASK
        if remaining:
            return {"a": remaining, "c": 1, "idle": False}
        return {"a": 0x00, "c": 0, "idle": True}


class ModelContractTests(unittest.TestCase):
    def test_idle_status_reports_success(self):
        for status in (0x00, 0x02, 0x10, 0x20, 0x40, 0x72):
            out = AdpcmResetModel().call(status)
            self.assertEqual((out["a"], out["c"], out["idle"]), (0x00, 0, True), hex(status))

    def test_busy_or_playing_is_never_reported_as_success(self):
        for status in (0x01, 0x04, 0x08, 0x80, 0x8D, 0xFF):
            out = AdpcmResetModel().call(status)
            self.assertEqual(out["a"], status & STATUS_MASK)
            self.assertEqual(out["c"], 1)
            self.assertFalse(out["idle"])

    def test_reset_write_clears_the_play_bit(self):
        model = AdpcmResetModel()
        model.call(0x08)
        self.assertEqual(model.control & 0x20, 0)
        self.assertEqual(model.control & 0x80, 0x80)


class LedgerGuardTests(unittest.TestCase):
    def test_ledger_row_is_not_ready_with_no_approval(self):
        row = slot_entry(LEDGER, SLOT)
        self.assertEqual(row["state"], "NOT_READY")
        self.assertEqual(row["approval"], {"approved_by": None, "review_ref": None})
        self.assertNotEqual(row["abi_contract"]["status"], "VERIFIED")
        self.assertEqual(row["implementation"]["source"], "src/overrides/slot_10.s")
        self.assertTrue(SOURCE.is_file())

    def test_ledger_is_internally_consistent(self):
        problems = dev_implementations.validate(LEDGER, SLOTS, set(build_rom.overrides(ROOT)))
        self.assertEqual(problems, [])

    def test_no_abi_promotion_in_the_reference_ledger(self):
        api = CONTRACTS["apis"][SLOT]
        self.assertEqual((api["candidate_name"], api["candidate_entry"]), ("AD_RESET", "0xE030"))
        self.assertEqual(api["verification"]["status"], "NOT_RUN")
        self.assertFalse(api["verification"]["executed_callee"])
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
        self.assertEqual(entry_lines[SLOT].strip(), "jmp api_slot_10")
        self.assertIn(".import api_slot_10", lines)
        self.assertNotIn("api_slot_10:\n    ldx #$10", table)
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
        for token in ("php", "sei", "phx", "phy", "plx", "ply", "plp", "rts"):
            self.assertRegex(self.code, rf"(?m)^\s*{re.escape(token)}\s*$")
        self.assertNotRegex(self.code, r"(?m)^\s*tam\s+#\$02\b")  # MPR1 is never written
        self.assertNotRegex(self.code, r"(?m)^\s*cli\s*$")

    def test_hardware_access_and_bounded_poll(self):
        self.assertIn("sta AD_CONTROL", self.code)
        self.assertIn("lda AD_STATUS", self.code)
        self.assertIn("and #AD_IDLE_MASK", self.code)
        self.assertRegex(self.code, r"(?m)^\s*tma\s+#\$01\s*$")
        self.assertRegex(self.code, r"(?m)^\s*tam\s+#\$01\s*$")
        # The wait is a bounded 8-bit counter with one back-edge, never a self-branch.
        self.assertEqual(len(re.findall(r"(?m)^\s*bne\s+@poll\s*$", self.code)), 1)
        self.assertEqual(re.findall(r"(?m)^(@\w+):\s*\n\s*(bra|jmp)\s+\1\s*$", self.code), [])

    def test_no_work_ram_or_other_device_writes(self):
        # Owned state: none. Only the ADPCM control register and the stack.
        stores = re.findall(r"(?m)^\s*sta\s+(\S+)\s*$", self.code)
        self.assertEqual(stores, ["AD_CONTROL"])
        for forbidden in ("$2500", "$2502", "$2200", "$1800", "$1801", "$1802",
                          "$1803", "$1804", "$1805", "$1806", "$1807", "$1808",
                          "$1809", "$180A", "$180B"):
            self.assertNotIn(forbidden, self.code)

    def test_contract_doc_states_the_return_convention_and_the_unknowns(self):
        text = " ".join(DOC.read_text(encoding="utf-8").split())
        for phrase in ("A = $00", "C = 0", "C = 1", "UNKNOWN",
                       "NOT the reference System Card AD_RESET ABI", "MPR0", "bounded", "T = 0",
                       "OUT OF CONTRACT"):
            self.assertIn(phrase, text)


if __name__ == "__main__":
    unittest.main()
