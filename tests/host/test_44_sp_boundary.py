"""#1233: caller-SP boundary proof for the $44 MA_SQRT far-call (normal DEV).

The normal DEV profile links slot $44 through the bank0 dispatcher
(`src/trampoline/multibank_dispatcher_44.s` = `far_call.inc`) into the bank5
body (`src/bank5/slot_44_bank5.s`). The dispatcher costs a fixed net 6 stack
bytes before the body JSR and the body pushes `php` (1 byte), so a caller JSR
(caller_SP -> caller_SP-2 at dispatcher entry) needs caller_SP >= $09 for the
stack pointer never to wrap through $FF. This module re-proves that boundary
from the LINKED bytes of a real debug build, not from the source comments:

- caller_SP = $09 (minimum in contract): the guard accepts; no wrap; the
  deepest S is $00 and the call never writes at or above caller_SP.
- caller_SP = $08 and below: the guard rejects with C=1 before the MPR6
  switch, returns with RTS, restores the stack pointer and leaves the live
  stack (above caller_SP) untouched. Without the guard $08 wraps through $FF
  at the body php and $06 overwrites two caller bytes.
- caller_SP < 4: already wrapped by the caller's own JSR; the guard still
  rejects and balances the stack (only the return contract is asserted).
- a representative larger caller_SP ($FF) behaves identically to $09.
- the prologue is EXECUTED (guard branches included) from the linked bytes;
  the body and tail remain a linear push/pop walk, not an instruction-level
  proof. The build-time verifier independently pins the guard shape and the
  STACK_BOUNDS row ($07 dispatcher entry = $09 caller).

Scope: DEV-only, ABI UNVERIFIED, release_eligible false. This is not a
System Card compatibility claim. NMI is not masked by SEI: the no-interrupt
floor is $09, the NMI-entry-safe floor is $0B; NMI absence across the call is
the documented caller contract (docs/497-mpr1-stack-contract.md).
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402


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


PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}
SLOT = 0x44
LIVE_SENTINEL = 0xA5
MPR6_INIT = 0x05
MPR6, MPR7 = "#$40", "#$80"


def _imm(operand):
    op = operand.strip().lower()
    if op.startswith("#$"):
        return int(op[2:], 16)
    return None


def _stack_operand(operand):
    op = operand.strip().lower()
    if op.startswith("$21") and op.endswith(",x"):
        return int(op[1:5], 16)
    return None


def _branch_target(address, raw):
    offset = raw[1] - 0x100 if raw[1] >= 0x80 else raw[1]
    return address + 2 + offset


def _run_prologue(caller_sp, dispatcher):
    """Execute the linked dispatcher up to its body JSR (or its reject RTS).

    Models the subset of HuC6280 used before the body call: the guard's
    CPX/BCC/BCS, PHP/PLP, PHX/PLX, PHA/PLA, TMA/TAM, TSX, TAX, LDA #imm and
    LDA $21xx,X. Returns a dict with the stack/register/MPR state. `writes`
    is every stack address written; `protected` is the caller's live stack
    (above caller_sp) which must be untouched.
    """
    s = caller_sp & 0xFF
    a = x = 0x5A
    y = 0x3C
    p = 0x20          # caller P: I=0, C=0, Z=0, N=0, V=0
    mem = {}
    writes = []
    mpr6 = MPR6_INIT
    mpr_writes = []
    wrapped = False
    min_s = s
    protected = {addr: LIVE_SENTINEL for addr in range(caller_sp + 1, 0x100)}
    mem.update(protected)

    def push(value):
        nonlocal s, wrapped, min_s
        mem[s] = value
        writes.append(s)
        if s == 0:
            wrapped = True
        s = (s - 1) & 0xFF
        min_s = min(min_s, s)

    def pop():
        nonlocal s
        s = (s + 1) & 0xFF
        return mem.pop(s, None)

    # Caller JSR to the dispatcher entry (2 return bytes).
    push(0x12)
    push(0x34)

    index_of = {row[0]: i for i, row in enumerate(dispatcher)}
    i = 0
    result = None
    while i < len(dispatcher):
        address, _length, raw, mnemonic, operand = dispatcher[i]
        if mnemonic == "php":
            push(p)
        elif mnemonic == "sei":
            p |= 0x04
        elif mnemonic == "pha":
            push(a)
        elif mnemonic == "phx":
            push(x)
        elif mnemonic == "tma":
            if operand == MPR6:
                a = mpr6
            elif operand == MPR7:
                raise AssertionError("dispatcher reads MPR7")
        elif mnemonic == "tam":
            if operand == MPR6:
                mpr6 = a
                mpr_writes.append(("mpr6", a))
            elif operand == MPR7:
                raise AssertionError("dispatcher writes MPR7")
        elif mnemonic == "tsx":
            x = s
        elif mnemonic == "tax":
            x = a
        elif mnemonic == "txa":
            a = x
        elif mnemonic == "pla":
            a = pop()
        elif mnemonic == "plx":
            x = pop()
        elif mnemonic == "plp":
            p = pop()
        elif mnemonic == "lda":
            imm = _imm(operand)
            base = _stack_operand(operand)
            if imm is not None:
                a = imm
            elif base is not None:
                # mem is keyed by the stack-page offset (S), not the full
                # $21xx address: $2100 + offset.
                a = mem.get((base + x) & 0xFF, 0)
            else:
                raise AssertionError(f"unmodelled LDA {operand}")
        elif mnemonic == "cpx":
            imm = _imm(operand)
            diff = (x - imm) & 0xFF
            p = (p & ~0x83) | (0x01 if x >= imm else 0) | (0x02 if diff == 0 else 0) | (diff & 0x80)
        elif mnemonic == "sec":
            p |= 0x01
        elif mnemonic in ("bcc", "bcs"):
            taken = (p & 0x01) == 0 if mnemonic == "bcc" else (p & 0x01) != 0
            if taken:
                i = index_of[_branch_target(address, raw)]
                continue
        elif mnemonic == "jsr":
            push(0x56)
            push(0x78)
            result = "accept"
            i += 1
            break
        elif mnemonic == "rts":
            s = (s + 2) & 0xFF
            result = "reject"
            i += 1
            break
        else:
            raise AssertionError(f"unmodelled prologue instruction {mnemonic}")
        i += 1
    return {
        "result": result,
        "s": s,
        "min_s": min_s,
        "wrapped": wrapped,
        "writes": writes,
        "mpr6": mpr6,
        "mpr_writes": mpr_writes,
        "a": a,
        "x": x,
        "y": y,
        "p": p,
        "mem": mem,
        "protected": protected,
        "jsr_index": i - 1 if result == "accept" else None,
    }


def _simulate(caller_sp, dispatcher, body):
    """Walk the linked call at `caller_sp` through the prologue, body and tail.

    The prologue is EXECUTED (guard branches included) by `_run_prologue`;
    the body and the dispatcher tail are still a linear push/pop walk (not an
    instruction-level proof of the body). Returns the prologue state plus the
    whole-call `min_s`, `wrapped` and `final_s`.
    """
    pro = _run_prologue(caller_sp, dispatcher)
    if pro["result"] == "reject":
        pro.update(min_s=pro["min_s"], wrapped=pro["wrapped"],
                   final_s=pro["s"], plp_reads=[])
        return pro

    s = pro["s"]
    wrapped = pro["wrapped"]
    min_s = pro["min_s"]
    writes = list(pro["writes"])

    def push():
        nonlocal s, wrapped, min_s
        writes.append(s)
        if s == 0:
            wrapped = True
        s = (s - 1) & 0xFF
        min_s = min(min_s, s)

    for _address, _length, _raw, mnemonic, _operand in body:
        if mnemonic in PUSHES:
            push()
        elif mnemonic in POPS:
            s = (s + 1) & 0xFF
        elif mnemonic == "rts":
            s = (s + 2) & 0xFF

    x = None
    plp_reads = []
    tail = dispatcher[pro["jsr_index"] + 1:]
    for _address, _length, _raw, mnemonic, _operand in tail:
        if mnemonic == "plp":
            plp_reads.append((s + 1) & 0xFF)
            s = (s + 1) & 0xFF
        elif mnemonic == "tsx":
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
            break
    pro.update(min_s=min_s, wrapped=wrapped, writes=writes, final_s=s,
               plp_reads=plp_reads)
    return pro


@requires_cc65
class TestSqrt44CallerSpBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatcher, cls.body = _build_and_decode()

    def test_guard_accepts_caller_sp_09(self):
        # Minimum in-contract value: the guard accepts, the stack never wraps
        # and the deepest S is $00 (caller JSR 2 + dispatcher net 6 + body
        # php 1 = 9 bytes).
        r = _simulate(0x09, self.dispatcher, self.body)
        self.assertEqual(r["result"], "accept")
        self.assertFalse(r["wrapped"])
        self.assertEqual(r["min_s"], 0x00)
        self.assertEqual(0x09 - r["min_s"], 9)
        self.assertEqual(r["final_s"], 0x09)
        self.assertTrue(all(address <= 0x09 for address in r["writes"]))
        # Body inputs A/X survive the guard's probe.
        self.assertEqual((r["a"], r["x"]), (0x5A, 0x5A))
        # MPR6 is saved and restored; MPR7 is never touched.
        self.assertEqual(r["mpr6"], MPR6_INIT)
        self.assertEqual(r["plp_reads"], [0x09 - 2])

    def test_guard_rejects_08_and_below(self):
        # $08 is the measured first unsafe value: without the guard the body
        # php wraps S=$00 -> $FF into the caller's live stack. The guard
        # rejects it before the MPR6 switch, returns normally and leaves the
        # live stack (above caller SP) untouched.
        for caller_sp in range(4, 0x09):
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "reject")
                self.assertFalse(r["wrapped"])
                self.assertEqual(r["final_s"], caller_sp)
                self.assertEqual(r["mpr_writes"], [])
                for address, value in r["protected"].items():
                    self.assertEqual(r["mem"].get(address, value), value,
                                     f"live stack ${address:02X} changed")
                # Defined reject signal: C=1, everything else from caller P.
                self.assertEqual(r["p"], 0x21)
                self.assertEqual((r["a"], r["x"]), (0x5A, 0x5A))

    def test_guard_rejects_old_06_and_07_floors(self):
        # $06/$07 were the documented single-bank floors; with the banked
        # dispatcher they are out of contract and now rejected, not silently
        # corrupting the caller.
        for caller_sp in (0x06, 0x07):
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "reject")
                self.assertEqual(r["final_s"], caller_sp)
                self.assertEqual(r["mpr_writes"], [])

    def test_guard_wrapped_caller_sp_still_returns(self):
        # caller SP < 4 is already wrapped by the caller's own JSR; the guard
        # still rejects and balances the stack instead of mistaking the wrap
        # for a large SP. These values are outside the guard's proved no-wrap
        # domain, so only the return contract is asserted.
        for caller_sp in range(0, 4):
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "reject")
                self.assertEqual(r["final_s"], caller_sp)
                self.assertEqual(r["mpr_writes"], [])

    def test_representative_larger_caller_sp(self):
        r = _simulate(0xFF, self.dispatcher, self.body)
        self.assertEqual(r["result"], "accept")
        self.assertFalse(r["wrapped"])
        self.assertEqual(r["min_s"], 0xF6)
        self.assertEqual(r["final_s"], 0xFF)
        self.assertTrue(all(address <= 0xFF for address in r["writes"]))
        self.assertEqual(r["mpr6"], MPR6_INIT)

    def test_guard_shape_is_before_mpr_switch(self):
        # Static ordering: both guard branches and the guard's TSX precede the
        # first MPR6 access, and the guard never touches MPR7.
        mnemonics = [(row[0], row[3], row[4]) for row in self.dispatcher]
        first_mpr = next(i for i, (_a, m, _o) in enumerate(mnemonics)
                         if m in ("tma", "tam"))
        guard_branches = [i for i, (_a, m, _o) in enumerate(mnemonics)
                          if m in ("bcc", "bcs")]
        self.assertEqual(len(guard_branches), 2)
        self.assertTrue(all(i < first_mpr for i in guard_branches))
        self.assertFalse(any(m in ("tma", "tam") and o == MPR7
                             for _a, m, o in mnemonics))

    def test_pinned_row_is_entry_bound(self):
        # The $44 row stays $07 (caller $09): the guard enforces the existing
        # bound rather than raising it, and its low compare is entry_min - 2.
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
