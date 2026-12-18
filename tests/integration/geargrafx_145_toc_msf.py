"""Real-core unit test of msf_to_lba / bcd_inc_track in src/cd_toc_select.s (Issue #145).

The production object is assembled with -D CD_TOC_UNIT_TEST, which only adds exports
(no code, no ROM bytes without the define), and linked with tests/fixtures/toc_msf_harness.s
on the pinned Geargrafx core: cold and warm resets must agree.

Run: python3 tests/integration/geargrafx_145_toc_msf.py
Off Linux, or when the pinned tools/core are absent, the run is BLOCKED: exit 3.
Other failures exit 1. Never SKIP, never PASS.
Project-own contract only; not a public BIOS API check.

The expected LBAs are hardcoded from the documented formula
    LBA = (minute * 60 + second) * 75 + frame - 150
and are never derived from the implementation.

Open contract note: the requested carry-set cases for minute $1A, second $60 and
frame $75 cannot be expressed through msf_to_lba. It takes binary components and
only rejects 150-frame underflow or a 21-bit overflow; $60/$75 are valid BCD and
the second<60 / frame<75 checks live in cd_toc_select, not in msf_to_lba. Only
00:00:00 (underflow) is a real carry case here.
"""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import core_path, executable  # noqa: E402

BLOCKED_EXIT = 3
BLOCKED_TAG = "BLOCKED real core"

# (name, minute, second, frame, expected carry, expected LBA or None)
MSF_CASES = (
    ("00:02:00", 0, 2, 0, 0, 0),
    ("00:59:74", 0, 59, 74, 0, 4349),
    ("01:00:00", 1, 0, 0, 0, 4350),
    ("01:02:00", 1, 2, 0, 0, 4500),
    ("02:00:00", 2, 0, 0, 0, 8850),
    ("99:59:74", 99, 59, 74, 0, 449849),
    ("00:00:00", 0, 0, 0, 1, None),      # 150-frame lead-in underflow
)
# (name, input track, expected track): mechanical BCD carry, $99 -> $A0 is not a real track count.
TRACK_CASES = (("$09", 0x09, 0x10), ("$19", 0x19, 0x20), ("$99", 0x99, 0xA0))
CASE_COUNT = len(MSF_CASES) + len(TRACK_CASES)
RESULT_BYTES = 4 * CASE_COUNT


def check_ram(ram):
    """Raise ValueError unless every recorded (carry, A, X, Y) matches the table."""
    if len(ram) != RESULT_BYTES:
        raise ValueError(f"expected {RESULT_BYTES} result bytes, got {len(ram)}")
    for index, (name, _mo, _se, _fr, carry, lba) in enumerate(MSF_CASES):
        got_carry = ram[4 * index] & 1
        got_lba = ram[4 * index + 1] | ram[4 * index + 2] << 8 | ram[4 * index + 3] << 16
        if got_carry != carry:
            raise ValueError(f"{name}: carry {got_carry}, expected {carry}")
        if lba is not None and got_lba != lba:
            raise ValueError(f"{name}: LBA {got_lba}, expected {lba}")
    for offset, (name, _track, want) in enumerate(TRACK_CASES):
        index = len(MSF_CASES) + offset
        got_carry = ram[4 * index] & 1
        got_track = ram[4 * index + 1]
        got_x = ram[4 * index + 2] | ram[4 * index + 3] << 8
        if (got_carry, got_track, got_x) != (0, want, 0):
            raise ValueError(f"bcd_inc_track {name}: got (carry {got_carry}, A ${got_track:02X}, "
                             f"XY ${got_x:04X}), expected (0, ${want:02X}, 0)")


class GeargrafxTests(unittest.TestCase):
    @classmethod
    def run_core(cls, rom):
        code = ("import json, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "from geargrafx_smoke import execute; "
                "print(json.dumps(execute(Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4]))))")
        result = subprocess.run([sys.executable, "-c", code, str(ROOT / "tests/integration"),
                                 str(cls.core), str(rom), str(RESULT_BYTES)],
                                capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise ValueError(f"Geargrafx run failed: {result.stderr[-2000:]}")
        observations = json.loads(result.stdout)["cold_and_warm_reset_ram"]
        if len(observations) != 2:
            raise ValueError(f"expected cold and warm observations, got {len(observations)}")
        return [bytes.fromhex(item)[6:] for item in observations]

    @classmethod
    def setUpClass(cls):
        if not sys.platform.startswith("linux"):
            raise RuntimeError(f"{BLOCKED_TAG}: Linux-pinned target required")
        try:
            cls.core, ca65, ld65 = core_path(), executable("ca65"), executable("ld65")
        except (ValueError, OSError) as error:
            raise RuntimeError(f"{BLOCKED_TAG}: {error}") from error
        cls.tmp = tempfile.TemporaryDirectory(prefix="pce-toc-msf-")
        try:
            out = Path(cls.tmp.name)
            objects = []
            for source, define in ((ROOT / "src/cd_toc_select.s", ["-D", "CD_TOC_UNIT_TEST"]),
                                   (ROOT / "tests/fixtures/toc_msf_harness.s", [])):
                objects.append(str(out / (source.stem + ".o")))
                subprocess.run([ca65, "--cpu", "huc6280", *define, "-o", objects[-1], str(source)],
                               check=True)
            cls.rom = out / "toc-msf-harness-not-bios.pce"
            subprocess.run([ld65, "-C", str(ROOT / "tests/fixtures/toc_msf.cfg"), "-o", str(cls.rom),
                            *objects], check=True)
            cls.clean = cls.run_core(cls.rom)
        except BaseException:
            cls.tmp.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_cases_cold_and_warm(self):
        for ram in self.clean:
            check_ram(ram)

    def test_judge_rejects_a_flipped_result_byte(self):
        # Cheap mutation control: the judge must not accept a wrong observation.
        # Byte 0 is the carry for every case, bytes 1..3 are A/X/Y; for the underflow
        # case only the carry is judged (toc_lba is not written on failure).
        asserted = list(range(RESULT_BYTES))
        underflow = 4 * (len(MSF_CASES) - 1)
        for index in (underflow + 1, underflow + 2, underflow + 3):
            asserted.remove(index)
        for ram in self.clean:
            check_ram(ram)
            for index in asserted:
                bad = bytearray(ram)
                bad[index] ^= 0x01
                with self.assertRaises(ValueError, msg=f"byte {index} accepted"):
                    check_ram(bytes(bad))


if __name__ == "__main__":
    outcome = unittest.main(exit=False).result
    if any(BLOCKED_TAG in text for _, text in outcome.errors + outcome.failures):
        sys.exit(BLOCKED_EXIT)
    sys.exit(0 if outcome.wasSuccessful() else 1)
