#!/usr/bin/env python3
"""Host-only validator for Track A blackbox mailbox records (synthetic/metadata-only).

Fail-closed: malformed/unknown/stale/forged records are rejected. No BIOS/ROM access.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

MAGIC = b"BBMB"
VERSION = 1
SIZE = 128
STATUS = {"IDLE": 0, "RUNNING": 1, "OK": 2, "FAIL": 3, "TIMEOUT_GUEST": 4, "INVALID": 5}
NO_CALL_SENTINEL = 0xFFFF
ALLOWED_STATUS = set(STATUS.values())

# Field offsets/sizes (v1, little-endian where multi-byte)
LAYOUT = {
    "magic": (0, 4),
    "version": (4, 1),
    "flags": (5, 1),
    "case_id": (6, 2),
    "seq": (8, 1),
    "status": (9, 1),
    "error": (10, 1),
    "reserved0b": (11, 1),
    "call_slot": (12, 2),
    "call_entry_pc": (14, 2),
    "expected_ret_pc": (16, 2),
    "input_regs": (18, 8),  # A,X,Y,P,SP,MPR1,MPR2,RES
    "obs_regs": (26, 8),
    "pre_canary": (32, 4),
    "result": (36, 16),
    "post_canary": (52, 4),
    "step_counter": (56, 2),
    "checksum16": (58, 2),
    "run_id": (60, 4),
    "scratch": (64, 64),
}
PRE_CANARY = 0xA55A3CC3
POST_CANARY = 0x5AA5C33C


class MailboxError(ValueError):
    pass


def _u16le(b, off):
    return b[off] | (b[off + 1] << 8)


def _u32le(b, off):
    return b[off] | (b[off + 1] << 8) | (b[off + 2] << 16) | (b[off + 3] << 24)


def checksum16(payload: bytes) -> int:
    if len(payload) != SIZE:
        raise MailboxError("invalid size")
    total = 0
    for i in range(SIZE):
        if 58 <= i <= 59:
            continue
        total = (total + payload[i]) & 0xFFFF
    return total


def parse(payload: bytes) -> dict:
    if not isinstance(payload, (bytes, bytearray)):
        raise MailboxError("payload must be bytes")
    if len(payload) != SIZE:
        raise MailboxError("invalid size")
    b = bytes(payload)
    rec = {
        "magic": b[0:4],
        "version": b[4],
        "flags": b[5],
        "case_id": _u16le(b, 6),
        "seq": b[8],
        "status": b[9],
        "error": b[10],
        "call_slot": _u16le(b, 12),
        "call_entry_pc": _u16le(b, 14),
        "expected_ret_pc": _u16le(b, 16),
        "input_regs": list(b[18:26]),
        "obs_regs": list(b[26:34]),
        "pre_canary": _u32le(b, 32),
        "result": list(b[36:52]),
        "post_canary": _u32le(b, 52),
        "step_counter": _u16le(b, 56),
        "checksum16": _u16le(b, 58),
        "run_id": _u32le(b, 60),
        "scratch": list(b[64:128]),
    }
    return rec


def validate(payload: bytes, *, expected_run_id: int | None = None, expected_case_id: int | None = None,
             expected_seq: int | None = None, require_no_call: bool = False) -> dict:
    rec = parse(payload)
    if rec["magic"] != MAGIC:
        raise MailboxError("bad magic")
    if rec["version"] != VERSION:
        raise MailboxError("unsupported version")
    if rec["status"] not in ALLOWED_STATUS:
        raise MailboxError("invalid status")
    if rec["pre_canary"] != PRE_CANARY or rec["post_canary"] != POST_CANARY:
        raise MailboxError("canary mismatch")
    if rec["checksum16"] != checksum16(payload):
        raise MailboxError("checksum mismatch")
    if expected_run_id is not None and rec["run_id"] != expected_run_id:
        raise MailboxError("stale/wrong run_id")
    if expected_case_id is not None and rec["case_id"] != expected_case_id:
        raise MailboxError("case_id mismatch")
    if expected_seq is not None and rec["seq"] != expected_seq:
        raise MailboxError("seq mismatch")
    if require_no_call:
        if rec["call_slot"] != NO_CALL_SENTINEL or rec["call_entry_pc"] != NO_CALL_SENTINEL:
            raise MailboxError("no-call sentinel required")
    # STATUS=OK alone is not a PASS verdict; caller must corroborate externally.
    return rec


def make_synthetic_record(*, case_id=0, seq=0, status=STATUS["IDLE"], error=0,
                          call_slot=NO_CALL_SENTINEL, call_entry_pc=NO_CALL_SENTINEL,
                          expected_ret_pc=0, run_id=1, step_counter=0, result=None, scratch=None) -> bytes:
    b = bytearray(SIZE)
    b[0:4] = MAGIC
    b[4] = VERSION
    b[5] = 0
    b[6:8] = int(case_id).to_bytes(2, "little")
    b[8] = seq & 0xFF
    b[9] = status & 0xFF
    b[10] = error & 0xFF
    b[12:14] = int(call_slot).to_bytes(2, "little")
    b[14:16] = int(call_entry_pc).to_bytes(2, "little")
    b[16:18] = int(expected_ret_pc).to_bytes(2, "little")
    b[32:36] = PRE_CANARY.to_bytes(4, "little")
    if result:
        for i, v in enumerate(list(result)[:16]):
            b[36 + i] = v & 0xFF
    b[52:56] = POST_CANARY.to_bytes(4, "little")
    b[56:58] = int(step_counter).to_bytes(2, "little")
    b[60:64] = int(run_id).to_bytes(4, "little")
    if scratch:
        for i, v in enumerate(list(scratch)[:64]):
            b[64 + i] = v & 0xFF
    csum = checksum16(bytes(b))
    b[58:60] = csum.to_bytes(2, "little")
    return bytes(b)
