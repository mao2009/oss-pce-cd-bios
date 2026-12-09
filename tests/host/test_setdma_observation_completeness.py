"""EX_SETDMA $3B real-core judge: incomplete observations must never be PASS.

tests/integration/geargrafx_dev_setdma.py judges a Geargrafx run against the
project-own slot $3B contract.  These host tests pin the pre-judgment
observation gate (missing/ill-typed fields are BLOCKED, a non-8 KiB work-RAM
dump is RAM_INCOMPLETE) and prove the RAM check still detects a real change,
so the integration test cannot pass by silently ignoring an unobserved field.
No emulator is run here.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import geargrafx_dev_setdma as setdma  # noqa: E402

WORK_RAM_BYTES = 0x2000
STACK = range(0x100, 0x200)          # $2100-$21FF
STORE = range(0x200, 0x204)          # $2200-$2203
MARK = range(0x300, 0x302)           # $2300-$2301


def good_row(**over):
    """A complete, well-typed observation row with an all-zero 8 KiB work RAM dump."""
    row = {"pc": 0xE000, "a": 0x34, "x": 0x12, "y": 0x5A, "p": 0xCC, "sp": 0xFF,
           "vdc_ar": 0x11, "vdc_r0": 0x1357, "vdc_r6": 0x0155, "vdc_r17": 0x1234,
           "vdc_cr": 0, "vdc_dcr": 0, "mpr": [0xFF, 0xF8, 0, 0, 0, 0, 0, 0],
           "work_ram_hex": "00" * WORK_RAM_BYTES}
    row.update(over)
    return row


class ObservationCompletenessTests(unittest.TestCase):
    def test_positive_control_is_accepted(self):
        self.assertEqual(setdma.require_observation("ok", good_row()), bytes(WORK_RAM_BYTES))

    def test_missing_vdc_observable_is_blocked(self):
        row = good_row()
        del row["vdc_r17"]
        with self.assertRaises(setdma.ProbeRejected) as caught:
            setdma.require_observation("missing", row)
        self.assertEqual(caught.exception.reason, "BLOCKED")

    def test_ill_typed_cpu_field_is_blocked(self):
        for value in (True, "0x12", -1, 0x100):
            with self.subTest(value=value), self.assertRaises(setdma.ProbeRejected) as caught:
                setdma.require_observation("bad", good_row(x=value))
            self.assertEqual(caught.exception.reason, "BLOCKED")

    def test_malformed_mpr_snapshot_is_blocked(self):
        for value in ([0xFF], [0xFF] * 9, [0xFF, 0xF8, 0, 0, 0, 0, 0, 0x100]):
            with self.subTest(value=value), self.assertRaises(setdma.ProbeRejected) as caught:
                setdma.require_observation("mpr", good_row(mpr=value))
            self.assertEqual(caught.exception.reason, "BLOCKED")

    def test_short_or_oversized_ram_dump_is_incomplete(self):
        for length in (0, 0x1000, WORK_RAM_BYTES - 1, WORK_RAM_BYTES + 1):
            with self.subTest(length=length), self.assertRaises(setdma.ProbeRejected) as caught:
                setdma.require_observation("ram", good_row(work_ram_hex="00" * length))
            self.assertEqual(caught.exception.reason, "RAM_INCOMPLETE")

    def test_non_hex_ram_dump_is_blocked(self):
        with self.assertRaises(setdma.ProbeRejected) as caught:
            setdma.require_observation("hex", good_row(work_ram_hex="zz" * WORK_RAM_BYTES))
        self.assertEqual(caught.exception.reason, "BLOCKED")


class WorkRamCheckTests(unittest.TestCase):
    def good_dump(self):
        ram = bytearray(WORK_RAM_BYTES)
        for offset in list(STACK) + list(STORE) + list(MARK):
            ram[offset] = 0xA5      # excluded transients/outputs/mark
        return bytes(ram)

    def test_positive_control_passes_with_exclusions(self):
        setdma.check_work_ram("ok", self.good_dump())

    def test_change_outside_exclusions_fires(self):
        ram = bytearray(self.good_dump())
        ram[0x302] = 0x01           # $2302: outside stack/store/mark
        with self.assertRaises(setdma.ProbeRejected) as caught:
            setdma.check_work_ram("changed", bytes(ram))
        self.assertEqual(caught.exception.reason, "RAM_CHANGED")
        self.assertIn("$2302", str(caught.exception))

    def test_short_dump_is_incomplete_even_if_bytes_match(self):
        with self.assertRaises(setdma.ProbeRejected) as caught:
            setdma.check_work_ram("short", self.good_dump()[:-1])
        self.assertEqual(caught.exception.reason, "RAM_INCOMPLETE")


if __name__ == "__main__":
    unittest.main()
