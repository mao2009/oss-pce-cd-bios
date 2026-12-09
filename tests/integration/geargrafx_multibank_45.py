"""Real Geargrafx run of the multibank $45 (MA_SIN) dispatcher (R39/R40).

Exercises a multibank ROM through the DEV API entry $E0CF (Bank0
dispatcher -> MPR6 switch -> Bank3 body -> restore -> caller). Expectations
are this project's own slot-$45 contract (src/bank3/slot_45_bank3.s and
src/overrides/slot_45.s), NOT the reference System Card ABI, which stays
UNVERIFIED.

Profiles (clearly distinct):
  - normal-dev (formal, shipping map): spec/multibank_map_dev.json,
    profile dev-multibank, ROM dev-only-not-compatible-syscard3.pce.
  - experimental: spec/multibank_map.json, profile multibank-experimental,
    ROM dev-multibank-experimental-not-compatible.pce.

The formal normal-dev run is the R40 acceptance target for $45.

MPR6 restore / return-path contract added by R40 lane E (normal-dev target):
  - The dispatcher must restore the EXACT caller MPR6, not only the unmapped
    $F8 sentinel: boundary caller values $00 (bank0 mirrored in the window),
    $01 (the other mapped API bank), $03 (this API's own body bank) and $1F
    (top 8 KiB bank) are each checked by value after return.
  - Caller in the MPR6-switched window: the caller code is aliased at $Dxxx
    (MPR6=0 maps bank0 there), so the JSR to $E0CF stacks a return address in
    $C000-$DFFF (return path 2, docs/1020-multibank-formal.md §4). The suffix
    after the call only runs if MPR6 is restored BEFORE the dispatcher RTS;
    a restore leak returns into bank3 at the same logical address instead.
  - Fault sensitivity: a 1-byte restore-leak mutant (post-body TAM #$40 ->
    TAM #$00, $45 dispatcher only) must be DETECTED for both a mapped caller
    MPR6 and the caller-in-window case (RED->GREEN).
  - Note: for caller MPR6=$03 (equal to the body bank) the final MPR value
    cannot distinguish "restored" from "never switched"; that case proves
    only that the call is correct for that caller state, and is recorded as
    a boundary, not as restore proof.

Trust boundary: builds the trusted ROM in-harness from project sources for
the selected profile. A supplied --rom is executed only after it passes
structural pre-checks AND byte-identity with the trusted build.

Guest: SEI, MPR1=$F8 work RAM, caller SP param, MPR2-5/MPR6 sentinels,
D=1/C=1 on purpose, Y preset, $20FE sentinel, LDA #angle, JSR $E0CF, stores
A/X/P/Y/SP/sentinel, halts. MPR state is read from the probe cold row.

Run: python3 tests/integration/geargrafx_multibank_45.py --all --profile normal-dev
Needs the pinned cc65 and Geargrafx core (make setup). Missing tools exit 3.
"""
import argparse
import datetime as _dt
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
from geargrafx_multibank_3f import (  # noqa: E402
    PROFILE_CONFIGS,
    profile_build_kwargs,
    git_state,
    tool_revisions,
    read_probe_sha256,
    read_runner_sha256,
    verify_bank_shas,
    collect_run_provenance,
    verify_input_rom,
)

BLOCKED_EXIT = 3
SLOT = 0x45
ENTRY = 0xE000 + 3 * SLOT
STORE = 0x2200
IMAGE_BYTES = 256 * 1024
BANK_BYTES = 8192
Y_PRESET = 0x56
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5}

# MA_SIN DEV contract (project-own, NOT reference System Card ABI):
#   in : A = angle (unsigned 8-bit binary angle, 256 steps = one full turn)
#   out: X:A = sin(2*pi*A/256) as signed 16-bit Q15
#        value = round(32767 * sin(...)), X=high, A=low
#   kept: Y and P (restored by PLY/PLP)
#   clobbered: A, X
#   ZP: $F7,$F9,$FA only (not observable via work-RAM probe)
#   precondition: caller SP >= $0A before public JSR (dispatcher entry S >= $08)
# Representative cases: zero/boundary/sign/representative.
CASES = [
    (0x00, "zero"),
    (0x01, "small-pos"),
    (0x3F, "pre-max"),
    (0x40, "max-boundary"),
    (0x41, "post-max"),
    (0x7F, "pre-zero"),
    (0x80, "zero-boundary-neg"),
    (0x81, "small-neg"),
    (0xBF, "pre-min"),
    (0xC0, "min-boundary"),
    (0xC1, "post-min"),
    (0xFF, "last-neg"),
    (0x10, "repr-q0"),
    (0x50, "repr-q1"),
]


def oracle_sin(a: int) -> int:
    """Independent oracle: round-half-up of 32767*sin(2*pi*a/256) (matches slot_45)."""
    return math.floor(32767 * math.sin(2 * math.pi * a / 256) + 0.5)


def expected_sin(a: int) -> tuple[int, int]:
    v = oracle_sin(a) & 0xFFFF
    return v & 0xFF, v >> 8  # (A=low, X=high)


def expected_p(a: int) -> int:
    # Caller sets SEI (I=1), SED (D=1), SEC (C=1), CLV (V=0), then LDA #a.
    # The routine preserves P (PHP/PLP), so P after return reflects LDA #a
    # under D=1,C=1,I=1,V=0.
    return 0x04 | 0x08 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)


def guest(reset, entry, angle, x_sentinel=0x5A, y=Y_PRESET, sp=0xFF, mpr6=0xF8):
    code = bytes([0x78,                    # SEI
                  0xA9, 0xF8, 0x53, 0x02,  # LDA #$F8; TAM #$02 -> MPR1 work RAM
                  0xA2, sp, 0x9A,          # LDX #sp; TXS
                  0xA9, 0xF2, 0x53, 0x04,  # MPR2 sentinel
                  0xA9, 0xF3, 0x53, 0x08,  # MPR3
                  0xA9, 0xF4, 0x53, 0x10,  # MPR4
                  0xA9, 0xF5, 0x53, 0x20,  # MPR5
                  0xA9, mpr6, 0x53, 0x40,  # MPR6 = caller value (dispatcher must restore it)
                  0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                  0xA2, x_sentinel,        # LDX sentinel (result clobbers X)
                  0xA0, y,                 # LDY #y
                  0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # LDA #$A5; STA $20FE sentinel
                  0xA9, angle & 0xFF,      # LDA #angle (sets N/Z)
                  0x20, entry & 0xFF, entry >> 8,  # JSR entry
                  0x8D, 0x00, 0x22,        # STA $2200 (A low result)
                  0x8E, 0x01, 0x22,        # STX $2201 (X high result)
                  0x08, 0x68, 0x8D, 0x02, 0x22,  # PHP; PLA; STA $2202 (P)
                  0x8C, 0x03, 0x22,        # STY $2203
                  0xBA, 0x8E, 0x05, 0x22,  # TSX; STX $2205 (SP)
                  0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # LDA $20FE; STA $2207
                  0x80, 0xFE])
    halt = reset + len(code) - 2
    return code, halt


def guest_bounds(reset, code_len):
    if not (0xE100 <= reset <= 0xFFF6):
        raise ValueError(f"reset ${reset:04X} outside bank0 body")
    if reset + code_len > 0xFFF6:
        raise ValueError("guest code would overlap vectors/reserved area")


class Mismatch(ValueError):
    pass


class RestoreLeak(ValueError):
    """MPR6 was not restored to the caller value (documented restore-leak fault)."""


class NoHalt(ValueError):
    """Guest did not reach its halt (documented return-path fault)."""


_REQUIRED_ROW_FIELDS = ("pc", "sp", "mpr", "work_ram_0200_hex")


def _require_int(value, label, name, bits):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}: {name} {value!r} is not an integer")
    if not 0 <= value < (1 << bits):
        raise ValueError(f"{label}: {name} {value!r} is outside 0..{(1 << bits) - 1}")


def _require_row(label, phase, row, ram_min_bytes):
    """Check one observation row's required fields, then their types/lengths."""
    if not isinstance(row, dict):
        raise ValueError(f"{label}: {phase} row is {type(row).__name__}, want a mapping")
    missing = [k for k in _REQUIRED_ROW_FIELDS if k not in row]
    if missing:
        raise ValueError(f"{label}: {phase} row missing required field(s) {missing}: keys={sorted(row)}")
    _require_int(row["pc"], label, f"{phase} pc", 16)
    _require_int(row["sp"], label, f"{phase} sp", 8)
    mpr = row["mpr"]
    if not isinstance(mpr, (list, tuple)):
        raise ValueError(f"{label}: {phase} mpr {mpr!r} is not a sequence")
    if len(mpr) != 8:
        raise ValueError(f"{label}: {phase} mpr has {len(mpr)} entries, want 8: {mpr!r}")
    for i, value in enumerate(mpr):
        _require_int(value, label, f"{phase} mpr[{i}]", 8)
    ram = row["work_ram_0200_hex"]
    if not isinstance(ram, str):
        raise ValueError(f"{label}: {phase} work_ram_0200_hex {ram!r} is not a hex string")
    try:
        raw = bytes.fromhex(ram)
    except ValueError as e:
        raise ValueError(f"{label}: {phase} work_ram_0200_hex is not valid hex: {e}") from e
    if len(raw) < ram_min_bytes:
        raise ValueError(f"{label}: {phase} work_ram_0200_hex has {len(raw)} bytes, want at least {ram_min_bytes}")


def _phase_rows(rows, label, ram_min_bytes=8):
    """Return the unique cold/warm rows after completeness and shape validation.

    R41-01 ordering, before any contract judgement: (1) cold/warm existence and
    uniqueness, (2) required fields for judgement, (3) field types and lengths.
    Incomplete or malformed observations raise ValueError, which classify_fault
    reports as invalid-observation -- never as an expected fault.
    """
    if not isinstance(rows, (list, tuple)):
        raise ValueError(f"{label}: observations are {type(rows).__name__}, want a sequence")
    cold_rows = [r for r in rows if isinstance(r, dict) and r.get("phase") == "cold"]
    warm_rows = [r for r in rows if isinstance(r, dict) and r.get("phase") == "warm"]
    phases = [r.get("phase") if isinstance(r, dict) else type(r).__name__ for r in rows]
    if len(cold_rows) != 1:
        raise ValueError(f"{label}: expected 1 cold row, got {len(cold_rows)} phases={phases}")
    if len(warm_rows) != 1:
        raise ValueError(f"{label}: expected 1 warm row, got {len(warm_rows)} phases={phases}")
    cold, warm = cold_rows[0], warm_rows[0]
    _require_row(label, "cold", cold, ram_min_bytes)
    _require_row(label, "warm", warm, ram_min_bytes)
    return cold, warm


def classify_fault(checker, rows, halt):
    """Classify a checker rejection by documented cause; never treat it as generic.

    Returns (kind, detail). Kinds: mpr6-restore-leak, return-path-no-halt,
    value-mismatch (unrelated register/result), invalid-observation
    (malformed/missing record), or no-rejection.
    """
    try:
        checker(rows, halt)
    except RestoreLeak as e:
        return "mpr6-restore-leak", str(e)
    except NoHalt as e:
        return "return-path-no-halt", str(e)
    except Mismatch as e:
        return "value-mismatch", str(e)
    except ValueError as e:
        return "invalid-observation", str(e)
    return "no-rejection", None


def check(label, rows, halt, angle, y=Y_PRESET, sp=0xFF, x_sentinel=0x5A,
          mpr6=0xF8):
    # Completeness/shape first (R41-01): a malformed record must never be
    # reported as an MPR6 restore leak, a no-halt, or a value mismatch.
    cold, warm = _phase_rows(rows, label)
    if cold["pc"] != halt:
        raise NoHalt(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp:02X}")
    mpr = cold["mpr"]
    if mpr[6] != mpr6:
        raise RestoreLeak(f"{label}: MPR6 ${mpr[6]:02X} want ${mpr6:02X} (restore leak)")
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    exp_a, exp_x = expected_sin(angle)
    observed = {"a": s[0], "x": s[1], "p": s[2] & 0xCF, "y": s[3],
                "sp": s[5], "s20fe": s[7],
                "pc": cold["pc"], "mpr": list(cold["mpr"])}
    want = {"a": exp_a, "x": exp_x, "p": expected_p(angle), "y": y, "sp": sp, "s20fe": 0xA5}
    if {k: observed[k] for k in want} != want:
        raise Mismatch(f"{label}: observed {observed} want {want} (angle={angle:#04x} sin={oracle_sin(angle)})")
    # Warm phase: already proven present and well-formed above, so any
    # rejection here is a real contract fault, not a missing record.
    if warm["pc"] != halt:
        raise NoHalt(f"{label}: warm not at halt (pc ${warm['pc']:04X} want ${halt:04X})")
    if warm["sp"] != sp:
        raise ValueError(f"{label}: warm SP ${warm['sp']:02X} want ${sp:02X}")
    wmpr = warm["mpr"]
    for i, want_m in MPR_SENTINELS.items():
        if wmpr[i] != want_m:
            raise ValueError(f"{label}: warm MPR{i} ${wmpr[i]:02X} want ${want_m:02X}")
    if wmpr[1] != 0xF8 or wmpr[7] != 0:
        raise ValueError(f"{label}: warm MPR1/7 changed {wmpr}")
    if wmpr[6] != mpr6:
        raise RestoreLeak(f"{label}: warm MPR6 ${wmpr[6]:02X} want ${mpr6:02X} (restore leak)")
    ws = bytes.fromhex(warm["work_ram_0200_hex"])
    warm_observed = {"a": ws[0], "x": ws[1], "p": ws[2] & 0xCF, "y": ws[3],
                     "sp": ws[5], "s20fe": ws[7],
                     "pc": warm["pc"], "mpr": list(warm["mpr"])}
    if {k: warm_observed[k] for k in want} != want:
        raise Mismatch(f"{label}: warm observed {warm_observed} want {want} (angle={angle:#04x} sin={oracle_sin(angle)})")
    return observed


def _patched_variant(base, reset, code):
    """Return `base` with `code` patched over the trusted image at reset."""
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    return bytes(variant)


def _run(probe, base, folder, cue, reset, label, code):
    """Patch `code` over the trusted image at reset and execute it once.

    Returns (rows, sha256 of the EXECUTED image), so callers can bind evidence
    to the variant actually run rather than to the pre-guest base image.
    """
    variant = _patched_variant(base, reset, code)
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue)
    return rows, hashlib.sha256(variant).hexdigest()


def run_case(probe, base, folder, cue, reset, label, angle, y=Y_PRESET, sp=0xFF,
             x_sentinel=0x5A, mpr6=0xF8):
    code, halt = guest(reset, ENTRY, angle, x_sentinel, y, sp, mpr6)
    rows, vsha = _run(probe, base, folder, cue, reset, label, code)
    observed = check(label, rows, halt, angle, y, sp, x_sentinel, mpr6)
    return rows, observed, vsha


def guest_callerbank(reset, entry, angle, y=Y_PRESET, sp=0xFF):
    """JSR $E0CF issued from the $C000-window alias (MPR6=0 maps bank0).

    Physical bank0 offset $1000 ($F000) aliases to $D000 when MPR6=0, so a JMP
    to (reset-0x2000)+off transfers PC into the MPR6-switched window before the
    JSR: the dispatcher then stacks a return address in $C000-$DFFF (return
    path 2, docs/1020-multibank-formal.md §4), not a bank0 address. MPR6=0
    must be restored BEFORE the dispatcher RTS for the return to land back in
    $Dxxx; a restore leak returns into bank3 at the same logical address.
    """
    prefix = bytearray(bytes([
        0x78,                    # SEI
        0xA9, 0xF8, 0x53, 0x02,  # MPR1 work RAM
        0xA2, sp, 0x9A,          # SP
        0xA9, 0xF2, 0x53, 0x04, 0xA9, 0xF3, 0x53, 0x08,
        0xA9, 0xF4, 0x53, 0x10, 0xA9, 0xF5, 0x53, 0x20,
        0xA9, 0x00, 0x53, 0x40,  # MPR6 = 0 (bank0 alias at $C000)
        0xF8, 0x38, 0xB8,
        0xA2, 0x5A, 0xA0, y,
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,
    ]))
    jmp_at = reset + len(prefix)
    alias_next = (jmp_at + 3) - 0x2000
    if not (0xC000 <= alias_next < 0xE000):
        raise ValueError(f"callerbank alias ${alias_next:04X} outside $C000 window")
    code = bytearray(prefix)
    code += bytes([0x4C, alias_next & 0xFF, alias_next >> 8])  # JMP alias
    suffix = bytearray(bytes([
        0xA9, angle & 0xFF,          # LDA #angle
        0x20, entry & 0xFF, entry >> 8,  # JSR $E0CF (issued from $Dxxx)
        0x8D, 0x00, 0x22, 0x8E, 0x01, 0x22,
        0x08, 0x68, 0x8D, 0x02, 0x22,
        0x8C, 0x03, 0x22, 0xBA, 0x8E, 0x05, 0x22,
        0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,
        0x80, 0xFE,
    ]))
    if alias_next + len(suffix) > 0xE000:
        raise ValueError("callerbank suffix would leave the $C000-$DFFF window")
    code += suffix
    halt_alias = alias_next + len(suffix) - 2
    return bytes(code), halt_alias


def run_callerbank(probe, base, folder, cue, reset, label, angle, sp=0xFF):
    code, halt = guest_callerbank(reset, ENTRY, angle, sp=sp)
    rows, vsha = _run(probe, base, folder, cue, reset, label, code)
    observed = check(label, rows, halt, angle, sp=sp, mpr6=0x00)
    return rows, observed, vsha


def mpr_restore_leak(trusted):
    """1-byte mutant: post-body TAM #$40 -> TAM #$00 (MPR6 restore leak).

    Targets the $45 dispatcher only (located via the $E0CF table entry), so
    the $3F dispatcher's restore stays intact. TAM #$00 changes no MPR, so
    MPR6 keeps the body bank ($03) after return.
    """
    b0 = trusted[:BANK_BYTES]
    e = b0[3 * SLOT + 1] | (b0[3 * SLOT + 2] << 8)
    if b0[3 * SLOT] != 0x4C or not (0xE100 <= e < 0xE800):
        raise ValueError(f"$E0CF entry invalid (${e:04X})")
    base = e - 0xE000
    jsr = bytes(b0).index(bytes([0x20, 0x00, 0xC0]), base)
    j = bytes(b0).index(bytes([0x53, 0x40]), jsr)
    v = bytearray(trusted)
    v[j + 1] = 0x00  # TAM #$00: no-op, MPR6 keeps the body bank (restore leak)
    return bytes(v)


def guest_continuous(reset, entry, a1, a2, x1=0x5A, x2=0x33, y=Y_PRESET, sp=0xFF):
    # Two consecutive $45 calls. Y is loaded once before call 1 and must be
    # preserved across call 1 into call 2 (call 2 does not reload Y).
    code = bytes([
        0x78,                          # SEI
        0xA9, 0xF8, 0x53, 0x02,        # MPR1 work RAM
        0xA2, sp, 0x9A,                # SP
        0xA9, 0xF2, 0x53, 0x04,        # MPR2
        0xA9, 0xF3, 0x53, 0x08,        # MPR3
        0xA9, 0xF4, 0x53, 0x10,        # MPR4
        0xA9, 0xF5, 0x53, 0x20,        # MPR5
        0xA9, 0xF8, 0x53, 0x40,        # MPR6 = $F8
        0xF8, 0x38, 0xB8,              # SED, SEC, CLV
        0xA0, y,                       # LDY once (preserved across calls)
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # sentinel
        # call 1
        0xA2, x1,                      # X sentinel
        0xA9, a1,                      # angle 1
        0x20, entry & 0xFF, entry >> 8,
        0x8D, 0x00, 0x22,              # A1 -> $2200
        0x8E, 0x01, 0x22,              # X1 -> $2201
        0x08, 0x68, 0x8D, 0x02, 0x22,  # P1 -> $2202
        0x8C, 0x03, 0x22,              # Y after call1 -> $2203
        # call 2 (Y not reloaded)
        0xA2, x2,
        0xA9, a2,
        0x20, entry & 0xFF, entry >> 8,
        0x8D, 0x10, 0x22,              # A2 -> $2210
        0x8E, 0x11, 0x22,              # X2 -> $2211
        0x08, 0x68, 0x8D, 0x12, 0x22,  # P2 -> $2212
        0x8C, 0x13, 0x22,              # Y after call2 -> $2213
        # final
        0xBA, 0x8E, 0x05, 0x22,        # SP -> $2205
        0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # sentinel -> $2207
        0x80, 0xFE,
    ])
    halt = reset + len(code) - 2
    return code, halt


def check_continuous(label, rows, halt, a1, a2, y=Y_PRESET, sp=0xFF):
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
    if mpr[6] != 0xF8:
        raise ValueError(f"{label}: MPR6 ${mpr[6]:02X} want $F8 (restore leak)")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    exp1_a, exp1_x = expected_sin(a1)
    exp2_a, exp2_x = expected_sin(a2)
    obs1 = {"a": s[0], "x": s[1], "p": s[2] & 0xCF, "y": s[3]}
    obs2 = {"a": s[0x10], "x": s[0x11], "p": s[0x12] & 0xCF, "y": s[0x13]}
    want1 = {"a": exp1_a, "x": exp1_x, "p": expected_p(a1), "y": y}
    want2 = {"a": exp2_a, "x": exp2_x, "p": expected_p(a2), "y": y}
    if obs1 != want1:
        raise Mismatch(f"{label} call1: observed {obs1} want {want1} (a1={a1:#04x})")
    if obs2 != want2:
        raise Mismatch(f"{label} call2: observed {obs2} want {want2} (a2={a2:#04x})")
    if s[5] != sp:
        raise ValueError(f"{label}: SP store ${s[5]:02X} want ${sp:02X}")
    if s[7] != 0xA5:
        raise ValueError(f"{label}: sentinel $20FE changed to ${s[7]:02X}")
    cold_rows = [r for r in rows if r.get("phase") == "cold"]
    if len(cold_rows) != 1:
        raise ValueError(f"{label}: expected 1 cold row, got {len(cold_rows)} phases={[r.get('phase') for r in rows]}")
    warm_rows = [r for r in rows if r.get("phase") == "warm"]
    if len(warm_rows) != 1:
        raise ValueError(f"{label}: expected 1 warm row, got {len(warm_rows)} phases={[r.get('phase') for r in rows]}")
    warm = warm_rows[0]
    if warm.get("pc") != halt:
        raise ValueError(f"{label}: warm not at halt (pc ${warm.get('pc', -1):04X} want ${halt:04X})")
    if warm.get("sp") != sp:
        raise ValueError(f"{label}: warm SP ${warm.get('sp', -1):02X} want ${sp:02X}")
    wmpr = warm.get("mpr")
    for i, want_m in MPR_SENTINELS.items():
        if wmpr is None or wmpr[i] != want_m:
            raise ValueError(f"{label}: warm MPR{i} ${(wmpr[i] if wmpr else -1):02X} want ${want_m:02X}")
    if wmpr[1] != 0xF8 or wmpr[7] != 0:
        raise ValueError(f"{label}: warm MPR1/7 changed {wmpr}")
    if wmpr[6] != 0xF8:
        raise ValueError(f"{label}: warm MPR6 ${wmpr[6]:02X} want $F8 (restore leak)")
    ws = bytes.fromhex(warm["work_ram_0200_hex"])
    wobs1 = {"a": ws[0], "x": ws[1], "p": ws[2] & 0xCF, "y": ws[3]}
    wobs2 = {"a": ws[0x10], "x": ws[0x11], "p": ws[0x12] & 0xCF, "y": ws[0x13]}
    if wobs1 != want1:
        raise Mismatch(f"{label} warm call1: observed {wobs1} want {want1} (a1={a1:#04x})")
    if wobs2 != want2:
        raise Mismatch(f"{label} warm call2: observed {wobs2} want {want2} (a2={a2:#04x})")
    if ws[5] != sp:
        raise ValueError(f"{label}: warm SP store ${ws[5]:02X} want ${sp:02X}")
    if ws[7] != 0xA5:
        raise ValueError(f"{label}: warm sentinel $20FE changed to ${ws[7]:02X}")
    return {"call1": obs1, "call2": obs2, "mpr": list(mpr), "sp": cold["sp"]}


SLOT_3F = 0x3F
ENTRY_3F = 0xE000 + 3 * SLOT_3F
SLOT_45 = 0x45
ENTRY_45 = 0xE000 + 3 * SLOT_45


def expected_mul(a: int, x: int) -> tuple[int, int]:
    product = a * x
    return product & 0xFF, product >> 8  # (A=low, X=high)


def guest_interleaved_3f_45_3f(reset, a1, x1, angle, a2, x2, y=Y_PRESET, sp=0xFF):
    # Sequence: $3F -> $45 -> $3F. Y is loaded once and must survive all calls.
    # MPR6 starts at $F8; each dispatcher must restore it.
    code = bytes([
        0x78,                          # SEI
        0xA9, 0xF8, 0x53, 0x02,        # MPR1 work RAM
        0xA2, sp, 0x9A,                # SP
        0xA9, 0xF2, 0x53, 0x04,        # MPR2
        0xA9, 0xF3, 0x53, 0x08,        # MPR3
        0xA9, 0xF4, 0x53, 0x10,        # MPR4
        0xA9, 0xF5, 0x53, 0x20,        # MPR5
        0xA9, 0xF8, 0x53, 0x40,        # MPR6 = $F8
        0xF8, 0x38, 0xB8,              # SED, SEC, CLV
        0xA0, y,                       # LDY once
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # sentinel
        # $3F call 1
        0xA2, x1,
        0xA9, a1,
        0x20, ENTRY_3F & 0xFF, ENTRY_3F >> 8,
        0x8D, 0x00, 0x22,              # mul1 A -> $2200
        0x8E, 0x01, 0x22,              # mul1 X -> $2201
        0x08, 0x68, 0x8D, 0x02, 0x22,  # mul1 P -> $2202
        0x8C, 0x03, 0x22,              # Y -> $2203
        # $45 call
        0xA2, 0x5A,                    # X sentinel (clobbered by sin)
        0xA9, angle,
        0x20, ENTRY_45 & 0xFF, ENTRY_45 >> 8,
        0x8D, 0x10, 0x22,              # sin A -> $2210
        0x8E, 0x11, 0x22,              # sin X -> $2211
        0x08, 0x68, 0x8D, 0x12, 0x22,  # sin P -> $2212
        0x8C, 0x13, 0x22,              # Y -> $2213
        # $3F call 2
        0xA2, x2,
        0xA9, a2,
        0x20, ENTRY_3F & 0xFF, ENTRY_3F >> 8,
        0x8D, 0x20, 0x22,              # mul2 A -> $2220
        0x8E, 0x21, 0x22,              # mul2 X -> $2221
        0x08, 0x68, 0x8D, 0x22, 0x22,  # mul2 P -> $2222
        0x8C, 0x23, 0x22,              # Y -> $2223
        # final
        0xBA, 0x8E, 0x05, 0x22,        # SP -> $2205
        0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # sentinel -> $2207
        0x80, 0xFE,
    ])
    halt = reset + len(code) - 2
    return code, halt


def guest_interleaved_45_3f_45(reset, angle1, a_mul, x_mul, angle2, y=Y_PRESET, sp=0xFF):
    # Reverse sequence: $45 -> $3F -> $45.
    code = bytes([
        0x78,                          # SEI
        0xA9, 0xF8, 0x53, 0x02,        # MPR1 work RAM
        0xA2, sp, 0x9A,                # SP
        0xA9, 0xF2, 0x53, 0x04,        # MPR2
        0xA9, 0xF3, 0x53, 0x08,        # MPR3
        0xA9, 0xF4, 0x53, 0x10,        # MPR4
        0xA9, 0xF5, 0x53, 0x20,        # MPR5
        0xA9, 0xF8, 0x53, 0x40,        # MPR6 = $F8
        0xF8, 0x38, 0xB8,              # SED, SEC, CLV
        0xA0, y,                       # LDY once
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # sentinel
        # $45 call 1
        0xA2, 0x5A,
        0xA9, angle1,
        0x20, ENTRY_45 & 0xFF, ENTRY_45 >> 8,
        0x8D, 0x00, 0x22,
        0x8E, 0x01, 0x22,
        0x08, 0x68, 0x8D, 0x02, 0x22,
        0x8C, 0x03, 0x22,
        # $3F call
        0xA2, x_mul,
        0xA9, a_mul,
        0x20, ENTRY_3F & 0xFF, ENTRY_3F >> 8,
        0x8D, 0x10, 0x22,
        0x8E, 0x11, 0x22,
        0x08, 0x68, 0x8D, 0x12, 0x22,
        0x8C, 0x13, 0x22,
        # $45 call 2
        0xA2, 0x33,
        0xA9, angle2,
        0x20, ENTRY_45 & 0xFF, ENTRY_45 >> 8,
        0x8D, 0x20, 0x22,
        0x8E, 0x21, 0x22,
        0x08, 0x68, 0x8D, 0x22, 0x22,
        0x8C, 0x23, 0x22,
        # final
        0xBA, 0x8E, 0x05, 0x22,
        0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,
        0x80, 0xFE,
    ])
    halt = reset + len(code) - 2
    return code, halt


def _obs_bytes(rows, halt):
    cold_rows = [r for r in rows if r.get("phase") == "cold"]
    if len(cold_rows) != 1:
        raise ValueError(f"expected exactly 1 cold row, got {len(cold_rows)} phases={[r.get('phase') for r in rows]}")
    row = cold_rows[0]
    if row.get("pc") != halt:
        raise ValueError(f"cold not at halt: pc=${row.get('pc', -1):04X} want=${halt:04X}")
    warm_rows = [r for r in rows if r.get("phase") == "warm"]
    if len(warm_rows) != 1:
        raise ValueError(f"expected exactly 1 warm row, got {len(warm_rows)} phases={[r.get('phase') for r in rows]}")
    warm = warm_rows[0]
    if warm.get("pc") != halt:
        raise ValueError(f"warm not at halt: pc=${warm.get('pc', -1):04X} want=${halt:04X}")
    # Warm must match cold observable state (same execution result/MPR).
    # MPR0 is not part of the MA_SIN contract check and may differ by probe phase.
    if warm.get("sp") != row.get("sp"):
        raise ValueError(f"cold/warm mismatch for sp: cold={row.get('sp')!r} warm={warm.get('sp')!r}")
    cold_mpr = row.get("mpr")
    warm_mpr = warm.get("mpr")
    if cold_mpr is None or warm_mpr is None or len(cold_mpr) != 8 or len(warm_mpr) != 8:
        raise ValueError(f"cold/warm mpr missing/shape: cold={cold_mpr!r} warm={warm_mpr!r}")
    for i in (1, 2, 3, 4, 5, 6, 7):
        if warm_mpr[i] != cold_mpr[i]:
            raise ValueError(f"cold/warm mismatch for mpr{i}: cold=${cold_mpr[i]:02X} warm=${warm_mpr[i]:02X}")
    # MPR0 is excluded from cold/warm equality: outside MA_MUL8U/MA_SIN contract
    # and observed to differ by probe phase on real Geargrafx (cold!=warm) while
    # MPR1-7 match the contract. RAM/result/MPR1-7/SP are validated below.
    if warm.get("work_ram_0200_hex") != row.get("work_ram_0200_hex"):
        raise ValueError("cold/warm work_ram_0200_hex mismatch")
    b = bytes.fromhex(row["work_ram_0200_hex"])
    return row, warm, b


def _require(cond, label, field, observed, expected):
    if not cond:
        raise Mismatch(f"{label}: {field} observed={observed!r} expected={expected!r}")


def check_interleaved_3f_45_3f(label, rows, halt, a1, x1, angle, a2, x2, y=Y_PRESET, sp=0xFF):
    row, warm, b = _obs_bytes(rows, halt)
    lo1, hi1 = expected_mul(a1, x1)
    lo2, hi2 = expected_mul(a2, x2)
    sa, sx = expected_sin(angle)
    # mul1
    _require(b[0x00] == lo1 and b[0x01] == hi1, label, "mul1_a_x", (hex(b[0x00]), hex(b[0x01])), (hex(lo1), hex(hi1)))
    _require((b[0x02] & 0xCF) == (expected_p(a1) & 0xCF), label, "mul1_p", hex(b[0x02] & 0xCF), hex(expected_p(a1) & 0xCF))
    _require(b[0x03] == y, label, "mul1_y", hex(b[0x03]), hex(y))
    # sin
    _require(b[0x10] == sa and b[0x11] == sx, label, "sin_a_x", (hex(b[0x10]), hex(b[0x11])), (hex(sa), hex(sx)))
    _require((b[0x12] & 0xCF) == (expected_p(angle) & 0xCF), label, "sin_p", hex(b[0x12] & 0xCF), hex(expected_p(angle) & 0xCF))
    _require(b[0x13] == y, label, "sin_y", hex(b[0x13]), hex(y))
    # mul2
    _require(b[0x20] == lo2 and b[0x21] == hi2, label, "mul2_a_x", (hex(b[0x20]), hex(b[0x21])), (hex(lo2), hex(hi2)))
    _require((b[0x22] & 0xCF) == (expected_p(a2) & 0xCF), label, "mul2_p", hex(b[0x22] & 0xCF), hex(expected_p(a2) & 0xCF))
    _require(b[0x23] == y, label, "mul2_y", hex(b[0x23]), hex(y))
    # sp/sentinel/mpr
    _require(b[0x05] == sp, label, "sp_ram", hex(b[0x05]), hex(sp))
    _require(row.get("sp") == sp, label, "cpu_sp_cold", row.get("sp"), sp)
    _require(warm.get("sp") == sp, label, "cpu_sp_warm", warm.get("sp"), sp)
    _require(b[0x07] == 0xA5, label, "sentinel", hex(b[0x07]), hex(0xA5))
    mpr = row["mpr"]
    for i, v in {1: 0xF8, 2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5, 6: 0xF8, 7: 0x00}.items():
        _require(mpr[i] == v, label, f"mpr{i}", hex(mpr[i]), hex(v))
    return {"a1": a1, "x1": x1, "angle": angle, "a2": a2, "x2": x2, "ok": True}


def check_interleaved_45_3f_45(label, rows, halt, angle1, a_mul, x_mul, angle2, y=Y_PRESET, sp=0xFF):
    row, warm, b = _obs_bytes(rows, halt)
    sa1, sx1 = expected_sin(angle1)
    sa2, sx2 = expected_sin(angle2)
    lo, hi = expected_mul(a_mul, x_mul)
    _require(b[0x00] == sa1 and b[0x01] == sx1, label, "sin1_a_x", (hex(b[0x00]), hex(b[0x01])), (hex(sa1), hex(sx1)))
    _require((b[0x02] & 0xCF) == (expected_p(angle1) & 0xCF), label, "sin1_p", hex(b[0x02] & 0xCF), hex(expected_p(angle1) & 0xCF))
    _require(b[0x03] == y, label, "sin1_y", hex(b[0x03]), hex(y))
    _require(b[0x10] == lo and b[0x11] == hi, label, "mul_a_x", (hex(b[0x10]), hex(b[0x11])), (hex(lo), hex(hi)))
    _require((b[0x12] & 0xCF) == (expected_p(a_mul) & 0xCF), label, "mul_p", hex(b[0x12] & 0xCF), hex(expected_p(a_mul) & 0xCF))
    _require(b[0x13] == y, label, "mul_y", hex(b[0x13]), hex(y))
    _require(b[0x20] == sa2 and b[0x21] == sx2, label, "sin2_a_x", (hex(b[0x20]), hex(b[0x21])), (hex(sa2), hex(sx2)))
    _require((b[0x22] & 0xCF) == (expected_p(angle2) & 0xCF), label, "sin2_p", hex(b[0x22] & 0xCF), hex(expected_p(angle2) & 0xCF))
    _require(b[0x23] == y, label, "sin2_y", hex(b[0x23]), hex(y))
    _require(b[0x05] == sp, label, "sp_ram", hex(b[0x05]), hex(sp))
    _require(row.get("sp") == sp, label, "cpu_sp_cold", row.get("sp"), sp)
    _require(warm.get("sp") == sp, label, "cpu_sp_warm", warm.get("sp"), sp)
    _require(b[0x07] == 0xA5, label, "sentinel", hex(b[0x07]), hex(0xA5))
    mpr = row["mpr"]
    for i, v in {1: 0xF8, 2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5, 6: 0xF8, 7: 0x00}.items():
        _require(mpr[i] == v, label, f"mpr{i}", hex(mpr[i]), hex(v))
    return {"angle1": angle1, "a_mul": a_mul, "x_mul": x_mul, "angle2": angle2, "ok": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=None)
    parser.add_argument("--mode", default="debug", choices=("debug", "release"))
    parser.add_argument("--profile", default="experimental", choices=("experimental", "normal-dev"))
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    from build_multibank_experimental import run_profile
    cfg = PROFILE_CONFIGS[args.profile]
    build_kwargs = profile_build_kwargs(args.profile)
    evidence = {"argv": sys.argv, "git": git_state(),
                "run_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "tools": tool_revisions(),
                "mode": args.mode, "profile": args.profile,
                "profile_id": cfg["profile_id"],
                "map_path": str(cfg["map_path"].relative_to(ROOT)),
                "cases": [], "continuous": [], "interleaved": [],
                "mpr6": [], "callerbank": [], "faults": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb45-") as tmp:
            build_dir = Path(tmp) / "trusted"
            trusted_rom = run_profile(build_dir, args.mode, **build_kwargs)
            trusted = trusted_rom.read_bytes()
            evidence["trusted_sha256"] = hashlib.sha256(trusted).hexdigest()
            supplied = args.rom.read_bytes() if args.rom else trusted
            evidence["supplied_sha256"] = hashlib.sha256(supplied).hexdigest()
            evidence["supplied_is_trusted"] = (supplied == trusted)
            code_len = len(guest(0xE000, ENTRY, 0x00)[0])
            info = verify_input_rom(supplied, trusted, code_len)
            reset = info["reset"]
            base = supplied
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)
            evidence["probe_sha256"] = read_probe_sha256(probe)
            evidence["runner_sha256"] = read_runner_sha256()
            trusted_manifest = json.loads((build_dir / "manifest.json").read_text(encoding="utf-8"))
            evidence["provenance"] = collect_run_provenance(
                trusted_manifest, evidence["trusted_sha256"],
                evidence["supplied_sha256"], evidence.get("probe_sha256"),
                args.mode, sys.argv, evidence.get("runner_sha256"),
                expected_profile=cfg["profile_id"],
                manifest_root=ROOT,
                manifest_map_path=cfg["map_path"])
            evidence["bank_shas"] = verify_bank_shas(supplied, trusted, trusted_manifest)

            for angle, name in CASES:
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mb45-{name}-{angle:02x}", angle)
                lo, hi = expected_sin(angle)
                evidence["cases"].append({"angle": angle, "name": name, "y": Y_PRESET, "sp": 0xFF,
                                          "expected": {"a": lo, "x": hi}, "observed": obs,
                                          "variant_sha256": vsha})
            # y=00
            _, obs, vsha = run_case(probe, base, folder, cue, reset, "mb45-y00", 0x10, y=0x00)
            lo, hi = expected_sin(0x10)
            evidence["cases"].append({"angle": 0x10, "name": "y00", "y": 0x00, "sp": 0xFF,
                                      "expected": {"a": lo, "x": hi}, "observed": obs,
                                      "variant_sha256": vsha})
            # sp boundaries
            for sp in (0x0D, 0x80):
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mb45-sp-{sp:02x}", 0x40, sp=sp)
                lo, hi = expected_sin(0x40)
                evidence["cases"].append({"angle": 0x40, "name": f"sp-{sp:02x}", "y": Y_PRESET, "sp": sp,
                                          "expected": {"a": lo, "x": hi}, "observed": obs,
                                          "variant_sha256": vsha})

            # MPR6 caller-value boundary: the dispatcher must restore the exact
            # caller value, not only the unmapped $F8 sentinel. $00 = bank0
            # mirrored in the window, $01 = the other mapped API bank, $03 =
            # this API's own body bank, $1F = top 8 KiB bank.
            for mpr6 in (0x00, 0x01, 0x03, 0x1F):
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mb45-mpr{mpr6:02x}", 0x40, mpr6=mpr6)
                lo, hi = expected_sin(0x40)
                evidence["mpr6"].append({"mpr6": mpr6, "angle": 0x40,
                                          "expected": {"a": lo, "x": hi}, "observed": obs,
                                          "variant_sha256": vsha})

            # Caller in the MPR6-switched window ($Dxxx alias of bank0): the
            # dispatcher stacks a return address in $C000-$DFFF (return path 2)
            # and must restore MPR6=0 BEFORE its RTS.
            for angle in (0x40, 0xC0):
                _, obs, vsha = run_callerbank(probe, base, folder, cue, reset,
                                             f"mb45-cb-{angle:02x}", angle)
                evidence["callerbank"].append({"angle": angle, "observed": obs,
                                               "variant_sha256": vsha})

            # RED/fault: the MPR6 restore leak must be detected for a mapped
            # caller MPR6 and for the caller-in-window return.
            leak = mpr_restore_leak(trusted)
            leak_sha = hashlib.sha256(leak).hexdigest()
            fault_bindings = [
                # Mapped caller MPR6: the documented failure is the MPR6
                # restore mismatch (MPR6 keeps the body bank $03).
                ("R45-RESTORE-MPR01", guest(reset, ENTRY, 0x40, mpr6=0x01),
                 lambda rows, halt: check("R45-RESTORE-MPR01", rows, halt, 0x40, mpr6=0x01),
                 "mpr6-restore-leak"),
                # Caller in the MPR6=0 window: the leaked MPR6 sends the RTS
                # into bank3 at the same logical address, so the suffix never
                # reaches the halt (return path 2).
                ("R45-RESTORE-CALLERBANK", guest_callerbank(reset, ENTRY, 0x40),
                 lambda rows, halt: check("R45-RESTORE-CALLERBANK", rows, halt, 0x40, mpr6=0x00),
                 "return-path-no-halt"),
            ]
            for name, (code, halt), checker, expected_kind in fault_bindings:
                rows, vsha = _run(probe, leak, folder, cue, reset, name, code)
                # Evidence identity: the recorded SHA must name the executed
                # (guest-patched) image, not the mutant base it was built from.
                want_vsha = hashlib.sha256(_patched_variant(leak, reset, code)).hexdigest()
                if vsha != want_vsha or vsha == leak_sha:
                    raise AssertionError(
                        f"{name}: variant identity mismatch executed={vsha} "
                        f"want={want_vsha} mutant_base={leak_sha}")
                kind, detail = classify_fault(checker, rows, halt)
                if kind != expected_kind:
                    raise AssertionError(
                        f"{name}: expected {expected_kind} fault, got {kind}: {detail}")
                evidence["faults"].append({
                    "name": name, "note": "MPR6 restore leak (TAM #$40->#$00)",
                    "expected_rejection": expected_kind,
                    "rejection_kind": kind, "detected": detail,
                    "mutant_base_sha256": leak_sha,
                    "variant_sha256": vsha})

            # continuous: two $45 calls
            code, halt = guest_continuous(reset, ENTRY, 0x10, 0xC0)
            variant = bytearray(base)
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / "cont-45.pce"
            rom.write_bytes(variant)
            rows = dev.run_probe(probe, rom.resolve(), cue)
            r = check_continuous("cont-45", rows, halt, 0x10, 0xC0)
            evidence["continuous"].append(r)

            # interleaved $3F->$45->$3F
            code, halt = guest_interleaved_3f_45_3f(reset, 0x12, 0x34, 0x40, 0xFF, 0xFF)
            variant = bytearray(base)
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / "inter-3f45-3f.pce"
            rom.write_bytes(variant)
            rows = dev.run_probe(probe, rom.resolve(), cue)
            evidence["interleaved"].append(check_interleaved_3f_45_3f(
                "inter-3f45-3f", rows, halt, 0x12, 0x34, 0x40, 0xFF, 0xFF))

            # interleaved $45->$3F->$45
            code, halt = guest_interleaved_45_3f_45(reset, 0x10, 0x12, 0x34, 0xC0)
            variant = bytearray(base)
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / "inter-45-3f45.pce"
            rom.write_bytes(variant)
            rows = dev.run_probe(probe, rom.resolve(), cue)
            evidence["interleaved"].append(check_interleaved_45_3f_45(
                "inter-45-3f45", rows, halt, 0x10, 0x12, 0x34, 0xC0))

    except AssertionError as e:
        evidence["failures"].append(str(e))
        print(f"RED/MISMATCH: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    print(f"GREEN: {len(evidence['cases'])} cases, continuous={len(evidence['continuous'])} interleaved={len(evidence['interleaved'])} "
          f"mpr6={len(evidence['mpr6'])} callerbank={len(evidence['callerbank'])} faults={len(evidence['faults'])}")
    if args.out:
        args.out.write_text(json.dumps(evidence, indent=1) + "\n")
    else:
        print(json.dumps(evidence, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
