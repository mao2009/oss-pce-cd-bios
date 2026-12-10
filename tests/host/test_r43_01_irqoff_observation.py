"""R43-01: the EX_IRQOFF judge must validate an observation before judging the contract.

tests/integration/geargrafx_dev_ex_irqoff.py only checked that required keys existed
and that MPR was a list.  Two rows carrying the same invalid value (null IDR, a string
IRR, an out-of-range VDC word, a bool in MPR, a 7- or 9-element MPR) therefore passed
the equality checks, and an I=0 mutation observation could be reported as the expected
`I_NOT_SET` rejection even though its observation data was invalid.  These tests pin
the per-width completeness gate: incomplete or invalid observations are never PASS and
never the expected mutation reason.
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
HALT = 0xE100
SP = 0xFF
A, X, Y, P_IN = 0x12, 0x34, 0x56, 0x00


def good_dump():
    """Exactly 8 KiB with the expected canaries, junk only in the excluded ranges."""
    ram = bytearray(WORK_RAM_BYTES)
    for offset in CANARY:
        ram[offset] = 0x5A
    for offset in STACK:
        ram[offset] = 0xA5
    for offset in STORE:
        ram[offset] = 0x11
    return bytes(ram)


def good_ram_with_store(p=0x04, a=A, x=X, y=Y):
    """Exactly 8 KiB with the recorded A/P/X/Y at $2200 (P defaults to I set)."""
    ram = bytearray(good_dump())
    ram[STORE.start:STORE.stop] = bytes([a, p, x, y])
    return bytes(ram)


def loaded_row():
    return {"phase": "loaded",
            "mpr": [0x10, 0xF8, 0x11, 0x12, 0x13, 0x14, 0x15, 0],
            "vdc_cr": 0, "vdc_dcr": 0, "idr": 0, "irr": 0}


DEFAULT_RAM = object()


def cold_row(ram_hex=DEFAULT_RAM):
    return {"phase": "cold", "pc": HALT, "a": A, "x": X, "y": Y, "p": P_IN, "sp": SP,
            "mpr": [irqoff.MPR0_CALL, 0xF8, 0x11, 0x12, 0x13, 0x14, 0x15, 0],
            "work_ram_hex": (good_ram_with_store().hex() if ram_hex is DEFAULT_RAM else ram_hex),
            "vdc_ar": 0, "vdc_r0": irqoff.VDC_R0_INIT,
            "vdc_cr": 0, "vdc_dcr": 0, "idr": 0, "irr": 0}


class IrqoffObservationCompletenessTests(unittest.TestCase):
    def check(self, rows):
        return irqoff.check("complete", rows, HALT, A, X, Y, P_IN, SP)

    def rejected(self, rows, reason="OBSERVATION_INVALID"):
        with self.assertRaises(irqoff.ProbeRejected) as caught:
            self.check(rows)
        self.assertEqual(caught.exception.reason, reason, str(caught.exception))
        return caught.exception

    def mutate(self, key, value, phase="cold"):
        cold, loaded = cold_row(), loaded_row()
        (cold if phase == "cold" else loaded)[key] = value
        return [loaded, cold]

    # ---- positive control -------------------------------------------------
    def test_valid_observation_passes_the_contract_checks(self):
        observed = self.check([loaded_row(), cold_row()])
        self.assertEqual((observed["observed"]["a"], observed["observed"]["x"],
                          observed["observed"]["y"], observed["observed"]["p"]),
                         (A, X, Y, 0x04))

    def test_upper_bound_values_are_accepted(self):
        cold = {"phase": "cold", "pc": 0xFFFF, "a": 0xFF, "x": 0xFF, "y": 0xFF, "p": 0xFF, "sp": 0xFF,
                "mpr": [irqoff.MPR0_CALL, 0xF8, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0],
                "work_ram_hex": good_ram_with_store(0xFF, 0xFF, 0xFF, 0xFF).hex(),
                "vdc_ar": 0, "vdc_r0": irqoff.VDC_R0_INIT,
                "vdc_cr": 0xFFFF, "vdc_dcr": 0xFFFF, "idr": 0xFF, "irr": 0xFF}
        loaded = {"phase": "loaded", "mpr": [0, 0xF8] + [0xFF] * 5 + [0],
                  "vdc_cr": 0xFFFF, "vdc_dcr": 0xFFFF, "idr": 0xFF, "irr": 0xFF}
        irqoff.check("bounds", [loaded, cold], 0xFFFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF)

    # ---- equal-but-invalid values in both rows ----------------------------
    def test_idr_null_in_both_rows_is_invalid(self):
        cold, loaded = cold_row(), loaded_row()
        cold["idr"] = loaded["idr"] = None
        self.rejected([loaded, cold])

    def test_irr_same_invalid_string_in_both_rows_is_invalid(self):
        cold, loaded = cold_row(), loaded_row()
        cold["irr"] = loaded["irr"] = "0"
        self.rejected([loaded, cold])

    def test_vdc_invalid_same_value_in_both_rows_is_invalid(self):
        for key, value in (("vdc_cr", 0x10000), ("vdc_dcr", -1), ("vdc_cr", "0")):
            with self.subTest(key=key, value=value):
                cold, loaded = cold_row(), loaded_row()
                cold[key] = loaded[key] = value
                self.rejected([loaded, cold])

    # ---- MPR structure ----------------------------------------------------
    def test_mpr_wrong_length_is_invalid(self):
        for length in (7, 9):
            with self.subTest(length=length):
                cold, loaded = cold_row(), loaded_row()
                cold["mpr"] = cold["mpr"][:length] if length < 8 else cold["mpr"] + [0]
                self.rejected([loaded, cold])

    def test_loaded_mpr_extra_element_is_not_sliced_away(self):
        loaded = loaded_row()
        loaded["mpr"] = loaded["mpr"] + [0]
        self.rejected([loaded, cold_row()])

    def test_mpr_element_out_of_range_or_wrong_type_is_invalid(self):
        for value in (0x100, -1, True, None, "3"):
            with self.subTest(value=value):
                cold = cold_row()
                cold["mpr"][4] = value
                self.rejected([loaded_row(), cold])

    # ---- CPU / VDC widths -------------------------------------------------
    def test_cpu_value_out_of_range_or_wrong_type_is_invalid(self):
        for key, value in (("pc", 0x10000), ("pc", -1), ("a", 0x100), ("x", -1),
                           ("y", True), ("p", None), ("sp", "2")):
            with self.subTest(key=key, value=value):
                self.rejected(self.mutate(key, value))

    def test_vdc_value_out_of_range_or_wrong_type_is_invalid(self):
        for key, value in (("vdc_ar", 0x100), ("vdc_r0", 0x10000), ("vdc_cr", -1),
                           ("vdc_dcr", True), ("vdc_ar", "0")):
            with self.subTest(key=key, value=value):
                self.rejected(self.mutate(key, value))

    # ---- work-RAM observation --------------------------------------------
    def test_ram_missing_is_blocked(self):
        cold = cold_row()
        del cold["work_ram_hex"]
        self.rejected([loaded_row(), cold], "BLOCKED")

    def test_ram_bad_format_is_ram_invalid(self):
        for value in ("not hex", "abc", None, 12):
            with self.subTest(value=value):
                self.rejected([loaded_row(), cold_row(value)], "RAM_INVALID")

    def test_ram_bad_length_is_ram_incomplete(self):
        for dump in (b"", good_ram_with_store()[:0x1000], good_ram_with_store() + b"\x00"):
            with self.subTest(length=len(dump)):
                self.rejected([loaded_row(), cold_row(dump.hex())], "RAM_INCOMPLETE")

    # ---- mutation reason is judged only on complete data ------------------
    def test_i_clear_still_reports_i_not_set_on_valid_data(self):
        self.rejected([loaded_row(), cold_row(good_ram_with_store(0x00).hex())], "I_NOT_SET")

    def test_i_clear_with_invalid_observation_is_not_i_not_set(self):
        cases = []
        cold, loaded = cold_row(good_ram_with_store(0x00).hex()), loaded_row()
        cold["idr"] = loaded["idr"] = None
        cases.append(("idr_null", [loaded, cold], "OBSERVATION_INVALID"))
        cold, loaded = cold_row(good_ram_with_store(0x00).hex()), loaded_row()
        cold["mpr"] = cold["mpr"] + [0]
        cases.append(("mpr_9", [loaded, cold], "OBSERVATION_INVALID"))
        cases.append(("ram_short", [loaded_row(), cold_row(good_ram_with_store(0x00)[:0x1000].hex())],
                      "RAM_INCOMPLETE"))
        for name, rows, reason in cases:
            with self.subTest(case=name):
                error = self.rejected(rows, reason)
                self.assertNotEqual(error.reason, "I_NOT_SET",
                                    "invalid observation data was accepted as the expected mutation")


if __name__ == "__main__":
    unittest.main()
