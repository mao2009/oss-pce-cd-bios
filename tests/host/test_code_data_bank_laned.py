"""Lane B: explicit code+data bank declaration (non-API executable entry). Refs #1266.

Host-only unit tests for the multibank ledger, builder and structural
verifier. A code+data bank is a *declared* bank entry carrying both a code
source and a data source plus declared execution entry names. It is distinct
from an API body bank (no API slot/dispatcher/body semantics) and from a
data-only bank (which may carry no executable code).

The RED cases below fail before the code+data representation exists and
must stay green afterwards. Explicit ValueError checks only, so the gates
survive ``python -O``.
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

BANK = 7
CODE_SOURCE = f"src/bank{BANK}/code_logo.s"
DATA_SOURCE = f"src/bank{BANK}/data_logo.s"
ENTRY = "logo_entry"


def _dev_map():
    return json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))


def _exp_map():
    return json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


def _write_map(map_dict):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(map_dict, tmp)
    tmp.close()
    return Path(tmp.name)


def _code_data_bank(code=CODE_SOURCE, data=DATA_SOURCE, entries=(ENTRY,),
                    window="0xC000-0xDFFF", mpr=6):
    spec = {"role": "code_data", "window": window, "mpr": mpr,
            "sources": {"code": code, "data": data}}
    if entries is not None:
        spec["entries"] = list(entries)
    return spec


class TestCodeDataBankLedger(unittest.TestCase):
    """Map declaration rules (pure ledger, no cc65)."""

    def _load(self, mutations, map_dict=None):
        from build_multibank_experimental import load_multibank_map
        m = map_dict if map_dict is not None else _dev_map()
        mutations(m)
        p = _write_map(m)
        try:
            return load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_declared_code_data_bank_accepted(self):
        ledger = self._load(lambda m: m["banks"].__setitem__(str(BANK), _code_data_bank()))
        # The real DEV map may declare other code+data banks (bank2 $03
        # CD_READ); this asserts the synthetic bank's normalised entry.
        self.assertEqual(ledger["code_data_banks"][BANK],
                         {"code": CODE_SOURCE, "data": DATA_SOURCE,
                          "entries": (ENTRY,)})
        self.assertEqual(ledger["banks"][BANK]["role"], "code_data")
        self.assertNotIn(BANK, ledger["data_banks"])

    def test_experimental_map_accepts_code_data_bank(self):
        ledger = self._load(lambda m: m["banks"].__setitem__(str(BANK), _code_data_bank()),
                            map_dict=_exp_map())
        self.assertIn(BANK, ledger["code_data_banks"])

    def test_code_data_bank_without_sources_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), {"role": "code_data", "window": "0xC000-0xDFFF",
                            "mpr": 6, "entries": [ENTRY]}))

    def test_code_data_bank_without_entries_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(entries=None)))

    def test_code_data_bank_empty_entries_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(entries=())))

    def test_code_data_bank_entry_name_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(entries=("0xC000",))))

    def test_code_data_bank_duplicate_entry_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(entries=(ENTRY, ENTRY))))

    def test_code_data_bank_zero_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                "0", {"role": "code_data", "window": "0xE000-0xFFFF", "mpr": 7,
                      "sources": {"code": "src/bank0/code_logo.s",
                                  "data": "src/bank0/data_logo.s"},
                      "entries": [ENTRY]}))

    def test_code_source_for_other_bank_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(code=f"src/bank{BANK + 1}/code_logo.s")))

    def test_code_source_naming_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(code=f"src/bank{BANK}/logo.s")))

    def test_data_source_naming_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(data=f"src/bank{BANK}/logo.s")))

    def test_code_and_data_same_source_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(data=CODE_SOURCE)))

    def test_non_code_data_bank_with_sources_rejected(self):
        def mutate(m):
            m["banks"]["1"]["sources"] = {"code": "src/bank1/code_x.s",
                                         "data": "src/bank1/data_x.s"}
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_data_only_bank_with_code_sources_rejected(self):
        # The data-only contract is not relaxed: code+data fields are refused.
        def mutate(m):
            m["banks"][str(BANK)] = {"role": "data_only", "window": "0xC000-0xDFFF",
                                     "mpr": 6, "source": DATA_SOURCE,
                                     "sources": {"code": CODE_SOURCE, "data": DATA_SOURCE},
                                     "entries": [ENTRY]}
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_duplicate_bank_numbers_rejected(self):
        # "07" and "7" are the same physical bank; the second declaration is a duplicate.
        def mutate(m):
            m["banks"][str(BANK)] = _code_data_bank()
            m["banks"][f"0{BANK}"] = _code_data_bank()
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_code_data_bank_window_boundary_rejected(self):
        # One byte short of the 8 KiB window.
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(BANK), _code_data_bank(window="0xC000-0xDFFE")))

    def test_slot_collision_with_code_data_bank_rejected(self):
        # Bank1 already owns slot $3F; declaring it code+data collides.
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                "1", _code_data_bank(code="src/bank1/code_logo.s",
                                     data="src/bank1/data_logo.s")))

    def test_slot_may_not_target_code_data_bank(self):
        def mutate(m):
            m["banks"][str(BANK)] = _code_data_bank()
            m["slots"]["3F"]["bank"] = BANK
            m["slots"]["3F"]["body"] = f"bank{BANK}"
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_slot_dispatcher_may_not_target_code_data_bank(self):
        def mutate(m):
            m["banks"][str(BANK)] = _code_data_bank()
            m["slots"]["3F"]["dispatcher"] = f"bank{BANK}"
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_code_data_bank_may_not_be_shared_routine(self):
        m = _exp_map()
        m["banks"][str(BANK)] = _code_data_bank()
        m["shared_routines"][f"bank{BANK}"] = [ENTRY]
        p = _write_map(m)
        try:
            from build_multibank_experimental import load_multibank_map
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_verify_multibank_map_accepts_code_data_bank(self):
        from build_multibank_experimental import verify_multibank_map
        m = _exp_map()
        m["banks"][str(BANK)] = _code_data_bank()
        self.assertEqual(verify_multibank_map(m), m)

    def test_verify_multibank_map_rejects_slot_collision(self):
        from build_multibank_experimental import verify_multibank_map
        m = _exp_map()
        m["banks"]["1"] = _code_data_bank(code="src/bank1/code_logo.s",
                                          data="src/bank1/data_logo.s")
        with self.assertRaises(ValueError):
            verify_multibank_map(m)

    def test_g5_bank0_only_contract_unchanged(self):
        # G5 stays bank0-only: a code+data bank can never be bank0 and can never
        # be an API slot/dispatcher target, so a G5 image has no path into it.
        # The safe path is omission/refusal, not execution of $FF padding.
        import build_rom
        build_rom.validate_g5_build_contract(excluded_slots=set())
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                "0", {"role": "code_data", "window": "0xE000-0xFFFF", "mpr": 7,
                      "sources": {"code": "src/bank0/code_logo.s",
                                  "data": "src/bank0/data_logo.s"},
                      "entries": [ENTRY]}))

    def test_promotion_gate_keeps_rejects_for_code_data_map(self):
        from multibank_promotion_gate import assess_promotion
        m = _exp_map()
        m["banks"][str(BANK)] = _code_data_bank()
        result = assess_promotion({}, m)
        self.assertFalse(result["ready"])
        self.assertTrue(any("caller map differs from canonical" in b
                            for b in result["blockers"]), result["blockers"])
        self.assertTrue(any(f"bank{BANK}_sha256" in b for b in result["blockers"]),
                        result["blockers"])


class TestCodeDataBankExtents(unittest.TestCase):
    """Direct logical-address checks on linked extents (no cc65)."""

    def _dbg(self, data_start=0xC800):
        return {
            'mod': [{'id': '0', 'name': 'bank7_code_logo.o', 'file': '0'},
                    {'id': '1', 'name': 'bank7_data_logo.o', 'file': '1'}],
            'file': [{'id': '0', 'name': 'code_logo.s', 'mod': '0'},
                     {'id': '1', 'name': 'data_logo.s', 'mod': '1'}],
            'seg': [{'id': '0', 'name': 'CODE', 'start': '0xC000', 'size': '2', 'ooffs': '0',
                     'oname': 'bank7.bin'},
                    {'id': '1', 'name': 'DATA', 'start': hex(data_start), 'size': '4',
                     'ooffs': str(data_start - 0xC000), 'oname': 'bank7.bin'}],
            'span': [{'id': '0', 'seg': '0', 'start': '0', 'size': '2'},
                     {'id': '1', 'seg': '1', 'start': '0', 'size': '4', 'type': '0'}],
            'line': [{'id': '0', 'file': '0', 'line': '1', 'span': '0'},
                     {'id': '1', 'file': '1', 'line': '1', 'span': '1'}],
            'sym': [{'name': ENTRY, 'val': '0xC000', 'type': 'lab', 'seg': '0'}],
        }

    def test_data_extent_outside_window_rejected(self):
        from build_multibank_experimental import _verify_code_data_bank
        banks = {BANK: {'window_start': 0xC000, 'window_end': 0xE000}}
        with self.assertRaisesRegex(ValueError, "outside declared window|outside .* bank image|logical-physical mapping"):
            _verify_code_data_bank(BANK, self._dbg(data_start=0xE000), banks,
                                    CODE_SOURCE, DATA_SOURCE, (ENTRY,), {})

    def test_code_and_data_extents_accepted(self):
        from build_multibank_experimental import _verify_code_data_bank
        banks = {BANK: {'window_start': 0xC000, 'window_end': 0xE000}}
        _verify_code_data_bank(BANK, self._dbg(), banks,
                               CODE_SOURCE, DATA_SOURCE, (ENTRY,), {})

    def _import_map(self, definer_module):
        return (
            "Exports list by name:\n"
            "---------------------\n"
            "logo_data                 00C100 RLA    \n"
            "\n"
            "Imports list:\n"
            "-------------\n"
            f"logo_data ({definer_module}):\n"
            "    bank7_code_logo.o         code_logo.s:3\n"
        )

    def _import_dbg(self):
        return {
            'mod': [{'id': '0', 'name': 'bank7_code_logo.o', 'file': '0'},
                    {'id': '1', 'name': 'bank7_data_logo.o', 'file': '1'}],
            'file': [{'id': '0', 'name': 'code_logo.s', 'mod': '0'},
                     {'id': '1', 'name': 'data_logo.s', 'mod': '1'}],
            'seg': [{'id': '0', 'name': 'CODE', 'start': '0xC000', 'size': '0x0004'},
                    {'id': '1', 'name': 'DATA', 'start': '0xC100', 'size': '0x0004'}],
            'span': [{'id': '0', 'seg': '0', 'start': '0', 'size': '4'},
                     {'id': '1', 'seg': '1', 'start': '0', 'size': '4', 'type': '0'}],
            'line': [{'id': '0', 'file': '0', 'line': '1', 'span': '0'},
                     {'id': '1', 'file': '1', 'line': '1', 'span': '1'}],
            'sym': [{'name': 'logo_data', 'val': '0xC100', 'type': 'lab', 'seg': '1'}],
        }

    def test_import_checker_accepts_declared_same_bank_reference(self):
        # CDB-4: code->data reference defined by the declared same-bank data object.
        from build_multibank_experimental import check_code_data_bank_linked_imports
        got = check_code_data_bank_linked_imports(
            self._import_map('bank7_data_logo.o'), BANK,
            CODE_SOURCE, DATA_SOURCE, (0xC000, 0xE000), self._import_dbg())
        self.assertEqual(got, {'logo_data'})

    def test_import_checker_rejects_external_definer(self):
        # CDB-4: external/shared/other-object definer is refused.
        from build_multibank_experimental import check_code_data_bank_linked_imports
        with self.assertRaisesRegex(ValueError, "not a declared same-bank"):
            check_code_data_bank_linked_imports(
                self._import_map('evil.o'), BANK,
                CODE_SOURCE, DATA_SOURCE, (0xC000, 0xE000), self._import_dbg())

    def test_import_checker_rejects_address_outside_window(self):
        # CDB-4: linked address must be inside the declared bank window.
        from build_multibank_experimental import check_code_data_bank_linked_imports
        dbg = self._import_dbg()
        dbg['sym'] = [{'name': 'logo_data', 'val': '0xE100', 'type': 'lab', 'seg': '1'}]
        map_text = self._import_map('bank7_data_logo.o').replace('00C100', '00E100')
        with self.assertRaisesRegex(ValueError, "outside declared window"):
            check_code_data_bank_linked_imports(
                map_text, BANK, CODE_SOURCE, DATA_SOURCE, (0xC000, 0xE000), dbg)


class TestCodeDataBankBuild(unittest.TestCase):
    """Builder + verify_multibank path (needs cc65)."""

    CODE = ('.setcpu "huc6280"\n.segment "CODE"\n'
            '.export logo_entry\nlogo_entry:\n    lda #1\n    rts\n')
    DATA = ('.setcpu "huc6280"\n.segment "DATA"\n'
            'logo_data:\n.byte $11, $22, $33, $44\n')

    def _make_root(self, code_asm=None, data_asm=None, cfg_start=0xC000,
                   code_start=None, data_start=None, entries=None,
                   window="0xC000-0xDFFF"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp) / "root"
        (root / "src" / "trampoline").mkdir(parents=True)
        (root / "src" / "bank1").mkdir(parents=True)
        (root / "src" / f"bank{BANK}").mkdir(parents=True)
        (root / "spec").mkdir(parents=True)
        (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                    root / "tests" / "integration" / "ipl_loader_rom.s")
        for rel in ("src/boot.s", "src/bank0.cfg", "src/bank1.cfg",
                    "src/bank1/slot_3F_bank1.s",
                    "src/trampoline/multibank_dispatcher.s",
                    "src/trampoline/far_call.inc"):
            shutil.copy2(ROOT / rel, root / rel)
        code_at = cfg_start if code_start is None else code_start
        data_at = code_at + 0x100 if data_start is None else data_start
        (root / "src" / f"bank{BANK}.cfg").write_text(
            "MEMORY {\n"
            f"    ROM1: start = ${cfg_start:04X}, size = $2000, file = %O, fill = yes, fillval = $FF;\n"
            "}\nSEGMENTS {\n"
            f"    CODE: load = ROM1, type = ro, start = ${code_at:04X};\n"
            f"    DATA: load = ROM1, type = ro, start = ${data_at:04X};\n"
            "}\n", encoding="utf-8")
        (root / "src" / f"bank{BANK}" / "code_logo.s").write_text(
            self.CODE if code_asm is None else code_asm, encoding="utf-8")
        (root / "src" / f"bank{BANK}" / "data_logo.s").write_text(
            self.DATA if data_asm is None else data_asm, encoding="utf-8")
        m = {
            "schema_version": 1,
            "profile": "multibank-experimental",
            "slots": {
                "3F": {"bank": 1, "dispatcher": "bank0", "body": "bank1",
                       "entry": "0xE0BD", "body_start": "0xC000"},
            },
            "banks": {
                "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                "1": {"role": "api_slot_3F", "window": "0xC000-0xDFFF", "mpr": 6},
                str(BANK): _code_data_bank(
                    entries=(ENTRY,) if entries is None else entries, window=window),
            },
            "shared_routines": {},
        }
        (root / "spec" / "multibank_map.json").write_text(json.dumps(m, indent=2),
                                                        encoding="utf-8")
        return root

    def _build(self, root, out_name="out"):
        from build_multibank_experimental import run_profile
        out = Path(root).parent / out_name
        return run_profile(out, "debug", root=Path(root),
                           map_path=Path(root) / "spec" / "multibank_map.json")

    @requires_cc65
    def test_code_data_bank_builds_and_verifies(self):
        root = self._make_root()
        target = self._build(root)
        data = Path(target).read_bytes()
        bank = data[BANK * 8192:(BANK + 1) * 8192]
        self.assertEqual(bank[0], 0xA9)  # lda #1 at the window base
        self.assertEqual(bank[0x100:0x104], bytes([0x11, 0x22, 0x33, 0x44]))
        manifest = json.loads((Path(target).parent / "manifest.json").read_text())
        self.assertIn(f"bank{BANK}_sha256", manifest)
        # Code+data bank is never an API slot: existing slot set is unchanged.
        self.assertEqual(manifest["overridden_slots"], [0x3F])

    @requires_cc65
    def test_code_data_bank_linked_outside_declared_window_rejected(self):
        # The linked logical address, not just the 8 KiB byte count, is checked.
        root = self._make_root(cfg_start=0xA000)
        with self.assertRaisesRegex(ValueError, "outside declared window|logical-physical mapping"):
            self._build(root)

    @requires_cc65
    def test_code_data_bank_linked_below_window_base_rejected(self):
        # A gap before the first linked byte breaks the file-offset mapping.
        root = self._make_root(code_start=0xC100, data_start=0xC800)
        with self.assertRaisesRegex(ValueError, "window base"):
            self._build(root)

    @requires_cc65
    def test_code_data_bank_reversed_memory_file_order_rejected(self):
        # CDB-3 case (1)+(3): two MEMORY regions in reversed output-file order keep
        # 8192 B total and valid logical extents/base, but code/data land at wrong
        # physical file offsets. Must be rejected (real ld65 negative fixture).
        root = self._make_root()
        (root / "src" / f"bank{BANK}.cfg").write_text(
            "MEMORY {\n"
            "    ROMA: start = $C100, size = $1F00, file = %O, fill = yes, fillval = $FF;\n"
            "    ROMB: start = $C000, size = $0100, file = %O, fill = yes, fillval = $FF;\n"
            "}\nSEGMENTS {\n"
            "    CODE: load = ROMA, type = ro;\n"
            "    DATA: load = ROMB, type = ro;\n"
            "}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "logical-physical mapping is not identity-mapped"):
            self._build(root)

    @requires_cc65
    def test_code_data_bank_load_run_mismatch_rejected(self):
        # CDB-3 case (2)+(3): CODE runs at $C000 but loads at $D000 (file offset
        # 0x1000); total is 8192 B and logical base is $C000, but the physical
        # bytes are at the wrong offset. Must be rejected (real ld65 negative).
        root = self._make_root()
        (root / "src" / f"bank{BANK}.cfg").write_text(
            "MEMORY {\n"
            "    PAD:  start = $C000, size = $1000, file = %O, fill = yes, fillval = $FF;\n"
            "    LOAD: start = $D000, size = $1000, file = %O, fill = yes, fillval = $FF;\n"
            "    RUN:  start = $C000, size = $1000, file = \"\";\n"
            "}\nSEGMENTS {\n"
            "    CODE: load = LOAD, type = ro, run = RUN;\n"
            "    DATA: load = PAD,  type = ro, start = $C800;\n"
            "}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "logical-physical mapping is not identity-mapped"):
            self._build(root)

    @requires_cc65
    def test_code_data_bank_same_bank_code_imports_data_label(self):
        # CDB-4: normal case where code imports an exported data label in the same
        # declared code+data bank (real ld65). Allowed only as a declared same-bank
        # code/data-object reference with verified linked address.
        root = self._make_root(
            code_asm=('.setcpu "huc6280"\n.segment "CODE"\n'
                      '.import logo_data\n'
                      '.export logo_entry\nlogo_entry:\n    lda logo_data\n    rts\n'),
            data_asm=('.setcpu "huc6280"\n.segment "DATA"\n'
                      '.export logo_data\n'
                      'logo_data:\n.byte $11, $22, $33, $44\n'))
        target = self._build(root)
        bank = Path(target).read_bytes()[BANK * 8192:(BANK + 1) * 8192]
        # lda abs $C100, rts (logo_data linked at $C100 by the declared layout)
        self.assertEqual(bank[0:4], bytes([0xAD, 0x00, 0xC1, 0x60]))
        self.assertEqual(bank[0x100:0x104], bytes([0x11, 0x22, 0x33, 0x44]))

    @requires_cc65
    def test_code_data_bank_external_import_still_rejected(self):
        # CDB-4: external/bank0 imports remain refused (self-contained bank).
        root = self._make_root(
            code_asm=('.setcpu "huc6280"\n.segment "CODE"\n'
                      '.import api_slot_3F\n'
                      '.export logo_entry\nlogo_entry:\n    jmp api_slot_3F\n'))
        with self.assertRaisesRegex(ValueError, "unresolved external|not a declared same-bank"):
            self._build(root)

    @requires_cc65
    def test_data_region_entry_rejected(self):
        root = self._make_root(entries=("logo_data",))
        with self.assertRaisesRegex(ValueError, "data-region entry"):
            self._build(root)

    @requires_cc65
    def test_entry_in_undeclared_bank_rejected(self):
        # api_slot_3F exists in bank1/bank0, not in the declared bank.
        root = self._make_root(entries=("api_slot_3F",))
        with self.assertRaisesRegex(ValueError, "not a linked label in this bank"):
            self._build(root)

    @requires_cc65
    def test_api_slot_symbol_collision_rejected(self):
        # A code label in the declared bank that reuses a bank0 API symbol.
        code = ('.setcpu "huc6280"\n.segment "CODE"\n'
                '.export api_slot_3F\napi_slot_3F:\n    lda #1\n    rts\n')
        root = self._make_root(code_asm=code, entries=("api_slot_3F",))
        with self.assertRaisesRegex(ValueError, "collides with a bank0"):
            self._build(root)

    @requires_cc65
    def test_entry_not_on_instruction_boundary_rejected(self):
        code = ('.setcpu "huc6280"\n.segment "CODE"\n'
                '.export logo_entry\nlogo_entry:\n    lda #1\n'
                'code_blob:\n.byte $EA\n')
        root = self._make_root(code_asm=code, entries=("code_blob",))
        with self.assertRaisesRegex(ValueError, "instruction boundary"):
            self._build(root)

    @requires_cc65
    def test_code_data_bank_instruction_in_data_source_rejected(self):
        root = self._make_root(data_asm='.segment "DATA"\n    lda #1\n')
        with self.assertRaisesRegex(ValueError, "data source contains an assembled instruction"):
            self._build(root)

    @requires_cc65
    def test_capacity_overflow_rejected(self):
        root = self._make_root(data_asm='.segment "DATA"\n.res 9000, $AA\n')
        with self.assertRaisesRegex(ValueError, "overflow"):
            self._build(root)

    @requires_cc65
    def test_undeclared_code_data_bank_image_rejected(self):
        from build_multibank_experimental import parse_dbg, verify_multibank
        root = self._make_root()
        target = self._build(root)
        out = Path(target).parent
        data = Path(target).read_bytes()
        bank0 = data[:8192]
        dbg = parse_dbg((out / "dev.dbg").read_text())
        api_dbg = parse_dbg((out / "bank1.dbg").read_text())
        api_bank = data[8192:16384]
        with self.assertRaises(ValueError):
            # API bank present, declared code+data bank missing.
            verify_multibank(bank0, data, dbg, {0x3F},
                             extra_banks={1: (api_bank, api_dbg)},
                             map_path=root / "spec" / "multibank_map.json")

    @requires_cc65
    def test_api_body_bank_verification_not_weakened(self):
        from build_multibank_experimental import parse_dbg, verify_multibank
        root = self._make_root()
        target = self._build(root)
        out = Path(target).parent
        data = Path(target).read_bytes()
        bank0 = data[:8192]
        dbg = parse_dbg((out / "dev.dbg").read_text())
        cd_dbg = parse_dbg((out / f"bank{BANK}.dbg").read_text())
        cd_bank = data[BANK * 8192:(BANK + 1) * 8192]
        with self.assertRaises(ValueError):
            # Code+data bank present, API body bank missing: must still be refused.
            verify_multibank(bank0, data, dbg, {0x3F},
                             extra_banks={BANK: (cd_bank, cd_dbg)},
                             map_path=root / "spec" / "multibank_map.json")

    @requires_cc65
    def test_provenance_and_bank_sha_binding(self):
        from multibank_link import verify_bank_sha_bindings
        root = self._make_root()
        target = self._build(root)
        manifest = json.loads((Path(target).parent / "manifest.json").read_text())
        inputs = manifest["multibank_inputs_sha256"]
        self.assertIn(CODE_SOURCE, inputs)
        self.assertIn(DATA_SOURCE, inputs)
        self.assertIn(f"bank{BANK}_sha256", manifest)
        map_dict = json.loads((root / "spec" / "multibank_map.json").read_text())
        image = Path(target).read_bytes()
        bound = verify_bank_sha_bindings(image, manifest, map_dict)
        self.assertIn(f"bank{BANK}_sha256", bound)
        tampered = dict(manifest)
        tampered[f"bank{BANK}_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            verify_bank_sha_bindings(image, tampered, map_dict)


if __name__ == "__main__":
    unittest.main()
