"""Issue #1248: minimal normal-DEV-boot logo display (focused host tests).

(a) normal DEV ROM links bank7 code_data and bank0 LOGO_CALL outside $E800-$EFFF;
(b) the boot path calls logo_display_call exactly once before the loop;
(c) G5 images contain no logo call and no bank7 dependency;
(d) the wrapper preserves the documented MPR6/stack contract.

Host-model/link checks only: no Geargrafx execution, no real-core render or
VRAM comparison is claimed. No ./rom/ access. Rom pins are not updated here.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from environment import requires_cc65  # noqa: E402
from build_rom import parse_dbg  # noqa: E402

BOOT_S = ROOT / "src" / "boot.s"
WRAPPER_S = ROOT / "src" / "display" / "logo_display_call.s"
MAIN_S = ROOT / "src" / "bank7" / "code_logo_display.s"
BANK7_CFG = ROOT / "src" / "bank7.cfg"
DEV_MAP = ROOT / "spec" / "multibank_map_dev.json"

# Linked wrapper bytes (LOGO_DATA_PRESENT=1): PHP PHA TMA #$40 PHA SEI
# LDA #7 TAM #$40 JSR $C000 PLA TAM #$40 PLA PLP RTS.
WRAPPER_BYTES = bytes.fromhex("08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60")


def _labels(lbl_path):
    labels = {}
    for line in Path(lbl_path).read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == "al":
            try:
                labels[parts[2].lstrip(".")] = int(parts[1], 16)
            except ValueError:
                continue
    return labels


def _segments(dbg):
    segs = {}
    for seg in dbg.get("seg", []):
        size = int(seg.get("size", "0"), 0)
        if size:
            segs[seg["name"]] = (int(seg["start"], 0), size)
    return segs


@requires_cc65
class NormalDevLogoLinkTests(unittest.TestCase):
    """(a) + (b)+(d) bytes: one normal DEV build shared by this class."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="1248-normal-boot-")
        cls.out = Path(cls._tmp.name) / "out"
        from build_rom import build
        cls.rom_path = build(cls.out, "debug", root=ROOT)
        cls.rom = cls.rom_path.read_bytes()
        cls.labels = _labels(cls.out / "dev.lbl")
        cls.dbg = parse_dbg((cls.out / "dev.dbg").read_text(encoding="utf-8"))
        cls.manifest = json.loads((cls.out / "manifest.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_a_dev_map_declares_bank7_code_data_mirroring_experimental(self):
        dev = json.loads(DEV_MAP.read_text(encoding="utf-8"))
        exp = json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))
        self.assertEqual(dev["banks"]["7"], exp["banks"]["7"])
        self.assertEqual(dev["banks"]["7"]["role"], "code_data")
        self.assertTrue(BANK7_CFG.is_file())

    def test_a_rom_is_256kib_with_bank7_linked_at_window(self):
        self.assertEqual(len(self.rom), 262144)
        bank7 = self.rom[7 * 8192:8 * 8192]
        self.assertNotEqual(bank7, b"\xff" * 8192)
        self.assertEqual(bank7[0], 0x08)  # logo_display_main first opcode PHP at $C000
        segs = _segments(parse_dbg((self.out / "bank7.dbg").read_text(encoding="utf-8")))
        self.assertEqual(segs["LOGO_MAIN"], (0xC000, 248))
        self.assertEqual(segs["LOGO_DATA"][0], 0xD000)
        self.assertEqual(segs["LOGO_DATA"][1], 3360)
        self.assertIn("bank7_sha256", self.manifest)
        usage = {row["bank"]: row for row in self.manifest["bank_usage"]}
        self.assertEqual(usage[7]["used"], 3608)
        self.assertEqual(usage[7]["free"], 4584)

    def test_a_logo_call_segment_linked_outside_probe_overlay_and_reserved_stays_ff(self):
        segs = _segments(self.dbg)
        self.assertIn("LOGO_CALL", segs)
        start, size = segs["LOGO_CALL"]
        self.assertEqual(size, len(WRAPPER_BYTES))
        # LOGO_CALL floats after OVERRIDES_HI to preserve OVERRIDES headroom and
        # the diagnostic-tail gap; it must stay outside $E800-$EFFF and vectors.
        self.assertGreater(start, 0xEFFF)
        self.assertLessEqual(start + size, 0xFFF6)
        self.assertEqual(self.labels["logo_display_call"], start)
        # $E800-$EFFF diagnostic probe overlay remains pure $FF padding.
        self.assertEqual(self.rom[0x800:0x1000], b"\xff" * 0x800)
        off = start - 0xE000
        self.assertEqual(self.rom[off:off + size], WRAPPER_BYTES)

    def test_c_verify_bank_rejects_a_logo_call_into_boot(self):
        """CR-04: the exact-entry check, not only the coarse $F000-$FFF5 range.

        $F000-$FFF5 also covers BOOT and OVERRIDES_HI, so a call into another
        routine must be rejected by the linked-entry comparison.
        """
        from build_rom import overrides, verify_bank
        bank = bytearray(self.rom[:0x2000])
        target = self.labels["logo_display_call"]
        needle = bytes((0x20, target & 0xFF, target >> 8))  # JSR logo_display_call
        pos = bank.index(needle, 0x1000)  # reset diagnostic in BOOT
        bank[pos + 1] = 0x00
        bank[pos + 2] = 0xF0  # retarget to the BOOT entry $F000
        with self.assertRaisesRegex(ValueError, r"!= linked LOGO_CALL entry"):
            verify_bank(bytes(bank), set(overrides()), self.dbg)
        verify_bank(bytes(self.rom[:0x2000]), set(overrides()), self.dbg)  # control

    def test_b_boot_calls_logo_exactly_once_before_loop_in_source_and_rom(self):
        src = BOOT_S.read_text(encoding="utf-8")
        self.assertEqual(src.count("jsr logo_display_call"), 1)
        self.assertLess(src.index("jsr logo_display_call"), src.index("@loop:"))
        self.assertEqual(src.count(".word reset_not_implemented"), 1)
        self.assertEqual(src.count(".word irq_not_implemented"), 4)
        reset = int.from_bytes(self.rom[0x1FFE:0x2000], "little")
        self.assertEqual(reset, 0xF000)
        at = reset - 0xE000
        target = self.labels["logo_display_call"]
        # Issue #1274 adds the JMP into the normal DEV boot continuation after
        # the logo call; the stop loop follows it (unreachable in this build).
        cont = self.labels["boot_cd_continue"]
        expected = (bytes.fromhex("78 a2 ff 9a a9 f8 53 02 20")
                    + bytes((target & 0xFF, target >> 8))
                    + bytes.fromhex("4c")
                    + bytes((cont & 0xFF, cont >> 8))
                    + bytes.fromhex("80 fe"))
        self.assertEqual(self.rom[at:at + len(expected)], expected)

    def test_b_boot_sets_up_only_the_contract_before_the_call(self):
        lines = [line.split(";", 1)[0].strip().lower()
                 for line in BOOT_S.read_text(encoding="utf-8").splitlines()]
        lines = [line for line in lines if line]
        jsr = lines.index("jsr logo_display_call")
        before = lines[:jsr]
        # SP=$FF (>= $0E floor) and MPR1=$F8 are the only setup before JSR.
        self.assertIn("txs", before)
        self.assertIn("ldx #$ff", before)
        self.assertIn("lda #$f8", before)
        self.assertIn("tam #$02", before)  # TAM mask $02 selects MPR1
        self.assertNotIn("tam #$40", before)  # boot never switches MPR6 itself
        for forbidden in ("bra", "bne", "beq", "jmp"):
            # No waiting/delay/branching was added before the call.
            self.assertNotIn(forbidden, before[before.index("txs") + 1:])

    def test_d_wrapper_source_preserves_mpr6_and_stack_contract(self):
        text = WRAPPER_S.read_text(encoding="utf-8")
        self.assertIn("$0E", text)  # caller SP floor documented at the wrapper
        self.assertIn("MPR1 = $F8", text)
        self.assertIn("preserved", text)
        code = [line.split(";", 1)[0].strip().lower()
                for line in text.splitlines() if line.split(";", 1)[0].strip()]
        code = [line for line in code if not line.startswith(".")
                and not line.endswith(":")]
        self.assertEqual(code, ["php", "pha", "tma #$40", "pha", "sei",
                                "lda #logo_data_bank", "tam #$40", "jsr $c000",
                                "pla", "tam #$40", "pla", "plp", "rts"])
        main = MAIN_S.read_text(encoding="utf-8")
        self.assertIn("$0E", main)
        self.assertIn("NEVER switches MPR6", main)


@requires_cc65
class G5LogoExclusionTests(unittest.TestCase):
    """(c): a built G5 image has no logo call and no bank7 dependency."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="1248-g5-logo-")
        cls.out = Path(cls._tmp.name) / "g5"
        from build_dev_g5 import run_profile
        cls.rom_path = run_profile(cls.out, "debug")
        cls.rom = cls.rom_path.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_c_g5_image_is_256kib_bank0_plus_ff_padding(self):
        self.assertEqual(len(self.rom), 262144)
        # Bank7 (and every non-bank0 bank) is $FF padding: no bank7 dependency.
        self.assertEqual(self.rom[7 * 8192:8 * 8192], b"\xff" * 8192)
        self.assertEqual(self.rom[8192:], b"\xff" * (len(self.rom) - 8192))

    def test_c_g5_contains_no_wrapper_bytes_and_no_logo_boot_shape(self):
        self.assertNotIn(WRAPPER_BYTES, self.rom[:8192])
        reset = int.from_bytes(self.rom[0x1FFE:0x2000], "little")
        at = reset - 0xE000
        # G5 reset is the experimental sequence (SEI CLD LDA #$FF TAM #$01 ...),
        # not the normal-DEV logo shape (SEI LDX #$FF TXS ... JSR).
        self.assertEqual(self.rom[at:at + 3], bytes.fromhex("78 d8 a9"))
        self.assertNotIn(bytes.fromhex("78 a2 ff 9a a9 f8 53 02 20"), self.rom[:8192])

    def test_c_g5_builders_do_not_link_the_logo_wrapper(self):
        # Compile-time/link exclusion: G5 builders link bank0 API objects only;
        # neither boot.s nor the wrapper object is assembled by them.
        for rel in ("tools/build_dev_g5.py", "tools/build_experimental_bios_boot.py",
                    "tools/build_ipl_loader_g5.py", "tools/build_ipl_loader_g5_2base.py"):
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("logo_display_call", text, rel)
            if rel != "tools/build_dev_g5.py":
                # Explicit opt-out at every assemble_api_objects call site.
                self.assertIn("include_logo_wrapper=False", text, rel)
        # The guard in boot.s is compile-time: LOGO_DATA_PRESENT=0 removes the call.
        boot = BOOT_S.read_text(encoding="utf-8")
        self.assertIn(".ifndef LOGO_DATA_PRESENT", boot)
        self.assertIn(".if LOGO_DATA_PRESENT", boot)
        multibank = (ROOT / "tools" / "build_multibank_experimental.py").read_text(encoding="utf-8")
        self.assertIn("LOGO_DATA_PRESENT=0", multibank)


if __name__ == "__main__":
    unittest.main()
