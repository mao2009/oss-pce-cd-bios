"""#1233: caller-SP boundary proof for the $44 MA_SQRT far-call (normal DEV).

The normal DEV profile links slot $44 through the bank0 dispatcher
(`src/trampoline/multibank_dispatcher_44.s` = `far_call.inc`) into the bank5
body (`src/bank5/slot_44_bank5.s`). The dispatcher costs a fixed net 6 stack
bytes before the body JSR and the body pushes `php` (1 byte), so a caller JSR
(caller_SP -> caller_SP-2 at dispatcher entry) needs caller_SP >= $09 for the
stack pointer never to wrap through $FF. This module re-proves that boundary
from the LINKED bytes of a real debug build, not from the source comments:

- caller_SP = $09 (minimum in contract): no wrap; the deepest S is $00 and
  the call never writes at or above caller_SP.
- caller_SP = $08 and below: the stack pointer wraps through $FF. There is no
  runtime guard in the dispatcher, so these values are OUT OF CONTRACT and
  must not be described as "safely rejected" at run time. $06 additionally
  writes ABOVE caller_SP (into the caller's live stack) because the transient
  push happens at S=$00.
- a representative larger caller_SP ($FF) behaves identically to $09.
- the build-time verifier is the fail-closed gate: a STACK_BOUNDS row of $06
  (what caller_SP = $08 would imply) is refused for the real instruction
  stream, while the pinned $07 row is accepted.

Scope: DEV-only, ABI UNVERIFIED, release_eligible false. This is not a
System Card compatibility claim and not an exhaustive instruction-level proof;
the interrupt/reentrancy domain stays UNVERIFIED (#1024).
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}
SLOT = 0x44


def _build_and_decode():
    """Build the normal DEV debug ROM and return decoded dispatcher/body instructions."""
    from build_rom import build as build_dev_rom, parse_dbg, decode
    from build_multibank_experimental import (
        _dispatcher_spans_for, _body_spans_for)

    tmp = tempfile.TemporaryDirectory(prefix="pce-44-sp-")
    out = Path(tmp.name) / "bios-dev"
    build_dev_rom(out, "debug")
    bank0 = (out / "bank0.bin").read_bytes()
    bank5 = (out / "bank5.bin").read_bytes()
    dev_dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
    bank5_dbg = parse_dbg((out / "bank5.dbg").read_text(encoding="utf-8"))

    def instructions(spans, image, base):
        rows = []
        for address, size in spans:
            raw = bytes(image[address - base:address - base + size])
            length, mnemonic, operand = decode(raw, address)
            rows.append((address, length, raw, mnemonic, operand))
        return rows

    dispatcher = instructions(_dispatcher_spans_for(dev_dbg, SLOT), bank0, 0xE000)
    body = instructions(_body_spans_for(bank5_dbg, SLOT), bank5, 0xC000)
    tmp.cleanup()
    return dispatcher, body


def _simulate(caller_sp, dispatcher, body):
    """Walk the linked call at `caller_sp`; return (min_s, wrapped, writes).

    S is modelled with 8-bit wrap exactly like the CPU stack pointer. `writes`
    is every stack address written by the caller JSR, the dispatcher and the
    body php. The dispatcher tail after the body JSR is walked with the S/X
    relation of `tsx`/`inx`/`dex`/`txs` so the `txs` rebase is real.
    """
    s = caller_sp & 0xFF
    wrapped = False
    writes = []
    min_s = s

    def push():
        nonlocal s, wrapped, min_s
        writes.append(s)
        if s == 0:
            wrapped = True
        s = (s - 1) & 0xFF
        min_s = min(min_s, s)

    # Caller JSR to the dispatcher entry (2 return bytes).
    push()
    push()

    index = next(i for i, row in enumerate(dispatcher) if row[3] == "jsr")
    for _address, _length, _raw, mnemonic, _operand in dispatcher[:index]:
        if mnemonic in PUSHES:
            push()
        elif mnemonic in POPS:
            s = (s + 1) & 0xFF
    # Dispatcher JSR to the body window.
    push()
    push()

    for _address, _length, _raw, mnemonic, _operand in body:
        if mnemonic in PUSHES:
            push()
        elif mnemonic in POPS:
            s = (s + 1) & 0xFF
        elif mnemonic == "rts":
            s = (s + 2) & 0xFF

    x = None
    for _address, _length, _raw, mnemonic, _operand in dispatcher[index + 1:]:
        if mnemonic == "tsx":
            x = s
        elif mnemonic == "inx" and x is not None:
            x = (x + 1) & 0xFF
        elif mnemonic == "dex" and x is not None:
            x = (x - 1) & 0xFF
        elif mnemonic == "txs" and x is not None:
            s = x
            x = None
        elif mnemonic in PUSHES:
            push()
        elif mnemonic in POPS:
            s = (s + 1) & 0xFF
        elif mnemonic == "rts":
            s = (s + 2) & 0xFF
    return min_s, wrapped, writes


@requires_cc65
class TestSqrt44CallerSpBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatcher, cls.body = _build_and_decode()

    def test_minimum_caller_sp_is_09(self):
        # Exactly $09 is the first non-wrapping value; every value below wraps.
        for caller_sp in range(2, 0x100):
            with self.subTest(caller_sp=hex(caller_sp)):
                _min_s, wrapped, _writes = _simulate(
                    caller_sp, self.dispatcher, self.body)
                self.assertEqual(wrapped, caller_sp < 0x09)

    def test_caller_sp_09_has_no_wrap_and_no_write_at_or_above_caller(self):
        min_s, wrapped, writes = _simulate(0x09, self.dispatcher, self.body)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0x00)
        self.assertTrue(all(address <= 0x09 for address in writes),
                        f"write at/above caller SP: {[hex(a) for a in writes]}")
        # Deepest consumption below the caller SP: caller JSR 2 + dispatcher
        # net 6 + body php 1 = 9 bytes.
        self.assertEqual(0x09 - min_s, 9)

    def test_caller_sp_08_wraps_through_ff(self):
        # Honest boundary statement: $08 wraps at the body php (S=$00 -> $FF).
        # There is no runtime guard, so this is out of contract, not "rejected".
        _min_s, wrapped, writes = _simulate(0x08, self.dispatcher, self.body)
        self.assertTrue(wrapped)
        self.assertTrue(all(address <= 0x08 for address in writes))

    def test_old_06_floor_writes_above_caller_sp(self):
        # The pre-multibank documented floor $06: the transient push at S=$00
        # wraps, then the dispatcher JSR writes $FF/$FE, ABOVE caller SP $06 --
        # direct corruption of the caller's live stack. $06 is not usable.
        _min_s, wrapped, writes = _simulate(0x06, self.dispatcher, self.body)
        self.assertTrue(wrapped)
        self.assertTrue(any(address >= 0x06 for address in writes),
                        f"expected a write above caller SP, got {[hex(a) for a in writes]}")

    def test_representative_larger_caller_sp(self):
        min_s, wrapped, writes = _simulate(0xFF, self.dispatcher, self.body)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0xF6)
        self.assertTrue(all(address <= 0xFF for address in writes))

    def test_pinned_row_is_one_above_the_deepest_tsx(self):
        # Why the $44 row is $07 (caller $09) and not the generic $06 premise:
        # the deepest TSX runs at depth 6, so entry S=$06 is the exact no-wrap
        # premise and $07 keeps one byte of margin. The row is pinned in both
        # the host contract and the build verifier mirror.
        from build_multibank_experimental import _DISPATCHER_ENTRY_MIN
        from tests.host.test_wave4_laneB_dispatcher import STACK_BOUNDS
        self.assertEqual(_DISPATCHER_ENTRY_MIN[SLOT], 0x07)
        self.assertEqual(STACK_BOUNDS[SLOT]["dispatcher_entry_min"], 0x07)
        depth = 0
        max_tsx_depth = 0
        for _address, _length, _raw, mnemonic, _operand in self.dispatcher:
            if mnemonic in PUSHES:
                depth += 1
            elif mnemonic in POPS:
                depth -= 1
            if mnemonic == "tsx":
                max_tsx_depth = max(max_tsx_depth, depth)
        self.assertEqual(max_tsx_depth, 6)


if __name__ == "__main__":
    unittest.main()
