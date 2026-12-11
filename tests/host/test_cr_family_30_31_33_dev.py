"""MODEL-ONLY host check of the DEV $30/$31/$33 display family (Issues #58/#59/#61).

Not the System Card ABI. Checks a Python model of the project-own contract and
static properties of the three assembly sources:
  src/overrides/slot_30.s : 6-byte selector head (X=0, EX_SPRON: SB set)
  src/overrides/slot_31.s : 6-byte selector head (X=1, EX_SPROFF: SB clear)
  src/overrides/slot_33.s : selector head (X=2, EX_DSPOFF: BB+SB clear) plus the
                            shared shadow/VDC body and the selector mask tables.
The assembled sources ARE executed on the pinned Geargrafx core by
tests/integration/geargrafx_dev_cr_family.py (registered in dev-integration).
Keep host model checks and real-core checks distinct.
"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES = ROOT / "src" / "overrides"
SRC_30 = OVERRIDES / "slot_30.s"
SRC_31 = OVERRIDES / "slot_31.s"
SRC_33 = OVERRIDES / "slot_33.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_cr as dev_cr  # noqa: E402

ENTRIES = {  # slot: (source, selector, set_mask, clear_mask, ledger id)
    0x30: (SRC_30, 0x00, 0x40, 0x00, 48),
    0x31: (SRC_31, 0x01, 0x00, 0x40, 49),
    0x33: (SRC_33, 0x02, 0x00, 0xC0, 51),
}


def family_model(shadow_lo, magic, set_mask, clear_mask):
    """Initialized shadow -> (shadow & ~clear) | set, C=0; else unchanged, C=1."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    new = (shadow_lo & ~clear_mask & 0xFF) | set_mask
    return new, magic, 0, new


class ModelTests(unittest.TestCase):
    def test_each_mask_applies_and_keeps_other_bits(self):
        for _src, _sel, set_m, clear_m, _id in ENTRIES.values():
            for lo in (0x00, 0x40, 0x80, 0xC0, 0x0F, 0xFF):
                got = family_model(lo, 0xA5, set_m, clear_m)
                self.assertEqual(got[0], (lo & ~clear_m & 0xFF) | set_m)
                self.assertEqual(got[2], 0)
                self.assertEqual(got[0] & ~(set_m | clear_m) & 0xFF, lo & ~(set_m | clear_m) & 0xFF)

    def test_uninitialized_shadow_rejects_without_side_effects(self):
        for _src, _sel, set_m, clear_m, _id in ENTRIES.values():
            for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x5A)):
                self.assertEqual(family_model(lo, magic, set_m, clear_m), (lo, magic, 1, None))

    def test_family_column_masks_are_distinct_and_correct(self):
        self.assertEqual((ENTRIES[0x30][2], ENTRIES[0x30][3]), (0x40, 0x00))
        self.assertEqual((ENTRIES[0x31][2], ENTRIES[0x31][3]), (0x00, 0x40))
        self.assertEqual((ENTRIES[0x33][2], ENTRIES[0x33][3]), (0x00, 0xC0))


def _code_lines(path):
    return [ln.split(";", 1)[0].strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.split(";", 1)[0].strip()]


class StaticSourceTests(unittest.TestCase):
    def test_heads_export_their_slot_and_select_the_family_selector(self):
        for slot, (src, selector, _s, _c, _id) in ENTRIES.items():
            with self.subTest(slot=f"${slot:02X}"):
                text = src.read_text(encoding="utf-8")
                self.assertIn(f".export api_slot_{slot:02X}", text)
                code = "\n".join(_code_lines(src))
                self.assertIn(f"api_slot_{slot:02X}:", code)
                self.assertIn("php", code)
                self.assertIn("pha", code)
                self.assertIn("phx", code)
                self.assertIn(f"ldx #${selector:02X}", code)
                self.assertIn("jmp cr_family_common", code)

    def test_shared_body_window_discipline_and_no_port_reads(self):
        code = "\n".join(_code_lines(SRC_33))
        self.assertIn(".export cr_family_common", code)
        self.assertIn("cr_family_common:", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)
        self.assertIn("st0 #$05", code)
        self.assertIn("tam #$01", code)
        self.assertIn("and cr_family_and,x", code)
        self.assertIn("ora cr_family_or,x", code)
        self.assertIn("sta a:$0002", code)
        # No CR/high-byte port read and no CR-high write.
        self.assertIsNone(re.search(r"\b(lda|sta)\s+(a:)?\$000[13]\b", code))
        # Validity check precedes the MPR0 window.
        self.assertLess(code.index("cmp #$A5"), code.index("sei"))
        self.assertLess(code.index("sei"), code.index("tam #$01"))
        # Exactly one CR select and one low-byte write.
        self.assertEqual(code.count("st0 #$05"), 1)
        self.assertEqual(code.count("sta a:$0002"), 1)
        # The data tables hold the three per-entry masks.
        self.assertIn(".byte $FF, $BF, $3F", SRC_33.read_text(encoding="utf-8"))
        self.assertIn(".byte $40, $00, $00", SRC_33.read_text(encoding="utf-8"))

    def test_stack_contract_matches_the_extra_saved_register(self):
        # PHX is one more transient push than the $2E/$2F/$32 single-body
        # pattern, so the documented caller floor is SP >= $06 and the
        # real-core harness owns one more stack byte.
        self.assertIn(">= $06", SRC_33.read_text(encoding="utf-8"))
        self.assertEqual(dev_cr.check.__defaults__[-1], 0)  # extra_pushes defaults to 0
        self.assertIn("extra_pushes", dev_cr.check.__code__.co_varnames)

    def test_ledger_entries_are_dev_only(self):
        data = json.loads(SPEC.read_text(encoding="utf-8"))
        by_id = {s["id"]: s for s in data["slots"]}
        for slot, (src, _sel, _s, _c, sid) in ENTRIES.items():
            with self.subTest(slot=f"${slot:02X}"):
                entry = by_id[sid]
                self.assertEqual(entry["implementation"]["source"], str(src.relative_to(ROOT)))
                self.assertEqual(entry["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
                self.assertEqual(entry["state"], "NOT_READY")
                self.assertIsNone(entry["approval"]["approved_by"])
                self.assertEqual(entry["real_core_evidence"],
                                 ["tests/integration/geargrafx_dev_cr_family.py"])
        self.assertIs(False, data["release_eligible"])


if __name__ == "__main__":
    unittest.main()
