"""Build the multibank experimental ROM (Issue #1021): slot $3F body moved to bank1."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys, tempfile
from pathlib import Path
if __package__:
    from .build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                            load_slots, render_table, parse_dbg, verify_bank, verify_image,
                            source_provenance, override_code, decode, REL2,
                            _bounded_run, executable, DEPENDENCIES)
    from .multibank_link import (plan_banks, bank_image_offset,
                                 link_multibank_image, verify_physical_positions,
                                 summarize_bank, format_usage_report)
else:
    from build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                           load_slots, render_table, parse_dbg, verify_bank, verify_image,
                           source_provenance, override_code, decode, REL2,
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
    # MPR number vs logical window: MPRn maps exactly 8 KiB at n*$2000, so a
    # declared window must start at mpr*$2000 (MPR6 <-> $C000, MPR7 <-> $E000).
    # A bare 0-7 range check is not enough: it accepts a ledger whose MPR
    # disagrees with its window while the linked image stays put.
    for bank, spec in sorted(banks.items()):
        want_start = spec['mpr'] * 0x2000
        if spec['window_start'] != want_start:
            raise ValueError(f"multibank map bank {bank} window "
                             f"${spec['window_start']:04X} != MPR{spec['mpr']} window "
                             f"${want_start:04X} (MPR/window mismatch)")
    if len({spec['mpr'] for spec in banks.values()}) != len(banks):
        raise ValueError('multibank map assigns the same MPR to two banks')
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


def _instruction_starts(dbg: dict) -> set[int]:
    """Every linked instruction address in `dbg` (all segments, fail-closed).

    Built from ld65 line spans (data spans carry a type and are skipped),
    exactly like the per-module collectors below. A jump target is allowed
    only if it lands on one of these addresses: padding, data and
    mid-instruction bytes are never valid targets. Malformed records raise
    ValueError (never KeyError/AttributeError, never assert).
    """
    if not isinstance(dbg, dict):
        raise ValueError('debug info is not an object')
    segs = {s['id']: s for s in dbg.get('seg', [])
            if isinstance(s, dict) and 'id' in s}
    spans = {s['id']: s for s in dbg.get('span', [])
             if isinstance(s, dict) and 'id' in s}
    if not segs or not spans:
        raise ValueError('debug info has no segments/spans')
    starts = set()
    for line in dbg.get('line', []):
        if not isinstance(line, dict):
            raise ValueError('debug info line record is not an object')
        for sid in filter(None, str(line.get('span') or '').split('+')):
            span = spans.get(sid)
            if span is None:
                raise ValueError(f'debug info span {sid!r} missing')
            if 'type' in span:
                continue
            seg = segs.get(span.get('seg'))
            if seg is None:
                raise ValueError(f'debug info segment for span {sid!r} missing')
            try:
                starts.add(int(seg['start'], 0) + int(span['start']))
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f'debug info address malformed: {e}')
    if not starts:
        raise ValueError('debug info contains no instructions')
    return starts


def _span_sizes(dbg: dict) -> dict[int, int]:
    """{instruction address: size} for every linked instruction in `dbg`."""
    if not isinstance(dbg, dict):
        raise ValueError('debug info is not an object')
    segs = {s['id']: s for s in dbg.get('seg', [])
            if isinstance(s, dict) and 'id' in s}
    spans = {s['id']: s for s in dbg.get('span', [])
             if isinstance(s, dict) and 'id' in s}
    found: dict[int, int] = {}
    for line in dbg.get('line', []):
        if not isinstance(line, dict):
            raise ValueError('debug info line record is not an object')
        for sid in filter(None, str(line.get('span') or '').split('+')):
            span = spans.get(sid)
            if span is None:
                raise ValueError(f'debug info span {sid!r} missing')
            if 'type' in span:
                continue
            seg = segs.get(span.get('seg'))
            if seg is None:
                raise ValueError(f'debug info segment for span {sid!r} missing')
            try:
                addr = int(seg['start'], 0) + int(span['start'])
                size = int(span['size'])
            except (KeyError, TypeError, ValueError) as e:
                raise ValueError(f'debug info address malformed: {e}')
            if not (size > 0):
                raise ValueError(f'debug info span {sid!r} has no size')
            found[addr] = size
    if not found:
        raise ValueError('debug info contains no instructions')
    return found


def _target_kind(span_sizes: dict[int, int], target: int) -> str:
    """Classify an invalid jump target: inside a linked instruction
    (mid-instruction) or anywhere else (padding/data)."""
    for addr, size in span_sizes.items():
        if addr < target < addr + size:
            return 'mid-instruction jump'
    return 'padding-target jump'


def _bank0_valid_targets(bank0: bytes, dbg: dict) -> set[int]:
    """Allowed direct-transfer targets inside bank0 (mirrors verify_overrides).

    Linked instruction starts, plus the linked API-table JMP targets and the
    table slot addresses themselves. Anything else in the bank0 range is
    padding, data or mid-instruction and is refused. `bank0` is the linked
    bank0 image (table bytes are read from it, not from the ledger).
    """
    valid = set(_instruction_starts(dbg))
    for i in range(LAST_SLOT + 1):
        if bank0[3 * i] != 0x4C:
            raise ValueError(f'API ${i:02X} at ${FIRST_ENTRY + 3 * i:04X} is not JMP abs')
        valid.add(bank0[3 * i + 1] | (bank0[3 * i + 2] << 8))
        valid.add(FIRST_ENTRY + 3 * i)
    return valid


def _parse_lda_imm(operand: str):
    """Immediate operand `#$BB` -> int, anything else -> None."""
    if isinstance(operand, str) and operand.startswith('#$'):
        try:
            return int(operand[2:], 16)
        except ValueError:
            return None
    return None


def _parse_tam_reg(operand: str) -> int:
    """MPR register selected by a tam/tma operand (da65 renders `tam6` as
    mnemonic tam with operand `#$40`).

    The operand byte is a single-bit mask (ca65: tam0->$01 ... tam6->$40,
    tam7->$80). Returns the register number (0-7). Anything else is
    malformed and refused fail-closed: an unrecognized MPR encoding must
    never pass as a verified switch."""
    if not (isinstance(operand, str) and operand.startswith('#$')):
        raise ValueError(f'MPR transfer operand {operand!r} is not an immediate')
    try:
        value = int(operand[2:], 16)
    except ValueError:
        raise ValueError(f'MPR transfer operand {operand!r} is not hex')
    if value not in (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80):
        raise ValueError(f'MPR transfer operand {operand!r} is not a single MPR')
    return value.bit_length() - 1


def _verify_dispatcher_slot(bank0: bytes, dbg: dict, slot: int, entry: int,
                          body_start: int, bank: int, banks: dict,
                          deadline=None) -> None:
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
    # instruction boundary, and the JSR must execute while the contract target
    # bank is active in the contract MPR (W5-03: no independent counting).
    # Every direct transfer must land on a linked bank0 instruction (or table
    # address); indirect JMP/JSR is unjustified in this profile and rejected.
    # TAM is only valid for the contract MPR: immediate `lda #bank; tam`
    # switches must name a declared bank whose ledger MPR matches; a dynamic
    # TAM (no immediate lda) is accepted only as a restore to the contract MPR.
    #
    # W5-03 ordering proof is straight-line-only by construction: the scan
    # walks dispatcher spans in address order and tracks MPR state linearly.
    # Any control-flow instruction that breaks straight-line execution makes
    # that scan unsound, so it is rejected fail-closed. The only allowed
    # exceptions are the single JSR to body_start and a terminal RTS (final
    # dispatcher span).
    spans = _dispatcher_spans_for(dbg, slot)
    if not spans:
        raise ValueError(f'slot ${slot:02X} dispatcher contains no code')
    if disp not in {a for a, _ in spans}:
        raise ValueError(f'slot ${slot:02X} dispatcher entry ${disp:04X} is not '
                         'an instruction boundary')
    valid = _bank0_valid_targets(bank0, dbg)
    bank0_spans = _span_sizes(dbg)
    jsr_body = 0
    tam_switches = 0
    target_bank_active = False
    contract_mpr = banks[bank]['mpr']
    prev = (None, None)
    last_span = spans[-1]
    for address, size in spans:
        raw = bytes(bank0[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'instruction boundary mismatch')
        if mnemonic == 'tam':
            reg = _parse_tam_reg(operand)
            if reg != contract_mpr:
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 f'TAM targets MPR{reg}, contract MPR{contract_mpr} '
                                 '(invalid MPR op, dispatcher bank-target mismatch)')
            imm = _parse_lda_imm(prev[1]) if prev[0] == 'lda' else None
            if imm is not None:
                if imm not in banks:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'switches to undeclared bank{imm} '
                                     '(dispatcher bank-target mismatch)')
                if banks[imm]['mpr'] != reg:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'switches to bank{imm} via MPR{reg}, ledger says '
                                     f"MPR{banks[imm]['mpr']} "
                                     '(dispatcher bank-target mismatch)')
                if imm == bank:
                    tam_switches += 1
                    target_bank_active = True
                else:
                    target_bank_active = False
            else:
                # Dynamic TAM restore: value not statically proven, but the
                # restore must target the contract MPR (W5-03).
                target_bank_active = False
            prev = (mnemonic, operand)
            continue
        if mnemonic in ('jmp', 'jsr') and operand.startswith('('):
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             f'unresolved indirect {mnemonic.upper()} (unjustified)')
        # W5-03 / F1: reject control flow that breaks straight-line execution.
        # The MPR-state scan is only sound when execution is straight-line;
        # any branch/jump/call/return edge (other than the single allowed JSR
        # to body_start and a terminal RTS) invalidates the ordering proof.
        if mnemonic == 'rts':
            if (address, size) != last_span:
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 'non-terminal RTS breaks straight-line ordering proof')
            prev = (mnemonic, operand)
            continue
        if mnemonic in ('rti', 'brk'):
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             f'{mnemonic.upper()} breaks straight-line ordering proof')
        if mnemonic == 'jmp':
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             'JMP breaks straight-line ordering proof')
        if mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             f'{mnemonic.upper()} breaks straight-line ordering proof')
        target = None
        if mnemonic in ('jmp', 'jsr'):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
        if target is not None:
            if target == body_start:
                if mnemonic == 'jsr':
                    if not target_bank_active:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'JSR ${target:04X} while target bank{bank} '
                                         f'not active in MPR{contract_mpr} '
                                         '(bank-switch/JSR ordering)')
                    jsr_body += 1
                else:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'JMP to body ${target:04X} (must be JSR)')
            elif FIRST_ENTRY <= target < 0xFFF6:
                if mnemonic == 'jsr':
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'JSR ${target:04X} breaks straight-line ordering proof '
                                     f'(only JSR ${body_start:04X} allowed)')
                if target not in valid:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'{mnemonic.upper()} ${target:04X} is not a linked '
                                     f'bank0 instruction ({_target_kind(bank0_spans, target)})')
            else:
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X} outside bank0 body '
                                 '(bad cross-bank call)')
        prev = (mnemonic, operand)
    # Terminal span must be RTS; a terminal JSR/body call or any other
    # non-RTS span would fall off after the body returns (F1-RESIDUAL).
    last_addr, last_size = last_span
    last_raw = bytes(bank0[last_addr - FIRST_ENTRY:last_addr - FIRST_ENTRY + last_size])
    _, last_mnemonic, _ = decode(last_raw, last_addr, deadline=deadline)
    if last_mnemonic != 'rts':
        raise ValueError(f'slot ${slot:02X} dispatcher ${last_addr:04X} '
                         f'terminal span must be RTS, got {last_mnemonic.upper()} '
                         '(straight-line ordering proof)')
    if jsr_body != 1:
        raise ValueError(f'slot ${slot:02X} dispatcher must contain exactly one '
                         f'JSR ${body_start:04X}, found {jsr_body} (mismatched body)')
    if tam_switches < 1:
        raise ValueError(f'slot ${slot:02X} dispatcher never switches to its '
                         f'ledger bank{bank} (dispatcher bank-target mismatch)')


def _verify_body_slot(bank_bytes: bytes, bank_dbg: dict, slot: int, bank: int,
                    body_start: int, shared_bank0: list[int], banks: dict,
                    bank0_dbg: dict, deadline=None) -> None:
    """Per-slot body checks: label, placement, decode, transfers, shared refs.

    The linked CODE segment must equal the ledger bank window (start and
    size); the body entry must be the linked label on a real instruction
    boundary. Direct JMP/JSR/branch targets must land on linked instruction
    boundaries: intra-bank targets on this bank's instructions, bank0 targets
    on declared shared routines that are themselves linked bank0
    instructions. Indirect JMP/JSR is unjustified in this profile and is
    rejected. The body must not touch MPRs (`tam`/`tma`): only the bank0
    dispatcher switches banks, pinned by _verify_dispatcher_slot.
    """
    # Linked CODE segment vs ledger first: the image base is the bank window
    # start, taken from the linked CODE segment and required to start exactly
    # at the ledger window start and fit inside it (the window is BANK_BYTES;
    # the linked code is smaller, the rest is padding). Never trusted from
    # the ledger alone.
    code_segs = []
    for s in bank_dbg.get('seg', []):
        if s.get('name') != 'CODE':
            continue
        try:
            code_segs.append((int(s['start'], 0), int(s['size'], 0)))
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f'slot ${slot:02X} CODE segment metadata malformed: {e}')
    if len(code_segs) != 1:
        raise ValueError(f'slot ${slot:02X} bank{bank} has {len(code_segs)} '
                         'CODE segments (want exactly one)')
    img_base, img_size = code_segs[0]
    wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
    if img_base != wstart or not (0 < img_size <= wend - wstart):
        raise ValueError(f'slot ${slot:02X} linked CODE ${img_base:04X}+${img_size:X} '
                         f'outside ledger bank{bank} window ${wstart:04X}-${wend:04X} '
                         '(logical-physical mismatch)')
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
    bank_spans = _span_sizes(bank_dbg)
    bank_starts = set(bank_spans)
    if body_start not in bank_starts:
        raise ValueError(f'slot ${slot:02X} body_start ${body_start:04X} is not '
                         'a linked instruction boundary (mismatched body)')
    bank0_starts = _instruction_starts(bank0_dbg)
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
        if mnemonic in ('tam', 'tma'):
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: MPR switch '
                             f'{mnemonic.upper()} in body (only the dispatcher '
                             'switches banks)')
        if mnemonic in ('jmp', 'jsr') and operand.startswith('('):
            raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                             f'unresolved indirect {mnemonic.upper()} (unjustified)')
        target = None
        if mnemonic in ('jmp', 'jsr'):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
        if target is None:
            continue
        if img_base <= target < img_base + BANK_BYTES:
            # Intra-bank transfer: must land on a linked instruction.
            if target not in bank_starts:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X} is not a linked '
                                 f'instruction ({_target_kind(bank_spans, target)})')
            continue
        if FIRST_ENTRY <= target < 0x10000:
            # Cross-bank call into bank0: only a declared shared routine,
            # and the declaration must itself be linked bank0 code.
            if target not in shared_bank0:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X}: undeclared shared-routine '
                                 'ref (bad cross-bank call)')
            if target not in bank0_starts:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${target:04X}: declared shared '
                                 'routine is not linked bank0 code')
            continue
        raise ValueError(f'slot ${slot:02X} body ${address:04X} {mnemonic.upper()} '
                         f'${target:04X} outside bank windows (bad cross-bank call)')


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
                     bank1_dbg: dict, overridden_set: set[int], deadline=None,
                     map_path=None) -> None:
    """Map-driven structural verification (multi-slot ledger; not a generic linker).

    Experimental-profile guarantees (see docs/1021-multibank-poc.md): the
    ledger MPR of each bank equals its linked CPU window (MPRn <-> n*$2000);
    the linked CODE segment of each body bank equals its ledger window. Each
    dispatcher is straight-line by construction (W5-03 precondition): only the
    single JSR to the ledger body_start and a terminal RTS are allowed; any
    branch/jmp/bsr/bbr/bbs/rti/brk or non-terminal RTS is rejected fail-closed.
    The linear MPR-state scan proves the body JSR executes while the contract
    target bank is active in the contract MPR via an adjacent `lda #bank; tam`
    switch; any `tam` must target the contract MPR, and a dynamic `tam` restore
    (no immediately preceding `lda #imm`) is accepted only for that contract MPR
    with its restored value remaining runtime-proven. Every direct JMP/JSR/branch
    target in bodies lands on a linked instruction (intra-bank) or on a declared
    shared routine that is itself linked bank0 code; bodies never touch MPRs and
    indirect JMP/JSR is rejected. Reuses verify_bank for the bank0
    table/markers/vectors; rejects undeclared banks/slots, out-of-range/oversize
    records, bad cross-bank calls, and undeclared shared-routine refs; covers all
    32 ROM banks. Raises ValueError on any violation. Never relaxes normal DEV
    checks. Physical placement and bank content binding are also verified via the
    generic linker (verify_physical_positions, 1053).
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
    # Shared-routine actual placement: every declared bank0 address must be a
    # linked bank0 instruction, not just a ledger entry in the window.
    bank0_starts = _instruction_starts(dbg)
    for addr in shared_bank0:
        if addr not in bank0_starts:
            raise ValueError(f'declared shared routine ${addr:04X} is not '
                             'linked bank0 code')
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
                                bank, banks, deadline=deadline)
        _verify_body_slot(bank_bytes, bank_dbg, slot, bank, spec['body_start'],
                          shared_bank0, banks, dbg, deadline=deadline)
    # Generic linker: content-bound physical position verify (1053, W4-01).
    # Pins bank placement and contents to the linked binaries that passed
    # the per-bank checks above. Keeps ROM-total vs per-bank consistent.
    verify_physical_positions(data, {0: bank0, 1: bank1})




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
