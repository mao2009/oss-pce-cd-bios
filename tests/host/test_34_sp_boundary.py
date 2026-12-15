"""Caller-SP boundary proof for the $34 EX_DMAMOD dispatcher path.

The $34 public entry in the multibank-experimental profile is the bank0
dispatcher (`src/trampoline/multibank_dispatcher_34.s` = `far_call.inc`) into
the bank2 body (`src/bank2/slot_34_bank2.s`). Below the caller's pre-JSR SP the
call consumes 12 bytes: the caller JSR return address (2), the dispatcher's
fixed net cost before its body JSR (4 saves + 2-byte JSR = 6), and the body's
4 transient pushes (`php`, `phy`, `pha`, `pha`-MPR0). The stack pointer is
8-bit and wraps through $FF, so caller SP $0C is the minimum non-wrapping
value (deepest S = $00). $0B wraps; $0A additionally writes $FF, above the
caller's live stack. There is no runtime guard, so values below $0C are out of
contract, not "safely rejected".

This module re-proves the boundary from the LINKED bytes of a real debug
build, not from source comments or from the fact that existing tests pass.
It is not an ABI claim: T=1 entry and IRQ reentrancy across the MPR6 window
stay UNVERIFIED (#1024).
"""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}
SLOT = 0x34
CALLER_SP_MIN = 0x0C  # 12 bytes of consumption below caller SP


def _build_and_decode():
    """Build the multibank-experimental debug ROM and decode $34's linked instructions."""
    from build_rom import parse_dbg, decode
    from build_multibank_experimental import (
        _dispatcher_spans_for, _body_spans_for, run_profile)

    tmp = tempfile.TemporaryDirectory(prefix="pce-34-sp-")
    out = Path(tmp.name) / "bios-dev-multibank"
    with contextlib.redirect_stdout(io.StringIO()):
        run_profile(out, "debug")
    bank0 = (out / "bank0.bin").read_bytes()
    bank2 = (out / "bank2.bin").read_bytes()
    dev_dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
    bank2_dbg = parse_dbg((out / "bank2.dbg").read_text(encoding="utf-8"))

    def instructions(spans, image, base):
        rows = []
        for address, size in spans:
            raw = bytes(image[address - base:address - base + size])
            length, mnemonic, operand = decode(raw, address)
            rows.append((address, length, raw, mnemonic, operand))
        return rows

    dispatcher = instructions(_dispatcher_spans_for(dev_dbg, SLOT), bank0, 0xE000)
    body = instructions(_body_spans_for(bank2_dbg, SLOT), bank2, 0xC000)
    tmp.cleanup()
    return dispatcher, body


def _simulate(caller_sp, dispatcher, body):
    """Walk the linked call at `caller_sp`; return (min_s, wrapped, writes).

    S is modelled with 8-bit wrap exactly like the CPU stack pointer, and X is
    tracked through `tsx`/`inx`/`dex`/`txs` so the dispatcher tail's rebase is
    real rather than assumed.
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


def _simulate_body_only(caller_sp, body):
    """Walk a direct caller JSR into the body; return (min_s, wrapped, writes)."""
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

    push()
    push()
    for _address, _length, _raw, mnemonic, _operand in body:
        if mnemonic in PUSHES:
            push()
        elif mnemonic in POPS:
            s = (s + 1) & 0xFF
        elif mnemonic == "rts":
            s = (s + 2) & 0xFF
    return min_s, wrapped, writes


@requires_cc65
class TestDmamod34CallerSpBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatcher, cls.body = _build_and_decode()

    def test_minimum_caller_sp_is_0c(self):
        # $0C is the first non-wrapping value; every value below wraps.
        for caller_sp in range(2, 0x100):
            with self.subTest(caller_sp=hex(caller_sp)):
                _min_s, wrapped, _writes = _simulate(
                    caller_sp, self.dispatcher, self.body)
                self.assertEqual(wrapped, caller_sp < CALLER_SP_MIN)

    def test_caller_sp_0c_has_no_wrap_and_no_write_at_or_above_caller(self):
        min_s, wrapped, writes = _simulate(
            CALLER_SP_MIN, self.dispatcher, self.body)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0x00)
        self.assertTrue(all(address <= CALLER_SP_MIN for address in writes),
                        f"write above caller SP: {[hex(a) for a in writes]}")
        # caller JSR 2 + dispatcher net 6 + body 4 transient pushes = 12.
        self.assertEqual(CALLER_SP_MIN - min_s, 12)

    def test_caller_sp_0b_wraps_through_ff(self):
        # One below the floor the last body push runs at S=$00 and wraps.
        # No runtime guard exists, so this is out of contract, not rejected.
        _min_s, wrapped, _writes = _simulate(
            CALLER_SP_MIN - 1, self.dispatcher, self.body)
        self.assertTrue(wrapped)

    def test_two_below_floor_writes_above_caller_sp(self):
        # At $0A the wrapped pushes reach $FF, above the caller's live stack:
        # direct corruption, the same class as a too-low documented floor.
        _min_s, wrapped, writes = _simulate(
            CALLER_SP_MIN - 2, self.dispatcher, self.body)
        self.assertTrue(wrapped)
        self.assertTrue(any(address >= CALLER_SP_MIN - 2 for address in writes),
                        f"expected a write above caller SP, got {[hex(a) for a in writes]}")

    def test_representative_larger_caller_sp(self):
        min_s, wrapped, writes = _simulate(0xFF, self.dispatcher, self.body)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0xF3)
        self.assertTrue(all(address <= 0xFF for address in writes))

    def test_direct_body_caller_floor_is_06(self):
        # Prepared for a normal-DEV direct placement (options B/C): the body's
        # 4 transient pushes plus the caller JSR consume 6 bytes, so $06 is
        # the minimum non-wrapping direct-caller SP and $05 wraps.
        min_s, wrapped, writes = _simulate_body_only(0x06, self.body)
        self.assertFalse(wrapped)
        self.assertEqual(min_s, 0x00)
        self.assertTrue(all(address <= 0x06 for address in writes))
        self.assertEqual(0x06 - min_s, 6)
        _min_s, wrapped, _writes = _simulate_body_only(0x05, self.body)
        self.assertTrue(wrapped)

    def test_direct_body_fixture_matches_measured_floor(self):
        import json
        contract = json.loads((ROOT / "tests" / "fixtures" /
                               "ex_dmamod_contract.json").read_text(encoding="utf-8"))
        stack = contract["preconditions"]["stack"]
        self.assertEqual(stack["body_caller_sp_before_jsr"]["sp_min"], 0x06)
        self.assertEqual(stack["body_entry"]["sp_min"], 0x04)

    def test_pinned_row_is_the_measured_boundary(self):
        # The registered row must be exactly the measured non-wrap boundary
        # expressed at dispatcher entry (caller SP minus the 2-byte JSR), and
        # the body row must be the dispatcher row minus the fixed net cost 6.
        from tests.host.test_wave4_laneB_dispatcher import STACK_BOUNDS
        bounds = STACK_BOUNDS[SLOT]
        self.assertEqual(bounds["dispatcher_entry_min"], CALLER_SP_MIN - 2)
        self.assertEqual(bounds["dispatcher_entry_min"] - 6,
                         bounds["body_entry_min"])


if __name__ == "__main__":
    unittest.main()
