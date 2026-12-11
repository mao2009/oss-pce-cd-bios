"""#1020 unit (a): bank0 shared-routine symbol resolution for bank bodies.

Pins the named `shared_routines.bank0` contract: a bank body `.import`s a
bank0 routine, the address comes from the linked bank0 label output (never a
hard-coded map number), and every ambiguous/out-of-scope reference is refused.

Pure-Python tests need no cc65. The linked-image tests (verifier + the actual
ca65/ld65 symbol path) are cc65-gated and SKIP when the pinned toolchain is
absent. ABI remains UNVERIFIED; this is DEV-only structural work.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import cc65_skip_reason, executable, requires_cc65  # noqa: E402

import build_multibank_experimental as bmb  # noqa: E402

WINDOW = (0xE000, 0x10000)


def _map_dict():
    return json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


def _write_map(mutations):
    m = copy.deepcopy(_map_dict())
    mutations(m)
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(m, tmp)
    tmp.close()
    return Path(tmp.name)


class TestBank0Labels(unittest.TestCase):
    def test_parses_exported_labels(self):
        labels = bmb.parse_bank0_labels("al 00E609 .div16u_finish\nal 00E100 .boot_entry\n")
        self.assertEqual(labels, {"div16u_finish": 0xE609, "boot_entry": 0xE100})

    def test_same_address_alias_is_kept_once(self):
        labels = bmb.parse_bank0_labels("al 00E609 .div16u_finish\nal 00E609 .div16u_finish\n")
        self.assertEqual(labels, {"div16u_finish": 0xE609})

    def test_contradictory_duplicate_definition_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate bank0 label definition"):
            bmb.parse_bank0_labels("al 00E609 .div16u_finish\nal 00E300 .div16u_finish\n")

    def test_empty_label_file_rejected(self):
        with self.assertRaisesRegex(ValueError, "no exported labels"):
            bmb.parse_bank0_labels("")


class TestResolveSharedRoutines(unittest.TestCase):
    def test_resolves_from_labels(self):
        labels = {"div16u_finish": 0xE609}
        self.assertEqual(bmb.resolve_shared_routines(["div16u_finish"], labels, WINDOW),
                         {"div16u_finish": 0xE609})

    def test_undefined_symbol_rejected(self):
        with self.assertRaisesRegex(ValueError, "undefined"):
            bmb.resolve_shared_routines(["missing"], {"other": 0xE100}, WINDOW)

    def test_address_outside_bank0_window_rejected(self):
        with self.assertRaisesRegex(ValueError, "outside the.*bank0 window"):
            bmb.resolve_shared_routines(["r"], {"r": 0xC000}, WINDOW)
        with self.assertRaisesRegex(ValueError, "outside the.*bank0 window"):
            bmb.resolve_shared_routines(["r"], {"r": 0x10000}, WINDOW)

    def test_duplicate_name_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate shared routine name"):
            bmb.resolve_shared_routines(["r", "r"], {"r": 0xE100}, WINDOW)

    def test_non_identifier_name_rejected(self):
        with self.assertRaisesRegex(ValueError, "not a ca65 global identifier"):
            bmb.resolve_shared_routines(["@local"], {"@local": 0xE100}, WINDOW)


class TestSharedRoutineMap(unittest.TestCase):
    def test_named_routine_accepted(self):
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            ledger = bmb.load_multibank_map(p, expected_profile="multibank-experimental")
        finally:
            p.unlink(missing_ok=True)
        self.assertEqual(ledger["shared_names"], ["div16u_finish"])
        self.assertEqual(ledger["shared_bank0"], [])

    def test_legacy_address_still_accepted(self):
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["0xE609"]}))
        try:
            ledger = bmb.load_multibank_map(p, expected_profile="multibank-experimental")
        finally:
            p.unlink(missing_ok=True)
        self.assertEqual(ledger["shared_bank0"], [0xE609])
        self.assertEqual(ledger["shared_names"], [])

    def test_duplicate_name_rejected(self):
        p = _write_map(lambda m: m.__setitem__(
            "shared_routines", {"bank0": ["div16u_finish", "div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "duplicate shared_routines"):
                bmb.load_multibank_map(p, expected_profile="multibank-experimental")
        finally:
            p.unlink(missing_ok=True)

    def test_invalid_entry_rejected(self):
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["not a name"]}))
        try:
            with self.assertRaisesRegex(ValueError, "neither a 0x address nor a symbol name"):
                bmb.load_multibank_map(p, expected_profile="multibank-experimental")
        finally:
            p.unlink(missing_ok=True)

    def test_name_on_non_bank0_rejected(self):
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank1": ["div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "only supports bank0"):
                bmb.load_multibank_map(p, expected_profile="multibank-experimental")
        finally:
            p.unlink(missing_ok=True)


class TestSharedSymbolsSource(unittest.TestCase):
    def test_exports_each_name(self):
        text = bmb.render_shared_symbols_source(["b_routine", "a_routine"])
        self.assertEqual(re.findall(r"^\.export (\w+)$", text, re.M), ["a_routine", "b_routine"])

    def test_invalid_name_rejected(self):
        with self.assertRaisesRegex(ValueError, "not a ca65 global identifier"):
            bmb.render_shared_symbols_source(["@local"])


class TestBodyImports(unittest.TestCase):
    def test_allowed_import_accepted(self):
        src = '.import div16u_finish\n  jsr div16u_finish\n'
        self.assertEqual(bmb.check_body_shared_imports(src, {"div16u_finish"}),
                         {"div16u_finish"})

    def test_non_shared_import_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-shared symbol 'api_slot_43'"):
            bmb.check_body_shared_imports(".import api_slot_43\n", {"div16u_finish"})

    def test_import_when_map_has_no_names_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-shared symbol"):
            bmb.check_body_shared_imports(".import div16u_finish\n", set())

    def test_commented_import_ignored(self):
        self.assertEqual(bmb.check_body_shared_imports(
            "; .import api_slot_43\n.import div16u_finish\n", {"div16u_finish"}),
            {"div16u_finish"})

    def test_invalid_import_token_rejected(self):
        with self.assertRaisesRegex(ValueError, "invalid symbol"):
            bmb.check_body_shared_imports(".import @local\n", {"div16u_finish"})


class TestLinkerPath(unittest.TestCase):
    """cc65-gated: the generated shared object resolves a body `.import`."""

    BANK0_CFG = """
MEMORY { ROM0: start = $E000, size = $2000, file = %O, fill = yes, fillval = $FF; }
SEGMENTS { CODE: load = ROM0, type = ro, start = $E000; }
"""
    BANK_CFG = """
MEMORY { ROM1: start = $C000, size = $2000, file = %O, fill = yes, fillval = $FF; }
SEGMENTS { CODE: load = ROM1, type = ro, start = $C000; }
"""

    @requires_cc65
    def test_import_resolves_via_generated_shared_object(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "bank0.cfg").write_text(self.BANK0_CFG)
            (d / "bank.cfg").write_text(self.BANK_CFG)
            (d / "bank0.s").write_text(
                '.setcpu "huc6280"\n.segment "CODE"\n.export div16u_finish\n'
                'div16u_finish:\n    rts\n')
            subprocess.run([ca65, str(d / "bank0.s"), "-o", str(d / "bank0.o")], check=True)
            subprocess.run([ld65, "-C", str(d / "bank0.cfg"), "-o", str(d / "bank0.bin"),
                            "-Ln", str(d / "bank0.lbl"), str(d / "bank0.o")], check=True)
            labels = bmb.parse_bank0_labels((d / "bank0.lbl").read_text())
            resolved = bmb.resolve_shared_routines(["div16u_finish"], labels, WINDOW)
            (d / "shared.s").write_text(bmb.render_shared_symbols_source(resolved))
            subprocess.run([ca65, str(d / "shared.s"), "-o", str(d / "shared.o"),
                            *[f"-D{n}=${a:04X}" for n, a in resolved.items()]], check=True)
            (d / "body.s").write_text(
                '.setcpu "huc6280"\n.segment "CODE"\n.import div16u_finish\n'
                '    jsr div16u_finish\n    rts\n')
            subprocess.run([ca65, str(d / "body.s"), "-o", str(d / "body.o")], check=True)
            subprocess.run([ld65, "-C", str(d / "bank.cfg"), "-o", str(d / "bank.bin"),
                            str(d / "body.o"), str(d / "shared.o")], check=True)
            bank = (d / "bank.bin").read_bytes()
            self.assertEqual(bank[:3], bytes([0x20, resolved["div16u_finish"] & 0xFF,
                                              resolved["div16u_finish"] >> 8]))


class TestVerifierNamedShared(unittest.TestCase):
    """cc65-gated: verify_multibank binds named routines to the linked bank0."""

    _tmp = None
    _out = None

    @classmethod
    def setUpClass(cls):
        if cc65_skip_reason() is not None:
            return
        cls._tmp = tempfile.mkdtemp(prefix="shared-sym-")
        cls._out = Path(cls._tmp) / "mb"
        bmb.run_profile(cls._out, "debug")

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
        data = (out / "dev-multibank-experimental-not-compatible.pce").read_bytes()
        dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
        overridden = set(json.loads((out / "manifest.json").read_text())["overridden_slots"])
        extra = {}
        for p in sorted(out.glob("bank*.bin")):
            n = int(p.stem.replace("bank", ""))
            if n == 0:
                continue
            extra[n] = (p.read_bytes(), parse_dbg((out / f"bank{n}.dbg").read_text(encoding="utf-8")))
        return bank0, data, dbg, overridden, extra

    def _resolved(self):
        labels = bmb.parse_bank0_labels((self._out / "dev.lbl").read_text(encoding="utf-8"))
        return bmb.resolve_shared_routines(["div16u_finish"], labels, WINDOW)

    @requires_cc65
    def test_named_map_with_resolved_address_accepts(self):
        bank0, data, dbg, overridden, extra = self._parts()
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            self.assertIsNone(bmb.verify_multibank(
                bank0, data, dbg, overridden, extra_banks=extra, map_path=p,
                shared_resolved=self._resolved()))
        finally:
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_named_map_without_resolution_rejected(self):
        bank0, data, dbg, overridden, extra = self._parts()
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "require addresses resolved"):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra, map_path=p)
        finally:
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_resolved_name_set_mismatch_rejected(self):
        bank0, data, dbg, overridden, extra = self._parts()
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "do not match the map names"):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra,
                                     map_path=p, shared_resolved={})
        finally:
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_resolved_address_outside_bank0_window_rejected(self):
        bank0, data, dbg, overridden, extra = self._parts()
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "outside the.*bank0 window"):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra,
                                     map_path=p, shared_resolved={"div16u_finish": 0xC000})
        finally:
            p.unlink(missing_ok=True)

    @requires_cc65
    def test_resolved_address_not_linked_code_rejected(self):
        bank0, data, dbg, overridden, extra = self._parts()
        p = _write_map(lambda m: m.__setitem__("shared_routines", {"bank0": ["div16u_finish"]}))
        try:
            with self.assertRaisesRegex(ValueError, "not linked bank0 code"):
                bmb.verify_multibank(bank0, data, dbg, overridden, extra_banks=extra,
                                     map_path=p, shared_resolved={"div16u_finish": 0xE900})
        finally:
            p.unlink(missing_ok=True)


class TestImportHygiene(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import tests.host.test_1020_shared_routine_symbols as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)


if __name__ == "__main__":
    unittest.main()
