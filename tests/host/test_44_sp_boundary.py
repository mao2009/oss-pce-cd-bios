"""#1233: caller-SP boundary proof for the $44 MA_SQRT far-call (normal DEV).

The normal DEV profile links slot $44 through the bank0 dispatcher
(`src/trampoline/multibank_dispatcher_44.s` = `far_call.inc`) into the bank5
body (`src/bank5/slot_44_bank5.s`). The dispatcher costs a fixed net 6 stack
bytes before the body JSR and the body pushes `php` (1 byte), so a caller JSR
(caller_SP -> caller_SP-2 at dispatcher entry) needs caller_SP >= $09 for the
stack pointer never to wrap through $FF. This module re-proves that boundary
from the LINKED bytes of a real debug build, not from the source comments:

- caller_SP = $09 (minimum in contract): the guard accepts; no wrap; the
  deepest S is $00 and the call never writes above caller_SP (the caller JSR
  return address is written at caller_SP/caller_SP-1).
- caller_SP = $04..$08: no push wraps; the guard rejects with C=1 before the
  MPR6 switch, returns with RTS, restores the stack pointer and writes
  nothing above caller_SP. Without the guard $08 would wrap through $FF at
  the body php.
- caller_SP = $00..$03: S has already wrapped through $00 and exactly which
  push wraps depends on the value (JSR at $00/$01, PHP at $02, PHX at $03;
  see the test below). At $00..$02 a byte above caller_SP was written before
  the guard ran; at $03 nothing above caller_SP was written but X=$FF is
  indistinguishable from a large SP, so the reject is conservative. The
  guard still rejects and balances the stack, but only the return contract
  is asserted -- no live-stack protection for arbitrary SP.
- a representative larger caller_SP ($FF) behaves identically to $09.
- the prologue is EXECUTED (guard branches included) from the linked bytes;
  the body and tail remain a linear push/pop walk, not an instruction-level
  proof. The build-time verifier independently pins the guard shape and the
  STACK_BOUNDS row ($07 dispatcher entry = $09 caller).

Scope: DEV-only, ABI UNVERIFIED, release_eligible false. This is not a
System Card compatibility claim. NMI is not masked by SEI: $09 is only the
no-interrupt floor; $0B is the NMI-ENTRY-ONLY boundary (the entry frame stays
below caller SP but S ends wrapped) and $0C the combined normal+NMI-entry
no-wrap floor. The NMI handler's own stack use is UNSETTLED. NMI absence
across the call is a minimal DEV-only proposal awaiting Owner approval
(docs/78-ma-sqrt-reference-prep.md section 8.3), NOT an approved contract;
the pinned core has no NMI path and real-hardware NMI is UNKNOWN.

Guarantee limits of this host model (what it proves and what it does NOT):

- Proved: the linked dispatcher prologue is executed instruction by
  instruction (guard branches included) over a byte-accurate stack memory
  that is NOT erased by pops (a real 6502 pop only increments S and reads),
  with the caller's live stack pre-filled by a sentinel and checked strictly
  (a missing sentinel byte is a failure, never silently OK). The reject RTS
  reconstructs the caller return address and the model asserts it.
- NOT proved here: the accept-path return PC and the MPR6 restore. After the
  body JSR the dispatcher tail rewinds the stack (TSX/INX/TXS) and reloads
  the saved MPR6 with `lda $2100,x; tam6`; this model walks the tail as a
  linear push/pop depth only, it does not execute its data flow. MPR6 is
  therefore asserted to be the BODY BANK at the body entry, and its restore
  is only checked structurally (a TAM6 exists after the JSR, MPR7 is never
  touched) plus by the real-core reject/normal run
  (tests/integration/geargrafx_dev_sqrt.py), whose guest proves the return
  address by reaching its halt loop and observes MPR6 after the call.
- The body itself is a linear push/pop walk, not an instruction-level proof.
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
# Caller MPR6 is deliberately NOT the destination bank: otherwise a "restored"
# assertion would also pass when MPR6 was never switched or never restored.
MPR6_INIT = 0x03
FAR_BANK = 0x05
CALLER_RETURN = 0x1234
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


def _run_prologue(caller_sp, dispatcher, caller_p=0x20):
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
    p = caller_p      # caller P, e.g. 0x20: I=0, C=0, Z=0, N=0, V=0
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
        # Real HuC6280/6502: increment S and READ; the byte is not erased.
        # Keeping it makes the live-stack sentinel check meaningful (a byte
        # overwritten and later popped still shows the overwrite).
        nonlocal s
        s = (s + 1) & 0xFF
        return mem.get(s)

    # Caller JSR to the dispatcher entry: the CPU stacks the address of the
    # JSR's last byte (return address - 1); RTS pops low then high and adds 1.
    push((CALLER_RETURN - 1) >> 8)
    push((CALLER_RETURN - 1) & 0xFF)

    index_of = {row[0]: i for i, row in enumerate(dispatcher)}
    i = 0
    result = None
    return_pc = None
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
            low = pop()
            high = pop()
            return_pc = (((high or 0) << 8) | (low or 0)) + 1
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
        "return_pc": return_pc,
        "jsr_index": i - 1 if result == "accept" else None,
    }


def _simulate(caller_sp, dispatcher, body, caller_p=0x20):
    """Walk the linked call at `caller_sp` through the prologue, body and tail.

    The prologue is EXECUTED (guard branches included) by `_run_prologue`;
    the body and the dispatcher tail are still a linear push/pop walk (not an
    instruction-level proof of the body). Returns the prologue state plus the
    whole-call `min_s`, `wrapped` and `final_s`.
    """
    pro = _run_prologue(caller_sp, dispatcher, caller_p)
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
        # MPR6 is SWITCHED to the body bank before the body JSR (initial value
        # deliberately differs from the destination bank). Its restore happens
        # in the tail, which this model does not execute; see the module
        # docstring and test_mpr6_restore_is_tail_structural_only.
        self.assertEqual(r["mpr6"], FAR_BANK)
        self.assertEqual(r["mpr_writes"], [("mpr6", FAR_BANK)])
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
                self.assertEqual(r["return_pc"], CALLER_RETURN)
                self.assertEqual(r["mpr_writes"], [])
                self.assertEqual(r["mpr6"], MPR6_INIT)
                for address, value in r["protected"].items():
                    # Strict: a popped byte is not erased, and a missing byte
                    # is a failure (never defaulted to the sentinel as OK).
                    self.assertIn(address, r["mem"],
                                  f"live stack ${address:02X} was erased")
                    self.assertEqual(r["mem"][address], value,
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
                self.assertEqual(r["return_pc"], CALLER_RETURN)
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
                self.assertEqual(r["return_pc"], CALLER_RETURN)
                self.assertEqual(r["mpr_writes"], [])

    def test_representative_larger_caller_sp(self):
        r = _simulate(0xFF, self.dispatcher, self.body)
        self.assertEqual(r["result"], "accept")
        self.assertFalse(r["wrapped"])
        self.assertEqual(r["min_s"], 0xF6)
        self.assertEqual(r["final_s"], 0xFF)
        self.assertTrue(all(address <= 0xFF for address in r["writes"]))
        self.assertEqual(r["mpr6"], FAR_BANK)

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

    def test_nmi_entry_boundary_table(self):
        # NMI is not masked by SEI. At the normal deepest S a 3-byte NMI entry
        # frame writes S, S-1, S-2. Derived from the linked bytes:
        #   $09 no-interrupt floor only (entry overwrites above caller SP)
        #   $0A still overwrites above caller SP
        #   $0B NMI-entry-only boundary: entry stays below caller SP but S
        #       ends wrapped at $FF -- NOT wrap-free (the handler's own
        #       pushes overwrite above caller SP; handler use is UNSETTLED)
        #   $0C combined normal+NMI-entry no-wrap floor (S ends at $00)
        expected = {
            0x09: {"deepest": 0x00, "overwrites": True, "end_s": 0xFD},
            0x0A: {"deepest": 0x01, "overwrites": True, "end_s": 0xFE},
            0x0B: {"deepest": 0x02, "overwrites": False, "end_s": 0xFF},
            0x0C: {"deepest": 0x03, "overwrites": False, "end_s": 0x00},
            0x0D: {"deepest": 0x04, "overwrites": False, "end_s": 0x01},
            0xFF: {"deepest": 0xF6, "overwrites": False, "end_s": 0xF3},
        }
        for caller_sp, want in expected.items():
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "accept")
                self.assertEqual(r["min_s"], want["deepest"])
                writes = [(want["deepest"] - i) & 0xFF for i in range(3)]
                self.assertEqual(any(address > caller_sp for address in writes),
                                 want["overwrites"])
                self.assertEqual((want["deepest"] - 3) & 0xFF, want["end_s"])
        # $0B is the entry-only boundary (ends wrapped), $0C the no-wrap one.
        self.assertEqual(expected[0x0B]["end_s"], 0xFF)
        self.assertEqual(expected[0x0C]["end_s"], 0x00)

    def test_low_sp_wrap_sources(self):
        # $04..$08: nothing wraps; every write is at or below caller SP.
        for caller_sp in range(0x04, 0x09):
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "reject")
                self.assertLessEqual(max(r["writes"]), caller_sp)
                self.assertEqual(r["final_s"], caller_sp)
        # $00..$03: S has already wrapped through $00. Exactly which push
        # wraps differs per value (derived from the writes, not assumed) and
        # only the return contract is asserted: no live-stack protection.
        #   $00 first write above caller SP is the 2nd JSR push
        #   $01 it is the entry PHP (JSR wrapped S $00->$FF)
        #   $02 it is the guard PHX (PHP wrapped S)
        #   $03 nothing is written above caller SP, but PHX wrapped S to
        #       $FF, so X=$FF and the guard rejects conservatively
        first_above = {}
        for caller_sp in range(0x00, 0x04):
            with self.subTest(caller_sp=hex(caller_sp)):
                r = _simulate(caller_sp, self.dispatcher, self.body)
                self.assertEqual(r["result"], "reject")
                self.assertEqual(r["final_s"], caller_sp)
                self.assertEqual(r["mpr_writes"], [])
                above = [i for i, address in enumerate(r["writes"])
                         if address > caller_sp]
                first_above[caller_sp] = above[0] if above else None
        self.assertEqual(first_above, {0x00: 1, 0x01: 2, 0x02: 3, 0x03: None})

    def test_reject_c_cannot_distinguish_from_success(self):
        # The normal path restores caller P (C included), so a caller that
        # entered with C=1 also returns C=1 after a successful sqrt. C=1 is
        # only an auxiliary reject signal, never an error protocol.
        for caller_p in (0x20, 0x21, 0x24):
            with self.subTest(caller_p=hex(caller_p)):
                reject = _simulate(0x08, self.dispatcher, self.body,
                                   caller_p=caller_p)
                self.assertEqual(reject["result"], "reject")
                self.assertEqual(reject["p"], caller_p | 0x01)
                self.assertEqual(reject["mpr_writes"], [])
                self.assertEqual((reject["a"], reject["x"]), (0x5A, 0x5A))
                accept = _simulate(0xFF, self.dispatcher, self.body,
                                   caller_p=caller_p)
                self.assertEqual(accept["result"], "accept")
                # The single normal-path PLP reads exactly the entry-PHP slot,
                # so the caller P (C included) is what the caller gets back.
                self.assertEqual(accept["plp_reads"], [0xFF - 2])
                self.assertEqual(sum(1 for _a, _l, _r, m, _o in self.dispatcher
                                     if m == "sec"), 1)
        # SEC exists only in the reject stub.
        secs = [i for i, row in enumerate(self.dispatcher) if row[3] == "sec"]
        rts = sorted(i for i, row in enumerate(self.dispatcher) if row[3] == "rts")
        self.assertEqual(len(rts), 2)
        normal_rts = rts[0]
        self.assertTrue(all(i > normal_rts for i in secs))

    def test_irq_window_covers_guard_switch_and_body(self):
        # SEI runs immediately after the entry PHP and the final normal-path
        # PLP is after the MPR6 restore: the guard, the MPR6 switch, the body
        # call and the MPR6 restore all run at I=1. Only RTS follows that PLP
        # (the exposed regions for I=0 callers are outside this file).
        mnemonics = [row[3] for row in self.dispatcher]
        self.assertEqual(mnemonics[:2], ["php", "sei"])
        last_tam = max(i for i, m in enumerate(mnemonics) if m == "tam")
        rts = sorted(i for i, m in enumerate(mnemonics) if m == "rts")
        self.assertEqual(len(rts), 2)
        normal_rts = rts[0]
        self.assertEqual(mnemonics[normal_rts - 1], "plp")
        self.assertLess(last_tam, normal_rts - 1)
        guard_branches = [i for i, m in enumerate(mnemonics) if m in ("bcc", "bcs")]
        self.assertTrue(all(i > 1 for i in guard_branches))
    def test_mpr6_restore_is_tail_structural_only(self):
        # The host prologue model stops at the body JSR, so MPR6 restore is
        # NOT proven by execution here. It is asserted structurally: exactly
        # one TAM6 after the JSR, and MPR7 never accessed anywhere. The
        # observable restore is proven by the real-core integration run.
        jsr = next(i for i, row in enumerate(self.dispatcher) if row[3] == "jsr")
        after = [(row[3], row[4]) for row in self.dispatcher[jsr + 1:]]
        self.assertEqual([entry for entry in after if entry[0] == "tam"],
                         [("tam", MPR6)])
        self.assertFalse(any(m in ("tma", "tam") and o == MPR7
                             for m, o in after))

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
