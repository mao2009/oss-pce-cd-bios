"""Wave4 Lane A: generic multibank linker (Refs #1020, experimental only).

Host tests for tools/multibank_link.py wired into the
multibank-experimental profile. Covers: map-driven multi-API multi-bank
planning, per-bank placement + usage reporting, fixed 256 KiB geometry
with physical position verify, $FF padding of undeclared banks, overflow
hard reject (RED-GREEN), and Bank0 table/BOOT/VECTORS preservation.
Experimental profile only; the normal DEV ROM path is untouched.
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from multibank_link import (  # noqa: E402
    BANK_BYTES,
    IMAGE_BYTES,
    NUM_BANKS,
    bank_image_offset,
    check_overflow,
    format_usage_report,
    link_multibank_image,
    parse_window,
    plan_banks,
    summarize_bank,
    verify_physical_positions,
)
from environment import requires_cc65  # noqa: E402


def _poc_map():
    return json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))


class TestNoEnvironMutation(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import tests.host.test_wave4_laneA_linker as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)


class TestWindowAndOffsets(unittest.TestCase):
    def test_parse_window_poc(self):
        self.assertEqual(parse_window("0xC000-0xDFFF"), (0xC000, 0xE000))
        self.assertEqual(parse_window("0xE000-0xFFFF"), (0xE000, 0x10000))

    def test_parse_window_rejects_bad_shape(self):
        for bad in ("C000", "0xDFFF-0xC000", "0xC000-0xFFFF", "0xC000-0xC001",
                    "", None, 1234, "0xZZZZ-0xDFFF"):
            with self.subTest(window=bad):
                with self.assertRaises(ValueError):
                    parse_window(bad)

    def test_bank_image_offset_physical_positions(self):
        self.assertEqual(bank_image_offset(0), 0)
        self.assertEqual(bank_image_offset(1), 8192)
        self.assertEqual(bank_image_offset(31), 31 * 8192)
        for bad in (-1, 32, "1", 1.0, True):
            with self.subTest(bank=bad):
                with self.assertRaises(ValueError):
                    bank_image_offset(bad)


class TestPlanBanks(unittest.TestCase):
    def test_poc_plan_single_slot_single_bank(self):
        plan = plan_banks(_poc_map())
        # Map now contains 3F+34+45+42 (experimental expansion); verify all mapped slots.
        self.assertEqual(plan, {1: [0x3F], 2: [0x34], 3: [0x45], 4: [0x42], 5: [0x44], 6: [0x41, 0x43, 0x4F]})

    def test_plan_multi_api_multi_bank(self):
        multi = {
            "slots": {
                "3F": {"bank": 1, "dispatcher": "bank0", "body": "bank1", "entry": "0xE0BD"},
                "40": {"bank": 2, "dispatcher": "bank0", "body": "bank2", "entry": "0xE0C0"},
                "41": {"bank": 2, "dispatcher": "bank0", "body": "bank2", "entry": "0xE0C3"},
            },
            "banks": {
                "0": {"role": "common", "window": "0xE000-0xFFFF", "mpr": 7},
                "1": {"role": "api_slot_3F", "window": "0xC000-0xDFFF", "mpr": 6},
                "2": {"role": "api_slots_40_41", "window": "0xC000-0xDFFF", "mpr": 6},
            },
        }
        plan = plan_banks(multi)
        self.assertEqual(plan, {1: [0x3F], 2: [0x40, 0x41]})

    def test_plan_rejects_bank0_body(self):
        bad = copy.deepcopy(_poc_map())
        bad["slots"]["3F"]["bank"] = 0
        with self.assertRaises(ValueError):
            plan_banks(bad)

    def test_plan_rejects_bad_slot_and_bank(self):
        for slots in ({"60": {"bank": 1}}, {"ZZ": {"bank": 1}}, {"3F": {"bank": 32}},
                      {"3F": {"bank": "bogus"}}, {"3F": "bank1"}):
            with self.subTest(slots=slots):
                mutated = copy.deepcopy(_poc_map())
                mutated["slots"] = slots
                with self.assertRaises(ValueError):
                    plan_banks(mutated)
        for mutated_banks in ({}, {"0": {"role": "common", "window": "bogus"}}):
            with self.subTest(banks=mutated_banks):
                mutated = copy.deepcopy(_poc_map())
                mutated["banks"] = mutated_banks
                with self.assertRaises(ValueError):
                    plan_banks(mutated)

    def test_plan_rejects_non_object(self):
        for bad in ([], None, {}, {"slots": {}, "banks": {}}):
            with self.subTest(map=bad):
                with self.assertRaises(ValueError):
                    plan_banks(bad)


class TestOverflowReject(unittest.TestCase):
    def test_check_overflow_hard_reject(self):
        check_overflow(1, BANK_BYTES)
        check_overflow(1, 0)
        with self.assertRaises(ValueError) as ctx:
            check_overflow(1, BANK_BYTES + 1)
        self.assertIn("overflow", str(ctx.exception).lower())
        with self.assertRaises(ValueError):
            check_overflow(1, -1)

    def test_summarize_bank_rejects_overflow(self):
        dbg = {"seg": [{"id": "1", "name": "CODE", "start": "0x00C000",
                        "size": str(BANK_BYTES + 8)}]}
        with self.assertRaises(ValueError) as ctx:
            summarize_bank(1, dbg, "0xC000-0xDFFF", bank_image_offset(1))
        self.assertIn("overflow", str(ctx.exception).lower())


class TestImageGeometry(unittest.TestCase):
    def _bank(self, fill: bytes) -> bytes:
        self.assertEqual(len(fill), BANK_BYTES)
        return bytes(fill)

    def test_link_places_banks_at_physical_offsets(self):
        bank0 = self._bank(bytes([0x4C]) + b"\x00" * (BANK_BYTES - 1))
        bank1 = self._bank(b"\xEA" + b"\xFF" * (BANK_BYTES - 1))
        image = link_multibank_image({0: bank0, 1: bank1})
        self.assertEqual(len(image), IMAGE_BYTES)
        self.assertEqual(image[0:1], b"\x4C")
        self.assertEqual(image[BANK_BYTES:BANK_BYTES + 1], b"\xEA")
        # Undeclared banks 2..31 stay $FF padding.
        self.assertEqual(image[2 * BANK_BYTES:], b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES))

    def test_link_requires_bank0_and_fixed_sizes(self):
        bank1 = self._bank(b"\xEA" + b"\xFF" * (BANK_BYTES - 1))
        with self.assertRaises(ValueError):
            link_multibank_image({1: bank1})
        with self.assertRaises(ValueError):
            link_multibank_image({0: b"\x00" * (BANK_BYTES - 1)})

    def test_verify_physical_positions_rejects_corruption(self):
        bank0 = self._bank(b"\x4C" + b"\x00" * (BANK_BYTES - 1))
        bank1 = self._bank(b"\xEA" + b"\xFF" * (BANK_BYTES - 1))
        image = link_multibank_image({0: bank0, 1: bank1})
        verify_physical_positions(image, {0: bank0, 1: bank1})
        with self.assertRaises(ValueError):
            verify_physical_positions(image[:-1], {0: bank0, 1: bank1})
        tampered = bytearray(image)
        tampered[2 * BANK_BYTES] = 0x00
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(tampered), {0: bank0, 1: bank1})
        empty = bytearray(image)
        empty[BANK_BYTES:2 * BANK_BYTES] = b"\xFF" * BANK_BYTES
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(empty), {0: bank0, 1: bank1})
        with self.assertRaises(ValueError):
            verify_physical_positions(image, {1: bank1})


class TestVerifyContentsBinding(unittest.TestCase):
    """W4-01: declared placement+contents bound to actual link output.

    The pre-fix verifier only checked declared-non-$FF vs undeclared-all-$FF,
    so swapped/tampered/misplaced declared bytes passed. These tests bind
    each physical bank to its expected 8 KiB binary (or trusted SHA-256) and
    require ROM-total vs per-bank consistency: the same per-bank binaries
    verified per-bank must appear verbatim at bank*N file offsets.
    """
    def _banks(self):
        bank0 = bytes([0x4C]) + b"\x00" * (BANK_BYTES - 1)
        bank1 = b"\xEA" + b"\xFF" * (BANK_BYTES - 1)
        return bank0, bank1

    def test_bank0_bank1_swap_rejected(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        swapped = bank1 + bank0 + b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES)
        with self.assertRaises(ValueError):
            verify_physical_positions(swapped, {0: bank0, 1: bank1})
        # Control: the swapped image matches swapped expectations, proving the
        # check binds contents to positions instead of mere non-padding.
        verify_physical_positions(swapped, {0: bank1, 1: bank0})

    def test_single_byte_tamper_rejected(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        for offset in (0, BANK_BYTES, BANK_BYTES + 7, 2 * BANK_BYTES - 1):
            with self.subTest(offset=offset):
                tampered = bytearray(image)
                tampered[offset] ^= 0x01
                with self.assertRaises(ValueError):
                    verify_physical_positions(bytes(tampered), {0: bank0, 1: bank1})

    def test_misplaced_physical_position_rejected(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        verify_physical_positions(image, {0: bank0, 1: bank1})
        # Bank0's bytes duplicated at the bank1 offset: declared bank1 slot
        # holds the wrong contents at the right position.
        misplaced = bank0 + bank0 + b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES)
        with self.assertRaises(ValueError):
            verify_physical_positions(misplaced, {0: bank0, 1: bank1})
        # Bank1's bytes shifted to the undeclared bank2 offset, bank1 left
        # as padding: both the placement and the padding checks must fire.
        shifted = bytearray(image)
        shifted[BANK_BYTES:2 * BANK_BYTES] = b"\xFF" * BANK_BYTES
        shifted[2 * BANK_BYTES:3 * BANK_BYTES] = bank1
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(shifted), {0: bank0, 1: bank1})

    def test_undeclared_bank_injection_rejected(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        tampered = bytearray(image)
        tampered[2 * BANK_BYTES] = 0x00
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(tampered), {0: bank0, 1: bank1})
        # Padding-tail injection inside a declared bank is also rejected: the
        # pre-fix non-$FF check still saw "code present" and passed.
        tail = bytearray(image)
        tail[2 * BANK_BYTES - 1] ^= 0xFF
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(tail), {0: bank0, 1: bank1})

    def test_incomplete_expected_info_rejected(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        # Bare id sets carry no contents: the pre-fix API accepted them.
        with self.assertRaises(ValueError):
            verify_physical_positions(image, {0, 1})
        for bad in ({}, {1: bank1}, {0: bank0}, {0: bank0[:100], 1: bank1},
                    {0: bank0, 1: b"\x00" * (BANK_BYTES - 1)},
                    {0: bank0, 1: 1234},
                    {0: bank0, 1: "not-a-hash"},
                    {0: bank0, 1: hashlib.sha256(bank1).hexdigest()[:10]},
                    {0: bank0, 1: b"\xFF" * BANK_BYTES},
                    {0: bank0,
                     1: hashlib.sha256(b"\xFF" * BANK_BYTES).hexdigest()}):
            with self.subTest(expected=repr(bad)[:40]):
                with self.assertRaises(ValueError):
                    verify_physical_positions(image, bad)

    def test_hash_form_accepts_and_rejects_tamper(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        hashed = {0: hashlib.sha256(bank0).hexdigest(),
                  1: hashlib.sha256(bank1).hexdigest()}
        verify_physical_positions(image, hashed)
        tampered = bytearray(image)
        tampered[BANK_BYTES] ^= 0x01
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(tampered), hashed)
        swapped = bank1 + bank0 + b"\xFF" * (IMAGE_BYTES - 2 * BANK_BYTES)
        with self.assertRaises(ValueError):
            verify_physical_positions(swapped, hashed)

    def test_link_total_vs_perbank_consistency(self):
        bank0, bank1 = self._banks()
        image = link_multibank_image({0: bank0, 1: bank1})
        # The linked image embeds the per-bank binaries verbatim.
        self.assertEqual(image[0:BANK_BYTES], bank0)
        self.assertEqual(image[BANK_BYTES:2 * BANK_BYTES], bank1)
        verify_physical_positions(image, {0: bank0, 1: bank1})
        # A ROM-total image that differs by one bit from the per-bank verified
        # binaries is rejected even though geometry (sizes/padding) is intact.
        tampered = bytearray(image)
        tampered[17] ^= 0x01
        with self.assertRaises(ValueError):
            verify_physical_positions(bytes(tampered), {0: bank0, 1: bank1})


class TestUsageReporting(unittest.TestCase):
    def test_summarize_bank0_and_format(self):
        dbg = {"seg": [
            {"id": "1", "name": "APITABLE", "start": "0x00E000", "size": "0xF3"},
            {"id": "2", "name": "FALLBACK", "start": "0x00E100", "size": "0x129"},
            {"id": "3", "name": "OVERRIDES", "start": "0x00E229", "size": "0x5D0"},
            {"id": "4", "name": "BOOT", "start": "0x00F000", "size": "0x5"},
            {"id": "5", "name": "VECTORS", "start": "0x00FFF6", "size": "0xA"},
        ]}
        record = summarize_bank(0, dbg, "0xE000-0xFFFF", 0, extra_headroom=7)
        self.assertEqual(record["used"], 0xF3 + 0x129 + 0x5D0 + 0x5 + 0xA)
        self.assertEqual(record["free"], BANK_BYTES - record["used"])
        self.assertEqual(record["headroom_to_overlay"], 7)
        text = format_usage_report([record])
        self.assertIn("bank0", text)
        self.assertIn("free", text)
        # Optional HIGH tail segment is counted when present; absent it adds nothing.
        dbg_hi = {"seg": [*dbg["seg"],
                           {"id": "6", "name": "OVERRIDES_HI", "start": "0x00FF7A", "size": "0x20"}]}
        self.assertEqual(summarize_bank(0, dbg_hi, "0xE000-0xFFFF", 0)["used"], record["used"] + 0x20)

    def test_summarize_rejects_wrong_offset_and_missing_segments(self):
        dbg = {"seg": [{"id": "1", "name": "CODE", "start": "0x00C000", "size": "0x2A"}]}
        record = summarize_bank(1, dbg, "0xC000-0xDFFF", bank_image_offset(1))
        self.assertEqual(record["used"], 0x2A)
        self.assertEqual(record["free"], BANK_BYTES - 0x2A)
        with self.assertRaises(ValueError):
            summarize_bank(1, dbg, "0xC000-0xDFFF", 0)
        with self.assertRaises(ValueError):
            summarize_bank(0, {"seg": []}, "0xE000-0xFFFF", 0)


class TestNormalDevUntouched(unittest.TestCase):
    def test_normal_dev_profile_default_untouched(self):
        src = (ROOT / "tools" / "build_rom.py").read_text(encoding="utf-8")
        self.assertIn("default='dev'", src)

    def test_no_assert_in_linker_source(self):
        for name in ("tools/multibank_link.py", "tools/build_multibank_experimental.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            for line in text.splitlines():
                code = line.split("#", 1)[0].strip()
                if code.startswith("assert "):
                    self.fail(f"verification must not use assert (survive -O): {name}:{line!r}")


class TestExperimentalLinkerBuild(unittest.TestCase):
    @requires_cc65
    def test_rom_geometry_and_usage_reported(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "mb"
            run_profile(out, "debug")
            rom = out / "dev-multibank-experimental-not-compatible.pce"
            data = rom.read_bytes()
            self.assertEqual(len(data), IMAGE_BYTES)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest.get("profile"), "multibank-experimental")
            usage = manifest.get("bank_usage")
            self.assertIsInstance(usage, list)
            self.assertEqual(sorted(u["bank"] for u in usage), [0, 1, 2, 3, 4, 5, 6, 7])
            by_bank = {u["bank"]: u for u in usage}
            for b in (1, 2, 3, 4, 7):
                self.assertEqual(by_bank[b]["capacity"], BANK_BYTES)
                self.assertGreater(by_bank[b]["used"], 0)
                self.assertEqual(by_bank[b]["used"] + by_bank[b]["free"], BANK_BYTES)
            self.assertEqual(by_bank[0]["file_offset"], "$00000")
            self.assertEqual(by_bank[1]["file_offset"], "$02000")
            self.assertEqual(by_bank[2]["file_offset"], "$04000")
            self.assertEqual(by_bank[3]["file_offset"], "$06000")
            self.assertEqual(by_bank[4]["file_offset"], "$08000")
            self.assertEqual(by_bank[7]["file_offset"], "$0E000")
            # Bank0 table/BOOT/VECTORS untouched: existing verifier accepts it.
            from build_rom import verify_bank, parse_dbg
            bank0 = (out / "bank0.bin").read_bytes()
            dbg = parse_dbg((out / "dev.dbg").read_text(encoding="utf-8"))
            verify_bank(bank0, set(manifest["overridden_slots"]), dbg)
            # $E0BD still hits the dispatcher below the overlay floor.
            entry = bank0[3 * 0x3F + 1] | (bank0[3 * 0x3F + 2] << 8)
            labels = {s["name"]: int(s["val"], 0) for s in dbg.get("sym", [])
                      if s.get("type") == "lab" and "val" in s}
            self.assertEqual(entry, labels["api_slot_3F"])
            self.assertTrue(0xE100 <= entry < 0xE800)

    @requires_cc65
    def test_overflow_red_green(self):
        # RED: an 8 KiB-overflowing bank1 body cannot link (ld65 reports a
        # memory-area overflow). GREEN: the experimental linker maps that
        # failure to a hard ValueError naming the bank overflow.
        from build_multibank_experimental import run_profile
        giant_body = ('.setcpu "huc6280"\n.segment "CODE"\n'
                      '.res 9000, $EA\n')
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                run_profile(Path(td) / "overflow", "debug",
                            variant_sources={"body": giant_body})
            self.assertIn("overflow", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
