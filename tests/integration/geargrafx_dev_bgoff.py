"""Real Geargrafx run of the DEV EX_BGOFF entry (slot $2F, candidate $E08D, Issue #57).

Each run presets VDC CR to a case pattern, calls the slot once and checks the
project-own contract (src/overrides/slot_2F.s): CR low loses bit 7 (BB), every
other CR bit is unchanged (checked against the probe's independent vdc_cr
observation of GetState()->R[5], NOT only the guest port readback), A/X/Y/P
preserved (C=0 on ok, C=1 on uninitialized-shadow reject), VDC AR left at 5
(CR select), stack balanced (SP=$FF and the $07/$05 boundaries), MPR0/MPR1/MPR7
intact and the RAM sentinel untouched.
NOT the reference System Card EX_BGOFF. ABI stays UNVERIFIED.

Mutants that must each be rejected on the real core: BB not cleared
(AND #$7F -> AND #$FF), spurious SB clear (AND #$7F -> AND #$3F), BB set instead
(AND #$7F -> ORA #$80), other bits destroyed (AND #$7F -> AND #$00), CR high
byte rewritten (STA $0002 -> STA $0003), stack smash (STA $2502 -> STA $2100:
out-of-contract stack-page write caught by the narrowed RAM diff),
shadow-not-published (STA $2502 -> NOP NOP NOP: CR still loses BB but the owned
shadow image is lost), and reject-bypass (CMP #$A5 -> CMP #$00: the unseeded
reject path takes the ok path and must be caught by the CR/shadow/RAM
invariance checks).

All mutant anchors must be UNIQUE inside the linked slot body (bounded by the
slot's own ld65 module size from dev.map), so a search can never match a
sibling slot's identical instruction sequence.

Completeness before judgment: geargrafx_dev_cr.check validates the observation
shape/fields/ranges/RAM first (InvalidObservation) and only then the contract
(ContractViolation); this harness never reports a contract rejection for a
malformed or missing observation.

Run:
  TOOLS_DIR=... python3 tests/integration/geargrafx_dev_bgoff.py \
    --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3 (BLOCKED).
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
import geargrafx_dev_cr as cr  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x2F
SET_MASK = 0x00
CLEAR_MASK = 0x80
MUTANTS = [
    ("bb_not_cleared", bytes([0x29, 0x7F]), bytes([0x29, 0xFF])),   # AND #$7F -> AND #$FF
    ("sb_cleared", bytes([0x29, 0x7F]), bytes([0x29, 0x3F])),      # AND #$7F -> AND #$3F (over-clear)
    ("bb_set", bytes([0x29, 0x7F]), bytes([0x09, 0x80])),          # AND #$7F -> ORA #$80
    ("other_bits", bytes([0x29, 0x7F]), bytes([0x29, 0x00])),      # AND #$7F -> AND #$00
    ("high_rewritten", bytes([0x8D, 0x02, 0x00]), bytes([0x8D, 0x03, 0x00])),  # STA $0002 -> STA $0003
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21])),      # shadow publish -> $2100
    ("shadow_not_published", bytes([0x8D, 0x02, 0x25]), bytes([0xEA, 0xEA, 0xEA])),  # drop mirror write
]
MUTANT_CASE = (("bb-sb-kept", 0xF0, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
# Reject-path mutant: run against the unseeded case; the weakened magic check
# sends the uninitialized shadow down the ok path and the strengthened reject
# checks (CR/shadow/full-RAM invariance) must catch it.
REJECT_MUTANTS = [
    ("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00])),
]
REJECT_MUTANT_CASE = (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
CASES = [(("bb-clear", 0x80, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("sb-kept", 0x40, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("lo-clear", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("ex-kept", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
         (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
         # Documented stack floor: caller SP >= $05. Both paths at the floor.
         (("sp05", 0xB0, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), True),
         (("sp05-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), False)]

# Contract-mismatch messages that count as a mutant DETECTION. Anything else
# (construction error, probe crash, malformed observation) is not a detection.
DETECTION_KEYS = ("A/P/X/Y observed", "stack not balanced", "RAM sentinel",
                  "did not reach its halt loop", "MPR changed", "MPR0 not restored",
                  "CR $", "VDC CR", "VDC AR", "shadow ", "out-of-contract RAM write",
                  "reject path changed", "reserved shadow")


def slot_body_size(map_text, slot):
    """OVERRIDES byte size contributed by slot_<slot>.o (ld65 Modules list)."""
    module = f"slot_{slot:02X}.o:"
    in_module = False
    total = 0
    for line in map_text.splitlines():
        if not line[:1].isspace():
            in_module = line.strip() == module
            continue
        if in_module and line.split()[0] == "OVERRIDES":
            match = re.search(r"Size=([0-9A-Fa-f]+)", line)
            if match:
                total += int(match.group(1), 16)
    if not total:
        raise ValueError(f"BLOCKED: dev.map has no OVERRIDES size for {module}")
    return total


def patch_anchor(rom_bytes, code_at, size, name, find, replace):
    """Return (mutant_bytes, anchor_offset); the anchor must be unique in the body."""
    window = rom_bytes[code_at:code_at + size]
    hits = [m.start() for m in re.finditer(re.escape(find), window)]
    if not hits:
        raise ValueError(f"mutant {name}: pattern {find.hex()} not found in slot ${SLOT:02X} body")
    if len(hits) > 1:
        raise ValueError(f"mutant {name}: pattern {find.hex()} is not unique in slot ${SLOT:02X} body "
                         f"({len(hits)} hits)")
    at = code_at + hits[0]
    mutant = bytearray(rom_bytes)
    mutant[at:at + len(replace)] = replace
    if bytes(mutant) == bytes(rom_bytes):
        raise ValueError(f"mutant {name}: replacement produced an unchanged ROM")
    return bytes(mutant), at


def run(probe, rom_bytes, folder, cue, reset, entry, label, pattern, regs, seed_shadow=True):
    """One real-core run for a (CR pattern, register preset) pair."""
    cr_low, cr_high = pattern
    a, x, y, p, sp = regs
    code, halt = cr.guest(reset, entry, cr_low, cr_high, a, x, y, p, sp, seed_shadow=seed_shadow)
    variant = bytearray(rom_bytes)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue, count=cr.RUN_STEPS)
    return cr.check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, SET_MASK, CLEAR_MASK,
                    seed_shadow=seed_shadow)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = dev.entry_address(SLOT)
    table = 3 * SLOT
    body = data[table + 1] | data[table + 2] << 8
    if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
        raise ValueError(f"slot ${SLOT:02X} table entry is not a JMP into the DEV ROM body")
    code_at = body - 0xE000  # CPU $E000 is file offset 0 of bank 0
    size = slot_body_size((args.rom.parent / "dev.map").read_text(), SLOT)
    if code_at + size > 0x800:
        raise ValueError(f"BLOCKED: slot ${SLOT:02X} body ${body:04X}+{size} crosses the $E800 overlay")
    probe = api.compile_probe(args.rom.parent)
    from environment import DEPENDENCIES  # noqa: E402
    evidence = {"scope": "DEV ROM real-core run of project-own EX_BGOFF, NOT System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                "body": {"cpu_start": f"${body:04X}", "cpu_end": f"${body + size:04X}",
                         "file_start": hex(code_at), "file_end": hex(code_at + size),
                         "size": size},
                "runs": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-bgoff-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        failures = []
        for (name, cr_low, cr_high), regs, seeded in CASES:
            try:
                evidence["runs"].append(run(probe, data, folder, cue, reset, entry,
                                            f"bgoff-{name}", (cr_low, cr_high), regs,
                                            seed_shadow=seeded))
            except ValueError as error:
                # RED record, not a crash: keep going so mutants are still exercised.
                print(f"RED-RECORD {name}: {error}", flush=True)
                failures.append({"case": name, "error": str(error)})
        evidence["positive_failures"] = failures
        (mname, mlo, mhi), mregs = MUTANT_CASE
        (rname, rlo, rhi), rregs = REJECT_MUTANT_CASE
        mutant_groups = [(MUTANTS, (mlo, mhi), mregs, True),
                         (REJECT_MUTANTS, (rlo, rhi), rregs, False)]
        total_mutants = len(MUTANTS) + len(REJECT_MUTANTS)
        for group, pattern, regs, seeded in mutant_groups:
            for name, find, replace in group:
                mutant, at = patch_anchor(data, code_at, size, name, find, replace)
                try:
                    run(probe, mutant, folder, cue, reset, entry, f"mut-{name}",
                        pattern, regs, seed_shadow=seeded)
                except cr.ContractViolation as error:
                    if not any(key in str(error) for key in DETECTION_KEYS):
                        raise
                    print(f"MUTANT-REJECTED {name}: {error}", flush=True)
                    evidence["negative_cases"].append(
                        {"case": name, "rejected_by": str(error),
                         "anchor_offset": hex(at),
                         "mutant_rom_sha256": hashlib.sha256(mutant).hexdigest()})
                except ValueError as error:
                    raise ValueError(f"mutant {name}: infrastructure/observation failure, "
                                     f"not a contract rejection: {error}") from error
                else:
                    raise ValueError(f"mutant {name} passed all checks (not detected)")
    (args.rom.parent / "geargrafx-dev-bgoff-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if failures:
        print(f"RED real Geargrafx DEV ROM: EX_BGOFF slot ${SLOT:02X}: {len(failures)}/{len(CASES)} positive cases "
              f"failed the contract; {len(evidence['negative_cases'])}/{total_mutants} mutants rejected")
        raise SystemExit(1)
    print(f"PASS real Geargrafx DEV ROM: EX_BGOFF slot ${SLOT:02X}: {len(CASES)} runs clear BB, keep other CR bits, "
          f"preserve A/X/Y/P, balance SP=$FF/$07/$05, keep MPRs and the sentinel; "
          f"{len(evidence['negative_cases'])}/{total_mutants} mutants rejected; "
          f"rom_sha256={evidence['rom_sha256']}")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_BGOFF integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
