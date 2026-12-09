import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from geargrafx_dev_dspon import build_mutant, find_unique_anchor, MutantConstructionError, validate_anchor_position


class R46DsponMutantConstruction(unittest.TestCase):
    def test_missing_anchor_rejected(self):
        data = b"\x00" * 16
        with self.assertRaises(MutantConstructionError):
            find_unique_anchor(data, b"\x09\xC0", 0, 16, "missing")

    def test_duplicate_anchor_rejected(self):
        data = b"\x00\x09\xC0\x00\x09\xC0\x00"
        with self.assertRaises(MutantConstructionError):
            find_unique_anchor(data, b"\x09\xC0", 0, len(data), "dup")

    def test_replacement_length_mismatch_rejected(self):
        data = b"\x00\x09\xC0\x00"
        with self.assertRaises(MutantConstructionError):
            build_mutant(data, b"\x09\xC0", b"\x09", 0, len(data), "badlen")

    def test_anchor_outside_window_rejected(self):
        data = b"\x00\x09\xC0\x00"
        with self.assertRaises(MutantConstructionError):
            find_unique_anchor(data, b"\x09\xC0", 0, 2, "window")

    def test_identical_replacement_rejected(self):
        data = b"\x00\x09\xC0\x00"
        with self.assertRaises(MutantConstructionError):
            build_mutant(data, b"\x09\xC0", b"\x09\xC0", 0, len(data), "same")

    def test_anchor_not_on_instruction_boundary_rejected(self):
        # spans say instruction starts at 2, size 2; anchor at 3 is mid-instruction
        spans = [{"file_offset": 2, "cpu_addr": 0xE002, "size": 2, "bytes": b"\x09\xC0"}]
        with self.assertRaises(MutantConstructionError):
            validate_anchor_position(3, b"\xC0", spans, 2, 4, "mid")


if __name__ == "__main__":
    unittest.main()
