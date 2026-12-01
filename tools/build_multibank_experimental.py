"""Build the multibank experimental ROM (Issue #1021): slot $3F body moved to bank1."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
if __package__:
    from .build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                            load_slots, render_table, parse_dbg, verify_bank, verify_image,
                            source_provenance, override_code, decode,
                            _bounded_run, executable, DEPENDENCIES)
else:
    from build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                           load_slots, render_table, parse_dbg, verify_bank, verify_image,
                           source_provenance, override_code, decode,
                           _bounded_run, executable, DEPENDENCIES)

PROFILE_ID = "multibank-experimental"
ROM_NAME = "dev-multibank-experimental-not-compatible.pce"
EXIT_OK, EXIT_ERROR = 0, 2

DISPATCHER_SRC = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"
BANK1_SRC = ROOT / "src" / "bank1" / "slot_3F_bank1.s"
BANK0_CFG = ROOT / "src" / "bank0.cfg"
BANK1_CFG = ROOT / "src" / "bank1.cfg"
MAP_FILE = ROOT / "spec" / "multibank_map.json"
BANK1_WINDOW_START = 0xC000
BANK1_WINDOW_END = 0xE000
OVERLAY_FLOOR = 0xE800
SLOT_POC = 0x3F


def _overrides_extent(dbg) -> tuple[int, int]:
    """Linked OVERRIDES segment (start, exclusive end) from ld65 metadata.

    Uses the linker's segment placement, not instruction spans, so data and
    reserved space count toward the $E800 overlay floor. Fail-closed: missing,
    malformed, ambiguous or duplicated OVERRIDES records are refused.
    """
    found = []
    for s in dbg.get('seg', []):
        if s.get('name') != 'OVERRIDES':
            continue
        try:
            start = int(s['start'], 0)
            size = int(s['size'], 0)
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f'OVERRIDES segment metadata malformed: {e}')
        if not (0xE000 <= start < 0x10000) or not (0 < size <= 0x2000):
            raise ValueError(f'OVERRIDES segment out of range: start=${start:04X} size=${size:04X}')
        found.append((start, start + size))
    if not found:
        raise ValueError('OVERRIDES segment missing from debug info')
    if len(found) != 1:
        raise ValueError(f'ambiguous OVERRIDES segment records: {len(found)}')
    return found[0]


def _dispatcher_spans(dbg) -> list[tuple[int, int]]:
    """(address, size) of instructions assembled from multibank_dispatcher.s."""
    mods = {m['id'] for m in dbg.get('mod', []) if Path(m['name']).name == 'slot_3F.o'}
    files = {f['id'] for f in dbg.get('file', []) if f.get('mod') in mods}
    segs = {s['id']: s for s in dbg.get('seg', [])}
    spans = {s['id']: s for s in dbg.get('span', [])}
    found = set()
    for line in dbg.get('line', []):
        if line.get('file') not in files:
            continue
        for sid in filter(None, line.get('span', '').split('+')):
            span = spans[sid]
            if 'type' in span:
                continue
            seg = segs[span['seg']]
            if seg['name'] != 'OVERRIDES':
                raise ValueError('dispatcher emits code outside OVERRIDES')
            found.add((int(seg['start'], 0) + int(span['start']), int(span['size'])))
    return sorted(found)


def _bank1_spans(bank1_dbg) -> list[tuple[int, int]]:
    """(address, size) of instructions assembled from slot_3F_bank1.o."""
    mods = {m['id'] for m in bank1_dbg.get('mod', []) if Path(m['name']).name == 'slot_3F_bank1.o'}
    files = {f['id'] for f in bank1_dbg.get('file', []) if f.get('mod') in mods}
    segs = {s['id']: s for s in bank1_dbg.get('seg', [])}
    spans = {s['id']: s for s in bank1_dbg.get('span', [])}
    found = set()
    for line in bank1_dbg.get('line', []):
        if line.get('file') not in files:
            continue
        for sid in filter(None, line.get('span', '').split('+')):
            span = spans[sid]
            if 'type' in span:
                continue
            seg = segs[span['seg']]
            if seg['name'] != 'CODE':
                raise ValueError('bank1 body emits code outside CODE')
            found.add((int(seg['start'], 0) + int(span['start']), int(span['size'])))
    return sorted(found)


def verify_multibank(bank0: bytes, bank1: bytes, data: bytes, dbg: dict,
                     bank1_dbg: dict, overridden_set: set[int], deadline=None) -> None:
    """Fail-closed structural verification for the $3F PoC only (not a generic linker).

    Reuses verify_bank for the bank0 table/markers/vectors; adds PoC-specific
    checks. Raises ValueError on any violation. Never relaxes normal DEV checks.
    """
    if len(data) != IMAGE_BYTES:
        raise ValueError(f'multibank image size {len(data)} != {IMAGE_BYTES}')
    if len(bank0) != BANK_BYTES:
        raise ValueError(f'bank0 size {len(bank0)} != {BANK_BYTES}')
    if len(bank1) != BANK_BYTES:
        raise ValueError(f'bank1 size {len(bank1)} != {BANK_BYTES}')
    # Bank0 table/markers/vectors via the existing single-bank verifier.
    verify_bank(bank0, overridden_set, dbg, deadline=deadline)
    # OVERRIDES linked extent must stay below the $E800 diagnostic overlay floor.
    ov_start, ov_end = _overrides_extent(dbg)
    if ov_end > OVERLAY_FLOOR:
        raise ValueError(f'OVERRIDES extent ${ov_start:04X}-${ov_end:04X} erodes $E800 overlay floor')
    # $E0BD table entry must hit the dispatcher linked from multibank_dispatcher.s.
    labels = {s['name']: int(s['val'], 0) for s in dbg.get('sym', [])
              if s.get('type') == 'lab' and 'val' in s}
    entry = bank0[3 * SLOT_POC + 1] | (bank0[3 * SLOT_POC + 2] << 8)
    disp = labels.get('api_slot_3F')
    if disp is None:
        raise ValueError('dispatcher label api_slot_3F missing from bank0 debug info')
    if entry != disp:
        raise ValueError(f'$E0BD table JMP ${entry:04X} != dispatcher ${disp:04X}')
    if not (0xE100 <= disp < OVERLAY_FLOOR):
        raise ValueError(f'dispatcher ${disp:04X} outside bank0 body / overlay floor')
    # Dispatcher must contain exactly one JSR $C000 (the bank1 call) on an
    # instruction boundary, and no JSR/JMP outside the bank0 body or $C000.
    spans = _dispatcher_spans(dbg)
    if not spans:
        raise ValueError('dispatcher contains no code')
    jsr_c000 = 0
    for address, size in spans:
        raw = bytes(bank0[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'dispatcher ${address:04X}: instruction boundary mismatch')
        if mnemonic == 'jsr':
            target = raw[1] | (raw[2] << 8)
            if target == BANK1_WINDOW_START:
                jsr_c000 += 1
            elif not (0xE000 <= target < 0xFFF6):
                raise ValueError(f'dispatcher ${address:04X} JSR ${target:04X} outside bank0 body')
    if jsr_c000 != 1:
        raise ValueError(f'dispatcher must contain exactly one JSR $C000, found {jsr_c000}')
    # Bank1: real linked code at the MPR6 window start, inside bank bounds.
    if bank1 == b'\xFF' * BANK_BYTES:
        raise ValueError('bank1 is all padding (no code linked)')
    b1labels = {s['name']: int(s['val'], 0) for s in bank1_dbg.get('sym', [])
                if s.get('type') == 'lab' and 'val' in s}
    body = b1labels.get('api_slot_3F')
    if body != BANK1_WINDOW_START:
        raise ValueError(f'bank1 body ${body if body is not None else -1} != $C000 window start')
    if bank1[0] == 0xFF:
        raise ValueError('bank1 entry is padding, not linked code')
    # Bank1 instruction boundaries (full decode; T-consumers rejected).
    for address, size in _bank1_spans(bank1_dbg):
        if not (BANK1_WINDOW_START <= address < BANK1_WINDOW_END):
            raise ValueError(f'bank1 code ${address:04X} outside $C000-$DFFF window')
        raw = bytes(bank1[address - BANK1_WINDOW_START:address - BANK1_WINDOW_START + size])
        length, mnemonic, _ = decode(raw, address, deadline=deadline)
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'bank1 ${address:04X}: instruction boundary mismatch')
        if mnemonic in ('tia', 'tdd', 'tii', 'tin', 'tai'):
            raise ValueError(f'bank1 ${address:04X}: T-consuming {mnemonic} (T=1 out of contract)')
    # Banks 2..31 must remain all padding.
    for i in range(2, 32):
        seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
        if seg != b'\xFF' * BANK_BYTES:
            raise ValueError(f'bank{i} not all padding')
    # Declared slot->bank map must match the linked layout.
    m = json.loads(MAP_FILE.read_text(encoding='utf-8'))
    try:
        declared = int(m['slots']['3F']['bank'])
        window = m['banks']['1'].get('window', '')
    except (KeyError, TypeError, ValueError) as e:
        raise ValueError(f'multibank map unreadable: {e}')
    if declared != 1 or 'C000' not in str(window).upper():
        raise ValueError('multibank map does not declare slot 3F in bank1 $C000 window')


def run_profile(output, mode="debug", deadline=None, variant_sources=None):
    """Build the experimental ROM. `variant_sources` optionally replaces the
    dispatcher/body assembly with instrumented text for witness builds:
    {'dispatcher': asm_text, 'body': asm_text}. Variants are recorded in the
    manifest and still pass the full structural verification."""
    if variant_sources is not None and set(variant_sources) - {"dispatcher", "body"}:
        raise ValueError("variant_sources keys must be a subset of {'dispatcher', 'body'}")
    if mode not in ("debug", "release"):
        raise ValueError("MODE must be debug or release")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    slots = load_slots()
    folder = ROOT / "src" / "overrides"
    ov = {}
    for p in folder.glob("slot_*.s"):
        num = int(p.stem.removeprefix("slot_"), 16)
        if num != SLOT_POC:
            ov[num] = p
    overridden_set = set(ov) | {SLOT_POC}

    disp_src: Path = DISPATCHER_SRC
    body_src: Path = BANK1_SRC
    variant_hashes = None
    ca65, ld65 = executable("ca65"), executable("ld65")
    if variant_sources:
        variant_hashes = {}
        if "dispatcher" in variant_sources:
            disp_src = output / "variant_dispatcher.s"
            disp_src.write_text(variant_sources["dispatcher"], encoding="utf-8")
            variant_hashes["dispatcher"] = hashlib.sha256(
                variant_sources["dispatcher"].encode()).hexdigest()
        if "body" in variant_sources:
            body_src = output / "variant_body.s"
            body_src.write_text(variant_sources["body"], encoding="utf-8")
            variant_hashes["body"] = hashlib.sha256(
                variant_sources["body"].encode()).hexdigest()

    for tool in (ca65, ld65):
        v = _bounded_run([tool, "--version"], deadline=deadline, capture_output=True,
                         text=True, check=True)
        if DEPENDENCIES["cc65"]["revision"][:9] not in v.stdout + v.stderr:
            raise ValueError("assembler/linker does not report pinned cc65 build ID")

    gen = output / "api_table.s"
    gen.write_text(render_table(slots, overridden_set), encoding="utf-8")
    objs, includes = [], set()

    def _asm(src: Path, obj: Path, debug: bool = True):
        dep = obj.with_suffix('.d')
        _bounded_run([ca65, str(src), '-o', str(obj), '--create-dep', str(dep),
                      *(['-g'] if debug else [])], deadline=deadline, check=True)
        includes.update(
            Path(d).resolve()
            for d in dep.read_text(encoding='utf-8').splitlines()[0].partition(':')[2].split()[1:]
        )
        objs.append(obj)

    _asm(gen, output / "api_table.o")
    _asm(ROOT / "src" / "boot.s", output / "boot.o")
    for i in sorted(ov):
        _asm(ov[i], output / (ov[i].stem + ".o"))
    _asm(disp_src, output / "slot_3F.o")

    first_bank = output / "bank0.bin"
    _bounded_run([ld65, "-C", str(BANK0_CFG), "-o", str(first_bank),
                  "-m", str(output / "dev.map"), "-Ln", str(output / "dev.lbl"),
                  "--dbgfile", str(output / "dev.dbg"), *map(str, objs)],
                 deadline=deadline, check=True)
    bank0 = first_bank.read_bytes()
    dbg = parse_dbg((output / "dev.dbg").read_text(encoding="utf-8"))

    o1 = output / "slot_3F_bank1.o"
    dep1 = o1.with_suffix('.d')
    _bounded_run([ca65, str(body_src), '-o', str(o1), '--create-dep', str(dep1), '-g'],
                 deadline=deadline, check=True)
    includes.update(
        Path(d).resolve()
        for d in dep1.read_text(encoding='utf-8').splitlines()[0].partition(':')[2].split()[1:]
    )
    bank1_out = output / "bank1.bin"
    _bounded_run([ld65, "-C", str(BANK1_CFG), "-o", str(bank1_out),
                  "-m", str(output / "bank1.map"),
                  "--dbgfile", str(output / "bank1.dbg"), str(o1)],
                 deadline=deadline, check=True)
    bank1 = bank1_out.read_bytes()
    bank1_dbg = parse_dbg((output / "bank1.dbg").read_text(encoding="utf-8"))

    target = output / ROM_NAME
    data = bank0 + bank1 + b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES)
    verify_multibank(bank0, bank1, data, dbg, bank1_dbg, overridden_set, deadline=deadline)
    target.write_bytes(data)

    prov_inputs = {**{f'src/overrides/{ov[i].name}': ov[i] for i in sorted(ov)},
                   'src/bank0.cfg': BANK0_CFG, 'src/bank1.cfg': BANK1_CFG,
                   'src/trampoline/multibank_dispatcher.s': DISPATCHER_SRC,
                   'src/bank1/slot_3F_bank1.s': BANK1_SRC}
    manifest = {**source_provenance(ROOT, ov, frozenset(includes), deadline=deadline),
                "status": "development-diagnostic-not-compatible-bios",
                "mode": mode, "profile": PROFILE_ID,
                "multibank_inputs_sha256": {n: hashlib.sha256(Path(p).read_bytes()).hexdigest()
                                            for n, p in sorted(prov_inputs.items())},
                "rom_bytes": IMAGE_BYTES, "rom_sha256": hashlib.sha256(data).hexdigest(),
                "cc65_revision": DEPENDENCIES["cc65"]["revision"],
                "overridden_slots": sorted(overridden_set),
                "variant_sources_sha256": variant_hashes,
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
