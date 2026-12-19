"""R39-B01: assemble_api_objects() must use strict normal-dev map loader (fail-closed).

Covers R38-B01: no independent JSON parse / no silent empty-map fallback.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import tools.build_rom as build_rom


def _make_root(tmp: str) -> Path:
    root = Path(tmp) / "root"
    shutil.copytree(ROOT / "src", root / "src")
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")
    (root / "spec").mkdir(parents=True)
    shutil.copy2(ROOT / "spec" / "multibank_map_dev.json", root / "spec" / "multibank_map_dev.json")
    return root


def _write_map(root: Path, obj) -> None:
    (root / "spec" / "multibank_map_dev.json").write_text(
        json.dumps(obj, indent=2) + "\n", encoding="utf-8")


class R39B01AssembleApiObjectsStrictTests(unittest.TestCase):
    def test_normal_empty_map_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            _write_map(root, {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {},
                "banks": {"0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7}},
                "shared_routines": {"bank0": []},
            })
            objs = build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)
            self.assertTrue(any(p.name == "api_table.o" for p in objs))
            # no dispatcher objects for empty map
            self.assertFalse(any("dispatcher" in p.name for p in objs))

    def test_normal_nonempty_map_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            shutil.copy2(ROOT / "spec" / "multibank_map_dev.json", root / "spec" / "multibank_map_dev.json")
            objs = build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)
            names = [p.name for p in objs]
            self.assertIn("api_table.o", names)
            # $3F is mapped in current shipping dev map; dispatcher assembled
            if "3F" in json.loads((root / "spec" / "multibank_map_dev.json").read_text()).get("slots", {}):
                self.assertIn("slot_3F.o", names)

    def test_missing_map_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            (root / "spec" / "multibank_map_dev.json").unlink()
            with self.assertRaisesRegex(ValueError, r"normal DEV multibank map missing|map missing"):
                build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)

    def test_broken_json_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            (root / "spec" / "multibank_map_dev.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(Exception):
                build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)

    def test_profile_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            m = json.loads((root / "spec" / "multibank_map_dev.json").read_text())
            m["profile"] = "multibank-experimental"
            _write_map(root, m)
            with self.assertRaisesRegex(ValueError, r"profile"):
                build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)

    def test_schema_invalid_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            _write_map(root, {"schema_version": 999, "profile": "dev-multibank", "slots": {}, "banks": {}})
            with self.assertRaises(Exception):
                build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)

    def test_non_override_slot_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            _write_map(root, {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {
                    "00": {"bank": 1, "dispatcher": "bank0", "body": "bank1", "entry": "0xE000", "body_start": "0xC000"}
                },
                "banks": {
                    "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                    "1": {"role": "api_slot_00", "window": "0xC000-0xDFFF", "mpr": 6},
                },
                "shared_routines": {"bank0": []},
            })
            with self.assertRaisesRegex(ValueError, r"non-override slot \$00|references non-override"):
                build_rom.assemble_api_objects(Path(tmp) / "out", "debug", root=root)

    def test_diagnostic_relink_path_rejects_bad_map(self):
        # diagnostic relink consumers call assemble_api_objects(); they must not
        # silently assemble with a fallback empty map.
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_root(tmp)
            _write_map(root, {
                "schema_version": 1,
                "profile": "dev-multibank",
                "slots": {},
                "banks": {"0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7}},
                "shared_routines": {"bank0": []},
            })
            # corrupt after a known-good state
            (root / "spec" / "multibank_map_dev.json").write_text('{"profile":"dev-multibank"', encoding='utf-8')
            with self.assertRaises(Exception):
                build_rom.assemble_api_objects(Path(tmp) / "out2", "debug", root=root)


if __name__ == "__main__":
    unittest.main()
