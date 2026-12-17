"""Real Geargrafx run of MA_ATNI (slot $47, Issue #81) through the DEV ROM entry $E0D5.

Project-own DEV contract, NOT System Card ABI. Genuine ABI stays UNVERIFIED.
Run: python3 tests/integration/geargrafx_dev_atni.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_rom import verify_dev_rom  # noqa: E402
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x47
STORE = 0x2200
P_PRE_OUT = 0x2400
Y_PRESET = 0xA5
T = [0x00, 0x04, 0x06, 0x09, 0x0B, 0x0D, 0x10, 0x12,
     0x14, 0x16, 0x18, 0x19, 0x1B, 0x1C, 0x1E, 0x20, 0x20]


def expected_angle(slope):
    mag = abs(slope)
    if slope == -32768:
        mag = 32768
    h = mag >> 11
    val = T[h]
    if slope < 0:
        val = (-val) & 0xFF
    return val


def guest(reset, entry, high, low, sp=0xFF):
    code = []
    code += [0x78]  # SEI
    code += [0xD8]  # CLD
    for mpr in (1,0,2,3,4,5,6):
        code += [0xA9, 0xF8, 0x53, 1 << mpr]  # MPR = work RAM
    code += [0xA2, sp, 0x9A]  # SP
    code += [0xA2, high, 0xA0, Y_PRESET]  # X=high, Y=preset
    code += [0xA9, low]  # A=low
    code += [0x18]  # CLC
    code += [0xB8]  # CLV
    code += [0x20, entry & 0xFF, entry >> 8]  # JSR
    # store
    code += [0x8D, STORE & 0xFF, STORE >> 8]  # A result
    code += [0x08, 0x68, 0x8D, (STORE + 2) & 0xFF, (STORE + 2) >> 8]  # P post
    code += [0x8E, (STORE + 1) & 0xFF, (STORE + 1) >> 8]  # X
    code += [0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8]  # Y
    code += [0xBA, 0x8E, (STORE + 5) & 0xFF, (STORE + 5) >> 8]  # SP
    halt = reset + len(code)
    return bytes(code) + bytes([0x80, 0xFE]), halt


def run_probe(probe, rom, cue, count=400):
    result = subprocess.run([str(probe), str(rom), str(cue), str(count)],
                            timeout=120, check=True, capture_output=True, text=True)
    observations = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    if not observations:
        raise ValueError("no OBS observations from probe")
    return observations


def check(label, rows, halt, slope, sp=0xFF):
    cold = next((r for r in rows if r["phase"] == "cold"), None)
    if cold is None:
        raise ValueError(f"{label}: no cold observation")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: did not reach halt (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X}, want ${sp:02X})")
    if cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed (mpr={cold['mpr']})")
    s = bytes.fromhex(cold["work_ram_0200_hex"])[:6]
    lo, x, p_post, y, _, sp_after = s[0], s[1], s[2], s[3], s[4], s[5]
    want = expected_angle(slope)
    if lo != want:
        raise ValueError(f"{label}: angle ${lo:02X}, expected ${want:02X}")
    if x != 0:
        raise ValueError(f"{label}: X not zero (${x:02X})")
    if y != Y_PRESET:
        raise ValueError(f"{label}: Y not preserved (${y:02X})")
    if sp_after != sp:
        raise ValueError(f"{label}: SP after not balanced (${sp_after:02X})")
    low = slope & 0xFF
    pre_p = 0x04 | (0x02 if low == 0 else 0) | (0x80 if (low & 0x80) else 0)
    if (pre_p & 0xCF) != (p_post & 0xCF):
        raise ValueError(f"{label}: P not preserved (pre ${pre_p:02X}, post ${p_post:02X})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = 0xF046
    table = 3 * SLOT
    entry = data[table + 1] | (data[table + 2] << 8)
    if data[table] != 0x4C or not (0xE000 <= entry < 0xFFF6):
        raise ValueError("slot $47 table entry is not a JMP into DEV ROM body")
    probe = api.compile_probe(args.rom.parent)
    slopes = [0, 32767, -32768, 16384, -16384, 1000, -1000]
    with tempfile.TemporaryDirectory(prefix="pce-dev-atni-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for slope in slopes:
            high = (slope >> 8) & 0xFF
            low = slope & 0xFF
            code, halt = guest(reset, entry, high, low, 0xFF)
            variant = bytearray(data)
            variant[0x1FFE:0x2000] = reset.to_bytes(2, "little")
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / f"atni-{slope}.pce"
            rom.write_bytes(variant)
            rows = run_probe(probe, rom.resolve(), cue)
            check(f"atni-{slope}", rows, halt, slope, 0xFF)
            print(f"PASS slope {slope} -> angle ${expected_angle(slope):02X}")
        # SP boundary
        for slope in (0, 32767):
            high = (slope >> 8) & 0xFF
            low = slope & 0xFF
            code, halt = guest(reset, entry, high, low, 0x06)
            variant = bytearray(data)
            variant[0x1FFE:0x2000] = reset.to_bytes(2, "little")
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / f"atni-lowsp-{slope}.pce"
            rom.write_bytes(variant)
            rows = run_probe(probe, rom.resolve(), cue)
            check(f"atni-lowsp-{slope}", rows, halt, slope, 0x06)
            print(f"PASS lowsp slope {slope}")
    print(f"PASS real Geargrafx DEV ROM: MA_ATNI slot $47 {len(slopes)} slopes + 2 low-SP cases")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV ATNI integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
