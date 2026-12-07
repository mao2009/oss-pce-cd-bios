"""Real Geargrafx run of the DEV EX_DSPON entry (slot $32, candidate $E096, Issue #60).

Each run presets VDC CR to a case pattern, calls the slot once and checks the
project-own contract (src/overrides/slot_32.s): CR low gains bits 7+6 (BB+SB),
every other CR bit is unchanged (checked against the probe's independent vdc_cr
observation of GetState()->R[5], NOT only the guest port readback), A/X/Y/P
preserved (C=0), VDC AR left at 5 (CR select), stack balanced (SP=$FF and the
$07 boundary), MPR0/MPR1/MPR7 intact and the RAM sentinel untouched.
NOT the reference System Card EX_DSPON. ABI stays UNVERIFIED.

Mutants that must each be rejected on the real core: bits not set
(ORA #$C0 -> ORA #$00), only BB set (ORA #$C0 -> ORA #$80), only SB set
(ORA #$C0 -> ORA #$40), other bits destroyed (ORA #$C0 -> ORA #$FF),
CR high byte rewritten (STA $0002 -> STA $0003), stack smash
(STA $2502 -> STA $2100), and reject-bypass (CMP #$A5 -> CMP #$00).
All mutants target instructions inside the slot $32 body (resolved from dev.dbg
override spans and verified as unique instruction boundaries before patching).
Run: python3 tests/integration/geargrafx_dev_dspon.py --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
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
from build_rom import verify_dev_rom, parse_dbg, override_code  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
import geargrafx_dev_cr as cr  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x32
SET_MASK = 0xC0
CLEAR_MASK = 0x00
# Mutants targeting instructions inside the slot $32 body. Addresses are
# resolved from dev.dbg (not by blind byte scan) and verified as unique
# instruction boundaries before patching.
SLOT32_MUTANTS = [
    ("bits_not_set", bytes([0x09, 0xC0]), bytes([0x09, 0x00])),   # ORA #$C0 -> ORA #$00
    ("only_bb", bytes([0x09, 0xC0]), bytes([0x09, 0x80])),        # ORA #$C0 -> ORA #$80
    ("only_sb", bytes([0x09, 0xC0]), bytes([0x09, 0x40])),        # ORA #$C0 -> ORA #$40
    ("other_bits", bytes([0x09, 0xC0]), bytes([0x09, 0xFF])),      # ORA #$C0 -> ORA #$FF
    ("high_rewritten", bytes([0x8D, 0x02, 0x00]), bytes([0x8D, 0x03, 0x00])),  # STA $0002 -> STA $0003
    ("stack_smash", bytes([0x8D, 0x02, 0x25]), bytes([0x8D, 0x00, 0x21])),     # STA $2502 -> STA $2100
]
MUTANT_CASE = (("ex-kept", 0x30, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
REJECT_MUTANTS = [
    ("reject_bypass", bytes([0xC9, 0xA5]), bytes([0xC9, 0x00])),
]
REJECT_MUTANT_CASE = (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF))
CASES = [(("lo-clear", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("bb-only", 0x80, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("sb-only", 0x40, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("ex-kept", 0x30, 0xA5), (0x12, 0x34, 0x56, 0x34, 0xFF), True),
         (("uninit", 0x00, 0x00), (0x12, 0x34, 0x56, 0x34, 0xFF), False),
         (("sp07", 0x40, 0xA5), (0xA5, 0x5A, 0x3C, 0xB4, 0x07), True)]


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


def resolve_regions(rom_path):
    """Resolve slot-$32 body instruction spans from dev.dbg."""
    dbg_path = rom_path.parent / "dev.dbg"
    if not dbg_path.is_file():
        raise ValueError(f"BLOCKED: missing debug info {dbg_path} (needed to resolve mutant targets)")
    dbg = parse_dbg(dbg_path.read_text(encoding="utf-8"))
    labels = {s["name"]: int(s["val"], 0) for s in dbg.get("sym", [])
              if s.get("type") == "lab" and "val" in s}

    slot32_spans = override_code(dbg, SLOT)
    if not slot32_spans:
        raise ValueError(f"mutant setup: no override code spans for slot ${SLOT:02X}")
    slot32_name = f"api_slot_{SLOT:02X}"
    slot32_entry = labels.get(slot32_name)
    if slot32_entry not in {a for a, _ in slot32_spans}:
        raise ValueError(f"mutant setup: {slot32_name} ${0 if slot32_entry is None else slot32_entry:04X} "
                         f"not at an instruction boundary in slot ${SLOT:02X}")

    return {
        "slot32": {
            "name": f"slot ${SLOT:02X} body ({slot32_name} @ ${slot32_entry:04X})",
            "spans": slot32_spans,
            "symbol": slot32_name,
            "symbol_addr": slot32_entry,
        },
    }


def find_unique_instruction(data, find, region):
    """Locate `find` as a unique whole instruction inside region spans.

    Returns (rom_offset, addr). Rejects non-unique matches, matches outside the
    region, and matches not at an instruction boundary. This proves the mutant
    patches the intended instruction, not unrelated ROM bytes.
    """
    spans = region["spans"]
    starts = {a: s for a, s in spans}
    region_start = min(a for a, _ in spans)
    region_end = max(a + s for a, s in spans)
    raw_hits = []
    pos = region_start - 0xE000
    end = region_end - 0xE000
    while pos <= end - len(find):
        if data[pos:pos + len(find)] == find:
            raw_hits.append(pos + 0xE000)
        pos += 1
    if len(raw_hits) != 1:
        raise ValueError(f"mutant setup: {region['name']}: pattern {find.hex()} found {len(raw_hits)} times "
                         f"(expected 1) at {[f'${a:04X}' for a in raw_hits]}")
    addr = raw_hits[0]
    if addr not in starts:
        raise ValueError(f"mutant setup: {region['name']}: pattern {find.hex()} at ${addr:04X} "
                         f"is not at an instruction boundary")
    if starts[addr] != len(find):
        raise ValueError(f"mutant setup: {region['name']}: instruction at ${addr:04X} is {starts[addr]} bytes, "
                         f"but mutant pattern is {len(find)} bytes")
    off = addr - 0xE000
    if data[off:off + len(find)] != find:
        raise ValueError(f"mutant setup: {region['name']}: bytes at ${addr:04X} do not match expected original")
    return off, addr


def apply_mutant(data, name, find, replace, region):
    """Patch one uniquely identified instruction and prove the patch landed."""
    off, addr = find_unique_instruction(data, find, region)
    mutant = bytearray(data)
    mutant[off:off + len(replace)] = replace
    if bytes(mutant[off:off + len(replace)]) != replace:
        raise ValueError(f"mutant {name}: patched bytes at ${addr:04X} do not match replacement")
    if bytes(mutant[off:off + len(find)]) == find:
        raise ValueError(f"mutant {name}: original bytes still present at ${addr:04X} after patch")
    # The only changed bytes must be within the intended instruction.
    changed = [i for i, (b0, b1) in enumerate(zip(data, mutant)) if b0 != b1]
    allowed = set(range(off, off + len(find)))
    if not changed:
        raise ValueError(f"mutant {name}: patch produced no byte change at ${addr:04X}")
    outside = [i for i in changed if i not in allowed]
    if outside:
        raise ValueError(f"mutant {name}: patch touched unexpected ROM offsets {outside[:8]} (allowed {sorted(allowed)})")
    return bytes(mutant), {
        "case": name,
        "region": region["name"],
        "addr": f"${addr:04X}",
        "rom_offset": f"${off:04X}",
        "original": find.hex(),
        "replacement": replace.hex(),
    }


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
    regions = resolve_regions(args.rom)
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
        (mname, mlo, mhi), mregs = MUTANT_CASE
        for name, find, replace in SLOT32_MUTANTS:
            mutant, meta = apply_mutant(data, name, find, replace, regions["slot32"])
            print(f"MUTANT-TARGET {name}: {meta['region']} addr={meta['addr']} orig={meta['original']} repl={meta['replacement']}", flush=True)
            try:
                run(probe, mutant, folder, cue, reset, entry, f"mut-{name}",
                    (mlo, mhi), mregs)
            except ValueError as error:
                if not any(key in str(error) for key in ("A/P/X/Y observed", "stack not balanced",
                                                         "RAM sentinel", "did not reach its halt loop",
                                                         "MPR changed", "MPR0 not restored", "CR $",
                                                         "VDC CR", "VDC AR", "shadow ",
                                                         "out-of-contract RAM write", "reject path changed",
                                                         "reserved shadow")):
                    raise
                print(f"MUTANT-REJECTED {name}: {error}", flush=True)
                meta["rejected_by"] = str(error)
                evidence["negative_cases"].append(meta)
            else:
                raise ValueError(f"mutant {name} passed all checks (not detected)")
        (rname, rlo, rhi), rregs = REJECT_MUTANT_CASE
        for name, find, replace in REJECT_MUTANTS:
            mutant, meta = apply_mutant(data, name, find, replace, regions["slot32"])
            print(f"MUTANT-TARGET {name}: {meta['region']} addr={meta['addr']} orig={meta['original']} repl={meta['replacement']}", flush=True)
            try:
                run(probe, mutant, folder, cue, reset, entry, f"mut-{name}",
                    (rlo, rhi), rregs, seed_shadow=False)
            except ValueError as error:
                if not any(key in str(error) for key in ("A/P/X/Y observed", "stack not balanced",
                                                         "RAM sentinel", "did not reach its halt loop",
                                                         "MPR changed", "MPR0 not restored", "CR $",
                                                         "VDC CR", "VDC AR", "shadow ",
                                                         "out-of-contract RAM write", "reject path changed",
                                                         "reserved shadow")):
                    raise
                print(f"MUTANT-REJECTED {name}: {error}", flush=True)
                meta["rejected_by"] = str(error)
                evidence["negative_cases"].append(meta)
            else:
                raise ValueError(f"mutant {name} passed all checks (not detected)")
        total_mutants = len(SLOT32_MUTANTS) + len(REJECT_MUTANTS)
    (args.rom.parent / "geargrafx-dev-dspon-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if failures:
        print(f"RED real Geargrafx DEV ROM: EX_DSPON slot $32: {len(failures)}/{len(CASES)} positive cases "
              f"failed the contract; {len(evidence['negative_cases'])}/{total_mutants} mutants rejected")
        raise SystemExit(1)
    print(f"PASS real Geargrafx DEV ROM: EX_DSPON slot $32: {len(CASES)} runs set BB+SB, keep other CR bits, "
          f"preserve A/X/Y/P, balance SP=$FF/$07, keep MPRs and the sentinel; "
          f"{len(evidence['negative_cases'])}/{total_mutants} mutants rejected")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_DSPON integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
