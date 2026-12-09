import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from geargrafx_dev_cr import check, InvalidObservation, ContractViolation, STORE, SENTINEL, sentinel_byte, SHADOW_LO, SHADOW_MAGIC, SHADOW_VALID, SHADOW_HI_RSVD


def make_good_rows(seed_shadow=True):
    wram = bytearray(0x2000)
    for i in range(SENTINEL.__class__ and 16):
        wram[SENTINEL - 0x2000 + i] = sentinel_byte(i)
    # store record: A/P/X/Y/SP (A=0x12, P=masked 0x34&CF, X=0x56, Y=0x78, SP=0xFF)
    wram[STORE - 0x2000 + 0] = 0x12
    wram[STORE - 0x2000 + 1] = 0x34 & 0xCF
    wram[STORE - 0x2000 + 2] = 0x56
    wram[STORE - 0x2000 + 3] = 0x78
    wram[STORE - 0x2000 + 4] = 0xFF
    wram[STORE - 0x2000 + 7] = 0x00  # saved MPR0
    # shadow
    if seed_shadow:
        wram[SHADOW_LO - 0x2000] = 0x10  # want_lo for (cr_low=0x00, set=0x10, clear=0x00)
        wram[SHADOW_MAGIC - 0x2000] = SHADOW_VALID
    else:
        wram[SHADOW_LO - 0x2000] = 0xFF
        wram[SHADOW_MAGIC - 0x2000] = 0x00
    cold = {
        "phase": "cold",
        "pc": 0xF000,
        "sp": 0xFF,
        "mpr": [0, 0xF8, 0, 0, 0, 0, 0, 0],
        "work_ram_hex": wram.hex(),
        "vdc_ar": 5,
        "vdc_cr": 0x0010,  # want_vdc for seeded ok case
    }
    return [cold]


class R46CrObservationOrder(unittest.TestCase):
    def test_malformed_ram_wrong_pc_is_invalid_observation(self):
        # R45-E03: malformed observation must not be classified as contract violation.
        rows = make_good_rows()
        rows[0]["pc"] = 0xDEAD  # wrong
        rows[0]["work_ram_hex"] = "zzzz"  # malformed
        with self.assertRaises(InvalidObservation):
            check("bad", rows, 0xF000, 0x12, 0x56, 0x78, 0x34, 0xFF, 0x00, 0x00, 0x10, 0x00, True)

    def test_wrong_pc_valid_observation_is_contract_violation(self):
        rows = make_good_rows()
        rows[0]["pc"] = 0xDEAD
        with self.assertRaises(ContractViolation):
            check("bad", rows, 0xF000, 0x12, 0x56, 0x78, 0x34, 0xFF, 0x00, 0x00, 0x10, 0x00, True)

    def test_malformed_vdc_wrong_pc_is_invalid_observation(self):
        rows = make_good_rows()
        rows[0]["pc"] = 0xDEAD
        rows[0]["vdc_cr"] = "nope"
        with self.assertRaises(InvalidObservation):
            check("bad", rows, 0xF000, 0x12, 0x56, 0x78, 0x34, 0xFF, 0x00, 0x00, 0x10, 0x00, True)


if __name__ == "__main__":
    unittest.main()
