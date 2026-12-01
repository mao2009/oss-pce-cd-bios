"""MA_DIV8U DEV contract (Issue #90, slot $50): exhaustive host model checks.

The model mirrors src/overrides/slot_50.s step by step: ZP $F7 (quotient), $F8
(divisor copy), $F9 (remainder), Y as the 8-round counter. Each iteration:
  quotient <<= 1; remainder = (remainder << 1) | msb(quotient)
  if carry-out or remainder >= divisor: remainder -= divisor; quotient |= 1
Divide-by-zero (project contract, mirrors slot $43 $FFFF convention):
  quotient $FF, remainder = dividend, C=1, V=0. Otherwise C=0, V=0.
N/Z reflect the quotient. This is not the System Card MA_DIV8U ABI; it only
checks that the emitted algorithm divides. MA_CBASIS is out of scope.

This does NOT test the assembled bytes; the assembled routine is exercised only
by a future real-core run (not in this PR). This is not the reference ABI.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from build_rom import overrides  # noqa: E402


def dev_div8u(n, d):
    """A=n dividend, X=d divisor -> (A quotient, X remainder, C, V, N, Z), as slot_50.s.

    ZP state: q=$F7 (quotient, shifted), dcopy=$F8, r=$F9 (remainder).
    Y is the round counter (saved/restored via PHY/PLY in the routine).
    """
    n &= 0xFF
    d &= 0xFF
    if d == 0:
        q, r, c = 0xFF, n, 1
        return q, r, c, 0, q >> 7, int(q == 0)
    q = n
    r = 0
    for _ in range(8):
        top = (q >> 7) & 1
        q = (q << 1) & 0xFF
        shifted = (r << 1) | top
        carry = shifted >> 8
        r = shifted & 0xFF
        if carry or r >= d:
            r = (r - d) & 0xFF
            q |= 1
    return q, r, 0, 0, q >> 7, int(q == 0)


def oracle(n, d):
    """Independent oracle: Python divmod, div-zero replaced by the project contract."""
    n &= 0xFF
    d &= 0xFF
    if d == 0:
        return 0xFF, n, 1, 0, 1, 0
    q, r = divmod(n, d)
    return q, r, 0, 0, q >> 7, int(q == 0)


class DevDiv8uModelTests(unittest.TestCase):
    def test_all_pairs_exhaustive(self):
        """Every 8-bit pair: model == oracle (65,536 cases, incl. 256 div-by-zero)."""
        for n in range(256):
            for d in range(256):
                self.assertEqual(oracle(n, d), dev_div8u(n, d), (n, d))

    def test_quotient_times_divisor_plus_remainder(self):
        for n in range(256):
            for d in range(1, 256):
                q, r, c, v, _, _ = dev_div8u(n, d)
                self.assertEqual((c, v), (0, 0), (n, d))
                self.assertEqual(q * d + r, n, (n, d))
                self.assertLess(r, d, (n, d))

    def test_divide_by_zero_is_the_project_contract(self):
        for n in (0x00, 0x01, 0x7B, 0xFF):
            self.assertEqual(dev_div8u(n, 0)[:4], (0xFF, n, 1, 0), n)
            self.assertEqual(dev_div8u(n, 0)[4:], (1, 0), n)
        self.assertEqual(dev_div8u(0, 0)[:2], (0xFF, 0x00))

    def test_named_edges(self):
        cases = {
            (0, 1): (0x00, 0x00, 0, 0, 0, 1),
            (255, 1): (0xFF, 0x00, 0, 0, 1, 0),
            (255, 255): (0x01, 0x00, 0, 0, 0, 0),
            (255, 2): (0x7F, 0x01, 0, 0, 0, 0),
            (7, 3): (0x02, 0x01, 0, 0, 0, 0),
            (0, 0): (0xFF, 0x00, 1, 0, 1, 0),
            (123, 0): (0xFF, 0x7B, 1, 0, 1, 0),
        }
        for (n, d), want in cases.items():
            self.assertEqual(want, dev_div8u(n, d), (n, d))
            self.assertEqual(want, oracle(n, d), (n, d))

    def test_no_carry_out_on_any_pair(self):
        """The 9th bit never appears for 8-bit operands (same argument as slot $43).

        Before each shift the remainder is below $80: for a divisor below $80 it is
        below the divisor; for a divisor of $80 or more the first 7 iterations
        subtract nothing, so the remainder is the 7-bit prefix of the dividend.
        Shifting a value below $80 never reaches $100, so the carry-out branch
        (bcs @sub) is UNREACHABLE and kept only for parity with src/math style.
        Exhaustive here (65,280 non-zero pairs) since 8-bit is cheap."""
        for n in range(256):
            for d in range(1, 256):
                self.assertEqual(0, self._carry_out_events(n, d), (n, d))

    @staticmethod
    def _carry_out_events(n, d):
        """Count carry-outs of the remainder shift over the 8 restoring iterations."""
        q, r, events = n & 0xFF, 0, 0
        for _ in range(8):
            top = (q >> 7) & 1
            q = (q << 1) & 0xFF
            shifted = (r << 1) | top
            if shifted >= 0x100:
                events += 1
            r = shifted & 0xFF
            if shifted >= 0x100 or r >= d:
                r = (shifted - d) & 0xFF
                q |= 1
        return events

    def test_slot_50_is_a_dev_override(self):
        self.assertIn(0x50, overrides())
        source = (ROOT / "src" / "overrides" / "slot_50.s").read_text(encoding="utf-8")
        self.assertIn("api_slot_50:", source)
        self.assertIn("rol $F9", source)  # remainder shift through carry
        self.assertIn("bne @loop", source)  # 8 restoring rounds

    def test_flags_and_y_are_saved_first_and_restored(self):
        source = (ROOT / "src" / "overrides" / "slot_50.s").read_text(encoding="utf-8")
        body = source.split("api_slot_50:", 1)[1]
        code = [ln.split(";", 1)[0].strip() for ln in body.splitlines()
                if ln.split(";", 1)[0].strip()]
        self.assertEqual(["php", "cld"], code[:2])  # P saved before binary mode
        self.assertIn("phy", code[:3])  # Y saved early
        self.assertEqual("rts", code[-1])
        # Both exits restore Y/P after setting the result flags post-PLP.
        self.assertGreaterEqual(sum(1 for op in code if op == "ply"), 2)
        self.assertGreaterEqual(sum(1 for op in code if op == "plp"), 2)

    def test_stack_pushes_and_pulls_balance(self):
        source = (ROOT / "src" / "overrides" / "slot_50.s").read_text(encoding="utf-8")
        body = source.split("api_slot_50:", 1)[1]
        code = [ln.split(";", 1)[0].strip().split()[0]
                for ln in body.splitlines() if ln.split(";", 1)[0].strip()]
        pushes = sum(1 for op in code if op in ("php", "phy", "pha"))
        pulls = sum(1 for op in code if op in ("plp", "ply", "pla"))
        self.assertEqual(pushes, 2)  # P + Y only; operands live in ZP $F7-$F9
        self.assertEqual(pulls, 4)  # two exits x (PLY + PLP)

    def test_zero_page_window_is_documented(self):
        import re
        source = (ROOT / "src" / "overrides" / "slot_50.s").read_text(encoding="utf-8")
        offsets = {m.group(1) for m in re.finditer(r"\$(F[789])\b", source)}
        self.assertEqual({"F7", "F8", "F9"}, offsets)


if __name__ == "__main__":
    unittest.main()
