"""Real Geargrafx runs of the DEV EX_SPRON ($30) and EX_SPROFF ($31) entries.

Each run presets VDC CR to a case pattern, seeds (or does not seed) the $2502
CR-low shadow, calls the slot once and checks the project-own contract
(src/overrides/slot_30.s, src/overrides/slot_31.s): $30 sets SB (R05 bit 6,
mask $40) and $31 clears it, every other CR bit is unchanged (checked against
the probe's independent vdc_cr observation, NOT only the guest port readback),
A/X/Y/P preserved (C=0 on ok), VDC AR left at 5 (CR select), stack balanced,
MPR0/MPR1/MPR7 intact and RAM sentinel untouched. NOT the reference System Card
ABI. ABI stays UNVERIFIED.

Mutants that must each be rejected on the real core:
  $30: SB not set, BB set instead, other bits destroyed, CR high rewritten,
       stack smash, reject bypass.
  $31: SB not cleared, BB cleared too, other bits destroyed, CR high
       rewritten, stack smash, reject bypass.

Run:
  TOOLS_DIR=... python3 tests/integration/geargrafx_dev_spr.py \
    --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3 (BLOCKED).
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geargrafx_dev_dspon as family  # noqa: E402

BLOCKED_EXIT = 3
SB = 0x40
REGS = (0x12, 0x34, 0x56, 0x34, 0xFF)

_SPRON_CASES = [
    (("lo-clear", 0x00, 0x00), REGS, True),
    (("sb-kept", 0x40, 0xA5), REGS, True),
    (("bb-kept", 0x80, 0xA5), REGS, True),
    (("ex-kept", 0x30, 0x00), REGS, True),
    (("uninit", 0x00, 0x00), REGS, False),
    (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
    (("sp05", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), True),
    (("sp05-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), False),
]
_SPRON_MUTANTS = [
    ("sb_not_set", bytes([0x09, SB]), bytes([0x09, 0x00])),
    ("bb_set_instead", bytes([0x09, SB]), bytes([0x09, 0x80])),
    ("other_bits", bytes([0x09, SB]), bytes([0x09, 0xFF])),
]
_SPRON_MUTANT_CASE = (("ex-kept", 0x30, 0x00), REGS, True)

_SPROFF_CASES = [
    (("sb-set", 0x40, 0xA5), REGS, True),
    (("bb-kept", 0x80, 0xA5), REGS, True),
    (("both-set", 0xC0, 0xA5), REGS, True),
    (("ex-kept", 0x30, 0x00), REGS, True),
    (("uninit", 0x00, 0x00), REGS, False),
    (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
    (("sp05", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), True),
    (("sp05-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), False),
]
_SPROFF_MUTANTS = [
    ("sb_not_cleared", bytes([0x29, 0xBF]), bytes([0x29, 0xFF])),
    ("bb_cleared_too", bytes([0x29, 0xBF]), bytes([0x29, 0x7F])),
    ("other_bits", bytes([0x29, 0xBF]), bytes([0x29, 0x00])),
]
_SPROFF_MUTANT_CASE = (("both-set", 0xC0, 0xA5), REGS, True)

_SHARED_MUTANTS = [
    ("high_rewritten", bytes([0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00]),
     bytes([0x8D, 0x02, 0x25, 0x8D, 0x03, 0x00])),
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21])),
]
_REJECT_MUTANTS = [("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00]))]
_REJECT_MUTANT_CASE = (("uninit", 0x00, 0x00), REGS, False)


def _run_slot(rom_path, slot, set_mask, clear_mask, cases, mutants, mutant_case, label):
    return family.run_family(
        rom_path=rom_path, slot=slot, set_mask=set_mask, clear_mask=clear_mask,
        cases=cases, mutants=mutants + _SHARED_MUTANTS, mutant_case=mutant_case,
        reject_mutants=_REJECT_MUTANTS, reject_mutant_case=_REJECT_MUTANT_CASE,
        label_prefix=label,
        scope=f"DEV ROM real-core run of project-own {label}, NOT System Card ABI compatibility",
        tmp_prefix=label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    results = [
        _run_slot(args.rom, 0x30, SB, 0x00, _SPRON_CASES, _SPRON_MUTANTS, _SPRON_MUTANT_CASE, "spron"),
        _run_slot(args.rom, 0x31, 0x00, SB, _SPROFF_CASES, _SPROFF_MUTANTS, _SPROFF_MUTANT_CASE, "sproff"),
    ]
    return 0 if all(result == 0 for result in results) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT)
