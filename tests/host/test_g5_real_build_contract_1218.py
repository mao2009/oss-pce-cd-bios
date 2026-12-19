"""Permanent regression tests: real assemble+link+ROM generation for G5 (#1218).

Covers three exclusion configurations at the assemble layer:
  - $47 only (allowed)
  - $33 only (allowed: G5 dispatches $E099 to its experimental BOOT body)
  - both (allowed)
and real G5 ROM generation for representative G5 profiles/variants,
asserting $33's $E099 entry dispatches to the experimental BOOT body (the
linked OVERRIDES_HI body is excluded). Combinations of
independent cd_*="experimental" flags are additive single-slot redirects
with their own unified API windows; one combined case is exercised here as a
representative. The $4A simulated diagnostic builder is also exercised.
"""
import contextlib
import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
OVERRIDES_DIR = ROOT / "src" / "overrides"
sys.path[:0] = [str(ROOT / "tools")]

import build_rom


def _overrides_digest():
    """Content digest of every real override source (name + bytes)."""
    digest = hashlib.sha256()
    for path in sorted(OVERRIDES_DIR.glob("slot_*.s")):
        digest.update(path.name.encode("ascii"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _overrides_git_status():
    """Porcelain status of src/overrides (captured before/after, never assumed empty)."""
    if not (ROOT / ".git").exists():
        return None
    return subprocess.run(
        ["git", "-C", str(ROOT), "status", "--porcelain", "--", "src/overrides"],
        check=True, capture_output=True, text=True).stdout


def _isolated_root(base):
    """Throwaway project root with the $47 fixture injected; ROOT is only read."""
    root = Path(base) / "root"
    root.mkdir(parents=True)
    shutil.copytree(ROOT / "src", root / "src")
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")
    shutil.copytree(ROOT / "spec", root / "spec")
    shutil.copyfile(ROOT / "tests" / "fixtures" / "slot_47.s",
                    root / "src" / "overrides" / "slot_47.s")
    return root


def _reject_real_override(path):
    resolved = Path(path).resolve()
    if resolved.parent == OVERRIDES_DIR.resolve():
        raise AssertionError(f"test mutated the real override tree: {resolved}")


@contextlib.contextmanager
def _no_real_override_writes():
    """Fail if code under test writes or unlinks anything in src/overrides."""
    original_write_text = Path.write_text
    original_unlink = Path.unlink

    def guarded_write_text(self, *args, **kwargs):
        _reject_real_override(self)
        return original_write_text(self, *args, **kwargs)

    def guarded_unlink(self, *args, **kwargs):
        _reject_real_override(self)
        return original_unlink(self, *args, **kwargs)

    with patch.object(Path, "write_text", guarded_write_text), \
            patch.object(Path, "unlink", guarded_unlink):
        yield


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
        # The linked $FF7A body is excluded: api_slot_33 is the fallback stub.
        self.assertIn("api_slot_33", syms)
        self.assertNotEqual(syms["api_slot_33"], body_addr)
        self.assertLess(syms["api_slot_33"], 0xF000)
        body_off = body_addr - 0xE000
        self.assertTrue(0 <= body_off < len(rom) - 4)
        self.assertNotEqual(rom[body_off:body_off + 4], b"\xff" * 4)

    def test_assemble_47_only_allowed(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-47-") as td:
            root = _isolated_root(td)
            objs = build_rom.assemble_api_objects(
                Path(td) / "out", "debug", root=root, exclude_slots={0x47},
                required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            self.assertTrue(len(objs) > 0)
            # $47 is excluded: no slot_47 object and fallback stub text present.
            self.assertFalse(any(p.name == "slot_47.o" for p in objs))
            table = (Path(td) / "out" / "api_table.s").read_text(encoding="utf-8")
            self.assertIn("api_slot_47:", table)
            self.assertIn("    ldx #$47", table)
            self.assertIn("    jmp api_unimplemented", table)

    def test_assemble_47_exclusion_disabled_raises(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-47off-") as td:
            root = _isolated_root(td)
            saved = build_rom.G5_EXCLUDABLE_API_SLOTS
            build_rom.G5_EXCLUDABLE_API_SLOTS = frozenset()
            try:
                with self.assertRaises(ValueError):
                    build_rom.assemble_api_objects(
                        Path(td) / "out", "debug", root=root, exclude_slots={0x47},
                        required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            finally:
                build_rom.G5_EXCLUDABLE_API_SLOTS = saved

    def test_real_override_tree_survives_every_path(self):
        """Success, contract rejection and exception leave src/overrides untouched.

        The $47 override may be absent (this branch) or present (#1204 merged):
        the test records existence and content digest first and requires both to
        be identical afterwards, so a present file must stay present and
        unchanged and an absent one must stay absent.
        """
        override_path = OVERRIDES_DIR / "slot_47.s"
        existed_before = override_path.exists()
        before = _overrides_digest()
        status_before = _overrides_git_status()
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-isolation-") as td, \
                _no_real_override_writes():
            root = _isolated_root(td)
            # Success path: $47 excluded, fallback stub rendered.
            build_rom.assemble_api_objects(
                Path(td) / "ok", "debug", root=root, exclude_slots={0x47},
                required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            # Contract rejection: a required slot cannot be excluded.
            with self.assertRaises(ValueError):
                build_rom.assemble_api_objects(
                    Path(td) / "rejected", "debug", root=root, exclude_slots={0x02},
                    required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            # Exception path: $47 exclusion is not classified as excludable.
            saved = build_rom.G5_EXCLUDABLE_API_SLOTS
            build_rom.G5_EXCLUDABLE_API_SLOTS = frozenset()
            try:
                with self.assertRaises(ValueError):
                    build_rom.assemble_api_objects(
                        Path(td) / "raised", "debug", root=root,
                        exclude_slots={0x47},
                        required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            finally:
                build_rom.G5_EXCLUDABLE_API_SLOTS = saved
        self.assertEqual(override_path.exists(), existed_before)
        self.assertEqual(_overrides_digest(), before)
        self.assertEqual(_overrides_git_status(), status_before)

    def test_prepatch_api_area_check_rejects_any_mutation(self):
        """Exclusion-aware identity stays exact: only the reference is accepted."""
        validate = build_rom.validate_prepatch_api_area
        original = bytes(0x1000)
        reference = bytearray(0x1000)
        at = 3 * 0x47
        reference[at:at + 3] = b"\x4C\xE6\xE1"  # excluded $47 fallback entry
        reference = bytes(reference)
        self.assertTrue(validate(reference, original, excluded_slots={0x47},
                                 api_reference=reference))
        # Any corruption, including the excluded entry itself, is rejected.
        for offset in (0, at, at + 1, at + 2, 0x800, 0xFFF):
            mutated = bytearray(reference)
            mutated[offset] ^= 0xFF
            with self.assertRaises(ValueError, msg=hex(offset)):
                validate(bytes(mutated), original, excluded_slots={0x47},
                         api_reference=reference)
        # Without exclusions the normal DEV identity check is unchanged.
        self.assertTrue(validate(original, original, excluded_slots=set()))
        with self.assertRaises(ValueError):
            validate(reference, original, excluded_slots=set())
        # Excluded slots require an explicit reference (never a silent pass).
        with self.assertRaises(ValueError):
            validate(reference, original, excluded_slots={0x47})

    def test_assemble_33_only_allowed(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
            objs = build_rom.assemble_api_objects(
                Path(td), "debug", exclude_slots={0x33},
                required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            self.assertFalse(any(p.name == "slot_33.o" for p in objs))
            table = (Path(td) / "api_table.s").read_text(encoding="utf-8")
            self.assertIn("api_slot_33:", table)
            self.assertIn("    ldx #$33", table)

    def test_assemble_both_allowed(self):
        with tempfile.TemporaryDirectory(prefix="pce-g5rb-asm-") as td:
            objs = build_rom.assemble_api_objects(
                Path(td), "debug", exclude_slots={0x47, 0x33},
                required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            self.assertFalse(any(p.name in ("slot_33.o", "slot_47.o") for p in objs))

    def test_profile_g5_main_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5 as b
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-main-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2base_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2base-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2)
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_24_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-24-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_24="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_25_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-25-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_25="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2a_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2a-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2a="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2b_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2b-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2b="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_2c_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-2c-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_2c="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_35_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-35-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_35="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_36_dispatches_slot33_to_boot(self):
        import build_ipl_loader_g5_2base as b2
        td = tempfile.TemporaryDirectory(prefix="pce-g5rb-36-")
        self.addCleanup(td.cleanup)
        rom_path, syms = b2.build_ipl_loader_g5_rom(
            self.orig, Path(td.name), 0x109, "debug", "host",
            ["-D", "IPL_PUBLIC"], track=2, cd_36="experimental")
        rom = rom_path.read_bytes()
        self._assert_slot33_wired(rom, syms)

    def test_profile_g5_4a_dispatches_slot33_to_boot(self):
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
