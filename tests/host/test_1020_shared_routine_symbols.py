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
from unittest import mock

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

    def test_trailing_newline_name_rejected(self):
        # `$` matches before a final newline, so a prefix match would accept a
        # name that injects a second line into the generated `.export`.
        with self.assertRaisesRegex(ValueError, "not a ca65 global identifier"):
            bmb.resolve_shared_routines(["div16u_finish\n"], {"div16u_finish": 0xE100}, WINDOW)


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

    def test_importzp_non_shared_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-shared symbol 'api_slot_43'"):
            bmb.check_body_shared_imports(".importzp api_slot_43\n", {"div16u_finish"})

    def test_labeled_import_non_shared_rejected(self):
        with self.assertRaisesRegex(ValueError, "non-shared symbol 'api_slot_43'"):
            bmb.check_body_shared_imports("lbl: .import api_slot_43\n", {"div16u_finish"})

    def test_include_is_not_covered_by_the_source_check(self):
        # Documented limit: the source scan cannot see an included file. The
        # linked-map gate (check_bank_linked_imports) is what closes this.
        self.assertEqual(bmb.check_body_shared_imports('.include "evil.s"\n', set()), set())


_EXPORTS = """Exports list by name:
---------------------
{exports}

Exports list by value:
----------------------
{exports}

Imports list:
-------------
{imports}
"""


def _map(exports, imports):
    return _EXPORTS.format(exports=exports, imports=imports)


class TestLd65MapParsing(unittest.TestCase):
    def test_exports_by_name(self):
        text = _map("div16u_finish             00E000 REA    ", "")
        self.assertEqual(bmb.parse_ld65_map_exports(text), {"div16u_finish": 0xE000})

    def test_two_exports_on_one_line(self):
        # ld65 PrintExportMap prints two entries per line (40 columns each).
        text = _map("bar                       00E001 LA    "
                    "baz                       00E002 LA    ", "")
        self.assertEqual(bmb.parse_ld65_map_exports(text),
                         {"bar": 0xE001, "baz": 0xE002})

    def test_second_export_address_must_match_bank0_labels(self):
        text = _map("bar                       00E001 LA    "
                    "baz                       00E002 LA    ", "")
        with self.assertRaisesRegex(ValueError, "baz.*not the bank0 address"):
            bmb.parse_ld65_map_exports(text, {"baz": 0xE003})

    def test_incomplete_second_export_entry_rejected(self):
        for line in ("bar 00E001 LA    baz", "bar 00E001 LA    baz 00E002"):
            with self.assertRaisesRegex(ValueError, "incomplete second export entry"):
                bmb.parse_ld65_map_exports(_map(line, ""))

    def test_malformed_second_export_address_rejected(self):
        with self.assertRaisesRegex(ValueError, "malformed ld65 map export address"):
            bmb.parse_ld65_map_exports(_map("bar 00E001 LA    baz 00E00G LA", ""))

    def test_malformed_second_export_flags_rejected(self):
        with self.assertRaisesRegex(ValueError, "malformed ld65 map export flags"):
            bmb.parse_ld65_map_exports(_map("bar 00E001 LA    baz 00E002 QQ", ""))

    def test_contradictory_second_export_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate ld65 map export"):
            bmb.parse_ld65_map_exports(_map("bar 00E001 LA    bar 00E002 LA", ""))
    def test_imports_with_defining_module(self):
        text = _map("", "div16u_finish (shared.o):\n    body.o                    body.s:3")
        self.assertEqual(bmb.parse_ld65_map_imports(text),
                         {"div16u_finish": {"defined_by": "shared.o",
                                             "importers": ["body.o"]}})

    def test_missing_sections_rejected(self):
        with self.assertRaisesRegex(ValueError, "no `Exports list by name` section"):
            bmb.parse_ld65_map_exports("Imports list:\n-------------")
        with self.assertRaisesRegex(ValueError, "no `Imports list` section"):
            bmb.parse_ld65_map_imports("Exports list by name:\n---------------------")

    def test_contradictory_export_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate ld65 map export"):
            bmb.parse_ld65_map_exports(
                _map("r 00E000 REA\nr 00C010 REA", ""))


class TestLinkedImports(unittest.TestCase):
    """The authoritative gate: it reads the linked map, not the source text."""

    RESOLVED = {"div16u_finish": 0xE000}

    def test_shared_import_accepted(self):
        text = _map("div16u_finish             00E000 REA    ",
                    "div16u_finish (bank0_shared.o):\n    body.o  body.s:3")
        self.assertEqual(bmb.check_bank_linked_imports(text, set(self.RESOLVED), self.RESOLVED),
                         {"div16u_finish"})

    def test_no_imports_accepted(self):
        self.assertEqual(bmb.check_bank_linked_imports(_map("", ""), set(), {}), set())

    def test_non_shared_import_rejected(self):
        # e.g. `.importzp`/`.include`/macro smuggled the reference past the
        # source scan; the map still shows it.
        text = _map("api_slot_43               00C010 REA    ",
                    "api_slot_43 (slot_3F_bank1.o):\n    slot_34_bank1.o  slot_34.s:3")
        with self.assertRaisesRegex(ValueError, "non-shared symbol 'api_slot_43'"):
            bmb.check_bank_linked_imports(text, set(self.RESOLVED), self.RESOLVED)

    def test_shared_name_resolved_from_another_bank_object_rejected(self):
        # Same-bank object defines the allowed name: the map shows the real
        # definer, so the import cannot silently couple two bank bodies.
        text = _map("div16u_finish             00E000 REA    ",
                    "div16u_finish (slot_3F_bank1.o):\n    slot_34_bank1.o  slot_34.s:3")
        with self.assertRaisesRegex(ValueError, "not the bank0 shared-routine object"):
            bmb.check_bank_linked_imports(text, set(self.RESOLVED), self.RESOLVED)

    def test_name_address_correspondence_rejected(self):
        # R2: the name is right but the linked address is not the bank0 one.
        text = _map("div16u_finish             00C010 REA    ",
                    "div16u_finish (bank0_shared.o):\n    body.o  body.s:3")
        with self.assertRaisesRegex(ValueError, "not the bank0 address"):
            bmb.check_bank_linked_imports(text, set(self.RESOLVED), self.RESOLVED)

    def test_allowed_and_resolved_disagree_rejected(self):
        with self.assertRaisesRegex(ValueError, "disagree"):
            bmb.check_bank_linked_imports(_map("", ""), {"div16u_finish"}, {})


class TestLd65ErrorMapping(unittest.TestCase):
    """ld65 stderr is mapped to an actionable ValueError, not a raw traceback."""

    def _raise(self, stderr):
        err = subprocess.CalledProcessError(1, ["ld65"])
        err.stderr = stderr
        with mock.patch.object(bmb, "_bounded_run", side_effect=err):
            bmb._run_ld65_for_bank(["ld65"], 1)

    def test_overflow_mapped(self):
        with self.assertRaisesRegex(ValueError, "bank 1 overflow"):
            self._raise("ld65: Error: Memory area overflow in `ROM1', segment `CODE'")

    def test_duplicate_external_mapped(self):
        with self.assertRaisesRegex(ValueError, "bank 1 duplicate external definition"):
            self._raise("ld65: Error: Duplicate external identifier: `div16u_finish'")

    def test_unresolved_external_mapped(self):
        with self.assertRaisesRegex(ValueError, "bank 1 unresolved external"):
            self._raise("ld65: Error: Unresolved external `div16u_finish' referenced")

    def test_other_linker_error_not_rewritten(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self._raise("ld65: Error: Something else")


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
                            "-m", str(d / "bank.map"),
                            str(d / "body.o"), str(d / "shared.o")], check=True)
            bank = (d / "bank.bin").read_bytes()
            self.assertEqual(bank[:3], bytes([0x20, resolved["div16u_finish"] & 0xFF,
                                              resolved["div16u_finish"] >> 8]))
            # The linked map agrees with the bank0 label address (R2).
            self.assertEqual(
                bmb.check_bank_linked_imports((d / "bank.map").read_text(),
                                              set(resolved), resolved,
                                              shared_module="shared.o"),
                {"div16u_finish"})

    @requires_cc65
    def test_multiple_shared_routines_resolve_and_link(self):
        # Two shared routines force ld65's two-symbol-per-line export map; both
        # addresses must be parsed and checked against the bank0 label file.
        ca65, ld65 = executable("ca65"), executable("ld65")
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "bank0.cfg").write_text(self.BANK0_CFG)
            (d / "bank.cfg").write_text(self.BANK_CFG)
            (d / "bank0.s").write_text(
                '.setcpu "huc6280"\n.segment "CODE"\n'
                '.export div16u_finish, mul8u_finish\n'
                'div16u_finish:\n    rts\nmul8u_finish:\n    rts\n')
            subprocess.run([ca65, str(d / "bank0.s"), "-o", str(d / "bank0.o")], check=True)
            subprocess.run([ld65, "-C", str(d / "bank0.cfg"), "-o", str(d / "bank0.bin"),
                            "-Ln", str(d / "bank0.lbl"), str(d / "bank0.o")], check=True)
            labels = bmb.parse_bank0_labels((d / "bank0.lbl").read_text())
            resolved = bmb.resolve_shared_routines(
                ["div16u_finish", "mul8u_finish"], labels, WINDOW)
            self.assertEqual(len(set(resolved.values())), 2)
            (d / "shared.s").write_text(bmb.render_shared_symbols_source(resolved))
            subprocess.run([ca65, str(d / "shared.s"), "-o", str(d / "shared.o"),
                            *[f"-D{n}=${a:04X}" for n, a in resolved.items()]], check=True)
            (d / "body.s").write_text(
                '.setcpu "huc6280"\n.segment "CODE"\n'
                '.import div16u_finish, mul8u_finish\n'
                '    jsr div16u_finish\n    jsr mul8u_finish\n    rts\n')
            subprocess.run([ca65, str(d / "body.s"), "-o", str(d / "body.o")], check=True)
            subprocess.run([ld65, "-C", str(d / "bank.cfg"), "-o", str(d / "bank.bin"),
                            "-m", str(d / "bank.map"),
                            str(d / "body.o"), str(d / "shared.o")], check=True)
            map_text = (d / "bank.map").read_text()
            exports = bmb.parse_ld65_map_exports(map_text, resolved)
            for name, address in resolved.items():
                self.assertEqual(exports[name], address)
            self.assertEqual(
                bmb.check_bank_linked_imports(map_text, set(resolved), resolved,
                                              shared_module="shared.o"),
                set(resolved))

    @requires_cc65
    def test_definer_module_is_ld65_object_basename(self):
        # PrintImportMap() prints GetObjFileName(), i.e. GetModule(Name), and
        # FindName() strips the directory: the map never contains the path.
        # Match the definer on that ld65 module name (basename), not on argv.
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
            # Link the shared object by absolute path: ld65 still reports its basename.
            subprocess.run([ld65, "-C", str(d / "bank.cfg"), "-o", str(d / "bank.bin"),
                            "-m", str(d / "bank.map"),
                            str(d / "body.o"), str(d / "shared.o")], check=True)
            map_text = (d / "bank.map").read_text()
            self.assertEqual(
                bmb.parse_ld65_map_imports(map_text)["div16u_finish"]["defined_by"],
                "shared.o")
            self.assertEqual(
                bmb.check_bank_linked_imports(map_text, set(resolved), resolved,
                                              shared_module=str(d / "shared.o")),
                {"div16u_finish"})
            with self.assertRaisesRegex(ValueError, "not the bank0 shared-routine object"):
                bmb.check_bank_linked_imports(map_text, set(resolved), resolved,
                                              shared_module="other.o")

    @requires_cc65
    def test_include_bypass_rejected_by_linked_map(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "bank.cfg").write_text(self.BANK_CFG)
            (d / "zp.s").write_text('.setcpu "huc6280"\n.exportzp evil\nevil = $10\n')
            (d / "zp.inc").write_text('.importzp evil\n')
            body_text = ('.setcpu "huc6280"\n.segment "CODE"\n'
                         '.include "zp.inc"\n    lda evil\n    rts\n')
            (d / "body.s").write_text(body_text)
            subprocess.run([ca65, str(d / "zp.s"), "-o", str(d / "zp.o")], check=True)
            subprocess.run([ca65, str(d / "body.s"), "-o", str(d / "body.o")], check=True)
            subprocess.run([ld65, "-C", str(d / "bank.cfg"), "-o", str(d / "bank.bin"),
                            "-m", str(d / "bank.map"),
                            str(d / "body.o"), str(d / "zp.o")], check=True)
            # RED: the source scan cannot see an import inside `.include`.
            self.assertEqual(bmb.check_body_shared_imports(body_text, {"div16u_finish"}), set())
            # GREEN: the assembled object's import is in the linked map.
            map_text = (d / "bank.map").read_text()
            self.assertEqual(bmb.parse_ld65_map_imports(map_text)["evil"]["defined_by"], "zp.o")
            with self.assertRaisesRegex(ValueError, "non-shared symbol 'evil'"):
                bmb.check_bank_linked_imports(map_text, {"div16u_finish"},
                                              {"div16u_finish": 0xE000})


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
