"""Build the multibank experimental ROM (Issue #1021): slot $3F body moved to bank1."""
from __future__ import annotations
import argparse, hashlib, json, os, subprocess, sys, tempfile
from pathlib import Path
if __package__:
    from .build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                            load_slots, render_table, parse_dbg, verify_bank, verify_image,
                            source_provenance, override_code, decode, REL2,
                            _bounded_run, executable, DEPENDENCIES)
else:
    from build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                           load_slots, render_table, parse_dbg, verify_bank, verify_image,
                           source_provenance, override_code, decode, REL2,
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
NUM_BANKS = 32

# Minimal provenance unit for the multibank profile (Issue #1025, F-3).
# source_provenance() in build_rom.py only knows the single-bank inputs
# (boot.s, bank0.cfg, api_slots.json, overrides, includes). The multibank
# profile additionally links the bank1 body, the bank0 dispatcher, its own
# linker script and the slot->bank map, so those files must be tracked here.
# This helper is the single unit usable by multibank verification first;
# normal DEV provenance is unchanged (see build_rom.source_provenance).
REQUIRED_MULTIBANK_INPUTS = (
    'src/bank0.cfg',
    'src/bank1.cfg',
    'src/trampoline/multibank_dispatcher.s',
    'src/bank1/slot_3F_bank1.s',
    'spec/multibank_map.json',
)
_HEX64 = frozenset('0123456789abcdef')


def _is_hex64(value) -> bool:
    """Explicit 64-hex check (no assert: must survive `python -O`)."""
    if not isinstance(value, str) or len(value) != 64:
        return False
    for ch in value:
        if ch not in _HEX64:
            return False
    return True


def multibank_inputs(overrides_dict: dict, includes: frozenset = frozenset()):
    """Tracked source files for the multibank profile: overrides + bank1/dispatcher inputs.

    Returns {manifest_key: Path}. Covers the F-3 gap: bank1 body, bank1 cfg,
    dispatcher, bank0 cfg, the slot->bank map, plus every --create-dep include
    (as `include:...` keys, mirroring source_provenance). Callers hash the
    returned paths; verification re-hashes them fail-closed.
    """
    tracked = {f'src/overrides/{overrides_dict[i].name}': overrides_dict[i]
               for i in sorted(overrides_dict)}
    tracked['src/bank0.cfg'] = BANK0_CFG
    tracked['src/bank1.cfg'] = BANK1_CFG
    tracked['src/trampoline/multibank_dispatcher.s'] = DISPATCHER_SRC
    tracked['src/bank1/slot_3F_bank1.s'] = BANK1_SRC
    tracked['spec/multibank_map.json'] = MAP_FILE
    for path in sorted(includes):
        key = (f'include:{path.relative_to(ROOT)}'
               if path.is_relative_to(ROOT) else f'include:{path}')
        tracked[key] = path
    return tracked


def _actual_tool_versions(deadline=None) -> dict:
    """Actual assembler/linker version strings (complements pinned cc65_revision).

    Records what really ran (first line of `ca65 --version` / `ld65 --version`),
    not just the pinned revision string. Explicit checks only (no assert).
    """
    versions = {}
    for name in ('ca65', 'ld65'):
        tool = executable(name)
        proc = _bounded_run([tool, '--version'], deadline=deadline,
                            capture_output=True, text=True, check=True)
        combined = (proc.stdout + proc.stderr).strip()
        first = combined.splitlines()[0].strip() if combined else ''
        if not first:
            raise ValueError(f'{name} --version produced no output')
        versions[name] = first
    return versions


def _source_tree(deadline=None):
    """Git tree object for ROOT, or None when ROOT is not a repo top level."""
    from build_rom import _git as _git_fn  # local import: private helper, normal DEV unchanged
    top = _git_fn(ROOT, 'rev-parse', '--show-toplevel', deadline=deadline)
    if top is None:
        return None
    try:
        tracked = Path(top).resolve() == ROOT.resolve()
    except OSError:
        return None
    if not tracked:
        return None
    return _git_fn(ROOT, 'write-tree', deadline=deadline)


def verify_multibank_manifest(manifest: dict, deadline=None) -> dict:
    """Fail-closed provenance check for a multibank manifest. Returns the manifest.

    Rejects forged/missing/mismatched provenance with ValueError (never assert,
    so `python -O` cannot disable the gate). Checks:
    - manifest is a dict with the multibank profile/mode/status shape;
    - pinned cc65_revision, clean tree, 40-hex source_sha when git-tracked;
    - variant_sources_sha256 is None (instrumented witness builds are never
      trusted inputs and must not pass as provenance);
    - multibank_inputs_sha256 is present, holds every REQUIRED_MULTIBANK_INPUTS
      key, every value is 64-hex, and every value matches the file on disk.
    """
    if not isinstance(manifest, dict):
        raise ValueError('multibank manifest is not a JSON object')
    if manifest.get('profile') != PROFILE_ID:
        raise ValueError(f"multibank manifest profile {manifest.get('profile')!r} != {PROFILE_ID!r}")
    if manifest.get('mode') not in ('debug', 'release'):
        raise ValueError(f"multibank manifest mode {manifest.get('mode')!r} invalid")
    if manifest.get('status') != 'development-diagnostic-not-compatible-bios':
        raise ValueError('multibank manifest status is not the development diagnostic marker')
    if manifest.get('release_eligible') not in (None, False):
        raise ValueError('multibank manifest sets release_eligible (never provable here)')
    if manifest.get('cc65_revision') != DEPENDENCIES['cc65']['revision']:
        raise ValueError('multibank manifest cc65_revision is not the pinned revision')
    if manifest.get('variant_sources_sha256') is not None:
        raise ValueError('multibank manifest is a variant (instrumented) build, not trusted provenance')
    rom_sha = manifest.get('rom_sha256')
    if not _is_hex64(rom_sha):
        raise ValueError('multibank manifest rom_sha256 is missing or not 64-hex')
    if manifest.get('source_root_is_git_repo'):
        source_sha = manifest.get('source_sha')
        if not isinstance(source_sha, str) or len(source_sha) != 40:
            raise ValueError('multibank manifest source_sha is missing or not a full commit SHA')
        try:
            int(source_sha, 16)
        except ValueError:
            raise ValueError('multibank manifest source_sha is not hex')
        if manifest.get('working_tree_dirty') is not False:
            raise ValueError('multibank manifest working_tree_dirty is not false (unclean tree)')
        tree = manifest.get('source_tree')
        if not isinstance(tree, str) or len(tree) != 40:
            raise ValueError('multibank manifest source_tree is missing or not a full tree SHA')
        try:
            int(tree, 16)
        except ValueError:
            raise ValueError('multibank manifest source_tree is not hex')
    versions = manifest.get('tool_versions')
    if not isinstance(versions, dict):
        raise ValueError('multibank manifest tool_versions is missing or not an object')
    for tool_name in ('ca65', 'ld65'):
        text = versions.get(tool_name)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f'multibank manifest tool_versions[{tool_name}] is missing')
        if DEPENDENCIES['cc65']['revision'][:9] not in text:
            raise ValueError(f'multibank manifest tool_versions[{tool_name}] does not report the pinned cc65 build ID')
    run = manifest.get('run_conditions')
    if not isinstance(run, dict):
        raise ValueError('multibank manifest run_conditions is missing or not an object')
    if run.get('mode') not in ('debug', 'release'):
        raise ValueError('multibank manifest run_conditions.mode invalid')
    if run.get('profile') != PROFILE_ID:
        raise ValueError('multibank manifest run_conditions.profile mismatch')
    if not isinstance(run.get('python'), str) or not run.get('python'):
        raise ValueError('multibank manifest run_conditions.python is missing')
    recorded = manifest.get('multibank_inputs_sha256')
    if not isinstance(recorded, dict) or not recorded:
        raise ValueError('multibank manifest multibank_inputs_sha256 is missing or not an object')
    for key in REQUIRED_MULTIBANK_INPUTS:
        if key not in recorded:
            raise ValueError(f'multibank provenance missing required input {key}')
    for key, value in recorded.items():
        if not _is_hex64(value):
            raise ValueError(f'multibank provenance {key} is not 64-hex (forged/malformed)')
    # Re-hash every recorded input from disk; any mismatch/missing file is refused.
    for key in sorted(recorded):
        if key.startswith('include:'):
            raw = key[len('include:'):]
            disk = (ROOT / raw) if not Path(raw).is_absolute() else Path(raw)
        else:
            disk = ROOT / key
        try:
            actual = hashlib.sha256(disk.read_bytes()).hexdigest()
        except OSError as e:
            raise ValueError(f'multibank provenance input {key} unreadable: {e}')
        if actual != recorded[key]:
            raise ValueError(f'multibank provenance mismatch for {key}: manifest {recorded[key][:12]}.. != disk {actual[:12]}..')
    return manifest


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


def _parse_hex_int(text, what: str) -> int:
    """Parse a `0x...` address literal, fail-closed (never assert, never bare int())."""
    if not isinstance(text, str):
        raise ValueError(f'multibank map {what} is not a string: {text!r}')
    s = text.strip()
    if not (s.startswith('0x') or s.startswith('0X')):
        raise ValueError(f'multibank map {what} {text!r} is not a 0x address')
    try:
        value = int(s, 16)
    except ValueError:
        raise ValueError(f'multibank map {what} {text!r} is not hex')
    if not (0 <= value <= 0xFFFF):
        raise ValueError(f'multibank map {what} {text!r} out of range')
    return value


def _parse_window(text, what: str) -> tuple[int, int]:
    """Parse a `"0xSTART-0xEND"` CPU window into (start, end_exclusive)."""
    if not isinstance(text, str) or '-' not in text:
        raise ValueError(f'multibank map {what} window {text!r} is not START-END')
    first, _, last = text.partition('-')
    start = _parse_hex_int(first.strip(), f'{what} window start')
    end_incl = _parse_hex_int(last.strip(), f'{what} window end')
    if not (start < end_incl + 1 <= 0x10000):
        raise ValueError(f'multibank map {what} window {text!r} out of range')
    return start, end_incl + 1


def _normalize_bank_ref(ref, what: str) -> int:
    """Accept a bank reference as int, `"1"`, or `"bank1"`; return the physical bank."""
    if isinstance(ref, int) and not isinstance(ref, bool):
        bank = ref
    elif isinstance(ref, str):
        s = ref.strip().lower()
        if s.startswith('bank'):
            s = s[len('bank'):]
        try:
            bank = int(s, 10)
        except ValueError:
            raise ValueError(f'multibank map {what} bank ref {ref!r} is not a bank number')
    else:
        raise ValueError(f'multibank map {what} bank ref {ref!r} is not a bank number')
    if not (0 <= bank < NUM_BANKS):
        raise ValueError(f'multibank map {what} bank {bank} out of range 0-{NUM_BANKS - 1}')
    return bank


def _parse_slot_key(key) -> int:
    """Slot keys are canonical two-digit hex (`"3F"`); value must be an API slot."""
    if not isinstance(key, str) or len(key) != 2:
        raise ValueError(f'multibank map slot key {key!r} is not two-digit hex')
    for ch in key:
        if ch not in '0123456789ABCDEFabcdef':
            raise ValueError(f'multibank map slot key {key!r} is not two-digit hex')
    slot = int(key, 16)
    if not (0x00 <= slot <= LAST_SLOT):
        raise ValueError(f'multibank map slot ${slot:02X} out of range 0x00-0x{LAST_SLOT:02X}')
    return slot


def load_multibank_map(map_path=None) -> dict:
    """Fail-closed ledger load: slot-physical bank, table-dispatcher, dispatcher-body,
    logical-physical consistency, and shared-routine refs.

    Returns `{'slots': {slot: {...}}, 'banks': {bank: {...}}, 'shared_bank0': [...]}`.
    Every malformed/missing/undeclared/out-of-range/oversize/mismatched record
    raises ValueError (never assert, so `python -O` cannot disable the gate).
    `map_path=None` reads the live MAP_FILE global (monkeypatchable in tests).
    """
    path = MAP_FILE if map_path is None else Path(map_path)
    try:
        raw_text = Path(path).read_text(encoding='utf-8')
    except OSError as e:
        raise ValueError(f'multibank map missing/unreadable at {path}: {e}')
    try:
        m = json.loads(raw_text)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f'multibank map is not valid JSON: {e}')
    if not isinstance(m, dict):
        raise ValueError('multibank map root is not an object')
    if m.get('schema_version') != 1:
        raise ValueError('multibank map schema_version != 1')
    if m.get('profile') != PROFILE_ID:
        raise ValueError(f"multibank map profile {m.get('profile')!r} != {PROFILE_ID!r}")
    raw_banks = m.get('banks')
    if not isinstance(raw_banks, dict) or not raw_banks:
        raise ValueError('multibank map banks missing or empty')
    banks: dict[int, dict] = {}
    for key, spec in raw_banks.items():
        if not isinstance(key, str):
            raise ValueError(f'multibank map bank key {key!r} is not a string')
        try:
            bank = int(key, 10)
        except ValueError:
            raise ValueError(f'multibank map bank key {key!r} is not a decimal bank number')
        if not (0 <= bank < NUM_BANKS):
            raise ValueError(f'multibank map bank {bank} out of range 0-{NUM_BANKS - 1}')
        if bank in banks:
            raise ValueError(f'multibank map duplicate bank {bank}')
        if not isinstance(spec, dict):
            raise ValueError(f'multibank map bank {bank} spec is not an object')
        role = spec.get('role')
        if not isinstance(role, str) or not role:
            raise ValueError(f'multibank map bank {bank} role missing')
        wstart, wend = _parse_window(spec.get('window'), f'bank {bank}')
        if wend - wstart != BANK_BYTES:
            raise ValueError(f'multibank map bank {bank} window size {wend - wstart} '
                             f'!= BANK_BYTES {BANK_BYTES} (oversize/out-of-range)')
        mpr = spec.get('mpr')
        if isinstance(mpr, bool) or not isinstance(mpr, int) or not (0 <= mpr <= 7):
            raise ValueError(f'multibank map bank {bank} mpr {mpr!r} out of range 0-7')
        banks[bank] = {'role': role, 'window_start': wstart, 'window_end': wend, 'mpr': mpr}
    if 0 not in banks:
        raise ValueError('multibank map declares no bank0 common bank')
    if banks[0]['window_start'] != FIRST_ENTRY:
        raise ValueError('multibank map bank0 window must start at the API table '
                         f'${FIRST_ENTRY:04X} (logical-physical mismatch)')
    if banks[0]['mpr'] != 7:
        raise ValueError('multibank map bank0 mpr must be 7 (logical-physical mismatch)')
    # Body windows must sit strictly below the bank0 table window (no overlap).
    for bank, spec in sorted(banks.items()):
        if bank == 0:
            continue
        if not (spec['window_end'] <= FIRST_ENTRY):
            raise ValueError(f'multibank map bank {bank} window overlaps bank0 table window')
    raw_slots = m.get('slots')
    if not isinstance(raw_slots, dict) or not raw_slots:
        raise ValueError('multibank map slots missing or empty')
    slots: dict[int, dict] = {}
    for key, spec in raw_slots.items():
        slot = _parse_slot_key(key)
        if slot in slots:
            raise ValueError(f'multibank map duplicate slot ${slot:02X}')
        if not isinstance(spec, dict):
            raise ValueError(f'multibank map slot ${slot:02X} spec is not an object')
        bank = _normalize_bank_ref(spec.get('bank'), f'slot ${slot:02X}')
        if bank not in banks:
            raise ValueError(f'multibank map slot ${slot:02X} uses undeclared bank {bank}')
        disp_bank = _normalize_bank_ref(spec.get('dispatcher'), f'slot ${slot:02X} dispatcher')
        if disp_bank not in banks:
            raise ValueError(f'multibank map slot ${slot:02X} dispatcher uses undeclared bank')
        if disp_bank != 0:
            raise ValueError(f'multibank map slot ${slot:02X} dispatcher must live in bank0')
        body_bank = _normalize_bank_ref(spec.get('body'), f'slot ${slot:02X} body')
        if body_bank not in banks:
            raise ValueError(f'multibank map slot ${slot:02X} body uses undeclared bank')
        if body_bank != bank:
            raise ValueError(f'multibank map slot ${slot:02X} body bank {body_bank} '
                             f'!= slot bank {bank} (mismatched body)')
        entry = _parse_hex_int(spec.get('entry'), f'slot ${slot:02X} entry')
        want_entry = FIRST_ENTRY + 3 * slot
        if entry != want_entry:
            raise ValueError(f'multibank map slot ${slot:02X} entry ${entry:04X} '
                             f'!= table address ${want_entry:04X} (wrong entry)')
        raw_start = spec.get('body_start')
        if raw_start is None:
            # Back-compat: a missing body_start defaults to the bank window start.
            body_start = banks[bank]['window_start']
        else:
            body_start = _parse_hex_int(raw_start, f'slot ${slot:02X} body_start')
        wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
        if not (wstart <= body_start < wend):
            raise ValueError(f'multibank map slot ${slot:02X} body_start ${body_start:04X} '
                             f'outside bank{bank} window (mismatched body)')
        slots[slot] = {'bank': bank, 'dispatcher_bank': disp_bank, 'body_bank': body_bank,
                       'entry': entry, 'body_start': body_start}
    raw_shared = m.get('shared_routines', {})
    if raw_shared is None:
        raw_shared = {}
    if not isinstance(raw_shared, dict):
        raise ValueError('multibank map shared_routines is not an object')
    shared_bank0: list[int] = []
    for key, addrs in raw_shared.items():
        bank = _normalize_bank_ref(key, 'shared_routines')
        if bank not in banks:
            raise ValueError(f'multibank map shared_routines uses undeclared bank {bank}')
        if not isinstance(addrs, list):
            raise ValueError(f'multibank map shared_routines bank{bank} is not a list')
        wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
        for addr in addrs:
            value = _parse_hex_int(addr, f'shared_routines bank{bank}')
            if not (wstart <= value < wend):
                raise ValueError(f'multibank map shared_routines bank{bank} '
                                 f'${value:04X} outside bank window (out-of-range)')
            if bank == 0:
                if value in shared_bank0:
                    raise ValueError(f'multibank map duplicate shared_routines bank0 '
                                     f'${value:04X}')
                shared_bank0.append(value)
            else:
                raise ValueError('multibank map shared_routines only supports bank0 '
                                 'in this profile')
    return {'slots': slots, 'banks': banks, 'shared_bank0': sorted(shared_bank0), 'raw': m}


def _dispatcher_spans_for(dbg, slot: int) -> list[tuple[int, int]]:
    """(address, size) of dispatcher instructions for slot `slot` (module `slot_XX.o`)."""
    want = f'slot_{slot:02X}.o'.lower()
    mods = {m['id'] for m in dbg.get('mod', []) if Path(m['name']).name.lower() == want}
    if not mods:
        raise ValueError(f'dispatcher for slot ${slot:02X} missing from bank0 debug info '
                         f'(undeclared slot object {want})')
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


def _dispatcher_spans(dbg) -> list[tuple[int, int]]:
    """(address, size) of instructions assembled from multibank_dispatcher.s."""
    return _dispatcher_spans_for(dbg, SLOT_POC)


def _body_spans_for(bank_dbg, slot: int) -> list[tuple[int, int]]:
    """(address, size) of body instructions for slot `slot`.

    Matches the bank object whose module name carries the slot hex
    (`slot_XX_bank1.o`, `slot_XX.o`); rejects bodies emitting outside CODE.
    """
    frag = f'{slot:02X}'.lower()
    mods = {m['id'] for m in bank_dbg.get('mod', [])
            if frag in Path(m['name']).name.lower()}
    if not mods:
        raise ValueError(f'body for slot ${slot:02X} missing from bank debug info (mismatched body)')
    files = {f['id'] for f in bank_dbg.get('file', []) if f.get('mod') in mods}
    segs = {s['id']: s for s in bank_dbg.get('seg', [])}
    spans = {s['id']: s for s in bank_dbg.get('span', [])}
    found = set()
    for line in bank_dbg.get('line', []):
        if line.get('file') not in files:
            continue
        for sid in filter(None, line.get('span', '').split('+')):
            span = spans[sid]
            if 'type' in span:
                continue
            seg = segs[span['seg']]
            if seg['name'] != 'CODE':
                raise ValueError(f'slot ${slot:02X} body emits code outside CODE')
            found.add((int(seg['start'], 0) + int(span['start']), int(span['size'])))
    return sorted(found)


def _bank1_spans(bank1_dbg) -> list[tuple[int, int]]:
    """(address, size) of instructions assembled from slot_3F_bank1.o."""
    return _body_spans_for(bank1_dbg, SLOT_POC)


def _verify_dispatcher_slot(bank0: bytes, dbg: dict, slot: int, entry: int,
                          body_start: int, deadline=None) -> None:
    """Per-slot API table-dispatcher and dispatcher-body checks (fail-closed)."""
    labels = {s['name']: int(s['val'], 0) for s in dbg.get('sym', [])
              if s.get('type') == 'lab' and 'val' in s}
    want_entry = FIRST_ENTRY + 3 * slot
    if entry != want_entry:
        raise ValueError(f'${slot:02X} map entry ${entry:04X} != table address '
                         f'${want_entry:04X} (wrong entry)')
    name = f'api_slot_{slot:02X}'
    disp = labels.get(name)
    if disp is None:
        raise ValueError(f'dispatcher label {name} missing from bank0 debug info')
    off = entry - FIRST_ENTRY
    table_entry = bank0[off + 1] | (bank0[off + 2] << 8)
    if table_entry != disp:
        raise ValueError(f'${slot:02X} table JMP ${table_entry:04X} != dispatcher ${disp:04X} '
                         f'(wrong entry)')
    if not (0xE100 <= disp < OVERLAY_FLOOR):
        raise ValueError(f'slot ${slot:02X} dispatcher ${disp:04X} outside bank0 '
                         f'body / overlay floor (out-of-range)')
    # Dispatcher must contain exactly one JSR to the declared body_start on an
    # instruction boundary, and no JSR/JMP outside the bank0 body or body_start.
    spans = _dispatcher_spans_for(dbg, slot)
    if not spans:
        raise ValueError(f'slot ${slot:02X} dispatcher contains no code')
    jsr_body = 0
    for address, size in spans:
        raw = bytes(bank0[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'instruction boundary mismatch')
        target = None
        if mnemonic == 'jsr' and not operand.startswith('('):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic == 'jmp' and not operand.startswith('('):
            target = raw[1] | (raw[2] << 8)
        if target is not None:
            if target == body_start:
                if mnemonic == 'jsr':
                    jsr_body += 1
                else:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'JMP to body ${target:04X} (must be JSR)')
            elif not (FIRST_ENTRY <= target < 0xFFF6):
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X} outside bank0 body '
                                 '(bad cross-bank call)')
    if jsr_body != 1:
        raise ValueError(f'slot ${slot:02X} dispatcher must contain exactly one '
                         f'JSR ${body_start:04X}, found {jsr_body} (mismatched body)')


def _verify_body_slot(bank_bytes: bytes, bank_dbg: dict, slot: int, bank: int,
                    body_start: int, shared_bank0: list[int], deadline=None) -> None:
    """Per-slot body checks: label, bounds, decode, cross-bank calls, shared refs."""
    wstart = body_start - (body_start % BANK_BYTES) if False else None  # placeholder guard
    del wstart
    b1labels = {s['name']: int(s['val'], 0) for s in bank_dbg.get('sym', [])
                if s.get('type') == 'lab' and 'val' in s}
    name = f'api_slot_{slot:02X}'
    body = b1labels.get(name)
    if body != body_start:
        got = f'${body:04X}' if isinstance(body, int) else 'missing'
        raise ValueError(f'slot ${slot:02X} body label {got} != map body_start '
                         f'${body_start:04X} (mismatched body)')
    spans = _body_spans_for(bank_dbg, slot)
    if not spans:
        raise ValueError(f'slot ${slot:02X} body contains no code (mismatched body)')
    # Byte offset inside the physical bank image: the image base is the bank
    # window start, recovered from the linked CODE segment (identical for all
    # spans of this bank).
    code_starts = sorted({int(s['start'], 0) for s in bank_dbg.get('seg', [])
                          if s.get('name') == 'CODE'})
    if not code_starts:
        raise ValueError(f'slot ${slot:02X} bank{bank} has no CODE segment')
    img_base = code_starts[0]
    for address, size in spans:
        if not (img_base <= address < img_base + BANK_BYTES):
            raise ValueError(f'slot ${slot:02X} body ${address:04X} outside '
                             f'bank{bank} window ${img_base:04X} (out-of-range)')
        raw = bytes(bank_bytes[address - img_base:address - img_base + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: '
                             'instruction boundary mismatch')
        if mnemonic in ('tia', 'tdd', 'tii', 'tin', 'tai'):
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: T-consuming '
                             f'{mnemonic} (T=1 out of contract)')
        target = None
        if mnemonic in ('jmp', 'jsr') and not operand.startswith('('):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
        if target is None:
            continue
        if img_base <= target < img_base + BANK_BYTES:
            continue  # intra-bank call/branch: allowed
        if FIRST_ENTRY <= target < 0x10000:
            # Cross-bank call into bank0: only a declared shared routine.
            if target not in shared_bank0:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X}: undeclared shared-routine '
                                 'ref (bad cross-bank call)')
            continue
        raise ValueError(f'slot ${slot:02X} body ${address:04X} {mnemonic.upper()} '
                         f'${target:04X} outside bank windows (bad cross-bank call)')


def verify_multibank(bank0: bytes, bank1: bytes, data: bytes, dbg: dict,
                     bank1_dbg: dict, overridden_set: set[int], deadline=None,
                     map_path=None) -> None:
    """Map-driven structural verification (multi-slot ledger; not a generic linker).

    Reuses verify_bank for the bank0 table/markers/vectors; enforces the four
    ledger consistencies for every mapped slot: slot-physical bank,
    API table-dispatcher, dispatcher-body, and logical-physical windows.
    Rejects undeclared banks/slots, out-of-range/oversize records, bad
    cross-bank calls, and undeclared shared-routine refs; covers all 32 ROM
    banks. Raises ValueError on any violation. Never relaxes normal DEV checks.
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
    # Ledger first: missing/unreadable map is refused before any layout check.
    ledger = load_multibank_map(map_path)
    slots = ledger['slots']
    banks = ledger['banks']
    shared_bank0 = ledger['shared_bank0']
    # Declared-slot coverage: every mapped slot must be a built override.
    if not isinstance(overridden_set, set):
        try:
            overridden_set = set(overridden_set)
        except TypeError:
            raise ValueError('overridden_set is not a set of slots')
    for slot in sorted(slots):
        if slot not in overridden_set:
            raise ValueError(f'map slot ${slot:02X} is not a built override (undeclared slot)')
    # Image coverage: the two built banks must match the image prefix; every
    # declared bank beyond the built {0, 1} is refused (no silent unbuilt bank);
    # every undeclared physical bank must remain all padding.
    if bytes(data[:BANK_BYTES]) != bytes(bank0):
        raise ValueError('image bank0 does not match linked bank0 (logical-physical mismatch)')
    if bytes(data[BANK_BYTES:2 * BANK_BYTES]) != bytes(bank1):
        raise ValueError('image bank1 does not match linked bank1 (logical-physical mismatch)')
    for bank in sorted(banks):
        if bank not in (0, 1):
            raise ValueError(f'map declares bank{bank} with no built image '
                             '(undeclared/unbuilt bank)')
    for i in range(NUM_BANKS):
        if i in banks:
            continue
        seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
        if seg != b'\xFF' * BANK_BYTES:
            raise ValueError(f'bank{i} not all padding')
    # Bank1 must carry real linked code (not padding) when any slot maps to it.
    if any(spec['bank'] == 1 for spec in slots.values()):
        if bank1 == b'\xFF' * BANK_BYTES:
            raise ValueError('bank1 is all padding (no code linked)')
        if bank1[0] == 0xFF:
            raise ValueError('bank1 entry is padding, not linked code')
    # Per-slot ledger enforcement.
    for slot in sorted(slots):
        spec = slots[slot]
        bank = spec['bank']
        if bank == 1:
            bank_bytes, bank_dbg = bank1, bank1_dbg
        else:
            raise ValueError(f'map slot ${slot:02X} bank{bank} has no built image '
                             '(undeclared/unbuilt bank)')
        _verify_dispatcher_slot(bank0, dbg, slot, spec['entry'], spec['body_start'],
                                deadline=deadline)
        _verify_body_slot(bank_bytes, bank_dbg, slot, bank, spec['body_start'],
                          shared_bank0, deadline=deadline)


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

    prov_inputs = multibank_inputs(ov, frozenset(includes))
    manifest = {**source_provenance(ROOT, ov, frozenset(includes), deadline=deadline),
                "status": "development-diagnostic-not-compatible-bios",
                "mode": mode, "profile": PROFILE_ID,
                "multibank_inputs_sha256": {n: hashlib.sha256(Path(p).read_bytes()).hexdigest()
                                            for n, p in sorted(prov_inputs.items())},
                "source_tree": _source_tree(deadline=deadline),
                "tool_versions": _actual_tool_versions(deadline=deadline),
                "run_conditions": {"mode": mode, "profile": PROFILE_ID,
                                   "python": sys.version.split()[0],
                                   "platform": sys.platform},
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
