"""Lane D: explicit data-only bank declaration (no API body). Refs #1020.

Host-only unit tests for the multibank ledger, builder and structural
verifier. A data-only bank is a *declared* bank entry with an explicit
data role and a declared data source. It is not "any empty bank":
undeclared banks stay rejected exactly as before.

The RED cases below fail before the data-only representation exists and
must stay green afterwards. Explicit ValueError checks only, so the
gates survive ``python -O``.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402

DATA_BANK = 7
DATA_SOURCE = f"src/bank{DATA_BANK}/data_logo.s"


def _dev_map():
    return json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))


def _exp_map():
    return json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


def _write_map(map_dict):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(map_dict, tmp)
    tmp.close()
    return Path(tmp.name)


def _data_bank(source=DATA_SOURCE, window="0xC000-0xDFFF", mpr=6):
    return {"role": "data_only", "window": window, "mpr": mpr, "source": source}


class TestDataOnlyBankLedger(unittest.TestCase):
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

    def test_declared_data_only_bank_accepted(self):
        ledger = self._load(lambda m: m["banks"].__setitem__(
            str(DATA_BANK), _data_bank()))
        self.assertEqual(ledger["data_banks"], {DATA_BANK: DATA_SOURCE})
        self.assertEqual(ledger["banks"][DATA_BANK]["role"], "data_only")

    def test_experimental_map_accepts_data_bank(self):
        ledger = self._load(lambda m: m["banks"].__setitem__(
            str(DATA_BANK), _data_bank()), map_dict=_exp_map())
        self.assertIn(DATA_BANK, ledger["data_banks"])

    def test_data_bank_without_source_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(DATA_BANK), {"role": "data_only",
                                 "window": "0xC000-0xDFFF", "mpr": 6}))

    def test_non_data_bank_with_source_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"]["1"].__setitem__("source", DATA_SOURCE))

    def test_data_bank_zero_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                "0", {"role": "data_only", "window": "0xE000-0xFFFF", "mpr": 7,
                      "source": "src/bank0/data_logo.s"}))

    def test_data_source_for_other_bank_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(DATA_BANK), _data_bank(source="src/bank8/data_logo.s")))

    def test_data_source_naming_rejected(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(DATA_BANK), _data_bank(source=f"src/bank{DATA_BANK}/logo.s")))

    def test_duplicate_bank_numbers_rejected(self):
        # "07" and "7" are the same physical bank; the second declaration is a duplicate.
        def mutate(m):
            m["banks"][str(DATA_BANK)] = _data_bank()
            m["banks"][f"0{DATA_BANK}"] = _data_bank()
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_data_bank_window_boundary_rejected(self):
        # One byte short of the 8 KiB window.
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(DATA_BANK), _data_bank(window="0xC000-0xDFFE")))

    def test_data_bank_cannot_be_bank0_window(self):
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                str(DATA_BANK), _data_bank(window="0xE000-0xFFFF", mpr=7)))

    def test_slot_collision_with_data_bank_rejected(self):
        # Bank1 already owns slot $3F; declaring it data-only collides.
        with self.assertRaises(ValueError):
            self._load(lambda m: m["banks"].__setitem__(
                "1", _data_bank(source="src/bank1/data_logo.s")))

    def test_slot_may_not_target_data_bank(self):
        def mutate(m):
            m["banks"][str(DATA_BANK)] = _data_bank()
            m["slots"]["3F"]["bank"] = DATA_BANK
            m["slots"]["3F"]["body"] = f"bank{DATA_BANK}"
        with self.assertRaises(ValueError):
            self._load(mutate)

    def test_verify_multibank_map_accepts_declared_data_bank(self):
        from build_multibank_experimental import verify_multibank_map
        m = _exp_map()
        m["banks"][str(DATA_BANK)] = _data_bank()
        self.assertEqual(verify_multibank_map(m), m)

    def test_verify_multibank_map_rejects_slot_collision(self):
        from build_multibank_experimental import verify_multibank_map
        m = _exp_map()
        m["banks"]["1"] = _data_bank(source="src/bank1/data_logo.s")
        with self.assertRaises(ValueError):
            verify_multibank_map(m)

    def test_slot_dispatcher_may_not_target_data_bank(self):
        # D2: the dispatcher field is an execution-target reference.
        from build_multibank_experimental import verify_multibank_map
        m = _exp_map()
        m["banks"][str(DATA_BANK)] = _data_bank()
        m["slots"]["3F"]["dispatcher"] = f"bank{DATA_BANK}"
        with self.assertRaises(ValueError):
            verify_multibank_map(m)

    def test_data_bank_may_not_be_shared_routine(self):
        # D2: a shared routine is an executable entry reference.
        from build_multibank_experimental import load_multibank_map
        m = _exp_map()
        m["banks"][str(DATA_BANK)] = _data_bank()
        m["shared_routines"][f"bank{DATA_BANK}"] = ["data_entry"]
        p = _write_map(m)
        try:
            with self.assertRaises(ValueError):
                load_multibank_map(p)
        finally:
            p.unlink(missing_ok=True)

    def test_strict_loader_rejects_malformed_target_refs(self):
        # D3: verify_multibank_map's normalization `continue` is not the
        # authoritative gate; the strict loader must reject these maps.
        from build_multibank_experimental import load_multibank_map
        for field in ("bank", "dispatcher", "body"):
            with self.subTest(field=field):
                m = _exp_map()
                m["banks"][str(DATA_BANK)] = _data_bank()
                m["slots"]["3F"][field] = f"bank{DATA_BANK}x"
                p = _write_map(m)
                try:
                    with self.assertRaises(ValueError):
                        load_multibank_map(p)
                finally:
                    p.unlink(missing_ok=True)

    def test_promotion_gate_blocks_map_the_verifier_skips(self):
        # D3 reachability: verify_multibank_map accepts a malformed target ref
        # (it cannot normalize it), but the promotion gate requires the caller
        # map to equal the canonical map, so no invalid declaration reaches
        # promotion. The strict loader is what produced that canonical map.
        from multibank_promotion_gate import assess_promotion
        m = _exp_map()
        m["banks"][str(DATA_BANK)] = _data_bank()
        m["slots"]["3F"]["body"] = f"bank{DATA_BANK}x"
        result = assess_promotion({}, m)
        self.assertFalse(result["ready"])
        self.assertTrue(any("caller map differs from canonical" in b
                            for b in result["blockers"]), result["blockers"])


class TestDataOnlyBankBuild(unittest.TestCase):
    """Builder + verify_multibank path (needs cc65)."""

    def _make_root(self, data_asm=".byte $11, $22, $33, $44\n",
                   cfg_start=0xC000, segment_start=None, segment="DATA"):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        root = Path(tmp) / "root"
        (root / "src" / "trampoline").mkdir(parents=True)
        (root / "src" / "bank1").mkdir(parents=True)
        (root / "src" / f"bank{DATA_BANK}").mkdir(parents=True)
        (root / "spec").mkdir(parents=True)
        (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                    root / "tests" / "integration" / "ipl_loader_rom.s")
        for rel in ("src/boot.s", "src/bank0.cfg", "src/bank1.cfg",
                    "src/bank1/slot_3F_bank1.s",
                    "src/trampoline/multibank_dispatcher.s",
                    "src/trampoline/far_call.inc"):
            shutil.copy2(ROOT / rel, root / rel)
        # Explicit data segment: the bank cfg is the placement contract, so a
        # data unit cannot silently reuse an API body cfg.
        seg_start = cfg_start if segment_start is None else segment_start
        (root / "src" / f"bank{DATA_BANK}.cfg").write_text(
            "MEMORY {\n"
            f"    ROM1: start = ${cfg_start:04X}, size = $2000, file = %O, fill = yes, fillval = $FF;\n"
            "}\nSEGMENTS {\n"
            f"    {segment}: load = ROM1, type = ro, start = ${seg_start:04X};\n"
            "}\n", encoding="utf-8")
        (root / "src" / f"bank{DATA_BANK}" / "data_logo.s").write_text(
            f'.setcpu "huc6280"\n.segment "{segment}"\n' + data_asm, encoding="utf-8")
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
                str(DATA_BANK): _data_bank(),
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
    def test_data_bank_builds_and_verifies(self):
        root = self._make_root()
        target = self._build(root)
        data = Path(target).read_bytes()
        bank = data[DATA_BANK * 8192:(DATA_BANK + 1) * 8192]
        self.assertEqual(bank[:4], bytes([0x11, 0x22, 0x33, 0x44]))
        manifest = json.loads((Path(target).parent / "manifest.json").read_text())
        self.assertIn(f"bank{DATA_BANK}_sha256", manifest)
        # Data-only bank is never an API slot: existing slot set is unchanged.
        self.assertEqual(manifest["overridden_slots"], [0x3F])

    @requires_cc65
    def test_data_bank_linked_outside_declared_window_rejected(self):
        # D1: a cfg linking the bank at $A000 while the map declares
        # $C000-$DFFF still produces an 8 KiB physical image; the linked
        # address, not just the byte count, must be validated.
        root = self._make_root(cfg_start=0xA000)
        with self.assertRaisesRegex(ValueError, "outside declared window"):
            self._build(root)

    @requires_cc65
    def test_data_bank_linked_below_window_base_rejected(self):
        # The file offset maps onto the window from its base; a segment placed
        # higher would be image-shifted even though it is inside the window.
        root = self._make_root(cfg_start=0xC000, segment_start=0xC100)
        with self.assertRaisesRegex(ValueError, "window base"):
            self._build(root)

    @requires_cc65
    def test_data_bank_instruction_span_rejected(self):
        # Structural content check from ld65 spans, not a disassembler: an
        # assembled instruction in the data bank is refused.
        root = self._make_root(data_asm="    lda #1\n")
        with self.assertRaisesRegex(ValueError, "instruction span"):
            self._build(root)

    @requires_cc65
    def test_capacity_overflow_rejected(self):
        root = self._make_root(data_asm=".res 9000, $AA\n")
        with self.assertRaisesRegex(ValueError, "overflow"):
            self._build(root)

    @requires_cc65
    def test_undeclared_data_bank_image_rejected(self):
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
            # API bank present, declared data bank missing.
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
        data_dbg = parse_dbg((out / f"bank{DATA_BANK}.dbg").read_text())
        data_bank = data[DATA_BANK * 8192:(DATA_BANK + 1) * 8192]
        with self.assertRaises(ValueError):
            # Data bank present, API body bank missing: must still be refused.
            verify_multibank(bank0, data, dbg, {0x3F},
                             extra_banks={DATA_BANK: (data_bank, data_dbg)},
                             map_path=root / "spec" / "multibank_map.json")


if __name__ == "__main__":
    unittest.main()
