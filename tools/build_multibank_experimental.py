"""Build the multibank experimental ROM (Issue #1021): slot $3F body moved to bank1."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
if __package__:
    from .build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                            load_slots, render_table, parse_dbg, verify_bank, verify_image,
                            source_provenance, override_code, decode,
                            _bounded_run, executable, DEPENDENCIES)
    from .multibank_link import (plan_banks, bank_image_offset,
                                 link_multibank_image, verify_physical_positions,
                                 summarize_bank, format_usage_report)
else:
    from build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                           load_slots, render_table, parse_dbg, verify_bank, verify_image,
                           source_provenance, override_code, decode,
                           _bounded_run, executable, DEPENDENCIES)
    from multibank_link import (plan_banks, bank_image_offset,
                                link_multibank_image, verify_physical_positions,
                                summarize_bank, format_usage_report)

PROFILE_ID = "multibank-experimental"
ROM_NAME = "dev-multibank-experimental-not-compatible.pce"
EXIT_OK, EXIT_ERROR = 0, 2

DISPATCHER_SRC = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"
FAR_CALL_INC = ROOT / "src" / "trampoline" / "far_call.inc"
BANK1_SRC = ROOT / "src" / "bank1" / "slot_3F_bank1.s"
BANK0_CFG = ROOT / "src" / "bank0.cfg"
BANK1_CFG = ROOT / "src" / "bank1.cfg"
MAP_FILE = ROOT / "spec" / "multibank_map.json"
BANK1_WINDOW_START = 0xC000
BANK1_WINDOW_END = 0xE000
OVERLAY_FLOOR = 0xE800
SLOT_POC = 0x3F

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
    'src/trampoline/far_call.inc',
    'src/bank1/slot_3F_bank1.s',
    'spec/multibank_map.json',
)
_HEX64 = frozenset('0123456789abcdef')
_OVERRIDE_KEY_RE = re.compile(r'^src/overrides/slot_[0-9A-Fa-f]{2}\.s$')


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

    Fail-closed input scope (T3): every include must resolve inside ROOT.
    Absolute host paths, `..` traversal, and out-of-scope files are refused
    here (build time) and again by verify_multibank_manifest (evidence time).
    """
    tracked = {f'src/overrides/{overrides_dict[i].name}': overrides_dict[i]
               for i in sorted(overrides_dict)}
    tracked['src/bank0.cfg'] = BANK0_CFG
    tracked['src/bank1.cfg'] = BANK1_CFG
    tracked['src/trampoline/multibank_dispatcher.s'] = DISPATCHER_SRC
    tracked['src/trampoline/far_call.inc'] = FAR_CALL_INC
    tracked['src/bank1/slot_3F_bank1.s'] = BANK1_SRC
    tracked['spec/multibank_map.json'] = MAP_FILE
    for path in sorted(includes):
        resolved = Path(path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
        try:
            rel = resolved.relative_to(ROOT.resolve())
        except ValueError:
            raise ValueError(f'multibank include out of scope (must resolve inside repo): {path!r}')
        if '..' in rel.parts:
            raise ValueError(f'multibank include traversal refused: {path!r}')
        key = f'include:{rel.as_posix()}'
        if '\\' in key or '..' in key:
            raise ValueError(f'multibank include key refused: {key!r}')
        tracked[key] = resolved
    return tracked


def _validate_multibank_key(key: str) -> str | None:
    """Classify a multibank_inputs_sha256 key, or return None when refused.

    Closed alphabet (T3, explicit branches only so `python -O` is safe):
    - REQUIRED_MULTIBANK_INPUTS (exact set, e.g. src/bank1.cfg);
    - `src/overrides/slot_XX.s` (2-hex slot, the normal override set minus $3F
      is the usual case, but any well-formed slot name is in-alphabet; the
      manifest-vs-disk hash check still applies);
    - `include:<rel>` where <rel> is a relative POSIX path inside the repo
      (no absolute path, no `..`, no backslash, no empty segment).
    Returns 'required' / 'override' / 'include', or None when the key is
    absolute, traversal, or otherwise out of scope.
    """
    if not isinstance(key, str) or not key:
        return None
    if '\\' in key:
        return None
    if key in REQUIRED_MULTIBANK_INPUTS:
        return 'required'
    if _OVERRIDE_KEY_RE.match(key):
        return 'override'
    if key.startswith('include:'):
        raw = key[len('include:'):]
        if not raw:
            return None
        if raw.startswith('/') or '\\' in raw or '..' in raw.split('/'):
            return None
        if '' in raw.split('/'):
            return None
        try:
            if Path(raw).is_absolute():
                return None
        except (OSError, ValueError):
            return None
        if '..' in Path(raw).parts:
            return None
        return 'include'
    return None


def _resolve_multibank_input(key: str) -> Path:
    """Resolve an already-validated key to a disk path inside ROOT.

    Call only after _validate_multibank_key(key) is not None. Include keys
    resolve as ROOT/<rel>; all other keys resolve as ROOT/<key>. Any path
    escaping ROOT (including via symlink-free lexical `..`, already rejected
    above, plus a resolve()-time containment check) raises ValueError.
    """
    if key.startswith('include:'):
        raw = key[len('include:'):]
        disk = ROOT / raw
    else:
        disk = ROOT / key
    try:
        resolved = disk.resolve()
        root_resolved = ROOT.resolve()
    except OSError as e:
        raise ValueError(f'multibank provenance input {key} unresolvable: {e}')
    try:
        resolved.relative_to(root_resolved)
    except ValueError:
        raise ValueError(f'multibank provenance input {key} escapes repo scope')
    return resolved


def verify_multibank_map(map_dict: dict) -> dict:
    """Fail-closed completeness check for spec/multibank_map.json (multi-API).

    Requires schema_version 1, the multibank-experimental profile marker,
    a non-empty slots table where every slot key is 2-hex and every entry
    declares bank/dispatcher/body/entry, and a banks table covering every
    referenced bank with role/window/mpr. Entry/window strings must parse.
    Returns the map dict. Raises ValueError on any gap (never assert).
    """
    if not isinstance(map_dict, dict):
        raise ValueError('multibank map is not a JSON object')
    if map_dict.get('schema_version') != 1:
        raise ValueError('multibank map schema_version != 1')
    if map_dict.get('profile') != PROFILE_ID:
        raise ValueError(f"multibank map profile {map_dict.get('profile')!r} != {PROFILE_ID!r}")
    slots = map_dict.get('slots')
    if not isinstance(slots, dict) or not slots:
        raise ValueError('multibank map slots is missing or empty')
    banks = map_dict.get('banks')
    if not isinstance(banks, dict) or not banks:
        raise ValueError('multibank map banks is missing or empty')
    for slot_key, entry in slots.items():
        if not isinstance(slot_key, str):
            raise ValueError(f'multibank map slot key not a string: {slot_key!r}')
        try:
            slot_num = int(slot_key, 16)
        except ValueError:
            raise ValueError(f'multibank map slot key not 2-hex: {slot_key!r}')
        if not (0x00 <= slot_num <= 0x50) or len(slot_key) != 2:
            raise ValueError(f'multibank map slot key out of range: {slot_key!r}')
        if not isinstance(entry, dict):
            raise ValueError(f'multibank map slot {slot_key} entry is not an object')
        for field in ('bank', 'dispatcher', 'body', 'entry'):
            if field not in entry:
                raise ValueError(f'multibank map slot {slot_key} missing {field}')
        if not isinstance(entry['bank'], int) or not (0 <= entry['bank'] <= 31):
            raise ValueError(f'multibank map slot {slot_key} bank invalid')
        for field in ('dispatcher', 'body', 'entry'):
            if not isinstance(entry[field], str) or not entry[field]:
                raise ValueError(f'multibank map slot {slot_key} {field} invalid')
        try:
            int(str(entry['entry']), 0)
        except ValueError:
            raise ValueError(f'multibank map slot {slot_key} entry address unreadable')
        bank_key = str(entry['bank'])
        if bank_key not in banks:
            raise ValueError(f'multibank map slot {slot_key} references unknown bank {bank_key}')
    for bank_key, bank in banks.items():
        if not isinstance(bank, dict):
            raise ValueError(f'multibank map bank {bank_key} is not an object')
        for field in ('role', 'window', 'mpr'):
            if field not in bank:
                raise ValueError(f'multibank map bank {bank_key} missing {field}')
        if not isinstance(bank['role'], str) or not bank['role']:
            raise ValueError(f'multibank map bank {bank_key} role invalid')
        if not isinstance(bank['window'], str) or '0x' not in bank['window']:
            raise ValueError(f'multibank map bank {bank_key} window invalid')
        if not isinstance(bank['mpr'], int) or not (0 <= bank['mpr'] <= 7):
            raise ValueError(f'multibank map bank {bank_key} mpr invalid')
    return map_dict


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
    - canonical git evidence required (T1): source_root_is_git_repo must be
      True, source_sha/source_tree 40-hex, working_tree_dirty False. Non-git
      manifests are refused as canonical evidence; non-git builds remain
      diagnostics-only and can never satisfy run provenance;
    - mode consistency (T2): manifest.mode == run_conditions.mode;
    - pinned cc65_revision plus real toolchain mapping (actual ca65/ld65
      strings report the pinned build ID; python/platform present);
    - variant_sources_sha256 must be None for canonical evidence
      (instrumented witness builds are never trusted; when present, values
      must still be well-formed 64-hex so diagnostics stay auditable, then
      the manifest is still refused);
    - per-bank SHA-256 (bank0_sha256/bank1_sha256) present and 64-hex;
    - multi-API completeness: spec/multibank_map.json on disk parses via
      verify_multibank_map and every map slot is listed in overridden_slots;
    - multibank_inputs_sha256 holds every REQUIRED_MULTIBANK_INPUTS key,
      every key is in the closed alphabet (T3: absolute/traversal/
      out-of-scope refused), every value is 64-hex, and every value matches
      the file on disk inside ROOT.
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
    if manifest.get('abi') != 'UNVERIFIED':
        raise ValueError('multibank manifest abi must stay UNVERIFIED')
    if manifest.get('cc65_revision') != DEPENDENCIES['cc65']['revision']:
        raise ValueError('multibank manifest cc65_revision is not the pinned revision')
    variant = manifest.get('variant_sources_sha256')
    if variant is not None:
        if not isinstance(variant, dict):
            raise ValueError('multibank manifest variant_sources_sha256 is malformed (not an object)')
        for vkey, vval in variant.items():
            if vkey not in ('dispatcher', 'body'):
                raise ValueError(f'multibank manifest variant key {vkey!r} invalid')
            if not _is_hex64(vval):
                raise ValueError(f'multibank manifest variant {vkey} is not 64-hex')
        raise ValueError('multibank manifest is a variant (instrumented) build, not trusted provenance')
    rom_sha = manifest.get('rom_sha256')
    if not _is_hex64(rom_sha):
        raise ValueError('multibank manifest rom_sha256 is missing or not 64-hex')
    for bank_field in ('bank0_sha256', 'bank1_sha256'):
        if not _is_hex64(manifest.get(bank_field)):
            raise ValueError(f'multibank manifest {bank_field} is missing or not 64-hex')
    # T1 canonical git evidence: non-git inputs are diagnostics-only, never evidence.
    if manifest.get('source_root_is_git_repo') is not True:
        raise ValueError('multibank manifest source_root_is_git_repo is not True (non-git inputs are diagnostics-only, not canonical evidence)')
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
    if not isinstance(run.get('platform'), str) or not run.get('platform'):
        raise ValueError('multibank manifest run_conditions.platform is missing')
    # T2 mode consistency: top-level mode and run_conditions.mode must agree.
    if manifest.get('mode') != run.get('mode'):
        raise ValueError('multibank manifest mode != run_conditions.mode (inconsistent)')
    recorded = manifest.get('multibank_inputs_sha256')
    if not isinstance(recorded, dict) or not recorded:
        raise ValueError('multibank manifest multibank_inputs_sha256 is missing or not an object')
    for key in REQUIRED_MULTIBANK_INPUTS:
        if key not in recorded:
            raise ValueError(f'multibank provenance missing required input {key}')
    for key, value in recorded.items():
        # T3 closed alphabet: absolute/traversal/out-of-scope keys refused
        # even when their hash would match disk.
        if _validate_multibank_key(key) is None:
            raise ValueError(f'multibank provenance key out of scope (absolute/traversal/unknown): {key!r}')
        if not _is_hex64(value):
            raise ValueError(f'multibank provenance {key} is not 64-hex (forged/malformed)')
    # Re-hash every recorded input from disk; any mismatch/missing file is refused.
    for key in sorted(recorded):
        disk = _resolve_multibank_input(key)
        try:
            actual = hashlib.sha256(disk.read_bytes()).hexdigest()
        except OSError as e:
            raise ValueError(f'multibank provenance input {key} unreadable: {e}')
        if actual != recorded[key]:
            raise ValueError(f'multibank provenance mismatch for {key}: manifest {recorded[key][:12]}.. != disk {actual[:12]}..')
    # Multi-API completeness: the on-disk map must parse and every mapped
    # slot must be listed in overridden_slots.
    try:
        map_dict = json.loads(MAP_FILE.read_text(encoding='utf-8'))
    except OSError as e:
        raise ValueError(f'multibank map unreadable: {e}')
    except ValueError as e:
        raise ValueError(f'multibank map is not valid JSON: {e}')
    verify_multibank_map(map_dict)
    overridden = manifest.get('overridden_slots')
    if not isinstance(overridden, list) or not all(isinstance(s, int) for s in overridden):
        raise ValueError('multibank manifest overridden_slots is missing or malformed')
    for slot_key in map_dict.get('slots', {}):
        try:
            slot_num = int(slot_key, 16)
        except ValueError:
            raise ValueError(f'multibank map slot key not 2-hex: {slot_key!r}')
        if slot_num not in overridden:
            raise ValueError(f'multibank manifest overridden_slots missing mapped slot {slot_key}')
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


def _run_ld65_for_bank(args: list, bank: int, deadline=None) -> None:
    """Run ld65 for one bank; map memory-area overflow to a hard ValueError."""
    try:
        _bounded_run(args, deadline=deadline, check=True,
                     capture_output=True, text=True)
    except subprocess.CalledProcessError as error:
        text = ((error.stderr or '') + (error.stdout or '')).lower()
        if 'overflow' in text:
            raise ValueError(
                f'bank {bank} overflow: linker memory area overflow; '
                f'code does not fit in one 8 KiB bank') from error
        raise


def verify_multibank(bank0: bytes, bank1: bytes, data: bytes, dbg: dict,
                     bank1_dbg: dict, overridden_set: set[int], deadline=None) -> None:
    """Fail-closed structural verification for the $3F PoC via the generic linker.

    PoC-specific body/dispatcher checks remain; image geometry (fixed 256 KiB,
    physical bank positions, padding of undeclared banks) is enforced through
    the generic linker in tools/multibank_link.py. Reuses verify_bank for the
    bank0 table/markers/vectors. Raises ValueError on any violation. Never
    relaxes normal DEV checks.
    """
    if len(data) != IMAGE_BYTES:
        raise ValueError(f'multibank image size {len(data)} != {IMAGE_BYTES}')
    if len(bank0) != BANK_BYTES:
        raise ValueError(f'bank0 size {len(bank0)} != {BANK_BYTES}')
    if len(bank1) != BANK_BYTES:
        raise ValueError(f'bank1 size {len(bank1)} != {BANK_BYTES}')
    # Generic linker: the declared slot->bank plan must be well-formed and
    # bank0 must never own a slot body (bodies live in extra banks only).
    _linked_map = json.loads(MAP_FILE.read_text(encoding='utf-8'))
    _plan = plan_banks(_linked_map)
    if sorted(s for slots in _plan.values() for s in slots) != [SLOT_POC]:
        raise ValueError('multibank map plan does not match the linked $3F PoC layout')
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
    # Generic linker: content-bound physical position verify. The ROM-total
    # image must embed exactly the same bank0/bank1 binaries that passed the
    # per-bank checks above (verify_bank on bank0, decode on bank1), at
    # bank*N file offsets; every other bank must remain all $FF padding.
    # Bank0 table/BOOT/VECTORS positioning is additionally pinned by
    # verify_bank above; this call pins the whole 256 KiB geometry and keeps
    # ROM-total vs per-bank verification consistent.
    verify_physical_positions(data, {0: bank0, 1: bank1})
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
    _run_ld65_for_bank([ld65, "-C", str(BANK0_CFG), "-o", str(first_bank),
                        "-m", str(output / "dev.map"), "-Ln", str(output / "dev.lbl"),
                        "--dbgfile", str(output / "dev.dbg"), *map(str, objs)],
                       0, deadline=deadline)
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
    _run_ld65_for_bank([ld65, "-C", str(BANK1_CFG), "-o", str(bank1_out),
                        "-m", str(output / "bank1.map"),
                        "--dbgfile", str(output / "bank1.dbg"), str(o1)],
                       1, deadline=deadline)
    bank1 = bank1_out.read_bytes()
    bank1_dbg = parse_dbg((output / "bank1.dbg").read_text(encoding="utf-8"))

    # Generic linker: assemble the fixed 256 KiB image with physical position
    # verify (bank N at file offset N*8KiB, undeclared banks $FF padding).
    # Byte-identical to the former bank0+bank1+$FF concatenation.
    target = output / ROM_NAME
    data = link_multibank_image({0: bank0, 1: bank1})
    verify_multibank(bank0, bank1, data, dbg, bank1_dbg, overridden_set, deadline=deadline)
    target.write_bytes(data)

    # Generic linker: per-bank placement + usage reporting (hard reject on
    # overflow; never wraps). Bank0 headroom is measured against the $E800
    # diagnostic overlay floor via the linked OVERRIDES extent.
    _ov_start, _ov_end = _overrides_extent(dbg)
    _bank_usage = [
        summarize_bank(0, dbg, "0xE000-0xFFFF", bank_image_offset(0),
                       extra_headroom=OVERLAY_FLOOR - _ov_end),
        summarize_bank(1, bank1_dbg, "0xC000-0xDFFF", bank_image_offset(1)),
    ]
    print(format_usage_report(_bank_usage))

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
                "bank0_sha256": hashlib.sha256(bytes(bank0)).hexdigest(),
                "bank1_sha256": hashlib.sha256(bytes(bank1)).hexdigest(),
                "cc65_revision": DEPENDENCIES["cc65"]["revision"],
                "bank_usage": _bank_usage,
                "linker": {"module": "tools/multibank_link.py", "banks": [0, 1]},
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
