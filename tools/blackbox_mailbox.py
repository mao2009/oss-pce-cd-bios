#!/usr/bin/env python3
"""Host-only validator for Track A blackbox mailbox records (synthetic/metadata-only).

Implements #1072 candidate layout v1 (128 bytes, MBX1). This is a structural/manifest-bound
validator for synthetic records; it does not prove genuine BIOS execution.

Fail-closed: malformed/unknown/stale/forged records are rejected.
STATUS=OK is a structural/manifest field value, not a test PASS verdict.
Checksum detects corruption; it does not authenticate or prevent forgery.
"""
from __future__ import annotations

MAGIC = b"MBX1"
VERSION = 1
SIZE = 128
STATUS = {"IDLE": 0, "RUNNING": 1, "OK": 2, "FAIL": 3, "TIMEOUT_GUEST": 4, "INVALID": 5}
NO_CALL_SENTINEL = 0xFFFF
ALLOWED_STATUS = set(STATUS.values())
KNOWN_FLAGS_MASK = 0x00  # v1: no flags defined; unknown bits rejected

# Field offsets/sizes (v1, little-endian where multi-byte) — aligned to #1072 §5
LAYOUT = {
    "magic": (0x00, 4),
    "version": (0x04, 1),
    "flags": (0x05, 1),
    "case_id": (0x06, 1),
    "seq": (0x07, 1),
    "status": (0x08, 1),
    "error": (0x09, 1),
    "call_slot": (0x0A, 2),
    "call_entry_pc": (0x0C, 2),
    "expected_ret_pc": (0x0E, 2),
    "input_regs": (0x10, 8),  # A,X,Y,P,SP,MPR1,MPR2,RES
    "obs_regs": (0x18, 8),
    "pre_canary": (0x20, 4),
    "result": (0x24, 16),
    "post_canary": (0x34, 4),
    "step_counter": (0x38, 2),
    "checksum16": (0x3A, 2),
    "run_id": (0x3C, 4),
    "scratch": (0x40, 64),
}
PRE_CANARY = 0xA55A3CC3
POST_CANARY = 0x5AA5C33C


class MailboxError(ValueError):
    pass


def _u16le(b, off):
    return b[off] | (b[off + 1] << 8)


def _u32le(b, off):
    return b[off] | (b[off + 1] << 8) | (b[off + 2] << 16) | (b[off + 3] << 24)


def layout_disjointness_errors() -> list[str]:
    errs = []
    occupied = [None] * SIZE
    for name, (off, sz) in LAYOUT.items():
        if not isinstance(off, int) or not isinstance(sz, int) or off < 0 or sz <= 0:
            errs.append(f"{name}: bad offset/size")
            continue
        if off + sz > SIZE:
            errs.append(f"{name}: out of bounds")
            continue
        for i in range(off, off + sz):
            if occupied[i] is not None:
                errs.append(f"{name}: overlaps {occupied[i]} at {i}")
            occupied[i] = name
    for i, owner in enumerate(occupied):
        if owner is None:
            errs.append(f"gap at {i}")
    return errs


def checksum16(payload: bytes) -> int:
    if len(payload) != SIZE:
        raise MailboxError("invalid size")
    total = 0
    off, sz = LAYOUT["checksum16"]
    for i in range(SIZE):
        if off <= i < off + sz:
            continue
        total = (total + payload[i]) & 0xFFFF
    return total


def parse(payload: bytes) -> dict:
    if not isinstance(payload, (bytes, bytearray)):
        raise MailboxError("payload must be bytes")
    if len(payload) != SIZE:
        raise MailboxError("invalid size")
    b = bytes(payload)
    return {
        "magic": b[0x00:0x04],
        "version": b[0x04],
        "flags": b[0x05],
        "case_id": b[0x06],
        "seq": b[0x07],
        "status": b[0x08],
        "error": b[0x09],
        "call_slot": _u16le(b, 0x0A),
        "call_entry_pc": _u16le(b, 0x0C),
        "expected_ret_pc": _u16le(b, 0x0E),
        "input_regs": list(b[0x10:0x18]),
        "obs_regs": list(b[0x18:0x20]),
        "pre_canary": _u32le(b, 0x20),
        "result": list(b[0x24:0x34]),
        "post_canary": _u32le(b, 0x34),
        "step_counter": _u16le(b, 0x38),
        "checksum16": _u16le(b, 0x3A),
        "run_id": _u32le(b, 0x3C),
        "scratch": list(b[0x40:0x80]),
    }


def validate_structure(payload: bytes) -> dict:
    """Structural-only validation. Does NOT prove identity, freshness, or execution.

    Checks: size, magic, version, known flags, status enum, canaries, checksum, layout.
    Caller must perform manifest-bound validation before treating record as case evidence.
    """
    rec = parse(payload)
    if rec["magic"] != MAGIC:
        raise MailboxError("bad magic")
    if rec["version"] != VERSION:
        raise MailboxError("unsupported version")
    if rec["flags"] & ~KNOWN_FLAGS_MASK:
        raise MailboxError("unknown flags")
    if rec["status"] not in ALLOWED_STATUS:
        raise MailboxError("invalid status")
    if rec["pre_canary"] != PRE_CANARY or rec["post_canary"] != POST_CANARY:
        raise MailboxError("canary mismatch")
    if rec["checksum16"] != checksum16(payload):
        raise MailboxError("checksum mismatch")
    return rec


def validate_manifest_bound(payload: bytes, *, expected_run_id: int, expected_case_id: int,
                            expected_seq: int, require_no_call: bool,
                            expected_ret_pc: int | None = None) -> dict:
    """Manifest-bound validation. Requires structural pass and external manifest expectations.

    Does NOT prove genuine BIOS execution or prevent a well-formed forgery by itself.
    STATUS=OK is not a PASS verdict.
    """
    rec = validate_structure(payload)
    if rec["run_id"] != expected_run_id:
        raise MailboxError("stale/wrong run_id")
    if rec["case_id"] != expected_case_id:
        raise MailboxError("case_id mismatch")
    if rec["seq"] != expected_seq:
        raise MailboxError("seq mismatch")
    if require_no_call:
        if rec["call_slot"] != NO_CALL_SENTINEL or rec["call_entry_pc"] != NO_CALL_SENTINEL:
            raise MailboxError("no-call sentinel required")
        # RET policy coordinated with #1068; v1 requires sentinel when no-call.
        if rec["expected_ret_pc"] != NO_CALL_SENTINEL:
            raise MailboxError("no-call ret sentinel required")
    if expected_ret_pc is not None and rec["expected_ret_pc"] != expected_ret_pc:
        raise MailboxError("expected_ret_pc mismatch")
    return rec


def validate(payload: bytes, *, expected_run_id: int | None = None, expected_case_id: int | None = None,
             expected_seq: int | None = None, require_no_call: bool = False) -> dict:
    """Compatibility wrapper. Prefer validate_structure/validate_manifest_bound.

    If manifest expectations are omitted, only structural checks are performed.
    Omitted expectations are NOT verified; caller must not treat result as manifest-bound evidence.
    """
    if expected_run_id is None and expected_case_id is None and expected_seq is None and not require_no_call:
        return validate_structure(payload)
    # If any manifest-bound expectation is provided, require all core identity fields.
    if expected_run_id is None or expected_case_id is None or expected_seq is None:
        raise MailboxError("manifest-bound validation requires expected_run_id/case_id/seq")
    return validate_manifest_bound(payload, expected_run_id=expected_run_id, expected_case_id=expected_case_id,
                                   expected_seq=expected_seq, require_no_call=require_no_call)


def make_synthetic_record(*, case_id=0, seq=0, status=STATUS["IDLE"], error=0, flags=0,
                          call_slot=NO_CALL_SENTINEL, call_entry_pc=NO_CALL_SENTINEL,
                          expected_ret_pc=NO_CALL_SENTINEL, run_id=1, step_counter=0,
                          input_regs=None, obs_regs=None, result=None, scratch=None) -> bytes:
    b = bytearray(SIZE)
    b[0x00:0x04] = MAGIC
    b[0x04] = VERSION
    b[0x05] = flags & 0xFF
    b[0x06] = int(case_id) & 0xFF
    b[0x07] = seq & 0xFF
    b[0x08] = status & 0xFF
    b[0x09] = error & 0xFF
    b[0x0A:0x0C] = int(call_slot).to_bytes(2, "little")
    b[0x0C:0x0E] = int(call_entry_pc).to_bytes(2, "little")
    b[0x0E:0x10] = int(expected_ret_pc).to_bytes(2, "little")
    if input_regs:
        for i, v in enumerate(list(input_regs)[:8]):
            b[0x10 + i] = v & 0xFF
    if obs_regs:
        for i, v in enumerate(list(obs_regs)[:8]):
            b[0x18 + i] = v & 0xFF
    b[0x20:0x24] = PRE_CANARY.to_bytes(4, "little")
    if result:
        for i, v in enumerate(list(result)[:16]):
            b[0x24 + i] = v & 0xFF
    b[0x34:0x38] = POST_CANARY.to_bytes(4, "little")
    b[0x38:0x3A] = int(step_counter).to_bytes(2, "little")
    b[0x3C:0x40] = int(run_id).to_bytes(4, "little")
    if scratch:
        for i, v in enumerate(list(scratch)[:64]):
            b[0x40 + i] = v & 0xFF
    csum = checksum16(bytes(b))
    b[0x3A:0x3C] = csum.to_bytes(2, "little")
    return bytes(b)
