"""MODEL-ONLY host check of the DEV EX_SPRON/EX_SPROFF contracts (slots $30/$31).

Not the System Card ABI.

$30 sets and $31 clears the HuC6270 sprite-display bit (VDC CR R05, bit 6 = SB),
preserving every other CR bit and register (A/X/Y/P; C=0 on ok, C=1 when the
shadow is uninitialized), balancing the stack and writing no RAM outside the
call's own transient stack slots. The routine owns CR low in the work-RAM shadow
at $2502 (magic $A5 at $2503) instead of reading the CR port, because the pinned
core returns stale data for CR port reads.

This host test checks Python models of those contracts and static properties of
the assembly sources. It does NOT assemble or execute the overrides by itself:
the assembled bodies are executed by tests/integration/geargrafx_dev_spr.py
(pinned cc65 + Geargrafx), judged against the independent vdc_cr probe.
Keep host model checks and real-core checks distinct.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPRON = ROOT / "src" / "overrides" / "slot_30.s"
SPROFF = ROOT / "src" / "overrides" / "slot_31.s"
SPEC = ROOT / "spec" / "dev_implementations.json"

SB = 0x40


def spron_model(shadow_lo, magic):
    """Initialized shadow -> SB set, C=0; uninitialized -> reject, no write."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    applied = (shadow_lo | SB) & 0xFF
    return applied, 0xA5, 0, applied


def sproff_model(shadow_lo, magic):
    """Initialized shadow -> SB cleared, C=0; uninitialized -> reject, no write."""
    if magic != 0xA5:
        return shadow_lo, magic, 1, None
    applied = shadow_lo & ~SB & 0xFF
    return applied, 0xA5, 0, applied


def _code_lines(src_path):
    lines = []
    for line in src_path.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0].strip()
        if not code or code.startswith(".") or code.endswith(":"):
            continue
        lines.append(code)
    return lines


class ModelContractTests(unittest.TestCase):
    def test_spron_sets_only_sb(self):
        for lo in (0x00, 0x01, 0x3F, 0x40, 0x80, 0xBF, 0xC0, 0xFF, 0x12, 0xB7):
            with self.subTest(shadow_lo=hex(lo)):
                got_lo, got_magic, carry, written = spron_model(lo, 0xA5)
                self.assertEqual((got_lo, got_magic, carry, written), (lo | SB, 0xA5, 0, lo | SB))
                self.assertEqual(got_lo & ~SB & 0xFF, lo & ~SB & 0xFF)

    def test_sproff_clears_only_sb(self):
        for lo in (0x00, 0x01, 0x3F, 0x40, 0x80, 0xBF, 0xC0, 0xFF, 0x12, 0xB7):
            with self.subTest(shadow_lo=hex(lo)):
                got_lo, got_magic, carry, written = sproff_model(lo, 0xA5)
                self.assertEqual((got_lo, got_magic, carry, written), (lo & ~SB & 0xFF, 0xA5, 0, lo & ~SB & 0xFF))
                self.assertEqual(got_lo & SB, 0)

    def test_uninitialized_shadow_rejects_without_side_effects(self):
        for model in (spron_model, sproff_model):
            for lo, magic in ((0x00, 0x00), (0xFF, 0x00), (0x12, 0x00), (0x00, 0x5A),
                              (0x40, 0xA4), (0x40, 0xA6), (0xC0, 0xFF)):
                with self.subTest(model=model.__name__, shadow_lo=hex(lo), magic=hex(magic)):
                    self.assertEqual(model(lo, magic), (lo, magic, 1, None))

    def test_wrong_marker_mutation_rejects(self):
        for magic in (0x00, 0x01, 0xA4, 0xA6, 0x5A, 0xFF, 0xB5):
            with self.subTest(magic=hex(magic)):
                self.assertEqual(spron_model(0x3F, magic)[2:], (1, None))
                self.assertEqual(sproff_model(0x3F, magic)[2:], (1, None))

    def test_applying_twice_is_stable(self):
        for model in (spron_model, sproff_model):
            lo, magic, carry, written = model(0x12, 0xA5)
            self.assertEqual(model(lo, magic), (lo, magic, 0, written))

    def test_pair_round_trip_preserves_other_bits(self):
        for lo in (0x00, 0x01, 0x80, 0x3F, 0xFF, 0xB7):
            with self.subTest(shadow_lo=hex(lo)):
                on, _, _, _ = spron_model(lo, 0xA5)
                off, _, _, _ = sproff_model(on, 0xA5)
                self.assertEqual(off, lo & ~SB & 0xFF)
                back_on, _, _, _ = spron_model(off, 0xA5)
                self.assertEqual(back_on, off | SB)

    def test_desync_is_out_of_contract_not_an_error(self):
        # $A5 marks "seeded", not "matches hardware": a stale shadow is applied
        # with C=0 and no error, hence the caller's re-seed discipline.
        self.assertEqual(spron_model(0x00, 0xA5), (0x40, 0xA5, 0, 0x40))
        self.assertEqual(sproff_model(0x40, 0xA5), (0x00, 0xA5, 0, 0x00))

    def test_cr_high_byte_is_never_part_of_the_model(self):
        for model in (spron_model, sproff_model):
            for lo in (0x00, 0x3F, 0xFF):
                written = model(lo, 0xA5)[3]
                self.assertIsNotNone(written)
                self.assertLessEqual(written, 0xFF)


class AssemblyStaticTests(unittest.TestCase):
    def _shared(self, path, mask_op, mask_value):
        code = _code_lines(path)
        text = path.read_text(encoding="utf-8")
        # MPR0 window + IRQ mask, absolute VDC operands.
        for item in ("sei", "tma #$01", "tam #$01", "sta a:$0002"):
            self.assertIn(item, code)
        # CR selected exactly once (R05), left there.
        select = [line for line in code if line == "st0 #$05" or line == "sta a:$0000"]
        self.assertEqual(select, ["st0 #$05"])
        # Exact bit operation for this slot.
        self.assertIn(f"{mask_op} #{mask_value}", code)
        # No CR port read and no CR-high write.
        self.assertFalse(any(re.match(r"lda\s+a:\$000[23]\b", line) for line in code))
        self.assertNotIn("$0003", text)
        # Exactly one CR data write.
        self.assertEqual(code.count("sta a:$0002"), 1)
        # Shadow publish precedes the VDC write; marker is never written.
        self.assertLess(code.index("sta $2502"), code.index("sta a:$0002"))
        self.assertNotIn("sta $2503", code)
        # Validity check precedes the MPR0 window.
        self.assertLess(code.index("cmp #$A5"), code.index("sei"))
        # Push/pull depth: flags, A, MPR0.
        pushes = [line.split()[0] for line in code if line.split()[0] in ("php", "phy", "phx", "pha")]
        self.assertEqual(pushes, ["php", "pha", "pha"])
        pulls = [line.split()[0] for line in code if line.split()[0] in ("plp", "ply", "plx", "pla")]
        self.assertEqual(pulls, ["pla", "pla", "plp", "pla", "plp"])
        # X/Y/stack-pointer never touched.
        tokens = [token for line in code for token in line.split()]
        for op in ("tax", "tay", "txa", "tya", "tsx", "txs", "inx", "iny", "dex", "dey",
                   "phx", "phy", "plx", "ply", "ldx", "ldy", "stx", "sty"):
            self.assertNotIn(op, tokens, f"{op} must not appear")
        # Result convention: clc before ok rts, sec before reject rts.
        self.assertEqual(code[code.index("clc") + 1], "rts")
        self.assertEqual(code[code.index("sec") + 1], "rts")
        self.assertEqual(code[-1], "rts")

    def test_spron_source(self):
        self._shared(SPRON, "ora", "$40")

    def test_sproff_source(self):
        self._shared(SPROFF, "and", "$BF")

    def test_no_other_mmio_or_zero_page_writes(self):
        for path in (SPRON, SPROFF):
            code = "\n".join(_code_lines(path)).lower()
            self.assertNotRegex(code, r"\$04[0-9a-f]{2}\b")   # VCE
            self.assertNotRegex(code, r"\$08[0-9a-f]{2}\b")   # PSG
            self.assertNotRegex(code, r"\$10[0-9a-f]{2}\b")   # joypad
            self.assertNotRegex(code, r"\$18[0-9a-f]{2}\b")   # CD/ADPCM
            self.assertNotRegex(code, r"\$1[89][0-9a-f]{2}\b")  # CD/ADPCM window
            for line in _code_lines(path):
                if "$20" in line or "$21" in line:
                    self.assertTrue(line.startswith(("lda $2503", "sta $2502")),
                                    f"unexpected work-RAM/stack access: {line}")

    def test_family_masks_stay_distinct(self):
        # Regression guard: adding $30/$31 must not change the existing heads.
        expected = {
            "slot_2E.s": "ora #$80",
            "slot_2F.s": "and #$7F",
            "slot_32.s": "ora #$C0",
        }
        for name, op in expected.items():
            code = _code_lines(ROOT / "src" / "overrides" / name)
            self.assertIn(op, code, f"{name} lost its mask")


class LedgerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(SPEC.read_text(encoding="utf-8"))

    def _slot(self, name):
        return next(s for s in self.data["slots"] if s.get("candidate_name") == name)

    def test_spron_ledger_entry(self):
        slot = self._slot("EX_SPRON")
        self.assertEqual(slot["id"], 0x30)
        self.assertEqual(slot["state"], "NOT_READY")
        self.assertEqual(slot["implementation"]["source"], "src/overrides/slot_30.s")
        self.assertIn("tests/host/test_ex_spron_sproff_dev.py", slot["host_evidence"])
        self.assertIn("tests/integration/geargrafx_dev_spr.py", slot["real_core_evidence"])
        self.assertEqual(slot["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertIsNone(slot["approval"]["approved_by"])

    def test_sproff_ledger_entry(self):
        slot = self._slot("EX_SPROFF")
        self.assertEqual(slot["id"], 0x31)
        self.assertEqual(slot["state"], "NOT_READY")
        self.assertEqual(slot["implementation"]["source"], "src/overrides/slot_31.s")
        self.assertIn("tests/host/test_ex_spron_sproff_dev.py", slot["host_evidence"])
        self.assertIn("tests/integration/geargrafx_dev_spr.py", slot["real_core_evidence"])
        self.assertEqual(slot["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertIsNone(slot["approval"]["approved_by"])

    def test_never_promotes_reference_abi(self):
        for name in ("EX_SPRON", "EX_SPROFF"):
            slot = self._slot(name)
            self.assertFalse(slot.get("genuine_abi_verified", False))
            self.assertNotEqual(slot["abi_contract"]["status"], "VERIFIED")


if __name__ == "__main__":
    unittest.main()
