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
reject path takes the ok path, observable as the wrong A/P/X/Y result).
Each mutant must be rejected by its OWN expected reason (MUTANT_REASONS); an
unrelated halt/SP/MPR failure is not a detection.

All mutant anchors must be UNIQUE inside the linked slot body (bounded by the
slot's own ld65 module size from dev.map), so a search can never match a
sibling slot's identical instruction sequence.

Completeness before judgment: this harness requires every cold/loaded
work-RAM dump to be exactly 8192 bytes of hex (rejecting 8191/8193/invalid
hex/bool/null), then geargrafx_dev_cr.check validates the observation
shape/fields/ranges/RAM (InvalidObservation) and only then the contract
(ContractViolation); it never reports a contract rejection for a malformed or
missing observation.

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
    # STA $2502 (shadow publish) -> STA $2100. The image never reaches the
    # shadow while an out-of-contract stack-page byte is written; the narrowed
    # loaded/cold RAM diff (only STORE/shadow/sentinel/used stack slots owned)
    # must reject it.
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21])),
    # STA $2502 (shadow publish) -> NOP NOP NOP: VDC CR still loses BB but the
    # owned shadow image is stale, caught by the shadow invariance check.
    ("shadow_not_published", bytes([0x8D, 0x02, 0x25]), bytes([0xEA, 0xEA, 0xEA])),
]
MUTANT_CASE = (("ex-kept", 0xF0, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
# Reject-path mutant: run against the unseeded (uninit) case and it must be
# rejected. reject_bypass weakens the magic check (CMP #$A5 -> CMP #$00) so the
# uninitialized shadow takes the ok path and writes VDC CR; the strengthened
# reject checks (CR invariance, shadow invariance, full-RAM diff) must catch it.
REJECT_MUTANTS = [
    ("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00])),
]
REJECT_MUTANT_CASE = (("uninit", 0x80, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
CASES = [(("bb-set", 0x80, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("sb-kept", 0xC0, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("lo-clear", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("ex-kept", 0xB0, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("uninit", 0x80, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
         (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
         # Formal contract floor: 5 transient pushes (JSR 2 + PHP + PHA + MPR0)
         # land exactly on S=0 without wrapping the stack page. The reject path
         # pushes one byte fewer, so SP=$05 is the floor on both paths.
         (("sp05", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x05), True),
         (("sp05-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), False)]

# Per-mutant ContractViolation reasons that count as a DETECTION. A shared
# "any contract error" set would let an unrelated halt/SP/MPR failure excuse a
# mutant, so every mutant names only the check its mutation is meant to trip.
MUTANT_REASONS = {
    "bb_not_cleared": ("VDC CR",),
    "sb_cleared": ("VDC CR",),
    "bb_set": ("VDC CR",),
    "other_bits": ("VDC CR",),
    "high_rewritten": ("VDC CR",),
    "stack_smash": ("out-of-contract RAM write",),
    "shadow_not_published": ("shadow ",),
    "reject_bypass": ("A/P/X/Y observed",),
}
# A well-formed observation can still fail for a reason unrelated to the
# mutation (the guest never reached its halt loop, the stack did not balance,
# an MPR was clobbered). Those never count as detection of a specific mutant.
UNRELATED_REASONS = ("did not reach its halt loop", "stack not balanced",
                     "MPR changed", "MPR0 not restored")
# The probe dumps the whole 8 KiB work-RAM page (Issue #242), so cold/loaded
# observations must carry exactly this many bytes before any contract check.
FULL_WRAM_BYTES = 0x2000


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


def require_full_wram(label, rows):
    """Validate full-length work-RAM dumps before any contract judgment.

    The probe dumps CPU $2000-$3FFF (8 KiB, Issue #242), so a cold/loaded row
    must carry exactly 8192 bytes of hex. A shorter dump used to pass
    (``>= 0x2000``) and a longer one was silently truncated by index math;
    both, plus non-hex/bool/null values, are malformed observations
    (InvalidObservation), never a contract verdict.
    """
    if not isinstance(rows, (list, tuple)):
        raise cr.InvalidObservation(f"{label}: probe observation rows must be a list/tuple")
    for row in rows:
        if not isinstance(row, dict):
            raise cr.InvalidObservation(f"{label}: probe observation row is not an object")
        phase = row.get("phase")
        if phase not in ("cold", "loaded"):
            continue
        raw = row.get("work_ram_hex")
        if isinstance(raw, bool) or not isinstance(raw, str):
            raise cr.InvalidObservation(
                f"{label}: {phase} work_ram_hex must be a hex string, got {type(raw).__name__}")
        try:
            wram = bytes.fromhex(raw)
        except ValueError as error:
            raise cr.InvalidObservation(f"{label}: {phase} work_ram_hex is not valid hex") from error
        if len(wram) != FULL_WRAM_BYTES:
            raise cr.InvalidObservation(
                f"{label}: {phase} work_ram_hex has {len(wram)} bytes, want {FULL_WRAM_BYTES}")


def judge_mutant_rejection(name, message):
    """Return the mutation-specific reason matched in a ContractViolation message.

    Raises ValueError when the rejection is unrelated (halt/SP/MPR) or does not
    match the reason this mutant exists to prove.
    """
    expected = MUTANT_REASONS[name]
    unrelated = [key for key in UNRELATED_REASONS if key in message]
    if unrelated:
        raise ValueError(f"mutant {name}: rejected for an unrelated reason {unrelated}: {message}")
    matched = [key for key in expected if key in message]
    if not matched:
        raise ValueError(f"mutant {name}: rejected without its expected reason {expected}: {message}")
    return matched[0]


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
    require_full_wram(label, rows)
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
                # Print the full mismatch: the summary alone cannot diagnose a RED run.
                print(f"RED-RECORD {name}: {error}", flush=True)
                failures.append({"case": name, "error": str(error)})
        evidence["positive_failures"] = failures
        (_, mlo, mhi), mregs = MUTANT_CASE
        (_, rlo, rhi), rregs = REJECT_MUTANT_CASE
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
                    judge_mutant_rejection(name, str(error))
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
