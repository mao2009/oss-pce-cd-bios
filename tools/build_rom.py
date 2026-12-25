#!/usr/bin/env python3
"""Build a DEV-ONLY System Card 3.0 API-entry diagnostic ROM.

Not a compatible BIOS. Every unimplemented API traps in a nonreturning loop,
with X carrying the API slot. Reset loops with X=$FF. No host-side HLE.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import hashlib
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# R5-1: every generator subprocess runs with a finite timeout derived from the
# session's remaining budget. Direct CLI use (deadline=None) still gets a
# finite default; never an unbounded wait.
_BOUNDED_DEFAULT_TIMEOUT = 30.0


def _timeout_for(deadline):
    """Remaining budget in seconds, or the finite default when deadline is None."""
    if deadline is None:
        return _BOUNDED_DEFAULT_TIMEOUT
    try:
        remaining = float(deadline) - time.monotonic()
    except (TypeError, ValueError):
        return _BOUNDED_DEFAULT_TIMEOUT
    if not math.isfinite(remaining) or remaining <= 0:
        raise subprocess.TimeoutExpired(cmd="pce-build-rom", timeout=max(0.0, remaining))
    return remaining


def _bounded_run(cmd, deadline=None, **kw):
    """subprocess.run with timeout= always set from remaining budget (R5-1)."""
    if "timeout" in kw:
        raise ValueError("timeout is derived from deadline; pass deadline instead")
    return subprocess.run(cmd, timeout=_timeout_for(deadline), **kw)

if __package__:
    from .environment import ROOT, DEPENDENCIES, executable
else:
    from environment import ROOT, DEPENDENCIES, executable
SLOTS_FILE = ROOT / 'spec' / 'api_slots.json'
FIRST_ENTRY = 0xE000
LAST_SLOT = 0x50
# Existing API bodies live in OVERRIDES below the $E800-$EFFF probe overlay.
# NEW API bodies may use OVERRIDES_HI, which bank0.cfg places at a fixed
# absolute start ($FF7A) shared by all profiles, growing toward VECTORS $FFF6.
OVERRIDES_SEGMENTS = ('OVERRIDES', 'OVERRIDES_HI')
PROBE_OVERLAY_END = 0xEFFF
# Static baseline of slots that already ship API bodies in OVERRIDES (existing
# APIs). This is an explicit policy constant, NOT derived from the ROM/code
# being verified: a slot present here must keep its body in OVERRIDES below the
# $E800-$EFFF probe overlay; only slots absent from this set (genuinely NEW
# APIs) may use OVERRIDES_HI (Owner ruling 1.A).
EXISTING_OVERRIDE_SLOTS = frozenset({
    0x1E, 0x21, 0x22, 0x23, 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32,
    0x34, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41,
    0x42, 0x43, 0x44, 0x45, 0x46, 0x4F,
})


def slot_may_use_overrides_hi(slot: int) -> bool:
    """Placement policy: only genuinely new API slots may use OVERRIDES_HI."""
    return int(slot) not in EXISTING_OVERRIDE_SLOTS
VECTORS_START = 0xFFF6
OVERRIDES_HI_START = 0xFF7A
# Explicit G5 loader build contract (Issue #1216): slots the G5 loader
# requires real bodies for. Any other slot present in src/overrides that is
# classified as excludable is a DEV-only body/dispatcher and is excluded
# from G5 builds. Excluding a required slot is a fail-closed error.
G5_REQUIRED_API_SLOTS = frozenset({0x02, 0x03, 0x24, 0x25, 0x2B, 0x2C, 0x35, 0x36})
# Slots that may be excluded from G5 builds (DEV-only API bodies or
# dispatchers that a bank0-only G5 image must not link). A slot present in
# src/overrides that is neither required nor excludable is NEVER excluded
# (fail safe): it keeps its real body in G5.
G5_EXCLUDABLE_API_SLOTS = frozenset({0x01, 0x10, 0x33, 0x3F, 0x42, 0x44, 0x45, 0x47, 0x4A})
G5_PROFILE_ID = "g5-experimental"
# Decision record (#1216, #1193, #1254, #1020):
#   $42 MA_DIV16S: excludable from G5 builds. In the normal DEV multibank map
#     $42 is a bank0 dispatcher that switches MPR6 to bank4 and JSRs $C000, but
#     G5 images are bank0 plus $FF padding in every other bank. Linking it
#     would execute $FF from the bank4 window with no return guarantee. G5
#     therefore keeps the fallback stub for $42 (no dispatcher, bank4 stays
#     $FF). This is a fail-closed safety exclusion, not an ABI change.
#   $3F MA_MUL8U, $44 MA_SQRT, $45 MA_SIN: same fail-closed reason (Owner
#     ruling, API-unit fail-closed). The normal DEV multibank map dispatches
#     each to a bank that a G5 image leaves $FF, so G5 keeps their fallback
#     stubs and drops their bank0 dispatchers. $46 MA_COS is deliberately NOT
#     excluded: it is a bank0 body whose only external transfer is the tail
#     `jmp api_slot_45`, so excluding $45 already resolves that jump to the
#     $45 fallback stub (proved by tests/host/test_g5_api_failclosed.py).
#     Excluding $46 as well would remove a working bank0 body for no safety
#     gain.
#   $47 MA_ATNI: excludable from G5 builds. Dependency evidence: no static/
#     dynamic/table call or real-core need in the G5 loader path; capacity is
#     recovered by dropping this DEV-only OVERRIDES_HI body.
#   $33 EX_DSPOFF: excludable from G5 builds (Owner ruling 2.A, this
#     round; DEV-limited). The G5 image keeps its experimental BOOT
#     implementation and redirects the $E099 table entry to it
#     (experimental_slot_33), so the linked OVERRIDES_HI body is not the
#     executed copy. Excluding it frees 41 B and was formally verified (link
#     OK, pre-patch identity exact, dispatch to BOOT, other APIs unchanged)
#     before this classification changed. The approval covers only this G5
#     exclusion: it does not promote the ABI/JSR/DEV_CALLABLE status or
#     release readiness.
#   $01 CD_RESET: excludable from G5 builds (this round; DEV-only). The G5
#     loader never calls the CD-ROM SCSI bus-reset service, so keeping its
#     fallback stub makes every G5 image byte-identical to the pre-$01 build
#     instead of re-pinning every G5 hash. The normal DEV ROM still links it;
#     this exclusion changes no ABI/JSR/DEV_CALLABLE status.
#   $10 AD_RESET: excludable from G5 builds (Round 45; DEV-only). Same reason:
#     the G5 loader path does not call the ADPCM reset service, so keeping the
#     fallback stub preserves every existing G5 pin. The normal DEV ROM links
#     it; no ABI/JSR/DEV_CALLABLE status changes.
#   $4A KEY_BIOS/EX_MEMOPEN: excludable from G5 builds (this round; DEV-only).
#     The normal DEV ROM links the OVERRIDES body (src/overrides/slot_4A.s)
#     at $E0DE; G5 stub images keep the fail-closed stub byte-identical, and G5
#     experimental images redirect $E0DE to the unchanged BOOT preservation body
#     src/ex_memopen.s. No ABI/JSR/DEV_CALLABLE status changes.
BANK_BYTES = 8192
IMAGE_BYTES = 256 * 1024


def verify_diagnostic_tail(data: bytes, original: bytes, code_end: int) -> None:
    """Check a diagnostic bank0 tail against the exact DEV-window contract.

    PROVENANCE: `original` MUST be the verified DEV ROM (every caller runs
    verify_dev_rom() on it before linking); this helper trusts that and does not
    re-prove it, so it never treats an arbitrary byte string as an API baseline.
    `data` is the full diagnostic image and `code_end` is the bank0 offset one past
    the diagnostic code ($1000 < code_end).

    The contract is the DEV layout, not blanket $FF padding:
      * code_end <= OVERRIDES_HI_START - FIRST_ENTRY (diagnostic code never
        overlaps the OVERRIDES_HI window);
      * [code_end, OVERRIDES_HI_START - FIRST_ENTRY) is $FF padding;
      * [OVERRIDES_HI_START - FIRST_ENTRY, VECTORS_START - FIRST_ENTRY) equals the
        base DEV ROM byte for byte, because that window may hold a genuine DEV API
        body.
    Vectors and other banks stay the caller's checks.
    """
    if len(data) != IMAGE_BYTES or len(original) != IMAGE_BYTES:
        raise ValueError(f'diagnostic and DEV ROM must both have {IMAGE_BYTES} bytes')
    hi_start = OVERRIDES_HI_START - FIRST_ENTRY
    vectors_start = VECTORS_START - FIRST_ENTRY
    if code_end <= 0x1000:
        raise ValueError(f'diagnostic code end ${FIRST_ENTRY + code_end:04X} must be above $F000')
    if code_end > hi_start:
        raise ValueError(f'diagnostic code ends at ${FIRST_ENTRY + code_end:04X}, '
                         f'overlapping the OVERRIDES_HI window at ${OVERRIDES_HI_START:04X}')
    if data[code_end:hi_start] != b'\xFF' * (hi_start - code_end):
        raise ValueError(f'unexpected non-$FF bytes between the diagnostic end and ${OVERRIDES_HI_START:04X}')
    if data[hi_start:vectors_start] != original[hi_start:vectors_start]:
        raise ValueError(f'diagnostic ${OVERRIDES_HI_START:04X}-${VECTORS_START - 1:04X} window '
                         'differs from the DEV ROM')


EXIT_OK, EXIT_ERROR, EXIT_BLOCKED = 0, 2, 3  # BLOCKED = expected release refusal, never a build error
# What the DEV images (bios-dev and the diagnostic probes) actually implement. They link
# src/overrides/*.s through assemble_api_objects(), so "NONE" would be false. This is one
# diagnostic slot, not ABI compatibility; the ROM stays abi: UNVERIFIED / release_eligible: false.
_DEV_OVERRIDE_SLOTS = [int(p.stem.removeprefix('slot_'), 16) for p in (ROOT / 'src' / 'overrides').glob('slot_*.s')]





class ReleaseBlocked(ValueError):
    """The release gate refused as designed (distinct from tool/build failures)."""


def load_slots(path: Path = SLOTS_FILE) -> list[dict]:
    payload = json.loads(path.read_text(encoding='utf-8'))
    slots = payload['slots']
    if payload.get('schema_version') != 1 or len(slots) != LAST_SLOT + 1:
        raise ValueError('Expected schema_version=1 and exactly 81 main API slots')
    for i, slot in enumerate(slots):
        if slot.get('id') != i or not isinstance(slot.get('candidate_name'), str):
            raise ValueError(f'Missing/out-of-order API slot {i:02X}')
        if not slot['candidate_name'] or any(c in slot['candidate_name'] for c in '\n\r\x00'):
            raise ValueError(f'Unsafe name at {i:02X}')
    return slots


def overrides(root: Path = ROOT) -> dict[int, Path]:
    result = {}
    folder = root / 'src' / 'overrides'
    for path in folder.glob('slot_*.s') if folder.exists() else ():
        try:
            num = int(path.stem.removeprefix('slot_'), 16)
        except ValueError as error:
            raise ValueError(f'Invalid override filename: {path.name}') from error
        if num < 0 or num > LAST_SLOT or path.stem != f'slot_{num:02X}':
            raise ValueError(f'Invalid override slot: {path.name}')
        if num in result:
            raise ValueError(f'Duplicate override {num:02X}')
        result[num] = path
    return result
def _dev_override_list() -> str:
    """Human-readable list of implemented DEV override slots, sorted by slot number.

    Display names come from spec/api_slots.json (the same input the API table
    is built from), never from a second hand-maintained list: a newly linked
    override cannot drift into an unnamed `slot_XX slot_XX` entry.
    """
    ov = overrides()
    names = {slot["id"]: slot["candidate_name"] for slot in load_slots()}
    parts = []
    for slot in sorted(ov):
        if slot not in names:
            raise ValueError(f"override slot ${slot:02X} has no spec/api_slots.json entry")
        parts.append(f"slot_{slot:02X} {names[slot]}")
    return ", ".join(parts) + " (project-own, DEV only)"
_API_IMPLEMENTATION = f'{_dev_override_list()}; '                       f'{81 - len(set(_DEV_OVERRIDE_SLOTS))} slots unimplemented'

# Public alias for backwards compatibility with diagnostics.py
API_IMPLEMENTATION = _API_IMPLEMENTATION




def g5_fail_closed_slots(root: Path = ROOT) -> frozenset[int]:
    """Bank-dispatched API slots a bank0-only G5 image cannot serve (#1241).

    Derived from the normal DEV multibank map, never hardcoded: a slot is
    fail-closed in G5 exactly when the map routes it through a bank0
    dispatcher into a non-bank0 body bank (an MPR6 switch into a window the
    bank0-only G5 image pads with $FF). A slot that is bank0-resident (absent
    from the map) is not classified, so the set shrinks automatically when an
    API moves back to bank0 instead of turning a working API into a reject.
    """
    _path, map_dict = _load_dev_multibank_map(root, profile="dev-multibank", required=True)
    slots = (map_dict or {}).get("slots", {})
    return frozenset(int(k, 16) for k, v in slots.items()
                     if v.get("dispatcher") == "bank0" and int(v.get("bank", 0)) != 0)


def validate_g5_build_contract(profile_id=G5_PROFILE_ID, excluded_slots=None,
                               required_slots=None, fail_closed_slots=None,
                               root: Path = ROOT):
    """Minimal explicit G5 build/exclusion contract (fail closed).

    Three classifications exist: required slots (must keep their body),
    excludable slots (DEV-only OVERRIDES_HI bodies that may be dropped), and
    G5-only fail-closed slots (bank-dispatched entries redirected to the
    generated stub, see g5_fail_closed_slots). A slot is never classified by
    scanning the filesystem and an unclassified slot is never excluded or
    fail-closed.
    """
    if profile_id != G5_PROFILE_ID:
        raise ValueError(f"G5 build contract violation: unknown profile {profile_id!r}")
    excluded = set(excluded_slots or ())
    required = set(required_slots or G5_REQUIRED_API_SLOTS)
    fail_closed = set(fail_closed_slots or ())
    conflict = (excluded | fail_closed) & required
    if conflict:
        raise ValueError("G5 build contract violation: required API(s) excluded or fail-closed: "
                         f"{sorted(f'${x:02X}' for x in conflict)}")
    unclassified = excluded - set(G5_EXCLUDABLE_API_SLOTS)
    if unclassified:
        raise ValueError("G5 build contract violation: unclassified API(s) excluded: "
                         f"{sorted(f'${x:02X}' for x in unclassified)}")
    if fail_closed:
        unclassified = fail_closed - g5_fail_closed_slots(root)
        if unclassified:
            raise ValueError("G5 build contract violation: API(s) fail-closed but not "
                             "bank-dispatched in the DEV multibank map: "
                             f"{sorted(f'${x:02X}' for x in unclassified)}")
    return True


def validate_prepatch_api_area(bank_bytes, original, *, excluded_slots,
                               api_reference=None):
    """Exact $E000-$EFFF pre-patch identity check for G5-style bank0 images.

    Without exclusions the API table/override area must equal the normal DEV
    ROM. When the G5 contract excludes a slot (e.g. $47), that body is replaced
    by its 5-byte fallback stub, which shifts every later stub/override address;
    the correct expectation is then an API-only reference linked from the same
    excluded object set, not the normal DEV ROM. Equality stays exact (no
    masked bytes): a reference is mandatory whenever slots are excluded.
    """
    if len(bank_bytes) < 0x1000 or len(original) < 0x1000:
        raise ValueError("G5 pre-patch API area: bank image is too short")
    excluded = set(excluded_slots or ())
    if api_reference is not None:
        # An explicit reference (e.g. a link that legitimately excludes the
        # normal-DEV LOGO_CALL wrapper) is authoritative even when no API
        # slot is excluded: compare against the same-object-set link.
        if len(api_reference) < 0x1000:
            raise ValueError("G5 pre-patch API area: API reference is too short")
        if bank_bytes[:0x1000] != api_reference[:0x1000]:
            raise ValueError("G5 pre-patch bank changed the API table/override area")
        return True
    if not excluded:
        if bank_bytes[:0x1000] != original[:0x1000]:
            raise ValueError("G5 pre-patch bank changed the API table/override area")
        return True
    if api_reference is None:
        raise ValueError("G5 pre-patch API area: excluded slots require an API reference")
    if len(api_reference) < 0x1000:
        raise ValueError("G5 pre-patch API area: API reference is too short")
    if bank_bytes[:0x1000] != api_reference[:0x1000]:
        raise ValueError("G5 pre-patch bank changed the API table/override area")
    return True


def assemble_api_objects(output: Path, mode: str = 'debug', root: Path = ROOT, deadline=None,
                      exclude_slots: set[int] | None = None,
                      required_slots: set[int] | None = None,
                      stub_slots: set[int] | None = None,
                      include_logo_wrapper: bool = True) -> list[Path]:
    """Assemble the generated API table plus every src/overrides/slot_XX.s object.

    Shared by the diagnostics that re-link bank0, so their API table and override
    area match the DEV ROM byte for byte. Returns objects in link order (generated
    table first, then overrides). Does not link or verify; the caller does that.

    Multibank-aware: mapped slots declared in the formal normal-dev multibank map
    are excluded from direct override assembly and their bank0 dispatchers are
    assembled instead (matching the normal dev-multibank build). The map is loaded
    via the strict normal-dev loader (fail-closed; no silent fallback).

    `stub_slots` is the G5-only fail-closed classification: those slots keep the
    generated fallback stub (X=slot) instead of a dispatcher. It is never used by
    the normal DEV build.

    `include_logo_wrapper` (Issue #1248): when True (default) the bank0
    LOGO_CALL wrapper object is assembled and appended, so diagnostic
    re-links keep the normal DEV $E000-$EFFF area byte-identical. G5
    builders pass False: their bank0-only images must not link the logo
    wrapper (bank7 stays $FF padding there). The wrapper is skipped when
    its source is absent from `root` (synthetic roots).
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    ca65 = executable('ca65')
    chosen = overrides(root)
    excluded = set(exclude_slots or ())
    stubbed = set(stub_slots or ())
    if required_slots is None:
        required = set(G5_REQUIRED_API_SLOTS)
    else:
        required = set(required_slots)
    if exclude_slots is not None:
        required = required | G5_REQUIRED_API_SLOTS
    # Explicit contract validation (fail closed).
    validate_g5_build_contract(profile_id=G5_PROFILE_ID,
                               excluded_slots=excluded,
                               required_slots=required,
                               fail_closed_slots=stubbed,
                               root=root)
    # Drop excluded and G5 fail-closed slots from the DEV override set: their
    # API table entries stay on the fallback stub (no body linked). Exclusions
    # keep unrelated DEV API bodies out of the G5 BOOT/CODE region; fail-closed
    # slots must not dispatch into a bank the G5 image does not contain.
    for slot in excluded | stubbed:
        chosen.pop(slot, None)
    # Strict normal-dev map load (R38-B01): no independent parse, no fallback.
    _map_path, map_dict = _load_dev_multibank_map(root, profile="dev-multibank", required=True)
    raw_slots = (map_dict or {}).get("slots", {})
    map_slots: dict[int, dict] = {}
    for k, v in (raw_slots.items() if isinstance(raw_slots, dict) else []):
        slot_num = int(k, 16)
        if slot_num in excluded or slot_num in stubbed:
            continue
        if slot_num not in chosen:
            raise ValueError(f"normal DEV multibank map references non-override slot ${k}")
        map_slots[slot_num] = v
    overridden_set = set(chosen) | set(map_slots)
    generated = output / 'api_table.s'
    generated.write_text(render_table(load_slots(), overridden_set), encoding='utf-8')
    objects = []
    for src in [generated, *[chosen[i] for i in sorted(chosen) if i not in map_slots]]:
        obj = output / (src.stem + '.o')
        debug = mode == 'debug' or (src != generated and src in chosen.values())
        _bounded_run([ca65, str(src), '-o', str(obj), *(['-g'] if debug else [])], deadline=deadline, check=True)
        objects.append(obj)
    # A mapped slot's residual override is still linked into bank0 when it
    # defines a declared shared routine (the $43 div16u_finish tail). Same
    # rule and object-name separation as build_multibank_experimental's ov
    # gathering, so diagnostic re-links match the normal DEV bank0 bytes.
    if __package__:
        from .build_multibank_experimental import exports_shared_routine
    else:
        from build_multibank_experimental import exports_shared_routine
    shared_names = [n for n in (map_dict or {}).get('shared_routines', {}).get('bank0', [])
                    if isinstance(n, str) and not n.strip().lower().startswith('0x')]
    for slot in sorted(map_slots):
        src = chosen.get(slot)
        if src is None or not src.is_file():
            continue
        if not exports_shared_routine(src.read_text(encoding='utf-8'), shared_names):
            continue
        obj = output / f"slot_{slot:02X}_shared.o"
        _bounded_run([ca65, str(src), '-o', str(obj), '-g'], deadline=deadline, check=True)
        objects.append(obj)
    # Assemble dispatchers for mapped slots (bank0).
    for slot in sorted(map_slots):
        disp = (root / "src" / "trampoline" / "multibank_dispatcher.s") if slot == 0x3F else (root / "src" / "trampoline" / f"multibank_dispatcher_{slot:02X}.s")
        if not disp.is_file():
            raise ValueError(f"multibank dispatcher source missing for mapped slot ${slot:02X}: {disp}")
        obj = output / (f"slot_{slot:02X}.o")
        _bounded_run([ca65, str(disp), '-o', str(obj), '-g'], deadline=deadline, check=True)
        objects.append(obj)
    if include_logo_wrapper:
        logo_src = root / 'src' / 'display' / 'logo_display_call.s'
        if logo_src.is_file():
            obj = output / 'logo_display_call.o'
            debug = mode == 'debug'
            _bounded_run([ca65, str(logo_src), '-o', str(obj), *(['-g'] if debug else [])], deadline=deadline, check=True)
            objects.append(obj)
    return objects


def render_table(slots: list[dict], overridden: set[int]) -> str:
    lines = [
        '; GENERATED -- never edit directly. See spec/api_slots.json and tools/build_rom.py.',
        '; 3-byte JMP entries at $E000 + slot*3. Candidate mapping; real boot unverified.',
        '.setcpu "huc6280"',
        '.segment "APITABLE"',
    ]
    for slot in slots:
        i = slot['id']
        lines += [f'    ; ${i:02X} {slot["candidate_name"]}', f'    jmp api_slot_{i:02X}']
    lines += ['', '.segment "FALLBACK"', '; Each unimplemented call: X=slot, then nonreturning diagnostic loop.']
    for slot in slots:
        i = slot['id']
        if i not in overridden:
            lines += [f'.export api_slot_{i:02X}', f'api_slot_{i:02X}:', f'    ldx #${i:02X}', '    jmp api_unimplemented']
        else:
            lines += [f'.import api_slot_{i:02X}']
    # Issue #692: exported so that the symbol is a global label in the object and in the -Ln label file.
    # An export adds no bytes: the image is unchanged (SHA-256 compared before and after the change).
    lines += ['.export api_unimplemented', 'api_unimplemented:', '@halt:', '    bra @halt', '']
    return '\n'.join(lines)

REL2 = {'bra', 'bsr', 'bcc', 'bcs', 'beq', 'bne', 'bmi', 'bpl', 'bvc', 'bvs'}  # target = pc + 2 + rel8
NO_FALLTHROUGH = {'jmp', 'rts', 'rti', 'bra'}
DA65_LINE = re.compile(r'^\s+(?:\w+:\s+)?(\S+)\s*([^;]*?)\s*;\s([0-9A-F]{4})\s((?:[0-9A-F]{2}\s)+)')


def parse_dbg(text: str) -> dict[str, list[dict[str, str]]]:
    """Parse ld65 --dbgfile records into {kind: [fields]}."""
    records: dict[str, list[dict[str, str]]] = {}
    for line in text.splitlines():
        kind, _, rest = line.partition(chr(9))  # ld65 separates the kind from its fields with a tab
        fields = {k: v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|[^,]*)', rest)}
        records.setdefault(kind, []).append(fields)
    return records


_DECODE_CACHE: dict[tuple[bytes, int], tuple[int, str, str]] = {}


def decode(raw: bytes, address: int, deadline=None) -> tuple[int, str, str]:
    """First instruction of `raw` (linked at `address`) per cc65's own da65 HuC6280 table: (length, mnemonic, operand).

    Reusing da65 (same pinned cc65 revision as ca65) avoids a hand-written length table that could
    become a verification blind spot. Undefined/truncated opcodes decode as '.byte'. Decoded at the
    real link address: da65 creates a label for every absolute operand that falls inside the range it
    disassembles, so decoding at address 0 mangled `stz a:$0000` (the label lands in column 0 and the
    line no longer matches) and split `sta a:$0002`. At the real address only a target inside the
    instruction's own span can split it, and that is rejected anyway.
    """
    key = (bytes(raw), int(address))
    hit = _DECODE_CACHE.get(key)
    if hit is not None:
        return hit
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / 'code.bin'
        binary.write_bytes(raw)
        text = _bounded_run([executable('da65'), '--cpu', 'huc6280', '--comments', '4', '--start-addr', str(address),
                               str(binary)], deadline=deadline, capture_output=True, text=True, check=True).stdout
    for m in map(DA65_LINE.match, text.splitlines()):
        if m:
            result = (len(m[4].split()), m[1].lower(), m[2])
            _DECODE_CACHE[key] = result
            return result
    raise ValueError('da65 produced no instruction')


def override_code(dbg: dict, slot: int) -> list[tuple[int, int]]:
    """(address, size) of every instruction span assembled from slot_XX.s, per ld65 debug info."""
    mods = {m['id'] for m in dbg.get('mod', []) if Path(m['name']).name == f'slot_{slot:02X}.o'}
    def _mod_match(f, mods):
        m = f.get('mod')
        if m is None:
            return False
        return any(x in mods for x in str(m).split('+'))
    files = {f['id'] for f in dbg.get('file', []) if _mod_match(f, mods)}
    segs = {s['id']: s for s in dbg.get('seg', [])}
    spans = {s['id']: s for s in dbg.get('span', [])}
    found = set()
    for line in dbg.get('line', []):
        if line.get('file') not in files:
            continue
        for sid in filter(None, line.get('span', '').split('+')):
            span = spans[sid]
            if 'type' in span:  # .byte/.word data, not an instruction
                continue
            seg = segs[span['seg']]
            found.add((seg['name'], int(seg['start'], 0) + int(span['start']), int(span['size'])))
    if any(name not in OVERRIDES_SEGMENTS for name, _, _ in found):
        raise ValueError(f'Override ${slot:02X} emits code outside the OVERRIDES/OVERRIDES_HI segments')
    for name, address, size in found:
        if name == 'OVERRIDES_HI':
            if slot in EXISTING_OVERRIDE_SLOTS:
                raise ValueError(f'Override ${slot:02X} is an existing API body and must stay in OVERRIDES '
                                 f'below ${PROBE_OVERLAY_END + 1:04X}; OVERRIDES_HI is for NEW APIs only '
                                 f'(Owner ruling 1.A)')
            if not (OVERRIDES_HI_START <= address and address + size <= VECTORS_START):
                raise ValueError(f'Override ${slot:02X} OVERRIDES_HI code ${address:04X}-${address + size - 1:04X} '
                                 f'outside the bank0 tail (${OVERRIDES_HI_START:04X}-${VECTORS_START - 1:04X})')
    return sorted((address, size) for _, address, size in found)


def verify_overrides(bank: bytes, overridden: set[int], dbg: dict, deadline=None) -> None:
    """STRUCTURAL checks of linked override code. Does NOT prove API behaviour or ABI.

    Each override must be linked from its own slot_XX.s into OVERRIDES (existing API bodies,
    below $E800) or OVERRIDES_HI (NEW API bodies, above the probe overlay and below VECTORS),
    be entered through the table
    JMP at its api_slot_XX label (which must be an instruction, not data/padding), keep every
    branch/JMP/JSR target inside $E000-$FFFF on a real instruction (or table/label entry), and never
    fall through into data or padding. Calls to addresses below $E000 are not checkable here.
    Instruction boundaries come from ld65 debug info and are cross-checked against the ROM bytes with da65.
    Indirect jumps and calls below $E000 are not statically checkable and are accepted.
    Limitation (fail-closed): only .byte/.word data carry a type in ld65 debug info, so raw .incbin/.res
    inside OVERRIDES look like instructions and are rejected; use .byte/.word tables instead.
    """
    labels = {s['name']: int(s['val'], 0) for s in dbg.get('sym', [])
              if s.get('type') == 'lab' and 'val' in s and s['name'].startswith('api_slot_')}
    code = {slot: override_code(dbg, slot) for slot in sorted(overridden)}
    starts = {a for spans in code.values() for a, _ in spans}
    entries = {bank[3 * i + 1] | (bank[3 * i + 2] << 8) for i in range(LAST_SLOT + 1)}  # per-slot targets
    valid = starts | entries | {FIRST_ENTRY + 3 * i for i in range(LAST_SLOT + 1)}
    for slot, spans in code.items():
        name = f'api_slot_{slot:02X}'
        if not spans:
            raise ValueError(f'Override ${slot:02X} contains no code')
        if labels.get(name) not in {a for a, _ in spans}:
            raise ValueError(f'Override ${slot:02X}: {name} is not the address of an instruction in slot_{slot:02X}.s')
        entry = bank[3 * slot + 1] | (bank[3 * slot + 2] << 8)
        if entry != labels[name]:
            raise ValueError(f'API ${slot:02X} table JMP ${entry:04X} != linked {name} ${labels[name]:04X}')
        body = {a for a, _ in spans}
        for address, size in spans:
            if not (0xE100 <= address and address + size <= 0xFFF6):
                raise ValueError(f'Override ${slot:02X} code ${address:04X} outside bank0 body')
        for address, size in spans:
            raw = bytes(bank[address - FIRST_ENTRY:address - FIRST_ENTRY + size])
            length, mnemonic, operand = decode(raw, address, deadline=deadline)
            # Debug info says where instructions are; the ROM bytes must decode to exactly that length.
            if mnemonic == '.byte':
                raise ValueError(f'Override ${slot:02X} ${address:04X}: undefined opcode ${raw[0]:02X} '
                                 'or instruction length mismatch (or branch into its own operand)')
            if length != size:
                raise ValueError(f'Override ${slot:02X} ${address:04X}: instruction length mismatch '
                                 f'(debug info: {size} bytes, ROM opcode {mnemonic} is {length})')
            target = None  # ponytail: 'jmp (abs)' / '(abs,x)' targets are data-dependent and not checked
            if mnemonic in ('jmp', 'jsr') and not operand.startswith('('):
                target = raw[1] | (raw[2] << 8)
            elif mnemonic in REL2 or mnemonic.startswith(('bbr', 'bbs')):
                target = address + size + (raw[-1] - 256 if raw[-1] & 0x80 else raw[-1])
            if target is not None and target >= FIRST_ENTRY and target not in valid:
                raise ValueError(f'Override ${slot:02X} ${address:04X} jumps to ${target:04X}: '
                                 'not an instruction/entry (data, padding or mid-instruction)')
            if mnemonic not in NO_FALLTHROUGH and address + size not in body:
                raise ValueError(f'Override ${slot:02X} ${address:04X} falls through into data or padding')


def verify_bank(bank: bytes, overridden: set[int] | None = None, dbg: dict | None = None,
                override_bodies: bool = True, deadline=None) -> None:
    """Validate the DEV layout of one bank. Never a System Card compatibility claim.

    `overridden` lists slots replaced by src/overrides/slot_XX.s. Their bodies are
    verified with ld65 debug info when `dbg` is given. If `dbg` is absent the default
    `override_bodies=True` refuses to trust an override blindly; `override_bodies=False`
    skips the body check entirely and is therefore unsound on untrusted input - it is
    only for verify_dev_rom_layout(), which pairs it with an independent rebuild.
    """
    if len(bank) != BANK_BYTES:
        raise ValueError(f'Expected {BANK_BYTES} bytes in first bank, got {len(bank)}')
    targets = []
    for slot in range(LAST_SLOT + 1):
        offset = 3 * slot
        if bank[offset] != 0x4C:  # JMP absolute
            raise ValueError(f'API ${slot:02X} at ${FIRST_ENTRY + offset:04X} is not JMP abs')
        target = bank[offset + 1] | (bank[offset + 2] << 8)
        if not 0xE100 <= target < 0xFFF6:
            raise ValueError(f'API ${slot:02X} target ${target:04X} outside allowed bank0 body')
        targets.append(target)
    if len(set(targets)) != len(targets):
        raise ValueError('Main API slots share implementation entry points; use per-slot trampolines')
    overridden = overridden or set()
    if not overridden <= set(range(81)):
        raise ValueError('override IDs outside 81-slot table')
    for slot, target in enumerate(targets):
        if slot in overridden:
            continue
        at = target - FIRST_ENTRY
        if bank[at:at+2] != bytes((0xA2, slot)):  # LDX #$slot
            raise ValueError(f'API ${slot:02X} lacks unique debug marker')
        if bank[at+2] != 0x4C:
            raise ValueError(f'API ${slot:02X} does not JMP to diagnostic handler')
        handler = bank[at+3] | (bank[at+4] << 8)
        if not 0xE100 <= handler < 0xFFF6:
            raise ValueError(f'API ${slot:02X} handler points outside ROM0')
        pos = handler - FIRST_ENTRY
        if bank[pos:pos+2] != b'\x80\xfe':  # BRA -2 (nonreturning)
            raise ValueError(f'API ${slot:02X} handler does not stop in BRA loop')
    for offset in range(0x1ff6, 0x2000, 2):
        vector = int.from_bytes(bank[offset:offset+2], 'little')
        if not 0xE100 <= vector <= 0xFFF1:
            raise ValueError('diagnostic vector outside body')
    reset = bank[0x1FFE] | (bank[0x1FFF] << 8)
    if not (0xE000 <= reset < 0xFFF6):
        raise ValueError(f'Reset vector ${reset:04X} invalid')
    # IRQ/BRK/Timer/NMI vectors share one diagnostic park loop (BRA self in
    # src/boot.s); the reset entry itself is no longer a pure handler since
    # it sets up and calls the logo (Issue #1248, c3 CI-3.05), so interrupt
    # vectors must NOT be forced onto the reset entry any more.
    irq_vectors = {int.from_bytes(bank[p:p+2], 'little') for p in range(0x1ff6, 0x1ffe, 2)}
    if len(irq_vectors) != 1:
        raise ValueError('development interrupt vectors must share one diagnostic park handler')
    park = irq_vectors.pop()
    park_at = park - FIRST_ENTRY
    if bank[park_at:park_at+2] != b'\x80\xfe':  # BRA -2 (park loop)
        raise ValueError(f'development interrupt vectors must reach a BRA-self park loop, not ${park:04X}')
    at = reset - FIRST_ENTRY
    # Accepted reset shapes, parsed structurally:
    #   SEI LDX #$FF
    #   [TXS LDA #$F8 TAM #$02 JSR logo]        ; Issue #1248 logo setup/call
    #   [JMP boot_cd_continue]                 ; Issue #1274 normal DEV continuation
    #   BRA self                               ; the stop loop
    # Byte-identical rebuild (verify_dev_rom) pins which shape a DEV ROM has.
    pos = at

    def expect_reset(sequence, what):
        nonlocal pos
        raw = bytes.fromhex(sequence)
        if bank[pos:pos + len(raw)] != raw:
            raise ValueError(f'Reset diagnostic {what} mismatch at ${FIRST_ENTRY + pos:04X}')
        pos += len(raw)

    expect_reset('78 a2 ff', 'must start SEI LDX #$FF')
    logo_target = None
    if bank[pos] == 0x9A:  # TXS: logo setup follows
        expect_reset('9a a9 f8 53 02 20', 'logo setup/call')
        logo_target = bank[pos] | (bank[pos + 1] << 8)
        pos += 2
    if bank[pos:pos + 1] == b'\x4C':  # JMP: normal DEV boot continuation (#1274)
        pos += 1
        continue_target = bank[pos] | (bank[pos + 1] << 8)
        pos += 2
        if not 0xF000 <= continue_target < 0xFFF6:
            raise ValueError(f'boot continuation target ${continue_target:04X} outside BOOT window')
    if bank[pos:pos + 2] != b'\x80\xFE':
        raise ValueError('Reset diagnostic must end in its BRA-self stop loop')
    # Reserved overlay region $E800-$EFFF must remain FF (no hidden payload).
    # Checked before the logo target range so an overlay intrusion (e.g. a
    # displaced OVERRIDES pushing LOGO_CALL into the window) is reported as
    # the overlay violation it is.
    reserved = bank[0x800:0x1000]  # offsets $0800-$0FFF within the $E000-based bank
    if reserved != b'\xFF' * len(reserved):
        off = next(i for i, b in enumerate(reserved) if b != 0xFF)
        raise ValueError(f'reserved $E800-$EFFF region not all padding at ${0xE800 + off:04X}')
    if logo_target is not None and not ((0xE100 <= logo_target < 0xE800) or (0xF000 <= logo_target < 0xFFF6)):
        raise ValueError(
            f'logo call target ${logo_target:04X} outside LOGO_CALL window '
            f'($E100-$E7FF or $F000-$FFF5)')
    if logo_target is not None and dbg is not None:
        # Coarse range check is not enough: $F000-$FFF5 also covers BOOT and
        # OVERRIDES_HI, so an exact linked-entry check rejects a call into any
        # other routine. "logo_display_call" is the LOGO_CALL wrapper entry.
        linked = next((int(sym['val'], 0) for sym in dbg.get('sym', [])
                       if sym.get('name') == 'logo_display_call' and 'val' in sym), None)
        if linked is not None and logo_target != linked:
            raise ValueError(
                f'logo call target ${logo_target:04X} != linked LOGO_CALL entry ${linked:04X}')
    if overridden:  # stubs and table are sound; now the override bodies (structure only)
        if dbg is not None:
            verify_overrides(bank, overridden, dbg, deadline=deadline)
        elif override_bodies:
            raise ValueError('override code cannot be verified without ld65 debug info')


def verify_dev_rom_layout(data: bytes, root: Path = ROOT, deadline=None) -> None:
    """LAYOUT check only: 81-slot JMP table, non-override stub markers, vectors and padding.

    Makes NO claim about override code bytes: any same-length byte substitution inside an
    override passes. Never use alone to accept an untrusted ROM - call verify_dev_rom(),
    which adds an independent rebuild comparison.
    """
    verify_image(data, set(overrides(root)), None, override_bodies=False, deadline=deadline, root=root)


def verify_dev_rom_structure(data: bytes, dbg: dict, root: Path = ROOT,
                             extra_bank_dbgs: dict[int, dict] | None = None) -> None:
    """LAYOUT plus STRUCTURAL verification of override bodies using ld65 debug info.

    Detects length-changing edits, undefined opcodes, branch/JMP/JSR targets that leave the
    override or land mid-instruction, and fall-through into data. It does NOT prove byte
    authenticity: a same-length substitution that keeps every instruction boundary and does not
    fall out of the override (LDX #3 -> LDX #4, LDY #0 -> LDY #1, RTS -> RTI) passes. ld65 debug
    info is structural evidence only; never accept an untrusted ROM on this check alone.

    extra_bank_dbgs: explicit per-bank debug-info dicts for declared extra banks.
    """
    verify_image(data, set(overrides(root)), dbg, override_bodies=True, root=root,
                 extra_bank_dbgs=extra_bank_dbgs)


def _trusted_sources(root: Path) -> tuple:
    """Cache key describing the trusted inputs a DEV ROM rebuild reads.

    Covers this tool's spec file (build() always reads SLOTS_FILE = ROOT/spec/api_slots.json,
    never root/spec/), every .s/.cfg/.inc under root/src, and the formal DEV multibank map
    plus the legacy multibank map path when present. This is a caching fingerprint, not a
    security boundary: the source tree is inside the trust boundary. The fingerprint hashes
    file contents so a same-size/same-mtime mutation cannot reuse a stale trusted rebuild; if
    a change were somehow missed, the worst case is comparing against a previously trusted
    build - it can never make an untrusted image pass.
    """
    inputs = [SLOTS_FILE,
              *(root / 'src').rglob('*.s'), *(root / 'src').rglob('*.cfg'),
              *(root / 'src').rglob('*.inc'),
              root / 'spec' / 'multibank_map_dev.json',
              root / 'spec' / 'multibank_map.json']
    def _fp(path: Path) -> tuple[str, str]:
        data = path.read_bytes()
        return (str(path), hashlib.sha256(data).hexdigest())
    return tuple(sorted(_fp(path) for path in inputs if path.exists()))


_TRUSTED_DEV_ROM_CACHE: dict[tuple, bytes] = {}
_TRUSTED_DEV_ROM_CACHE_MAX = 16


def _trusted_dev_rom(root: Path, sources: tuple, deadline=None) -> bytes:
    """Rebuild the DEV ROM from trusted sources, memoized per (root, source fingerprint).

    R17-1: `deadline` bounds every rebuild subprocess but is never part of the
    cache key. The expiry check runs on every call -- including cache hits --
    so an expired deadline raises TimeoutExpired instead of returning stale
    bytes. Callers on the screenshot-gate regen path map that to TIMEOUT
    overall_timeout.

    The rebuild is ~17 ms, and the negative diagnostics re-verify one unchanged base ROM
    thousands of times, so caching keeps those loops fast without ever caching a result
    derived from `data`.
    """
    _timeout_for(deadline)  # raise TimeoutExpired when expired, even on a cache hit
    key = (root, sources)
    hit = _TRUSTED_DEV_ROM_CACHE.get(key)
    if hit is not None:
        return hit
    with tempfile.TemporaryDirectory(prefix='pce-dev-identity-') as tmp, \
            contextlib.redirect_stdout(io.StringIO()):
        result = build(Path(tmp), root=root, deadline=deadline).read_bytes()
    if len(_TRUSTED_DEV_ROM_CACHE) >= _TRUSTED_DEV_ROM_CACHE_MAX:
        _TRUSTED_DEV_ROM_CACHE.pop(next(iter(_TRUSTED_DEV_ROM_CACHE)))
    _TRUSTED_DEV_ROM_CACHE[key] = result
    return result


def _trusted_dev_rom_cache_clear() -> None:
    """Test seam: empty the manual _trusted_dev_rom cache."""
    _TRUSTED_DEV_ROM_CACHE.clear()


# Back-compat for lru_cache-style callers (tests): _trusted_dev_rom.cache_clear().
_trusted_dev_rom.cache_clear = _trusted_dev_rom_cache_clear  # type: ignore[attr-defined]


def verify_dev_rom(data: bytes, root: Path = ROOT, manifest: Path | None = None, deadline=None) -> None:
    """Accept a loaded DEV ROM only when it is byte-identical to an independent rebuild.

    Stage 1 runs the layout checks (fast, specific error messages). Stage 2 rebuilds the DEV
    ROM from the trusted source tree at `root` with build() and compares every byte of `data`
    against that rebuild. Debug and release builds emit identical bytes (asserted by the host
    tests), so the rebuild is a pure function of the trusted sources; the expectation never comes
    from `data` or from any manifest shipped beside it. Tampering the ROM, its manifest, or both
    is therefore rejected, including same-length instruction substitutions that
    verify_dev_rom_structure() cannot see.

    The rebuild is memoized per (root, source fingerprint); it is always built in debug mode and
    always uses this tool's spec/api_slots.json, regardless of `root`.

    `manifest`, when given and present, must be the manifest.json built next to this ROM: its
    rom_sha256 is cross-checked against the rebuild and a disagreement is rejected. Other
    manifest fields are descriptive only and never used to accept a ROM. When no manifest path
    is given, manifest-only edits are outside this function's scope, but they still cannot make
    tampered ROM bytes pass.
    """
    verify_dev_rom_layout(data, root, deadline=deadline)
    trusted = _trusted_dev_rom(root, _trusted_sources(root), deadline=deadline)
    if data != trusted:
        at = next(index for index, (got, want) in enumerate(zip(data, trusted)) if got != want)
        raise ValueError(f'DEV ROM is not byte-identical to an independent rebuild from trusted '
                         f'sources (first difference at offset ${at:04X}: ROM ${data[at]:02X}, '
                         f'rebuild ${trusted[at]:02X}); tampered or foreign input rejected')
    if manifest is not None and manifest.is_file():
        try:
            claimed = json.loads(manifest.read_text(encoding='utf-8'))['rom_sha256']
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ValueError(f'DEV ROM manifest is unreadable: {manifest}') from error
        if claimed != hashlib.sha256(trusted).hexdigest():
            raise ValueError('DEV ROM manifest rom_sha256 disagrees with the independent rebuild; '
                             'inconsistent manifest rejected (a manifest never makes a ROM trusted)')


def _load_dev_multibank_map(root: Path = ROOT, *, profile: str = "dev-multibank",
                          required: bool = False) -> tuple[Path | None, dict | None]:
    """Load the normal DEV multibank map only. No experimental fallback.

    Full schema/window/MPR/slot/shared-routine validation is delegated to the
    strict multibank loader (fail-closed) for both empty and non-empty maps.
    """
    map_path = root / "spec" / "multibank_map_dev.json"
    if not map_path.is_file():
        if required:
            raise ValueError(f"normal DEV multibank map missing: {map_path}")
        return None, None
    # Strict full validation (R36-03): reuse load_multibank_map() so malformed
    # bank0/window/role, duplicate normalized keys, invalid shared_routines, etc.
    # are rejected even for empty-slot maps.
    if __package__:
        from .build_multibank_experimental import load_multibank_map as _load_mb_map
    else:
        from build_multibank_experimental import load_multibank_map as _load_mb_map
    _load_mb_map(map_path, expected_profile=profile)
    try:
        map_dict = json.loads(map_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"normal DEV multibank map unreadable: {map_path}: {e}") from e
    if not isinstance(map_dict, dict):
        raise ValueError(f"normal DEV multibank map is not a JSON object: {map_path}")
    return map_path, map_dict


def _declared_banks(map_dict: dict) -> set[int]:
    declared = {0}
    for bkey in (map_dict.get("banks") or {}).keys():
        declared.add(int(bkey))
    return declared


def verify_image(data: bytes, overridden: set[int] | None = None, dbg: dict | None = None,
                 override_bodies: bool = True, deadline=None, root: Path = ROOT,
                 profile: str = "dev-multibank",
                 extra_bank_dbgs: dict[int, dict] | None = None) -> None:
    """Validate this diagnostic layout only, never System Card compatibility.

    extra_bank_dbgs: explicit per-bank debug-info dicts for declared extra banks
    (parsed via parse_dbg). Required for structural verification of declared-slot
    non-empty maps; never guessed from fixed build dirs. Layout-only mode does not
    require per-bank debug info.
    """
    if len(data) != IMAGE_BYTES:
        raise ValueError("DEV ROM must contain exactly 32 8 KiB banks without a header")
    root = Path(root)
    has_extra = data[BANK_BYTES:] != b"\xff" * (IMAGE_BYTES - BANK_BYTES)
    # Normal DEV verification uses the formal dev map only (no experimental fallback).
    map_path, map_dict = _load_dev_multibank_map(root, profile=profile, required=has_extra)
    if map_dict is None:
        # No formal map and no extra banks: legacy single-bank layout is allowed only when
        # the caller is not asserting multibank profile; normal DEV build now requires map.
        # Keep strict behavior by requiring the map for normal DEV verification.
        _load_dev_multibank_map(root, profile=profile, required=True)
        map_dict = {"slots": {}, "banks": {"0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7}}}

    declared = _declared_banks(map_dict)
    # Always verify bank0.
    verify_bank(data[:BANK_BYTES], overridden, dbg, override_bodies, deadline=deadline)
    # Undeclared extra banks must be all FF.
    for i in range(1, IMAGE_BYTES // BANK_BYTES):
        seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
        if i in declared:
            continue
        if seg != b"\xff" * BANK_BYTES:
            raise ValueError(f"bank{i} not all padding (undeclared non-FF bank)")
    # Declared extra banks: if empty-slot formal map, they must remain FF (no hidden payload).
    # If slots are declared, structural verification is required and cannot be skipped.
    slots = map_dict.get("slots", {})
    if not slots:
        for i in sorted(declared - {0}):
            seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
            if seg != b"\xff" * BANK_BYTES:
                raise ValueError(f"bank{i} declared but map has no slots; non-FF content refused")
        return

    # Declared-slot non-empty map.
    # Layout-only mode (no dbg / no body verification): validate map + layout placement
    # consistency available without per-bank debug info. Do not require structure-equivalent
    # guarantees here; structure/identity provide deeper checks.
    if not override_bodies or dbg is None:
        # Declared extra banks must be present (non-FF) when map declares slots.
        for i in sorted(declared - {0}):
            seg = data[i * BANK_BYTES:(i + 1) * BANK_BYTES]
            if seg == b"\xff" * BANK_BYTES:
                raise ValueError(f"bank{i} declared by map but all padding (missing body)")
        # Map contract already loaded/validated by _load_dev_multibank_map().
        # Bank0 layout/overlay/reserved region already verified by verify_bank() above.
        # Undeclared banks already checked as FF above.
        # Structural dispatcher/body/instruction-boundary verification requires per-bank dbg.
        return

    # Structural verification for declared extra banks using the multibank verifier.
    if __package__:
        from .build_multibank_experimental import (verify_multibank as _verify_multibank,
                                                   load_multibank_map as _load_mb_map,
                                                   resolve_shared_routines as _resolve_shared)
    else:
        from build_multibank_experimental import (verify_multibank as _verify_multibank,
                                                  load_multibank_map as _load_mb_map,
                                                  resolve_shared_routines as _resolve_shared)
    # Load map with expected profile for fail-closed check.
    ledger = _load_mb_map(map_path, expected_profile=profile)
    # Named shared routines are resolved from the linked bank0 debug symbols,
    # exactly as the build resolves them from the -Ln label file. The map
    # never pins an address.
    shared_resolved = None
    if ledger['shared_names']:
        wanted = set(ledger['shared_names'])
        labels: dict[str, int] = {}
        for record in dbg.get('sym', []):
            name = record.get('name')
            if name not in wanted or record.get('addrsize') != 'absolute':
                continue
            try:
                value = int(record.get('val', ''), 16)
            except ValueError:
                continue
            if name in labels and labels[name] != value:
                raise ValueError(f'duplicate bank0 symbol definition: {name} '
                                 f'(${labels[name]:04X} and ${value:04X})')
            labels.setdefault(name, value)
        window = (ledger['banks'][0]['window_start'], ledger['banks'][0]['window_end'])
        shared_resolved = _resolve_shared(ledger['shared_names'], labels, window)
    extra = {}
    for i in sorted(declared - {0}):
        bb = bytes(data[i * BANK_BYTES:(i + 1) * BANK_BYTES])
        if bb == b"\xff" * BANK_BYTES:
            raise ValueError(f"bank{i} declared by map but all padding (missing body)")
        bank_dbg = (extra_bank_dbgs or {}).get(i)
        if bank_dbg is None:
            raise ValueError(f"multibank DEV ROM structural verification requires per-bank debug info for bank{i}")
        extra[i] = (bb, bank_dbg)
    _verify_multibank(bytes(data[:BANK_BYTES]), bytes(data), dbg, set(overridden or []),
                      extra_banks=extra, deadline=deadline, map_path=map_path,
                      shared_resolved=shared_resolved)


def release_gate(overridden: set[int]) -> None:
    missing = sorted(set(range(81)) - overridden)
    if missing:
        raise ReleaseBlocked(f"BLOCKED: {len(missing)} unimplemented API slots: " + ",".join(f"{i:02X}" for i in missing))
    raise ReleaseBlocked("BLOCKED: override presence does not prove implementation; ROM/ABI/boot approval unavailable")


def _git(root: Path, *args: str, deadline=None) -> str | None:
    result = _bounded_run(["git", "-C", str(root), *args], deadline=deadline, capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_provenance(root: Path, overridden: dict[int, Path], includes: frozenset[Path] = frozenset(), deadline=None) -> dict:
    """Describe the sources actually assembled from `root`, not the tool's own checkout.

    A git SHA is recorded only when `root` is itself a repository top level;
    otherwise (copied/test trees, or a subdirectory of an unrelated repo) it is null.
    `includes` are the .include/.incbin files ca65 reported (--create-dep); they are hashed too.
    Not covered: the cc65 toolchain itself (see cc65_revision) and spec/api_slots.json's origin
    (always the tool checkout), so this is input tracking, not a full reproducible-build proof.
    """
    top = _git(root, "rev-parse", "--show-toplevel", deadline=deadline)
    tracked = top is not None and Path(top).resolve() == root.resolve()
    inputs = {'src/boot.s': root / 'src' / 'boot.s', 'src/bank0.cfg': root / 'src' / 'bank0.cfg',
              'spec/api_slots.json': SLOTS_FILE,
              **{f'src/overrides/{overridden[i].name}': overridden[i] for i in sorted(overridden)}}
    for path in sorted(includes):
        inputs[f'include:{path.relative_to(root) if path.is_relative_to(root) else path}'] = path
    return {"source_root_is_git_repo": tracked,
            "source_sha": _git(root, "rev-parse", "HEAD", deadline=deadline) if tracked else None,
            "working_tree_dirty": bool(_git(root, "status", "--porcelain", deadline=deadline)) if tracked else None,
            "source_sha256": {name: _sha256(path) for name, path in inputs.items()}}


def build(output: Path, mode="debug", root: Path = ROOT, deadline=None) -> Path:
    slots = load_slots()
    if mode not in ("debug", "release"):
        raise ValueError("MODE must be debug or release")
    overridden = overrides(root)
    ca65, ld65 = executable("ca65"), executable("ld65")
    for tool in (ca65, ld65):
        v = _bounded_run([tool, "--version"], deadline=deadline, capture_output=True, text=True, check=True)
        if DEPENDENCIES["cc65"]["revision"][:9] not in v.stdout + v.stderr:
            raise ValueError("assembler/linker does not report pinned cc65 build ID")
    output.mkdir(parents=True, exist_ok=True)
    # Normal DEV build uses the formal multibank layout.
    # The normal-dev map is required (fail-closed); experimental map is never used here.
    map_path, map_dict = _load_dev_multibank_map(root, profile="dev-multibank", required=True)
    # Only slots that are actual normal-DEV overrides may be multibank-mapped.
    for sk in map_dict.get("slots", {}):
        slot_num = int(sk, 16)
        if slot_num not in overridden:
            raise ValueError(f"normal DEV multibank map references non-override slot ${sk}")
    if __package__:
        from .build_multibank_experimental import run_profile as _mb_run
    else:
        from build_multibank_experimental import run_profile as _mb_run
    return _mb_run(output, mode, deadline=deadline,
                   profile_id="dev-multibank",
                   rom_name="dev-only-not-compatible-syscard3.pce",
                   root=root,
                   map_path=map_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--mode', default=os.environ.get('MODE', 'debug'))
    parser.add_argument('--release-gate', action='store_true')
    parser.add_argument('--check-source', action='store_true')
    parser.add_argument('--profile', default='dev', choices=('dev', 'g5-experimental', 'multibank-experimental'),
                        help='dev: normal DEV ROM (default, byte-identical); '
                             'g5-experimental: G5 DEV profile (Issue #798, thin wrapper over '
                             'tools/build_dev_g5.py; normal DEV ROM rebuilt untouched)')
    parser.add_argument('--cue', type=Path, default=None,
                        help='g5-experimental only: the exact synthetic CUE to mount '
                             '(must embed the default payload); omitted: deterministic '
                             'media is generated under <output>/media')
    args = parser.parse_args()
    try:
        if args.profile == 'multibank-experimental':
            if args.release_gate or args.check_source:
                raise ValueError('--release-gate/--check-source apply to the dev profile only')
            if __package__:
                from .build_multibank_experimental import run_profile
            else:
                from build_multibank_experimental import run_profile
            run_profile(args.output or ROOT / 'build' / args.mode / 'bios-dev-multibank', args.mode)
            return EXIT_OK
        if args.profile == 'g5-experimental':
            if args.release_gate or args.check_source:
                raise ValueError('--release-gate/--check-source apply to the dev profile only')
            if __package__:
                from .build_dev_g5 import run_profile
            else:
                from build_dev_g5 import run_profile
            run_profile(args.output or ROOT / 'build' / args.mode / 'bios-dev-g5', args.mode, args.cue)
            return EXIT_OK
        slots = load_slots()
        overridden = overrides()
        if args.release_gate:
            release_gate(set(overridden))  # always raises today; ReleaseBlocked -> exit 3
        elif args.check_source:
            text = render_table(slots, set(overridden))
            count = sum(line.startswith('    jmp api_slot_') for line in text.splitlines())
            assert count == 81
            print(f'PASS: 81 ordered entries, {81-len(overridden)} fail-closed stubs, {len(overridden)} override(s) (source-level only)')
        else:
            build(args.output or ROOT / 'build' / args.mode / 'bios-dev', args.mode)
        return EXIT_OK
    except ReleaseBlocked as exc:
        print(exc, file=sys.stderr)
        return EXIT_BLOCKED
    except (ValueError, RuntimeError, OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return EXIT_ERROR


if __name__ == '__main__':
    raise SystemExit(main())
