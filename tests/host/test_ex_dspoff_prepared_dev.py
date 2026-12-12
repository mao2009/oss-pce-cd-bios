"""MODEL-ONLY host check of the PREPARED DEV EX_DSPOFF source (slot $33, Issue #61).

Not the System Card ABI. `src/prepared/slot_33.s` is reviewed project-own source
that is deliberately NOT linked: on main 4c169997 with main's $30/$31,
OVERRIDES ends at $E7F7 without $33 (8 bytes below the $E7FF limit) and at
$E81B with this standalone 41-byte $33 body (net +36 bytes after reclaiming
the 5-byte stub), i.e. 28 bytes beyond the limit (exclusive end $E81C vs floor
$E800). Banking $33 would raise its caller SP bound from $05 to >= $0A, which
Owner ruling 1.A forbids for existing caller bounds (BLOCKED_CAPACITY;
docs/1020-multibank-formal.md). This test
checks a Python model of the project-own contract and static properties of the
source: the $2502 CR-low shadow with the $2503 $A5 initialization marker, AND
#$3F (BB+SB cleared), MPR0=$FF window with SEI, AR left at 5, C=0 on ok / C=1
when the shadow is uninitialized, balanced stack, no CR port read and no
CR-high write. It does not assemble or execute the source; there is no linked
$33 entry to run on the real core. Keep host model checks and real-core checks
distinct.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "prepared" / "slot_33.s"

SET_MASK = 0x00
CLEAR_MASK = 0xC0


def dspoff_model(shadow_lo, magic):
    """Initialized shadow -> clear BB+SB, C=0; else unchanged, C=1, no VDC write."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    new = (shadow_lo & ~CLEAR_MASK & 0xFF) | SET_MASK
    return new, magic, 0, new


class ModelTests(unittest.TestCase):
    def test_bb_sb_are_cleared_and_nothing_else_changes(self):
        for lo in (0x00, 0x40, 0x80, 0xC0, 0xFF, 0x4F, 0xB5):
            new, magic, carry, written = dspoff_model(lo, 0xA5)
            self.assertEqual((new, magic, carry, written), (lo & 0x3F, 0xA5, 0, lo & 0x3F))
            self.assertEqual(new & 0x3F, lo & 0x3F)
            self.assertEqual(new & 0xC0, 0)

    def test_uninitialized_shadow_rejects_without_side_effects(self):
        for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x5A)):
            self.assertEqual(dspoff_model(lo, magic), (lo, magic, 1, None))

    def test_applying_twice_is_stable(self):
        lo, _, _, _ = dspoff_model(0xF2, 0xA5)
        self.assertEqual(dspoff_model(lo, 0xA5), (lo, 0xA5, 0, lo))


def _code_lines(path):
    return [ln.split(";", 1)[0].strip() for ln in path.read_text(encoding="utf-8").splitlines()
            if ln.split(";", 1)[0].strip()]


class PreparedSourceTests(unittest.TestCase):
    def test_source_is_not_linked_as_an_override(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools"))
        from build_rom import overrides
        self.assertNotIn(0x33, overrides())
        self.assertFalse((ROOT / "src" / "overrides" / "slot_33.s").exists())

    def test_exports_the_slot_and_keeps_the_shadow_head(self):
        code = "\n".join(_code_lines(SRC))
        self.assertIn(".export api_slot_33", code)
        self.assertIn("api_slot_33:", code)
        self.assertIn("php", code)
        self.assertIn("pha", code)
        self.assertNotIn("phx", code)
        self.assertIn("lda $2503", code)
        self.assertIn("cmp #$A5", code)

    def test_window_discipline_and_no_port_reads(self):
        code = "\n".join(_code_lines(SRC))
        self.assertIn("st0 #$05", code)
        self.assertIn("tam #$01", code)
        self.assertIn("and #$3F", code)
        self.assertIn("sta a:$0002", code)
        # No CR/high-byte port read and no CR-high write.
        self.assertIsNone(re.search(r"\b(lda|sta)\s+(a:)?\$000[13]\b", code))
        # Validity check precedes the MPR0 window.
        self.assertLess(code.index("cmp #$A5"), code.index("sei"))
        self.assertLess(code.index("sei"), code.index("tam #$01"))
        # Exactly one CR select and one low-byte write.
        self.assertEqual(code.count("st0 #$05"), 1)
        self.assertEqual(code.count("sta a:$0002"), 1)

    def test_stack_contract_is_the_single_body_floor(self):
        # JSR + PHP + PHA (reject) and + MPR0 (ok): caller SP >= $05.
        text = SRC.read_text(encoding="utf-8")
        self.assertIn(">= $05", text)
        code = [line.split(";", 1)[0].strip() for line in text.splitlines()]
        code = [line for line in code if line and not line.startswith(".") and not line.endswith(":")]
        pushes = [line.split()[0] for line in code if line.split()[0] in ("php", "pha", "phx", "phy")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        self.assertIn("(caller_SP-3)", text)
        self.assertIn("(caller_SP-4)", text)


if __name__ == "__main__":
    unittest.main()
