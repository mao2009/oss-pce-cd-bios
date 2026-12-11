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
from build_rom import build as build_dev_rom, verify_dev_rom, parse_dbg  # noqa: E402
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
    if not isinstance(data, (bytes, bytearray)):
        raise MutantConstructionError(f"mutant {name}: ROM data must be bytes")
    if not isinstance(old, (bytes, bytearray)) or len(old) == 0:
        raise MutantConstructionError(f"mutant {name}: anchor must be non-empty bytes")
    if not isinstance(start, int) or not isinstance(end, int) or start < 0 or end < start or end > len(data):
        raise MutantConstructionError(
            f"mutant {name}: invalid body window [{start:#x}, {end:#x}) for ROM size {len(data)}")
    pos = data.find(old, start, end)
    if pos == -1:
        # Distinguish "anchor crosses body end" from "not found" for diagnostics.
        cross = data.find(old, start, min(len(data), end + len(old) - 1))
        if cross != -1 and cross < end and cross + len(old) > end:
            raise MutantConstructionError(
                f"mutant anchor crosses body boundary for {name}: [{cross:#x}, {cross + len(old):#x}) not within [{start:#x}, {end:#x})")
        raise MutantConstructionError(f"mutant anchor not found for {name} in [{start:#x}, {end:#x})")
    if pos + len(old) > end:
        raise MutantConstructionError(
            f"mutant anchor crosses body boundary for {name}: [{pos:#x}, {pos + len(old):#x}) not within [{start:#x}, {end:#x})")
    second = data.find(old, pos + 1, end)
    if second != -1:
        raise MutantConstructionError(
            f"mutant anchor is not unique for {name}: found at {pos:#x} and {second:#x} in [{start:#x}, {end:#x})")
    return pos


def _instruction_boundaries(spans):
    """Return sorted instruction-start file offsets from located span records."""
    bounds = []
    for sp in spans:
        off = sp["file_offset"]
        size = sp["size"]
        if not isinstance(off, int) or not isinstance(size, int) or size <= 0:
            raise MutantConstructionError("invalid span record in body range")
        bounds.append(off)
    return sorted(set(bounds))


def validate_anchor_position(pos, old, spans, body_start, body_end, name):
    """Fail closed unless anchor is inside body and starts on an instruction boundary."""
    if pos < body_start or pos + len(old) > body_end:
        raise MutantConstructionError(
            f"mutant anchor outside linked body for {name}: [{pos:#x}, {pos + len(old):#x}) not within [{body_start:#x}, {body_end:#x})")
    boundaries = _instruction_boundaries(spans)
    if pos not in boundaries:
        raise MutantConstructionError(
            f"mutant anchor is not on an instruction boundary for {name}: offset {pos:#x} not in linked span starts")
    covering = [sp for sp in spans if sp["file_offset"] == pos]
    if not covering:
        raise MutantConstructionError(f"mutant anchor has no covering instruction span for {name} at {pos:#x}")
    span_ends = {sp["file_offset"] + sp["size"] for sp in spans}
    anchor_end = pos + len(old)
    if anchor_end not in span_ends and anchor_end != body_end:
        raise MutantConstructionError(
            f"mutant anchor does not end on an instruction boundary for {name}: end {anchor_end:#x}")
    # ensure no gap / no mid-instruction coverage
    cursor = pos
    covered = 0
    for sp in sorted(spans, key=lambda s: s["file_offset"]):
        if sp["file_offset"] + sp["size"] <= pos:
            continue
        if sp["file_offset"] >= anchor_end:
            break
        if sp["file_offset"] != cursor:
            raise MutantConstructionError(
                f"mutant anchor crosses instruction/span boundary gap for {name} at {cursor:#x}")
        take = min(sp["file_offset"] + sp["size"], anchor_end) - cursor
        if take <= 0:
            raise MutantConstructionError(
                f"mutant anchor crosses instruction boundary for {name} at {cursor:#x}")
        covered += take
        cursor += take
    if covered != len(old):
        raise MutantConstructionError(
            f"mutant anchor is not whole-instruction-bounded for {name}: covered {covered} of {len(old)} bytes")


def build_mutant(data, old, new, start, end, name, *, spans=None):
    """Build a mutant ROM, proving the anchor is unique and the change is the only one."""
    if old == new:
        raise MutantConstructionError(f"mutant {name} replacement is identical to original anchor")
    if not isinstance(new, (bytes, bytearray)):
        raise MutantConstructionError(f"mutant {name}: replacement must be bytes")
    if len(new) != len(old):
        raise MutantConstructionError(
            f"mutant {name} replacement length mismatch: old {len(old)}B new {len(new)}B")
    pos = find_unique_anchor(data, old, start, end, name)
    if spans is not None:
        validate_anchor_position(pos, old, spans, start, end, name)
    mutant = bytearray(data)
    mutant[pos:pos + len(old)] = new
    if len(mutant) != len(data):
        raise MutantConstructionError(f"mutant {name} changed ROM size: {len(data)} -> {len(mutant)}")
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


def _manifest_for_rom(rom_path):
    mpath = rom_path.parent / "manifest.json"
    if not mpath.is_file():
        raise ValueError(f"BLOCKED: manifest missing next to ROM: {mpath}")
    try:
        return json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as err:
        raise ValueError(f"BLOCKED: manifest unreadable: {mpath}: {err}") from err


def _slot_map_entry(manifest, slot, root=ROOT):
    map_path = manifest.get("map_path")
    if not map_path:
        return None, None
    p = root / map_path
    if not p.is_file():
        raise ValueError(f"BLOCKED: multibank map missing: {p}")
    try:
        m = json.loads(p.read_text(encoding="utf-8"))
    except Exception as err:
        raise ValueError(f"BLOCKED: multibank map unreadable: {p}: {err}") from err
    slots = m.get("slots", {})
    if not isinstance(slots, dict):
        return None, m
    key = f"{slot:02X}"
    if key in slots and isinstance(slots[key], dict):
        return slots[key], m
    for k, v in slots.items():
        try:
            if int(str(k), 16) == slot and isinstance(v, dict):
                return v, m
        except Exception:
            continue
    return None, m


def _bank_window(manifest, map_dict, bank):
    # Prefer map banks metadata.
    if isinstance(map_dict, dict):
        banks = map_dict.get("banks", {})
        if isinstance(banks, dict):
            info = banks.get(str(bank))
            if isinstance(info, dict):
                w = info.get("window")
                if isinstance(w, str) and "-" in w:
                    lo_s, hi_s = w.split("-", 1)
                    lo = int(lo_s, 16)
                    hi = int(hi_s, 16)
                    if lo < 0 or hi < lo or hi > 0xFFFF:
                        raise ValueError(f"BLOCKED: invalid bank window for bank {bank}: {w}")
                    return lo, hi + 1
    if bank == 0:
        return 0xE000, 0x10000
    raise ValueError(f"BLOCKED: no window metadata for bank {bank}")


def _normalize_dbg(records):
    """Normalize ld65 debug records so two trusted builds of the same sources compare equal.

    Only build-directory-dependent fields are dropped/rewritten: file mtimes,
    the directory prefix of file paths (source root vs build output directory)
    and the linker output names in seg records. Every code-bearing record (seg
    start/size, span start/size/seg, line/span/module linkage, symbols) is kept
    verbatim, so a dbg from different code can never normalize equal.
    """
    normalized = {}
    for kind, rows in records.items():
        out = []
        for fields in rows:
            f = dict(fields)
            if kind == "file":
                f.pop("mtime", None)
                name = f.get("name")
                if name:
                    f["name"] = Path(name).name
            elif kind == "seg":
                oname = f.get("oname")
                if oname:
                    f["oname"] = Path(oname).name
            out.append(f)
        normalized[kind] = out
    return normalized


def _trusted_dbg_texts(rom_data, root=ROOT):
    """Debug info from the same trusted source rebuild verify_dev_rom() accepts.

    The rebuild is the existing trust anchor (byte-identical ROM comparison);
    reusing its ld65 output binds the locator to debug info that provably
    describes the checked ROM instead of trusting sibling .dbg files.
    """
    with tempfile.TemporaryDirectory(prefix="pce-dev-dspon-trusted-") as tmp:
        out = Path(tmp)
        rebuilt = build_dev_rom(out, root=root)
        if rebuilt.read_bytes() != bytes(rom_data):
            raise ValueError("BLOCKED: ROM is not byte-identical to the trusted rebuild; dbg identity unprovable")
        return {p.name: p.read_text(encoding="utf-8") for p in sorted(out.glob("*.dbg"))}


def _load_dbg(rom_dir, name, trusted_texts):
    """Load a sibling .dbg only if it is the trusted rebuild's debug info.

    ROM/bank hashes alone do not prove a sibling .dbg came from that build, so a
    stale, substituted or foreign dbg is rejected here, before any mutant is
    constructed. There is no fallback to an untrusted dbg.
    """
    p = rom_dir / name
    if not p.is_file():
        raise ValueError(f"BLOCKED: debug info missing: {p}")
    if name not in trusted_texts:
        raise ValueError(f"BLOCKED: trusted rebuild produced no {name}; cannot prove dbg identity for {p}")
    try:
        sibling = parse_dbg(p.read_text(encoding="utf-8"))
    except Exception as err:
        raise ValueError(f"BLOCKED: debug info unreadable: {p}: {err}") from err
    trusted = parse_dbg(trusted_texts[name])
    if _normalize_dbg(sibling) != _normalize_dbg(trusted):
        raise ValueError(
            f"BLOCKED: debug info {p} is not the trusted build's {name} "
            "(stale/substituted/foreign dbg rejected)")
    return trusted, p


def _slot_code_spans(dbg, slot, *, module_names, segment_name):
    mod_ids = {m['id'] for m in dbg.get('mod', []) if Path(m.get('name', '')).name in module_names}
    def _mod_match(f, mod_ids):
        mod = f.get('mod')
        if mod is None:
            return False
        return any(x in mod_ids for x in str(mod).split('+'))
    file_ids = {f['id'] for f in dbg.get('file', []) if _mod_match(f, mod_ids)}
    if not mod_ids or not file_ids:
        raise ValueError(f"BLOCKED: debug info missing module/file for slot ${slot:02X} ({sorted(module_names)})")
    segs = {s['id']: s for s in dbg.get('seg', []) if 'id' in s}
    spans = {s['id']: s for s in dbg.get('span', []) if 'id' in s}
    found = set()
    for line in dbg.get('line', []):
        if line.get('file') not in file_ids:
            continue
        for sid in filter(None, line.get('span', '').split('+')):
            span = spans.get(sid)
            if span is None:
                raise ValueError(f"BLOCKED: dbg references missing span {sid} for slot ${slot:02X}")
            if 'type' in span:
                continue
            seg = segs.get(span.get('seg'))
            if seg is None:
                raise ValueError(f"BLOCKED: dbg references missing seg for span {sid} (slot ${slot:02X})")
            try:
                addr = int(seg['start'], 0) + int(span['start'])
                size = int(span['size'])
            except Exception as err:
                raise ValueError(f"BLOCKED: malformed dbg span/seg for slot ${slot:02X}: {err}") from err
            if size <= 0:
                raise ValueError(f"BLOCKED: non-positive span size for slot ${slot:02X}")
            found.add((seg['name'], addr, size))
    if not found:
        raise ValueError(f"BLOCKED: no linked code spans found for slot ${slot:02X} in {segment_name}")
    if any(name != segment_name for name, _, _ in found):
        names = sorted({name for name, _, _ in found})
        raise ValueError(f'BLOCKED: slot ${slot:02X} emits code outside {segment_name}: {names}')
    return sorted((address, size) for _, address, size in found)


def _symbol_addr(dbg, name):
    for s in dbg.get('sym', []):
        if s.get('name') == name and s.get('type') == 'lab' and 'val' in s:
            try:
                return int(s['val'], 0)
            except Exception as err:
                raise ValueError(f"BLOCKED: malformed symbol {name}: {err}") from err
    return None


def locate_slot_body(rom_data, rom_path, slot, manifest=None, *, root=ROOT):
    """Locate the actual linked slot body range from trusted linker debug info.

    Returns dict with body_file_start/end, body_cpu_start/end, bank, spans, dbg_path.
    Raises ValueError (BLOCKED) if the range/correspondence cannot be proven.
    """
    if not isinstance(rom_data, (bytes, bytearray)):
        raise ValueError("BLOCKED: ROM data must be bytes")
    if manifest is None:
        manifest = _manifest_for_rom(rom_path)
    want_sha = manifest.get("rom_sha256")
    actual_sha = hashlib.sha256(rom_data).hexdigest()
    if not want_sha or want_sha != actual_sha:
        raise ValueError(f"BLOCKED: ROM/debug mismatch: ROM sha256 {actual_sha} != manifest {want_sha}")

    slot_entry, map_dict = _slot_map_entry(manifest, slot, root=root)
    if slot_entry is None:
        bank = 0
        dbg_name = "dev.dbg"
        module_names = {f"slot_{slot:02X}.o"}
        segment_name = "OVERRIDES"
        window_start, window_end = 0xE000, 0x10000
    else:
        try:
            bank = int(slot_entry["bank"])
        except Exception as err:
            raise ValueError(f"BLOCKED: slot ${slot:02X} map entry has invalid bank: {err}") from err
        if bank == 0:
            dbg_name = "dev.dbg"
            module_names = {f"slot_{slot:02X}.o"}
            segment_name = "OVERRIDES"
            window_start, window_end = _bank_window(manifest, map_dict, bank)
        else:
            dbg_name = f"bank{bank}.dbg"
            module_names = {f"slot_{slot:02X}_bank{bank}.o", f"slot_{slot:02X}.o"}
            segment_name = "CODE"
            window_start, window_end = _bank_window(manifest, map_dict, bank)

    # Bank/ROM correspondence.
    bank_sha_key = "bank0_sha256" if bank == 0 else f"bank{bank}_sha256"
    want_bank_sha = manifest.get(bank_sha_key)
    bank_file_off = bank * 0x2000
    bank_slice = rom_data[bank_file_off:bank_file_off + 0x2000]
    if len(bank_slice) != 0x2000:
        raise ValueError(f"BLOCKED: ROM too small for bank {bank} slice")
    actual_bank_sha = hashlib.sha256(bank_slice).hexdigest()
    if not want_bank_sha or actual_bank_sha != want_bank_sha:
        raise ValueError(
            f"BLOCKED: ROM/debug mismatch: {bank_sha_key} {actual_bank_sha} != manifest {want_bank_sha}")

    dbg, dbg_path = _load_dbg(rom_path.parent, dbg_name, _trusted_dbg_texts(rom_data, root=root))
    spans_cpu = _slot_code_spans(dbg, slot, module_names=module_names, segment_name=segment_name)
    body_cpu_start = min(addr for addr, _ in spans_cpu)
    body_cpu_end = max(addr + size for addr, size in spans_cpu)
    if body_cpu_start < window_start or body_cpu_end > window_end:
        raise ValueError(
            f"BLOCKED: slot ${slot:02X} body ${body_cpu_start:04X}-${body_cpu_end:04X} outside bank {bank} window "
            f"${window_start:04X}-${window_end:04X}")

    # Symbol/body consistency.
    sym = _symbol_addr(dbg, f"api_slot_{slot:02X}")
    if sym is None:
        raise ValueError(f"BLOCKED: debug info missing symbol api_slot_{slot:02X}")
    if sym != body_cpu_start:
        raise ValueError(
            f"BLOCKED: slot ${slot:02X} symbol ${sym:04X} != linked body start ${body_cpu_start:04X}")

    # Table/entry consistency.
    table_off = 3 * slot
    if table_off + 2 >= len(rom_data):
        raise ValueError("BLOCKED: ROM too small for API table")
    table_opcode = rom_data[table_off]
    table_target = rom_data[table_off + 1] | (rom_data[table_off + 2] << 8)
    if table_opcode != 0x4C:
        raise ValueError(f"BLOCKED: slot ${slot:02X} table entry is not a JMP")

    if bank == 0:
        if table_target != body_cpu_start:
            raise ValueError(
                f"BLOCKED: slot ${slot:02X} table target ${table_target:04X} != dbg body start ${body_cpu_start:04X}")
        if not (0xE000 <= table_target < 0xFFF6):
            raise ValueError(f"BLOCKED: slot ${slot:02X} table target ${table_target:04X} outside DEV ROM body range")
    else:
        # Multibank-mapped slot: bank0 table points to dispatcher; body is in bankN.
        if not (0xE000 <= table_target < 0xFFF6):
            raise ValueError(f"BLOCKED: slot ${slot:02X} dispatcher target ${table_target:04X} outside bank0 range")

    # Build span records with file offsets and verify ROM bytes match the linked addresses.
    spans = []
    for cpu_addr, size in spans_cpu:
        file_off = bank_file_off + (cpu_addr - window_start)
        if file_off < 0 or file_off + size > len(rom_data):
            raise ValueError(f"BLOCKED: slot ${slot:02X} span ${cpu_addr:04X}+{size} outside ROM")
        raw = bytes(rom_data[file_off:file_off + size])
        if len(raw) != size:
            raise ValueError(f"BLOCKED: ROM truncated for slot ${slot:02X} span ${cpu_addr:04X}")
        spans.append({"cpu_addr": cpu_addr, "file_offset": file_off, "size": size, "bytes": raw})

    # Verify contiguity / no overlaps and instruction-boundary coverage.
    spans_sorted = sorted(spans, key=lambda s: s["file_offset"])
    cursor = spans_sorted[0]["file_offset"]
    cpu_cursor = spans_sorted[0]["cpu_addr"]
    for sp in spans_sorted:
        if sp["file_offset"] != cursor or sp["cpu_addr"] != cpu_cursor:
            raise ValueError(
                f"BLOCKED: slot ${slot:02X} linked spans are not contiguous at file {cursor:#x}/cpu ${cpu_cursor:04X}")
        cursor += sp["size"]
        cpu_cursor += sp["size"]
    body_file_start = spans_sorted[0]["file_offset"]
    body_file_end = cursor
    if body_file_start != bank_file_off + (body_cpu_start - window_start):
        raise ValueError("BLOCKED: slot body start file offset mismatch")
    if body_file_end != bank_file_off + (body_cpu_end - window_start):
        raise ValueError("BLOCKED: slot body end file offset mismatch")

    return {
        "slot": slot,
        "bank": bank,
        "dbg_path": str(dbg_path),
        "body_cpu_start": body_cpu_start,
        "body_cpu_end": body_cpu_end,
        "body_file_start": body_file_start,
        "body_file_end": body_file_end,
        "table_target": table_target,
        "spans": spans_sorted,
        "rom_sha256": actual_sha,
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


def run_family(*, rom_path, slot, set_mask, clear_mask, cases, mutants, mutant_case,
               reject_mutants, reject_mutant_case, label_prefix, scope, tmp_prefix):
    """Run one CR-family slot: positive cases, mutants that must be rejected, reject mutants.

    Shared by the $32 EX_DSPON CLI and tests/integration/geargrafx_dev_spr.py ($30/$31).
    Only typed cr.ContractViolation counts as a rejected mutant; construction,
    guest-build and probe/observation failures stay distinct.
    """
    data = rom_path.read_bytes()
    verify_dev_rom(data, manifest=rom_path.parent / "manifest.json")
    manifest = _manifest_for_rom(rom_path)
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = dev.entry_address(slot)
    body_loc = locate_slot_body(data, rom_path, slot, manifest=manifest, root=ROOT)
    probe = api.compile_probe(rom_path.parent)
    from environment import DEPENDENCIES  # noqa: E402
    evidence = {"scope": scope,
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                "body": {
                    "bank": body_loc["bank"],
                    "cpu_start": f"${body_loc['body_cpu_start']:04X}",
                    "cpu_end": f"${body_loc['body_cpu_end']:04X}",
                    "file_start": hex(body_loc["body_file_start"]),
                    "file_end": hex(body_loc["body_file_end"]),
                    "dbg": str(Path(body_loc["dbg_path"]).name),
                    "span_count": len(body_loc["spans"]),
                },
                "runs": [], "negative_cases": []}

    def check_family(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=True):
        return cr.check(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, set_mask, clear_mask,
                        seed_shadow=seed_shadow)

    def run_family_case(rom_bytes, folder, cue, label, pattern, regs, seed_shadow=True):
        rom, halt, a, x, y, p, sp, cr_low, cr_high = build_guest(
            rom_bytes, folder, reset, entry, label, pattern, regs, seed_shadow=seed_shadow)
        rows = execute_probe(probe, rom, cue)
        return check_family(label, rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=seed_shadow)

    with tempfile.TemporaryDirectory(prefix=f"pce-dev-{tmp_prefix}-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        failures = []
        for (name, cr_low, cr_high), regs, seeded in cases:
            try:
                evidence["runs"].append(run_family_case(
                    data, folder, cue, f"{label_prefix}-{name}", (cr_low, cr_high), regs,
                    seed_shadow=seeded))
            except ValueError as error:
                print(f"RED-RECORD {label_prefix}-{name}: {error}", flush=True)
                failures.append({"case": name, "error": str(error)})
        evidence["positive_failures"] = failures

        body_file_start = body_loc["body_file_start"]
        body_file_end = body_loc["body_file_end"]
        spans = body_loc["spans"]

        def run_mutant(name, old, new_bytes, case, seeded):
            (nlabel, cr_low, cr_high), regs, _ = case
            # Stage: mutant build
            try:
                mutant, meta = build_mutant(data, old, new_bytes, body_file_start, body_file_end, name, spans=spans)
            except MutantConstructionError as error:
                print(f"MUTANT CONSTRUCTION FAILURE: {name}: {error}", flush=True)
                failures.append({"mutant": name, "status": "CONSTRUCTION_FAILURE", "stage": "mutant_build", "error": str(error)})
                return
            # Stage: guest build
            try:
                rom, halt, a, x, y, p, sp, cr_low, cr_high = build_guest(
                    mutant, folder, reset, entry, f"mut-{label_prefix}-{name}", (cr_low, cr_high), regs, seed_shadow=seeded)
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
                check_family(f"mut-{name}", rows, halt, a, x, y, p, sp, cr_low, cr_high, seed_shadow=seeded)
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

        for name, old, new_bytes in mutants:
            (nlabel, cr_low, cr_high), regs, seeded = mutant_case
            run_mutant(name, old, new_bytes, mutant_case, seeded)
        for name, old, new_bytes in reject_mutants:
            (nlabel, cr_low, cr_high), regs, seeded = reject_mutant_case
            run_mutant(name, old, new_bytes, reject_mutant_case, seeded)
        if failures:
            print(json.dumps({"status": "RED", "failures": failures}, indent=2), flush=True)
            return 1
        print(json.dumps(evidence, indent=2), flush=True)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    return run_family(
        rom_path=args.rom, slot=SLOT, set_mask=SET_MASK, clear_mask=CLEAR_MASK,
        cases=CASES, mutants=MUTANTS, mutant_case=MUTANT_CASE,
        reject_mutants=REJECT_MUTANTS, reject_mutant_case=REJECT_MUTANT_CASE,
        label_prefix="dspon",
        scope="DEV ROM real-core run of project-own EX_DSPON, NOT System Card ABI compatibility",
        tmp_prefix="dspon")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT)
