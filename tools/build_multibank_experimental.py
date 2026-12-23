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
                                 summarize_bank, format_usage_report,
                                 manifest_bank_sha_fields, recorded_bank_sha_fields,
                                 verify_bank_sha_bindings)
else:
    from build_rom import (IMAGE_BYTES, BANK_BYTES, ROOT, FIRST_ENTRY, LAST_SLOT,
                           load_slots, render_table, parse_dbg, verify_bank, verify_image,
                           source_provenance, override_code, decode, REL2,
                           _bounded_run, executable, DEPENDENCIES)
    from multibank_link import (plan_banks, bank_image_offset,
                                link_multibank_image, verify_physical_positions,
                                summarize_bank, format_usage_report,
                                manifest_bank_sha_fields, recorded_bank_sha_fields,
                                verify_bank_sha_bindings)

PROFILE_ID = "multibank-experimental"
# Banks with this role carry data only: no API slot, dispatcher or execution target.
DATA_ONLY_ROLE = "data_only"
# Banks with this role carry non-API executable code and data in one bank. The
# declared entries are formal execution targets; the bank is never an API slot,
# dispatcher or body target.
CODE_DATA_ROLE = "code_data"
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
# Normal-DEV overrides deliberately not linked into THIS experimental profile.
# The profile is a multibank/dispatcher test image with a fixed feature set, not
# a full API image. $30/$31 (EX_SPRON/EX_SPROFF, Issues #58/#59) are not used by
# any experimental chain; linking them would overflow bank0. Migrating an
# existing body to a bank instead would raise an existing caller-SP lower bound,
# which Owner ruling 1.A forbids (docs/research/r52-api-81-table.md §7.4/§8.4).
# The normal DEV ROM still implements them (spec/dev_implementations.json).
EXPERIMENTAL_OVERRIDE_EXCLUSIONS = frozenset({0x30, 0x31})

# Minimal universal provenance unit for the multibank profile (Issue #1025, F-3).
# source_provenance() in build_rom.py only knows the single-bank inputs
# (boot.s, bank0.cfg, api_slots.json, overrides, includes). The multibank
# profile additionally links the extra-bank bodies, dispatchers, linker
# scripts and the slot->bank map, so those files must be tracked here.
# Map/profile-specific inputs (selected map, bank cfgs, dispatchers, bodies,
# and dev-multibank mapped-slot placeholder overrides) are derived from the
# actual map/profile by map_required_multibank_input_keys()/multibank_inputs().
REQUIRED_MULTIBANK_INPUTS = (
    'src/bank0.cfg',
    'src/trampoline/far_call.inc',
)
_KNOWN_MAP_KEYS = ('spec/multibank_map.json', 'spec/multibank_map_dev.json')
_HEX64 = frozenset('0123456789abcdef')
# Bank0 shared-routine names are ca65 global identifiers (the linked labels a
# bank body may import). Anything else (addresses, cheap locals, dotted names)
# is not a shared-routine symbol reference.
_SHARED_ROUTINE_NAME_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
# ld65 map sections read by the post-link import check (exact header text).
_LD65_MAP_EXPORTS_HEADER = 'Exports list by name'
_LD65_MAP_IMPORTS_HEADER = 'Imports list'
# `.import`/`.importzp`, optionally preceded by a label (`lbl: .import x`).
_IMPORT_DIRECTIVE_RE = re.compile(r'^(?:[A-Za-z_][A-Za-z0-9_]*:\s*)?\.import(?:zp)?\b',
                                 re.IGNORECASE)
# ld65 PrintExportMap prints `%-25s %06lX %c%c%c%c`: optional R (referenced),
# L/E (label/expression), one address-size code (Z/A/F/L), optional I (condes).
_LD65_EXPORT_FLAGS_RE = re.compile(r'^R?[LE][ZAFL]I?$')
_LD65_LABEL_RE = re.compile(r'^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$', re.M)
_OVERRIDE_KEY_RE = re.compile(r'^src/overrides/slot_[0-9A-Fa-f]{2}\.s$')
# Shared PUBLIC IPL loader core linked into the normal DEV boot (#1279).
_IPL_LOADER_KEY = 'tests/integration/ipl_loader_rom.s'
_BANK_CFG_KEY_RE = re.compile(r'^src/bank(\d+)\.cfg$')
_BANK_BODY_KEY_RE = re.compile(r'^src/bank(\d+)/slot_[0-9A-Fa-f]{2}_bank\d+\.s$')
# Data-only bank source: the bank number in the directory must match the map entry.
_BANK_DATA_KEY_RE = re.compile(r'^src/bank(\d+)/data_[A-Za-z0-9_]+\.s$')
# Code+data bank code source: same directory-bank rule as the data source.
_BANK_CODE_KEY_RE = re.compile(r'^src/bank(\d+)/code_[A-Za-z0-9_]+\.s$')
_DISPATCHER_KEY_RE = re.compile(r'^src/trampoline/multibank_dispatcher(?:_[0-9A-Fa-f]{2})?\.s$')
_EXPORT_DIRECTIVE_RE = re.compile(r'^\s*\.export\b(.*)$', re.IGNORECASE)


def exports_shared_routine(source_text: str, shared_names) -> bool:
    """True when a source `.export`s one of the declared bank0 shared routines.

    Used only to decide whether a MAPPED slot's residual override (its API body
    now lives in a bank, but it may still define a bank0 shared tail) must stay
    in the bank0 link. Fail-closed by construction: a wrong positive trips the
    link/verify (duplicate API entry or a non-shared body), a wrong negative
    leaves the shared routine undefined at link time.
    """
    wanted = set(shared_names)
    if not wanted:
        return False
    for line in source_text.splitlines():
        code = line.split(';', 1)[0]
        m = _EXPORT_DIRECTIVE_RE.match(code)
        if not m:
            continue
        for token in m.group(1).replace(',', ' ').split():
            if token in wanted:
                return True
    return False

# R1-01: per-slot explicit MPR operation allow contract. Default DENY.
# Value: frozenset of allowed MPR bitmasks (immediate to TAM/TMA).
_BODY_MPR_ALLOW = {
    0x34: frozenset({0x01}),  # EX_DMAMOD: MPR0 window only (VDC I/O)
}


def _slot_dispatcher_src(slot: int, root: Path = ROOT) -> Path:
    """Dispatcher source for a map slot. Legacy $3F keeps its original filename."""
    if slot == SLOT_POC:
        return root / "src" / "trampoline" / "multibank_dispatcher.s"
    return root / "src" / "trampoline" / f"multibank_dispatcher_{slot:02X}.s"


def _slot_body_src(slot: int, bank: int, root: Path = ROOT) -> Path:
    return root / "src" / f"bank{bank}" / f"slot_{slot:02X}_bank{bank}.s"


def _bank_cfg_src(bank: int, root: Path = ROOT) -> Path:
    if bank == 1:
        return root / "src" / "bank1.cfg"
    return root / "src" / f"bank{bank}.cfg"


def _is_hex64(value) -> bool:
    """Explicit 64-hex check (no assert: must survive `python -O`)."""
    if not isinstance(value, str) or len(value) != 64:
        return False
    for ch in value:
        if ch not in _HEX64:
            return False
    return True


def _data_only_source(bank: int, spec: dict) -> str | None:
    """Validated data source for an explicitly declared data-only bank.

    Returns None for a non-data bank (which may not carry a `source`), else the
    repo-relative `.s` path. The source must live in that bank's own directory
    and use the `data_<name>.s` naming so an undeclared/misplaced unit cannot be
    mistaken for data placement.
    """
    if not isinstance(spec, dict):
        raise ValueError(f'multibank map bank {bank} spec is not an object')
    if spec.get('role') != DATA_ONLY_ROLE:
        if 'source' in spec:
            raise ValueError(f'multibank map bank {bank} has a source but role is not '
                             f'{DATA_ONLY_ROLE!r}')
        return None
    if 'sources' in spec or 'entries' in spec:
        raise ValueError(f'multibank map data-only bank {bank} may not declare '
                         'code+data sources/entries')
    if bank == 0:
        raise ValueError('multibank map bank0 cannot be data-only (common bank)')
    source = spec.get('source')
    if not isinstance(source, str) or not source:
        raise ValueError(f'multibank map data-only bank {bank} source missing')
    match = _BANK_DATA_KEY_RE.fullmatch(source)
    if match is None:
        raise ValueError(f'multibank map data-only bank {bank} source {source!r} is not '
                         'src/bank<N>/data_<name>.s')
    if int(match.group(1)) != bank:
        raise ValueError(f'multibank map data-only bank {bank} source {source!r} '
                         'belongs to another bank')
    return source


def _code_data_sources(bank: int, spec: dict) -> tuple[str, str, tuple[str, ...]] | None:
    """Validated (code, data, entries) for an explicitly declared code+data bank.

    Returns None for a non-code+data bank (which may not carry `sources` or
    `entries`). Both sources must live in that bank's own directory and use the
    `code_<name>.s` / `data_<name>.s` naming. `entries` are ca65 symbol names
    declared as the bank's formal execution targets; the linked address checks
    happen in `_verify_code_data_bank`.
    """
    if not isinstance(spec, dict):
        raise ValueError(f'multibank map bank {bank} spec is not an object')
    if spec.get('role') != CODE_DATA_ROLE:
        if 'sources' in spec or 'entries' in spec:
            raise ValueError(f'multibank map bank {bank} has code+data sources/entries '
                             f'but role is not {CODE_DATA_ROLE!r}')
        return None
    if bank == 0:
        raise ValueError('multibank map bank0 cannot be code+data (common bank)')
    sources = spec.get('sources')
    if not isinstance(sources, dict) or set(sources) != {'code', 'data'}:
        raise ValueError(f'multibank map code+data bank {bank} sources must declare '
                         'exactly code and data')
    resolved = {}
    for kind, pattern, naming in (('code', _BANK_CODE_KEY_RE, 'code_<name>.s'),
                                  ('data', _BANK_DATA_KEY_RE, 'data_<name>.s')):
        source = sources[kind]
        if not isinstance(source, str) or not source:
            raise ValueError(f'multibank map code+data bank {bank} {kind} source missing')
        match = pattern.fullmatch(source)
        if match is None:
            raise ValueError(f'multibank map code+data bank {bank} {kind} source '
                             f'{source!r} is not src/bank<N>/{naming}')
        if int(match.group(1)) != bank:
            raise ValueError(f'multibank map code+data bank {bank} {kind} source '
                             f'{source!r} belongs to another bank')
        resolved[kind] = source
    if resolved['code'] == resolved['data']:
        raise ValueError(f'multibank map code+data bank {bank} code and data sources '
                         'must be distinct')
    entries = spec.get('entries')
    if not isinstance(entries, list) or not entries:
        raise ValueError(f'multibank map code+data bank {bank} entries missing or empty')
    seen = set()
    for entry in entries:
        if not isinstance(entry, str) or not _SHARED_ROUTINE_NAME_RE.fullmatch(entry):
            raise ValueError(f'multibank map code+data bank {bank} entry {entry!r} is '
                             'not a symbol name')
        if entry in seen:
            raise ValueError(f'multibank map code+data bank {bank} duplicate entry {entry!r}')
        seen.add(entry)
    return resolved['code'], resolved['data'], tuple(entries)


def _linked_segment_extents(bank_dbg: dict, what: str) -> list[tuple[str, int, int]]:
    """(name, start, size) of every non-empty linked segment in debug info.

    Reuses the ld65 `seg` records that the API-body checks read. Zero-size
    default segments (CODE/RODATA/BSS/DATA/...) are listed at address 0 by
    ld65 even when unused, so only segments with linked bytes count.
    """
    if not isinstance(bank_dbg, dict):
        raise ValueError(f'{what} debug info is not an object')
    extents = []
    for seg in bank_dbg.get('seg', []):
        if not isinstance(seg, dict):
            raise ValueError(f'{what} segment record is not an object')
        try:
            start = int(seg.get('start', '0'), 0)
            size = int(seg.get('size', '0'), 0)
        except (TypeError, ValueError) as e:
            raise ValueError(f'{what} segment metadata malformed: {e}')
        if size == 0:
            continue
        name = seg.get('name')
        if not isinstance(name, str) or not name:
            raise ValueError(f'{what} segment has no name')
        extents.append((name, start, size))
    return extents


def _verify_single_output_file(bank: int, bank_dbg: dict, expected_output: Path, what: str,
                               linker_cwd: Path | None = None) -> None:
    """Refuse split-output/different-output-file: non-empty segments must map to
    the single bank binary the builder reads (R2, first live code+data use)."""
    onames = []
    for seg in bank_dbg.get('seg', []):
        if not isinstance(seg, dict):
            continue
        try:
            size = int(seg.get('size', '0'), 0)
        except (TypeError, ValueError):
            continue
        if size == 0:
            continue
        oname = seg.get('oname')
        if isinstance(oname, str) and oname.strip('"'):
            onames.append(oname.strip('"'))
    if not onames:
        return  # _verify_segment_file_mapping reports missing output
    unique = sorted(set(onames))
    if len(unique) != 1:
        raise ValueError(
            f'{what} split-output: segments map to multiple output files {unique!r}')
    base = Path.cwd() if linker_cwd is None else Path(linker_cwd)
    actual_path = Path(unique[0])
    if not actual_path.is_absolute():
        actual_path = base / actual_path
    expected_path = Path(expected_output)
    if not expected_path.is_absolute():
        expected_path = base / expected_path
    try:
        actual_resolved = actual_path.resolve(strict=True)
        expected_resolved = expected_path.resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(
            f'{what}: cannot establish output file identity for {unique[0]!r} '
            f'(expected {str(expected_path)!r})') from exc
    if actual_resolved != expected_resolved:
        raise ValueError(
            f'{what} output file {unique[0]!r} != expected {str(expected_path)!r}; '
            'different-output-file is not allowed')


def _verify_segment_file_mapping(bank: int, bank_dbg: dict, banks: dict, what: str) -> None:
    """Reject non-empty segments whose file offset does not identity-map to the window.

    ld65 `ooffs` is the segment offset inside the linked output file; `start` is
    the segment run/start address. A bank binary is placed at `bank * BANK_BYTES`
    in the final image, so logical address `wstart + k` must correspond to file
    offset `k`. Require `ooffs == start - wstart` for every output segment. This
    rejects reversed MEMORY-region output order, load/run address mismatches, and
    any cfg geometry that preserves logical extents but misplaces bytes (CDB-3).

    R2 (first live code+data use): also refuse split-output / mismatched oname.
    Every non-empty output segment must declare the same output-file name, so a
    cfg cannot route bytes to a different output file while keeping ooffs/start
    identity at the window base.
    """
    wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
    if not isinstance(bank_dbg, dict):
        raise ValueError(f'{what} debug info is not an object')
    saw_output = False
    output_name = None
    for seg in bank_dbg.get('seg', []):
        if not isinstance(seg, dict):
            raise ValueError(f'{what} segment record is not an object')
        try:
            start = int(seg.get('start', '0'), 0)
            size = int(seg.get('size', '0'), 0)
        except (TypeError, ValueError) as e:
            raise ValueError(f'{what} segment metadata malformed: {e}')
        if size == 0:
            continue
        name = seg.get('name')
        if not isinstance(name, str) or not name:
            raise ValueError(f'{what} segment has no name')
        oname_raw = seg.get('oname')
        if not isinstance(oname_raw, str) or not oname_raw:
            raise ValueError(
                f'{what} segment {name} has no output-file name (cannot prove '
                'single-output mapping)')
        oname = oname_raw.strip('"')
        if not oname:
            raise ValueError(
                f'{what} segment {name} has empty output-file name (cannot prove '
                'single-output mapping)')
        if output_name is None:
            output_name = oname
        elif oname != output_name:
            raise ValueError(
                f'{what} segment {name} output file {oname!r} != {output_name!r}; '
                'split-output / mismatched oname is not allowed')
        ooffs_raw = seg.get('ooffs')
        if ooffs_raw is None:
            raise ValueError(
                f'{what} segment {name} has no output-file offset (cannot prove '
                'logical-physical mapping)')
        try:
            ooffs = int(ooffs_raw, 0)
        except (TypeError, ValueError) as e:
            raise ValueError(f'{what} segment {name} ooffs malformed: {e}')
        expected = start - wstart
        if ooffs != expected:
            raise ValueError(
                f'{what} segment {name} file offset ${ooffs:X} != start-window '
                f'${expected:X} (start ${start:04X}, window ${wstart:04X}); '
                'logical-physical mapping is not identity-mapped')
        if ooffs < 0 or ooffs + size > BANK_BYTES:
            raise ValueError(
                f'{what} segment {name} file offset ${ooffs:X}+${size:X} outside '
                f'{BANK_BYTES}-byte bank image')
        saw_output = True
    if not saw_output:
        raise ValueError(f'{what} links no output segment')


def _verify_data_only_spans(bank: int, bank_dbg: dict) -> None:
    """Refuse assembled instruction spans in a data-only bank.

    ld65 marks data spans with a `type` field; instruction spans have none.
    This is a structural content check from link metadata, not disassembly:
    it cannot prove that arbitrary data bytes are never executed.
    """
    spans = {s['id']: s for s in bank_dbg.get('span', [])
             if isinstance(s, dict) and 'id' in s}
    for line in bank_dbg.get('line', []):
        if not isinstance(line, dict):
            raise ValueError('data-only bank debug line record is not an object')
        for sid in filter(None, str(line.get('span') or '').split('+')):
            span = spans.get(sid)
            if span is None:
                raise ValueError(f'data-only bank{bank} debug span {sid!r} missing')
            if 'type' not in span:
                raise ValueError(
                    f'data-only bank{bank} contains an assembled instruction span '
                    '(executable code); a data-only bank must link data only')


def _verify_data_bank(bank: int, bank_dbg: dict, banks: dict) -> None:
    """Structural placement/content check for a declared data-only bank.

    Guarantee scope: verification of the declaration, the link and the
    existing execution paths. It proves the bank is not a declared API slot,
    dispatcher or body target, that every linked segment lies inside the
    declared window, that the first linked byte is at the window base (so the
    8 KiB file offset maps one-to-one onto the window), and that the linked
    content is data spans. It is NOT a CPU-execution monitor: arbitrary bytes
    can still be reached by a wild jump, which only a runtime monitor could
    observe.
    """
    wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
    extents = _linked_segment_extents(bank_dbg, f'data-only bank{bank}')
    if not extents:
        raise ValueError(f'data-only bank{bank} links no data segment')
    for name, start, size in extents:
        if start < wstart or start + size > wend:
            raise ValueError(
                f'data-only bank{bank} segment {name} ${start:04X}+${size:X} outside '
                f'declared window ${wstart:04X}-${wend:04X} (logical-physical mismatch)')
    base = min(start for _name, start, _size in extents)
    if base != wstart:
        raise ValueError(
            f'data-only bank{bank} linked data starts ${base:04X} != declared window '
            f'${wstart:04X} (file offset does not map to the window base)')
    _verify_segment_file_mapping(bank, bank_dbg, banks, f'data-only bank{bank}')
    _verify_data_only_spans(bank, bank_dbg)


def _code_data_obj_name(bank: int, source: str) -> str:
    """Deterministic object name for a code+data bank source (build and verify agree)."""
    return f'bank{bank}_{Path(source).stem}.o'


def _module_extents(bank_dbg: dict, module: str, what: str) -> list[tuple[str, int, int, bool]]:
    """(segment, start, size) of every linked span belonging to object `module`.

    ld65 debug info ties a span to a segment and a line to a source file, and a
    file to its module. This is how code and data from two objects linked into
    the same bank are told apart without relying on segment names.
    """
    mods = {m['id'] for m in bank_dbg.get('mod', [])
            if isinstance(m, dict) and Path(str(m.get('name', ''))).name == module}
    if not mods:
        raise ValueError(f'{what}: module {module} missing from debug info')
    files = {f['id'] for f in bank_dbg.get('file', []) if isinstance(f, dict)
             and any(x in mods for x in str(f.get('mod', '')).split('+'))}
    segs = {s['id']: s for s in bank_dbg.get('seg', []) if isinstance(s, dict) and 'id' in s}
    spans = {s['id']: s for s in bank_dbg.get('span', []) if isinstance(s, dict) and 'id' in s}
    extents = []
    for line in bank_dbg.get('line', []):
        if not isinstance(line, dict) or line.get('file') not in files:
            continue
        for sid in filter(None, str(line.get('span') or '').split('+')):
            span = spans.get(sid)
            if span is None:
                raise ValueError(f'{what}: debug span {sid!r} missing')
            seg = segs.get(span.get('seg'))
            if seg is None:
                raise ValueError(f'{what}: debug span {sid!r} has no segment')
            try:
                start = int(seg.get('start', '0'), 0) + int(span.get('start', '0'), 0)
                size = int(span.get('size', '0'), 0)
            except (TypeError, ValueError) as e:
                raise ValueError(f'{what}: span metadata malformed: {e}')
            if size:
                extents.append((str(seg.get('name', '')), start, size, 'type' in span))
    if not extents:
        raise ValueError(f'{what}: module {module} links no content')
    return extents


def _merge_ranges(extents) -> list[tuple[int, int]]:
    """Merged [start, end) ranges from (name, start, size, ...) extent records."""
    ranges = sorted((start, start + size) for _name, start, size, *_rest in extents)
    merged = []
    for start, end in ranges:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _verify_code_data_bank(bank: int, bank_dbg: dict, banks: dict,
                           code_source: str, data_source: str,
                           entries: tuple[str, ...], bank0_dbg: dict) -> None:
    """Structural placement/entry check for a declared code+data bank.

    Both the code and the data object are resolved from the ld65 debug records
    (module -> file -> line -> span -> segment), so each content kind is checked
    against the declared window at its actual logical address. The declared
    entries must be instruction-boundary labels in the code region, never in the
    data region or in an undeclared/foreign bank, and may not collide with a
    bank0 API/dispatcher symbol. Guarantee scope matches the data-only bank: this
    is structural verification of declaration, link and declared entries, not a
    CPU-execution monitor or a disassembler.
    """
    wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
    code_extents = _module_extents(
        bank_dbg, _code_data_obj_name(bank, code_source),
        f'code+data bank{bank} code')
    data_extents = _module_extents(
        bank_dbg, _code_data_obj_name(bank, data_source),
        f'code+data bank{bank} data')
    for what, extents in (('code', code_extents), ('data', data_extents)):
        for name, start, size, _is_data in extents:
            if start < wstart or start + size > wend:
                raise ValueError(
                    f'code+data bank{bank} {what} segment {name} ${start:04X}+${size:X} '
                    f'outside declared window ${wstart:04X}-${wend:04X} '
                    '(logical-physical mismatch)')
    all_extents = code_extents + data_extents
    base = min(start for _name, start, _size, _d in all_extents)
    if base != wstart:
        raise ValueError(
            f'code+data bank{bank} linked content starts ${base:04X} != declared window '
            f'${wstart:04X} (file offset does not map to the window base)')
    _verify_segment_file_mapping(bank, bank_dbg, banks, f'code+data bank{bank}')
    code_ranges = _merge_ranges(code_extents)
    data_ranges = _merge_ranges(data_extents)
    for cstart, cend in code_ranges:
        for dstart, dend in data_ranges:
            if cstart < dend and dstart < cend:
                raise ValueError(f'code+data bank{bank} code and data regions overlap '
                                 f'(${max(cstart, dstart):04X})')
    # The data object must be data only; the code object may contain both.
    for _name, _start, _size, is_data in data_extents:
        if not is_data:
            raise ValueError(f'code+data bank{bank} data source contains an assembled '
                             'instruction span (executable code); data must link data only')
    instruction_starts = {start for _name, start, _size, is_data in code_extents
                          if not is_data}
    symbols: dict[str, set[int]] = {}
    for s in bank_dbg.get('sym', []):
        if isinstance(s, dict) and s.get('type') == 'lab' \
                and 'name' in s and 'val' in s:
            symbols.setdefault(s['name'], set()).add(int(s['val'], 0))
    bank0_names = {s.get('name') for s in bank0_dbg.get('sym', []) if isinstance(s, dict)}
    for entry in entries:
        addresses = symbols.get(entry)
        if not addresses:
            raise ValueError(f'code+data bank{bank} entry {entry!r} is not a linked label '
                             'in this bank (undeclared bank or missing entry)')
        if len(addresses) != 1:
            raise ValueError(f'code+data bank{bank} entry {entry!r} is ambiguous: '
                             f'{sorted(addresses)}')
        address = next(iter(addresses))
        if not any(start <= address < end for start, end in code_ranges):
            raise ValueError(f'code+data bank{bank} entry {entry!r} ${address:04X} is not '
                             'in the code region (data-region entry refused)')
        if address not in instruction_starts:
            raise ValueError(f'code+data bank{bank} entry {entry!r} ${address:04X} is not '
                             'an instruction boundary')
        if entry in bank0_names:
            raise ValueError(f'code+data bank{bank} entry {entry!r} collides with a '
                             'bank0 API/dispatcher/body symbol')


def map_required_multibank_input_keys(map_dict: dict, *, map_key: str = 'spec/multibank_map.json', profile: str | None = None) -> tuple:
    """Required multibank provenance keys derived from the actual map/profile.

    Universal baseline inputs + the selected map key + every bank cfg, dispatcher,
    and body declared in the map are required. For dev-multibank, mapped-slot
    placeholder override sources are required because the normal-dev build gate
    requires them.
    """
    if not isinstance(map_dict, dict):
        return tuple(REQUIRED_MULTIBANK_INPUTS)
    keys = set(REQUIRED_MULTIBANK_INPUTS)
    keys.add(map_key)
    slots = map_dict.get('slots', {}) if isinstance(map_dict.get('slots'), dict) else {}
    banks = map_dict.get('banks', {}) if isinstance(map_dict.get('banks'), dict) else {}
    for bkey, bspec in banks.items():
        try:
            b = int(bkey)
        except Exception:
            continue
        if b == 0:
            continue
        keys.add(f'src/bank{b}.cfg')
        if isinstance(bspec, dict) and bspec.get('role') == DATA_ONLY_ROLE \
                and isinstance(bspec.get('source'), str):
            keys.add(bspec['source'])
        if isinstance(bspec, dict) and bspec.get('role') == CODE_DATA_ROLE \
                and isinstance(bspec.get('sources'), dict):
            for kind in ('code', 'data'):
                if isinstance(bspec['sources'].get(kind), str):
                    keys.add(bspec['sources'][kind])
    for sk, spec in slots.items():
        try:
            slot = int(sk, 16) if isinstance(sk, str) else int(sk)
            bank = int(spec.get('bank'))
        except Exception:
            continue
        keys.add(f'src/trampoline/{_slot_dispatcher_src(slot).name}')
        keys.add(f'src/bank{bank}/slot_{slot:02X}_bank{bank}.s')
        if profile == 'dev-multibank':
            keys.add(f'src/overrides/slot_{slot:02X}.s')
    if profile == 'dev-multibank':
        # The normal DEV boot links the shared PUBLIC IPL loader core.
        keys.add(_IPL_LOADER_KEY)
    return tuple(sorted(keys))


def multibank_inputs(overrides_dict: dict, includes: frozenset = frozenset(), root: Path = ROOT, map_path: Path = None):
    """Tracked source files for the multibank profile: overrides + map-derived inputs.

    Returns {manifest_key: Path}. Covers the F-3 gap: map-declared bank
    bodies/cfgs/dispatchers, bank0 cfg, the selected slot->bank map, plus every
    --create-dep include (as `include:...` keys, mirroring source_provenance).
    Callers hash the returned paths; verification re-hashes them fail-closed.

    Fail-closed input scope (T3): every include and the selected map must
    resolve inside root. Absolute host paths, `..` traversal, and out-of-scope
    files are refused here (build time) and again by verify_multibank_manifest.
    """
    root = Path(root)
    map_file = Path(map_path) if map_path is not None else (root / "spec" / "multibank_map.json")
    tracked = {f'src/overrides/{overrides_dict[i].name}': overrides_dict[i]
               for i in sorted(overrides_dict)}
    tracked['src/bank0.cfg'] = root / 'src/bank0.cfg'
    tracked['src/trampoline/far_call.inc'] = root / 'src/trampoline/far_call.inc'
    try:
        map_key = str(map_file.resolve().relative_to(root.resolve())).replace('\\', '/')
    except Exception:
        raise ValueError(f'multibank map path must resolve inside root: {map_file!r}')
    if map_key not in _KNOWN_MAP_KEYS:
        raise ValueError(f'multibank map key not allowed: {map_key!r}')
    tracked[map_key] = map_file
    # Map-driven: include every bank cfg, dispatcher, and body declared.
    try:
        map_dict = json.loads(map_file.read_text(encoding='utf-8'))
        slots = map_dict.get('slots', {}) if isinstance(map_dict.get('slots'), dict) else {}
        banks = map_dict.get('banks', {}) if isinstance(map_dict.get('banks'), dict) else {}
        profile = map_dict.get('profile')
    except Exception:
        slots, banks, profile = {}, {}, None
    for bkey in sorted(banks, key=lambda k: int(k) if str(k).isdigit() else 1 << 30):
        bspec = banks[bkey]
        try:
            b = int(bkey)
        except (TypeError, ValueError):
            continue
        if b == 0:
            continue
        cfg = _bank_cfg_src(b, root)
        tracked[f'src/bank{b}.cfg'] = cfg
        if isinstance(bspec, dict) and bspec.get('role') == DATA_ONLY_ROLE \
                and isinstance(bspec.get('source'), str):
            tracked[bspec['source']] = root / bspec['source']
        if isinstance(bspec, dict) and bspec.get('role') == CODE_DATA_ROLE \
                and isinstance(bspec.get('sources'), dict):
            for kind in ('code', 'data'):
                source = bspec['sources'].get(kind)
                if isinstance(source, str):
                    tracked[source] = root / source
    for sk, spec in sorted(slots.items()):
        try:
            slot = int(sk, 16) if isinstance(sk, str) else int(sk)
            bank = int(spec.get('bank'))
        except Exception:
            continue
        tracked[f'src/trampoline/{_slot_dispatcher_src(slot, root).name}'] = _slot_dispatcher_src(slot, root)
        tracked[f'src/bank{bank}/slot_{slot:02X}_bank{bank}.s'] = _slot_body_src(slot, bank, root)
        # Mapped-slot placeholder override source: required by build_rom.build()
        # gate for dev-multibank. Track when present; for dev-multibank record
        # the expected path even if missing so hashing fails closed.
        ovr = root / 'src' / 'overrides' / f'slot_{slot:02X}.s'
        if ovr.is_file() or profile == 'dev-multibank':
            tracked.setdefault(f'src/overrides/slot_{slot:02X}.s', ovr)
    if profile == 'dev-multibank':
        # Shared loader core linked into the normal DEV bank 0. Always recorded
        # (a missing file fails closed when the caller hashes it).
        tracked[_IPL_LOADER_KEY] = root / _IPL_LOADER_KEY
    for path in sorted(includes):
        resolved = Path(path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
        try:
            rel = resolved.relative_to(root.resolve())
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
    - REQUIRED_MULTIBANK_INPUTS (exact baseline set);
    - known multibank map keys (spec/multibank_map.json, spec/multibank_map_dev.json);
    - map-derived multibank source keys: bankN.cfg, bankN/slot_XX_bankN.s,
      trampoline/multibank_dispatcher[_XX].s;
    - `src/overrides/slot_XX.s` (2-hex slot);
    - `include:<rel>` where <rel> is a relative POSIX path inside the repo
      (no absolute path, no `..`, no backslash, no empty segment).
    Returns a kind string, or None when the key is out of scope.
    """
    if not isinstance(key, str) or not key:
        return None
    if '\\' in key:
        return None
    if key in REQUIRED_MULTIBANK_INPUTS:
        return 'required'
    if key in _KNOWN_MAP_KEYS:
        return 'required'
    if key == _IPL_LOADER_KEY:
        return 'required'
    if _BANK_CFG_KEY_RE.match(key) or _BANK_BODY_KEY_RE.match(key) \
            or _BANK_DATA_KEY_RE.match(key) or _BANK_CODE_KEY_RE.match(key) \
            or _DISPATCHER_KEY_RE.match(key):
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


def _resolve_multibank_input(key: str, root: Path = ROOT) -> Path:
    """Resolve an already-validated key to a disk path inside root.

    Call only after _validate_multibank_key(key) is not None. Include keys
    resolve as root/<rel>; all other keys resolve as root/<key>. Any path
    escaping root (including via lexical `..`, already rejected above, plus a
    resolve()-time containment check) raises ValueError.
    """
    root = Path(root)
    if key.startswith('include:'):
        raw = key[len('include:'):]
        disk = root / raw
    else:
        disk = root / key
    try:
        resolved = disk.resolve()
        root_resolved = root.resolve()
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
    data_banks = set()
    code_data_banks = set()
    for bank_key, bank in banks.items():
        try:
            bank_num = int(bank_key)
        except (TypeError, ValueError):
            continue
        if _data_only_source(bank_num, bank) is not None:
            data_banks.add(bank_num)
        if _code_data_sources(bank_num, bank) is not None:
            code_data_banks.add(bank_num)
    for slot_key, entry in slots.items():
        targets = [entry.get('bank')]
        for field in ('dispatcher', 'body'):
            ref = entry.get(field)
            if isinstance(ref, str):
                try:
                    targets.append(_normalize_bank_ref(ref, f'slot {slot_key} {field}'))
                except ValueError:
                    continue
        for target in targets:
            if isinstance(target, int) and target in data_banks:
                raise ValueError(f'multibank map slot {slot_key} targets data-only bank {target}')
            if isinstance(target, int) and target in code_data_banks:
                raise ValueError(f'multibank map slot {slot_key} targets code+data bank {target} '
                                 '(no API/dispatcher semantics)')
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


def _source_tree(deadline=None, root=ROOT):
    """Git tree object for root, or None when root is not a repo top level."""
    if __package__:
        from .build_rom import _git as _git_fn
    else:
        from build_rom import _git as _git_fn
    top = _git_fn(root, 'rev-parse', '--show-toplevel', deadline=deadline)
    if top is None:
        return None
    try:
        tracked = Path(top).resolve() == Path(root).resolve()
    except OSError:
        return None
    if not tracked:
        return None
    return _git_fn(root, 'write-tree', deadline=deadline)


def verify_multibank_manifest(manifest: dict, deadline=None, *, expected_profile=None,
                              root: Path = ROOT, map_path: Path | None = None) -> dict:
    """Fail-closed provenance check for a multibank manifest. Returns the manifest.

    Binds verification to the intended profile, source root, selected map, and
    map-derived required inputs. dev-multibank callers must pass
    expected_profile='dev-multibank' and an explicit map_path/root.
    """
    if not isinstance(manifest, dict):
        raise ValueError('multibank manifest is not a JSON object')
    allowed_profiles = {PROFILE_ID, 'dev-multibank'}
    profile = manifest.get('profile')
    if profile not in allowed_profiles:
        raise ValueError(f"multibank manifest profile {profile!r} not allowed")
    if expected_profile is None:
        if profile == 'dev-multibank':
            raise ValueError("dev-multibank manifest verification requires expected_profile='dev-multibank'")
        bound_profile = profile
    else:
        if expected_profile not in allowed_profiles:
            raise ValueError(f"multibank manifest expected_profile {expected_profile!r} not allowed")
        if profile != expected_profile:
            raise ValueError(f"multibank manifest profile {profile!r} != expected {expected_profile!r}")
        bound_profile = expected_profile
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
    for bank_field in ('bank0_sha256',):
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
    if run.get('profile') != profile:
        raise ValueError('multibank manifest run_conditions.profile mismatch')
    if not isinstance(run.get('python'), str) or not run.get('python'):
        raise ValueError('multibank manifest run_conditions.python is missing')
    if not isinstance(run.get('platform'), str) or not run.get('platform'):
        raise ValueError('multibank manifest run_conditions.platform is missing')
    # T2 mode consistency: top-level mode and run_conditions.mode must agree.
    if manifest.get('mode') != run.get('mode'):
        raise ValueError('multibank manifest mode != run_conditions.mode (inconsistent)')

    # Bind selected map to profile/root/manifest.map_path (no basename fallback).
    default_map_rel = 'spec/multibank_map_dev.json' if bound_profile == 'dev-multibank' else 'spec/multibank_map.json'
    if map_path is not None:
        map_file = Path(map_path)
    else:
        if bound_profile == 'dev-multibank':
            raise ValueError('dev-multibank manifest verification requires explicit map_path')
        map_file = Path(root) / default_map_rel
    try:
        map_rel = str(map_file.resolve().relative_to(Path(root).resolve())).replace('\\', '/')
    except Exception:
        raise ValueError(f'multibank map path must resolve inside root: {map_file!r}')
    if map_rel not in _KNOWN_MAP_KEYS:
        raise ValueError(f'multibank map_path {map_rel!r} not a known multibank map')
    manifest_map_path = manifest.get('map_path')
    if not isinstance(manifest_map_path, str) or not manifest_map_path.strip():
        raise ValueError('multibank manifest map_path is missing or not a string')
    manifest_map_rel = manifest_map_path.replace('\\', '/')
    if manifest_map_rel != map_rel:
        raise ValueError(f'multibank manifest map_path {manifest_map_path!r} != expected {map_rel!r}')
    # Profile/map binding: dev-multibank uses dev map; experimental uses experimental map.
    if bound_profile == 'dev-multibank' and map_rel != 'spec/multibank_map_dev.json':
        raise ValueError('dev-multibank manifest must bind spec/multibank_map_dev.json')
    if bound_profile == PROFILE_ID and map_rel != 'spec/multibank_map.json':
        raise ValueError('multibank-experimental manifest must bind spec/multibank_map.json')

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
        disk = _resolve_multibank_input(key, root=Path(root))
        try:
            actual = hashlib.sha256(disk.read_bytes()).hexdigest()
        except OSError as e:
            raise ValueError(f'multibank provenance input {key} unreadable: {e}')
        if actual != recorded[key]:
            raise ValueError(f'multibank provenance mismatch for {key}: manifest {recorded[key][:12]}.. != disk {actual[:12]}..')

    # Multi-API completeness: the on-disk map must parse and every mapped
    # slot must be listed in overridden_slots.
    try:
        map_dict = json.loads(map_file.read_text(encoding='utf-8'))
    except OSError as e:
        raise ValueError(f'multibank map unreadable: {e}')
    except ValueError as e:
        raise ValueError(f'multibank map is not valid JSON: {e}')
    # Profile-bound validation (dev-multibank allows empty slots).
    load_multibank_map(map_file, expected_profile=bound_profile)
    # R1-07: map-derived required inputs must be present in provenance.
    for key in map_required_multibank_input_keys(map_dict, map_key=map_rel, profile=bound_profile):
        if key not in recorded:
            raise ValueError(f'multibank provenance missing required input {key}')
    # Per-bank SHA-256 binding: the manifest field set must equal the map's
    # declared banks exactly (no missing bank, no undeclared bank), and every
    # value must be a 64-hex digest.
    declared_bank_fields = manifest_bank_sha_fields(map_dict)
    for bank_field in declared_bank_fields:
        if not _is_hex64(manifest.get(bank_field)):
            raise ValueError(f'multibank manifest {bank_field} is missing or not 64-hex')
    recorded_bank_fields = recorded_bank_sha_fields(manifest)
    undeclared_bank_fields = [f for f in recorded_bank_fields if f not in set(declared_bank_fields)]
    if undeclared_bank_fields:
        raise ValueError(f'multibank manifest has undeclared per-bank SHA-256 fields: {undeclared_bank_fields}')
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


def parse_bank0_labels(text: str) -> dict[str, int]:
    """Exported label name -> linked bank0 address from an ld65 `-Ln` file.

    Only `al AAAAAA .name` records (absolute, global/exported labels) are read.
    A name repeated with a different address is a duplicate definition and is
    refused: a shared routine must have exactly one linked address, never an
    ambiguous last-wins value. (ld65 may repeat an alias with the same address;
    that is harmless and kept once.) Empty/foreign label files are refused (a
    missing bank0 link is not a valid empty symbol table).
    """
    if not isinstance(text, str):
        raise ValueError('bank0 label file is not text')
    labels: dict[str, int] = {}
    for address, name in _LD65_LABEL_RE.findall(text):
        value = int(address, 16)
        if name in labels and labels[name] != value:
            raise ValueError(f'duplicate bank0 label definition: {name} '
                             f'(${labels[name]:04X} and ${value:04X})')
        labels.setdefault(name, value)
    if not labels:
        raise ValueError('bank0 label file contains no exported labels')
    return labels


def resolve_shared_routines(names, labels: dict[str, int],
                            bank0_window: tuple[int, int]) -> dict[str, int]:
    """Resolve the allowed shared-routine names against linked bank0 labels.

    Fail-closed: an undefined name, a non-global/invalid name, or an address
    outside the bank0 CPU window (MPR7) is refused. The address always comes
    from the link output; the map never pins a number for a named routine.
    """
    if not isinstance(labels, dict):
        raise ValueError('bank0 labels are not a mapping')
    start, end = bank0_window
    if not (0 <= start < end <= 0x10000):
        raise ValueError(f'bank0 window invalid: ${start:04X}-${end:04X}')
    resolved: dict[str, int] = {}
    for name in names:
        if not isinstance(name, str) or not _SHARED_ROUTINE_NAME_RE.fullmatch(name):
            raise ValueError(f'shared routine name {name!r} is not a ca65 global identifier')
        if name in resolved:
            raise ValueError(f'duplicate shared routine name: {name}')
        if name not in labels:
            raise ValueError(f'shared routine {name!r} is undefined in the linked bank0 labels')
        address = labels[name]
        if not (start <= address < end):
            raise ValueError(f'shared routine {name} ${address:04X} is outside the '
                             f'bank0 window ${start:04X}-${end:04X}')
        resolved[name] = address
    return resolved


def render_shared_symbols_source(names) -> str:
    """Generated assembly that exports bank0 shared-routine absolute symbols.

    Assembled with `ca65 -D <name>=$<linked bank0 address>` (one per name), so
    the values come from the linked bank0 output, never from a hard-coded map
    number. The resulting object emits no bytes; it is only a link input for
    bank bodies that `.import` a shared routine.
    """
    lines = ['; GENERATED by tools/build_multibank_experimental.py -- do not edit.',
             '; Bank0 shared-routine symbols resolved from the linked bank0 labels.',
             '.setcpu "huc6280"']
    for name in sorted(names):
        if not _SHARED_ROUTINE_NAME_RE.fullmatch(name):
            raise ValueError(f'shared routine name {name!r} is not a ca65 global identifier')
        lines.append(f'.export {name}')
    return '\n'.join(lines) + '\n'


def check_body_shared_imports(source_text: str, allowed_names) -> set[str]:
    """Early source-level check of a bank body's `.import`/`.importzp` directives.

    Every `.import` in the body source must name a shared routine declared in
    `shared_routines.bank0` (by name). A bank body may not pull in another
    bank's symbol, a bank0 non-shared label, or an unknown external: those
    would either dangle at link time or silently couple banks. Returns the
    imported names for reporting.

    This is a fast diagnostic, NOT the gate: a source scan cannot see
    `.include`, `.if`, or an import that resolves from another object in the
    same bank. `check_bank_linked_imports` validates the linked ld65 map and
    is the authoritative check.
    """
    if not isinstance(source_text, str):
        raise ValueError('bank body source is not text')
    allowed = set(allowed_names)
    imported: set[str] = set()
    for line in source_text.splitlines():
        code = line.split(';', 1)[0].strip()
        m = _IMPORT_DIRECTIVE_RE.match(code)
        if not m:
            continue
        rest = code[m.end():].strip()
        for token in rest.replace(',', ' ').split():
            name = token.strip('"')
            if not _SHARED_ROUTINE_NAME_RE.fullmatch(name):
                raise ValueError(f'bank body imports invalid symbol {token!r}')
            if name not in allowed:
                raise ValueError(f'bank body imports non-shared symbol {name!r} '
                                 '(not listed in shared_routines.bank0)')
            imported.add(name)
    return imported


def _ld65_map_sections(text: str) -> dict[str, list[str]]:
    """Split an ld65 `-m` map into its named sections (headers are `Name:` lines).

    Only the known section headers are recognised, so an import entry such as
    `div16u_finish (shared.o):` stays inside the Imports section instead of
    being mistaken for a new header.
    """
    if not isinstance(text, str):
        raise ValueError('ld65 map is not text')
    headers = ('Modules list', 'Segment list', _LD65_MAP_EXPORTS_HEADER,
               'Exports list by value', _LD65_MAP_IMPORTS_HEADER)
    sections: dict[str, list[str]] = {}
    current = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.endswith(':') and line[:-1] in headers:
            current = line[:-1]
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def parse_ld65_map_exports(text: str, expected=None) -> dict[str, int]:
    """Exported symbol -> linked address from an ld65 map `Exports list by name`.

    ld65 prints two entries per line (40 columns each), so a line is either one
    `name address flags` entry or two of them. Both entries are parsed; a
    truncated/malformed second entry is refused instead of silently ignored.

    This is the linker's own view of where a name ended up, so it is the
    independent counterpart to the bank0 label file: when `expected` (the
    bank0-resolved addresses) is given, every parsed symbol must agree with it.
    A name repeated at a different address is refused.
    """
    sections = _ld65_map_sections(text)
    if _LD65_MAP_EXPORTS_HEADER not in sections:
        raise ValueError('ld65 map has no `Exports list by name` section')
    if expected is not None and not isinstance(expected, dict):
        raise ValueError('expected ld65 map exports are not a mapping')
    exports: dict[str, int] = {}
    for line in sections[_LD65_MAP_EXPORTS_HEADER]:
        fields = line.split()
        if not fields or line.strip().strip('-') == '':
            continue
        if len(fields) == 3:
            entries = [fields]
        elif len(fields) == 6:
            entries = [fields[:3], fields[3:]]
        elif len(fields) in (4, 5):
            raise ValueError(f'incomplete second export entry in ld65 map: {line!r}')
        else:
            raise ValueError(f'malformed ld65 map export line: {line!r}')
        for name, address, flags in entries:
            if not _SHARED_ROUTINE_NAME_RE.fullmatch(name):
                raise ValueError(f'malformed ld65 map export name: {name!r}')
            if not re.fullmatch(r'[0-9A-Fa-f]{6}', address):
                raise ValueError(f'malformed ld65 map export address: {line!r}')
            if not _LD65_EXPORT_FLAGS_RE.fullmatch(flags):
                raise ValueError(f'malformed ld65 map export flags: {line!r}')
            value = int(address, 16)
            if name in exports and exports[name] != value:
                raise ValueError(f'duplicate ld65 map export {name} '
                                 f'(${exports[name]:04X} and ${value:04X})')
            exports.setdefault(name, value)
    if expected is not None:
        for name, value in exports.items():
            if name in expected and expected[name] != value:
                raise ValueError(f'ld65 map export {name} ${value:04X} is not the '
                                 f'bank0 address ${expected[name]:04X}')
    return exports


def parse_ld65_map_imports(text: str) -> dict[str, dict]:
    """Imported symbol -> `{'defined_by': module, 'importers': [...]}`.

    Reads the ld65 map `Imports list`, which is generated from the assembled
    objects: every external reference (`.import`, `.importzp`, and anything
    pulled in by `.include`, a macro, or a labelled directive) appears here
    with the module that defines it. That makes it the authoritative check,
    unlike a scan of the body's source text.
    """
    sections = _ld65_map_sections(text)
    if _LD65_MAP_IMPORTS_HEADER not in sections:
        raise ValueError('ld65 map has no `Imports list` section')
    imports: dict[str, dict] = {}
    current = None
    for line in sections[_LD65_MAP_IMPORTS_HEADER]:
        if not line.strip() or line.strip().strip('-') == '':
            continue
        if not line.startswith(' '):
            m = re.match(r'^(\S+) \((.+)\):$', line)
            if not m:
                raise ValueError(f'malformed ld65 map import line: {line!r}')
            name, module = m.group(1), m.group(2)
            if not _SHARED_ROUTINE_NAME_RE.fullmatch(name):
                raise ValueError(f'malformed ld65 map import name: {name!r}')
            if name in imports:
                raise ValueError(f'duplicate ld65 map import entry: {name}')
            current = imports.setdefault(
                name, {'defined_by': module, 'importers': []})
            current['defined_by'] = module
            continue
        if current is None:
            raise ValueError(f'ld65 map import reference before any entry: {line!r}')
        fields = line.split()
        current['importers'].append(fields[0] if fields else '')
    return imports


def _ld65_module_name(name: str) -> str:
    """The module name ld65 prints for an object: its file name, no directory.

    `PrintImportMap()` writes `GetObjFileName()`, which is `GetModule()` of the
    argv path, and `FindName()` strips everything up to the last `/` or `\\`.
    The definer check therefore matches this ld65 module name, not argv.
    """
    if not isinstance(name, str):
        raise ValueError(f'ld65 module name is not text: {name!r}')
    return re.split(r'[\\/]', name)[-1]


def check_bank_linked_imports(map_text: str, allowed_names, shared_resolved,
                              shared_module: str = 'bank0_shared.o') -> set[str]:
    """Refuse a linked bank whose externals are not the mapped bank0 routines.

    Post-link gate over the ld65 map, so it sees what the objects really
    reference: an allowed name must be defined by the generated shared object
    *and* be linked at the bank0-resolved address. A disallowed name -- even
    one smuggled in by `.importzp`, `.include`, a macro, a labelled directive,
    or resolved from another object in the same bank -- is refused.
    """
    allowed = set(allowed_names)
    resolved = dict(shared_resolved)
    if allowed != set(resolved):
        raise ValueError('allowed shared names and resolved addresses disagree')
    exports = parse_ld65_map_exports(map_text, resolved)
    imports = parse_ld65_map_imports(map_text)
    shared_module_name = _ld65_module_name(shared_module)
    for name, info in imports.items():
        if name not in allowed:
            raise ValueError(
                f'bank imports non-shared symbol {name!r} '
                f'(defined by {info["defined_by"]}; not listed in shared_routines.bank0)')
        if _ld65_module_name(info['defined_by']) != shared_module_name:
            raise ValueError(
                f'bank imports shared name {name} from {info["defined_by"]}, '
                f'not the bank0 shared-routine object {shared_module}')
        address = exports.get(name)
        if address is None:
            raise ValueError(f'bank imports {name} but the ld65 map exports no address')
        if address != resolved[name]:
            raise ValueError(
                f'bank linked {name} at ${address:04X}, not the bank0 address '
                f'${resolved[name]:04X}')
    return set(imports)


def check_code_data_bank_linked_imports(map_text: str, bank: int,
                                        code_source: str, data_source: str,
                                        window: tuple[int, int],
                                        bank_dbg: dict) -> set[str]:
    """Refuse externals that are not declared same-bank code/data references.

    A code+data bank is self-contained: no bank0 shared routines and no other
    bank/object symbols. The only allowed imports are symbols defined by a
    declared same-bank code/data object. Each imported symbol's linked address
    must match the ld65 export, lie inside the declared window, and resolve to
    a linked label within the definer module's extents (CDB-4).
    """
    if not isinstance(bank_dbg, dict):
        raise ValueError(f'code+data bank{bank} debug info is not an object')
    wstart, wend = window
    allowed_modules = {
        _ld65_module_name(_code_data_obj_name(bank, code_source)),
        _ld65_module_name(_code_data_obj_name(bank, data_source)),
    }
    exports = parse_ld65_map_exports(map_text)
    imports = parse_ld65_map_imports(map_text)
    symbols = {}
    for s in bank_dbg.get('sym', []):
        if isinstance(s, dict) and s.get('type') == 'lab' and 'name' in s and 'val' in s:
            symbols.setdefault(s['name'], set()).add(int(s['val'], 0))
    extents_by_module = {}
    for module in sorted(allowed_modules):
        extents_by_module[module] = _module_extents(
            bank_dbg, module, f'code+data bank{bank} import verification')
    for name, info in imports.items():
        definer = _ld65_module_name(info['defined_by'])
        if definer not in allowed_modules:
            raise ValueError(
                f'code+data bank{bank} imports non-shared symbol {name!r} '
                f'(defined by {info["defined_by"]}; not a declared same-bank '
                'code/data object)')
        address = exports.get(name)
        if address is None:
            raise ValueError(
                f'code+data bank{bank} imports {name} but the ld65 map exports no address')
        if not (wstart <= address < wend):
            raise ValueError(
                f'code+data bank{bank} imports {name} at ${address:04X}, outside declared '
                f'window ${wstart:04X}-${wend:04X}')
        dbg_addresses = symbols.get(name)
        if not dbg_addresses or address not in dbg_addresses:
            raise ValueError(
                f'code+data bank{bank} imports {name} at ${address:04X} but no matching '
                'linked label exists in bank debug info')
        in_definer = any(start <= address < start + size
                         for _seg, start, size, _is_data in extents_by_module[definer])
        if not in_definer:
            raise ValueError(
                f'code+data bank{bank} imports {name} at ${address:04X} but address is '
                f'not within declared definer object {definer}')
    return set(imports)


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


def load_multibank_map(map_path=None, expected_profile=None) -> dict:
    """Fail-closed ledger load: slot-physical bank, table-dispatcher, dispatcher-body,
    logical-physical consistency, and shared-routine refs.

    Returns `{'slots': {slot: {...}}, 'banks': {bank: {...}}, 'data_banks': {bank: source},
    'code_data_banks': {bank: {'code': source, 'data': source, 'entries': (...)}},
    'shared_bank0': [...], 'shared_names': [...]}`. Named shared routines are resolved
    from the linked bank0 labels by the caller (resolve_shared_routines); the loader only
    checks their syntax and uniqueness.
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
    allowed = {PROFILE_ID, 'dev-multibank'} if expected_profile is None else {expected_profile}
    if m.get('profile') not in allowed:
        raise ValueError(f"multibank map profile {m.get('profile')!r} not in {sorted(allowed)!r}")
    raw_banks = m.get('banks')
    if not isinstance(raw_banks, dict) or not raw_banks:
        raise ValueError('multibank map banks missing or empty')
    banks: dict[int, dict] = {}
    data_banks: dict[int, str] = {}
    code_data_banks: dict[int, dict] = {}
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
        record = {'role': role, 'window_start': wstart, 'window_end': wend, 'mpr': mpr}
        data_source = _data_only_source(bank, spec)
        if data_source is not None:
            data_banks[bank] = data_source
            record['data_source'] = data_source
        code_data = _code_data_sources(bank, spec)
        if code_data is not None:
            code_source, data_source, entries = code_data
            code_data_banks[bank] = {'code': code_source, 'data': data_source,
                                     'entries': entries}
            record['code_source'] = code_source
            record['data_source'] = data_source
            record['entries'] = entries
        banks[bank] = record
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
    # Same MPR is allowed for different physical banks that share the same
    # CPU window (switched in time by dispatchers). Reject only inconsistent
    # MPR/window pairings for the same MPR value.
    mpr_windows = {}
    for bank, spec in sorted(banks.items()):
        mpr = spec['mpr']
        win = (spec['window_start'], spec['window_end'])
        if mpr in mpr_windows and mpr_windows[mpr] != win:
            raise ValueError(f'multibank map MPR{mpr} has inconsistent windows')
        mpr_windows[mpr] = win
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
    if not isinstance(raw_slots, dict):
        raise ValueError('multibank map slots missing or not an object')
    if not raw_slots and m.get('profile') != 'dev-multibank':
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
        for target in (bank, disp_bank, body_bank):
            if target in data_banks:
                raise ValueError(f'multibank map slot ${slot:02X} targets data-only bank '
                                 f'{target} (no API/dispatcher semantics)')
            if target in code_data_banks:
                raise ValueError(f'multibank map slot ${slot:02X} targets code+data bank '
                                 f'{target} (no API/dispatcher semantics)')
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
    shared_names: list[str] = []
    for key, addrs in raw_shared.items():
        bank = _normalize_bank_ref(key, 'shared_routines')
        if bank not in banks:
            raise ValueError(f'multibank map shared_routines uses undeclared bank {bank}')
        if not isinstance(addrs, list):
            raise ValueError(f'multibank map shared_routines bank{bank} is not a list')
        if bank != 0:
            raise ValueError('multibank map shared_routines only supports bank0 '
                             'in this profile')
        wstart, wend = banks[bank]['window_start'], banks[bank]['window_end']
        for entry in addrs:
            if isinstance(entry, str) and entry.strip().lower().startswith('0x'):
                # Legacy pinned address: still validated against the bank0 window.
                value = _parse_hex_int(entry, 'shared_routines bank0')
                if not (wstart <= value < wend):
                    raise ValueError(f'multibank map shared_routines bank0 '
                                     f'${value:04X} outside bank window (out-of-range)')
                if value in shared_bank0:
                    raise ValueError(f'multibank map duplicate shared_routines bank0 '
                                     f'${value:04X}')
                shared_bank0.append(value)
            elif isinstance(entry, str) and _SHARED_ROUTINE_NAME_RE.fullmatch(entry):
                # Named routine: resolved from the linked bank0 labels at build time.
                if entry in shared_names:
                    raise ValueError(f'multibank map duplicate shared_routines bank0 '
                                     f'name {entry!r}')
                shared_names.append(entry)
            else:
                raise ValueError(f'multibank map shared_routines bank0 entry {entry!r} '
                                 'is neither a 0x address nor a symbol name')
    return {'slots': slots, 'banks': banks, 'data_banks': data_banks,
            'code_data_banks': code_data_banks,
            'shared_bank0': sorted(shared_bank0),
            'shared_names': sorted(shared_names), 'raw': m}


def _dispatcher_spans_for(dbg, slot: int) -> list[tuple[int, int]]:
    """(address, size) of dispatcher instructions for slot `slot` (module `slot_XX.o`).

    Uses the module's scope span to disambiguate shared .inc files (e.g. far_call.inc)
    that are included by multiple dispatcher modules.
    """
    want = f'slot_{slot:02X}.o'.lower()
    mods = {m['id'] for m in dbg.get('mod', []) if Path(m['name']).name.lower() == want}
    if not mods:
        raise ValueError(f'dispatcher for slot ${slot:02X} missing from bank0 debug info '
                         f'(undeclared slot object {want})')
    segs = {s['id']: s for s in dbg.get('seg', [])}
    spans = {s['id']: s for s in dbg.get('span', [])}
    # Determine module scope address range(s) in OVERRIDES.
    scope_ranges = []
    for sc in dbg.get('scope', []):
        if sc.get('mod') not in mods:
            continue
        sid = sc.get('span')
        if not sid:
            continue
        sp = spans[sid]
        seg = segs[sp['seg']]
        if seg['name'] != 'OVERRIDES':
            continue
        addr = int(seg['start'], 0) + int(sp['start'])
        scope_ranges.append((addr, addr + int(sp['size'])))
    files = {f['id'] for f in dbg.get('file', []) if any(x in mods for x in str(f.get('mod','')).split('+'))}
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
            addr = int(seg['start'], 0) + int(span['start'])
            size = int(span['size'])
            if scope_ranges and not any(lo <= addr and addr + size <= hi for lo, hi in scope_ranges):
                continue
            found.add((addr, size))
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
    files = {f['id'] for f in bank_dbg.get('file', []) if any(x in mods for x in str(f.get('mod','')).split('+'))}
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


# Positive dispatcher instruction allowlist (#1081). The straight-line
# dispatcher is ferry/stack/switch/return only; the $34 carry-merge diamond
# additionally updates the saved-P byte in place. Anything else (CLI, PLP in
# the middle, SEI after the switch, RMW/BBR/BBS, block transfer, ...) is
# rejected rather than blacklisted one mnemonic at a time.
_DISPATCHER_ALLOWED = frozenset({
    'php', 'sei', 'pha', 'phx', 'tma', 'lda', 'tam', 'tsx', 'tax', 'pla',
    'jsr', 'plx', 'txa', 'inx', 'txs', 'dex', 'plp', 'rts',
})
_DISPATCHER_ALLOWED_34 = _DISPATCHER_ALLOWED | {'bcc', 'bra', 'ora', 'and', 'sta'}
# $42 FAR_RESULT_P merges the body result flags into the saved caller P
# branchlessly on the stack page (no control flow), so it needs the same
# stack-page read/modify/write mnemonics but no branches.
_DISPATCHER_ALLOWED_42 = _DISPATCHER_ALLOWED | {'eor', 'and', 'sta'}
# $41/$44/$4F FAR_SP_GUARD (#1233) adds a bounded forward-only SP probe at
# entry: CPX immediates, BCC/BCS to the local reject stub, and SEC for the C=1
# reject signal. The stub's PLP sits after the MPR6 restore, so the existing
# PLP-before-restore rule still holds.
_DISPATCHER_ALLOWED_SP_GUARD = _DISPATCHER_ALLOWED | {'bcc', 'bcs', 'cpx', 'sec'}
# Slots whose dispatcher carries the entry SP guard (single source for the
# allowlist, the branch capture, the reject-stub RTS exemption and the shape
# verifier).
_SP_GUARD_SLOTS = frozenset({0x41, 0x43, 0x44, 0x4F})
_DISPATCHER_ALLOWED_BY_SLOT = {0x34: _DISPATCHER_ALLOWED_34,
                               0x42: _DISPATCHER_ALLOWED_42,
                               0x43: _DISPATCHER_ALLOWED_SP_GUARD | {'eor', 'and', 'sta'},
                               0x41: _DISPATCHER_ALLOWED_SP_GUARD,
                               0x44: _DISPATCHER_ALLOWED_SP_GUARD,
                               0x4F: _DISPATCHER_ALLOWED_SP_GUARD}
# Stack-page operands (#1081, #1173). `$2100,X` is in-page for every 8-bit X
# ($2100 + $FF = $21FF). A nonzero base is in-page only while X has a proven
# offset from S. After TSX, X = S; a later push/pop changes S but not X, so
# the model tracks X = S + k (k = pushes - pops since TSX) and treats the
# relation as 8-bit arithmetic: negative k (DEX without matching INX) can
# wrap X to a high value, so it is not a small bound. With entry S <= $FF and
# the no-wrap premise entry S >= depth - s_off, X is bounded as below. The
# deepest nonzero-base read is `$2102,X` at depth 5 (`X = S + 1`, so
# `X = entry_S - 4` and the exact premise is entry S >= 4) and the deepest TSX
# is at depth 6 (the body `rts` pops the JSR return address before the
# continuation, so the call frame is not counted), so the conservative premise
# is entry S >= 6; every per-API STACK_BOUNDS row is >= $08 and the host
# test pins both deepest depths. The MPR6 switch does not affect this: $2100-$21FF lives in MPR1, never in the
# switched $C000-$DFFF window, so every stack-page operand read in
# far_call.inc is post-switch.
_DISPATCHER_LDA_STACK_RE = re.compile(r'^\$21([0-9a-f]{2}),x$')
_DISPATCHER_PUSHES = frozenset({'php', 'pha', 'phx', 'phy'})
_DISPATCHER_POPS = frozenset({'plp', 'pla', 'plx', 'ply'})
_DISPATCHER_BRANCHES = frozenset({'bcc', 'bcs', 'bra'})

# Trusted per-slot dispatcher entry SP bounds mirrored from the STACK_BOUNDS
# contract in tests/host/test_wave4_laneB_dispatcher.py. These are the ONLY
# source of entry_min for the verifier; candidate instructions may never
# raise them. #1215: keep this mapping generic (slot -> int) so a future
# FAR_RESULT_P / frame-offset change can reuse it without changing the
# stack-page safety model.
_DISPATCHER_ENTRY_MIN = {
    0x34: 0x0A,
    0x3F: 0x0B,
    0x42: 0x0D,
    0x43: 0x0D,
    0x45: 0x08,
    0x44: 0x07,
    0x41: 0x0A,
    0x4F: 0x0E,
}
# Documented generic no-wrap premise for the shared dispatcher template
# (docs/1020-multibank-formal.md: deepest TSX is D=6). Slots without their
# own caller contract row must not fall back to a bound inferred from the
# candidate instructions; this constant is the conservative trusted default.
_DISPATCHER_ENTRY_MIN_DEFAULT = 0x06


def _dispatcher_max_index_x(depth: int, s_off: int, x_off, s_known: bool,
                            entry_min) -> int:
    """Upper bound on 8-bit X for `lda $21xx,x` at this point (fail-closed).

    Models S = entry_S - depth + s_off with entry_S in [entry_min, $FF]
    (`entry_min` is the host-pinned no-wrap premise), and X = (S + x_off)
    mod 256. Returns $FF (only base $2100 is safe) when X is unrelated to S
    or a wrap cannot be excluded.
    """
    if not s_known or x_off is None or entry_min is None:
        return 0xFF
    # X = (entry_S + c) mod 256 with c = -depth + s_off + x_off, and
    # entry_S in [entry_min, $FF]. A negative c wraps only when entry_S can
    # be smaller than -c; otherwise the largest X is $FF + c.
    c = -depth + s_off + x_off
    if c < 0 and entry_min + c >= 0:
        return 0xFF + c
    return 0xFF


def _advance_dispatcher_stack(depth: int, s_off: int, x_off, s_known: bool,
                              entry_min, mnemonic: str):
    """Advance the S/X provenance model past one dispatcher instruction.

    `s_known` is False once S no longer has a proven relation to entry S
    (TXS from unknown X, or a branch merge); `entry_min` is the host-pinned
    lower bound on entry S, raised at every TSX (the stack contract covers
    every TSX, and the host test pins the deepest one).
    """
    if mnemonic == 'tsx':
        if not s_known or entry_min is None:
            x_off = None
        else:
            # Trusted fixed bound: never raise it from candidate instructions.
            if depth - s_off > entry_min:
                x_off = None  # no-wrap premise no longer proven
            else:
                x_off = 0
    elif mnemonic in ('tax', 'txa', 'plx'):
        x_off = None
    elif mnemonic == 'inx' and x_off is not None:
        x_off += 1
    elif mnemonic == 'dex' and x_off is not None:
        x_off -= 1
    elif mnemonic == 'txs':
        if x_off is None or not s_known:
            # S := X with unknown X: no relation to entry S survives.
            s_known = False
            depth, s_off, x_off = 0, 0, None
        else:
            s_off += x_off
            x_off = 0
    elif mnemonic == 'jsr':
        # The body `rts` pops this return address before the dispatcher
        # resumes, so the call has net-zero effect on the continuation's S.
        # Only X is lost: the body returns its own X per its contract.
        x_off = None
    if mnemonic in _DISPATCHER_PUSHES:
        depth += 1
        if x_off is not None:
            x_off += 1
    elif mnemonic in _DISPATCHER_POPS:
        depth -= 1
        if x_off is not None:
            x_off -= 1
    return depth, s_off, x_off, s_known, entry_min


def _merge_dispatcher_state(current, incoming):
    """Merge two control-flow states; differing provenance becomes unknown."""
    if incoming is None:
        return current
    if current is None:
        return incoming
    if current == incoming:
        return current
    # Conservative join: provenance lost. Keep a trusted (non-None) bound if
    # either side has one; never widen beyond the tighter of two trusted
    # bounds.
    bounds = [v for v in (current[4], incoming[4]) if v is not None]
    merged_entry = min(bounds) if bounds else None
    return (0, 0, None, False, merged_entry)


def _branch_target(address: int, raw, operand: str):
    """Branch target from the relative operand byte, else `$XXXX` text."""
    if isinstance(raw, (bytes, bytearray)) and len(raw) >= 2:
        offset = raw[1] - 0x100 if raw[1] >= 0x80 else raw[1]
        return address + 2 + offset
    op = operand.strip()
    if op.startswith('$'):
        try:
            return int(op[1:], 16)
        except ValueError:
            return None
    return None



def _verify_dispatcher_allowlist(slot: int, insns, switch_addr: int,
                                 restore_addr: int, entry_min=None) -> None:
    """#1081: positive mnemonic/operand allowlist for dispatcher instructions."""
    allowed = _DISPATCHER_ALLOWED_BY_SLOT.get(slot, _DISPATCHER_ALLOWED)
    # Net pushes since entry (S = entry_S - depth + s_off), X = S + x_off.
    depth, s_off, x_off = 0, 0, None
    s_known = True
    # entry_min is the FIXED trusted per-slot bound from STACK_BOUNDS; never
    # inferred or raised from candidate instructions. Default None keeps the
    # verifier fail-closed for X (only $2100,X is then safe).
    starts = {insn[0] for insn in insns}
    pending = {}  # forward branch target -> state on the taken path

    for index, (address, _size, _raw, mnemonic, operand) in enumerate(insns):
        op = operand.strip().lower()
        state = (depth, s_off, x_off, s_known, entry_min)
        if address in pending:
            state = _merge_dispatcher_state(state, pending.pop(address))
            depth, s_off, x_off, s_known, entry_min = state
        max_x = _dispatcher_max_index_x(
            depth, s_off, x_off, s_known, entry_min)
        if mnemonic in _DISPATCHER_BRANCHES:
            target = _branch_target(address, _raw, operand)
            if target is not None and target > address and target in starts:
                pending[target] = _merge_dispatcher_state(
                    pending.get(target), state)
            else:
                # A backward (or unresolved) target re-enters code already
                # checked with the first-pass state; the linear pass has no
                # proof for the second iteration, and resetting the state
                # would only protect the fall-through. Fail closed.
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                                 f'{mnemonic.upper()} {operand} target is '
                                 'backward or unresolved (no loop proof)')
        depth, s_off, x_off, s_known, entry_min = _advance_dispatcher_stack(
            depth, s_off, x_off, s_known, entry_min, mnemonic)
        if mnemonic not in allowed:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             f'{mnemonic.upper()} not in dispatcher instruction '
                             'allowlist (breaks straight-line ordering proof)')
        if mnemonic in ('tam', 'tma') and op != '#$40':
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             f'{mnemonic.upper()} {operand} must target MPR6 #$40')
        if mnemonic == 'tma' and address > switch_addr:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'TMA after MPR switch (save must precede switch)')
        if mnemonic == 'sei' and address > switch_addr:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'SEI after MPR switch (IRQ mask window)')
        if mnemonic == 'plp' and address < restore_addr:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'PLP before MPR6 restore')
        if mnemonic == 'lda':
            if op.startswith('#'):
                nxt = insns[index + 1][3] if index + 1 < len(insns) else None
                if nxt != 'tam':
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                                     f'LDA {operand} immediate is only allowed '
                                     'for the MPR switch')
            elif not _DISPATCHER_LDA_STACK_RE.match(op):
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                                 f'LDA {operand} not an approved stack-page operand')
            else:
                base = 0x2100 + int(_DISPATCHER_LDA_STACK_RE.match(op).group(1), 16)
                if base + max_x > 0x21FF:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                                     f'LDA {operand} can leave the stack page '
                                     f'(base ${base:04X} + X <= ${max_x:02X} '
                                     f'= ${base + max_x:04X}); X must be the '
                                     'exact stack offset with a proven S bound')


def _verify_dispatcher_restore_epilogue(slot: int, insns,
                                        restore_addr: int) -> None:
    """#1083: non-$34 restore TAM #$40 must follow the MPR6 restore load.

    The approved $3F/$45 epilogue rebases X to the MPR6 slot and loads it
    with `lda $2100,x` immediately before `tam #$40`. Accepting any other
    predecessor (missing load, wrong stack slot) would let the dispatcher
    restore a value that is not the saved MPR6.
    """
    if slot == 0x34:
        return  # the carry-merge diamond already pins the exact restore
    index = next(i for i, insn in enumerate(insns) if insn[0] == restore_addr)
    if index == 0:
        raise ValueError(f'slot ${slot:02X} dispatcher ${restore_addr:04X}: '
                         'restore TAM #$40 has no preceding instruction')
    prev = insns[index - 1]
    if prev[3] != 'lda' or prev[4].strip().lower() != '$2100,x':
        raise ValueError(f'slot ${slot:02X} dispatcher ${restore_addr:04X}: '
                         'restore TAM #$40 must be immediately preceded by '
                         f'LDA $2100,x (MPR6 restore load), got '
                         f'{prev[3].upper()} {prev[4]}')


def _frame_slots(slot: int, insns, restore_addr):
    """Derive a FAR_RESULT_P slot's stack-frame slots from the dispatcher pushes.

    The dispatcher is straight-line ferry code, so the frame is fully
    determined by its push/pull order: the PHP at entry saves the caller P,
    the PHA after TMA saves MPR6, and the PHP after the body JSR saves the
    body P. Addresses are tracked relative to the dispatcher entry S, with X
    followed through TSX/INX/DEX/TXS, so the expected caller-P slot follows
    from the frame instead of a hard-coded instruction list: an off-by-one
    INX in the merge changes the derived slot and is refused.

    The entry SP guard (when present) is balanced (PHX ... PLX) and the body
    JSR is net zero for this frame: the body RTS returns to the dispatcher and
    pops the same two return-address bytes.

    Returns (slots, merge_ops): `slots` maps 'caller_p'/'body_p'/'mpr6' to
    entry-relative addresses; `merge_ops` is the ordered
    [(mnemonic, operand, x)] after the MPR6 restore up to and including the
    merged-P store, with X as it stands at each instruction.
    """
    where = f'slot ${slot:02X} dispatcher'
    s = 0
    x = None
    x_at_restore = None
    pushed = 0
    slots = {}
    merge_ops = []
    in_merge = False
    for index, (address, _size, _raw, mnemonic, operand) in enumerate(insns):
        op = operand.strip().lower()
        prev = insns[index - 1][3] if index else ''
        if mnemonic in ('php', 'pha', 'phx'):
            if pushed == 0:
                if mnemonic != 'php':
                    raise ValueError(f'{where}: FAR_RESULT_P frame '
                                     'must start with PHP (caller P save)')
                slots['caller_p'] = s
            elif mnemonic == 'pha' and prev == 'tma':
                slots['mpr6'] = s
            elif mnemonic == 'php' and prev == 'jsr':
                slots['body_p'] = s
            pushed += 1
            s -= 1
        elif mnemonic in ('pla', 'plx', 'plp'):
            s += 1
        elif mnemonic == 'rts':
            s += 2
        elif mnemonic == 'tsx':
            x = s
        elif mnemonic == 'txs':
            s = x
        elif mnemonic == 'inx':
            x += 1
        elif mnemonic == 'dex':
            x -= 1
        if address == restore_addr:
            x_at_restore = x
            in_merge = True
            continue
        if in_merge:
            merge_ops.append((mnemonic, op, x))
            if mnemonic == 'sta':
                in_merge = False
    slots['arg_hi'] = 3  # public caller's divisor high: entry+3 (two pushed bytes
    slots['arg_lo'] = 4  # plus the 2-byte JSR return address sit above entry S)
    missing = sorted({'caller_p', 'body_p', 'mpr6'} - set(slots))
    if missing:
        raise ValueError(f'{where}: FAR_RESULT_P frame is missing '
                         f'{missing} (needs PHP at entry, PHA after TMA and '
                         'PHP after the body JSR)')
    if x_at_restore is None or x_at_restore != slots['mpr6']:
        raise ValueError(f'{where}: FAR_RESULT_P must reach the MPR6 '
                         'slot with TSX/INX before the restore '
                         f'(X={x_at_restore}, MPR6 slot={slots["mpr6"]})')
    return slots, merge_ops


def _slot42_frame_slots(insns, restore_addr):
    """Backward-compatible $42 wrapper for _frame_slots (host tests import it)."""
    return _frame_slots(0x42, insns, restore_addr)


def _verify_result_p(slot: int, insns, jsr_body_addr, restore_addr,
                     branch_edges=()) -> None:
    """Pin a FAR_RESULT_P (P-preserving) dispatcher shape.

    The body P is saved immediately after the body JSR, and after the MPR6
    restore the saved caller P is updated branchlessly:
        dex; lda $2100,x; inx...; eor $2100,x; and #$FB;
        eor $2100,x; sta $2100,x
    The expected slots are DERIVED from the simulated push/pull frame
    (_frame_slots), not listed literally: with X on the MPR6 slot, body P is
    one below and caller P three above, so the INX count between the body-P
    load and the caller-P merge is checked through the slot it must reach.
    merged = callerP ^ ((callerP ^ bodyP) & ~$04): bit 2 keeps the caller I
    (the body always returns I=1 from the SEI window) and every other bit
    (C/V/N/Z included) comes from the body. The final PLP delivers it.

    `branch_edges` is the SP-guard's forward branches (empty without a guard):
    the reject stub's PLP is not the return-path flag restore, so only the
    instructions before the stub are considered.
    """
    where = f'slot ${slot:02X} dispatcher'
    jsr_index = next((i for i, insn in enumerate(insns)
                      if insn[0] == jsr_body_addr), None)
    if jsr_index is None:
        raise ValueError(f'{where}: FAR_RESULT_P requires the single body JSR')
    if jsr_index + 1 >= len(insns):
        raise ValueError(f'{where}: body JSR is terminal')
    saved_p = insns[jsr_index + 1]
    if saved_p[3] != 'php':
        raise ValueError(f'{where} ${saved_p[0]:04X}: body JSR must be '
                         f'immediately followed by PHP (body P save), got {saved_p[3].upper()}')
    slots, merge_ops = _frame_slots(slot, insns, restore_addr)
    shape = [mnemonic for mnemonic, _op, _x in merge_ops]
    if [m for m in shape if m != 'inx'] != ['dex', 'lda', 'eor', 'and', 'eor', 'sta']:
        raise ValueError(f'{where}: FAR_RESULT_P merge must be '
                         f'DEX; LDA; INX...; EOR; AND; EOR; STA, got {shape}')
    for mnemonic, op, _x in merge_ops:
        if mnemonic in ('lda', 'eor', 'sta') and op != '$2100,x':
            raise ValueError(f'{where}: FAR_RESULT_P merge '
                             f'{mnemonic.upper()} {op} must target the stack '
                             'page ($2100,x)')
    masks = [op for mnemonic, op, _x in merge_ops if mnemonic == 'and']
    if masks != ['#$fb']:
        raise ValueError(f'{where}: FAR_RESULT_P merge must AND #$FB '
                         f'(keep caller I only), got {masks}')
    reads = [(mnemonic, x) for mnemonic, _op, x in merge_ops
             if mnemonic in ('lda', 'eor', 'sta')]
    expected = [('lda', slots['body_p']), ('eor', slots['caller_p']),
                ('eor', slots['caller_p']), ('sta', slots['caller_p'])]
    if reads != expected:
        raise ValueError(f'{where}: FAR_RESULT_P merge must load the '
                         'derived body-P slot and merge/store the derived '
                         'caller-P slot: '
                         f'caller P is SP{slots["caller_p"] - slots["mpr6"]:+d} '
                         f'and body P SP{slots["body_p"] - slots["mpr6"]:+d} '
                         f'from the MPR6 slot, got {reads}, expected {expected}')
    # Exactly one PLP on the normal return path, after the merge, and it is
    # the flag restore. A guarded dispatcher also has the reject stub's PLP;
    # the stub starts at the branch target and is verified by _verify_sp_guard.
    stub_start = min((target for _a, target in branch_edges), default=None)
    path_insns = [insn for insn in insns
                  if stub_start is None or insn[0] < stub_start]
    plps = [insn for insn in path_insns if insn[3] == 'plp']
    restore_index = next(i for i, insn in enumerate(insns) if insn[0] == restore_addr)
    merge_end = insns[restore_index + len(merge_ops)][0]
    if len(plps) != 1 or plps[0][0] <= merge_end:
        raise ValueError(f'{where}: FAR_RESULT_P requires exactly one '
                         'PLP after the merged-P store')
    if insns[-1][3] != 'rts':
        raise ValueError(f'{where}: FAR_RESULT_P return path must end in RTS')


def _verify_slot42_result_p(insns, jsr_body_addr, restore_addr) -> None:
    """Backward-compatible $42 wrapper for _verify_result_p (host tests import it)."""
    _verify_result_p(0x42, insns, jsr_body_addr, restore_addr)


_STACK_PAGE_OPERAND_RE = re.compile(r'^\$21([0-9A-Fa-f]{2}),x$')


def _verify_div_body_frame(bank0: bytes, dbg: dict, bank_bytes: bytes,
                              bank_dbg: dict, slot: int, body_start: int,
                              deadline=None) -> None:
    """A banked div body must take the divisor from, and put the remainder in, the
    PUBLIC caller frame, never the dispatcher's saved area.

    The body is a banked copy of the stack-only MA_DIV16S ($42) or
    MA_DIV16U ($43) routine. Its X after
    the pushes before TSX is `S_entry - base`, where `base` is the dispatcher's
    net push cost up to the body JSR plus the body's own pushes. The caller
    pushed divisor low then high before its JSR, so from the dispatcher entry S
    the caller frame is +1/+2 return, +3 divisor high, +4 divisor low; that is
    X-relative `base+3`/`base+4`. The dispatcher's saves are X-relative
    `base-3` (MPR6), `base-2` (X in), `base-1` (A in), `base` (caller P) and
    `base+1`/`base+2` (return address). Reading or writing $210A/$210B (the old
    literal offsets) corrupts the MPR6 restore and the FAR_RESULT_P merge.

    Every offset is DERIVED from the linked dispatcher/body frames, not listed
    literally, so moving either frame is refused instead of pinned.

    Limits (intentional, not a generic verifier): this check tracks dispatcher
    net pushes and body pushes linearly up to the first TSX and only inspects
    operands matching ``$21XX,X``; operands that do not match that pattern are
    ignored, and control flow is not modelled beyond the single JSR/RTS
    boundaries already enforced by ``_verify_dispatcher_slot``. Generic
    stack-page safety, S/X provenance and fixed entry-SP helpers for the
    dispatcher are #1183's (laneE/1173-dispatcher) responsibility and are
    NOT duplicated here; see that PR for ``_DISPATCHER_ENTRY_MIN``,
    ``_verify_dispatcher_allowlist(..., entry_min=...)`` and
    ``_advance_dispatcher_stack``. The internal body-JSR return slots
    (base-5/base-4) are rejected explicitly above as a local check.
    """
    disp_spans = _dispatcher_spans_for(dbg, slot)
    disp_insns = []
    for address, size in disp_spans:
        raw = bytes(bank0[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if length != size or mnemonic == '.byte':
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'instruction boundary mismatch')
        disp_insns.append((address, size, raw, mnemonic, operand))
    net = 0
    saw_body_jsr = False
    for _address, _size, raw, mnemonic, _operand in disp_insns:
        if mnemonic in ('php', 'pha', 'phx'):
            net += 1
        elif mnemonic in ('plp', 'pla', 'plx'):
            net -= 1
        elif mnemonic == 'jsr':
            target = raw[1] | (raw[2] << 8)
            if target != body_start:
                raise ValueError(f'slot ${slot:02X} dispatcher JSR ${target:04X} '
                                 f'is not the map body ${body_start:04X}')
            net += 2
            saw_body_jsr = True
            break
    if not saw_body_jsr:
        raise ValueError(f'slot ${slot:02X} dispatcher never JSRs the body')

    body_insns = []
    for address, size in _body_spans_for(bank_dbg, slot):
        raw = bytes(bank_bytes[address - 0xC000:address - 0xC000 + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        if length != size or mnemonic == '.byte':
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: '
                             'instruction boundary mismatch')
        body_insns.append((address, size, raw, mnemonic, operand))
    pushes = 0
    tsx_index = None
    for index, (_address, _size, _raw, mnemonic, _operand) in enumerate(body_insns):
        if mnemonic in ('php', 'pha', 'phx', 'phy'):
            pushes += 1
        elif mnemonic in ('plp', 'pla', 'plx', 'ply'):
            pushes -= 1
        elif mnemonic == 'tsx':
            tsx_index = index
            break
    if tsx_index is None:
        raise ValueError(f'slot ${slot:02X} body has no TSX (frame not addressable)')
    if pushes <= 0:
        raise ValueError(f'slot ${slot:02X} body pushes {pushes} bytes before TSX')
    # X provenance: every frame-relative access below assumes X is the value
    # loaded by the first TSX. A later X write would silently rebase all
    # derived slots, so refuse one instead of pinning an assumed frame shape.
    x_writers = {'inx', 'dex', 'tax', 'txa', 'tsx', 'txs', 'plx', 'ldx'}
    for address, _size, _raw, mnemonic, _operand in body_insns[tsx_index + 1:]:
        if mnemonic in x_writers:
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: {mnemonic.upper()} '
                             'changes X after the first TSX, so the frame slots '
                             'derived from X are no longer valid')
    base = net + pushes
    slots = {'mpr6': base - 3, 'x_in': base - 2, 'a_in': base - 1,
             'caller_p': base, 'return_lo': base + 1, 'return_hi': base + 2,
             'arg_hi': base + 3, 'arg_lo': base + 4}
    for name, value in slots.items():
        if not 0 <= value <= 0xFF:
            raise ValueError(f'slot ${slot:02X} {name} slot ${value:02X} outside one page')
    # Caller pre-divisor-push SP max $FF; the caller's two argument bytes and
    # the JSR return address put the dispatcher entry at most at $FB.
    max_x = 0xFF - 4 - base
    reads, writes = set(), set()
    for address, _size, _raw, mnemonic, operand in body_insns:
        match = _STACK_PAGE_OPERAND_RE.match(operand.strip().lower())
        if not match:
            continue
        offset = int(match.group(1), 16)
        if offset + max_x > 0xFF:
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: '
                             f'${0x2100 + offset:04X},X crosses the stack page at X=${max_x:02X}')
        for name in ('mpr6', 'x_in', 'a_in', 'caller_p', 'return_lo', 'return_hi'):
            if offset == slots[name]:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${0x2100 + offset:04X},X touches the '
                                 f'dispatcher {name} save (must use the caller argument frame)')
        # The dispatcher -> body JSR pushes its own two-byte return address
        # at base-5/base-4 ($2108/$2109 at the current frame). Those are
        # internal return slots, not caller argument bytes; touching them
        # would corrupt the body's own return path. (Generic stack-page
        # provenance helpers for these slots are #1183's responsibility;
        # this is the local, explicit fail-closed check for $42/$43.)
        for internal_name, internal_offset in (('body_jsr_return_lo', base - 5),
                                              ('body_jsr_return_hi', base - 4)):
            if 0 <= internal_offset <= 0xFF and offset == internal_offset:
                raise ValueError(f'slot ${slot:02X} body ${address:04X} '
                                 f'{mnemonic.upper()} ${0x2100 + offset:04X},X touches the '
                                 f'dispatcher {internal_name} save '
                                 f'(must use the caller argument frame)')
        if offset in (slots['arg_hi'], slots['arg_lo']):
            if mnemonic == 'sta':
                writes.add(offset)
            elif mnemonic in ('lda', 'ora', 'and', 'eor', 'cmp', 'sbc', 'adc'):
                reads.add(offset)
    for name in ('arg_hi', 'arg_lo'):
        if slots[name] not in reads:
            raise ValueError(f'slot ${slot:02X} body never READS {name} '
                             f'(${0x2100 + slots[name]:04X},X, derived from the frames)')
        if slots[name] not in writes:
            raise ValueError(f'slot ${slot:02X} body never WRITES BACK {name} '
                             f'(${0x2100 + slots[name]:04X},X, derived from the frames)')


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
                          deadline=None, entry_min=None) -> None:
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
    branch_edges = []  # (addr, target)
    tam_mpr_addrs = []  # addresses of TAM to contract_mpr
    jsr_body_addr = None
    insns = []
    sta_count = 0
    for address, size in spans:
        raw = bytes(bank0[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        insns.append((address, size, raw, mnemonic, operand))
        if mnemonic == '.byte' or length != size:
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: '
                             'instruction boundary mismatch')
        if mnemonic == 'tam':
            reg = _parse_tam_reg(operand)
            if reg != contract_mpr:
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 f'TAM targets MPR{reg}, contract MPR{contract_mpr} '
                                 '(invalid MPR op, dispatcher bank-target mismatch)')
            tam_mpr_addrs.append(address)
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
        if mnemonic == 'sta':
            if slot not in (0x34, 0x42, 0x43):
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                 'STA not allowed in straight-line dispatcher')
            sta_count += 1
            if sta_count > 1:
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: only one saved-P STA allowed')
            if operand.strip().lower() != '$2100,x':
                raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X}: STA must be exact saved-P operand $2100,x, got {operand}')
        if mnemonic in ('stx', 'sty', 'stz', 'tsb', 'trb'):
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             f'{mnemonic.upper()} not allowed in dispatcher')
        if mnemonic in ('jmp', 'jsr') and operand.startswith('('):
            raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                             f'unresolved indirect {mnemonic.upper()} (unjustified)')
        # W5-03 / F1: reject control flow that breaks straight-line execution.
        # The MPR-state scan is only sound when execution is straight-line;
        # any branch/jump/call/return edge (other than the single allowed JSR
        # to body_start and a terminal RTS) invalidates the ordering proof.
        if mnemonic == 'rts':
            guard_stub = any(t == address + size for _a, t in branch_edges)
            if (address, size) != last_span and not (slot in _SP_GUARD_SLOTS and guard_stub):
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
                    jsr_body_addr = address
                else:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'JMP to body ${target:04X} (must be JSR)')
            elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
                # R3-02: slot $34's carry-merge diamond and #1233's entry SP
                # guard ($41/$44/$4F) are the only permitted forward branches.
                # 3F/42/45 remain straight-line.
                if slot in _SP_GUARD_SLOTS and mnemonic in ('bcc', 'bcs'):
                    if tam_mpr_addrs or jsr_body:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'{mnemonic.upper()} after the MPR switch or '
                                         'body call (SP guard must be at entry)')
                    if target < address + size:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'backward {mnemonic.upper()} breaks ordering proof')
                    if target not in {a for a, _s in spans}:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'{mnemonic.upper()} ${target:04X} outside dispatcher spans')
                    branch_edges.append((address, target))
                elif slot != 0x34:
                    raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                     f'{mnemonic.upper()} breaks straight-line ordering proof')
                else:
                    if target < address + size:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'backward {mnemonic.upper()} breaks ordering proof')
                    disp_addrs = {a for a, _s in spans}
                    if target not in disp_addrs:
                        raise ValueError(f'slot ${slot:02X} dispatcher ${address:04X} '
                                         f'{mnemonic.upper()} ${target:04X} outside dispatcher spans')
                    branch_edges.append((address, target))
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
    # R3-02: only the exact slot-$34 carry-merge diamond is allowed.
    _verify_dispatcher_branches(slot, insns, branch_edges, tam_mpr_addrs,
                                jsr_body_addr, entry_min)
    # #1081/#1083: positive instruction allowlist and the exact restore
    # epilogue. Positional checks use the first/last TAM (switch/restore).
    switch_addr = min(tam_mpr_addrs) if tam_mpr_addrs else 0x10000
    restore_addr = max(tam_mpr_addrs) if tam_mpr_addrs else -1
    if entry_min is None:
        entry_min = _DISPATCHER_ENTRY_MIN.get(slot, _DISPATCHER_ENTRY_MIN_DEFAULT)
    _verify_dispatcher_allowlist(slot, insns, switch_addr, restore_addr,
                                entry_min=entry_min)
    if tam_mpr_addrs:
        _verify_dispatcher_restore_epilogue(slot, insns, restore_addr)
    if slot in (0x42, 0x43):
        _verify_result_p(slot, insns, jsr_body_addr, restore_addr,
                         branch_edges)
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


def _verify_dispatcher_branches(slot: int, insns, branch_edges,
                                tam_mpr_addrs, jsr_body_addr,
                                entry_min=None) -> None:
    """R3-02/#1186: only the exact slot-$34 carry-merge diamond may branch.

    Slot $34's FAR_RESULT_CARRY contract IS the diamond, so its absence is a
    failure too: without branches the in-place saved-P merge never runs, and
    the $34 restore-epilogue exemption (which assumes the diamond pins the
    exact restore) would otherwise go unchecked.
    """
    if slot == 0x34:
        if not branch_edges:
            raise ValueError('slot $34 dispatcher: carry-merge diamond required '
                             '(FAR_RESULT_CARRY contract) but no branches found')
        _verify_slot34_carry_diamond(insns, branch_edges, tam_mpr_addrs, jsr_body_addr)
    elif slot in _SP_GUARD_SLOTS:
        _verify_sp_guard(slot, insns, branch_edges, tam_mpr_addrs, jsr_body_addr,
                         entry_min)
    elif branch_edges:
        raise ValueError(f'slot ${slot:02X} dispatcher has branches but only slot $34 '
                         'carry-merge diamond and the $41/$44/$4F SP guard are allowed')


def _imm8(operand: str):
    """Immediate byte from a decoded `#$XX` operand, else None."""
    op = operand.strip().lower()
    if not op.startswith('#$'):
        return None
    try:
        return int(op[2:], 16)
    except ValueError:
        return None


# #1233: the SP guard is the first nine dispatcher instructions after the
# entry php/sei ($41/$44/$4F). Pinning the whole prefix (not just the
# neighbourhood of the first branch) makes the guard's position and its branch
# positions part of the proof: an inserted instruction, a moved probe or a
# swapped compare/branch cannot keep the same neighbourhood checks satisfied.
_SP_GUARD_SHAPE = ('php', 'sei', 'phx', 'tsx', 'cpx',
                   'bcc', 'cpx', 'bcs', 'plx')
# Bytes pushed above X by the guard prologue: caller JSR 2 + entry PHP 1 + PHX 1.
_SP_GUARD_PROBE_BYTES = 4
# Caller-SP ceiling per guarded slot (Owner ruling, #1241 R1). $41/$4F push a
# 4-byte operand block before the JSR, so caller_SP > $FB starts those pushes at
# caller_SP + 4 > $FF: they wrap through $00 and the 4-byte stack operand access
# can cross the $2100-$21FF stack page, so $FC-$FF is REJECTED there. $44 has no
# such operand block and keeps the default $FF, where the upper compare is the
# WRAP threshold: X = $FC..$FF is exactly caller_SP $00..$03 (the 8-bit
# subtraction wrapped).
_SP_GUARD_CALLER_SP_MAX = {0x41: 0xFB, 0x43: 0xFF, 0x44: 0xFF, 0x4F: 0xFB}


def _sp_guard_max_x(slot: int) -> int:
    """Upper compare immediate: reject X >= this, i.e. caller_SP > the ceiling."""
    return _SP_GUARD_CALLER_SP_MAX[slot] - _SP_GUARD_PROBE_BYTES + 1


def _verify_sp_guard(slot: int, insns, branch_edges, tam_mpr_addrs, jsr_body_addr,
                     entry_min=None) -> None:
    """#1233: exact caller-SP guard shape at the $41/$44/$4F dispatcher entry.

    Required shape (the first nine instructions, before the MPR6 save/switch
    and the frame pushes):
        php
        sei
        phx                 ; save X across the probe
        tsx                 ; X = S = caller_SP - 4
        cpx #(entry_min-2)  ; caller_SP >= entry_min + 2 (the API floor)
        bcc reject
        cpx #max_x         ; reject caller_SP > ceiling (and the wrapped $00-$03)
        bcs reject
        plx
        ...                 ; normal dispatcher
        rts
    reject:
        plx
        plp                 ; caller P restored (I included)
        sec                 ; defined reject signal: C = 1
        rts

    The expected compares are DERIVED, not hardcoded: the caller JSR pushed 2
    bytes, so caller_SP = entry_min + 2 at the floor; the entry PHP and the
    guard PHX push 2 more, so TSX yields X = caller_SP - 4, hence the lower
    immediate entry_min - 2. The upper immediate is max_x =
    _SP_GUARD_CALLER_SP_MAX[slot] - 4 + 1: $FF - 4 + 1 = $FC for $44 (the wrap
    threshold) and $FB - 4 + 1 = $F8 for $41/$4F (the operand-push ceiling).

    The lower compare is CPX (the probe reads X = S), both branches are at the
    exact pinned positions and target the SAME stub, and the stub is the final
    four instructions after the normal RTS. The stub is after the MPR6
    restore, so its PLP is not a mid-dispatcher PLP. Exactly two RTS exist
    (normal, then stub) and SEC appears only in the stub, so the normal and
    reject paths cannot be confused for one another.
    """
    if slot not in _SP_GUARD_SLOTS:
        raise ValueError(f'slot ${slot:02X} dispatcher: SP guard is only '
                         'contracted for $41/$44/$4F')
    if entry_min is None:
        entry_min = _DISPATCHER_ENTRY_MIN.get(slot, _DISPATCHER_ENTRY_MIN_DEFAULT)
    expected_low = entry_min + 2 - _SP_GUARD_PROBE_BYTES
    rows = [(a, m, o) for a, _s, _r, m, o in insns]
    prefix = tuple(row[1] for row in rows[:len(_SP_GUARD_SHAPE)])
    if prefix != _SP_GUARD_SHAPE:
        raise ValueError(
            f'slot ${slot:02X} dispatcher: SP guard must be the exact entry sequence '
            f'{" ".join(_SP_GUARD_SHAPE)}, got '
            f'{" ".join(prefix) or "<empty>"}')
    if len(branch_edges) != 2:
        raise ValueError(f'slot ${slot:02X} dispatcher: expected exactly 2 SP-guard '
                         f'branches, got {len(branch_edges)}')
    (bcc_addr, bcc_tgt), (bcs_addr, bcs_tgt) = branch_edges
    if (bcc_addr, bcs_addr) != (rows[5][0], rows[7][0]):
        raise ValueError(f'slot ${slot:02X} dispatcher: SP-guard branches at '
                         f'${bcc_addr:04X}/${bcs_addr:04X} != expected '
                         f'${rows[5][0]:04X}/${rows[7][0]:04X} (BCC then BCS)')
    if bcc_tgt != bcs_tgt:
        raise ValueError(f'slot ${slot:02X} dispatcher: SP-guard branches target '
                         f'${bcc_tgt:04X} and ${bcs_tgt:04X}, must be one stub')
    if bcc_tgt <= rows[8][0]:
        raise ValueError(f'slot ${slot:02X} dispatcher: SP-guard branch target '
                         f'${bcc_tgt:04X} is inside the guard (<= PLX at '
                         f'${rows[8][0]:04X}); reject stub must follow the '
                         'normal path')
    if tam_mpr_addrs and bcc_addr >= min(tam_mpr_addrs):
        raise ValueError(f'slot ${slot:02X} dispatcher ${bcc_addr:04X}: SP guard after '
                         'the MPR switch')
    if jsr_body_addr is not None and bcc_addr >= jsr_body_addr:
        raise ValueError(f'slot ${slot:02X} dispatcher ${bcc_addr:04X}: SP guard after '
                         'the body call')
    low = _imm8(rows[4][2])
    if low != expected_low:
        raise ValueError(f'slot ${slot:02X} dispatcher ${bcc_addr:04X}: SP-guard low '
                         f'compare {rows[4][2]} != #${expected_low:02X} '
                         '(caller-SP floor)')
    high = _imm8(rows[6][2])
    expected_high = _sp_guard_max_x(slot)
    if high != expected_high:
        raise ValueError(f'slot ${slot:02X} dispatcher ${bcc_addr:04X}: SP-guard upper '
                         f'compare {rows[6][2]} != #${expected_high:02X} '
                         f'(caller-SP ceiling ${_SP_GUARD_CALLER_SP_MAX[slot]:02X})')
    stub = [row for row in rows if row[0] == bcc_tgt]
    if len(stub) != 1:
        raise ValueError(f'slot ${slot:02X} dispatcher: SP-guard stub ${bcc_tgt:04X} is '
                         'not an instruction boundary')
    stub_index = next(i for i, row in enumerate(rows) if row[0] == bcc_tgt)
    if [row[1] for row in rows[stub_index:]] != ['plx', 'plp', 'sec', 'rts']:
        raise ValueError(f'slot ${slot:02X} dispatcher ${bcc_tgt:04X}: SP-guard stub must '
                         'be exactly plx/plp/sec/rts')
    rts_indexes = [i for i, row in enumerate(rows) if row[1] == 'rts']
    if rts_indexes != [stub_index - 1, len(rows) - 1]:
        raise ValueError(
            f'slot ${slot:02X} dispatcher: normal and reject paths are confused: '
            'expected the normal RTS immediately before the stub and the stub '
            f'RTS last, got RTS at '
            f'{[f"${rows[i][0]:04X}" for i in rts_indexes]}')
    if any(row[1] == 'sec' for row in rows[:stub_index]):
        raise ValueError(f'slot ${slot:02X} dispatcher: SEC is the reject signal and '
                         'must appear only in the reject stub')


def _verify_slot34_carry_diamond(insns, branch_edges, tam_mpr_addrs, jsr_body_addr):
    """R3-02: slot $34 only - exact carry-merge diamond in dispatcher.

    Allowed shape (after PHA/PHX/TSX, before restore load/TAM6). X is the
    exact in-page stack offset and every access uses base $2100 (a nonzero
    $21xx base plus a wrapped X would leave the stack page at low S):
      INX x6               (X = P0)
      BCC rc_clr
      LDA $2100,x
      ORA #$01
      BRA rc_set
    rc_clr:
      LDA $2100,x
      AND #$FE
    rc_set:
      STA $2100,x          (exact saved-P stack operand)
      DEX; DEX; DEX        (X = MPR6)
      LDA $2100,x          (mandatory restore load - must not be skipped)
      TAM #$40             (mandatory restore)
    Both paths join at rc_set before the mandatory restore load.
    """
    if len(branch_edges) != 2:
        raise ValueError(f'slot $34 dispatcher: expected exactly 2 carry-merge branches, got {len(branch_edges)}')
    # Build address->insn map
    by_addr = {a: (a, sz, raw, m, op) for a, sz, raw, m, op in insns}
    order = [a for a, *_ in insns]
    pos = {a: i for i, a in enumerate(order)}

    bcc_addr, bcc_tgt = branch_edges[0]
    bra_addr, bra_tgt = branch_edges[1]
    bcc_ins = by_addr.get(bcc_addr)
    bra_ins = by_addr.get(bra_addr)
    if bcc_ins is None or bra_ins is None:
        raise ValueError('slot $34 dispatcher: carry-merge branch address not in decoded spans')
    if bcc_ins[3] != 'bcc':
        raise ValueError(f'slot $34 dispatcher ${bcc_addr:04X}: first carry-merge branch must be BCC')
    if bra_ins[3] != 'bra':
        raise ValueError(f'slot $34 dispatcher ${bra_addr:04X}: second carry-merge branch must be BRA')
    if bcc_tgt not in pos or bra_tgt not in pos:
        raise ValueError('slot $34 dispatcher: carry-merge branch target not on instruction boundary')
    if bra_tgt <= bcc_tgt:
        raise ValueError('slot $34 dispatcher: carry-merge diamond join must be after clear path start')
    # rc_clr starts at bcc_tgt, rc_set starts at bra_tgt
    rc_clr = bcc_tgt
    rc_set = bra_tgt
    # Verify bcc falls through to lda $2100,x; ora #$01; bra rc_set
    bcc_i = pos[bcc_addr]
    rc_clr_i = pos[rc_clr]
    rc_set_i = pos[rc_set]
    # X is rebased to P0 by exactly six INX immediately before BCC.
    if bcc_i < 6:
        raise ValueError('slot $34 dispatcher: carry-merge BCC has no room for the six-INX P0 rebase')
    for back in (6, 5, 4, 3, 2, 1):
        a, _sz, _raw, m, _op = insns[bcc_i - back]
        if m != 'inx':
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected INX before carry-merge BCC, got {m.upper()}')
    if bcc_i >= 7:
        a, _sz, _raw, m, _op = insns[bcc_i - 7]
        if m == 'inx':
            raise ValueError(f'slot $34 dispatcher ${a:04X}: at most six INX may rebase X to P0 before BCC')
    # Expected sequence between bcc (exclusive) and rc_clr (exclusive): LDA $2100,x; ORA #$01; BRA rc_set
    # i.e. bcc_i+1 = LDA, bcc_i+2 = ORA, bcc_i+3 = BRA == bra_addr
    expected_set_path = [
        ('lda', '$2100,x'),
        ('ora', '#$01'),
        ('bra', None),  # target checked separately
    ]
    if bra_addr not in pos:
        raise ValueError('slot $34 dispatcher: BRA not in decoded spans')
    bra_i = pos[bra_addr]
    # Check set path: bcc+1, bcc+2, bcc+3==bra
    set_path_indices = [bcc_i + 1, bcc_i + 2, bcc_i + 3]
    if set_path_indices[-1] != bra_i or bra_i + 1 != rc_clr_i:
        # allow layout where bra is just before rc_clr
        pass
    # Strict layout check
    want = [bcc_i + 1, bcc_i + 2, bcc_i + 3]
    if want != [bcc_i + 1, bcc_i + 2, bra_i] or bra_i != bcc_i + 3 or rc_clr_i != bcc_i + 4:
        raise ValueError('slot $34 dispatcher: carry-merge set path layout does not match approved diamond')
    for idx, (em, eop) in zip(want, expected_set_path):
        a, sz, raw, m, op = insns[idx]
        if m != em:
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected {em.upper()} in carry-merge set path')
        if eop is not None and op.strip().lower() != eop:
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected {em.upper()} {eop}, got {m.upper()} {op}')
    # Verify bra targets rc_set
    if bra_tgt != rc_set:
        raise ValueError('slot $34 dispatcher: BRA must target carry-merge join (rc_set)')
    # Clear path at rc_clr: LDA $2100,x; AND #$FE
    if rc_set_i != rc_clr_i + 2:
        raise ValueError('slot $34 dispatcher: carry-merge clear path layout does not match approved diamond')
    for idx, (em, eop) in [(rc_clr_i, ('lda', '$2100,x')), (rc_clr_i + 1, ('and', '#$fe'))]:
        a, sz, raw, m, op = insns[idx]
        if m != em:
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected {em.upper()} in carry-merge clear path')
        if op.strip().lower() != eop:
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected {em.upper()} {eop}, got {m.upper()} {op}')
    # Join: STA $2100,x (exact saved-P operand)
    join_a, join_sz, join_raw, join_m, join_op = insns[rc_set_i]
    if join_m != 'sta' or join_op.strip().lower() != '$2100,x':
        raise ValueError(f'slot $34 dispatcher ${join_a:04X}: carry-merge join must be STA $2100,x (exact saved-P operand)')
    # After join: DEX x3 rebases X to MPR6, then the mandatory restore load and TAM.
    if rc_set_i + 5 >= len(insns):
        raise ValueError('slot $34 dispatcher: carry-merge join not followed by rebase/restore load/TAM')
    for step in (1, 2, 3):
        a, _sz, _raw, m, _op = insns[rc_set_i + step]
        if m != 'dex':
            raise ValueError(f'slot $34 dispatcher ${a:04X}: expected DEX after carry-merge join, got {m.upper()}')
    rest_a, rest_sz, rest_raw, rest_m, rest_op = insns[rc_set_i + 4]
    tam_a, tam_sz, tam_raw, tam_m, tam_op = insns[rc_set_i + 5]
    if rest_m != 'lda' or rest_op.strip().lower() != '$2100,x':
        raise ValueError(f'slot $34 dispatcher ${rest_a:04X}: expected LDA $2100,x (mandatory MPR6 restore load) after carry-merge join')
    if tam_m != 'tam' or tam_op.strip().lower() != '#$40':
        raise ValueError(f'slot $34 dispatcher ${tam_a:04X}: expected TAM #$40 (mandatory MPR6 restore) after restore load')
    # Ensure no branch skips the restore load/TAM/JSR - already structurally impossible given exact layout,
    # but be explicit: only the two diamond branches exist.
    for ba, bt in branch_edges:
        # branch targets must be rc_clr or rc_set only
        if bt not in (rc_clr, rc_set):
            raise ValueError(f'slot $34 dispatcher ${ba:04X}: branch target ${bt:04X} not in approved carry-merge diamond')
    # Ensure restore TAM is the one in tam_mpr_addrs and is the restore (after JSR)
    if jsr_body_addr is not None and not (jsr_body_addr < tam_a):
        raise ValueError('slot $34 dispatcher: carry-merge restore TAM must be after body JSR')
    # The diamond must not skip any required TAM or JSR (R3-02).
    for ba, bt in branch_edges:
        for ta in tam_mpr_addrs:
            if ba < ta < bt:
                raise ValueError(f'slot $34 dispatcher ${ba:04X}: branch skips TAM at ${ta:04X}')
        if jsr_body_addr is not None and ba < jsr_body_addr < bt:
            raise ValueError(f'slot $34 dispatcher ${ba:04X}: branch skips body JSR at ${jsr_body_addr:04X}')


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
    mpr_ops = []  # (address, mnemonic, imm)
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
            imm = raw[1] if len(raw) > 1 else 0
            allowed_masks = _BODY_MPR_ALLOW.get(slot, frozenset())
            if not allowed_masks:
                raise ValueError(f'slot ${slot:02X} body ${address:04X}: MPR op '
                                 f'{mnemonic.upper()} #${imm:02X} not allowed for this slot')
            if imm not in allowed_masks:
                raise ValueError(f'slot ${slot:02X} body ${address:04X}: MPR op '
                                 f'{mnemonic.upper()} #${imm:02X} mask not in slot allow contract')
            if imm & 0xC0:
                raise ValueError(f'slot ${slot:02X} body ${address:04X}: MPR op '
                                 f'{mnemonic.upper()} #${imm:02X} touches MPR6/MPR7')
            mpr_ops.append((address, mnemonic, imm))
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

    # R1-01: for slots with MPR ops, verify save/switch/restore and no bypass.
    if mpr_ops:
        _verify_body_mpr_window(bank_bytes, spans, slot, img_base, mpr_ops, deadline=deadline)


def _verify_body_mpr_window(bank_bytes, spans, slot: int, img_base: int, mpr_ops, deadline=None):
    """R1-01/R2-02: verify MPR0 save/switch/restore window for allowed slots.

    Conservative slot-specific structural contract: do not accept TMA/TAM count/order alone.
    For slot $34, require the approved linked shape: SEI before switch, TMA#1;PHA save,
    LDA#$FF;TAM#1 switch, restore via TYA;TAM#1 with Y loaded from saved MPR0 (PLA;TAY),
    no CLI/PLP/RTI/BRK/RTS inside window, no branch/jump entering or escaping window,
    and final TAM restores saved value (not constant FF).
    """
    insns = []
    for address, size in spans:
        raw = bytes(bank_bytes[address - img_base:address - img_base + size])
        length, mnemonic, operand = decode(raw, address, deadline=deadline)
        insns.append((address, size, raw, mnemonic, operand))
    tma_ops = [(a, m, imm) for a, m, imm in mpr_ops if m == 'tma']
    tam_ops = [(a, m, imm) for a, m, imm in mpr_ops if m == 'tam']
    if not tam_ops:
        return
    if not tma_ops or min(a for a, _, _ in tma_ops) > min(a for a, _, _ in tam_ops):
        raise ValueError(f'slot ${slot:02X} body: TAM before TMA save (MPR0 save/restore violated)')
    switch_addr = min(a for a, _, _ in tam_ops)
    restore_addr = max(a for a, _, _ in tam_ops)
    if switch_addr == restore_addr:
        raise ValueError(f'slot ${slot:02X} body ${switch_addr:04X}: MPR0 switched but never restored')
    # #1082: the window starts at the MPR0 save (TMA), not the switch. An
    # outside entry into the save/switch/restore sequence - including exactly
    # at switch_addr - would re-run the save or skip it and corrupt MPR0.
    save_addr = max(a for a, _, _ in tma_ops if a < switch_addr)
    # General window invariants
    sei_seen = False
    for address, size, raw, mnemonic, operand in insns:
        if address < save_addr:
            if mnemonic == 'sei':
                sei_seen = True
            if mnemonic in ('cli', 'plp'):
                # R3-01: CLI/PLP before switch invalidates IRQ mask; do not allow.
                sei_seen = False
            continue
        if address > restore_addr:
            continue
        if address == restore_addr:
            continue
        if mnemonic == 'rts':
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: RTS inside MPR0 window before restore')
        if mnemonic in ('brk', 'rti'):
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: {mnemonic.upper()} inside MPR0 window before restore')
        if mnemonic in ('cli', 'plp'):
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: {mnemonic.upper()} re-enables IRQ inside MPR0 window')
        target = None
        if mnemonic in ('jmp', 'jsr'):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
        if target is not None:
            # R3-01: no control-flow bypass in MPR0 window (internal or escaping).
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: {mnemonic.upper()} '
                             f'${target:04X} breaks MPR0 window control-flow contract')
    if not sei_seen:
        raise ValueError(f'slot ${slot:02X} body: MPR0 window without prior SEI')
    # Also reject branches outside window that jump into window (mid-entry)
    for address, size, raw, mnemonic, operand in insns:
        if save_addr <= address <= restore_addr:
            continue
        target = None
        if mnemonic in ('jmp', 'jsr'):
            target = raw[1] | (raw[2] << 8)
        elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
        # R3-01/#1082: no outside entry into the save/switch/restore window
        # (including the exact switch_addr boundary and the pre-switch save).
        if target is not None and save_addr <= target <= restore_addr:
            raise ValueError(f'slot ${slot:02X} body ${address:04X}: {mnemonic.upper()} '
                             f'${target:04X} enters MPR0 window mid-sequence')

    # Slot-specific strict shape for $34: prove saved MPR0 value is restored.
    if slot == 0x34:
        _verify_slot34_mpr0_shape(insns, switch_addr, restore_addr)


def _verify_slot34_mpr0_shape(insns, switch_addr, restore_addr):
    """R3-01: slot $34 approved exact conservative body shape.

    The slot $34 MPR0 window is small and security-sensitive; accept only the
    approved sequence/operands with a single validation BCS to the reject tail.
    This prevents control-flow bypass, IRQ unmask, and stack/save/restore tricks
    that lexical anchor checks cannot prove safe.
    """
    if not insns:
        raise ValueError('slot $34 body: empty')
    # Expected full body sequence: (mnemonic, operand_lower_or_None, kind)
    # kind: 'exact' | 'bcs_reject'
    expected = [
        ('php', '', 'exact'),                # 0 save caller P before the range CMP
        ('cmp', '#$02', 'exact'),             # 1 validate
        ('bcs', None, 'bcs_reject'),          # 2 reject branch (only allowed branch)
        ('sei', '', 'exact'),                 # 3
        ('phy', '', 'exact'),                 # 4
        ('pha', '', 'exact'),                 # 5 save A
        ('tma', '#$01', 'exact'),             # 6 save MPR0
        ('pha', '', 'exact'),                 # 7
        ('lda', '#$ff', 'exact'),             # 8
        ('tam', '#$01', 'exact'),             # 9 switch (switch_addr)
        ('lda', '#$0f', 'exact'),             # 10
        ('sta', 'a:$00', 'exact'),            # 11 VDC AR
        ('pla', '', 'exact'),                 # 12 restore saved MPR0
        ('tay', '', 'exact'),                 # 13
        ('pla', '', 'exact'),                 # 14 restore A
        ('sta', '$2243', 'exact'),            # 15 mirror
        ('sta', 'a:$02', 'exact'),            # 16 VDC DCR low
        ('pha', '', 'exact'),                 # 17 preserve A
        ('tya', '', 'exact'),                 # 18
        ('tam', '#$01', 'exact'),             # 19 restore (restore_addr)
        ('pla', '', 'exact'),                 # 20 restore A
        ('ply', '', 'exact'),                 # 21
        ('plp', '', 'exact'),                 # 22 restore caller P (C is result)
        ('clc', '', 'exact'),                 # 23
        ('rts', '', 'exact'),                 # 24 ok return
        ('plp', '', 'exact'),                 # 25 reject: restore caller P
        ('sec', '', 'exact'),                 # 26 reject
        ('rts', '', 'exact'),                 # 27 reject return
    ]
    if len(insns) != len(expected):
        raise ValueError(f'slot $34 body: expected {len(expected)} instructions, got {len(insns)} '
                         '(exact approved shape required)')
    # Verify addresses/switch/restore anchors match expected positions
    if insns[9][0] != switch_addr:
        raise ValueError('slot $34 body: MPR0 switch not at approved sequence position')
    if insns[19][0] != restore_addr:
        raise ValueError('slot $34 body: MPR0 restore not at approved sequence position')
    reject_addr = insns[25][0]
    for i, (address, size, raw, mnemonic, operand) in enumerate(insns):
        em, eop, kind = expected[i]
        if mnemonic != em:
            raise ValueError(f'slot $34 body ${address:04X}: expected {em.upper()}, got {mnemonic.upper()} '
                             '(exact approved shape required)')
        op_norm = operand.strip().lower()
        if kind == 'bcs_reject':
            target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
            if target != reject_addr:
                raise ValueError(f'slot $34 body ${address:04X}: BCS target ${target:04X} != '
                                 f'reject ${reject_addr:04X} (only approved validation branch allowed)')
        elif kind == 'exact':
            ok = op_norm == eop
            if not ok:
                # da65 formatting tolerance for absolute forced operands
                aliases = {eop}
                if eop == 'a:$00':
                    aliases.add('a:$0000')
                if eop == 'a:$02':
                    aliases.add('a:$0002')
                ok = op_norm in aliases
            if not ok:
                raise ValueError(f'slot $34 body ${address:04X}: expected {em.upper()} {eop}, '
                                 f'got {mnemonic.upper()} {operand} (exact approved shape required)')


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
        if 'duplicate external' in text:
            detail = next((line.strip() for line in
                           ((error.stderr or '') + (error.stdout or '')).splitlines()
                           if 'duplicate' in line.lower()), '')
            raise ValueError(
                f'bank {bank} duplicate external definition: a bank body defines a '
                f'symbol that the bank0 shared-routine object already exports ({detail})') from error
        if 'unresolved external' in text:
            raise ValueError(
                f'bank {bank} unresolved external: a bank body imports a symbol that '
                'is not a resolved bank0 shared routine') from error
        raise


def verify_multibank(bank0, bank1_or_data, data_or_dbg=None, dbg_or_overridden=None,
                     bank1_dbg_or_extra=None, overridden_set=None, deadline=None,
                     map_path=None, extra_banks=None, shared_resolved=None):
    """Map-driven structural verification (multi-slot ledger; not a generic linker).

    Backward-compatible signature:
      old: (bank0, bank1, data, dbg, bank1_dbg, overridden_set, deadline=None, map_path=None)
      new: (bank0, data, dbg, overridden_set, extra_banks={n:(bytes,dbg),...}, deadline=None, map_path=None)
    """
    # Detect old vs new calling convention.
    if isinstance(bank1_or_data, (bytes, bytearray)) and isinstance(data_or_dbg, (bytes, bytearray)):
        # Old: (bank0, bank1, data, dbg, bank1_dbg, overridden_set, ...)
        bank1 = bytes(bank1_or_data)
        data = bytes(data_or_dbg)
        dbg = dbg_or_overridden
        bank1_dbg = bank1_dbg_or_extra
        extra = {1: (bank1, bank1_dbg)}
    else:
        # New: (bank0, data, dbg, overridden_set, extra_banks=..., ...)
        data = bytes(bank1_or_data)
        dbg = data_or_dbg
        overridden_set = dbg_or_overridden
        extra = bank1_dbg_or_extra if isinstance(bank1_dbg_or_extra, dict) else extra_banks
        if extra is None:
            extra = {}
        # normalize
        extra = {int(k): (bytes(v[0]), v[1]) for k, v in extra.items()}

    if not isinstance(overridden_set, set):
        try:
            overridden_set = set(overridden_set)
        except TypeError:
            raise ValueError('overridden_set is not a set of slots')

    if len(data) != IMAGE_BYTES:
        raise ValueError(f'multibank image size {len(data)} != {IMAGE_BYTES}')
    if len(bank0) != BANK_BYTES:
        raise ValueError(f'bank0 size {len(bank0)} != {BANK_BYTES}')
    for b, (bb, _bd) in extra.items():
        if len(bb) != BANK_BYTES:
            raise ValueError(f'bank{b} size {len(bb)} != {BANK_BYTES}')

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
    data_banks = ledger['data_banks']
    code_data_banks = ledger['code_data_banks']
    shared_bank0 = ledger['shared_bank0']
    shared_names = ledger['shared_names']
    # Named shared routines: the map never pins an address. The caller must
    # supply addresses resolved from the linked bank0 labels, exactly for the
    # declared names, inside the bank0 window. Missing/extra/stale entries are
    # refused rather than silently ignored.
    if shared_names:
        if not isinstance(shared_resolved, dict):
            raise ValueError('shared_routines.bank0 names require addresses resolved '
                             'from the linked bank0 labels')
        if set(shared_resolved) != set(shared_names):
            raise ValueError('resolved shared routines do not match the map names '
                             f'(map {sorted(shared_names)}, resolved '
                             f'{sorted(shared_resolved)})')
        wstart, wend = banks[0]['window_start'], banks[0]['window_end']
        for name, address in sorted(shared_resolved.items()):
            if not isinstance(address, int) or isinstance(address, bool):
                raise ValueError(f'shared routine {name} has no integer address')
            if not (wstart <= address < wend):
                raise ValueError(f'shared routine {name} ${address:04X} is outside the '
                                 f'bank0 window ${wstart:04X}-${wend:04X}')
        shared_bank0 = sorted(set(shared_bank0) | set(shared_resolved.values()))
    # Declared-slot coverage: every mapped slot must be a built override.
    for slot in sorted(slots):
        if slot not in overridden_set:
            raise ValueError(f'map slot ${slot:02X} is not a built override (undeclared slot)')
    # A data-only or code+data bank is never an API/dispatcher execution target,
    # even if a caller-side verifier is given a hand-built slot record.
    for slot, spec in sorted(slots.items()):
        for target in (spec['bank'], spec['dispatcher_bank'], spec['body_bank']):
            if target in data_banks:
                raise ValueError(f'map slot ${slot:02X} targets data-only bank {target} '
                                 '(no API/dispatcher semantics)')
            if target in code_data_banks:
                raise ValueError(f'map slot ${slot:02X} targets code+data bank {target} '
                                 '(no API/dispatcher semantics)')
    # Image coverage: bank0 and every declared extra bank must match; undeclared padding.
    if bytes(data[:BANK_BYTES]) != bytes(bank0):
        raise ValueError('image bank0 does not match linked bank0 (logical-physical mismatch)')
    for bank in sorted(banks):
        if bank == 0:
            continue
        if bank not in extra:
            raise ValueError(f'map declares bank{bank} with no built image '
                             '(undeclared/unbuilt bank)')
        bb, _bd = extra[bank]
        seg = bytes(data[bank * BANK_BYTES:(bank + 1) * BANK_BYTES])
        if seg != bytes(bb):
            raise ValueError(f'image bank{bank} does not match linked bank{bank} (logical-physical mismatch)')
    for i in range(NUM_BANKS):
        if i in banks:
            continue
        seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
        if seg != b'\xFF' * BANK_BYTES:
            raise ValueError(f'bank{i} not all padding')
    # Each mapped extra bank must carry real linked code.
    for slot, spec in slots.items():
        bank = spec['bank']
        if bank == 0:
            continue
        bb = extra[bank][0]
        if bb == b'\xFF' * BANK_BYTES:
            raise ValueError(f'bank{bank} is all padding (no code linked)')
        if bb[0] == 0xFF:
            raise ValueError(f'bank{bank} entry is padding, not linked code')
    # A data-only bank must carry real data (never an empty/unknown bank), and
    # its linked segments must match the declared window (never just 8 KiB).
    for bank in sorted(data_banks):
        bb, bd = extra[bank]
        if bb == b'\xFF' * BANK_BYTES:
            raise ValueError(f'data-only bank{bank} is all padding (no data linked)')
        _verify_data_bank(bank, bd, banks)
    # A code+data bank carries both objects; each kind's linked extents and the
    # declared execution entries are checked against the declared window.
    for bank in sorted(code_data_banks):
        bb, bd = extra[bank]
        if bb == b'\xFF' * BANK_BYTES:
            raise ValueError(f'code+data bank{bank} is all padding (no content linked)')
        declaration = code_data_banks[bank]
        _verify_code_data_bank(bank, bd, banks, declaration['code'],
                               declaration['data'], declaration['entries'], dbg)
    # Shared-routine actual placement.
    bank0_starts = _instruction_starts(dbg)
    for addr in shared_bank0:
        if addr not in bank0_starts:
            raise ValueError(f'declared shared routine ${addr:04X} is not '
                             'linked bank0 code')
    # Per-slot ledger enforcement.
    for slot in sorted(slots):
        spec = slots[slot]
        bank = spec['bank']
        if bank == 0:
            raise ValueError(f'map slot ${slot:02X} bank0 unsupported as extra body bank')
        if bank not in extra:
            raise ValueError(f'map slot ${slot:02X} bank{bank} has no built image '
                             '(undeclared/unbuilt bank)')
        bank_bytes, bank_dbg = extra[bank]
        _verify_dispatcher_slot(bank0, dbg, slot, spec['entry'], spec['body_start'],
                                bank, banks, deadline=deadline)
        _verify_body_slot(bank_bytes, bank_dbg, slot, bank, spec['body_start'],
                          shared_bank0, banks, dbg, deadline=deadline)
        if slot in (0x42, 0x43):
            _verify_div_body_frame(bank0, dbg, bank_bytes, bank_dbg, slot,
                                   spec['body_start'], deadline=deadline)
    # Generic linker: content-bound physical position verify.
    expected = {0: bank0}
    for b, (bb, _bd) in extra.items():
        expected[b] = bb
    verify_physical_positions(data, expected)



def run_profile(output, mode="debug", deadline=None, variant_sources=None,
                profile_id=PROFILE_ID, rom_name=ROM_NAME, root=None, map_path=None):
    """Build the experimental multibank ROM.

    `variant_sources` optionally replaces dispatcher/body assembly with
    instrumented text for witness builds. Accepted forms (backward compat):
      {'dispatcher': asm_text, 'body': asm_text}  # applies to SLOT_POC
      {'slots': {slot: {'dispatcher':..., 'body':...}, ...}}
    Variants are recorded in the manifest and still pass structural verification.

    `profile_id`/`rom_name` can be overridden by the normal DEV build to
    apply the same multibank layout under the standard profile/filename.
    `root`/`map_path` allow building from a caller-specified source tree.
    """
    if variant_sources is not None:
        if not isinstance(variant_sources, dict):
            raise ValueError('variant_sources must be an object')
        if 'slots' in variant_sources:
            bad = set(variant_sources) - {'slots'}
            if bad:
                raise ValueError("variant_sources keys must be {'slots'} or {'dispatcher','body'}")
        elif set(variant_sources) - {"dispatcher", "body"}:
            raise ValueError("variant_sources keys must be a subset of {'dispatcher', 'body'}")
    if mode not in ("debug", "release"):
        raise ValueError("MODE must be debug or release")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    src_root = Path(root) if root is not None else ROOT
    map_file = Path(map_path) if map_path is not None else (src_root / "spec" / "multibank_map.json")
    map_dict = load_multibank_map(map_file, expected_profile=profile_id)
    slots_info = map_dict['slots']  # int slot -> spec
    data_banks = map_dict['data_banks']  # int bank -> repo-relative data source
    code_data_banks = map_dict['code_data_banks']  # int bank -> {code, data, entries}
    map_slots = sorted(slots_info.keys())

    slots = load_slots()
    folder = src_root / "src" / "overrides"
    ov = {}
    # Mapped slots are normally represented by their dispatcher, not their
    # override. A residual override is still linked into bank0 when it defines
    # a declared shared routine (e.g. $43's div16u_finish tail, reached by the
    # banked $42/$43 bodies). It is NOT part of overridden_set: the API entry
    # comes from the dispatcher.
    mapped_shared = []
    for p in folder.glob("slot_*.s"):
        num = int(p.stem.removeprefix("slot_"), 16)
        if num in slots_info:
            if exports_shared_routine(p.read_text(encoding="utf-8"),
                                      map_dict['shared_names']):
                mapped_shared.append(p)
            continue
        if profile_id == PROFILE_ID and num in EXPERIMENTAL_OVERRIDE_EXCLUSIONS:
            continue
        ov[num] = p
    overridden_set = set(ov) | set(map_slots)

    # Normalize variant_sources to per-slot form (R1-05 fail-closed).
    per_slot_variants = {}
    if variant_sources:
        if 'slots' in variant_sources:
            slots_val = variant_sources['slots']
            if not isinstance(slots_val, dict):
                raise ValueError('variant_sources.slots must be an object')
            for k, v in slots_val.items():
                if isinstance(k, str):
                    try:
                        s = int(k, 16)
                    except ValueError as e:
                        raise ValueError(f'variant_sources slot key {k!r} is not valid hex') from e
                elif isinstance(k, int) and not isinstance(k, bool):
                    s = k
                else:
                    raise ValueError(f'variant_sources slot key {k!r} has unexpected type')
                if not (0 <= s <= 0xFF):
                    raise ValueError(f'variant_sources slot ${s:X} out of range')
                if s not in map_slots:
                    raise ValueError(f'variant_sources references undefined slot ${s:02X}')
                if not isinstance(v, dict):
                    raise ValueError(f'variant_sources for slot ${s:02X} must be an object')
                bad_keys = set(v) - {'dispatcher', 'body'}
                if bad_keys:
                    raise ValueError(f'variant_sources for slot ${s:02X} has unexpected keys: {sorted(bad_keys)}')
                for vk in ('dispatcher', 'body'):
                    if vk in v and not isinstance(v[vk], str):
                        raise ValueError(f'variant_sources slot ${s:02X} {vk} must be a string')
                per_slot_variants[s] = v
        else:
            for vk in ('dispatcher', 'body'):
                if vk in variant_sources and not isinstance(variant_sources[vk], str):
                    raise ValueError(f'variant_sources {vk} must be a string')
            per_slot_variants[SLOT_POC] = variant_sources

    variant_hashes = None
    if per_slot_variants:
        variant_hashes = {}
        for s, v in per_slot_variants.items():
            h = {}
            for k in ('dispatcher', 'body'):
                if k in v:
                    h[k] = hashlib.sha256(v[k].encode()).hexdigest()
            variant_hashes[f'{s:02X}'] = h

    ca65, ld65 = executable("ca65"), executable("ld65")
    for tool in (ca65, ld65):
        v = _bounded_run([tool, "--version"], deadline=deadline, capture_output=True,
                         text=True, check=True)
        if DEPENDENCIES["cc65"]["revision"][:9] not in v.stdout + v.stderr:
            raise ValueError("assembler/linker does not report pinned cc65 build ID")

    gen = output / "api_table.s"
    gen.write_text(render_table(slots, overridden_set), encoding="utf-8")
    objs, includes = [], set()

    def _asm(src: Path, obj: Path, debug: bool = True, defines=()):
        dep = obj.with_suffix('.d')
        _bounded_run([ca65, str(src), *defines, '-o', str(obj), '--create-dep', str(dep),
                      *(['-g'] if debug else [])], deadline=deadline, check=True)
        dep_lines = dep.read_text(encoding='utf-8').splitlines()
        if dep_lines:
            includes.update(
                Path(d).resolve()
                for d in dep_lines[0].partition(':')[2].split()[1:]
            )
        objs.append(obj)

    _asm(gen, output / "api_table.o")
    # Normal DEV boot logo (Issue #1248): link the bank0 LOGO_CALL wrapper
    # only when the selected map declares the bank7 code_data logo bank and
    # the wrapper source is present. Otherwise assemble boot.s with
    # LOGO_DATA_PRESENT=0 so the reset path contains no logo call (synthetic
    # roots / maps without bank7). G5 builders never route through here:
    # they link bank0 API objects only and pad every other bank with $FF.
    _logo_call_src = src_root / "src" / "display" / "logo_display_call.s"
    _logo_enabled = 7 in code_data_banks and _logo_call_src.is_file()
    # Issue #1274: only the normal DEV image continues after the logo into the
    # existing media probe and CD load/execute path. G5 never reaches here and
    # the experimental profile keeps the stop loop unchanged.
    _boot_cd_continue = profile_id == "dev-multibank"
    _boot_defines = () if _logo_enabled else ('-D', 'LOGO_DATA_PRESENT=0')
    if _boot_cd_continue:
        _boot_defines += ('-D', 'BOOT_CD_CONTINUE')
    _asm(src_root / "src" / "boot.s", output / "boot.o",
         defines=_boot_defines)
    if _logo_enabled:
        _asm(_logo_call_src, output / "logo_display_call.o")
    if _boot_cd_continue:
        # Reuse the existing DEV CD path unchanged: the media probe, then the
        # READ(6)/RAM/execute entry. BOOT_CD_CONTINUE suppresses the loader's
        # own VECTORS (src/boot.s owns them) and MS_RES keeps the media result
        # out of cd_entry's $2300 result block.
        _asm(src_root / "src" / "boot_cd_continue.s", output / "boot_cd_continue.o")
        _asm(src_root / "src" / "cd_media_state.s", output / "cd_media_state.o",
             defines=('-D', 'MS_RES=$3F40'))
        _asm(src_root / "src" / "cd_toc_select.s", output / "cd_toc_select.o")
        _asm(src_root / "src" / "cd_load_exec_probe.s", output / "cd_load_exec_probe.o",
             defines=('-D', 'BOOT_CD_CONTINUE'))
        # Issue #1279: reuse the PUBLIC IPL loader core for the non-synthetic
        # (TOC-selected) path instead of the diagnostic PCEX header. The same
        # source stays the standalone test loader; IPL_SEL_RUNTIME takes the
        # INDEX 01 LBA from boot_cd_continue, IPL_BOOT_SEGMENT links it into
        # bank-0 BOOT, and IPL_NO_VECTORS keeps src/boot.s owning the vectors.
        _asm(src_root / "tests" / "integration" / "ipl_loader_rom.s",
             output / "ipl_loader.o",
             defines=('-D', 'IPL_PUBLIC', '-D', 'IPL_SEL_RUNTIME',
                      '-D', 'IPL_NO_VECTORS', '-D', 'IPL_BOOT_SEGMENT',
                      # Owner-approved (#1279/#844): invalidate the CR-shadow
                      # marker after the final body transfer, before IPLJMP.
                      '-D', 'IPL_C4_MARKER_INVALIDATE'))
    for i in sorted(ov):
        _asm(ov[i], output / (ov[i].stem + ".o"))
    # Distinct object names: the dispatcher below is slot_XX.o, so a mapped
    # slot's residual shared-routine override must not reuse that name.
    for path in sorted(mapped_shared):
        _asm(path, output / (path.stem + "_shared.o"))

    # Dispatchers for map slots (assembled into bank0).
    for slot in map_slots:
        sv = per_slot_variants.get(slot, {})
        disp_src = _slot_dispatcher_src(slot, src_root)
        if 'dispatcher' in sv:
            disp_src = output / f"variant_dispatcher_{slot:02X}.s"
            disp_src.write_text(sv['dispatcher'], encoding="utf-8")
        _asm(disp_src, output / f"slot_{slot:02X}.o")

    first_bank = output / "bank0.bin"
    _run_ld65_for_bank([ld65, "-C", str(src_root / "src" / "bank0.cfg"), "-o", str(first_bank),
                        "-m", str(output / "dev.map"), "-Ln", str(output / "dev.lbl"),
                        "--dbgfile", str(output / "dev.dbg"), *map(str, objs)],
                       0, deadline=deadline)
    bank0 = first_bank.read_bytes()
    dbg = parse_dbg((output / "dev.dbg").read_text(encoding="utf-8"))

    # Bank0 shared-routine symbol path (Issue #1020 unit (a)). The map lists
    # allowed routines by name; their addresses come from the linked bank0
    # label file, never from a hard-coded number. A generated no-bytes object
    # exports them as absolute symbols and is linked into every bank body, so a
    # body `.import` resolves at ld65 time (ca65 -D alone conflicts with
    # `.import`; the -D definitions feed the generated object instead).
    bank0_window = (map_dict['banks'][0]['window_start'],
                    map_dict['banks'][0]['window_end'])
    bank0_labels = parse_bank0_labels((output / "dev.lbl").read_text(encoding="utf-8"))
    shared_resolved = resolve_shared_routines(map_dict['shared_names'], bank0_labels,
                                              bank0_window)
    shared_obj = None
    if shared_resolved:
        shared_src = output / "bank0_shared.s"
        shared_src.write_text(render_shared_symbols_source(shared_resolved),
                              encoding="utf-8")
        shared_obj = output / "bank0_shared.o"
        _bounded_run([ca65, str(shared_src), '-o', str(shared_obj),
                      *[f'-D{name}=${address:04X}'
                        for name, address in sorted(shared_resolved.items())]],
                     deadline=deadline, check=True)

    # Build extra banks (one per map bank != 0).
    extra_banks = {}  # bank_num -> (bytes, dbg)
    for bank_num in sorted(int(k) for k in map_dict['banks'].keys() if str(k).isdigit() and int(k) != 0):
        # Bodies are linked in their DECLARED address order (body_start), so a
        # later-added slot does not shift an existing body's address. The map
        # body_start is verified against the linked label afterwards, so a
        # stale value fails closed instead of silently reordering.
        bank_slots = sorted((s for s in map_slots if slots_info[s]['bank'] == bank_num),
                            key=lambda s: (slots_info[s]['body_start'], s))
        if bank_num in data_banks:
            # Data-only bank: no API body, dispatcher or execution target. The
            # ledger already refused any slot reference; link data alone here.
            if bank_slots:
                raise ValueError(f'data-only bank{bank_num} owns API slots')
            cfg = _bank_cfg_src(bank_num, src_root)
            data_src = src_root / data_banks[bank_num]
            if not data_src.is_file():
                raise ValueError(f'data-only bank{bank_num} source missing: '
                                 f'{data_banks[bank_num]}')
            o = output / f"data_bank{bank_num}.o"
            dep = o.with_suffix('.d')
            _bounded_run([ca65, str(data_src), '-o', str(o), '--create-dep', str(dep), '-g'],
                         deadline=deadline, check=True)
            dep_lines = dep.read_text(encoding='utf-8').splitlines()
            if dep_lines:
                includes.update(
                    Path(d).resolve()
                    for d in dep_lines[0].partition(':')[2].split()[1:]
                )
            bank_bin = output / f"bank{bank_num}.bin"
            _run_ld65_for_bank([ld65, "-C", str(cfg), "-o", str(bank_bin),
                                "-m", str(output / f"bank{bank_num}.map"),
                                "--dbgfile", str(output / f"bank{bank_num}.dbg"),
                                str(o)],
                               bank_num, deadline=deadline)
            if not bank_bin.is_file():
                raise ValueError(f'data-only bank{bank_num} link did not produce '
                                 f'expected output {bank_bin.name} (split-output/different-output-file?)')
            bbytes = bank_bin.read_bytes()
            # Data-only means no API/shared-routine imports either.
            check_bank_linked_imports(
                (output / f"bank{bank_num}.map").read_text(encoding="utf-8"), set(), {})
            bdbg = parse_dbg((output / f"bank{bank_num}.dbg").read_text(encoding="utf-8"))
            _verify_single_output_file(bank_num, bdbg, bank_bin,
                                       f'data-only bank{bank_num}')
            extra_banks[bank_num] = (bbytes, bdbg)
            continue
        if bank_num in code_data_banks:
            # Code+data bank: non-API executable code and data in one window.
            # The ledger already refused any slot/API reference; link both declared
            # objects here. The bank is self-contained: only same-bank code/data
            # object references are allowed (CDB-4), never shared-routine or other
            # external/bank imports.
            if bank_slots:
                raise ValueError(f'code+data bank{bank_num} owns API slots')
            declaration = code_data_banks[bank_num]
            cfg = _bank_cfg_src(bank_num, src_root)
            bank_objs = []
            for kind in ('code', 'data'):
                source = declaration[kind]
                src = src_root / source
                if not src.is_file():
                    raise ValueError(f'code+data bank{bank_num} {kind} source missing: '
                                     f'{source}')
                o = output / _code_data_obj_name(bank_num, source)
                dep = o.with_suffix('.d')
                _bounded_run([ca65, str(src), '-o', str(o), '--create-dep', str(dep), '-g'],
                             deadline=deadline, check=True)
                dep_lines = dep.read_text(encoding='utf-8').splitlines()
                if dep_lines:
                    includes.update(
                        Path(d).resolve()
                        for d in dep_lines[0].partition(':')[2].split()[1:]
                    )
                bank_objs.append(o)
            bank_bin = output / f"bank{bank_num}.bin"
            _run_ld65_for_bank([ld65, "-C", str(cfg), "-o", str(bank_bin),
                                "-m", str(output / f"bank{bank_num}.map"),
                                "--dbgfile", str(output / f"bank{bank_num}.dbg"),
                                *map(str, bank_objs)],
                               bank_num, deadline=deadline)
            if not bank_bin.is_file():
                raise ValueError(f'code+data bank{bank_num} link did not produce '
                                 f'expected output {bank_bin.name} (split-output/different-output-file?)')
            bbytes = bank_bin.read_bytes()
            bdbg = parse_dbg((output / f"bank{bank_num}.dbg").read_text(encoding="utf-8"))
            _verify_single_output_file(bank_num, bdbg, bank_bin,
                                       f'code+data bank{bank_num}')
            check_code_data_bank_linked_imports(
                (output / f"bank{bank_num}.map").read_text(encoding="utf-8"),
                bank_num, declaration['code'], declaration['data'],
                (map_dict['banks'][bank_num]['window_start'],
                 map_dict['banks'][bank_num]['window_end']),
                bdbg)
            extra_banks[bank_num] = (bbytes, bdbg)
            continue
        if not bank_slots:
            continue
        cfg = _bank_cfg_src(bank_num, src_root)
        bank_objs = []
        for slot in bank_slots:
            sv = per_slot_variants.get(slot, {})
            body_src = _slot_body_src(slot, bank_num, src_root)
            if 'body' in sv:
                body_src = output / f"variant_body_{slot:02X}.s"
                body_src.write_text(sv['body'], encoding="utf-8")
            o = output / f"slot_{slot:02X}_bank{bank_num}.o"
            dep = o.with_suffix('.d')
            check_body_shared_imports(body_src.read_text(encoding="utf-8"),
                                      set(shared_resolved))
            _bounded_run([ca65, str(body_src), '-o', str(o), '--create-dep', str(dep), '-g'],
                         deadline=deadline, check=True)
            dep_lines = dep.read_text(encoding='utf-8').splitlines()
            if dep_lines:
                includes.update(
                    Path(d).resolve()
                    for d in dep_lines[0].partition(':')[2].split()[1:]
                )
            bank_objs.append(o)
        bank_bin = output / f"bank{bank_num}.bin"
        _run_ld65_for_bank([ld65, "-C", str(cfg), "-o", str(bank_bin),
                            "-m", str(output / f"bank{bank_num}.map"),
                            "--dbgfile", str(output / f"bank{bank_num}.dbg"),
                            *map(str, bank_objs),
                            *([str(shared_obj)] if shared_obj is not None else [])],
                           bank_num, deadline=deadline)
        bbytes = bank_bin.read_bytes()
        # Authoritative import gate: the ld65 map lists every external the
        # assembled objects really reference (source-directive bypasses and
        # same-bank resolution included), so validate it after the link.
        check_bank_linked_imports((output / f"bank{bank_num}.map").read_text(encoding="utf-8"),
                                  set(shared_resolved), shared_resolved)
        bdbg = parse_dbg((output / f"bank{bank_num}.dbg").read_text(encoding="utf-8"))
        extra_banks[bank_num] = (bbytes, bdbg)

    # Generic linker: assemble the fixed 256 KiB image.
    bank_bins = {0: bank0}
    for b, (bb, _bd) in extra_banks.items():
        bank_bins[b] = bb
    target = output / rom_name
    data = link_multibank_image(bank_bins)
    verify_multibank(bank0, data, dbg, overridden_set, extra_banks=extra_banks, deadline=deadline, map_path=map_file,
                     shared_resolved=shared_resolved)
    target.write_bytes(data)

    _ov_start, _ov_end = _overrides_extent(dbg)
    _bank_usage = [
        summarize_bank(0, dbg, "0xE000-0xFFFF", bank_image_offset(0),
                       extra_headroom=OVERLAY_FLOOR - _ov_end),
    ]
    for b in sorted(extra_banks):
        bb, bdbg = extra_banks[b]
        _bank_usage.append(summarize_bank(b, bdbg, "0xC000-0xDFFF", bank_image_offset(b)))
    print(format_usage_report(_bank_usage))

    prov_inputs = multibank_inputs(ov, frozenset(includes), root=src_root, map_path=map_file)
    try:
        map_rel = str(Path(map_file).resolve().relative_to(src_root.resolve())).replace('\\', '/')
    except Exception:
        raise ValueError(f'multibank map path must resolve inside root: {map_file!r}')
    manifest = {**source_provenance(src_root, ov, frozenset(includes), deadline=deadline),
                "status": "development-diagnostic-not-compatible-bios",
                "mode": mode, "profile": profile_id,
                "map_path": map_rel,
                "multibank_inputs_sha256": {n: hashlib.sha256(Path(p).read_bytes()).hexdigest()
                                            for n, p in sorted(prov_inputs.items())},
                "source_tree": _source_tree(deadline=deadline, root=src_root),
                "tool_versions": _actual_tool_versions(deadline=deadline),
                "run_conditions": {"mode": mode, "profile": profile_id,
                                   "python": sys.version.split()[0],
                                   "platform": sys.platform},
                "rom_bytes": IMAGE_BYTES, "rom_sha256": hashlib.sha256(data).hexdigest(),
                "bank0_sha256": hashlib.sha256(bytes(bank0)).hexdigest(),
                "cc65_revision": DEPENDENCIES["cc65"]["revision"],
                "bank_usage": _bank_usage,
                "linker": {"module": "tools/multibank_link.py", "banks": sorted(bank_bins.keys())},
                "overridden_slots": sorted(overridden_set),
                "unimplemented_slots": sorted(set(range(81)) - set(overridden_set)),
                "variant_sources_sha256": variant_hashes,
                "abi": "UNVERIFIED",
                "override_checks": "structural-only; behaviour and ABI not verified",
                "release_eligible": False}
    for b in sorted(extra_banks):
        bb, _ = extra_banks[b]
        manifest[f'bank{b}_sha256'] = hashlib.sha256(bytes(bb)).hexdigest()
    # Self-check: every map-declared per-bank hash is bound to the linked
    # image before the manifest is written (exact field set, no forgery).
    verify_bank_sha_bindings(data, manifest, map_dict)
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
