"""Permanent regression tests: real assemble+link+ROM generation for G5 (#1218).

Covers three exclusion configurations at the assemble layer:
  - $47 only (allowed)
  - $33 only (rejected: $33 is required)
  - both (rejected)
and real G5 ROM generation for every G5 profile, asserting $33's body is
present (required, never excluded).
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import build_rom


PROFILES = [
    "build_ipl_loader_g5",
    "build_ipl_loader_g5_2base",
    "build_ipl_loader_g5_24",  # not a builder module name; skip if missing
]


class G5RealBuildContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import tempfile
        from unittest.mock import patch
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-g5rb-devrom-")
        out = Path(cls._tmp.name) / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(out)]):
            assert build_rom.main() == 0
        cls.orig = out / "dev-only-not-compatible-syscard3.pce"
        assert cls.orig.is_file()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _inject_slot47(self):
        dst = ROOT / "src" / "overrides" / "slot_47.s"
        src = ROOT / "tests" / "fixtures" / "slot_47.s"
        dst.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        return dst

    def test_assemble_47_only_allowed(self):
        dst = self._inject_slot47()
        try:
            with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
                objs = build_rom.assemble_api_objects(
                    Path(td), "debug", exclude_slots={0x47},
                    required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
                self.assertTrue(len(objs) > 0)
                # $47 is excluded: no slot_47 object and fallback entry present.
                self.assertFalse(any(p.name == "slot_47.o" for p in objs))
                table = (Path(td) / "api_table.s").read_text(encoding="utf-8")
                self.assertIn("api_slot_47:", table)
        finally:
            dst.unlink(missing_ok=True)

    def test_assemble_47_exclusion_disabled_raises(self):
        dst = self._inject_slot47()
        try:
            saved = build_rom.G5_EXCLUDABLE_API_SLOTS
            build_rom.G5_EXCLUDABLE_API_SLOTS = frozenset()
            try:
                with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
                    with self.assertRaises(ValueError):
                        build_rom.assemble_api_objects(
                            Path(td), "debug", exclude_slots={0x47},
                            required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            finally:
                build_rom.G5_EXCLUDABLE_API_SLOTS = saved
        finally:
            dst.unlink(missing_ok=True)

    def test_assemble_33_only_rejected(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
            with self.assertRaises(ValueError):
                build_rom.assemble_api_objects(
                    Path(td), "debug", exclude_slots={0x33},
                    required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))

    def test_assemble_both_rejected(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
            with self.assertRaises(ValueError):
                build_rom.assemble_api_objects(
                    Path(td), "debug", exclude_slots={0x47, 0x33},
                    required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))

    def _build_profile(self, modname, **kw):
        import importlib
        m = importlib.import_module(modname)
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-prof-")
        self.addCleanup(td.cleanup)
        out = Path(td.name)
        rom, syms = m.build_ipl_loader_g5_rom(
            self.orig, out, 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, **kw)
        return rom, syms

    def test_profile_g5_main_has_slot33_body(self):
        import build_ipl_loader_g5 as b
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-main-")
        self.addCleanup(td.cleanup)
        rom, syms = b.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_2base_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2base-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_24_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-24-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_24="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_25_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-25-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_25="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_2a_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2a-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2a="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_2b_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2b-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2b="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_2c_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2c-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2c="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_35_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-35-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_35="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_36_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-36-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_36="experimental")
        self.assertIn("experimental_slot_33", syms)

    def test_profile_g5_4a_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-4a-")
        self.addCleanup(td.cleanup)
        rom, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_4a="experimental")
        self.assertIn("experimental_slot_33", syms)


if __name__ == "__main__":
    unittest.main()
