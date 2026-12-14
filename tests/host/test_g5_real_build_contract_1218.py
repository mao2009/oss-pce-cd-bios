"""Permanent regression tests: real assemble+link+ROM generation for G5 (#1218).

Covers three exclusion configurations at the assemble layer:
  - $47 only (allowed)
  - $33 only (rejected: $33 is required)
  - both (rejected)
and real G5 ROM generation for representative G5 profiles/variants,
asserting $33's body is present (required, never excluded). Combinations of
independent cd_*="experimental" flags are additive single-slot redirects
with their own unified API windows; one combined case is exercised here as a
representative. The $4A simulated diagnostic builder is also exercised.
"""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools")]

import build_rom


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

    def _assert_slot33_wired(self, rom, syms):
        self.assertIn("experimental_slot_33", syms)
        body_addr = syms["experimental_slot_33"]
        at = 3 * 0x33
        self.assertEqual(rom[at], 0x4C)
        target = rom[at + 1] | (rom[at + 2] << 8)
        self.assertEqual(target, body_addr)
        body_off = body_addr - 0xE000
        self.assertTrue(0 <= body_off < len(rom) - 4)
        self.assertNotEqual(rom[body_off:body_off + 4], b"\xff" * 4)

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
                # $47 is excluded: no slot_47 object and fallback stub text present.
                self.assertFalse(any(p.name == "slot_47.o" for p in objs))
                table = (Path(td) / "api_table.s").read_text(encoding="utf-8")
                self.assertIn("api_slot_47:", table)
                self.assertIn("    ldx #$47", table)
                self.assertIn("    jmp api_unimplemented", table)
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
        rom_path, syms = m.build_ipl_loader_g5_rom(
            self.orig, out, 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, **kw)
        return rom, syms

    def test_profile_g5_main_has_slot33_body(self):
        import build_ipl_loader_g5 as b
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-main-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2base_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2base-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_24_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-24-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_24="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_25_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-25-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_25="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2a_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2a-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2a="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2b_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2b-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2b="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2c_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2c-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2c="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_35_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-35-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_35="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_36_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-36-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_36="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_4a_has_slot33_body(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-4a-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_4a="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)


    def test_profile_g5_2base_combined_experimental(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-combined-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2,
            cd_24="experimental", cd_4a="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_4a_simulated(self):
        import build_ipl_loader_g5_4a as b4
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-4asim-")
        self.addCleanup(td.cleanup)
        out = Path(td.name)
        std_rom, diag_rom, syms, info = b4.build_ipl_loader_g5_4a_simulated(
            self.orig, out, 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        self.assertTrue(std_rom.is_file())
        self.assertTrue(diag_rom.is_file())
        self.assertIn("experimental_slot_33", syms)
        rom = std_rom.read_bytes()
        self._assert_slot33_wired(rom, syms)


if __name__ == "__main__":
    unittest.main()
