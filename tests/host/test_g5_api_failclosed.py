"""G5 API-unit fail-closed regression: $3F/$44/$45 and the $46 tail jump.

Owner ruling: API-unit fail-closed is adopted. A G5 image is bank0 plus $FF
padding in every other bank, so linking a bank0 dispatcher whose target bank is
$FF is a reachable transition into non-existent code. $3F/$44/$45 are therefore
excluded (their table entries stay fallback stubs and their dispatchers are not
linked), reusing G5_EXCLUDABLE_API_SLOTS and the $42 pattern.

$46 MA_COS is deliberately NOT added to the exclusion set. It is a bank0 body
whose only external transfer is `jmp api_slot_45`; excluding $45 resolves that
jump to the $45 fallback stub. The real-build test proves the resolved address,
rather than assuming it.

The static tests run without cc65. The build tests need the pinned cc65 and the
normal DEV ROM (CI build step), exactly like test_ipl_loader_g5_host_800.py.
This is NOT an ABI claim and the ROM stays DEV only (release_eligible: false).
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]

import build_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

TARGETS = (0x3F, 0x44, 0x45)
SLOT_45 = 0x45
SLOT_46 = 0x46
MAP_DEV = ROOT / "spec" / "multibank_map_dev.json"
SLOT_46_SOURCE = ROOT / "src" / "overrides" / "slot_46.s"
ORIGINAL = ROOT / "build" / "debug" / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
BANK_BYTES = 8192


def _table_target(data, slot):
    at = 3 * slot
    assert data[at] == 0x4C, f"slot ${slot:02X} entry is not JMP"
    return data[at + 1] | (data[at + 2] << 8)


def _fallback_stub(slot):
    return bytes((0xA2, slot, 0x4C))


def _parse_labels(path):
    """{name: address} from a ld65 -Ln label file (lines: `al 00E1F0 .name`)."""
    labels = {}
    for line in Path(path).read_text(encoding="ascii").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "al":
            labels.setdefault(parts[2].lstrip("."), int(parts[1], 16))
    return labels


class G5ApiUnitContractTests(unittest.TestCase):
    """Static contract, no cc65: which units may be excluded and why $46 is not."""

    def test_targets_are_excludable_and_not_required(self):
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertIn(slot, build_rom.G5_EXCLUDABLE_API_SLOTS)
                self.assertNotIn(slot, build_rom.G5_REQUIRED_API_SLOTS)
                self.assertIn(slot, build_rom.overrides(ROOT))

    def test_46_is_not_excluded_and_has_no_dispatcher(self):
        # $46 is not a mapped slot: normal DEV (and G5) link its real bank0
        # body, so excluding it would only remove working code.
        slots = json.loads(MAP_DEV.read_text(encoding="utf-8"))["slots"]
        self.assertNotIn("46", slots)
        self.assertNotIn(SLOT_46, build_rom.G5_EXCLUDABLE_API_SLOTS)

    def test_45_is_mapped_and_excluded(self):
        # $45 is the slot $46 tail-jumps to. The normal DEV multibank map makes
        # it a bank0 dispatcher; the G5 exclusion is what removes that target.
        slots = json.loads(MAP_DEV.read_text(encoding="utf-8"))["slots"]
        self.assertIn("45", slots)
        self.assertEqual(slots["45"]["dispatcher"], "bank0")
        self.assertIn(SLOT_45, build_rom.G5_EXCLUDABLE_API_SLOTS)

    def test_46_only_external_transfer_is_to_45(self):
        code = "\n".join(line.split(";")[0]
                         for line in SLOT_46_SOURCE.read_text(encoding="utf-8").splitlines())
        self.assertIn(".import api_slot_45", code)
        transfers = [line.strip() for line in code.splitlines()
                     if line.strip().startswith(("jmp ", "jsr "))]
        self.assertEqual(transfers, ["jmp api_slot_45"])

    def test_normal_dev_map_still_has_all_targets(self):
        # The exclusion is G5-only: the normal DEV multibank map keeps the
        # dispatchers for $3F/$44/$45 (regression against a global removal).
        slots = json.loads(MAP_DEV.read_text(encoding="utf-8"))["slots"]
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertIn(f"{slot:02X}", slots)


@requires_cc65
class G5ApiUnitFailClosedBuildTests(unittest.TestCase):
    """Real G5 build: stubs, no dispatchers, $FF banks and the $46 proof."""

    VARIANT = "g5api"

    @classmethod
    def setUpClass(cls):
        if not ORIGINAL.is_file():
            raise unittest.SkipTest("needs make dev-rom output (CI build step)")
        from build_ipl_loader_g5 import build_ipl_loader_g5_rom  # noqa: E402
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-g5-api-failclosed-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.out = Path(cls._tmp.name)
        cls.rom_path, cls.symbols = build_ipl_loader_g5_rom(
            ORIGINAL, cls.out / "g5", 0x109, "debug", cls.VARIANT)
        cls.rom = cls.rom_path.read_bytes()
        cls.bank0 = cls.rom[:BANK_BYTES]
        cls.labels = _parse_labels(
            cls.out / "g5" / f"ipl-loader-g5-{cls.VARIANT}.lbl")
        cls.map_text = (
            cls.out / "g5" / f"ipl-loader-g5-{cls.VARIANT}.map").read_text(encoding="utf-8")
        cls.unimplemented = cls.symbols["api_unimplemented"]

    def test_target_table_entries_are_fallback_stubs(self):
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                target = _table_target(self.bank0, slot)
                off = target - 0xE000
                self.assertEqual(self.bank0[off:off + 3], _fallback_stub(slot))
                self.assertEqual(
                    self.bank0[off + 2:off + 5],
                    bytes((0x4C, self.unimplemented & 0xFF,
                           self.unimplemented >> 8)),
                    "stub must jump to the nonreturning trap")
                # The table stub is the exported fallback symbol.
                self.assertEqual(self.labels[f"api_slot_{slot:02X}"], target)

    def test_no_dispatcher_linked_for_targets(self):
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertNotIn(f"slot_{slot:02X}.o:", self.map_text,
                                 "a G5 image must not link this bank0 dispatcher")

    def test_bank_windows_stay_ff(self):
        # Bank0 only: every other bank window is padding, so no dispatcher can
        # have a real target there.
        for bank in range(1, len(self.rom) // BANK_BYTES):
            with self.subTest(bank=bank):
                window = self.rom[bank * BANK_BYTES:(bank + 1) * BANK_BYTES]
                self.assertEqual(window, b"\xff" * BANK_BYTES)

    def test_46_cannot_reach_a_45_dispatcher(self):
        body = _table_target(self.bank0, SLOT_46)
        off = body - 0xE000
        # $46 body: php, cld, clc, adc #64, plp, jmp api_slot_45 (9 bytes).
        self.assertEqual(self.bank0[off:off + 6], bytes.fromhex("08 d8 18 69 40 28"))
        self.assertEqual(self.bank0[off + 6], 0x4C)
        jump = self.bank0[off + 7] | (self.bank0[off + 8] << 8)
        # The resolved address is exactly the $45 fallback stub ...
        self.assertEqual(jump, _table_target(self.bank0, SLOT_45))
        self.assertEqual(jump, self.labels["api_slot_45"])
        stub_off = jump - 0xE000
        self.assertEqual(self.bank0[stub_off:stub_off + 3], _fallback_stub(SLOT_45))
        # ... and no $45 dispatcher object exists in this image.
        self.assertNotIn("slot_45.o:", self.map_text)

    def test_normal_dev_multibank_still_links_real_dispatchers(self):
        # Non-G5 regression: the ordinary API assembly (no exclusions) keeps
        # $3F/$44/$45 dispatchers. G5-only policy must not leak into DEV.
        objs = build_rom.assemble_api_objects(self.out / "dev-api", "debug")
        names = {path.name for path in objs}
        for slot in TARGETS:
            with self.subTest(slot=hex(slot)):
                self.assertIn(f"slot_{slot:02X}.o", names)

    def test_normal_dev_46_still_reaches_real_sin(self):
        # Non-G5 regression: in the normal single-bank DEV ROM $46's tail jump
        # resolves to the real MA_SIN body, not a fallback stub.
        normal = ORIGINAL.read_bytes()
        sin_entry = _table_target(normal, SLOT_45)
        self.assertNotEqual(normal[sin_entry - 0xE000:sin_entry - 0xE000 + 3],
                            _fallback_stub(SLOT_45))
        cos_entry = _table_target(normal, SLOT_46)
        self.assertEqual(normal[cos_entry - 0xE000 + 6], 0x4C)
        jump = (normal[cos_entry - 0xE000 + 7]
                | (normal[cos_entry - 0xE000 + 8] << 8))
        self.assertEqual(jump, sin_entry)


if __name__ == "__main__":
    unittest.main()
