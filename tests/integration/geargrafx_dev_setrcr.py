"""Real Geargrafx run of the DEV EX_SETRCR entry (slot $38, candidate $E0A8, Issue #66).

Class: FUNCTIONAL real-core evidence for this project's own EX_SETRCR contract,
with PRESERVATION assertions. NOT reference System Card ABI compatibility: the
genuine EX_SETRCR contract stays UNVERIFIED and this test makes no ABI claim.

Contract basis (explicit, project-own):
  * src/overrides/slot_38.s -- the implementation under test.
  * docs/66-ex-setrcr-contract.md -- the contract (ok/reject, flags, stack, DENY list).
  * spec/dev_implementations.json id 56 -- ledger entry (PROJECT_SPEC_ONLY).

The DEV API table entry ($E000 + 3*$38, a 3-byte JMP) is executed on the pinned
Geargrafx core; the override body is never called directly. A guest replaces the
ROM reset code: MPR1 = work RAM, MPR0 = $FF (documented caller precondition),
preload VDC RCR (R06) with a sentinel, move AR away to an unrelated register,
preset SP/X/Y/A/P, JSR the entry once, then store A/P/X/Y/SP-after and halt.

Checked per run (only these targets are claimed):
  * ok (X < $80): VDC R06 == (X:A) & $03FF and AR == $06 (ST0 selected RCR),
    C=0, N/Z from CPX, V/D/I/T from the caller, A/X/Y/MPRs preserved,
    SP balanced, work-RAM sentinel untouched.
  * reject (X >= $80): VDC R06 stays at the preloaded sentinel and AR stays at
    the unrelated register (no I/O), C=1, A/X/Y/MPRs preserved.
  * boundaries: X=$7F (last ok) / X=$80 (first reject), A=$00/$FF,
    caller SP=$04 (the contract's stack lower bound).

Exact end-state vs transient guarantee: VDC R06, AR, A/X/Y/P/SP/MPR and the RAM
sentinel are asserted exactly at the halt after the single call. Intermediate
states (AR while ST0/ST1/ST2 are issued, the 2 pushed bytes, stack contents) are
transient and are NOT observed; stack balance is the only transient property
checked. No prefix-repair case is needed because every run makes exactly one call.

Observation completeness is validated BEFORE judgment (required keys, integer
types, ranges, MPR length, full 8 KiB work-RAM length and the 64-byte window
consistency). A malformed/incomplete observation is BLOCKED, never PASS/FAIL.

The load-bearing implementation mutant changes the RCR select byte ($06 -> $05,
i.e. CR): the target-register check must reject it with exactly TARGET_MISMATCH,
not with an unrelated failure.

Executed artifact binding: every variant ROM actually handed to the probe is
hashed, recorded in the evidence, and re-read from disk to confirm the hash.

Run: python3 tests/integration/geargrafx_dev_setrcr.py --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (TOOLS_DIR). Missing tools exit 3 (BLOCKED).
"""
import argparse
import hashlib
import json
import re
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
SLOT_EX_SETRCR = 0x38
TARGET_REG = 0x06          # VDC RCR (R06)
AR_AWAY = 0x05             # AR before the call: the unrelated CR register
SENTINEL = 0x2A5C         # preloaded RCR value; stored as SENTINEL & RCR_MASK
RCR_MASK = 0x03FF         # the pinned core's RCR is 10-bit (upper latched bits unverified)
STORE = 0x2200            # A/P/X/Y/SP-after at STORE..STORE+4
RAM_SENTINEL = 0x2300
RAM_SENTINEL_LEN = 16
WRAM_BASE = 0x2000
WRAM_LEN = 0x2000
RUN_STEPS = 2048          # probe maximum
P_MASK = 0xEF             # PHP always pushes B (bit 4); bit 5 is T and is carried through

# (label, A, X, Y, caller P, caller SP)
CASES = [
    ("ok-zero", 0x00, 0x00, 0x5A, 0xCD, 0xFF),
    ("ok-max", 0xFF, 0x7F, 0xA5, 0xCD, 0xFF),
    ("ok-mid", 0x34, 0x12, 0x00, 0x42, 0xFF),
    ("ok-bit10", 0x55, 0x02, 0xFF, 0xCD, 0xFF),
    ("ok-sp-bound", 0x00, 0x00, 0x5A, 0xCD, 0x04),
    ("reject-min", 0x00, 0x80, 0x11, 0xCD, 0xFF),
    ("reject-max", 0xAB, 0xFF, 0x22, 0x42, 0xFF),
    ("reject-sp-bound", 0x5A, 0x80, 0x33, 0xCD, 0x04),
]


class ContractViolation(ValueError):
    """A valid observation that violates the DEV EX_SETRCR contract.

    reason is generated at the failing check (never passed in by the caller), so a
    mutant can be required to fail for exactly one constrained reason.
    """

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def sentinel_byte(i):
    return i ^ 0xA5


def guest(reset, entry, a, x, y, p, sp):
    """Reset-replacement code: preset MPR/SP/regs/P, JSR the entry once, record results.

    Returns (code, halt CPU address). The halt address is the BRA -2 instruction.
    """
    code = bytearray([0x78, 0xD8,                    # SEI; CLD
                      0xA9, 0xF8, 0x53, 0x02,        # LDA #$F8; TAM #$02 -> MPR1 = work RAM
                      0xA9, 0xFF, 0x53, 0x01,        # LDA #$FF; TAM #$01 -> MPR0 = $FF (VDC window)
                      0xA9, TARGET_REG, 0x8D, 0x00, 0x00,  # ST0 = $06 (RCR)
                      0xA9, SENTINEL & 0xFF, 0x8D, 0x02, 0x00,   # ST1 = sentinel low
                      0xA9, SENTINEL >> 8, 0x8D, 0x03, 0x00,     # ST2 = sentinel high
                      0xA9, AR_AWAY, 0x8D, 0x00, 0x00])          # ST0 = $05: move AR away
    code += bytes([0xA2, 0x00,                   # LDX #0 (RAM sentinel fill loop)
                   0x8A, 0x49, 0xA5,             # TXA; EOR #$A5
                   0x9D, RAM_SENTINEL & 0xFF, RAM_SENTINEL >> 8,  # STA RAM_SENTINEL,X
                   0xE8,                         # INX
                   0xE0, RAM_SENTINEL_LEN,       # CPX #len
                   0xD0, 0xF5])                  # BNE fill (-11)
    code += bytes([0xA2, sp, 0x9A,                # LDX #sp; TXS
                   0xA0, y,                      # LDY #y
                   0xA2, x,                      # LDX #x
                   0xA9, p, 0x48,                # LDA #p; PHA
                   0xA9, a, 0x28,                # LDA #a; PLP (exact caller P)
                   0x20, entry & 0xFF, entry >> 8,  # JSR entry
                   0x08,                         # PHP (flags after the call)
                   0x8D, STORE & 0xFF, STORE >> 8,             # STA STORE (A)
                   0x68, 0x8D, (STORE + 1) & 0xFF, (STORE + 1) >> 8,  # PLA; STA STORE+1 (P)
                   0x8E, (STORE + 2) & 0xFF, (STORE + 2) >> 8,        # STX STORE+2 (X)
                   0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,        # STY STORE+3 (Y)
                   0xBA, 0x8E, (STORE + 4) & 0xFF, (STORE + 4) >> 8])  # TSX; STX STORE+4 (SP after)
    halt = reset + len(code)
    if halt + 2 > 0xFFF6:
        raise ValueError("BLOCKED: guest code does not fit before the vectors")
    return bytes(code + bytes([0x80, 0xFE])), halt  # BRA -2


def expected_p(p_in, x):
    """P after the call: N/Z from CPX #$80, C = 0 (ok, CLC) / 1 (reject, SEC), V/D/I/T caller."""
    diff = (x - 0x80) & 0xFF
    nz = (0x80 if diff & 0x80 else 0) | (0x02 if diff == 0 else 0)
    carry = 0 if x < 0x80 else 1
    return (p_in & ~0x83) | nz | carry


def hex_bytes(value, label, length):
    """A hex string field of exactly `length` bytes, validated before any judgement."""
    if type(value) is not str:
        raise api.InvalidObservation(f"{label} must be a hex string, got {value!r}")
    if len(value) != 2 * length:
        raise api.InvalidObservation(f"{label} must be {2 * length} hex chars ({length} bytes), got {len(value)}")
    if any(char not in "0123456789abcdefABCDEF" for char in value):
        raise api.InvalidObservation(f"{label} contains a non-hex character")
    decoded = bytes.fromhex(value)
    if len(decoded) != length:
        raise api.InvalidObservation(f"{label} decoded to {len(decoded)} bytes, want {length}")
    return decoded


def validate_observation(rows, halt):
    """Validate the probe observation completely (keys, types, ranges, lengths) before judging.

    Raises api.InvalidObservation for anything malformed/missing (judged BLOCKED).
    Returns (cold, wram).
    """
    if type(rows) is not list or [r.get("phase") if type(r) is dict else None for r in rows] != \
            ["loaded", "cold", "nonreturning", "warm"]:
        raise api.InvalidObservation("missing real-core observations (want loaded/cold/nonreturning/warm)")
    cold = rows[1]
    required = ("phase", "pc", "a", "x", "y", "p", "sp", "mpr", "vdc_ar", "vdc_r6",
                "work_ram_hex", "work_ram_0200_hex")
    missing = [key for key in required if key not in cold]
    if missing:
        raise api.InvalidObservation(f"observation missing required keys: {missing}")
    if cold["phase"] != "cold":
        raise api.InvalidObservation(f"second observation is {cold['phase']!r}, want 'cold'")
    api.require_word(cold["pc"], "pc")
    for key in ("a", "x", "y", "p", "sp"):
        api.require_byte(cold[key], key)
    api.require_mpr_bytes(cold["mpr"], "cold")
    api.require_int(cold["vdc_ar"], "vdc_ar", 0, 0x1F)
    api.require_int(cold["vdc_r6"], "vdc_r6", 0, RCR_MASK)
    if type(halt) is not int or not 0 <= halt <= 0xFFFF:
        raise api.InvalidObservation(f"halt address is not a word: {halt!r}")
    wram = hex_bytes(cold["work_ram_hex"], "work_ram_hex", WRAM_LEN)
    window = hex_bytes(cold["work_ram_0200_hex"], "work_ram_0200_hex", 64)
    if window != wram[0x200:0x240]:
        raise api.InvalidObservation("work_ram_0200_hex disagrees with the full work-RAM dump at $2200")
    return cold, wram


def judge(label, cold, wram, halt, a, x, y, p_in, sp):
    """Check one validated observation against the DEV EX_SETRCR contract.

    Check order is fixed (halt, stack, MPR, A/X/Y, P, target RCR, AR, RAM) so a
    mutant's rejection reason is deterministic and constrained.
    """
    if cold["pc"] != halt:
        raise ContractViolation("HALT_MISMATCH",
                                f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    stored = wram[STORE - WRAM_BASE:STORE - WRAM_BASE + 5]
    if cold["sp"] != sp or stored[4] != sp:
        raise ContractViolation("STACK_MISMATCH",
                                f"{label}: stack not balanced (SP after ${stored[4]:02X}, halt ${cold['sp']:02X}, "
                                f"want ${sp:02X})")
    if cold["mpr"][0] != 0xFF or cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ContractViolation("MPR_MISMATCH",
                                f"{label}: MPR changed (mpr={cold['mpr']}, want MPR0=$FF MPR1=$F8 MPR7=$00)")
    if (stored[0], stored[2], stored[3]) != (a, x, y):
        raise ContractViolation("REGISTER_MISMATCH",
                                f"{label}: A/X/Y observed "
                                f"{(stored[0], stored[2], stored[3])}, want {(a, x, y)}")
    want_p = expected_p(p_in, x) & P_MASK
    if (stored[1] & P_MASK) != want_p:
        raise ContractViolation("FLAGS_MISMATCH",
                                f"{label}: P=${stored[1]:02X}, want ${want_p:02X} "
                                f"(N/Z from CPX, C result, V/D/I/T caller)")
    if x < 0x80:
        want_rcr = ((x << 8) | a) & RCR_MASK
        want_ar = TARGET_REG
    else:
        want_rcr = SENTINEL & RCR_MASK
        want_ar = AR_AWAY
    if cold["vdc_r6"] != want_rcr:
        raise ContractViolation("TARGET_MISMATCH",
                                f"{label}: VDC R06={cold['vdc_r6']:#06x}, want {want_rcr:#06x}")
    if cold["vdc_ar"] != want_ar:
        raise ContractViolation("AR_MISMATCH",
                                f"{label}: VDC AR={cold['vdc_ar']}, want {want_ar}")
    sentinel = wram[RAM_SENTINEL - WRAM_BASE:RAM_SENTINEL - WRAM_BASE + RAM_SENTINEL_LEN]
    want_sentinel = bytes(sentinel_byte(i) for i in range(RAM_SENTINEL_LEN))
    if sentinel != want_sentinel:
        raise ContractViolation("RAM_CHANGED",
                                f"{label}: work RAM ${RAM_SENTINEL:04X} changed "
                                f"({sentinel.hex()}, want {want_sentinel.hex()})")
    return {"rcr": cold["vdc_r6"], "ar": cold["vdc_ar"], "p": stored[1], "sp": cold["sp"],
            "mpr": cold["mpr"], "a": stored[0], "x": stored[2], "y": stored[3]}


def execute(probe, rom_bytes, folder, cue, label):
    """Write one artifact, bind its SHA, run it, and return (sha, rows)."""
    rom = folder / f"{label}.pce"
    rom.write_bytes(rom_bytes)
    sha = hashlib.sha256(rom_bytes).hexdigest()
    if hashlib.sha256(rom.read_bytes()).hexdigest() != sha:
        raise ValueError(f"{label}: executed artifact does not match its recorded SHA")
    rows = dev.run_probe(probe, rom.resolve(), cue, count=RUN_STEPS)
    return sha, rows


def one_case(probe, base, folder, cue, reset, entry, label, a, x, y, p_in, sp):
    code, halt = guest(reset, entry, a, x, y, p_in, sp)
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    sha, rows = execute(probe, bytes(variant), folder, cue, label)
    cold, wram = validate_observation(rows, halt)
    summary = judge(label, cold, wram, halt, a, x, y, p_in, sp)
    return {"case": label, "input": {"a": a, "x": x, "y": y, "p": p_in, "sp": sp},
            "rom_sha256": sha, **summary}


def body_window(data, slot, rom_dir):
    """File-offset window of exactly the api_slot_XX body from the link symbols."""
    start = data[3 * slot + 1] | data[3 * slot + 2] << 8
    symbols = {}
    for address, name in re.findall(r'^al ([0-9A-Fa-f]{6}) \.(api_slot_[0-9A-Fa-f]{2})$',
                                    (rom_dir / "dev.lbl").read_text(encoding="utf-8"), re.M):
        symbols[name] = int(address, 16)
    if symbols.get(f"api_slot_{slot:02X}") != start:
        raise ValueError(f"link symbols disagree with the slot ${slot:02X} table entry")
    ends = sorted(addr for addr in symbols.values() if addr > start)
    if not ends:
        raise ValueError(f"no link symbol above the slot ${slot:02X} body")
    return start - 0xE000, ends[0] - 0xE000


def expect_rejected(fn, expected_reason):
    """The mutant must be rejected by the judge for exactly expected_reason."""
    try:
        fn()
    except ContractViolation as error:
        if error.reason != expected_reason:
            raise ValueError(f"mutant rejected for the wrong reason: got {error.reason!r}, "
                             f"want {expected_reason!r} ({error})") from error
        return {"reason": error.reason, "detail": str(error)}
    raise ValueError("mutant unexpectedly passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = dev.entry_address(SLOT_EX_SETRCR)
    table = 3 * SLOT_EX_SETRCR
    body = data[table + 1] | data[table + 2] << 8
    if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
        raise ValueError(f"slot ${SLOT_EX_SETRCR:02X} table entry is not a JMP into the DEV ROM body")
    probe = api.compile_probe(args.rom.parent)
    from environment import DEPENDENCIES  # noqa: E402
    evidence = {
        "scope": "DEV ROM real-core run of project-own EX_SETRCR, NOT System Card ABI compatibility",
        "api": {"name": "EX_SETRCR", "slot": f"${SLOT_EX_SETRCR:02X}", "entry": f"${entry:04X}",
                "body": f"${body:04X}"},
        "classification": "FUNCTIONAL (real-core) with PRESERVATION assertions; not ABI",
        "contract_basis": ["src/overrides/slot_38.s", "docs/66-ex-setrcr-contract.md",
                           "spec/dev_implementations.json id 56"],
        "rom_sha256": hashlib.sha256(data).hexdigest(),
        "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
        "guarantees": {
            "exact_end_state": ["VDC R06 (RCR)", "VDC AR", "A", "X", "Y", "P (masked)",
                                "SP after call", "MPR0/MPR1/MPR7", "work-RAM sentinel"],
            "transient_not_observed": ["AR while ST0/ST1/ST2 are issued", "pushed P/A bytes",
                                       "stack contents below SP", "instruction-level VDC write order"],
            "note": "one call per run, so there is no repaired intermediate state to prefix-check; "
                    "stack balance is the only transient property asserted",
        },
        "claimed_targets": ["VDC R06 (RCR)", "VDC AR"],
        "not_claimed": ["any other VDC register", "VRAM or the VDC data port", "raster timing/IRQ",
                        "reference System Card ABI", "latched RCR bits >= 10"],
        "unverified": [
            "reference System Card EX_SETRCR ABI (UNVERIFIED/HYPOTHESIS)",
            "how the core interprets latched RCR bits >= 10 (out of contract)",
            "NMI (assumed not to occur; PCE has no NMI source in use)",
            "intermediate/transient VDC and stack states",
            "all VDC registers other than R06 and AR, and the VDC data port/VRAM",
            "caller SP < $04 (out of contract: stack-page wraparound)",
        ],
        "cases": [], "negative_cases": [],
    }
    with tempfile.TemporaryDirectory(prefix="pce-dev-setrcr-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for label, a, x, y, p_in, sp in CASES:
            evidence["cases"].append(one_case(probe, data, folder, cue, reset, entry,
                                             f"setrcr-{label}", a, x, y, p_in, sp))
        # Load-bearing mutant: RCR select byte $06 -> $05 (CR). The target check must
        # reject it with exactly TARGET_MISMATCH (R06 keeps the sentinel).
        window = body_window(data, SLOT_EX_SETRCR, args.rom.parent)
        anchor = bytes([0xA9, TARGET_REG, 0x8D, 0x00, 0x00])
        at = data.find(anchor, *window)
        if at < 0 or data.find(anchor, at + 1, window[1]) >= 0:
            raise ValueError("mutant rcr_select_to_cr: anchor not unique in the slot $38 body")
        mutant = bytearray(data)
        mutant[at + 1] = 0x05
        if bytes(mutant[at:at + len(anchor)]) != bytes([0xA9, 0x05, 0x8D, 0x00, 0x00]):
            raise ValueError("mutant rcr_select_to_cr: unexpected patch result")
        code, halt = guest(reset, entry, 0x34, 0x12, 0xA5, 0xCD, 0xFF)
        variant = bytearray(mutant)
        variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
        sha, rows = execute(probe, bytes(variant), folder, cue, "mut-rcr-select-to-cr")
        cold, wram = validate_observation(rows, halt)

        def run_mutant():
            judge("mut-rcr-select-to-cr", cold, wram, halt, 0x34, 0x12, 0xA5, 0xCD, 0xFF)

        rejected = expect_rejected(run_mutant, "TARGET_MISMATCH")
        evidence["negative_cases"].append({
            "case": "rcr_select_to_cr", "mutation": "ST0 select $06 (RCR) -> $05 (CR)",
            "expected_reason": "TARGET_MISMATCH", "rom_sha256": sha, **rejected})
    (args.rom.parent / "geargrafx-dev-setrcr-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"PASS real Geargrafx DEV ROM EX_SETRCR $38: {len(evidence['cases'])} cases "
          f"(ok X<${0x80:02X} and reject X>=${0x80:02X}, X=$7F/$80 boundaries, A=$00/$FF, SP=$04), "
          f"VDC R06/AR + A/X/Y/P/SP/MPR + RAM sentinel observed; "
          f"{len(evidence['negative_cases'])} implementation mutant rejected with a constrained reason")


if __name__ == "__main__":
    try:
        main()
    except api.InvalidObservation as error:
        print(f"DEV EX_SETRCR integration BLOCKED: invalid observation: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT) from error
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_SETRCR integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
