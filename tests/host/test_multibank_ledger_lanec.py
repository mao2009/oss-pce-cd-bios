"""Lane C: multi-slot bank-map ledger + generalized structural verifier (Refs #1020).

Host-only. Pins the fail-closed ledger rules in spec/multibank_map.json and
the map-driven generalization of tools/build_multibank_experimental.py:
slot-physical bank, API table-dispatcher, dispatcher-body, and
logical-physical consistency; rejection of undeclared banks/slots,
out-of-range/oversize records, bad cross-bank calls, and undeclared
shared-routine refs; coverage of all 32 ROM banks.

Every negative case below is a RED test: it must raise ValueError both
before and after any future verifier change. The single positive
(baseline acceptance) guards against over-tightening. Explicit
ValueError checks only, so the gates survive `python -O`.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import cc65_skip_reason, requires_cc65  # noqa: E402


def _ledger_path():
    return ROOT / "spec" / "multibank_map.json"


def _write_map(mutations):
    import copy
    m = copy.deepcopy(json.loads(_ledger_path().read_text(encoding="utf-8")))
    mutations(m)
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                      encoding="utf-8")
    json.dump(m, tmp)
    tmp.close()
    return Path(tmp.name)


class TestLedgerImportHygiene(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import importlib
        import tests.host.test_multibank_ledger_lanec as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)


class TestMapLedger(unittest.TestCase):
    """Pure-ledger RED tests (no cc65 needed)."""

    def test_valid_map_loads(self):
        from build_multibank_experimental import load_multibank_map
        ledger = load_multibank_map()
        self.assertEqual(ledger["slots"][0x3F]["bank"], 1)
        self.assertEqual(ledger["slots"][0x3F]["entry"], 0xE0BD)
        self.assertEqual(ledger["slots"][0x3F]["body_start"], 0xC000)
        self.assertEqual(ledger["banks"][0]["mpr"], 7)
        self.assertEqual(ledger["banks"][1]["mpr"], 6)
        self.assertEqual(ledger["shared_bank0"], [])

    def test_missing_map_rejected(self):
        from build_multibank_experimental import load_multibank_map
        with self.assertRaises(ValueError):
            load_multibank_map(Path(tempfile.gettempdir()) / "lanec-no-such-map.json")

    def test_bad_bank_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # Slot bank 9 is not a declared physical bank.
        p = _write_map(lambda m: m["slots"].__setitem__(
            "41", {"bank": 9, "dispatcher": "bank0", "body": "bank9",
                   "entry": "0xE0C3", "body_start": "0xC000"}))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_undeclared_body_bank_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # Body bank must equal the slot bank; bank0 here mismatches bank 1.
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("body", "bank0"))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_wrong_entry_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # Slot $3F lives at $E000 + 3*$3F = $E0BD, not $E0BE.
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("entry", "0xE0BE"))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_mismatched_body_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # Body start outside the declared bank window is a mismatched body.
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("body_start", "0xE000"))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_out_of_range_slot_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # $FF is beyond the last API slot ($50).
        p = _write_map(lambda m: m["slots"].__setitem__(
            "FF", {"bank": 1, "dispatcher": "bank0", "body": "bank1",
                   "entry": "0xE2FD", "body_start": "0xC000"}))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_oversize_window_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # A 12 KiB window is oversize: every bank window must be BANK_BYTES.
        p = _write_map(lambda m: m["banks"]["1"].__setitem__("window", "0xB000-0xDFFF"))
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_bad_shared_ref_rejected(self):
        from build_multibank_experimental import load_multibank_map
        # A bank0 shared routine pointing into the bank1 window is out of range.
        def _mut(m):
            m["shared_routines"] = {"bank0": ["0xC000"]}
        p = _write_map(_mut)
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_dispatcher_outside_bank0_rejected(self):
        from build_multibank_experimental import load_multibank_map
        def _mut(m):
            m["slots"]["3F"]["dispatcher"] = "bank1"
        p = _write_map(_mut)
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_mpr_change_rejected(self):
        # W4-03: bank1 MPR 6 -> 5 while the window stays $C000-$DFFF. The old
        # range check (0-7) accepted this and no later gate used the field.
        from build_multibank_experimental import load_multibank_map
        p = _write_map(lambda m: m["banks"]["1"].__setitem__("mpr", 5))
        try:
            with self.assertRaises(ValueError) as ctx:
                load_multibank_map(p)
            self.assertIn("MPR/window mismatch", str(ctx.exception))
        finally:
            p.unlink(missing_ok=True)

    def test_window_mpr_mismatch_rejected(self):
        # W4-03: window moved to $A000-$BFFF while MPR stays 6. Window and MPR
        # must agree (MPRn <-> n*$2000), not merely be in range.
        from build_multibank_experimental import load_multibank_map
        def _mut(m):
            m["banks"]["1"]["window"] = "0xA000-0xBFFF"
        p = _write_map(_mut)
        try:
            with self.assertRaises(ValueError) as ctx:
                load_multibank_map(p)
            self.assertIn("MPR/window mismatch", str(ctx.exception))
        finally:
            p.unlink(missing_ok=True)


class TestVerifierRed(unittest.TestCase):
    """Linked-image RED tests (cc65-gated; single shared build)."""

    _tmp = None
    _out = None

    @classmethod
    def setUpClass(cls):
        if cc65_skip_reason() is not None:
            return
        from build_multibank_experimental import run_profile
        cls._tmp = tempfile.mkdtemp(prefix="lanec-mb-")
        cls._out = Path(cls._tmp) / "mb"
        run_profile(cls._out, "debug")

    @classmethod
    def tearDownClass(cls):
        if cls._tmp is not None:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            cls._tmp = None
            cls._out = None

    def tearDown(self):
        for tmp in getattr(self, "_variant_dirs", []):
            shutil.rmtree(tmp, ignore_errors=True)
        self._variant_dirs = []

    def _shared(self):
        from build_multibank_experimental import (load_multibank_map,
                                                  parse_bank0_labels,
                                                  resolve_shared_routines)
        ledger = load_multibank_map(ROOT / "spec" / "multibank_map.json")
        labels = parse_bank0_labels((self._out / "dev.lbl").read_text())
        return resolve_shared_routines(ledger["shared_names"], labels, (0xE000, 0x10000))

    def _parts(self):
        from build_rom import parse_dbg
        out = self._out
        bank0 = (out / "bank0.bin").read_bytes()
        data = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
        dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
        overridden = set(json.loads((out / "manifest.json").read_text())["overridden_slots"])
        extra_banks = {}
        for p in sorted(out.glob("bank*.bin")):
            n = int(p.stem.replace("bank",""))
            if n == 0:
                continue
            bdbg = parse_dbg((out / f"bank{n}.dbg").read_text(encoding="utf-8"))
            extra_banks[n] = (p.read_bytes(), bdbg)
        return bank0, data, dbg, overridden, extra_banks

    @requires_cc65
    def test_green_baseline_accepts(self):
        from build_multibank_experimental import verify_multibank
        bank0, data, dbg, overridden, extra_banks = self._parts()
        self.assertIsNone(verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared()))

    @requires_cc65
    def test_red_missing_map(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        real = bmb.MAP_FILE
        bmb.MAP_FILE = Path(tempfile.gettempdir()) / "lanec-no-such-map.json"
        try:
            with self.assertRaises(ValueError):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
        finally:
            bmb.MAP_FILE = real

    @requires_cc65
    def test_red_bad_bank(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        # Slot bank 2 is declared nowhere: undeclared-bank refusal.
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("bank", 2))
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_red_wrong_entry(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        # Corrupt the linked $E0BD table entry (low byte of the JMP target).
        bad = bytearray(bank0)
        bad[3 * 0x3F + 1] ^= 0xFF
        bad = bytes(bad)
        badd = bytearray(data); badd[0:8192] = bad
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bad, bytes(badd), dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())

    @requires_cc65
    def test_red_mismatched_body(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        # Bank1 reduced to padding: no linked body to match the ledger.
        blank = b"\xFF" * 8192
        badd = bytearray(data); badd[8192:16384] = blank
        eb = dict(extra_banks); eb[1] = (blank, extra_banks[1][1])
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bank0, bytes(badd), dbg, overridden, extra_banks=eb, shared_resolved=self._shared())

    @requires_cc65
    def test_red_out_of_range_bank(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        # Bank4 is undeclared in this map and must stay all padding.
        bad = bytearray(data); bad[4 * 8192] = 0x00
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bank0, bytes(bad), dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())

    @requires_cc65
    def test_red_bad_cross_bank_call(self):
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        # Retarget the dispatcher's JSR $C000 to $C001 (bad cross-bank call).
        entry = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
        raw = bytearray(bank0)
        at = bytes(raw).index(bytes((0x20, 0x00, 0xC0)), entry - 0xE000)
        raw[at + 1] ^= 0x01
        bad = bytes(raw)
        badd = bytearray(data); badd[0:8192] = bad
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bad, bytes(badd), dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())

    # --- W4-03/W4-04 placement and control-transfer REDs ---

    def _jsr_pos(self, bank0):
        entry = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
        return bytes(bank0).index(bytes((0x20, 0x00, 0xC0)), entry - 0xE000)

    def _variant_bank1(self, asm_body):
        """Link a fault-injection bank1 body (single object, fast).

        The variant keeps the api_slot_3F label at $C000 in CODE so only the
        injected transfer differs from the genuine body; the shared baseline
        bank0/dbg from setUpClass is reused for verification.
        """
        from build_rom import executable
        from build_multibank_experimental import BANK1_CFG
        if not hasattr(self, "_variant_dirs"):
            self._variant_dirs = []
        tmp = Path(tempfile.mkdtemp(prefix="lanec-b1-"))
        self._variant_dirs.append(tmp)
        src = tmp / "variant_body.s"
        src.write_text(".setcpu \"huc6280\"\n.segment \"CODE\"\n"
                       ".export api_slot_3F\napi_slot_3F:\n" + asm_body,
                       encoding="utf-8")
        obj = tmp / "slot_3F_bank1.o"
        subprocess.run([executable("ca65"), str(src), "-o", str(obj), "-g"],
                       check=True, timeout=120)
        out = tmp / "bank1.bin"
        dbgfile = tmp / "bank1.dbg"
        subprocess.run([executable("ld65"), "-C", str(BANK1_CFG),
                        "-o", str(out), "--dbgfile", str(dbgfile), str(obj)],
                       check=True, timeout=120)
        from build_rom import parse_dbg
        return out.read_bytes(), parse_dbg(dbgfile.read_text(encoding="utf-8"))

    @requires_cc65
    def test_red_mpr_change_linked(self):
        # W4-03: MPR 6 -> 5 with real linked inputs is refused (ledger level).
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        p = _write_map(lambda m: m["banks"]["1"].__setitem__("mpr", 5))
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError) as ctx:
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
            self.assertIn("MPR/window mismatch", str(ctx.exception))
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_red_window_mismatch_linked(self):
        # W4-03: self-consistent ledger pair (MPR5/$A000 window) against the
        # real image linked at $C000/MPR6 is refused: the dispatcher's
        # `lda #1; tam6` switch no longer matches the ledger bank1 MPR.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        def _mut(m):
            m["banks"]["1"]["window"] = "0xA000-0xBFFF"
            m["banks"]["1"]["mpr"] = 5
            m["slots"]["3F"]["body_start"] = "0xA000"
        p = _write_map(_mut)
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError) as ctx:
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
            self.assertIn("bank-target mismatch", str(ctx.exception))
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_red_dispatcher_bank_target(self):
        # W4-03: `lda #$01; tam6` retargeted to bank2: the physical bank
        # switched into MPR6 no longer matches the ledger slot bank.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        raw = bytearray(bank0)
        jsr = self._jsr_pos(bank0)
        lda = bytes(raw).rindex(bytes((0xA9, 0x01)), 0, jsr)
        raw[lda + 1] = 0x02
        bad = bytes(raw)
        badd = bytearray(data); badd[0:8192] = bad
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bad, bytes(badd), dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
        msg = str(ctx.exception)
        self.assertTrue("bank-target mismatch" in msg or "not active in MPR6" in msg or "ordering" in msg, msg)

    @requires_cc65
    def test_red_body_entry_mismatch(self):
        # W4-03: ledger body_start moved to $C001 (in-window, on no
        # instruction) with real linked inputs is refused: the linked
        # dispatcher JSR $C000 no longer reaches the declared body.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("body_start", "0xC001"))
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError) as ctx:
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
            self.assertIn("bad cross-bank call", str(ctx.exception))
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_red_body_entry_not_boundary(self):
        # W4-03: body_start equal to the linked label but on no linked
        # instruction (entry span removed from debug info) is refused.
        import build_multibank_experimental as bmb
        import copy
        bank0, data, dbg, overridden, extra_banks = self._parts()
        fake = copy.deepcopy(extra_banks[1][1])
        segs = {s["id"]: s for s in fake.get("seg", [])}
        spans = {s["id"]: s for s in fake.get("span", [])}
        for line in fake.get("line", []):
            keep = []
            for sid in filter(None, str(line.get("span") or "").split("+")):
                span = spans.get(sid)
                if (span is not None and "type" not in span
                        and int(segs[span["seg"]]["start"], 0) + int(span["start"])
                        == 0xC000):
                    continue
                keep.append(sid)
            line["span"] = "+".join(keep)
        eb = dict(extra_banks); eb[1] = (extra_banks[1][0], fake)
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=eb, shared_resolved=self._shared())
        self.assertIn("instruction boundary", str(ctx.exception))

    @requires_cc65
    def test_red_padding_target_jump(self):
        # W4-04: intra-bank JSR into padding ($C800, no linked code) is refused.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        vb1, vb1dbg = self._variant_bank1("    jsr $C800\n    rts\n")
        badd = bytearray(data); badd[8192:16384] = vb1
        eb = dict(extra_banks); eb[1] = (vb1, vb1dbg)
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bank0, bytes(badd), dbg, overridden, extra_banks=eb, shared_resolved=self._shared())
        self.assertIn("padding-target jump", str(ctx.exception))

    @requires_cc65
    def test_red_mid_instruction_jump(self):
        # W4-04: JSR to $C001, the middle of `lda #$12`, is refused.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        vb1, vb1dbg = self._variant_bank1("    lda #$12\n    jsr $C001\n    rts\n")
        badd = bytearray(data); badd[8192:16384] = vb1
        eb = dict(extra_banks); eb[1] = (vb1, vb1dbg)
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bank0, bytes(badd), dbg, overridden, extra_banks=eb, shared_resolved=self._shared())
        self.assertIn("mid-instruction jump", str(ctx.exception))

    @requires_cc65
    def test_red_unresolved_indirect_body(self):
        # W4-04: patching a 3-byte body span (`lsr $2102,x`) to JSR-indirect
        # form keeps the span length, so only the indirect gate can fire.
        import build_multibank_experimental as bmb
        from build_rom import decode
        from build_multibank_experimental import _body_spans_for
        bank0, data, dbg, overridden, extra_banks = self._parts()
        b1, b1dbg = extra_banks[1]
        at = None
        for address, size in _body_spans_for(b1dbg, 0x3F):
            raw = bytes(b1[address - 0xC000:address - 0xC000 + size])
            length, mnemonic, _ = decode(raw, address)
            if mnemonic == "lsr" and size == 3 and length == 3:
                at = address
                break
        self.assertIsNotNone(at, "no 3-byte lsr span to fault")
        raw = bytearray(b1)
        raw[at - 0xC000] = 0x6C  # JMP (abs): same length, indirect form
        bad = bytes(raw)
        badd = bytearray(data); badd[8192:16384] = bad
        eb = dict(extra_banks); eb[1] = (bad, b1dbg)
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bank0, bytes(badd), dbg, overridden, extra_banks=eb, shared_resolved=self._shared())
        self.assertIn("indirect", str(ctx.exception))

    @requires_cc65
    def test_red_unresolved_indirect_dispatcher(self):
        # W4-04: patching the dispatcher JSR to JMP-indirect form keeps the
        # span length, so only the indirect gate can fire.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        raw = bytearray(bank0)
        raw[self._jsr_pos(bank0)] = 0x6C  # JMP (abs): same length, indirect
        bad = bytes(raw)
        badd = bytearray(data); badd[0:8192] = bad
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bad, bytes(badd), dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
        self.assertIn("indirect", str(ctx.exception))

    @requires_cc65
    def test_red_undeclared_shared_jump(self):
        # W4-04: a body JSR into bank0 ($E200) with an empty shared-routine
        # ledger is refused.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        vb1, vb1dbg = self._variant_bank1("    jsr $E200\n    rts\n")
        badd = bytearray(data); badd[8192:16384] = vb1
        eb = dict(extra_banks); eb[1] = (vb1, vb1dbg)
        with self.assertRaises(ValueError) as ctx:
            bmb.verify_multibank(bank0, bytes(badd), dbg, overridden, extra_banks=eb, shared_resolved=self._shared())
        self.assertIn("undeclared shared-routine", str(ctx.exception))

    @requires_cc65
    def test_red_declared_shared_not_code(self):
        # W4-03: a declared shared routine ($E900, padding below the $F000
        # BOOT segment) that is not linked bank0 code is refused.
        import build_multibank_experimental as bmb
        bank0, data, dbg, overridden, extra_banks = self._parts()
        def _mut(m):
            m["shared_routines"] = {"bank0": ["0xE900"]}
        p = _write_map(_mut)
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError) as ctx:
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra_banks, shared_resolved=self._shared())
            self.assertIn("not linked bank0 code", str(ctx.exception))
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)


    # --- W5-03: dispatcher bank-switch/JSR ordering + MPR restore ---

    def _variant_dispatcher(self, asm_text):
        """Build a variant multibank ROM with a mutated dispatcher source.

        Returns (bank0, bank1, data, dbg, b1dbg, overridden). The variant is
        a real linked ROM; verification is the caller's responsibility so
        RED tests can assert the exact rejection.
        """
        import build_multibank_experimental as bmb
        from build_rom import parse_dbg
        if not hasattr(self, "_variant_dirs"):
            self._variant_dirs = []
        tmp = Path(tempfile.mkdtemp(prefix="lanec-disp-"))
        self._variant_dirs.append(tmp)
        out = tmp / "mb"
        bmb.run_profile(out, "debug", variant_sources={"dispatcher": asm_text})
        bank0 = (out / "bank0.bin").read_bytes()
        bank1 = (out / "bank1.bin").read_bytes()
        data = (out / bmb.ROM_NAME).read_bytes()
        dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
        b1dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
        overridden = set(json.loads((out / "manifest.json").read_text())["overridden_slots"])
        return bank0, bank1, data, dbg, b1dbg, overridden

    def _variant_dispatcher_34(self, asm_text):
        """Build a variant multibank ROM with a mutated slot $34 dispatcher."""
        import build_multibank_experimental as bmb
        if not hasattr(self, "_variant_dirs"):
            self._variant_dirs = []
        tmp = Path(tempfile.mkdtemp(prefix="lanec-disp34-"))
        self._variant_dirs.append(tmp)
        out = tmp / "mb"
        bmb.run_profile(out, "debug", variant_sources={"slots": {"34": {"dispatcher": asm_text}}})

    def _variant_dispatcher_34_isolated(self, asm_text):
        """Judge a mutated $34 dispatcher with the production verifier, without
        rebuilding a full multibank ROM.

        The full-profile variant build used by _variant_dispatcher_34 links the
        mutant into bank0, so it needs spare ROM headroom. That couples a
        verifier-detection test to product capacity. Here the mutant is
        assembled standalone at $E100, a synthetic bank0 carries a valid
        81-entry JMP table, and build_multibank_experimental._verify_dispatcher_slot
        (the same production check) judges it. No verifier condition is
        skipped or weakened.
        """
        import build_multibank_experimental as bmb
        from build_rom import parse_dbg
        from environment import executable
        if not hasattr(self, "_variant_dirs"):
            self._variant_dirs = []
        tmp = Path(tempfile.mkdtemp(prefix="lanec-disp34-iso-"))
        self._variant_dirs.append(tmp)
        (tmp / "slot_34.s").write_text(asm_text)
        (tmp / "slot_34.cfg").write_text(
            "MEMORY {\n"
            "  ROM: start = $E100, size = $0700, file = %O, fill = yes, fillval = $FF;\n"
            "}\n"
            "SEGMENTS {\n"
            "  OVERRIDES: load = ROM, type = ro;\n"
            "}\n")
        obj, image, dbgfile = tmp / "slot_34.o", tmp / "slot_34.bin", tmp / "slot_34.dbg"
        subprocess.run([executable("ca65"), "-g", "-o", str(obj), str(tmp / "slot_34.s")],
                       check=True, capture_output=True)
        subprocess.run([executable("ld65"), "-C", str(tmp / "slot_34.cfg"), "-o", str(image),
                        "--dbgfile", str(dbgfile), str(obj)], check=True, capture_output=True)
        code = image.read_bytes()
        dbg = parse_dbg(dbgfile.read_text(encoding="utf-8"))
        ledger = bmb.load_multibank_map()
        spec = ledger["slots"][0x34]
        dispatcher = 0xE100
        bank0 = bytearray(b"\xFF" * 0x2000)  # the real 8 KiB bank0 window $E000-$FFFF
        for slot in range(81):
            bank0[3 * slot] = 0x4C
            bank0[3 * slot + 1] = dispatcher & 0xFF
            bank0[3 * slot + 2] = dispatcher >> 8
        bank0[dispatcher - bmb.FIRST_ENTRY:dispatcher - bmb.FIRST_ENTRY + len(code)] = code
        bmb._verify_dispatcher_slot(bytes(bank0), dbg, 0x34, spec["entry"],
                                   spec["body_start"], spec["bank"], ledger["banks"])

    def _dispatcher_asm(self, body_lines):
        """Canonical dispatcher with a caller-supplied body sequence."""
        head = (
            '.setcpu "huc6280"\n'
            '.segment "OVERRIDES"\n'
            '.export api_slot_3F\n'
            'api_slot_3F:\n'
            '    php\n'
            '    sei\n'
            '    pha\n'
            '    phx\n'
            '    tma6\n'
            '    pha\n'
        )
        tail = (
            '    pha\n'          # [6] save result low
            '    phx\n'          # [7] save result high
            '    tsx\n'
            '    lda $2103,x\n'
            '    tam6\n'         # restore MPR6
            '    plx\n'
            '    pla\n'
            '    pha\n'
            '    txa\n'
            '    pha\n'
            '    tsx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    txs\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    lda $2101,x\n'
            '    pha\n'
            '    lda $2100,x\n'
            '    tax\n'
            '    pla\n'
            '    plp\n'
            '    rts\n'
        )
        return head + body_lines + tail

    @requires_cc65
    def test_red_w5_03_jsr_before_target_bank_switch(self):
        # W5-03: JSR to body happens before the target-bank switch - the body
        # would execute with the wrong MPR6 content. Must be rejected.
        import build_multibank_experimental as bmb
        asm = self._dispatcher_asm(
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'   # JSR before switch
            '    lda #$01\n'
            '    tam6\n'         # switch too late
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "ordering" in msg or "not active" in msg or "bank-switch" in msg,
            msg)

    @requires_cc65
    def test_red_w5_03_jsr_after_switch_to_wrong_bank(self):
        # W5-03: MPR6 is switched to the wrong bank before JSR to body.
        # The verifier must reject the wrong-bank switch / ordering.
        import build_multibank_experimental as bmb
        asm = self._dispatcher_asm(
            '    lda #$02\n'    # wrong bank
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "bank-target mismatch" in msg or "ordering" in msg
            or "not active" in msg or "undeclared" in msg,
            msg)

    @requires_cc65
    def test_red_w5_03_invalid_mpr_restore(self):
        # W5-03: dynamic TAM restore targets the wrong MPR register.
        import build_multibank_experimental as bmb
        asm = self._dispatcher_asm(
            '    lda #$01\n'
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        # Patch the restore TAM to target MPR5 ($20) instead of MPR6 ($40).
        asm = asm.replace('    lda $2103,x\n    tam6\n    plx\n',
                          '    lda $2103,x\n    tam5\n    plx\n', 1)
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "invalid MPR op" in msg or "contract MPR" in msg
            or "MPR5" in msg,
            msg)

    @requires_cc65
    def test_red_w5_03_missing_target_bank_switch(self):
        # W5-03: no switch to the target bank at all - JSR would run under
        # the caller's MPR6. Must be rejected.
        import build_multibank_experimental as bmb
        asm = self._dispatcher_asm(
            '    tsx\n'        # no lda #$01; tam6
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "never switches" in msg or "ordering" in msg
            or "not active" in msg or "bank-target mismatch" in msg,
            msg)

    # --- F1: straight-line control-flow rejection (W5-03 proof soundness) ---

    @requires_cc65
    def test_red_f1_bra_over_target_bank_tam(self):
        # F1(a): bra over target-bank TAM before body JSR - runtime would skip
        # the switch, but a linear scan could unsoundly see the TAM. Rejected.
        asm = self._dispatcher_asm(
            '    bra @skip\n'
            '    lda #$01\n'
            '    tam6\n'
            '@skip:\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "straight-line" in msg or "breaks" in msg or "BRA" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_conditional_branch_over_target_bank_tam(self):
        # F1(b): conditional branch over target-bank TAM - runtime may skip
        # the switch. Rejected fail-closed (straight-line only).
        asm = self._dispatcher_asm(
            '    clc\n'
            '    bcc @skip\n'
            '    lda #$01\n'
            '    tam6\n'
            '@skip:\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "straight-line" in msg or "breaks" in msg or "BCC" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_jmp_over_target_bank_tam(self):
        # F1(c): jmp over target-bank TAM before body JSR - runtime skips the
        # switch. Rejected fail-closed.
        asm = self._dispatcher_asm(
            '    jmp @skip\n'
            '    lda #$01\n'
            '    tam6\n'
            '@skip:\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "straight-line" in msg or "breaks" in msg or "JMP" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_branch_over_body_jsr(self):
        # F1(d): branch over body JSR causing runtime skip - the JSR exists in
        # spans but control flow can bypass it. Rejected fail-closed.
        asm = self._dispatcher_asm(
            '    lda #$01\n'
            '    tam6\n'
            '    bra @skip\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
            '@skip:\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "straight-line" in msg or "breaks" in msg or "BRA" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_early_rts_before_body_jsr(self):
        # F1(e): early RTS before body JSR - returns before the body executes.
        # Rejected as non-terminal RTS (straight-line only).
        asm = self._dispatcher_asm(
            '    rts\n'
            '    lda #$01\n'
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "straight-line" in msg or "non-terminal" in msg or "RTS" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_residual_terminal_jsr_body_no_epilogue(self):
        # F1-RESIDUAL: terminal JSR $C000 with no epilogue/RTS - the body JSR
        # is the last dispatcher span, so execution falls off after body return.
        # Must be rejected fail-closed even though tam_switches>=1 and jsr_body==1.
        asm = (
            '.setcpu "huc6280"\n'
            '.segment "OVERRIDES"\n'
            '.export api_slot_3F\n'
            'api_slot_3F:\n'
            '    php\n'
            '    sei\n'
            '    pha\n'
            '    phx\n'
            '    tma6\n'
            '    pha\n'
            '    lda #$01\n'
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "terminal span must be RTS" in msg or "straight-line" in msg
            or "falls through into data or padding" in msg
            or "JSR" in msg.upper(),
            msg)

    @requires_cc65
    def test_red_f1_residual_terminal_nop_missing_rts(self):
        # F1-RESIDUAL: terminal nop after body JSR+epilogue where the final RTS
        # is missing - execution falls off after the nop. Rejected fail-closed.
        asm = self._dispatcher_asm(
            '    lda #$01\n'
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
        )
        # Replace the final epilogue RTS with a NOP so the terminal span is
        # non-RTS while tam_switches>=1 and jsr_body==1 still hold.
        tail_rts = '    plp\n    rts\n'
        self.assertIn(tail_rts, asm)
        asm = asm.replace(tail_rts, '    plp\n    nop\n', 1)
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            "terminal span must be RTS" in msg or "straight-line" in msg
            or "falls through into data or padding" in msg
            or "NOP" in msg.upper(),
            msg)


    # --- R3-02: slot $34 carry-merge diamond must be exact ---

    def _dispatcher_34_asm(self, prologue_extra='', switch='', post_call='', post_join=''):
        """Build a slot $34 dispatcher asm with injection points for R3-02 negatives."""
        switch = switch or '    lda #$02\n    tam6\n'
        post_call = post_call or (
            '    pha\n'
            '    phx\n'
            '    tsx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    bcc @rc_clr\n'
            '    lda $2100,x\n'
            '    ora #$01\n'
            '    bra @rc_set\n'
            '@rc_clr:\n'
            '    lda $2100,x\n'
            '    and #$FE\n'
            '@rc_set:\n'
            '    sta $2100,x\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
        )
        post_join = post_join or (
            '    lda $2100,x\n'
            '    tam6\n'
        )
        return (
            '.setcpu "huc6280"\n'
            '.segment "OVERRIDES"\n'
            '.export api_slot_34\n'
            'api_slot_34:\n'
            '    php\n'
            '    sei\n'
            '    pha\n'
            '    phx\n'
            '    tma6\n'
            '    pha\n'
            + prologue_extra
            + switch
            + '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    jsr $C000\n'
            + post_call
            + post_join
            + '    plx\n'
            '    pla\n'
            '    pha\n'
            '    txa\n'
            '    pha\n'
            '    tsx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    txs\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    lda $2101,x\n'
            '    pha\n'
            '    lda $2100,x\n'
            '    tax\n'
            '    pla\n'
            '    plp\n'
            '    rts\n'
        )

    @requires_cc65
    def test_isolated_dispatcher_fixture_accepts_unmutated(self):
        """Positive control: the isolated fixture must be a VALID dispatcher.

        Without this, a fixture that always raises could make every RED test
        pass for the wrong reason.
        """
        self._variant_dispatcher_34_isolated(self._dispatcher_34_asm())

    @requires_cc65
    def test_red_r3_02_skip_restore_load_to_tam(self):
        # R3-02: branch skips LDA $2100,x but lands on restore TAM6 - wrong MPR6 restored.
        asm = self._dispatcher_34_asm(
            post_join=(
                '    bra @skip_restore_load\n'
                '    lda $2100,x\n'
                '@skip_restore_load:\n'
                '    tam6\n'
            )
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'carry-merge' in msg or 'exactly 2' in msg or 'diamond' in msg
            or 'layout' in msg or 'branch' in msg.lower(),
            msg)

    @requires_cc65
    def test_red_r3_02_extra_inx_before_diamond(self):
        # R3-02: exactly six INX may rebase X to P0; a seventh INX would move
        # the saved-P STA onto the dead Xin slot and silently restore the
        # wrong MPR6/P. The structural verifier must reject it.
        asm = self._dispatcher_34_asm(
            post_call=(
                '    pha\n'
                '    phx\n'
                '    tsx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    bcc @rc_clr\n'
                '    lda $2100,x\n'
                '    ora #$01\n'
                '    bra @rc_set\n'
                '@rc_clr:\n'
                '    lda $2100,x\n'
                '    and #$FE\n'
                '@rc_set:\n'
                '    sta $2100,x\n'
                '    dex\n'
                '    dex\n'
                '    dex\n'
            )
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        self.assertIn('INX', str(ctx.exception))

    @requires_cc65
    def test_red_r3_02_skip_switch_load_to_tam(self):
        # R3-02: branch skips LDA #FAR_BANK and lands on switch TAM6.
        asm = self._dispatcher_34_asm(
            switch=(
                '    bra @skip_switch_load\n'
                '    lda #$02\n'
                '@skip_switch_load:\n'
                '    tam6\n'
            )
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'carry-merge' in msg or 'exactly 2' in msg or 'diamond' in msg
            or 'layout' in msg or 'branch' in msg.lower(),
            msg)

    @requires_cc65
    def test_red_r3_02_non_approved_branch_in_34(self):
        # R3-02: any non-approved branch in slot $34 dispatcher is rejected.
        asm = self._dispatcher_34_asm(
            prologue_extra='    bra @ok\n@ok:\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'carry-merge' in msg or 'exactly 2' in msg or 'diamond' in msg
            or 'layout' in msg or 'branch' in msg.lower(),
            msg)

    @requires_cc65
    def test_red_r3_02_sta_not_exact_saved_p_operand(self):
        # R3-02: STA in carry-merge must be exact $2100,x saved-P operand.
        asm = self._dispatcher_34_asm(
            post_call=(
                '    pha\n'
                '    phx\n'
                '    tsx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    bcc @rc_clr\n'
                '    lda $2100,x\n'
                '    ora #$01\n'
                '    bra @rc_set\n'
                '@rc_clr:\n'
                '    lda $2100,x\n'
                '    and #$FE\n'
                '@rc_set:\n'
                '    sta $2105,x\n'  # wrong operand
            )
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'STA $2100,x' in msg or 'exact saved-P' in msg or 'carry-merge' in msg,
            msg)

    @requires_cc65
    def test_red_r3_02_branch_skips_jsr_in_34(self):
        # R3-02: no branch may skip the mandatory body JSR.
        asm = (
            '.setcpu "huc6280"\n'
            '.segment "OVERRIDES"\n'
            '.export api_slot_34\n'
            'api_slot_34:\n'
            '    php\n'
            '    sei\n'
            '    pha\n'
            '    phx\n'
            '    tma6\n'
            '    pha\n'
            '    lda #$02\n'
            '    tam6\n'
            '    tsx\n'
            '    lda $2103,x\n'
            '    pha\n'
            '    lda $2102,x\n'
            '    tax\n'
            '    pla\n'
            '    bra @skip_jsr\n'
            '    jsr $C000\n'
            '@skip_jsr:\n'
            '    pha\n'
            '    phx\n'
            '    tsx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    bcc @rc_clr\n'
            '    lda $2100,x\n'
            '    ora #$01\n'
            '    bra @rc_set\n'
            '@rc_clr:\n'
            '    lda $2100,x\n'
            '    and #$FE\n'
            '@rc_set:\n'
            '    sta $2100,x\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    lda $2100,x\n'
            '    tam6\n'
            '    plx\n'
            '    pla\n'
            '    pha\n'
            '    txa\n'
            '    pha\n'
            '    tsx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    inx\n'
            '    txs\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    dex\n'
            '    lda $2101,x\n'
            '    pha\n'
            '    lda $2100,x\n'
            '    tax\n'
            '    pla\n'
            '    plp\n'
            '    rts\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'only slot $34' in msg.lower() or 'carry-merge' in msg.lower() or 'diamond' in msg.lower()
            or 'exactly 2' in msg.lower() or 'branch' in msg.lower() or 'jsr' in msg.lower(),
            msg)

    @requires_cc65
    def test_red_r3_02_backward_branch_rejected_34(self):
        # R3-02: backward branch breaks ordering proof.
        asm = self._dispatcher_34_asm(
            prologue_extra='@loop:\n    nop\n    bcc @loop\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34_isolated(asm)
        msg = str(ctx.exception)
        self.assertTrue('backward' in msg.lower() or 'carry-merge' in msg or 'exactly 2' in msg, msg)

    @requires_cc65
    def test_red_r3_02_extra_forward_branch_skips_plp_restore(self):
        # R3-02: no extra forward branch may skip PLP/stack restore.
        asm = self._dispatcher_34_asm(
            post_join=(
                '    lda $2100,x\n'
                '    tam6\n'
                '    plx\n'
                '    pla\n'
                '    pha\n'
                '    txa\n'
                '    pha\n'
                '    tsx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    txs\n'
                '    dex\n'
                '    dex\n'
                '    dex\n'
                '    dex\n'
                '    lda $2101,x\n'
                '    pha\n'
                '    lda $2100,x\n'
                '    tax\n'
                '    pla\n'
                '    bra @skip_plp\n'
                '    plp\n'
                '@skip_plp:\n'
                '    rts\n'
            )
        )
        with self.assertRaises(ValueError):
            self._variant_dispatcher_34(asm)

    @requires_cc65
    def test_red_r3_02_sta_wrong_stack_indexed_operand(self):
        # R3-02: STA must be exact saved-P operand; no other stack/indexed operand.
        asm = self._dispatcher_34_asm(
            post_call=(
                '    pha\n'
                '    phx\n'
                '    tsx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    inx\n'
                '    bcc @rc_clr\n'
                '    lda $2100,x\n'
                '    ora #$01\n'
                '    bra @rc_set\n'
                '@rc_clr:\n'
                '    lda $2100,x\n'
                '    and #$FE\n'
                '@rc_set:\n'
                '    sta $2006,x\n'  # wrong page/operand
            )
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher_34(asm)
        msg = str(ctx.exception)
        self.assertTrue('STA $2100,x' in msg or 'exact saved-P' in msg or 'carry-merge' in msg, msg)

    @requires_cc65
    def test_red_r3_02_carry_branch_leakage_to_non34_slot(self):
        # R3-02: carry-merge diamond/branches must not be accepted for non-$34 slots.
        # Minimal synthetic dispatcher: a valid MPR6 switch and body call
        # followed by one branch is enough to prove non-$34 branches are
        # rejected, and keeps the experimental-profile variant within the
        # bank0 headroom left by the $32 EX_DSPON override.
        asm = self._dispatcher_asm(
            '    lda #$01\n'
            '    tam6\n'
            '    jsr $C000\n'
            '    bcc @rc\n'
            '@rc:\n'
        )
        with self.assertRaises(ValueError) as ctx:
            self._variant_dispatcher(asm)
        msg = str(ctx.exception)
        self.assertTrue(
            'only slot $34' in msg.lower() or 'straight-line' in msg.lower() or 'carry-merge' in msg.lower(),
            msg)


if __name__ == "__main__":
    unittest.main()
