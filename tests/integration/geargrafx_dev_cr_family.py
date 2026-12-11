"""Real Geargrafx run of the DEV $30/$31/$33 display-control family (Issues #58/#59/#61).

Each run presets VDC CR to a case pattern, calls one slot once and checks the
project-own contract (src/overrides/slot_33.s shared body, entered through the
6-byte selector heads src/overrides/slot_30.s / slot_31.s):
  $30 EX_SPRON  : SB set   (set_mask $40, clear_mask $00)
  $31 EX_SPROFF : SB clear (set_mask $00, clear_mask $40)
  $33 EX_DSPOFF : BB+SB clear (set_mask $00, clear_mask $C0)
Every other CR bit is unchanged (checked against the probe's independent vdc_cr
observation of GetState()->R[5], NOT only the guest port readback), A/X/Y/P
preserved (C=0 on ok, C=1 on reject), VDC AR left at 5, stack balanced, MPR0/
MPR1/MPR7 intact and the RAM sentinel untouched. The family head saves X with
PHX, so the caller-stack depth is one byte greater than the single-body
$2E/$2F/$32 pattern (caller SP >= $06; sp06/sp07 cases below).
NOT the reference System Card ABI. ABI stays UNVERIFIED.

Mutants that must each be rejected on the real core (anchored in the shared
body): $30 SB not set, $31 SB not cleared, $33 SB not cleared, CR high byte
rewritten, stack smash (shadow publish -> $2100), shadow-not-published, and
reject-bypass (CMP #$A5 -> CMP #$00).
Run: python3 tests/integration/geargrafx_dev_cr_family.py --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (TOOLS_DIR). Missing tools exit 3 (BLOCKED).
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
import geargrafx_dev_cr as cr  # noqa: E402

BLOCKED_EXIT = 3
# slot, set_mask, clear_mask, name
SLOTS = [(0x30, 0x40, 0x00, "EX_SPRON"),
         (0x31, 0x00, 0x40, "EX_SPROFF"),
         (0x33, 0x00, 0xC0, "EX_DSPOFF")]
FAMILY_SHARED_SLOT = 0x33
EXTRA_PUSHES = 1  # PHX in the shared body (caller X is saved and restored)

CASES = [(("lo-clear", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("sb-kept", 0x40, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("bb-kept", 0x80, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("ex-kept", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
         (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
         # Documented stack floor for this family: caller SP >= $06 (PHX head).
         (("sp06", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0x06), True),
         (("sp06-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x06), False)]

TABLE_ANCHOR = bytes([0xFF, 0xBF, 0x3F, 0x40, 0x00, 0x00])  # and_table; or_table
# (name, find, replace, slot under test, CR pattern, regs, seeded)
MUTANTS = [
    ("spron_not_set", TABLE_ANCHOR, bytes([0xFF, 0xBF, 0x3F, 0x00, 0x00, 0x00]),
     0x30, (0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    ("sproff_not_cleared", TABLE_ANCHOR, bytes([0xFF, 0xFF, 0x3F, 0x40, 0x00, 0x00]),
     0x31, (0x40, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    ("dspoff_sb_kept", TABLE_ANCHOR, bytes([0xFF, 0xBF, 0x7F, 0x40, 0x00, 0x00]),
     0x33, (0xC0, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    ("high_rewritten", bytes([0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00]),
     bytes([0x8D, 0x02, 0x25, 0x8D, 0x03, 0x00]),
     0x33, (0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21]),
     0x33, (0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    # Pattern $C0/$A5 makes the mask change the CR-low value ($C0 -> $00), so a
    # dropped shadow publish leaves the seeded image behind and is caught.
    ("shadow_not_published", bytes([0x8D, 0x02, 0x25]), bytes([0xEA, 0xEA, 0xEA]),
     0x33, (0xC0, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
    ("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00]),
     0x33, (0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
]
REJECTION_KEYS = ("A/P/X/Y observed", "stack not balanced", "RAM sentinel",
                  "did not reach its halt loop", "MPR changed", "MPR0 not restored",
                  "CR $", "VDC CR", "VDC AR", "shadow ", "out-of-contract RAM write",
                  "reject path changed", "reserved shadow")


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
    set_mask = next(m for s, m, _c, _n in SLOTS if s == SLOT_BY_ENTRY[entry])
    clear_mask = next(c for s, _m, c, _n in SLOTS if s == SLOT_BY_ENTRY[entry])
    return cr.check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, set_mask, clear_mask,
                    seed_shadow=seed_shadow, extra_pushes=EXTRA_PUSHES)


SLOT_BY_ENTRY = {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entries = {}
    bodies = {}
    for slot, _set, _clear, _name in SLOTS:
        entry = dev.entry_address(slot)
        entries[slot] = entry
        SLOT_BY_ENTRY[entry] = slot
        table = 3 * slot
        body = data[table + 1] | data[table + 2] << 8
        if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
            raise ValueError(f"slot ${slot:02X} table entry is not a JMP into the DEV ROM body")
        bodies[slot] = body
    probe = api.compile_probe(args.rom.parent)
    from environment import DEPENDENCIES  # noqa: E402
    evidence = {"scope": "DEV ROM real-core run of the project-own $30/$31/$33 display family, NOT System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                "slots": [n for _s, _m, _c, n in SLOTS],
                "runs": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-crfamily-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        failures = []
        for slot, _set, _clear, name in SLOTS:
            entry = entries[slot]
            for (case, cr_low, cr_high), regs, seeded in CASES:
                label = f"{name}-{case}"
                try:
                    evidence["runs"].append(run(probe, data, folder, cue, reset, entry,
                                                label, (cr_low, cr_high), regs,
                                                seed_shadow=seeded))
                except ValueError as error:
                    print(f"RED-RECORD {label}: {error}", flush=True)
                    failures.append({"case": label, "error": str(error)})
        evidence["positive_failures"] = failures
        # The shared body belongs to slot $33; its entry anchors the mutant search.
        code_at = bodies[FAMILY_SHARED_SLOT] - 0xE000
        for name, find, replace, slot, pattern, regs, seeded in MUTANTS:
            at = data.find(find, code_at, code_at + 0x80)
            if at < 0:
                raise ValueError(f"mutant {name}: pattern {find.hex()} not found in the shared family body")
            mutant = bytearray(data)
            mutant[at:at + len(replace)] = replace
            try:
                run(probe, bytes(mutant), folder, cue, reset, entries[slot], f"mut-{name}",
                    pattern, regs, seed_shadow=seeded)
            except ValueError as error:
                if not any(key in str(error) for key in REJECTION_KEYS):
                    raise  # only a contract mismatch counts as a rejection (a crash is not a detection)
                print(f"MUTANT-REJECTED {name}: {error}", flush=True)
                evidence["negative_cases"].append({"case": name, "rejected_by": str(error)})
            else:
                raise ValueError(f"mutant {name} passed all checks (not detected)")
    (args.rom.parent / "geargrafx-dev-cr-family-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if failures:
        print(f"RED real Geargrafx DEV ROM: $30/$31/$33 family: {len(failures)} positive cases failed; "
              f"{len(evidence['negative_cases'])}/{len(MUTANTS)} mutants rejected")
        raise SystemExit(1)
    print(f"PASS real Geargrafx DEV ROM: $30/$31/$33 family: {len(evidence['runs'])} runs apply their mask, keep "
          f"other CR bits, preserve A/X/Y/P, balance SP=$FF/$07/$06, keep MPRs and the sentinel; "
          f"{len(evidence['negative_cases'])}/{len(MUTANTS)} mutants rejected")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV $30/$31/$33 family integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
