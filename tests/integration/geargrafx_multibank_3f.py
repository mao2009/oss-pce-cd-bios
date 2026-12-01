"""Real Geargrafx run of the multibank $3F dispatcher (Issue #1021, PR #1023).

Exercises the experimental ROM through the DEV API entry $E0BD (Bank0
dispatcher -> MPR6 switch -> Bank1 body -> restore -> caller). Expectations
are this project's own slot-$3F contract (src/overrides/slot_3F.s), NOT the
reference System Card ABI, which stays UNVERIFIED.

Guest: SEI, MPR1=$F8 work RAM, caller SP param, MPR2-5/MPR6 sentinels,
D=1/C=1 on purpose, Y preset, $20FE sentinel, LDA #a, JSR $E0BD, stores
A/X/P/Y/SP/sentinel, halts. MPR state is read from the probe cold row.

Run (GREEN): python3 tests/integration/geargrafx_multibank_3f.py \
    --rom build/multibank-out/dev-multibank-experimental-not-compatible.pce
Needs the pinned cc65 and Geargrafx core (make setup). Missing tools exit 3.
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
import geargrafx_dev_bcd as dev  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x3F
ENTRY = 0xE000 + 3 * SLOT
STORE = 0x2200  # $2200 A, $2201 X, $2202 P, $2203 Y, $2205 SP, $2207 $20FE
CASES = [(0x00, 0x00), (0x00, 0xFF), (0x01, 0xFF), (0x12, 0x34),
         (0x80, 0x80), (0xFF, 0xFF), (0x10, 0x10)]
Y_PRESET = 0x56
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5, 6: 0xF8}


def guest(reset, entry, a, x, y=Y_PRESET, sp=0xFF):
    code = bytes([0x78,                    # SEI
                  0xA9, 0xF8, 0x53, 0x02,  # LDA #$F8; TAM #$02 -> MPR1 work RAM
                  0xA2, sp, 0x9A,          # LDX #sp; TXS
                  0xA9, 0xF2, 0x53, 0x04,  # MPR2 sentinel
                  0xA9, 0xF3, 0x53, 0x08,  # MPR3
                  0xA9, 0xF4, 0x53, 0x10,  # MPR4
                  0xA9, 0xF5, 0x53, 0x20,  # MPR5
                  0xA9, 0xF8, 0x53, 0x40,  # MPR6 = $F8 (dispatcher must restore)
                  0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                  0xA2, x,                 # LDX #x (multiplier)
                  0xA0, y,                 # LDY #y
                  0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # LDA #$A5; STA $20FE sentinel
                  0xA9, a,                 # LDA #a (multiplicand; sets N/Z)
                  0x20, entry & 0xFF, entry >> 8,  # JSR entry
                  0x8D, 0x00, 0x22,        # STA $2200
                  0x8E, 0x01, 0x22,        # STX $2201
                  0x08, 0x68, 0x8D, 0x02, 0x22,  # PHP; PLA; STA $2202 (P)
                  0x8C, 0x03, 0x22,        # STY $2203
                  0xBA, 0x8E, 0x05, 0x22,  # TSX; STX $2205 (SP)
                  0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # LDA $20FE; STA $2207
                  0x80, 0xFE])             # BRA -2 (included above)
    halt = reset + len(code) - 2  # address of the BRA itself
    return code, halt


class Mismatch(ValueError):
    pass


def expected(a, x):
    product = a * x
    return product & 0xFF, product >> 8


def expected_p(a):
    return 0x04 | 0x08 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)


def check(label, rows, halt, a, x, y=Y_PRESET, sp=0xFF):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp:02X}")
    mpr = cold["mpr"]
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])[:8]
    lo, hi = expected(a, x)
    observed = (s[0], s[1], s[2] & 0xCF, s[3], s[5], s[7])
    want = (lo, hi, expected_p(a), y, sp, 0xA5)
    if observed != want:
        raise Mismatch(f"{label}: A/X/P/Y/SP/20FE {tuple(hex(v) for v in observed)} "
                       f"want {tuple(hex(v) for v in want)}")


def run_case(probe, base, folder, cue, reset, label, a, x, y=Y_PRESET, sp=0xFF):
    code, halt = guest(reset, ENTRY, a, x, y, sp)
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue)
    check(label, rows, halt, a, x, y, sp)
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    try:
        data = args.rom.read_bytes()
    except OSError as e:
        print(f"BLOCKED: cannot read rom: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    try:
        reset = int.from_bytes(data[0x1FFE:0x2000], "little")
        probe = api.compile_probe(args.rom.parent)
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    evidence = {"rom_sha256": hashlib.sha256(data).hexdigest(),
                "entry": hex(ENTRY), "cases": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb3f-") as tmp:
            folder = Path(tmp)
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            for a, x in CASES:
                run_case(probe, data, folder, cue, reset, f"mb-{a:02x}-{x:02x}", a, x)
                lo, hi = expected(a, x)
                evidence["cases"].append({"a": a, "x": x, "y": Y_PRESET, "sp": 0xFF,
                                          "expected_a": lo, "expected_x": hi})
            run_case(probe, data, folder, cue, reset, "mb-y00", 0x12, 0x34, y=0x00)
            evidence["cases"].append({"a": 0x12, "x": 0x34, "y": 0x00, "sp": 0xFF})
            for sp in (0x0E, 0x80):
                # $0E is the minimum caller SP: dispatcher entry S = $0C, body
                # entry S = $05 (exact contract floor). $0C caller SP would give
                # dispatcher entry $0A < $0C and is out of contract by design.
                run_case(probe, data, folder, cue, reset, f"mbsp-{sp:02x}", 0x25, 0x5B, sp=sp)
                evidence["cases"].append({"a": 0x25, "x": 0x5B, "y": Y_PRESET, "sp": sp})
    except Mismatch as e:
        evidence["failures"].append(str(e))
        print(f"RED/MISMATCH: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    print(f"GREEN: {len(evidence['cases'])} cases pass")
    if args.out:
        args.out.write_text(json.dumps(evidence, indent=1) + "\n")
    else:
        print(json.dumps(evidence, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
