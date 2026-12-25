"""Permanent regression tests for the minimal explicit G5 build contract (#1216).

Covers the exclusion combinations using the actual sources:
  - none
  - $47 only
  - $33 only (allowed: G5 dispatches $E099 to the experimental BOOT body)
  - both
$42 is excluded as well: it is a bank0 dispatcher to bank4 in the normal DEV
map, while a G5 image has only bank0 and $FF padding in every other bank.
$3F/$44/$45 are excluded for the same API-unit fail-closed reason (their
dispatchers target banks a G5 image leaves $FF); $46 stays linked because
excluding $45 already redirects its tail jump to the $45 fallback stub.
"""
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import build_rom


ROOT = Path(__file__).resolve().parents[2]


class G5MinimalContractTests(unittest.TestCase):
    def test_constants(self):
        self.assertNotIn(0x33, build_rom.G5_REQUIRED_API_SLOTS)
        self.assertEqual(build_rom.G5_EXCLUDABLE_API_SLOTS,
                         frozenset({0x01, 0x10, 0x33, 0x3F, 0x42, 0x44, 0x45, 0x47, 0x4A}))
        self.assertNotIn(0x42, build_rom.G5_REQUIRED_API_SLOTS)
        for slot in (0x3F, 0x44, 0x45):
            self.assertNotIn(slot, build_rom.G5_REQUIRED_API_SLOTS)

    def test_actual_sources_exist(self):
        # $47 actual source (committed fixture) and $33 actual source.
        self.assertTrue((ROOT / "tests" / "fixtures" / "slot_47.s").is_file())
        self.assertTrue((ROOT / "tests" / "fixtures" / "slot_33.s").is_file())
        self.assertTrue((ROOT / "src" / "ex_cr_family.s").is_file())

    def test_none_excluded(self):
        build_rom.validate_g5_build_contract(excluded_slots=set())

    def test_47_only_excluded(self):
        build_rom.validate_g5_build_contract(excluded_slots={0x47})

    def test_33_only_excluded_allowed(self):
        self.assertTrue(build_rom.validate_g5_build_contract(excluded_slots={0x33}))

    def test_both_excluded_allowed(self):
        self.assertTrue(build_rom.validate_g5_build_contract(excluded_slots={0x47, 0x33}))

    def test_aliases_removed(self):
        for name in ("G5_EXCLUSION_CONTRACT", "G5_API_CONTRACT",
                     "G5_SLOT_CONTRACT", "G5_CONTRACT", "G5_BUILD_CONTRACT"):
            self.assertFalse(hasattr(build_rom, name), name)


if __name__ == "__main__":
    unittest.main()
