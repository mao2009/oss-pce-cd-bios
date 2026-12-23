"""Issue #1020 lane B: common far-call dispatcher (host-only, no ROM bytes).

Pins the Lane B contract for the shared trampoline body
(`src/trampoline/far_call.inc`) and its per-slot instances:
- (1) PoC measurement: the $3F dispatcher byte sequence and size.
- (2) Multi-API design: one shared source body, inline bytes per instance,
  MPR6 save/switch/restore guaranteed, MPR7 never touched, MPR1=$F8 caller
  precondition, per-API A/X/Y/P transparency, no WRAM scratch, two return
  paths distinguished, per-API stack bounds (never a blanket $0D/$0B/$05),
  T-flag/IRQ scope.
- (3) Sharing capacity effect: shared source must not change linked bytes
  (byte-identity with the PoC) and must not grow single-slot size; the
  rejected shared-tail alternative is recorded in the lane doc, not here.

A failure means the shared body drifted (new instructions, new addressing,
or a shape change with FAR_BANK), an instance was added without its own
re-proved stack bound, or #1042 review language regressed. It is NOT
evidence of ABI verification, boot, or compatibility.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import requires_cc65  # noqa: E402

SHARED = ROOT / "src" / "trampoline" / "far_call.inc"
INSTANCE_3F = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"

# Measured PoC dispatcher bytes (multibank-experimental debug build, entry
# $E7BE): 62 bytes / 46 instructions. Any edit that changes linked bytes fails
# closed here before it can reach the structural verifier. The low-S fix
# replaced every nonzero $21xx,X base with $2100,X plus an exact in-page X
# offset ($2103+$FE used to read $2201 outside the stack page at caller SP
# $06/$07); growth is +3 bytes for 3F/45 (three INX) and +9 for the $34 carry path (six INX + three DEX).
POC_DISPATCHER_BLOB = bytes.fromhex(
    "08 78 48 DA 43 40 48 A9 01 53 40 BA BD 03 21 48 BD 02 21 AA 68 "
    "20 00 C0 48 DA BA E8 E8 E8 BD 00 21 53 40 FA 68 48 8A 48 BA E8 "
    "E8 E8 E8 E8 9A CA CA CA CA BD 00 21 48 E8 BD 00 21 FA 28 60")
POC_DISPATCHER_LEN = 62
POC_DISPATCHER_INSTRUCTIONS = 46
POC_BODY_LEN = 42

# Per-API stack bounds. Each far_call.inc instance MUST be listed here with
# its own re-proved bound: dispatcher_entry_min is the minimum S at the
# dispatcher entry, body_entry_min the minimum S at the body entry; the
# shared body costs a fixed net 6 bytes (4 saves + balanced transient + the
# 2-byte JSR), so dispatcher_entry_min - 6 == body_entry_min must hold and is
# re-verified against linked bytes below. The $3F row is the PoC precedent
# only -- new slots must add their own row, never inherit this one.
STACK_BOUNDS = {
    0x34: {"dispatcher_entry_min": 0x0A, "body_entry_min": 0x04},
    0x3F: {"dispatcher_entry_min": 0x0B, "body_entry_min": 0x05},
    0x42: {"dispatcher_entry_min": 0x0D, "body_entry_min": 0x07},
    0x43: {"dispatcher_entry_min": 0x0D, "body_entry_min": 0x07},
    0x45: {"dispatcher_entry_min": 0x08, "body_entry_min": 0x02},
    0x44: {"dispatcher_entry_min": 0x07, "body_entry_min": 0x01},
    0x41: {"dispatcher_entry_min": 0x0A, "body_entry_min": 0x04},
    0x4F: {"dispatcher_entry_min": 0x0E, "body_entry_min": 0x08},
}

PUSHES = {"php", "pha", "phx", "phy"}
POPS = {"plp", "pla", "plx", "ply"}


def _code(text):
    return "\n".join(line.split(";")[0] for line in text.splitlines())


def _build_multibank(output):
    subprocess.run(
        [sys.executable, str(ROOT / "tools" / "build_rom.py"),
         "--profile", "multibank-experimental",
         "--mode", "debug", "--output", str(output)],
        check=True, timeout=180, env={**os.environ})


def _instances():
    """{slot: (instance_path, bank)} for every far_call.inc instance file."""
    found = {}
    for path in sorted((ROOT / "src" / "trampoline").glob("*.s")):
        text = path.read_text(encoding="utf-8")
        if '.include "far_call.inc"' not in text:
            continue
        slot_match = re.search(r"slot \$([0-9A-Fa-f]{2})", text)
        bank_match = re.search(r"FAR_BANK\s*=\s*(\d+)", text)
        if slot_match is None or bank_match is None:
            raise ValueError(f"{path.name}: far_call.inc instance must declare "
                             "its slot ($XX) and FAR_BANK")
        found[int(slot_match.group(1), 16)] = (path, int(bank_match.group(1)))
    return found


class TestLaneBContractLanguage(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import tests.host.test_wave4_laneB_dispatcher as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)

    def test_shared_body_exists(self):
        self.assertTrue(SHARED.exists())
        self.assertTrue(INSTANCE_3F.exists())

    def test_two_return_paths_distinguished_in_shared_body(self):
        text = SHARED.read_text(encoding="utf-8")
        for phrase in ("Two return paths", "API body -> Bank0 dispatcher",
                       "Bank0 dispatcher -> original caller",
                       "CALLER's window", "NOT a bank0 address",
                       "restores MPR6 from the stack before its own `rts`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, text)

    def test_no_blanket_bank0_return_claim(self):
        # PR #1042 review: the old blanket "the JSR/RTS return address is a
        # logical bank0 address" must not appear in the shared body or any
        # instance (only the dispatcher->body JSR stacks a bank0 address).
        for path in (SHARED, INSTANCE_3F):
            with self.subTest(file=path.name):
                self.assertNotIn("return address is a logical bank0",
                                 path.read_text(encoding="utf-8"))

    def test_no_blanket_sp_bound_in_shared_body(self):
        # The PoC $0D/$0B/$05 levels are instance- and PoC-scoped; the shared
        # body documents only its fixed 6-byte net cost. $0B/$0D may appear
        # there solely in the sentence naming the $3F PoC precedent.
        code = SHARED.read_text(encoding="utf-8")
        for line in code.splitlines():
            if "$0B" in line or "$0D" in line:
                self.assertTrue(any(tag in line for tag in
                                     ("$3F", "precedent", "blindly", "per-API")),
                                f"blanket PoC bound leaked into shared body: {line!r}")
        self.assertIn("6 bytes", code)
        inst = INSTANCE_3F.read_text(encoding="utf-8")
        self.assertIn("S >= $0B", inst)
        self.assertIn("PoC-scoped", inst)

    def test_t_irq_mpr_scope_documented(self):
        for path in (SHARED, INSTANCE_3F):
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                for phrase in ("MPR7", "MPR1", "$F8", "T=0", "#1024",
                               "SEI", "PLP", "$20FE"):
                    self.assertIn(phrase, text)

    def test_every_instance_has_proved_bound(self):
        # Fail-closed against blindly applying the PoC bound: any far_call.inc
        # instance whose slot is not in STACK_BOUNDS fails here.
        for slot, (path, _bank) in _instances().items():
            with self.subTest(slot=hex(slot)):
                self.assertIn(slot, STACK_BOUNDS,
                              f"{path.name}: slot ${slot:02X} has no re-proved "
                              "stack bound (do not inherit the $3F $0B bound)")

    def test_instance_selects_bank_only(self):
        # The instance file must not duplicate dispatcher logic: exactly one
        # FAR_BANK definition and one far_call.inc include, no raw switch
        # instructions of its own.
        code = _code(INSTANCE_3F.read_text(encoding="utf-8"))
        self.assertEqual(len(re.findall(r"FAR_BANK\s*=", code)), 1)
        self.assertIn('.include "far_call.inc"', code)
        for token in ("tma6", "tam6", "tsx", "txs", "jsr"):
            with self.subTest(token=token):
                self.assertNotIn(token, code.split())


class TestLaneBPocMeasurement(unittest.TestCase):
    @requires_cc65
    def test_dispatcher_blob_and_size(self):
        from build_rom import parse_dbg, decode  # noqa: E402
        from build_multibank_experimental import (  # noqa: E402
            _bank1_spans, _dispatcher_spans, _overrides_extent)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            _build_multibank(out)
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            b1dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
            bank0 = (out / "bank0.bin").read_bytes()
            bank1 = (out / "bank1.bin").read_bytes()
            spans = _dispatcher_spans(dbg)
            blob = b"".join(bytes(bank0[a - 0xE000:a - 0xE000 + s])
                            for a, s in spans)
            self.assertEqual(len(spans), POC_DISPATCHER_INSTRUCTIONS)
            self.assertEqual(len(blob), POC_DISPATCHER_LEN)
            self.assertEqual(blob, POC_DISPATCHER_BLOB)
            # Entry still the $E0BD target, below the $E800 overlay floor.
            labels = {s["name"]: int(s["val"], 0)
                      for s in dbg.get("sym", [])
                      if s.get("type") == "lab" and "val" in s}
            entry = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
            self.assertEqual(entry, labels["api_slot_3F"])
            self.assertLess(entry, 0xE800)
            _, ov_end = _overrides_extent(dbg)
            self.assertLessEqual(ov_end, 0xE800)
            # Body unchanged: 42 bytes (PoC precedent for the bound proof).
            body = b"".join(bytes(bank1[a - 0xC000:a - 0xC000 + s])
                            for a, s in _bank1_spans(b1dbg))
            self.assertEqual(len(body), POC_BODY_LEN)
            # Linked bytes decode to exactly the span lengths (da65).
            for address, size in spans:
                raw = bytes(bank0[address - 0xE000:address - 0xE000 + size])
                length, mnemonic, _op = decode(raw, address)
                self.assertNotEqual(mnemonic, ".byte")
                self.assertEqual(length, size)

    @requires_cc65
    def test_shared_body_shape_invariant_across_banks(self):
        # Parameterizing FAR_BANK must change only the `lda #imm` byte:
        # assemble a scratch BANK=2 instance and compare shape with the PoC.
        from build_rom import decode  # noqa: E402
        from environment import executable  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            # The pinned ca65 resolves .include against the includer's
            # directory and rejects absolute include paths (old-version
            # limitation), so stage a local copy of the shared body.
            (work / "far_call.inc").write_bytes(SHARED.read_bytes())
            (work / "inst.s").write_text(
                '.setcpu "huc6280"\n.segment "OVERRIDES"\n'
                '.export api_scratch\nFAR_BANK = 2\napi_scratch:\n'
                '.include "far_call.inc"\n',
                encoding="utf-8")
            (work / "mem.cfg").write_text(
                'MEMORY { ROM: start = $E000, size = $2000, file = %O; }\n'
                'SEGMENTS { OVERRIDES: load = ROM, type = ro, start = $E100; }\n',
                encoding="utf-8")
            ca65, ld65 = executable("ca65"), executable("ld65")
            subprocess.run([ca65, str(work / "inst.s"), "-o", str(work / "inst.o"),
                            "-g"], check=True, timeout=60, env={**os.environ})
            subprocess.run([ld65, "-C", str(work / "mem.cfg"), "-o", str(work / "out.bin"),
                            str(work / "inst.o")], check=True, timeout=60,
                           env={**os.environ})
            raw = (work / "out.bin").read_bytes()
            blob = bytes(raw[0x100 - 0x000:0x100 + POC_DISPATCHER_LEN])
            self.assertEqual(len(blob), POC_DISPATCHER_LEN)
            diffs = [i for i in range(len(blob)) if blob[i] != POC_DISPATCHER_BLOB[i]]
            # Index 8 is the `lda #FAR_BANK` immediate (A9 at 7, imm at 8).
            self.assertEqual(diffs, [8],
                             f"BANK=2 instance differs outside the bank immediate: {diffs}")
            self.assertEqual(blob[8], 0x02)
            # Scratch instance still decodes cleanly, instruction by instruction.
            address = 0xE100
            remaining = bytes(blob)
            while remaining:
                length, mnemonic, _op = decode(remaining, address)
                self.assertNotEqual(mnemonic, ".byte")
                address += length
                remaining = remaining[length:]
            self.assertEqual(address, 0xE100 + POC_DISPATCHER_LEN)


class TestLaneBStackBounds(unittest.TestCase):
    @requires_cc65
    def test_net_cost_and_body_depth_prove_each_bound(self):
        # Re-prove every STACK_BOUNDS row against linked bytes: the shared
        # body must cost a fixed net 6 bytes before its JSR, and the slot
        # body must push exactly body_entry_min bytes before its first TSX
        # (or max push depth if body has no TSX).
        from build_rom import parse_dbg, decode  # noqa: E402
        from build_multibank_experimental import (  # noqa: E402
            _dispatcher_spans_for, _body_spans_for)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            _build_multibank(out)
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            bank0 = (out / "bank0.bin").read_bytes()
            for slot, bounds in STACK_BOUNDS.items():
                with self.subTest(slot=hex(slot)):
                    disp = [(a, bytes(bank0[a - 0xE000:a - 0xE000 + s]))
                            for a, s in _dispatcher_spans_for(dbg, slot)]
                    # Find body bank dbg
                    # bank1 is the default for 3F; find by looking up all bank dbgs
                    body_spans = None
                    body_bytes = None
                    for b in range(1, 32):
                        bp = out / f"bank{b}.dbg"
                        bb = out / f"bank{b}.bin"
                        if not bp.exists():
                            continue
                        bdbg = parse_dbg(bp.read_text(encoding="utf-8"))
                        try:
                            bs = _body_spans_for(bdbg, slot)
                        except Exception:
                            continue
                        body_spans = bs
                        body_bytes = bb.read_bytes()
                        break
                    self.assertIsNotNone(body_spans, f"no body found for slot ${slot:02X}")
                    body = [(a, bytes(body_bytes[a - 0xC000:a - 0xC000 + s]))
                            for a, s in body_spans]
                    # Dispatcher net SP cost before the body JSR.
                    depth = 0
                    saw_jsr = False
                    for address, raw in disp:
                        length, mnemonic, _op = decode(raw, address)
                        if mnemonic == "jsr":
                            depth += 2
                            saw_jsr = True
                            break
                        if mnemonic in PUSHES:
                            depth += 1
                        elif mnemonic in POPS:
                            depth -= 1
                    self.assertTrue(saw_jsr)
                    self.assertEqual(depth, 6)
                    self.assertEqual(bounds["dispatcher_entry_min"] - depth,
                                     bounds["body_entry_min"])
                    # Body push depth before first TSX, or max push depth if no TSX.
                    bdepth = 0
                    saw_tsx = False
                    max_depth = 0
                    cur = 0
                    for address, raw in body:
                        length, mnemonic, _op = decode(raw, address)
                        if mnemonic in PUSHES:
                            cur += 1
                            max_depth = max(max_depth, cur)
                        elif mnemonic in POPS:
                            cur -= 1
                        if mnemonic == "tsx" and not saw_tsx:
                            saw_tsx = True
                            bdepth = cur
                    # The no-wrap requirement is max_depth <= body_entry_min.
                    # Earlier rows had equality; $4F keeps a 2-byte
                    # conservative margin (Owner ruling 3.A: conservative
                    # floor $10 while the measured no-wrap floor is $0E), so
                    # a positive margin is allowed but must stay explicit.
                    if saw_tsx:
                        self.assertLessEqual(bdepth, bounds["body_entry_min"])
                    self.assertLessEqual(max_depth, bounds["body_entry_min"])
                    self.assertLessEqual(bounds["body_entry_min"] - max_depth, 2)


class TestLaneBCallerSpContract(unittest.TestCase):
    """$42's public caller-SP floor and the retired direct-body range.

    The caller pushes the two divisor bytes and the 2-byte JSR return address
    before the dispatcher entry, so caller SP = dispatcher entry + 4. Before
    the bank4 migration $42 was called directly (no dispatcher), so its floor
    was body_entry_min + 4 = $0B. With the dispatcher the floor is
    dispatcher_entry_min + 4 = $11; caller SP $0B..$10 is OUT OF CONTRACT and
    is NOT backward compatible (the frame wraps above the caller's SP).
    """

    SLOT = 0x42
    CALLER_FRAME = 4          # 2 divisor bytes + 2-byte JSR return address
    LEGACY_DIRECT_CALLER_SP = 0x0B

    def _deepest_frame(self):
        row = STACK_BOUNDS[self.SLOT]
        return self.CALLER_FRAME + (row["dispatcher_entry_min"]
                                    - row["body_entry_min"]) + row["body_entry_min"]

    def test_floor_is_dispatcher_entry_plus_caller_frame(self):
        row = STACK_BOUNDS[self.SLOT]
        self.assertEqual(row["dispatcher_entry_min"] - row["body_entry_min"], 6)
        self.assertEqual(row["dispatcher_entry_min"] + self.CALLER_FRAME, 0x11)
        # The old floor was the direct body's, not the dispatcher's.
        self.assertEqual(self.LEGACY_DIRECT_CALLER_SP,
                         row["body_entry_min"] + self.CALLER_FRAME)

    def test_legacy_caller_range_wraps_above_caller_sp(self):
        # Pure SP model: no ROM is executed. 17 bytes are written below the
        # pre-divisor caller SP (4 caller frame + 6 dispatcher net + 7 body).
        deepest = self._deepest_frame()
        self.assertEqual(deepest, 17)
        for sp in range(0x0B, 0x11):
            with self.subTest(caller_sp=hex(sp)):
                end = (sp - deepest) & 0xFF
                self.assertGreaterEqual(end, sp, "model must wrap for this SP")
                self.assertGreater(deepest - sp, 0,
                                   "at least one byte is written above caller SP")
        # The new boundary is exact: nothing wraps and nothing is written above.
        self.assertEqual((0x11 - deepest) & 0xFF, 0x00)
        self.assertEqual(max(0, deepest - 0x11), 0)

    def test_real_core_probes_use_the_new_floor(self):
        floor = STACK_BOUNDS[self.SLOT]["dispatcher_entry_min"] + self.CALLER_FRAME
        for relative in ("tests/integration/geargrafx_dev_div16s.py",
                         "tests/integration/geargrafx_multibank_42.py"):
            with self.subTest(file=relative):
                text = (ROOT / relative).read_text(encoding="utf-8")
                match = re.search(r"^(?:BOUNDARY_SP|MIN_CALLER_SP) = 0x([0-9A-Fa-f]+)\b",
                                  text, re.M)
                self.assertIsNotNone(match, f"{relative}: boundary SP constant not found")
                self.assertEqual(int(match.group(1), 16), floor, relative)


class TestLaneBBodyArgumentFrame(unittest.TestCase):
    """$42 body takes the divisor from the PUBLIC caller frame, not the saves.

    The bank4 body is a copy of the stack-only MA_DIV16S routine; its frame sits
    below the dispatcher's saved MPR6/X/A/P/return address. Reading or writing
    $210A/$210B (the old literal offsets) corrupts the MPR6 restore and the
    FAR_RESULT_P merge, so the verifier derives the argument slots from the
    linked frames and refuses the pre-fix body.
    """

    @requires_cc65
    def test_pre_fix_argument_slots_are_refused(self):
        from build_multibank_experimental import run_profile
        source = (ROOT / "src/bank4/slot_42_bank4.s").read_text(encoding="utf-8")
        red = (source.replace("DIV_HI = $2110", "DIV_HI = $210A")
                     .replace("DIV_LO = $2111", "DIV_LO = $210B"))
        self.assertNotEqual(red, source, "body argument equates moved")
        with tempfile.TemporaryDirectory() as td:
            # GREEN: the current body passes the frame verifier.
            run_profile(Path(td) / "green")
            # RED: the pre-fix slots land on the dispatcher's saved MPR6/X.
            with self.assertRaisesRegex(ValueError, "touches the dispatcher mpr6 save"):
                run_profile(Path(td) / "red",
                            variant_sources={"slots": {0x42: {"body": red}}})

    @requires_cc65
    def test_x_write_after_tsx_is_refused(self):
        # The derived slots assume X is the first TSX value for the rest of
        # the body; an INX after TSX would silently rebase every access.
        from build_multibank_experimental import run_profile
        source = (ROOT / "src/bank4/slot_42_bank4.s").read_text(encoding="utf-8")
        lines = source.splitlines(keepends=True)
        finish = next(i for i, line in enumerate(lines) if line.startswith("@finish:"))
        red = "".join(lines[:finish] + ["    inx\n"] + lines[finish:])
        self.assertNotEqual(red, source, "body @finish not found")
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError, "changes X after the first TSX"):
                run_profile(Path(td) / "red",
                            variant_sources={"slots": {0x42: {"body": red}}})


class TestLaneBDispatcherSafety(unittest.TestCase):
    @requires_cc65
    def test_dispatcher_instruction_allowlist(self):
        # The shared body may only use ferry/stack/switch/return
        # instructions: no WRAM stores (sta/stx/sty), no MPR7 switch, no
        # block-transfer, no interrupt control besides the SEI/PLP window.
        from build_rom import parse_dbg, decode  # noqa: E402
        from build_multibank_experimental import (  # noqa: E402
            _dispatcher_spans_for, _verify_dispatcher_allowlist)
        allowed_base = {"php", "sei", "pha", "phx", "tma", "lda", "tam",
                        "tsx", "tax", "pla", "jsr", "plx", "txa", "inx",
                        "txs", "dex", "plp", "rts"}
        # R2-01: slot 34 result-carry merge needs in-place P0 bit0 update on stack page.
        allowed_carry = allowed_base | {"bcc", "bra", "ora", "and", "sta"}
        # FAR_RESULT_P ($42) merges the body result flags into saved caller P
        # branchlessly: stack-page eor/and/sta, no control flow.
        allowed_result_p = allowed_base | {"eor", "and", "sta"}
        # #1233: the $41/$44/$4F entry SP guard adds a bounded forward-only
        # probe (CPX/BCC/BCS) and a SEC reject signal; its stub PLP restores
        # the caller P after the MPR6 restore.
        allowed_sp_guard = allowed_base | {"bcc", "bcs", "cpx", "sec"}
        allowed_by_slot = {0x34: allowed_carry, 0x42: allowed_result_p,
                           0x43: allowed_result_p | allowed_sp_guard,
                           0x41: allowed_sp_guard, 0x44: allowed_sp_guard,
                           0x4F: allowed_sp_guard}
        forbidden_base = {"sta", "stx", "sty", "cli", "brk", "rti",
                          "tia", "tdd", "tii", "tin", "tai"}
        forbidden_carry = {"stx", "sty", "cli", "brk", "rti",
                           "tia", "tdd", "tii", "tin", "tai"}
        forbidden_by_slot = {0x34: forbidden_carry, 0x42: forbidden_carry,
                             0x43: forbidden_carry}
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            _build_multibank(out)
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            bank0 = (out / "bank0.bin").read_bytes()
            for slot in sorted(STACK_BOUNDS.keys()):
                with self.subTest(slot=hex(slot)):
                    allowed = allowed_by_slot.get(slot, allowed_base)
                    forbidden = forbidden_by_slot.get(slot, forbidden_base)
                    counts = {}
                    insns = []
                    for address, size in _dispatcher_spans_for(dbg, slot):
                        raw = bytes(bank0[address - 0xE000:address - 0xE000 + size])
                        length, mnemonic, operand = decode(raw, address)
                        self.assertNotIn(mnemonic, forbidden, f"${address:04X}")
                        self.assertIn(mnemonic, allowed, f"${address:04X}")
                        if mnemonic in ("tma", "tam"):
                            self.assertEqual(operand, "#$40", f"${address:04X}")
                        if mnemonic == "sta":
                            # R3-02: carry-merge STA must target exact saved-P stack operand.
                            self.assertEqual(operand.lower(), "$2100,x",
                                             f"${address:04X} sta must be exact saved-P operand: {operand}")
                        counts[mnemonic] = counts.get(mnemonic, 0) + 1
                        insns.append((address, size, raw, mnemonic, operand))
                    self.assertEqual(counts.get("jsr"), 1)
                    self.assertEqual(counts.get("tma"), 1)
                    self.assertEqual(counts.get("tam"), 2)
                    self.assertEqual(counts.get("sei"), 1)
                    # Guarded slots have the entry PLP plus the stub PLP.
                    self.assertEqual(counts.get("plp"),
                                     2 if slot in (0x41, 0x43, 0x44, 0x4F) else 1)
                    # #1173: the real dispatcher must pass the production
                    # stack-page operand bound ($2102/$2103,X after the switch).
                    tams = [insn[0] for insn in insns if insn[3] == "tam"]
                    _verify_dispatcher_allowlist(
                        slot, insns, min(tams), max(tams),
                        entry_min=STACK_BOUNDS[slot]["dispatcher_entry_min"])
                    # #1173 dependency: the no-wrap premise is tightest at
                    # the deepest TSX and at the deepest nonzero-base read
                    # ($2102,X at depth 5), not at the first TSX. JSR is
                    # net-zero: the body `rts` pops the return address
                    # before the dispatcher continuation.
                    depth = 0
                    max_tsx_depth = 0
                    max_nonzero_depth = 0
                    for insn in insns:
                        if insn[3] in PUSHES:
                            depth += 1
                        elif insn[3] in POPS:
                            depth -= 1
                        if insn[3] == "tsx":
                            max_tsx_depth = max(max_tsx_depth, depth)
                        if (insn[3] == "lda"
                                and insn[4].strip().lower() != "$2100,x"):
                            max_nonzero_depth = max(max_nonzero_depth, depth)
                    self.assertGreaterEqual(
                        STACK_BOUNDS[slot]["dispatcher_entry_min"],
                        max(max_tsx_depth, max_nonzero_depth),
                        "stack bound below the deepest TSX/nonzero-base read: "
                        "the stack-page proof assumes S does not wrap")

    def test_no_fixed_ram_writes_in_source(self):
        # Static backstop for the allowlist: no absolute-indexed stores and
        # no MPR7 switch mnemonics anywhere in the shared body or instance.
        for path in [SHARED] + [p for p, _ in _instances().values()]:
            with self.subTest(file=path.name):
                raw = _code(path.read_text(encoding="utf-8"))
                code = raw.replace("$", "")
                # sta to stack page ($21xx,X) is allowed only in FAR_RESULT_CARRY merge.
                for line in code.splitlines():
                    s = line.strip().lower()
                    if s.startswith("sta "):
                        self.assertTrue(s.startswith("sta 21"),
                                        f"non-stack-page sta in {path.name}: {line}")
                for token in ("stx ", "sty ", "tam7", "tma7",
                              "20FE", "20ff", "20FF"):
                    self.assertNotIn(token, code)


class TestLaneBDispatcherAllowlist(unittest.TestCase):
    """#1081/#1083: positive dispatcher allowlist and restore epilogue."""

    SWITCH = 0xE110

    def _insn(self, address, mnemonic, operand=""):
        return (address, 1, b"", mnemonic, operand)

    def _approved(self, slot):
        seq = [
            ("php", ""), ("sei", ""), ("pha", ""), ("phx", ""),
            ("tma", "#$40"), ("pha", ""), ("lda", "#$01"),
            ("tam", "#$40"),  # switch
            ("tsx", ""), ("lda", "$2103,x"), ("pha", ""),
            ("lda", "$2102,x"), ("tax", ""), ("pla", ""),
            ("jsr", "$C000"), ("pha", ""), ("phx", ""), ("tsx", ""),
            ("inx", ""), ("inx", ""), ("inx", ""),
            ("lda", "$2100,x"),
            ("tam", "#$40"),  # restore
            ("plx", ""), ("pla", ""), ("pha", ""), ("txa", ""),
            ("pha", ""), ("tsx", ""), ("inx", ""), ("inx", ""),
            ("inx", ""), ("inx", ""), ("inx", ""), ("txs", ""),
            ("dex", ""), ("dex", ""), ("dex", ""), ("dex", ""),
            ("lda", "$2100,x"), ("pha", ""), ("inx", ""),
            ("lda", "$2100,x"), ("plx", ""), ("plp", ""), ("rts", ""),
        ]
        if slot == 0x34:
            seq[18:18] = [
                ("inx", ""), ("inx", ""), ("inx", ""),
                ("bcc", "$E120"), ("lda", "$2100,x"), ("ora", "#$01"),
                ("bra", "$E126"), ("lda", "$2100,x"), ("and", "#$FE"),
                ("sta", "$2100,x"), ("dex", ""), ("dex", ""), ("dex", ""),
            ]
        return [self._insn(self.SWITCH - 10 + i, m, o)
                for i, (m, o) in enumerate(seq)]

    def _check(self, slot, insns):
        from build_multibank_experimental import (
            _verify_dispatcher_allowlist, _verify_dispatcher_restore_epilogue)
        tams = [insn[0] for insn in insns if insn[3] == "tam"]
        switch, restore = min(tams), max(tams)
        entry_min = STACK_BOUNDS[slot]["dispatcher_entry_min"]
        _verify_dispatcher_allowlist(slot, insns, switch, restore,
                                    entry_min=entry_min)
        _verify_dispatcher_restore_epilogue(slot, insns, restore)

    def _mutate(self, slot, old, new):
        insns = self._approved(slot)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == old)
        insns[index] = self._insn(insns[index][0], new[0], new[1])
        return insns

    def test_approved_shapes_pass(self):
        for slot in (0x3F, 0x34, 0x45):
            with self.subTest(slot=hex(slot)):
                self._check(slot, self._approved(slot))

    def test_reject_cli_in_middle(self):
        insns = self._approved(0x3F)
        insns.insert(10, self._insn(0xE108, "cli"))
        with self.assertRaisesRegex(ValueError, "CLI not in dispatcher"):
            self._check(0x3F, insns)

    def test_reject_sei_after_switch(self):
        insns = self._approved(0x3F)
        insns.insert(12, self._insn(0xE112, "sei"))
        with self.assertRaisesRegex(ValueError, "SEI after MPR switch"):
            self._check(0x3F, insns)

    def test_reject_plp_before_restore(self):
        insns = self._approved(0x3F)
        insns.insert(10, self._insn(0xE108, "plp"))
        with self.assertRaisesRegex(ValueError, "PLP before MPR6 restore"):
            self._check(0x3F, insns)

    def test_reject_rmw_ops(self):
        for mnemonic in ("inc", "dec", "asl", "lsr", "rol", "ror", "smb", "rmb"):
            with self.subTest(mnemonic=mnemonic):
                insns = self._approved(0x3F)
                insns.insert(10, self._insn(0xE108, mnemonic, "$2100"))
                with self.assertRaisesRegex(ValueError, "not in dispatcher instruction allowlist"):
                    self._check(0x3F, insns)

    def test_reject_unexpected_tma_operand(self):
        insns = self._mutate(0x3F, ("tma", "#$40"), ("tma", "#$20"))
        with self.assertRaisesRegex(ValueError, "must target MPR6"):
            self._check(0x3F, insns)

    def test_reject_lda_immediate_not_before_tam(self):
        insns = self._approved(0x3F)
        insns.insert(5, self._insn(0xE105, "lda", "#$FF"))
        with self.assertRaisesRegex(ValueError, "only allowed for the MPR switch"):
            self._check(0x3F, insns)

    def test_reject_lda_non_stack_operand(self):
        insns = self._approved(0x3F)
        insns.insert(10, self._insn(0xE108, "lda", "$2200,x"))
        with self.assertRaisesRegex(ValueError, "not an approved stack-page operand"):
            self._check(0x3F, insns)

    def test_reject_lda_beyond_proven_stack_bound_after_switch(self):
        # #1173: the first post-switch reads happen right after TSX (X = S)
        # with four bytes pushed, so X <= $FB; $21FF + $FB = $22FA leaves the
        # stack page. Only $2100 is provably in-page for arbitrary X.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns.insert(index + 1, self._insn(0xE111, "lda", "$21ff,x"))
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_lda_nonzero_base_after_x_rewrite(self):
        # #1173: after TAX, X is no longer S, so a nonzero base has no proven
        # in-page bound even though X is an 8-bit value.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tax", ""))
        insns.insert(index + 1, self._insn(0xE112, "lda", "$2103,x"))
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_lda_after_push_after_tsx(self):
        # #1173 F1: a push lowers S but leaves X unchanged, so X = S + 1.
        # Ignoring that offset underestimates X by one and accepts $2105,X.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111, "pha"),
            self._insn(0xE112, "lda", "$2105,x")]
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_pop_after_tsx_tracks_offset(self):
        # #1173: a pop raises S but leaves X unchanged, so X = S - 1 and the
        # bound stays $FB instead of growing with the shallower S.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111, "pla"),
            self._insn(0xE112, "lda", "$2104,x")]
        self._check(0x3F, insns)

    def test_entry_min_mapping_matches_stack_bounds(self):
        # The production verifier mirrors the trusted per-slot bound from
        # STACK_BOUNDS; drift would silently change what is proven.
        from build_multibank_experimental import _DISPATCHER_ENTRY_MIN
        self.assertEqual(
            _DISPATCHER_ENTRY_MIN,
            {slot: row["dispatcher_entry_min"] for slot, row in STACK_BOUNDS.items()})

    def test_unknown_slot_uses_documented_generic_premise(self):
        # #1173 F1: slots without a caller-contract row fall back to the
        # documented no-wrap premise (entry S >= 6), never to a bound inferred
        # from the candidate instruction stream.
        from build_multibank_experimental import (
            _DISPATCHER_ENTRY_MIN, _DISPATCHER_ENTRY_MIN_DEFAULT,
            _verify_dispatcher_allowlist)
        self.assertEqual(_DISPATCHER_ENTRY_MIN_DEFAULT, 0x06)
        self.assertTrue(all(v >= _DISPATCHER_ENTRY_MIN_DEFAULT
                            for v in _DISPATCHER_ENTRY_MIN.values()))
        insns = self._approved(0x3F)
        # Seven pushes at the default premise wrap S for entry S=$06, so
        # X=$FF and $2103,X reads $2202 outside the stack page. The verifier
        # must keep the fixed premise instead of raising it to the observed
        # depth (7), which would cap X at $F8 and accept the read.
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index:index] = [self._insn(0xE100 - i, "pha") for i in range(7)]
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns.insert(index + 1, self._insn(0xE118, "lda", "$2103,x"))
        tams = [insn[0] for insn in insns if insn[3] == "tam"]
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            _verify_dispatcher_allowlist(
                0x3F, insns, min(tams), max(tams),
                entry_min=_DISPATCHER_ENTRY_MIN_DEFAULT)

    def test_reject_lda_after_deep_push_wrap_at_contract_bound(self):
        # #1173 F1 counterexample: with the contractual minimum ($0B for $3F)
        # twelve pushes make S wrap to $FF for entry S=$0B, so X=$FF and
        # $2103,X reads $2202 outside the stack page. Raising entry_min from
        # the observed depth (12) would cap X at $F3 and wrongly accept it.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index:index] = [self._insn(0xE100 - i, "pha") for i in range(12)]
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns.insert(index + 1, self._insn(0xE118, "lda", "$2103,x"))
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_lda_after_dex_wrap(self):
        # #1173 F1: six DEX after TSX make the offset negative; 8-bit X then
        # wraps to a high value, so the clamped bound must not accept $2102,X.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111 + i, "dex") for i in range(6)]
        insns.insert(index + 7, self._insn(0xE118, "lda", "$2102,x"))
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            from build_multibank_experimental import _verify_dispatcher_allowlist
            tams = [insn[0] for insn in insns if insn[3] == "tam"]
            _verify_dispatcher_allowlist(0x3F, insns, min(tams), max(tams),
                                        entry_min=4)

    def test_reject_lda_after_txs_from_unknown_x(self):
        # #1173 F2: TXS from unknown X makes S unknown; a later TSX must not
        # reassert X = S from the stale depth/s_off.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111, "txa"),
            self._insn(0xE112, "txs"),
            self._insn(0xE113, "pha"),
            self._insn(0xE114, "tsx"),
            self._insn(0xE115, "lda", "$2101,x")]
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_lda_after_jsr_clobbers_x(self):
        # #1173: the body may clobber X across JSR, so the pre-JSR X = S
        # provenance must not survive.
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111, "jsr", "$C000"),
            self._insn(0xE114, "lda", "$2103,x")]
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_nonzero_base_after_jsr_return_tsx(self):
        # Q1: the body `rts` pops the JSR return address before the dispatcher
        # resumes, so the depth at the following TSX must not still include the
        # JSR frame. Counting it makes X = S + k two too small and accepts
        # `$2103,X`: at entry S = $FF the true X is $FD, so the read is $2200,
        # outside the $2100-$21FF stack page.
        insns = self._approved(0x3F)
        tsx = [i for i, insn in enumerate(insns)
               if (insn[3], insn[4]) == ("tsx", "")][1]  # after the body JSR
        insns[tsx + 1:tsx + 1] = [self._insn(0xE114 + i, "inx") for i in range(4)]
        insns.insert(tsx + 5, self._insn(0xE118, "lda", "$2103,x"))
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x3F, insns)

    def test_reject_backward_branch_loop(self):
        # Q2: a backward branch re-enters code that was already checked with
        # the first-pass state. The reset after the branch only protects the
        # fall-through, so a second iteration reaches the earlier read with a
        # state the verifier never checked: nine extra pushes leave X = S at
        # the TSX wrapped, and `$2103,X` leaves the stack page (entry S = $0A
        # gives $2201 on iteration two).
        from build_multibank_experimental import _verify_dispatcher_allowlist
        shape = [("php", ""), ("pha", ""), ("phx", ""), ("tsx", ""),
                 ("lda", "$2103,x")] + [("pha", "")] * 9 + [
                 ("bra", "$E103"), ("rts", "")]
        insns = [self._insn(0xE100 + i, m, o) for i, (m, o) in enumerate(shape)]
        with self.assertRaisesRegex(ValueError, "no loop proof"):
            _verify_dispatcher_allowlist(0x34, insns, 0, 0, entry_min=6)

    def test_reject_lda_after_branch_merge(self):
        # #1173: the taken path may skip a push, so the merged S/X state is
        # unknown and a nonzero-base read is refused.
        insns = self._approved(0x34)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("tsx", ""))
        insns[index + 1:index + 1] = [
            self._insn(0xE111, "bcc", "$E113"),
            self._insn(0xE112, "pha"),
            self._insn(0xE113, "lda", "$2105,x")]
        with self.assertRaisesRegex(ValueError, "can leave the stack page"):
            self._check(0x34, insns)

    def test_reject_restore_load_wrong_slot(self):
        # #1083: the MPR6 restore TAM must follow the MPR6 load, not another
        # slot. The allowlist now rejects a nonzero base earlier, so exercise
        # the epilogue verifier directly with a wrong-slot predecessor.
        from build_multibank_experimental import _verify_dispatcher_restore_epilogue
        insns = self._approved(0x3F)
        restore = max(insn[0] for insn in insns if insn[3] == "tam")
        index = next(i for i, insn in enumerate(insns) if insn[0] == restore)
        insns[index - 1] = self._insn(insns[index - 1][0], "lda", "$2103,x")
        with self.assertRaisesRegex(ValueError, "restore TAM #\\$40 must be immediately preceded"):
            _verify_dispatcher_restore_epilogue(0x3F, insns, restore)

    def test_reject_restore_load_missing(self):
        insns = self._approved(0x3F)
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("lda", "$2100,x"))
        del insns[index]
        with self.assertRaisesRegex(ValueError, "restore TAM #\\$40 must be immediately preceded"):
            self._check(0x3F, insns)


class TestLaneBResultP(unittest.TestCase):
    """$42 FAR_RESULT_P: deliver body C/V/N/Z, keep caller I.

    The body P at RTS is (caller T/D) | I=1 | result C/V/N/Z: the body's own
    PLP restores the P it saved at body entry, which was taken under the
    dispatcher SEI window. The merge therefore has to keep bit 2 from the
    caller P and take every other bit from the body P.
    """

    MERGE = [("dex", ""), ("lda", "$2100,x"), ("inx", ""), ("inx", ""),
             ("inx", ""), ("inx", ""), ("eor", "$2100,x"), ("and", "#$fb"),
             ("eor", "$2100,x"), ("sta", "$2100,x")]

    def _merge(self, caller_p, body_p):
        """Instruction-level model of the linked merge sequence."""
        a = body_p          # lda $2100,x (body P)
        a ^= caller_p       # eor $2100,x
        a &= 0xFB           # and #$FB
        a ^= caller_p       # eor $2100,x
        return a & 0xFF     # sta $2100,x

    def test_merge_exhaustive_bit_contract(self):
        for caller in range(256):
            for body in range(256):
                merged = self._merge(caller, body)
                self.assertEqual(merged & 0x04, caller & 0x04,
                                 "I must come from the caller")
                self.assertEqual(merged & 0xFB, body & 0xFB,
                                 "every other flag must come from the body")

    def test_merge_delivers_div16s_flags(self):
        # body P = caller T/D + I=1 + result C/V/N/Z (bits 0,6,7,1).
        for caller in range(256):
            for flags in range(16):
                c = flags & 1
                z = (flags >> 1) & 1
                n = (flags >> 2) & 1
                v = (flags >> 3) & 1
                body = ((caller & 0x28) | 0x04 | c | (z << 1)
                        | (v << 6) | (n << 7))
                merged = self._merge(caller, body)
                self.assertEqual(merged & 0x04, caller & 0x04)
                self.assertEqual(merged & 0xC3,
                                 c | (z << 1) | (v << 6) | (n << 7))
                self.assertEqual(merged & 0x28, caller & 0x28)

    def _insn(self, address, mnemonic, operand=""):
        return (address, 1, b"", mnemonic, operand)

    def _sequence(self):
        # Minimal frame around the JSR/restore that the $42 checker derives
        # its slots from: entry saves (caller P, A, X, MPR6), the body call
        # with its body-P save, the MPR6 restore, the merge and the return.
        seq = [("php", ""), ("sei", ""), ("pha", ""), ("phx", ""),
               ("tma", "#$40"), ("pha", ""), ("tsx", ""),
               ("lda", "$2103,x"), ("pha", ""), ("lda", "$2102,x"),
               ("tax", ""), ("pla", ""), ("jsr", "$C000"),
               ("php", ""), ("pha", ""), ("phx", ""), ("tsx", ""),
               ("inx", ""), ("inx", ""), ("inx", ""), ("inx", ""),
               ("lda", "$2100,x"), ("tam", "#$40")]
        seq += self.MERGE
        seq += [("plx", ""), ("pla", ""), ("plp", ""), ("rts", "")]
        return [self._insn(0xE700 + i, m, o) for i, (m, o) in enumerate(seq)]

    def _check(self, insns):
        from build_multibank_experimental import _verify_slot42_result_p
        tams = [insn[0] for insn in insns if insn[3] == "tam"]
        jsr = next(insn[0] for insn in insns if insn[3] == "jsr")
        _verify_slot42_result_p(insns, jsr, max(tams))

    def test_approved_shape_passes(self):
        self._check(self._sequence())

    def test_reject_missing_body_p_save(self):
        insns = self._sequence()
        jsr = next(i for i, insn in enumerate(insns) if insn[3] == "jsr")
        del insns[jsr + 1]
        with self.assertRaisesRegex(ValueError, "immediately followed by PHP"):
            self._check(insns)

    def test_frame_derivation_matches_documented_frame(self):
        # The merge slots come from the simulated frame, not a literal list:
        # caller P is three above the MPR6 slot, body P one below it.
        from build_multibank_experimental import _slot42_frame_slots
        insns = self._sequence()
        tams = [insn[0] for insn in insns if insn[3] == "tam"]
        slots, _merge = _slot42_frame_slots(insns, max(tams))
        self.assertEqual(slots["caller_p"] - slots["mpr6"], 3)
        self.assertEqual(slots["body_p"] - slots["mpr6"], -1)

    def test_reject_off_by_one_inx_in_merge(self):
        # F1 regression: one INX short lands on the Ain slot, so the merged
        # P is written over Ain and the caller P is never updated (MA_DIV16S
        # then returns the caller's own flags, e.g. no C on divide-by-zero).
        insns = self._sequence()
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("eor", "$2100,x"))
        self.assertEqual(insns[index - 1][3], "inx")
        del insns[index - 1]
        with self.assertRaisesRegex(ValueError, "caller-P slot"):
            self._check(insns)

    def test_reject_extra_inx_in_merge(self):
        insns = self._sequence()
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("eor", "$2100,x"))
        insns.insert(index, self._insn(insns[index - 1][0], "inx"))
        with self.assertRaisesRegex(ValueError, "caller-P slot"):
            self._check(insns)

    def test_reject_wrong_mask(self):
        insns = self._sequence()
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("and", "#$fb"))
        insns[index] = self._insn(insns[index][0], "and", "#$04")
        with self.assertRaisesRegex(ValueError, "FAR_RESULT_P merge must AND"):
            self._check(insns)

    def test_reject_merge_store_to_other_slot(self):
        insns = self._sequence()
        index = next(i for i, insn in enumerate(insns)
                     if (insn[3], insn[4]) == ("sta", "$2100,x"))
        insns[index] = self._insn(insns[index][0], "sta", "$2103,x")
        with self.assertRaisesRegex(ValueError, "must target the stack page"):
            self._check(insns)

class TestSlot34CarryDiamondRequired(unittest.TestCase):
    """#1186: slot $34's FAR_RESULT_CARRY contract IS the carry-merge diamond.

    A $34 dispatcher without the BCC/BRA diamond used to pass because the
    diamond verifier only ran when branches existed, while the $34 restore
    epilogue check is skipped on the assumption that the diamond pins it.
    """

    def _check(self, slot, branch_edges):
        from build_multibank_experimental import _verify_dispatcher_branches
        _verify_dispatcher_branches(slot, [], branch_edges, [], None)

    def test_slot34_without_diamond_rejected(self):
        with self.assertRaisesRegex(ValueError, "carry-merge diamond required"):
            self._check(0x34, [])

    def test_slot34_with_diamond_reaches_diamond_verifier(self):
        # The empty instruction list cannot satisfy the exact diamond shape:
        # the requirement must route $34 into _verify_slot34_carry_diamond.
        with self.assertRaisesRegex(ValueError, "carry-merge branch address not in decoded spans"):
            self._check(0x34, [(0xE100, 0xE110), (0xE106, 0xE116)])

    def test_straight_line_slots_still_have_no_branches(self):
        self._check(0x3F, [])
        self._check(0x45, [])

    def test_non_34_branch_still_rejected(self):
        with self.assertRaisesRegex(ValueError, "only slot \\$34"):
            self._check(0x3F, [(0xE100, 0xE110)])


if __name__ == "__main__":
    unittest.main()
