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

    def _parts(self):
        from build_rom import parse_dbg
        out = self._out
        bank0 = (out / "bank0.bin").read_bytes()
        bank1 = (out / "bank1.bin").read_bytes()
        data = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
        dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
        b1dbg = parse_dbg((out / "bank1.dbg").read_text(encoding="utf-8"))
        overridden = set(json.loads((out / "manifest.json").read_text())["overridden_slots"])
        return bank0, bank1, data, dbg, b1dbg, overridden

    @requires_cc65
    def test_green_baseline_accepts(self):
        from build_multibank_experimental import verify_multibank
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        self.assertIsNone(verify_multibank(bank0, bank1, data, dbg, b1dbg, overridden))

    @requires_cc65
    def test_red_missing_map(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        real = bmb.MAP_FILE
        bmb.MAP_FILE = Path(tempfile.gettempdir()) / "lanec-no-such-map.json"
        try:
            with self.assertRaises(ValueError):
                bmb.verify_multibank(bank0, bank1, data, dbg, b1dbg, overridden)
        finally:
            bmb.MAP_FILE = real

    @requires_cc65
    def test_red_bad_bank(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        # Slot bank 2 is declared nowhere: undeclared-bank refusal.
        p = _write_map(lambda m: m["slots"]["3F"].__setitem__("bank", 2))
        real = bmb.MAP_FILE
        bmb.MAP_FILE = p
        try:
            with self.assertRaises(ValueError):
                bmb.verify_multibank(bank0, bank1, data, dbg, b1dbg, overridden)
        finally:
            bmb.MAP_FILE = real
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_red_wrong_entry(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        # Corrupt the linked $E0BD table entry (low byte of the JMP target).
        bad = bytearray(bank0)
        bad[3 * 0x3F + 1] ^= 0xFF
        bad = bytes(bad)
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bad, bank1,
                                 bad + bank1 + data[2 * 8192:],
                                 dbg, b1dbg, overridden)

    @requires_cc65
    def test_red_mismatched_body(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        # Bank1 reduced to padding: no linked body to match the ledger.
        blank = b"\xFF" * 8192
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bank0, blank,
                                 bank0 + blank + data[2 * 8192:],
                                 dbg, b1dbg, overridden)

    @requires_cc65
    def test_red_out_of_range_bank(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        # Bank2 is undeclared and must stay all padding; a byte there is
        # an out-of-range bank image.
        bad = bank0 + bank1 + b"\x00" + data[2 * 8192 + 1:]
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bank0, bank1, bad, dbg, b1dbg, overridden)

    @requires_cc65
    def test_red_bad_cross_bank_call(self):
        import build_multibank_experimental as bmb
        bank0, bank1, data, dbg, b1dbg, overridden = self._parts()
        # Retarget the dispatcher's JSR $C000 to $C001 (bad cross-bank call).
        entry = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
        raw = bytearray(bank0)
        at = bytes(raw).index(bytes((0x20, 0x00, 0xC0)), entry - 0xE000)
        raw[at + 1] ^= 0x01
        bad = bytes(raw)
        with self.assertRaises(ValueError):
            bmb.verify_multibank(bad, bank1, bad + bank1 + data[2 * 8192:],
                                 dbg, b1dbg, overridden)


if __name__ == "__main__":
    unittest.main()
