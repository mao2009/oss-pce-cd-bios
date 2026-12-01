"""W13-G arith diet: MA_SIN (slot $45) peephole equivalence pins.

Covers the two straight-line peepholes adopted in src/overrides/slot_45.s:

  1. quadrant test ``lda $F7 / and #$40 / beq`` -> ``bit $F7 / bvc`` (-2 bytes).
     BIT copies memory bit 6 into V, so ``bvc`` decides exactly what the old
     ``and #$40 / beq`` decided; clobbered N/Z are dead (``lda #64`` on the odd
     path / ``lda $F9`` on the even path rewrite them before the ``tay`` use).
  2. 16-bit negation ``0 - X:A`` via SEC/SBC (21 bytes) -> 1s-complement + 1
     via EOR/ADC (15 bytes, -6 bytes). Proven bit-exact for all 65536 inputs
     with 6502 ADC carry semantics below.

Both are local peepholes: same entry/exit, same stack depth, same flags and
registers at the routine boundary, same zero-page set ($F7/$F9/$FA), no new
calls (zero call overhead), table untouched. ABI stays project-own UNVERIFIED.

This file ADDS pins only; it does not modify any existing test.
"""
import importlib.util
import math
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "overrides" / "slot_45.s"


def _load_sin_dev_checks():
    """Read-only reuse of the owner's structural guard (no edits to that file)."""
    path = ROOT / "tests" / "host" / "test_ma_sin_dev.py"
    spec = importlib.util.spec_from_file_location("w13g_sin_dev_checks", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def adc8(acc, operand, carry_in):
    """Bit-exact 6502 ADC: (result byte, carry out)."""
    total = acc + operand + carry_in
    return total & 0xFF, 1 if total > 0xFF else 0


def eor_negate(hi, lo):
    """Bit-exact model of the new negation sequence (EOR/CLC/ADC/STA/TXA/EOR/ADC/TAX/LDA)."""
    a = lo ^ 0xFF
    nlo, carry = adc8(a, 1, 0)      # clc ; adc #1
    a = hi ^ 0xFF                   # txa ; eor #$FF
    nhi, _ = adc8(a, 0, carry)      # adc #0
    return nhi, nlo


def zero_minus(hi, lo):
    """Bit-exact model of the old negation sequence (SEC, 0 - lo, 0 - hi - borrow)."""
    nlo = (0 - lo) & 0xFFFF
    borrow = 0 if lo == 0 else 1
    nhi = (0 - hi - borrow) & 0xFF
    return nhi, nlo & 0xFF


def table_from_source():
    """Q15 table values T[0..64] parsed from the shipped slot_45.s (table untouched by the diet)."""
    text = SOURCE.read_text(encoding="utf-8")

    def _bytes(block):
        values = []
        for line in block.splitlines():
            line = line.split(";")[0].strip()
            if line.startswith(".byte"):
                values.extend(int(v.strip().lstrip("$"), 16) for v in line[len(".byte"):].split(","))
        return values

    lo_block = text.split("sin_lo:", 1)[1].split("sin_hi:", 1)[0]
    hi_block = text.split("sin_hi:", 1)[1]
    lo, hi = _bytes(lo_block), _bytes(hi_block)
    assert len(lo) == 65 and len(hi) == 65
    return [(h << 8) | l for l, h in zip(lo, hi)]


def oracle_sin(a):
    return math.floor(32767 * math.sin(2 * math.pi * a / 256) + 0.5)


def new_routine_model(a, table):
    """Python mirror of the dieted routine shape: BIT/BVC quadrant fold, EOR negate."""
    r = a & 63
    odd_quadrant = ((a >> 6) & 1) == 1      # V after BIT $F7; bvc not taken <=> odd
    index = (64 - r) if odd_quadrant else r
    value = table[index]
    if a & 0x80:
        hi, lo = (value >> 8) & 0xFF, value & 0xFF
        nhi, nlo = eor_negate(hi, lo)
        w = (nhi << 8) | nlo           # X:A bytes the routine returns; interpret as signed
        value = w if w < 0x8000 else w - 0x10000
    return value


# 6502 instruction sizes for every mnemonic touched by the diet (addr-mode -> bytes).
SIZES = {
    ("lda", "zp"): 2, ("lda", "imm"): 2,
    ("and", "imm"): 2,
    ("beq", "rel"): 2, ("bvc", "rel"): 2,
    ("bit", "zp"): 2,
    ("sta", "zp"): 2, ("stx", "zp"): 2, ("ldx", "zp"): 2,
    ("sbc", "zp"): 2,
    ("eor", "imm"): 2, ("adc", "imm"): 2,
    ("sec", "impl"): 1, ("clc", "impl"): 1, ("txa", "impl"): 1, ("tax", "impl"): 1,
}


class QuadrantDecisionTests(unittest.TestCase):
    def test_bvc_decides_like_and40_beq_for_every_angle(self):
        """V after BIT $F7 is bit 6 of a, so bvc-taken <=> (a & $40) == 0, for all 256 angles."""
        for a in range(256):
            v = (a >> 6) & 1            # V flag after BIT with memory bit 6
            bvc_taken = (v == 0)
            old_beq_taken = ((a & 0x40) == 0)
            self.assertEqual(bvc_taken, old_beq_taken, a)


class NegationIdentityTests(unittest.TestCase):
    def test_eor_negate_equals_zero_minus_exhaustively(self):
        """New EOR/ADC negation == old SEC/SBC 0-minus for every 16-bit input (bit-exact carries)."""
        for word in range(65536):
            hi, lo = (word >> 8) & 0xFF, word & 0xFF
            self.assertEqual(eor_negate(hi, lo), zero_minus(hi, lo), f"{word:#06x}")

    def test_eor_negate_is_arithmetic_negation_exhaustively(self):
        """New sequence computes (-word) mod 65536 for every 16-bit input."""
        for word in range(65536):
            hi, lo = (word >> 8) & 0xFF, word & 0xFF
            nhi, nlo = eor_negate(hi, lo)
            self.assertEqual((nhi << 8) | nlo, (-word) & 0xFFFF, f"{word:#06x}")


class EndToEndModelTests(unittest.TestCase):
    def test_dieted_shape_matches_oracle_for_all_angles(self):
        """Quadrant fold via bit 6 + EOR negation reproduces the oracle on all 256 angles."""
        table = table_from_source()
        for a in range(256):
            self.assertEqual(new_routine_model(a, table), oracle_sin(a), a)

    def test_negated_extremes(self):
        """T[0] = 0 negates to 0 (a=128); T[64] = 32767 negates to -32767 (a=192)."""
        table = table_from_source()
        self.assertEqual(table[0], 0)
        self.assertEqual(table[64], 32767)
        self.assertEqual(new_routine_model(128, table), 0)
        self.assertEqual(new_routine_model(192, table), -32767)
        self.assertEqual(new_routine_model(0, table), 0)
        self.assertEqual(new_routine_model(64, table), 32767)


class SourceShapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = SOURCE.read_text(encoding="utf-8")
        body = cls.text.split("api_slot_45:", 1)[1].split("; Q15 quarter-wave table", 1)[0]
        cls.code = [ln.split(";")[0].strip() for ln in body.splitlines()]
        cls.code = [ln for ln in cls.code if ln]

    def test_owner_structural_guard_still_passes(self):
        """The owner's source_problems guard (read-only reuse) accepts the dieted source."""
        mod = _load_sin_dev_checks()
        self.assertEqual(mod.source_problems(self.text), [])

    def test_entry_exit_and_table_reads_kept(self):
        self.assertEqual(self.code[:3], ["php", "cld", "phy"])
        self.assertEqual(self.code[-3:], ["ply", "plp", "rts"])
        self.assertIn("lda sin_lo,y", self.text)
        self.assertIn("ldx sin_hi,y", self.text)

    def test_new_sequences_present_old_sequences_gone(self):
        self.assertIn("bit $F7", self.text)
        self.assertIn("bvc idx_even", self.text)
        for line in self.code:
            self.assertNotEqual(line, "and #$40")
        self.assertNotIn("stx $F9", self.code)
        self.assertNotIn("sbc $FA", self.code)
        for want in ("eor #$FF", "adc #1", "adc #0", "txa", "tax"):
            self.assertIn(want, self.code)

    def test_no_nops_added(self):
        """Diet must not add NOP padding (nop removal is on the rejected list; none added here)."""
        for line in self.code:
            self.assertNotEqual(line.split()[0], "nop")

    def test_measured_net_shrink_is_minus_8_bytes(self):
        """Instruction-size accounting of exactly the touched sequences: (6+21) -> (4+15) = -8."""
        old_quad = [("lda", "zp"), ("and", "imm"), ("beq", "rel")]
        new_quad = [("bit", "zp"), ("bvc", "rel")]
        old_neg = [("sta", "zp"), ("stx", "zp"), ("sec", "impl"), ("lda", "imm"), ("sbc", "zp"),
                   ("sta", "zp"), ("lda", "imm"), ("sbc", "zp"), ("sta", "zp"), ("lda", "zp"),
                   ("ldx", "zp")]
        new_neg = [("eor", "imm"), ("clc", "impl"), ("adc", "imm"), ("sta", "zp"), ("txa", "impl"),
                   ("eor", "imm"), ("adc", "imm"), ("tax", "impl"), ("lda", "zp")]
        old_total = sum(SIZES[i] for i in old_quad + old_neg)
        new_total = sum(SIZES[i] for i in new_quad + new_neg)
        self.assertEqual((old_total, new_total, new_total - old_total), (27, 19, -8))


if __name__ == "__main__":
    unittest.main()
