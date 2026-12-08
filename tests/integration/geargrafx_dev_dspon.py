"""Real Geargrafx run of the DEV EX_DSPON entry (slot $32, candidate $E096, Issue #60).

Each run presets VDC CR to a case pattern, calls the slot once and checks the
project-own contract (src/overrides/slot_32.s): CR low gains BB+SB bits (R05
bit7+bit6, mask $C0), every other CR bit is unchanged (checked against the
probe's independent vdc_cr observation, NOT only the guest port readback),
A/X/Y/P preserved (C=0 on ok), VDC AR left at 5 (CR select), stack balanced,
MPR0/MPR1/MPR7 intact and RAM sentinel untouched. NOT the reference System Card
EX_DSPON. ABI stays UNVERIFIED.

Mutants that must each be rejected on the real core: BB+SB not set
(ORA #$C0 -> ORA #$00), only BB set (ORA #$C0 -> ORA #$80), only SB set
(ORA #$C0 -> ORA #$40), other bits destroyed (ORA #$C0 -> ORA #$FF), CR high
byte rewritten (STA $0002 -> STA $0003), stack smash (STA $2502 -> STA $2100),
and reject-bypass (CMP #$A5 -> CMP #$00).

Run:
  TOOLS_DIR=... python3 tests/integration/geargrafx_dev_dspon.py \
    --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3 (BLOCKED).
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
SLOT = 0x32
SET_MASK = 0xC0
CLEAR_MASK = 0x00
MUTANTS = [
    ("bb_sb_not_set", bytes([0x09, 0xC0]), bytes([0x09, 0x00])),   # ORA #$C0 -> ORA #$00
    ("bb_only", bytes([0x09, 0xC0]), bytes([0x09, 0x80])),          # ORA #$C0 -> ORA #$80
    ("sb_only", bytes([0x09, 0xC0]), bytes([0x09, 0x40])),          # ORA #$C0 -> ORA #$40
    ("other_bits", bytes([0x09, 0xC0]), bytes([0x09, 0xFF])),       # ORA #$C0 -> ORA #$FF
    ("high_rewritten", bytes([0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00]), bytes([0x8D, 0x02, 0x25, 0x8D, 0x03, 0x00])),  # success-path STA $2502;STA $0002 -> STA $2502;STA $0003 (unique)
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21])),    # STA $2502 -> STA $2100
]
MUTANT_CASE = (("ex-kept", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True)
REJECT_MUTANTS = [
    ("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00])),     # CMP #$A5 -> CMP #$00
]
REJECT_MUTANT_CASE = (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False)
CASES = [(("lo-clear", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("sb-kept", 0x40, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("bb-kept", 0x80, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("ex-kept", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
         (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True),
         (("sp05", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), True),
         (("sp05-uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0x05), False)]


class MutantConstructionError(ValueError):
    """Mutant could not be constructed (missing/duplicate anchor, unchanged ROM, bad window)."""


class MutantGuestBuildError(ValueError):
    """Mutant guest image could not be built (stage: guest build)."""


def classify_mutant_outcome(err):
    """Classify a mutant-run exception.

    Returns one of:
      - "construction_failure"
      - "infrastructure_failure"
      - "contract_rejected"  (explicit typed contract violation from contract-check stage)

    Unknown exceptions, including unknown ValueError, are infrastructure_failure.
    Only cr.ContractViolation is counted as MUTANT_REJECTED.
    """
    if isinstance(err, (MutantConstructionError, MutantGuestBuildError)):
        return "construction_failure"
    if isinstance(err, cr.ContractViolation):
        return "contract_rejected"
    # Probe execution / observation parse-shape / unknown errors are not rejections.
    return "infrastructure_failure"


def find_unique_anchor(data, old, start, end, name):
    """Return the unique offset of old within data[start:end], else raise construction error."""
    pos = data.find(old, start, end)
    if pos == -1:
        raise MutantConstructionError(f"mutant anchor not found for {name} in [{start:#x}, {end:#x})")
    second = data.find(old, pos + 1, end)
    if second != -1:
        raise MutantConstructionError(
            f"mutant anchor is not unique for {name}: found at {pos:#x} and {second:#x} in [{start:#x}, {end:#x})")
    return pos


def build_mutant(data, old, new, start, end, name):
    """Build a mutant ROM, proving the anchor is unique and the change is the only one."""
    if old == new:
        raise MutantConstructionError(f"mutant {name} replacement is identical to original anchor")
    pos = find_unique_anchor(data, old, start, end, name)
    mutant = bytearray(data)
    mutant[pos:pos + len(old)] = new
    changed = [i for i, (a, b) in enumerate(zip(data, mutant)) if a != b]
    if not changed:
        raise MutantConstructionError(f"mutant {name} did not change ROM bytes")
    expected_range = set(range(pos, pos + len(old)))
    if any(i not in expected_range for i in changed):
        raise MutantConstructionError(
            f"mutant {name} changed bytes outside intended anchor: changed {changed[:10]}, "
            f"allowed [{pos:#x}, {pos + len(old):#x})")
    return bytes(mutant), {
        "name": name,
        "anchor_offset": f"{pos:#x}",
        "old": old.hex(),
        "new": new.hex(),
        "mutant_rom_sha256": hashlib.sha256(mutant).hexdigest(),
    }


def build_guest(rom_bytes, folder, reset, entry, label, pattern, regs, seed_shadow=True):
    """Stage: guest build. Returns (rom_path, halt_pc, a, x, y, p, sp, cr_low, cr_high)."""
    cr_low, cr_high = pattern
    a, x, y, p, sp = regs
    code, halt = cr.guest(reset, entry, cr_low, cr_high, a, x, y, p, sp, seed_shadow=seed_shadow)
    variant = bytearray(rom_bytes)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    return rom, halt, a, x, y, p, sp, cr_low, cr_high


def execute_probe(probe, rom, cue):
    """Stage: probe execution + observation parse/shape (owned by dev.run_probe)."""
    return dev.run_probe(probe, rom.resolve(), cue, count=cr.RUN_STEPS)


def check_contract(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=True):
    """Stage: contract check. Only cr.ContractViolation means MUTANT_REJECTED."""
    return cr.check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, SET_MASK, CLEAR_MASK,
                    seed_shadow=seed_shadow)


def run(probe, rom_bytes, folder, cue, reset, entry, label, pattern, regs, seed_shadow=True):
    """One real-core run for a (CR pattern, register preset) pair (staged)."""
    rom, halt, a, x, y, p, sp, cr_low, cr_high = build_guest(
        rom_bytes, folder, reset, entry, label, pattern, regs, seed_shadow=seed_shadow)
    rows = execute_probe(probe, rom, cue)
    return check_contract(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=seed_shadow)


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
    probe = api.compile_probe(args.rom.parent)
    from environment import DEPENDENCIES  # noqa: E402
    evidence = {"scope": "DEV ROM real-core run of project-own EX_DSPON, NOT System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                "runs": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-dspon-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        failures = []
        for (name, cr_low, cr_high), regs, seeded in CASES:
            try:
                evidence["runs"].append(run(probe, data, folder, cue, reset, entry,
                                            f"dspon-{name}", (cr_low, cr_high), regs,
                                            seed_shadow=seeded))
            except ValueError as error:
                print(f"RED-RECORD {name}: {error}", flush=True)
                failures.append({"case": name, "error": str(error)})
        evidence["positive_failures"] = failures
        code_at = body - 0xE000
        body_window_end = code_at + 0x60  # intended slot body window (same bound as before)
        def run_mutant(name, old, new_bytes, case, seeded):
            (nlabel, cr_low, cr_high), regs, _ = case
            # Stage: mutant build
            try:
                mutant, meta = build_mutant(data, old, new_bytes, code_at, body_window_end, name)
            except MutantConstructionError as error:
                print(f"MUTANT CONSTRUCTION FAILURE: {name}: {error}", flush=True)
                failures.append({"mutant": name, "status": "CONSTRUCTION_FAILURE", "stage": "mutant_build", "error": str(error)})
                return
            # Stage: guest build
            try:
                rom, halt, a, x, y, p, sp, cr_low, cr_high = build_guest(
                    mutant, folder, reset, entry, f"mut-{name}", (cr_low, cr_high), regs, seed_shadow=seeded)
            except Exception as error:  # noqa: BLE001 - guest build failure is not a contract rejection
                print(f"MUTANT GUEST_BUILD_FAILURE: {name}: {error}", flush=True)
                failures.append({"mutant": name, "status": "GUEST_BUILD_FAILURE", "stage": "guest_build", "error": str(error), **meta})
                return
            # Stage: probe execution / observation parse+shape
            try:
                rows = execute_probe(probe, rom, cue)
            except Exception as error:  # noqa: BLE001 - infra/parse failure is not a contract rejection
                print(f"MUTANT INFRASTRUCTURE_FAILURE: {name}: {error}", flush=True)
                failures.append({"mutant": name, "status": "INFRASTRUCTURE_FAILURE", "stage": "probe_execution", "error": str(error), **meta})
                return
            # Stage: contract check (only explicit typed contract violation => REJECTED)
            try:
                check_contract(f"mut-{name}", rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=seeded)
            except cr.ContractViolation as error:
                evidence["negative_cases"].append({
                    "name": name,
                    "status": "MUTANT_REJECTED",
                    "stage": "contract_check",
                    "reason": str(error),
                    **meta,
                })
                return
            except Exception as error:  # noqa: BLE001 - observation-shape/unknown errors are not rejections
                print(f"MUTANT INFRASTRUCTURE_FAILURE: {name}: {error}", flush=True)
                failures.append({"mutant": name, "status": "INFRASTRUCTURE_FAILURE", "stage": "observation_or_check", "error": str(error), **meta})
                return
            print(f"MUTANT NOT REJECTED: {name}", flush=True)
            failures.append({"mutant": name, "status": "NOT_REJECTED", "error": "NOT REJECTED", **meta})

        for name, old, new_bytes in MUTANTS:
            (nlabel, cr_low, cr_high), regs, seeded = MUTANT_CASE
            run_mutant(name, old, new_bytes, MUTANT_CASE, seeded)
        for name, old, new_bytes in REJECT_MUTANTS:
            (nlabel, cr_low, cr_high), regs, seeded = REJECT_MUTANT_CASE
            run_mutant(name, old, new_bytes, REJECT_MUTANT_CASE, seeded)
        if failures:
            print(json.dumps({"status": "RED", "failures": failures}, indent=2), flush=True)
            return 1
        print(json.dumps(evidence, indent=2), flush=True)
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT)
