import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from geargrafx_multibank_45 import check_interleaved_3f_45_3f, Mismatch  # noqa: E402

HALT = 0xF000


def good_rows():
    b = bytearray(0x40)
    # mul1: 0x12*0x34 = 0x03A8
    b[0x00], b[0x01], b[0x03] = 0xA8, 0x03, 0x56
    # sin(0x40)=0x7FFF
    b[0x10], b[0x11], b[0x13] = 0xFF, 0x7F, 0x56
    # mul2: 0xFF*0xFF = 0xFE01
    b[0x20], b[0x21], b[0x23] = 0x01, 0xFE, 0x56
    b[0x05] = 0xFF
    b[0x07] = 0xA5
    row = {"phase": "cold", "pc": HALT, "sp": 0xFF,
           "mpr": [0, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, 0xF8, 0x00],
           "work_ram_0200_hex": b.hex()}
    warm = dict(row)
    warm["phase"] = "warm"
    return [row, warm]


class R42Multibank45Negative(unittest.TestCase):
    def _check(self, rows):
        return check_interleaved_3f_45_3f("neg", rows, HALT, 0x12, 0x34, 0x40, 0xFF, 0xFF)

    def test_good_passes(self):
        self._check(good_rows())

    def test_bad_mul_result_rejected(self):
        rows = good_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x00] ^= 1
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Exception):
            self._check(rows)

    def test_bad_mpr6_rejected(self):
        rows = good_rows(); rows[0]["mpr"] = [0,0xF8,0xF2,0xF3,0xF4,0xF5,0x00,0x00]; rows[1]["mpr"] = list(rows[0]["mpr"])
        with self.assertRaises(Exception):
            self._check(rows)

    def test_bad_sp_rejected(self):
        rows = good_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x05] = 0xFE
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Exception):
            self._check(rows)

    def test_bad_y_rejected(self):
        rows = good_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x03] = 0x00
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Exception):
            self._check(rows)

    def test_sentinel_corruption_rejected(self):
        rows = good_rows(); b = bytearray(bytes.fromhex(rows[0]["work_ram_0200_hex"])); b[0x07] = 0x00
        rows[0]["work_ram_0200_hex"] = b.hex(); rows[1]["work_ram_0200_hex"] = b.hex()
        with self.assertRaises(Exception):
            self._check(rows)

    def test_missing_cold_rejected(self):
        rows = good_rows(); rows[0]["phase"] = "warm2"
        with self.assertRaises(Exception):
            self._check(rows)

    def test_missing_warm_rejected(self):
        rows = good_rows(); rows[1]["phase"] = "cold2"
        with self.assertRaises(Exception):
            self._check(rows)

    def test_under_python_O(self):
        # same checks must fail under -O (no assert-only validation)
        code = r'''
import sys
from pathlib import Path
ROOT = Path(sys.argv[1])
sys.path.insert(0, str(ROOT/"tests"/"integration"))
from geargrafx_multibank_45 import check_interleaved_3f_45_3f
HALT=0xF000
b=bytearray(0x40)
b[0x00],b[0x01],b[0x03]=0xA8,0x03,0x56
b[0x10],b[0x11],b[0x13]=0xFF,0x7F,0x56
b[0x20],b[0x21],b[0x23]=0x01,0xFE,0x56
b[0x05]=0xFF; b[0x07]=0xA5
row={"phase":"cold","pc":HALT,"sp":0xFF,"mpr":[0,0xF8,0xF2,0xF3,0xF4,0xF5,0xF8,0x00],"work_ram_0200_hex":b.hex()}
warm=dict(row); warm["phase"]="warm"
rows=[row,warm]
# bad mul
b2=bytearray(b); b2[0x00]^=1
rows2=[dict(row,work_ram_0200_hex=b2.hex()), dict(warm,work_ram_0200_hex=b2.hex())]
try:
    check_interleaved_3f_45_3f("neg", rows2, HALT, 0x12,0x34,0x40,0xFF,0xFF)
    raise SystemExit(2)
except Exception as e:
    if isinstance(e, SystemExit): raise
    print("ok")
'''
        r = subprocess.run([sys.executable, "-O", "-c", code, str(ROOT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
