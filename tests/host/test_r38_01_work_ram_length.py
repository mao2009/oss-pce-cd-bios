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


HALT = 0xE100
SP = 0xFF
A, X, Y, P_IN = 0x12, 0x34, 0x56, 0x00


def loaded_row():
    """A loaded observation with the MPR/VDC/IRQ fields the preservation checks read."""
    return {"phase": "loaded",
            "mpr": [0x10, 0xF8, 0x11, 0x12, 0x13, 0x14, 0x15, 0],
            "vdc_cr": 0, "vdc_dcr": 0, "idr": 0, "irr": 0}


def cold_row(ram_hex):
    """A cold observation that passes every check before work RAM, with the dump overridable."""
    return {"phase": "cold", "pc": HALT, "a": A, "x": X, "y": Y, "p": P_IN, "sp": SP,
            "mpr": [irqoff.MPR0_CALL, 0xF8, 0x11, 0x12, 0x13, 0x14, 0x15, 0],
            "work_ram_hex": ram_hex, "vdc_ar": 0, "vdc_r0": irqoff.VDC_R0_INIT,
            "vdc_cr": 0, "vdc_dcr": 0, "idr": 0, "irr": 0}


def good_ram_with_store():
    """Exactly 8 KiB with the expected canaries and the recorded A/P/X/Y at $2200."""
    ram = bytearray(good_dump())
    ram[STORE.start:STORE.stop] = bytes([A, 0x04, X, Y])   # P: I set, every other bit preserved
    return bytes(ram)


class ObservationClassificationTests(unittest.TestCase):
    """A missing or malformed observation is classified, never an uncaught exception or PASS."""

    def check(self, rows):
        return irqoff.check("classify", rows, HALT, A, X, Y, P_IN, SP)

    def test_missing_required_key_is_blocked_not_keyerror(self):
        cold = cold_row(good_ram_with_store().hex())
        del cold["pc"]
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check([loaded_row(), cold])
        self.assertEqual(caught.exception.reason, "BLOCKED")

    def test_missing_phase_is_blocked(self):
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check([loaded_row()])        # no cold observation at all
        self.assertEqual(caught.exception.reason, "BLOCKED")

    def test_non_list_mpr_is_invalid_observation(self):
        cold = cold_row(good_ram_with_store().hex())
        cold["mpr"] = "not-a-list"
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check([loaded_row(), cold])
        self.assertEqual(caught.exception.reason, "OBSERVATION_INVALID")

    def test_malformed_ram_hex_is_ram_invalid(self):
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check([loaded_row(), cold_row("not hex")])
        self.assertEqual(caught.exception.reason, "RAM_INVALID")

    def test_short_dump_through_check_is_never_pass(self):
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check([loaded_row(), cold_row(good_ram_with_store()[:0x1000].hex())])
        self.assertEqual(caught.exception.reason, "RAM_INCOMPLETE")


if __name__ == "__main__":
    unittest.main()
