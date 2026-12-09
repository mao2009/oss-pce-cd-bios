"""R38-01: the EX_IRQOFF work-RAM preservation check must reject incomplete observations.

tests/integration/geargrafx_dev_ex_irqoff.py compares the full 8 KiB work RAM at the guest halt
against the expected canary/zero map. A dump that is shorter (or longer) than 8 KiB leaves bytes
unobserved, so it must never be reported as PASS. These tests pin the length gate and prove the
existing exclusions and the RAM-mismatch detection still behave.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_ex_irqoff as irqoff  # noqa: E402

WORK_RAM_BYTES = 0x2000
STACK = range(0x100, 0x200)          # $2100-$21FF
STORE = range(0x200, 0x204)          # $2200-$2203
CANARY = list(range(0x000, 0x100)) + list(range(0x800, 0x900))   # $2000-$20FF, $2800-$28FF


def good_dump():
    """Exactly 8 KiB with the expected canaries, plus junk in the excluded stack/store ranges."""
    ram = bytearray(WORK_RAM_BYTES)
    for offset in CANARY:
        ram[offset] = 0x5A
    for offset in STACK:
        ram[offset] = 0xA5      # transient JSR/PHA/PLP/RTI bytes: excluded
    for offset in STORE:
        ram[offset] = 0x11      # recorded A/P/X/Y: excluded
    return bytes(ram)


class WorkRamLengthTests(unittest.TestCase):
    def test_positive_control_exactly_8k_passes_and_exclusions_hold(self):
        irqoff.check_work_ram("positive", good_dump())

    def test_short_dump_is_rejected(self):
        for length in (0, 0x1000, WORK_RAM_BYTES - 1):
            with self.subTest(length=length), self.assertRaises(irqoff.ProbeRejected) as caught:
                irqoff.check_work_ram("short", good_dump()[:length])
            self.assertEqual(caught.exception.reason, "RAM_INCOMPLETE")

    def test_oversized_dump_is_rejected(self):
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            irqoff.check_work_ram("long", good_dump() + b"\x00")
        self.assertEqual(caught.exception.reason, "RAM_INCOMPLETE")

    def test_ram_mismatch_outside_exclusions_still_fires(self):
        ram = bytearray(good_dump())
        ram[0x300] = 0x01        # $2300: neither stack nor output store, expected $00
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            irqoff.check_work_ram("mismatch", bytes(ram))
        self.assertEqual(caught.exception.reason, "RAM_CHANGED")
        self.assertIn("$2300", str(caught.exception))

    def test_missing_canary_still_fires(self):
        ram = bytearray(good_dump())
        ram[0x080] = 0x00        # $2080: canary region, expected $5A
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            irqoff.check_work_ram("canary", bytes(ram))
        self.assertEqual(caught.exception.reason, "RAM_CHANGED")


if __name__ == "__main__":
    unittest.main()
