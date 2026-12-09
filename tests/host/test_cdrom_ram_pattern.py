"""Host-side check of the cdrom_ram_64k_probe pattern pair (R35-03).

The probe in tests/integration/cdrom_ram_64k_probe.s writes and reads back every
byte of CD-ROM RAM banks $80-$87 with A = lo ^ hi ^ bank and
B = (lo + 2*hi + bank) mod 256. The earlier pair was A and its complement ~A:
because B was a function of A, distinct addresses with the same lo ^ hi aliased
undetected (for example $4000 and $4101). The tests below record that negative
and check the replacement pair is address-discriminating.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from geargrafx_mpr_bank_probe import pattern_a, pattern_b, pattern_pair_injective  # noqa: E402


def old_pattern_b(lo: int, hi: int, bank: int) -> int:
    """The previous pattern B: the bitwise complement of pattern A."""
    return (~pattern_a(lo, hi, bank)) & 0xFF


class CdromRamPatternTest(unittest.TestCase):
    def test_old_pair_aliases_where_new_pair_distinguishes(self):
        # $4000 and $4101 are distinct addresses that share lo ^ hi (bank fixed).
        old_4000 = (pattern_a(0x00, 0x40, 0x80), old_pattern_b(0x00, 0x40, 0x80))
        old_4101 = (pattern_a(0x01, 0x41, 0x80), old_pattern_b(0x01, 0x41, 0x80))
        self.assertEqual(old_4000, old_4101)
        new_4000 = (pattern_a(0x00, 0x40, 0x80), pattern_b(0x00, 0x40, 0x80))
        new_4101 = (pattern_a(0x01, 0x41, 0x80), pattern_b(0x01, 0x41, 0x80))
        self.assertNotEqual(new_4000, new_4101)

    def test_pattern_pair_is_injective_over_all_64k_addresses(self):
        self.assertTrue(pattern_pair_injective())

    def test_bank_change_is_visible_in_both_patterns(self):
        for lo, hi in ((0x00, 0x40), (0xFF, 0x5F), (0x23, 0x51)):
            self.assertNotEqual(pattern_a(lo, hi, 0x80), pattern_a(lo, hi, 0x81))
            self.assertNotEqual(pattern_b(lo, hi, 0x80), pattern_b(lo, hi, 0x81))


if __name__ == "__main__":
    unittest.main()
