"""#1204 + #1218: the real G5 builders with $47 present and excluded.

Closes #1218's MEDIUM FOLLOW_UP F1: on #1218 alone the "$47-present + excluded"
path inside the real G5 builders is not automated, because the fixture-based
tests never run a real build against a tree that actually carries the
DEV-only $47 OVERRIDES_HI body. This module runs both real builders (main and
2base) in such a tree and pins the exclusion path, not merely a zero exit:

  - the $47 body is present in the normal DEV ROM at $FF7A,
  - the builders exclude $47 and hand validate_prepatch_api_area an API-only
    reference (the exclusion branch, never the normal DEV identity),
  - the pre-patch $E000-$EFFF area equals that reference byte for byte and
    differs from the normal DEV ROM (so a silently disabled exclusion fails),
  - the reference renders $47 as its fallback stub and leaves $FF7A padding,
  - the post-patch API-area diff stays inside the documented patch windows.

Where this branch does not yet carry #1218's G5 exclusion contract the tests
skip with a reason; with both changes present they run (cc65 required).
"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import build_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

SLOT = 0x47
SLOT_OVERRIDE = ROOT / "src" / "overrides" / "slot_47.s"
SLOT_ENTRY = 3 * SLOT
SLOT_BODY_BYTES = 62


def _g5_slot47_contract():
    """The two G5 builders when #1218's $47 exclusion contract is present."""
    if not hasattr(build_rom, "G5_EXCLUDABLE_API_SLOTS") \
            or SLOT not in build_rom.G5_EXCLUDABLE_API_SLOTS:
        return None
    try:
        import build_ipl_loader_g5
        import build_ipl_loader_g5_2base
    except ImportError:
        return None
    return build_ipl_loader_g5, build_ipl_loader_g5_2base


class G5Slot47ExclusionTests(unittest.TestCase):
    @requires_cc65
    def setUp(self):
        if not SLOT_OVERRIDE.is_file():
            self.skipTest("requires the #1204 $47 override (src/overrides/slot_47.s)")
        builders = _g5_slot47_contract()
        if builders is None:
            self.skipTest("requires #1218 G5 $47 exclusion contract")
        self.g5_main, self.g5_2base = builders
        self._tmp = tempfile.TemporaryDirectory(prefix="pce-1204-g5-")
        self.addCleanup(self._tmp.cleanup)
        self.original = self._build_normal_dev_rom(Path(self._tmp.name) / "dev")

    def _build_normal_dev_rom(self, output):
        with patch("sys.argv", ["build_rom.py", "--mode", "debug", "--output", str(output)]):
            self.assertEqual(build_rom.main(), 0)
        return (output / "dev-only-not-compatible-syscard3.pce").read_bytes()

    def _run_builder(self, module, tag, **kwargs):
        """Run one real G5 build, recording the pre-patch validation inputs."""
        recorded = {}
        real = module.validate_prepatch_api_area

        def spy(bank_bytes, original, *, excluded_slots, api_reference=None):
            recorded.update(
                excluded=set(excluded_slots),
                reference=None if api_reference is None else bytes(api_reference),
                bank=bytes(bank_bytes),
                original=bytes(original),
            )
            return real(bank_bytes, original, excluded_slots=excluded_slots,
                        api_reference=api_reference)

        with patch.object(module, "validate_prepatch_api_area", spy):
            rom_path, symbols = module.build_ipl_loader_g5_rom(
                Path(self._tmp.name) / "dev" / "dev-only-not-compatible-syscard3.pce",
                Path(self._tmp.name) / tag, 0x109, "debug", "host",
                ["-D", "IPL_PUBLIC"], track=2, **kwargs)
        self.assertTrue(recorded, f"{tag}: validate_prepatch_api_area was not called")
        return recorded, rom_path.read_bytes(), symbols

    def _assert_exclusion(self, recorded, rom, symbols, tag, windows_for):
        reference, bank, original = recorded["reference"], recorded["bank"], recorded["original"]
        # The exclusion contract, not a no-op: every excludable linked slot
        # (#1204's $47 and #1193's $33) is excluded, with a reference, and
        # nothing outside the excludable/bank-dispatched classification is.
        # The #1241 Option B builder also records the fail-closed slots
        # (derived from the normal DEV multibank map, not hardcoded); the
        # 2-base builder does not fail-close yet, so the upper bound is the
        # union rather than an exact equality.
        linked = {s for s in build_rom.overrides(ROOT)}
        excludable = {s for s in linked if s in build_rom.G5_EXCLUDABLE_API_SLOTS}
        allowed = excludable | {s for s in linked if s in build_rom.g5_fail_closed_slots(ROOT)}
        self.assertLessEqual(excludable, recorded["excluded"], tag)
        self.assertLessEqual(recorded["excluded"], allowed, tag)
        self.assertIn(SLOT, recorded["excluded"], tag)
        self.assertIsNotNone(reference, f"{tag}: excluded build without an API reference")
        # Pre-patch $E000-$EFFF identity is against the API-only reference ...
        self.assertEqual(bank[:0x1000], reference[:0x1000], tag)
        # ... which really is the excluded layout, not the normal DEV ROM.
        self.assertNotEqual(bank[:0x1000], original[:0x1000], tag)
        # $47 lives in the OVERRIDES_HI tail; its exact address comes from the
        # normal DEV ROM's table entry (it moved when #1193 linked $33 there).
        entry_47 = original[SLOT_ENTRY:SLOT_ENTRY + 3]
        self.assertEqual(entry_47[0], 0x4C, f"{tag}: $47 is not a JMP in the normal DEV ROM")
        body_47 = entry_47[1] | (entry_47[2] << 8)
        self.assertGreaterEqual(body_47, 0xFF7A,
                                f"{tag}: $47 is not an OVERRIDES_HI body")
        body_offset = body_47 - 0xE000
        self.assertNotEqual(original[body_offset:body_offset + SLOT_BODY_BYTES],
                            b"\xff" * SLOT_BODY_BYTES,
                            f"{tag}: no $47 body in the normal DEV ROM tail")
        # The body must not survive in the G5 bank ($FF7A onward is padding in a
        # lean variant and BOOT code in a BOOT-heavy one, so compare body bytes).
        self.assertNotEqual(bank[body_offset:body_offset + SLOT_BODY_BYTES],
                            original[body_offset:body_offset + SLOT_BODY_BYTES],
                            f"{tag}: $47 body was not excluded from OVERRIDES_HI")
        # The reference renders $47 as its fallback stub (LDX #$47; JMP ...).
        entry = reference[SLOT_ENTRY:SLOT_ENTRY + 3]
        self.assertEqual(entry[0], 0x4C, tag)
        target = entry[1] | (entry[2] << 8)
        self.assertEqual(reference[target - 0xE000:target - 0xE000 + 3],
                         bytes((0xA2, SLOT, 0x4C)), tag)
        # The G5 image keeps the stub (the $47 body is never linked).
        self.assertEqual(rom[SLOT_ENTRY:SLOT_ENTRY + 3], entry, tag)
        self.assertNotEqual(rom[body_offset:body_offset + SLOT_BODY_BYTES],
                            original[body_offset:body_offset + SLOT_BODY_BYTES],
                            tag)
        # Patch-window baseline: only the documented windows differ from the
        # pinned pre-patch bank, and every window is actually patched.
        allowed = windows_for(symbols["api_slot_02"])
        diff = {i for i in range(0x1000) if rom[i] != bank[i]}
        self.assertTrue(diff, f"{tag}: no API-area patch applied")
        self.assertLessEqual(diff, allowed, tag)
        # Re-pinned for the linked $02 CD_BASE override + G5 table redirect:
        # the $02 window is the 3-byte $E006 table entry, not the wrapper body.
        for window in (allowed.intersection(range(3 * 0x02, 3 * 0x02 + 3)),
                       set(range(3 * 0x33, 3 * 0x33 + 3)),
                       set(range(3 * 0x03, 3 * 0x03 + 3))):
            self.assertTrue(diff & window, f"{tag}: patch window {sorted(window)} untouched")
        # Falsifiable identity: the normal DEV reference and a corrupted
        # reference are both rejected for the excluded build.
        with self.assertRaises(ValueError, msg=tag):
            build_rom.validate_prepatch_api_area(bank, original, excluded_slots={SLOT})
        corrupted = bytearray(reference)
        corrupted[SLOT_ENTRY] ^= 0xFF
        with self.assertRaises(ValueError, msg=tag):
            build_rom.validate_prepatch_api_area(bank, original, excluded_slots={SLOT},
                                                 api_reference=bytes(corrupted))

    def test_main_builder_excludes_47(self):
        from build_experimental_bios_boot import unified_api_windows
        recorded, rom, symbols = self._run_builder(self.g5_main, "g5-main")
        self._assert_exclusion(recorded, rom, symbols, "g5-main", unified_api_windows)

    def test_2base_builder_excludes_47(self):
        from build_experimental_bios_boot import unified_api_windows
        recorded, rom, symbols = self._run_builder(self.g5_2base, "g5-2base")
        self._assert_exclusion(recorded, rom, symbols, "g5-2base", unified_api_windows)

    def test_2base_combined_experimental_excludes_47(self):
        from build_experimental_bios_boot import unified_api_windows_4a_24
        recorded, rom, symbols = self._run_builder(
            self.g5_2base, "g5-2base-24-4a", cd_24="experimental", cd_4a="experimental")
        self._assert_exclusion(recorded, rom, symbols, "g5-2base-24-4a",
                               unified_api_windows_4a_24)

    def test_allow_deny_contract_unchanged(self):
        with tempfile.TemporaryDirectory(prefix="pce-1204-g5-asm-") as td:
            objects = build_rom.assemble_api_objects(
                Path(td) / "allow", "debug", exclude_slots={SLOT},
                required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))
            self.assertFalse(any(p.name == "slot_47.o" for p in objects))
            table = (Path(td) / "allow" / "api_table.s").read_text(encoding="utf-8")
            self.assertIn("api_slot_47:", table)
            self.assertIn("ldx #$47", table)
            for denied in ({0x21}, {SLOT, 0x21}):
                with self.subTest(denied=sorted(denied)), self.assertRaises(ValueError):
                    build_rom.assemble_api_objects(
                        Path(td) / "deny", "debug", exclude_slots=denied,
                        required_slots=set(build_rom.G5_REQUIRED_API_SLOTS))


if __name__ == "__main__":
    unittest.main()
