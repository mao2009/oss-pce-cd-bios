"""Build-structure contracts for slot $33 (Issue #61/#1193).

$33 EX_DSPOFF is a normal DEV override linked in OVERRIDES_HI ($FF7A-$FFF5,
src/overrides/slot_33.s), so the normal $E099 table entry resolves to that
linked body. The experimental System-Card-sized DEV image additionally links
the NEED_CR33 head of the project-own DEV CR-family unit (src/ex_cr_family.s,
Issue #843 single source) into its BOOT region and redirects its own $E099 table
entry to that head (tools/build_experimental_bios_boot.py); the normal linked
body and the experimental BOOT copy must stay distinct addresses.

No emulator and no real-core run here; the pinned real-core execution lives in
tests/integration/test_ex_dspoff_real_core.py. NOT the reference System Card ABI:
reference mapping stays HYPOTHESIS, ABI VERIFIED stays 0/81, DEV_CALLABLE stays 0,
release_eligible stays False. Commercial media is never touched (NOT_RUN).
"""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from tools.environment import requires_cc65  # noqa: E402

EXP_BOOT = ROOT / "src" / "experimental_bios_boot.s"
FAMILY = ROOT / "src" / "ex_cr_family.s"
SLOT = 0x33
TABLE_AT = 3 * SLOT  # file offset of the $E099 table entry (table starts at $E000)
OVERLAY_START, OVERLAY_END = 0x0800, 0x1000  # file offsets of CPU $E800-$EFFF


def _parse_labels(text):
    import re
    result = {}
    for address, name in re.findall(r"^al ([0-9A-Fa-f]{6}) \.([A-Za-z_][A-Za-z_0-9]*)$", text, re.M):
        value = int(address, 16)
        if result.setdefault(name, value) != value:
            raise ValueError(f"contradictory addresses for label {name}")
    return result


class ExperimentalSlot33SourceTests(unittest.TestCase):
    """cc65-independent source contracts: the wiring is experimental-only."""

    def test_entry_lives_in_the_family_unit_and_is_referenced_by_boot(self):
        source = EXP_BOOT.read_text(encoding="utf-8")
        # Single source of truth: the processing logic lives in the family
        # unit (NEED_CR33 head), not duplicated in the boot source.
        self.assertNotIn('.include "ex_dspoff.s"', source)
        self.assertNotIn("and #$3F", source)
        self.assertNotIn("ora #$80", source)
        self.assertIn("src/ex_cr_family.s", source)
        for phrase in ("NOT a compatible System Card BIOS", "release_eligible=false",
                       "outside the builder's first-4KiB identity window"):
            self.assertIn(phrase, source)
        family = FAMILY.read_text(encoding="utf-8")
        self.assertIn(".ifdef NEED_CR33", family)
        self.assertIn("experimental_slot_33:", family)
        self.assertIn("and #$3F", family)

    def test_family_export_survives_for_the_link(self):
        self.assertIn(".export ex_dspoff, experimental_slot_33",
                      FAMILY.read_text(encoding="utf-8"))

    def test_normal_rom_has_override_for_slot_33(self):
        from build_rom import overrides
        self.assertIn(SLOT, set(overrides()))
        self.assertTrue((ROOT / "src" / "overrides" / "slot_33.s").exists())

    def test_spec_ledger_still_describes_the_normal_rom(self):
        # The ledger tracks the normal DEV ROM, where $33 is now a linked
        # OVERRIDES_HI override; the experimental BOOT wiring is recorded in
        # the experimental manifest instead.
        data = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
        entry = next(s for s in data["slots"] if s.get("candidate_name") == "EX_DSPOFF")
        self.assertIsNotNone(entry["implementation"])
        self.assertEqual(entry["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(entry["state"], "NOT_READY")
        self.assertIsNone(entry["approval"]["approved_by"])
        implemented = [s for s in data["slots"] if s.get("implementation")]
        # Re-pinned for the linked $02 CD_BASE override + G5 table redirect (34/81 DEV).
        self.assertEqual(len(implemented), 34)
        self.assertEqual(len(data["slots"]) - len(implemented), 47)

    def test_api_slot_mapping_is_unchanged(self):
        slots = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))["slots"]
        entry = next(s for s in slots if s.get("id") == SLOT)
        self.assertEqual(entry["candidate_name"], "EX_DSPOFF")
        # The table layout ($E000 + 3 * slot) makes slot $33 the $E099 entry.
        self.assertEqual(0xE000 + 3 * SLOT, 0xE099)

    def test_identity_check_is_complete(self):
        builder = (ROOT / "tools" / "build_experimental_bios_boot.py").read_text(encoding="utf-8")
        # The $E000-$EFFF identity check stays exact (no masked bytes, no
        # per-slot exclusion). When a G5 fail-closed slot legitimately shifts
        # the API area -- and always, since this link excludes the normal-DEV
        # LOGO_CALL wrapper (Issue #1248) -- the expectation is an API-only
        # reference linked from the same object set, never a relaxed comparison.
        self.assertIn("validate_prepatch_api_area(", builder)
        self.assertIn("api_reference=api_reference.read_bytes())", builder)
        self.assertNotIn("if bank_bytes[:0x1000] != original[:0x1000]:", builder)
        self.assertNotIn("if i in range(3 * 0x33, 3 * 0x33 + 3):", builder)


@requires_cc65
class ExperimentalSlot33BuildTests(unittest.TestCase):
    """The wired experimental image vs the untouched normal ROM (needs pinned cc65)."""

    @classmethod
    def setUpClass(cls):
        from build_rom import build
        from build_experimental_bios_boot import (ROM_NAME, build_experimental_bios_boot,
                                                  build_experimental_payload)
        cls.tmp = Path(tempfile.mkdtemp(prefix="pce-dspoff-real-host-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        # Normal DEV ROM (must stay byte-identical to a fresh rebuild).
        cls.normal_path = build(cls.tmp / "normal", root=ROOT)
        cls.normal = cls.normal_path.read_bytes()
        # Minimal synthetic medium: the wiring must never depend on private media.
        sys.path.insert(0, str(ROOT / "tests" / "integration"))
        import make_cd_image
        from experimental_track_selection import selection_from_cue, snapshot_media
        single_dir = cls.tmp / "single"
        make_cd_image.build_image(single_dir)
        cue = single_dir / make_cd_image.CUE_NAME
        payload, _ = build_experimental_payload(cls.tmp / "payload", "debug")
        raw = bytearray((cue.parent / make_cd_image.BIN_NAME).read_bytes())
        from build_cdload_exec import USER_OFFSET, encode_sector
        raw[0 * make_cd_image.RAW_BYTES + USER_OFFSET:0 * make_cd_image.RAW_BYTES + USER_OFFSET + 2048] = encode_sector(0, payload)
        (cue.parent / make_cd_image.BIN_NAME).write_bytes(bytes(raw))
        cue = snapshot_media(cue, cls.tmp / "mounted")
        cls.cue_path = cue
        if str(cue.resolve()).startswith(str((ROOT / "rom").resolve())):
            raise ValueError("synthetic medium must not live under ./rom")
        out = cls.tmp / "exp"
        cls.exp_path = build_experimental_bios_boot(cls.normal_path, out, "debug", cue, payload)
        cls.exp = cls.exp_path.read_bytes()
        cls.labels = _parse_labels((out / "experimental-boot.lbl").read_text(encoding="utf-8"))
        cls.normal_labels = _parse_labels((cls.tmp / "normal" / "dev.lbl").read_text(encoding="utf-8"))
        cls.manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))

    def test_normal_rom_now_links_the_override(self):
        table = bytes(self.normal[TABLE_AT:TABLE_AT + 3])
        self.assertEqual(table[0], 0x4C)  # JMP absolute
        target = table[1] | (table[2] << 8)
        linked = self.normal_labels["api_slot_33"]
        # The table resolves to the link-map symbol, and that symbol is in the
        # fixed OVERRIDES_HI tail (never the experimental BOOT copy).
        self.assertEqual(target, linked)
        self.assertGreaterEqual(linked, 0xFF7A)
        self.assertLessEqual(linked, 0xFFF5)
        boot = self.labels["experimental_slot_33"]
        self.assertNotEqual(linked, boot)
        self.assertLess(boot, 0xFF7A)
        # The linked body is the real override (PHP, PHA prologue), not a stub.
        self.assertEqual(bytes(self.normal[target - 0xE000:target - 0xE000 + 2]), bytes((0x08, 0x48)))


    def test_normal_rom_probe_overlay_stays_padding(self):
        self.assertEqual(self.normal[OVERLAY_START:OVERLAY_END], b"\xff" * 0x800)

    def test_experimental_table_redirects_only_documented_windows(self):
        # TRIPLE adaptation (G5 triple-link, issue #787): the triple image wires
        # slot $33 (this test's redirect), slot $02 ($E006 table redirect to the
        # proto; re-pinned for the linked $02 CD_BASE override + G5 table
        # redirect, the linked wrapper body itself is untouched) and slot $03
        # (Agent-B link V1 $E009 table redirect). The
        # fail-closed invariant is unchanged in spirit: the API-area diff vs
        # the normal DEV ROM is EXACTLY the three documented windows, nothing
        # else. Agent B's source and PR are untouched; only this branch's
        # expectation follows the triple image.
        body = self.labels["experimental_slot_33"]
        # 29-byte head span must end at or before $FFF6 (Issue #843 boundary).
        self.assertTrue(0xF000 <= body <= 0xFFF6 - 29, f"head ${body:04X} outside BOOT")
        table = bytes(self.exp[TABLE_AT:TABLE_AT + 3])
        self.assertEqual(table, bytes((0x4C, body & 0xFF, body >> 8)))
        slot02 = self.labels["api_slot_02"]
        proto = self.labels["cd_base_proto_entry"]
        link = self.labels["cd_read_link_entry"]
        self.assertTrue(0xF000 <= link < 0xFFF6, f"link ${link:04X} outside BOOT")
        masked = bytearray(self.exp[:0x1000])
        masked[TABLE_AT:TABLE_AT + 3] = self.normal[TABLE_AT:TABLE_AT + 3]
        masked[3 * 0x02:3 * 0x02 + 3] = self.normal[3 * 0x02:3 * 0x02 + 3]
        masked[3 * 0x03:3 * 0x03 + 3] = self.normal[3 * 0x03:3 * 0x03 + 3]
        # Issue #1248: the experimental link excludes the LOGO_CALL wrapper,
        # so the normal DEV wrapper region ($E737, 19 B) is a fourth,
        # documented difference window (masked here, pinned in
        # test_1248_normal_boot_logo).
        _wrapper = bytes.fromhex("08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60")
        _at = self.normal[:0x1000].find(_wrapper)
        self.assertGreaterEqual(_at, 0)
        masked[_at:_at + len(_wrapper)] = self.normal[_at:_at + len(_wrapper)]
        self.assertEqual(bytes(masked), self.normal[:0x1000])
        # The second window is the union's documented slot-$02 table redirect.
        self.assertEqual(bytes(self.exp[3 * 0x02:3 * 0x02 + 3]),
                         bytes((0x4C, proto & 0xFF, proto >> 8)))
        self.assertEqual(self.exp[slot02 - 0xE000:slot02 - 0xE000 + 5],
                         self.normal[slot02 - 0xE000:slot02 - 0xE000 + 5])
        # The third window is the triple's documented slot-$03 JMP-link redirect.
        self.assertEqual(bytes(self.exp[3 * 0x03:3 * 0x03 + 3]),
                         bytes((0x4C, link & 0xFF, (link >> 8) & 0xFF)))

    def test_experimental_body_matches_the_family_head_prologue(self):
        body = self.labels["experimental_slot_33"]
        off = body - 0xE000
        self.assertEqual(bytes(self.exp[off:off + 2]), bytes((0x08, 0x48)))  # PHP, PHA
        self.assertEqual(self.labels.get("ex_dspoff"), body)
        # The shared reject/tail the head branches to: BOOT placement with
        # exact expected bytes (Issue #843 protection boundary).
        tail = self.labels["cr_tail_publish"]
        reject = self.labels["cr_reject"]
        self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4, f"reject ${reject:04X}")
        self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13, f"tail ${tail:04X}")
        self.assertEqual(bytes(self.exp[reject - 0xE000:reject - 0xE000 + 4]),
                         bytes((0x68, 0x28, 0x38, 0x60)))
        self.assertEqual(bytes(self.exp[tail - 0xE000:tail - 0xE000 + 13]),
                         bytes((0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00, 0x68, 0x53,
                                0x01, 0x68, 0x28, 0x18, 0x60)))

    def test_experimental_manifest_records_the_wiring_and_gates(self):
        slot33 = self.manifest["experimental_slot_33"]
        body = self.labels["experimental_slot_33"]
        self.assertEqual(slot33["table_entry"], "0xE099")
        self.assertEqual(slot33["body"], f"{body:#06x}")
        self.assertIn("NOT the reference ABI", slot33["contract"])
        self.assertFalse(self.manifest["release_eligible"])
        self.assertEqual(self.manifest["system_card_abi"], "NO_CLAIM")
        self.assertFalse(self.manifest["dev_callable"])
        self.assertFalse(self.manifest["private_media_used"])
        self.assertEqual(self.manifest["symbols"]["experimental_slot_33"], body)

    def test_experimental_overlay_window_stays_padding(self):
        self.assertEqual(self.exp[OVERLAY_START:OVERLAY_END], b"\xff" * 0x800)

    def test_commercial_media_is_not_run(self):
        # Public tests stay reproducible without private media: the only medium
        # consumed is the synthetic cue built above (./rom is never read).
        self.assertTrue(str(self.cue_path.resolve()).startswith(str(self.tmp.resolve())))
        self.assertFalse(str(self.cue_path.resolve()).startswith(str((ROOT / "rom").resolve())))


if __name__ == "__main__":
    unittest.main()
