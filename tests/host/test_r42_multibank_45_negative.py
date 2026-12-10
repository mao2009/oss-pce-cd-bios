import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from geargrafx_multibank_45 import (  # noqa: E402
    Mismatch,
    check,
    check_continuous,
    check_interleaved_3f_45_3f,
    classify_fault,
    expected_sin,
)

HALT = 0xF000


def good_interleaved_rows():
    b = bytearray(0x40)
    b[0x00], b[0x01], b[0x02], b[0x03] = 0xA8, 0x03, 0x0D, 0x56  # mul1 0x12*0x34, P(a1=0x12)
    b[0x10], b[0x11], b[0x12], b[0x13] = 0xFF, 0x7F, 0x0D, 0x56  # sin(0x40), P(angle=0x40)
    b[0x20], b[0x21], b[0x22], b[0x23] = 0x01, 0xFE, 0x8D, 0x56  # mul2 0xFF*0xFF, P(a2=0xFF)
    b[0x05] = 0xFF
    b[0x07] = 0xA5
    row = {"phase": "cold", "pc": HALT, "sp": 0xFF,
           "mpr": [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0x00],
           "work_ram_0200_hex": b.hex()}
    warm = dict(row)
    warm["phase"] = "warm"
    return [row, warm]


def good_single_rows(angle=0x40, y=0x56, sp=0xFF):
    a, x = expected_sin(angle)
    b = bytearray(0x40)
    b[0], b[1], b[3], b[5], b[7] = a, x, y, sp, 0xA5
    # P is stored at [2]; check() masks to 0xCF and compares expected_p(angle)
    # expected_p(0x40)=0x0D (I|D|C, N/Z clear for 0x40? 0x40 != 0 and bit7 clear)
    # expected_p: 0x04|0x08|0x01|(0x80 if a&0x80 else 0)|(0x02 if a==0 else 0)
    # angle 0x40: bit7 clear, nonzero => 0x0D
    b[2] = 0x0D
    row = {"phase": "cold", "pc": HALT, "sp": sp,
           "mpr": [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0x00],
           "work_ram_0200_hex": b.hex()}
    warm = dict(row); warm["phase"] = "warm"
    return [row, warm]


def good_continuous_rows(a1=0x40, a2=0x80, y=0x56, sp=0xFF):
    a1v, x1v = expected_sin(a1)
    a2v, x2v = expected_sin(a2)
    b = bytearray(0x40)
    b[0], b[1], b[3] = a1v, x1v, y
    b[2] = 0x0D if a1 == 0x40 else (0x04|0x08|0x01|(0x80 if a1&0x80 else 0)|(0x02 if a1==0 else 0))
    b[0x10], b[0x11], b[0x13] = a2v, x2v, y
    b[0x12] = 0x8D if a2 == 0x80 else (0x04|0x08|0x01|(0x80 if a2&0x80 else 0)|(0x02 if a2==0 else 0))
    b[5], b[7] = sp, 0xA5
    row = {"phase": "cold", "pc": HALT, "sp": sp,
           "mpr": [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0x00],
           "work_ram_0200_hex": b.hex()}
    warm = dict(row); warm["phase"] = "warm"
    return [row, warm]


class R42Multibank45Negative(unittest.TestCase):
    def _check_interleaved(self, rows):
        return check_interleaved_3f_45_3f("neg", rows, HALT, 0x12, 0x34, 0x40, 0xFF, 0xFF)

    def test_good_interleaved_passes(self):
        self._check_interleaved(good_interleaved_rows())

    def test_bad_mul_result_rejected(self):
        rows = good_interleaved_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x00] ^= 1
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_bad_mpr6_rejected(self):
        rows = good_interleaved_rows(); rows[0]["mpr"] = [0,0xF8,0xF2,0xF3,0xF4,0xF5,0x00,0x00]; rows[1]["mpr"] = list(rows[0]["mpr"])
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_bad_sp_rejected(self):
        rows = good_interleaved_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x05] = 0xFE
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_bad_y_rejected(self):
        rows = good_interleaved_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x03] = 0x00
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_sentinel_corruption_rejected(self):
        rows = good_interleaved_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x07] = 0x00
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_missing_cold_rejected(self):
        rows = good_interleaved_rows(); rows[0]["phase"] = "warm2"
        with self.assertRaises(ValueError):
            self._check_interleaved(rows)

    def test_missing_warm_rejected(self):
        rows = good_interleaved_rows(); rows[1]["phase"] = "cold2"
        with self.assertRaises(ValueError):
            self._check_interleaved(rows)

    def test_warm_only_corrupted_result_rejected(self):
        rows = good_interleaved_rows(); b = bytearray(bytes.fromhex(rows[1]["work_ram_0200_hex"])); b[0x10] ^= 1
        rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(ValueError):
            self._check_interleaved(rows)

    def test_warm_only_corrupted_mpr_rejected(self):
        rows = good_interleaved_rows(); rows[1]["mpr"] = [0,0xF8,0xF2,0xF3,0xF4,0xF5,0x00,0x00]
        with self.assertRaises(ValueError):
            self._check_interleaved(rows)

    def test_warm_only_corrupted_sp_rejected(self):
        rows = good_interleaved_rows(); rows[1]["sp"] = 0xFE
        with self.assertRaises(ValueError):
            self._check_interleaved(rows)

    def test_single_path_good_passes(self):
        check("ok", good_single_rows(), HALT, 0x40)

    def test_single_path_warm_only_corrupted_result_rejected(self):
        rows = good_single_rows(); b = bytearray(bytes.fromhex(rows[1]["work_ram_0200_hex"])); b[0] ^= 1
        rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            check("neg", rows, HALT, 0x40)

    def test_single_path_warm_only_corrupted_mpr_rejected(self):
        rows = good_single_rows(); rows[1]["mpr"] = [0,0xF8,0xF2,0xF3,0xF4,0xF5,0x00,0x00]
        with self.assertRaises(ValueError):
            check("neg", rows, HALT, 0x40)

    def test_continuous_good_passes(self):
        check_continuous("ok", good_continuous_rows(), HALT, 0x40, 0x80)

    def test_continuous_warm_only_corrupted_result_rejected(self):
        rows = good_continuous_rows(); b = bytearray(bytes.fromhex(rows[1]["work_ram_0200_hex"])); b[0x10] ^= 1
        rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            check_continuous("neg", rows, HALT, 0x40, 0x80)

    def test_cpu_sp_mismatch_rejected_even_if_both_phases_agree(self):
        # R45-B02: RAM SP == expected, but actual CPU SP is wrong in BOTH phases.
        rows = good_interleaved_rows()
        rows[0]["sp"] = 0xFE
        rows[1]["sp"] = 0xFE
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def test_bad_p_rejected(self):
        rows = good_interleaved_rows()
        b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"]))
        b[0x12] ^= 0x80  # corrupt sin call P (contract-relevant N bit)
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Mismatch):
            self._check_interleaved(rows)

    def _single_checker(self, rows, halt):
        return classify_fault(lambda r, h: check("neg", r, h, 0x40), rows, halt)

    def test_mpr6_leak_classified_as_expected_fault(self):
        rows = good_single_rows()
        rows[0]["mpr"][6] = 0x03
        rows[1]["mpr"][6] = 0x03
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "mpr6-restore-leak", detail)

    def test_no_halt_classified_as_return_path_fault(self):
        rows = good_single_rows()
        rows[0]["pc"] = HALT + 1
        rows[1]["pc"] = HALT + 1
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "return-path-no-halt", detail)

    def test_unrelated_register_mismatch_not_expected_fault(self):
        # A wrong Y (not an MPR6 leak) must not be accepted as the restore fault.
        rows = good_single_rows()
        b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"]))
        b[3] ^= 1
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        kind, _ = self._single_checker(rows, HALT)
        self.assertEqual(kind, "value-mismatch")
        self.assertNotEqual(kind, "mpr6-restore-leak")

    def test_malformed_observation_not_expected_fault(self):
        # A missing warm row is a malformed record, not an MPR6 restore leak.
        rows = good_single_rows()
        rows[1]["phase"] = "cold2"
        kind, _ = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation")
        self.assertNotEqual(kind, "mpr6-restore-leak")

    # --- R41-01: completeness/type validation must precede contract judgement ---

    def _fault_rows(self, mpr6=None, pc=None):
        """Single-call rows with independent MPR lists, optionally faulted."""
        rows = good_single_rows()
        rows[0]["mpr"] = list(rows[0]["mpr"])
        rows[1]["mpr"] = list(rows[1]["mpr"])
        if mpr6 is not None:
            rows[0]["mpr"][6] = mpr6
            rows[1]["mpr"][6] = mpr6
        if pc is not None:
            rows[0]["pc"] = pc
            rows[1]["pc"] = pc
        return rows

    def test_normal_observation_not_rejected(self):
        kind, detail = self._single_checker(good_single_rows(), HALT)
        self.assertEqual(kind, "no-rejection", detail)

    def test_complete_mpr6_fault_classified(self):
        kind, detail = self._single_checker(self._fault_rows(mpr6=0x03), HALT)
        self.assertEqual(kind, "mpr6-restore-leak", detail)

    def test_complete_return_path_fault_classified(self):
        kind, detail = self._single_checker(self._fault_rows(pc=HALT + 1), HALT)
        self.assertEqual(kind, "return-path-no-halt", detail)

    def test_expected_mpr6_fault_with_missing_warm_row_is_invalid_observation(self):
        rows = self._fault_rows(mpr6=0x03)
        rows[1]["phase"] = "cold2"
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "mpr6-restore-leak")

    def test_expected_mpr6_fault_with_missing_warm_pc_is_invalid_observation(self):
        rows = self._fault_rows(mpr6=0x03)
        del rows[1]["pc"]
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "mpr6-restore-leak")
        self.assertNotEqual(kind, "return-path-no-halt")

    def test_expected_mpr6_fault_with_missing_warm_required_field_is_invalid_observation(self):
        rows = self._fault_rows(mpr6=0x03)
        del rows[1]["work_ram_0200_hex"]
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "mpr6-restore-leak")

    def test_expected_return_fault_with_missing_warm_pc_is_invalid_observation(self):
        rows = self._fault_rows(pc=HALT + 1)
        del rows[1]["pc"]
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "return-path-no-halt")

    def test_normal_observation_with_missing_warm_pc_is_invalid_observation(self):
        rows = good_single_rows()
        del rows[1]["pc"]
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "no-rejection")

    def test_missing_cold_row_is_invalid_observation(self):
        rows = good_single_rows()
        rows[0]["phase"] = "warm2"
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)

    def test_duplicate_cold_row_is_invalid_observation(self):
        rows = good_single_rows()
        rows[1]["phase"] = "cold"
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)

    def test_warm_pc_type_mismatch_is_invalid_observation(self):
        rows = good_single_rows()
        rows[1]["pc"] = str(HALT)
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)
        self.assertNotEqual(kind, "return-path-no-halt")

    def test_short_mpr_array_is_invalid_observation(self):
        rows = good_single_rows()
        rows[0]["mpr"] = rows[0]["mpr"][:6]
        rows[1]["mpr"] = rows[1]["mpr"][:6]
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)

    def test_short_work_ram_is_invalid_observation(self):
        rows = good_single_rows()
        rows[1]["work_ram_0200_hex"] = "0000"
        kind, detail = self._single_checker(rows, HALT)
        self.assertEqual(kind, "invalid-observation", detail)

    def test_unrelated_sentinel_mismatch_not_accepted_as_restore_fault(self):
        rows = self._fault_rows()
        rows[0]["mpr"][2] ^= 1
        rows[1]["mpr"][2] ^= 1
        kind, detail = self._single_checker(rows, HALT)
        self.assertNotEqual(kind, "mpr6-restore-leak", detail)
        self.assertNotEqual(kind, "no-rejection", detail)

    def test_malformed_record_does_not_satisfy_expected_fault_negative(self):
        # An expected-fault negative must require the fault kind: any rejection
        # caused by a malformed record is not a successful fault detection.
        rows = self._fault_rows(mpr6=0x03)
        del rows[1]["sp"]
        kind, detail = self._single_checker(rows, HALT)
        self.assertIsNotNone(kind)
        self.assertNotEqual(kind, "no-rejection")
        self.assertNotEqual(kind, "mpr6-restore-leak", detail)

    def test_under_python_O_contract_rejection(self):
        # Contract violation must still be rejected under -O with the expected type.
        code = r'''
import sys
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/"tests"/"integration"))
from geargrafx_multibank_45 import check_interleaved_3f_45_3f, Mismatch
HALT=0xF000
b=bytearray(0x40)
b[0x00],b[0x01],b[0x02],b[0x03]=0xA8,0x03,0x0D,0x56
b[0x10],b[0x11],b[0x12],b[0x13]=0xFF,0x7F,0x0D,0x56
b[0x20],b[0x21],b[0x22],b[0x23]=0x01,0xFE,0x8D,0x56
b[0x05]=0xFF; b[0x07]=0xA5
row={"phase":"cold","pc":HALT,"sp":0xFF,"mpr":[0,0xF8,0xF2,0xF3,0xF4,0xF5,0xF8,0x00],"work_ram_0200_hex":b.hex()}
warm=dict(row); warm["phase"]="warm"
# bad mul result
b2=bytearray(b); b2[0x00]^=1
rows2=[dict(row,work_ram_0200_hex=b2.hex()), dict(warm,work_ram_0200_hex=b2.hex())]
try:
    check_interleaved_3f_45_3f("neg", rows2, HALT, 0x12,0x34,0x40,0xFF,0xFF)
except Mismatch as e:
    print("mismatch")
    raise SystemExit(0)
except Exception as e:
    print(type(e).__name__)
    raise SystemExit(3)
raise SystemExit(2)
'''
        r = subprocess.run([sys.executable, "-O", "-c", code, str(ROOT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mismatch", r.stdout)

    def test_under_python_O_cpu_sp_mismatch_rejected(self):
        # R45-B02 under -O: both phases report wrong CPU SP (same wrong value).
        code = r'''
import sys
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/"tests"/"integration"))
from geargrafx_multibank_45 import check_interleaved_3f_45_3f, Mismatch
HALT=0xF000
b=bytearray(0x40)
b[0x00],b[0x01],b[0x02],b[0x03]=0xA8,0x03,0x0D,0x56
b[0x10],b[0x11],b[0x12],b[0x13]=0xFF,0x7F,0x0D,0x56
b[0x20],b[0x21],b[0x22],b[0x23]=0x01,0xFE,0x8D,0x56
b[0x05]=0xFF; b[0x07]=0xA5
row={"phase":"cold","pc":HALT,"sp":0xFE,"mpr":[0,0xF8,0xF2,0xF3,0xF4,0xF5,0xF8,0x00],"work_ram_0200_hex":b.hex()}
warm=dict(row); warm["phase"]="warm"
try:
    check_interleaved_3f_45_3f("neg", [row,warm], HALT, 0x12,0x34,0x40,0xFF,0xFF)
except (Mismatch, ValueError) as e:
    print(type(e).__name__)
    raise SystemExit(0)
except Exception as e:
    print(type(e).__name__)
    raise SystemExit(3)
raise SystemExit(2)
'''
        r = subprocess.run([sys.executable, "-O", "-c", code, str(ROOT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_under_python_O_bad_p_rejected(self):
        # R45-B03 under -O: corrupted P bits must be rejected.
        code = r'''
import sys
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/"tests"/"integration"))
from geargrafx_multibank_45 import check_interleaved_3f_45_3f, Mismatch
HALT=0xF000
b=bytearray(0x40)
b[0x00],b[0x01],b[0x02],b[0x03]=0xA8,0x03,0x0D,0x56
b[0x10],b[0x11],b[0x12],b[0x13]=0xFF,0x7F,0x0D,0x56
b[0x20],b[0x21],b[0x22],b[0x23]=0x01,0xFE,0x8D,0x56
b[0x05]=0xFF; b[0x07]=0xA5
b2=bytearray(b); b2[0x12]^=0x80
row={"phase":"cold","pc":HALT,"sp":0xFF,"mpr":[0,0xF8,0xF2,0xF3,0xF4,0xF5,0xF8,0x00],"work_ram_0200_hex":b2.hex()}
warm=dict(row); warm["phase"]="warm"
try:
    check_interleaved_3f_45_3f("neg", [row,warm], HALT, 0x12,0x34,0x40,0xFF,0xFF)
except Mismatch as e:
    print("mismatch")
    raise SystemExit(0)
except Exception as e:
    print(type(e).__name__)
    raise SystemExit(3)
raise SystemExit(2)
'''
        r = subprocess.run([sys.executable, "-O", "-c", code, str(ROOT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("mismatch", r.stdout)


if __name__ == "__main__":
    unittest.main()
