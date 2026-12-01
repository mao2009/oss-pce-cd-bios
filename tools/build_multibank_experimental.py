"""Build the multibank experimental ROM (Issue #1021): slot $3F body moved to bank1."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
if __package__:
    from .build_rom import IMAGE_BYTES, BANK_BYTES, ROOT, load_slots, render_table, parse_dbg, verify_bank, verify_image, source_provenance, _bounded_run, executable, DEPENDENCIES
else:
    from build_rom import IMAGE_BYTES, BANK_BYTES, ROOT, load_slots, render_table, parse_dbg, verify_bank, verify_image, source_provenance, _bounded_run, executable, DEPENDENCIES

PROFILE_ID = "multibank-experimental"
ROM_NAME = "dev-multibank-experimental-not-compatible.pce"
EXIT_OK, EXIT_ERROR = 0, 2


def run_profile(output, mode="debug", deadline=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    slots = load_slots()
    overridden = {i for i in range(81)}  # include 3F as overridden for import
    # Actually only existing overrides; 3F handled by trampoline
    # We'll treat 3F as overridden (import) plus all existing overrides
    # determine overridden set from src/overrides except slot_3F
    from pathlib import Path as P
    ov = {}
    folder = ROOT / "src" / "overrides"
    for p in folder.glob("slot_*.s"):
        num = int(p.stem.removeprefix("slot_"), 16)
        if num != 0x3F:
            ov[num] = p
    overridden_set = set(ov) | {0x3F}

    ca65, ld65 = executable("ca65"), executable("ld65")
    # bank0 objects
    gen = output / "api_table.s"
    gen.write_text(render_table(slots, overridden_set), encoding="utf-8")
    objs = []
    # api table
    o = output / "api_table.o"
    _bounded_run([ca65, str(gen), "-o", str(o), "-g"], deadline=deadline, check=True)
    objs.append(o)
    # boot.s
    o = output / "boot.o"
    _bounded_run([ca65, str(ROOT / "src" / "boot.s"), "-o", str(o), "-g"], deadline=deadline, check=True)
    objs.append(o)
    # other overrides
    for i in sorted(ov):
        src = ov[i]
        o = output / (src.stem + ".o")
        _bounded_run([ca65, str(src), "-o", str(o), "-g"], deadline=deadline, check=True)
        objs.append(o)
    # dispatcher
    disp_src = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"
    o = output / "multibank_dispatcher.o"
    _bounded_run([ca65, str(disp_src), "-o", str(o), "-g"], deadline=deadline, check=True)
    objs.append(o)

    first_bank = output / "bank0.bin"
    _bounded_run([ld65, "-C", str(ROOT / "src" / "bank0.cfg"), "-o", str(first_bank),
                  "-m", str(output / "dev.map"), "-Ln", str(output / "dev.lbl"),
                  "--dbgfile", str(output / "dev.dbg"), *map(str, objs)], deadline=deadline, check=True)
    bank0 = first_bank.read_bytes()
    dbg = parse_dbg((output / "dev.dbg").read_text(encoding="utf-8"))

    # bank1
    bank1_src = ROOT / "src" / "bank1" / "slot_3F_bank1.s"
    o1 = output / "slot_3F_bank1.o"
    _bounded_run([ca65, str(bank1_src), "-o", str(o1), "-g"], deadline=deadline, check=True)
    bank1_out = output / "bank1.bin"
    _bounded_run([ld65, "-C", str(ROOT / "src" / "bank1.cfg"), "-o", str(bank1_out),
                  "-m", str(output / "bank1.map"), *map(str, [o1])], deadline=deadline, check=True)
    bank1 = bank1_out.read_bytes()
    if len(bank1) != BANK_BYTES:
        raise ValueError(f"bank1 size {len(bank1)}")

    # combine
    target = output / ROM_NAME
    data = bank0 + bank1 + b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES)
    target.write_bytes(data)

    # manifest
    includes = set()
    manifest = {**source_provenance(ROOT, ov, frozenset(includes), deadline=deadline),
                "status": "development-diagnostic-not-compatible-bios",
                "mode": mode, "profile": PROFILE_ID,
                "rom_bytes": IMAGE_BYTES, "rom_sha256": hashlib.sha256(data).hexdigest(),
                "cc65_revision": DEPENDENCIES["cc65"]["revision"],
                "overridden_slots": sorted(overridden_set),
                "abi": "UNVERIFIED", "release_eligible": False}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"DEV ONLY: multibank ROM generated at {target}")
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--mode", default="debug")
    args = parser.parse_args()
    try:
        run_profile(args.output or ROOT / "build" / args.mode / "bios-dev-multibank", args.mode)
        return EXIT_OK
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return EXIT_ERROR

if __name__ == "__main__":
    sys.exit(main())
