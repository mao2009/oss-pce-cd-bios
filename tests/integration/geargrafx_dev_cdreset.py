"""Real Geargrafx run of the DEV CD_RESET entry (slot $01, candidate $E003, Issue #10).

A guest program replaces the reset code of the built DEV ROM. It sets MPR1 = work RAM,
deliberately maps MPR0 to a NON-$FF page, presets X/Y and the C/V flags, JSRs the $01
entry, then stores A/P/X/Y/MPR0/MPR1 and halts.

Expectations are this project's own DEV contract (src/overrides/slot_01.s,
docs/01-cd-reset-contract.md), NOT the reference System Card CD_RESET ABI, which stays
UNKNOWN/UNVERIFIED. Cases:
  success   the bus-reset service returns A=0 (bus FREE), X/Y/MPR0/MPR1 preserved,
            Z follows A and C/V are the caller's;
  timeout   an injected ROM mutant (the bounded wait exits immediately) must return
            A=1 with the same preservation and Z/N from A.
Synthetic CD media only. Run:
  python3 tests/integration/geargrafx_dev_cdreset.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (make setup, TOOLS_DIR on Linux). Missing tools exit 3 (BLOCKED).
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
from make_cd_image import CUE_NAME, build_image  # noqa: E402
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
CALL_TIMEOUT_STEPS = 200_000  # two fixed delays (~33k instructions) plus the bounded poll; idle mode raises the probe cap
STORE = 0x2200             # A, P, X, Y, MPR0, MPR1
SLOT_CD_RESET = 0x01
PRESET_X, PRESET_Y = 0x5A, 0xA5
CALLER_MPR0 = 0xF8         # deliberately not $FF: the routine must restore the caller's value
CALLER_MPR1 = 0xF8


def entry_address(slot):
    return 0xE000 + 3 * slot  # the DEV API table is 3-byte JMPs from $E000


def guest(reset, entry):
    """Reset-replacement code (CPU address `reset`) exercising the slot $01 contract.

    SEI, CLD; MPR1 = work RAM; MPR0 = $F8 (non-hardware page); SP = $FF; X/Y preset;
    SEC, CLV; JSR entry; save A, P, X, Y, MPR0, MPR1; halt. Returns (code, halt).
    """
    code = bytes([
        0x78, 0xD8,                          # SEI, CLD
        0xA9, 0xF8, 0x53, 0x02,               # LDA #$F8; TAM #$02 -> MPR1 = work RAM
        0xA9, CALLER_MPR0, 0x53, 0x01,        # LDA #$F8; TAM #$01 -> MPR0 = a non-$FF page
        0xA2, 0xFF, 0x9A,                    # LDX #$FF; TXS
        0xA2, PRESET_X, 0xA0, PRESET_Y,       # LDX #$5A; LDY #$A5
        0x38, 0xB8,                          # SEC; CLV (C=1, V=0 must survive)
        0x20, entry & 0xFF, entry >> 8,       # JSR entry
        0x08,                                # PHP
        0x8D, STORE & 0xFF, STORE >> 8,       # STA $2200
        0x68,                                # PLA
        0x8D, (STORE + 1) & 0xFF, (STORE + 1) >> 8,   # STA $2201
        0x8E, (STORE + 2) & 0xFF, (STORE + 2) >> 8,   # STX $2202
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,   # STY $2203
        0x43, 0x01,                          # TMA #$01
        0x8D, (STORE + 4) & 0xFF, (STORE + 4) >> 8,   # STA $2204
        0x43, 0x02,                          # TMA #$02
        0x8D, (STORE + 5) & 0xFF, (STORE + 5) >> 8,   # STA $2205
    ])
    halt = reset + len(code)
    return code + bytes([0x80, 0xFE]), halt  # BRA -2


# The bounded wait loop of api_slot_01: LDA $1800; AND #$F8; BEQ free; INX; BNE; INY; BNE.
WAIT_LOOP = bytes([0xAD, 0x00, 0x18, 0x29, 0xF8, 0xF0])
WAIT_TAIL = bytes([0xE8, 0xD0, 0xC8, 0xD0])  # INX BNE, INY BNE (operands follow each branch)


def mutate_timeout(data):
    """Force the bounded wait to exhaust its budget: BEQ free -> NOP NOP.

    Returns a copy. The mutant still returns through the same restore path after
    the 16-bit poll counter wraps, so it checks the A=1 error contract instead of
    a hardware timeout that cannot be produced deterministically with synthetic media.
    """
    variant = bytearray(data)
    hits = [i for i in range(len(data) - len(WAIT_LOOP)) if data[i:i + len(WAIT_LOOP)] == WAIT_LOOP]
    if len(hits) != 1:
        raise ValueError(f"BLOCKED: expected one wait loop, found {len(hits)}")
    start = hits[0]
    tail = data[start + len(WAIT_LOOP) + 1:start + len(WAIT_LOOP) + 1 + len(WAIT_TAIL) + 2]
    if tail[:2] != WAIT_TAIL[:2] or tail[3:5] != WAIT_TAIL[2:]:
        raise ValueError(f"BLOCKED: unexpected wait-loop tail {tail.hex()}")
    variant[start + len(WAIT_LOOP) - 2] = 0xEA  # BEQ free -> NOP
    variant[start + len(WAIT_LOOP) - 1] = 0xEA  # its operand -> NOP
    return bytes(variant)


def run_probe(probe, rom, cue, idle, count=CALL_TIMEOUT_STEPS):
    # idle mode: `count` is a finite budget and stepping stops at the halt loop.
    result = subprocess.run([str(probe), str(rom), str(cue), str(count), "-", "none", str(idle)],
                            timeout=120, capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"probe failed (exit {result.returncode}): {result.stderr[-2000:]}")
    observations = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("CAP ")]
    if len(caps) != 1 or caps[0].get("instruction_step") is not True or caps[0].get("cdrom_media") is not True:
        raise ValueError("instruction debugger/System Card capability missing")
    if [r["phase"] for r in observations] != ["loaded", "cold", "nonreturning", "warm"]:
        raise ValueError("missing real core observations")
    return observations


def check(label, rows, halt, expected_a):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != 0xFF:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X})")
    stored = bytes.fromhex(cold["work_ram_0200_hex"])[:6]
    a, p, x, y, mpr0, mpr1 = stored
    if a != expected_a:
        raise ValueError(f"{label}: A=${a:02X}, want ${expected_a:02X}")
    if x != PRESET_X or y != PRESET_Y:
        raise ValueError(f"{label}: X/Y not preserved (X=${x:02X} Y=${y:02X})")
    if mpr0 != CALLER_MPR0 or mpr1 != CALLER_MPR1:
        raise ValueError(f"{label}: MPR not restored (MPR0=${mpr0:02X} MPR1=${mpr1:02X})")
    if (p & 0x02) != (0x02 if a == 0 else 0x00):
        raise ValueError(f"{label}: Z does not follow A (P=${p:02X} A=${a:02X})")
    if (p & 0x01) != 0x01 or (p & 0x40) != 0x00:
        raise ValueError(f"{label}: caller C/V not preserved (P=${p:02X})")


def run_case(probe, data, folder, cue, reset, label, expected_a, count=CALL_TIMEOUT_STEPS):
    code, halt = guest(reset, entry_address(SLOT_CD_RESET))
    variant = bytearray(data)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(bytes(variant))
    rows = run_probe(probe, rom.resolve(), cue, halt, count)
    check(label, rows, halt, expected_a)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core run of the project-own $01 CD_RESET bus-reset service, "
                         "NOT System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-cdreset-") as tmp:
        folder = Path(tmp)
        build_image(folder / "disc")
        cue = folder / "disc" / CUE_NAME
        run_case(probe, data, folder, cue, reset, "success", 0)
        evidence["cases"].append({"case": "success", "expected_a": 0, "result": "PASS"})
        run_case(probe, mutate_timeout(data), folder, cue, reset, "timeout", 1, count=1_000_000)
        evidence["cases"].append({"case": "injected-timeout", "expected_a": 1, "result": "PASS"})
    (args.rom.parent / "geargrafx-dev-cdreset-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print("PASS real Geargrafx DEV ROM: CD_RESET $01 success (A=0) and injected bounded timeout (A=1); "
          "X/Y/MPR0/MPR1/SP preserved, Z from A, C/V caller-owned")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV CD_RESET integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
