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

Open contract note: MSF component range validity is now owned by msf_to_lba
(second < 60, frame < 75) and bcd_to_bin is exported under the same unit-test
define, so the carry-set cases for second 60, frame 75 and invalid BCD are
exercised on the real routines. The 21-bit range gate (cmp #$20) is not
dynamically reachable from valid BCD MSF input (99:59:74 = 449849 < $200000);
it is covered by the static host check only.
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
    ("00:60:00", 0, 60, 0, 1, None),     # second out of range, rejected by msf_to_lba
    ("00:00:75", 0, 0, 75, 1, None),     # frame out of range, rejected by msf_to_lba
    ("04:59:00", 4, 59, 0, 0, 22275),   # seconds addition carries into the high byte
    ("00:03:74", 0, 3, 74, 0, 149),      # frame addition carries into the high byte
)
# (name, input track, expected track): mechanical BCD carry, $99 -> $A0 is not a real track count.
TRACK_CASES = (("$09", 0x09, 0x10), ("$19", 0x19, 0x20), ("$99", 0x99, 0xA0))
# (name, input BCD byte, expected carry, expected binary or None when only the carry is judged)
BCD_CASES = (("$1A", 0x1A, 1, None), ("$00", 0x00, 0, 0), ("$59", 0x59, 0, 59),
             ("$74", 0x74, 0, 74), ("$99", 0x99, 0, 99))
CASE_COUNT = len(MSF_CASES) + len(TRACK_CASES) + len(BCD_CASES)
RESULT_BYTES = 4 * CASE_COUNT


def check_ram(ram):
    """Raise ValueError unless every recorded (carry, A) matches the table.

    X/Y are judged for msf_to_lba (they are the LBA middle/high bytes). For
    bcd_inc_track and bcd_to_bin they are not part of the routine contract and
    are recorded only as deterministic zeros, so they are not asserted.
    """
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
        if (got_carry, got_track) != (0, want):
            raise ValueError(f"bcd_inc_track {name}: got (carry {got_carry}, A ${got_track:02X}), "
                             f"expected (0, ${want:02X})")
    for offset, (name, _value, carry, want) in enumerate(BCD_CASES):
        index = len(MSF_CASES) + len(TRACK_CASES) + offset
        got_carry = ram[4 * index] & 1
        got_value = ram[4 * index + 1]
        want_text = "any" if want is None else f"${want:02X}"
        if got_carry != carry or (want is not None and got_value != want):
            raise ValueError(f"bcd_to_bin {name}: got (carry {got_carry}, A ${got_value:02X}), "
                             f"expected ({carry}, {want_text})")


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
        # Byte 0 is the carry for every case, bytes 1..3 are A/X/Y; on a rejected
        # case the result byte is not written, so only the carry is judged.
        unjudged = set()
        for index, case in enumerate(MSF_CASES):
            if case[5] is None:
                unjudged.update(4 * index + offset for offset in (1, 2, 3))
        for index, _case in enumerate(TRACK_CASES):
            base = 4 * (len(MSF_CASES) + index)
            unjudged.update((base + 2, base + 3))   # X/Y are not judged for bcd_inc_track
        for index, case in enumerate(BCD_CASES):
            base = 4 * (len(MSF_CASES) + len(TRACK_CASES) + index)
            unjudged.update((base + 2, base + 3))   # X/Y are not judged for bcd_to_bin
            if case[3] is None:
                unjudged.add(base + 1)
        asserted = [index for index in range(RESULT_BYTES) if index not in unjudged]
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
