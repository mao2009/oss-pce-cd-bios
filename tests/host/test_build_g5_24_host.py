"""Host tests for the $24 EX_DOTMOD B1-analogous experimental wiring (Issue #46).

Synthetic only, no ./rom probing. RED->GREEN: missing source/wiring fails
first; implementation passes after. Real behavior is proved by
tests/integration/test_g5_dotmod_24.py; these host tests pin the builder
contract (stub default preserved, experimental opt-in, fail-closed guards).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# B1-analogous preservation-only scaffold bytes: PHP PHA PHX PHY PLY PLX PLA PLP RTS.
B1_BODY = bytes((0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60))


class BuildDotmod24HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from unittest.mock import patch
        import build_rom
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-24-devrom-")
        out = Path(cls._tmp.name) / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(out)]):
            assert build_rom.main() == 0
        cls.orig = out / "dev-only-not-compatible-syscard3.pce"
        assert cls.orig.is_file()
        cls.normal = cls.orig.read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sources_exist(self):
        src = (ROOT / "src" / "ex_dotmod.s").read_text(encoding="utf-8")
        self.assertIn(".export ex_dotmod_entry", src)
        self.assertIn('.segment "BOOT"', src)
        self.assertIn("Issue #46", src)
        self.assertIn("docs/46-ex-dotmod-contract.md", src)
        self.assertIn("B1-analogous", src)

    def test_builder_default_stub_unchanged(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-stub-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-stub",
                ["-D", "IPL_PUBLIC"], track=2)
            data = rom.read_bytes()
            tab = data[3 * 0x24:3 * 0x24 + 3]
            fb = syms["api_slot_24"]
            self.assertEqual(tuple(tab), (0x4C, fb & 0xFF, (fb >> 8) & 0xFF))
            # The $01 DEV service is excluded from G5, so G5 stubs need not equal
            # the normal DEV addresses; check the generated stub shape instead.
            self.assertEqual(data[fb - 0xE000:fb - 0xE000 + 3], bytes((0xA2, 0x24, 0x4C)))
            # Stub default must not link the experimental body.
            self.assertNotIn("ex_dotmod_entry", syms)
            self.assertNotIn(B1_BODY, data,
                             "stub default ROM must not contain the experimental body")
            import json
            man = json.loads((Path(td) / "manifest-host-stub-g5.json").read_text())
            self.assertEqual(man["cd_24"], "stub")
            self.assertNotIn("$24", man["experimental_slots"])
            self.assertNotIn("src/ex_dotmod.s", man["experimental_sources"])

    def test_stub_default_matches_pre_24_baseline(self):
        # Stub-default G5 ROM must be byte-for-byte identical to the pre-$24
        # baseline (same bytes as the pre-$25 baseline: the (stub, stub, stub)
        # default links proto/link/glue in the same order, so adding the
        # opt-in $24 path must not move a single byte).
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-byteid-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "byteid-stub",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="stub")
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertNotIn("ex_dotmod_entry", syms)
# combined-diet re-pin (this merge of agent/w13-g-arith-diet 9816516c
# + origin/main 51cd80a2): diets C (-39B $42/$43 tail share) + D (-4B
# slot_44 fold) + H (-18B slot_3C/3D/3F) + G-sin (-8B slot_45 MA_SIN
# arith diet) + G-extra (-4B slot_41/3E) all present; OVERRIDES start
# $E23D end $E7B4 size 0x578 (1400B = base 0x5C1 - 73); $E800 floor
# intact (headroom 0x4B). Rebuilt in the merged worktree with pinned
# cc65 71746c8; deterministic (DEV ROM SHA 08652c9b... across three
# independent rebuilds); cross-checked vs test-reported actuals.
# Byte-diff (DEV ROM file offsets, ref builds from `git archive` of
# both parents in /tmp): vs HEAD 9816516c 1112B in file 0xBE-0x7B8 =
# G-extra diet only (tail run 0x73B-0x7B8 pure -4 shift); vs MAIN
# 51cd80a2 328B in file 0xD3-0x7BC = G-sin diet only (3 -8 fixups:
# APITABLE 0xD3 slot $46 + 0xEE slot $4F + slot_41 JMP operand 0x411,
# BIT/BVC site 0x676, rewrite, -8 shifted tail; tail run 0x73B-0x7BC
# pure -8 shift); zero diffs at/above file 0x800 both ways
# (FALLBACK/BOOT/VECTORS + banks 1-31 identical). No unexplained delta.
# $2D re-pin (Issue #55, this branch): +2B SEI/RTS body (api_slot_2D $E296,
# `78 60`); FALLBACK 63->62 stubs so api_unimplemented $E23B->$E236 and all
# later overrides shift -5 (slots $1E/$21/$22/$23) or -3 ($2E-$4F);
# OVERRIDES $E238-$E7B1 size 0x57A, $E800 floor intact (headroom 0x4F).
# Byte-diff origin/main 00b497db vs branch (pinned cc65 71746c8, G5 stub
# image): 1359 diff bytes in file 0x5B-0x7B4 = 19 APITABLE JMP retargets
# (each matches its symbol delta) + 62 FALLBACK JMP retargets + 22
# LDX-imm cascade steps from the removed $2D stub + link-shifted OVERRIDES
# (14 bodies byte-identical; $41/$42/$45/$46 differ only by single -3
# absolute-operand fixups); BOOT/VECTORS/banks 1-31 identical, ROM size
# unchanged (262144). All seven stub-default builders converge to the same
# image; cross-checked vs test-reported actuals.
# $3B re-pin (Issue #69, merged with $2D/Issue #55): +24B slot_3B body
# (VDC DESR); FALLBACK 62->61 stubs so api_unimplemented $E236->$E231
# and all later overrides shift -5 more; OVERRIDES $E233-$E7C4 size
# 0x592 (net +19B), $E800 floor intact (headroom 0x3B); DEV ROM
# 3b533774... deterministic across rebuilds; merged-vs-main bindiff
# 1468 bytes in file 0x5B-0x7C4, zero at/above file 0x800. All seven
# stub-default builders converge to the same image; cross-checked
# vs test-reported actuals.
# $39 re-pin (Issue #67, merged with $2D/$3B): +24B slot_39 body
# (VDC MARR); FALLBACK 61->60 stubs so api_unimplemented $E231->$E22E
# and all later overrides shift -5 more; OVERRIDES $E22E-$E7D7 size
# 0x5AA (net +19B), $E800 floor intact (headroom 0x28); DEV ROM
# 8b6196b2... deterministic across rebuilds; merged-vs-main bindiff
# 1496 bytes in file 0x5B-0x7D7, zero at/above file 0x800. All seven
# stub-default builders converge to the same image; cross-checked
# vs test-reported actuals.
# $38 re-pin (Issue #66, merged with $2D/$3B/$39): +24B slot_38 body
# (VDC RCR); FALLBACK 60->59 stubs so api_unimplemented $E22E->$E229
# and all later overrides shift -5 more; OVERRIDES $E229-$E7EA size
# 0x5C2 (net +19B), $E800 floor intact (headroom 0x15); DEV ROM
# 265dc6e7... deterministic across rebuilds; merged-vs-main bindiff
# 1518 bytes in file 0x5B-0x7EA, zero at/above file 0x800. All seven
# stub-default builders converge to the same image; cross-checked
# vs test-reported actuals.
            # slot_44 trial_hi ROL diet re-pin (agent/mb-diet-B-20261202, Issues #926/#1020): -3B
# (slot_44.o 0x80->0x7D, OVERRIDES 0x5C2->0x5BF end $E7E7, headroom 0x18 below $E800);
# all seven stub-default builders still converge to the same image; cross-checked
# vs test-reported actuals.
            # R66 #1233 re-pin: the $44 bank5 dispatcher gained a 15 B runtime
            # caller-SP guard (caller SP < $09 now rejected), so bank0 OVERRIDES
            # shifts +15 B in every G5 stub-default image. Base 671c8a90 (parent
            # 31e27a6a, origin/main 9d485815); pinned cc65 71746c8; cross-checked
            # vs test-reported actuals. Pre-guard pin was af103c4b...
            # #1236 R1 (history): the $34 EX_DMAMOD direct body grew 40 -> 41 B
            # (+1 B) in lower OVERRIDES. The current pin is not a local value:
            # spec/rom_pins.json holds it, and PR #1254 re-pinned it for the
            # $42 MA_DIV16S normal-DEV bank4 migration.
            from rom_pins import approved_sha
            pinned = approved_sha("g5-stub-default/stub-stub-stub-stub")
            self.assertEqual(hashlib.sha256(data).hexdigest(), pinned,
                             "stub-default G5 ROM differs from the Issue #843 baseline")

    def test_builder_experimental_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-exp-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-exp",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="experimental")
            data = rom.read_bytes()
            body = syms["ex_dotmod_entry"]
            tab = data[3 * 0x24:3 * 0x24 + 3]
            self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            self.assertGreaterEqual(body, 0xF000)
            self.assertEqual(data[body - 0xE000:body - 0xE000 + 9], B1_BODY)
            self.assertNotEqual(B1_BODY[0], 0x60)  # not a bare RTS
            allowed = {0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60}
            for i, b in enumerate(B1_BODY):
                self.assertIn(b, allowed, f"body byte {i}: unexpected opcode")
            import json
            man = json.loads((Path(td) / "manifest-host-exp-g5.json").read_text())
            self.assertEqual(man["cd_24"], "experimental")
            self.assertIn("$24", man["experimental_slots"])
            self.assertIn("src/ex_dotmod.s", man["experimental_sources"])

    def test_builder_others_only_keep_24_stub(self):
        # Matrix corner (cd_4a/cd_25 experimental, cd_24 stub): $E06C stays on
        # the linked fallback; manifest lists $4A/$25 but not $24.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-others-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-others",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental", cd_24="stub")
            data = rom.read_bytes()
            self.assertNotIn("ex_dotmod_entry", syms)
            at_24 = 3 * 0x24
            fb = syms["api_slot_24"]
            self.assertEqual(data[at_24:at_24 + 3], bytes((0x4C, fb & 0xFF, fb >> 8)))
            import json
            man = json.loads((Path(td) / "manifest-host-others-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertNotIn("$24", man["experimental_slots"])
            self.assertEqual(man["cd_24"], "stub")

    def test_builder_combined_4a_25_24_wiring(self):
        # All three opt-ins together: $E0DE/$E06F/$E06C wired, windows are the
        # 6-window union, manifest lists all three slots.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-both-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-both",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental",
                cd_24="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x4A, "ex_memopen_entry"),
                                (0x25, "ex_scrmod_entry"),
                                (0x24, "ex_dotmod_entry")):
                body = syms[entry]
                tab = data[3 * slot:3 * slot + 3]
                self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            import json
            man = json.loads((Path(td) / "manifest-host-both-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertIn("$24", man["experimental_slots"])

    def test_builder_rejects_bad_cd_24(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-24-bad-") as td:
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "host-bad",
                    ["-D", "IPL_PUBLIC"], track=2, cd_24="sometimes")

    def test_redirect_helper_guards(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        bank = bytearray(b"\xff" * 0x2000)
        bank[3 * 0x24:3 * 0x24 + 3] = bytes((0x4C, 0x1D, 0xE2))
        body_at = 0xFA10
        bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x08, 0x48))
        out = beb._redirect_slot24_to_body(bytes(bank), 0xE21D, body_at)
        self.assertEqual(tuple(out[3 * 0x24:3 * 0x24 + 3]),
                         (0x4C, body_at & 0xFF, (body_at >> 8) & 0xFF))
        bank2 = bytearray(b"\xff" * 0x2000)
        bank2[3 * 0x24:3 * 0x24 + 3] = bytes((0x4C, 0x00, 0x00))
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bytes(bank2), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bytes(bank), 0xE21D, 0xE100)
        bank3 = bytearray(bytes(bank))
        assert len(bank3) >= 0x2000
        bank3[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x60, 0xEA))
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bytes(bank3), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bytes(bank), 0x1000, body_at)

    def test_redirect_span_boundaries(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        self.assertEqual(beb._SLOT24_BODY_LEN, 9)
        self.assertEqual(beb._SLOT24_BODY_LEN, len(B1_BODY))

        def bank_with(stub_addr, body_at, prologue=(0x08, 0x48)):
            bank = bytearray(b"\xff" * 0x2000)
            bank[3 * 0x24:3 * 0x24 + 3] = bytes((0x4C, stub_addr & 0xFF,
                                                  stub_addr >> 8))
            bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes(prologue)
            return bytes(bank)

        out = beb._redirect_slot24_to_body(bank_with(0xE21D, 0xFFED), 0xE21D, 0xFFED)
        self.assertEqual(tuple(out[3 * 0x24:3 * 0x24 + 3]), (0x4C, 0xED, 0xFF))
        for bad in (0xFFEE, 0xFFF5, 0xFFF6):
            with self.subTest(entry=hex(bad)):
                with self.assertRaises(ValueError):
                    beb._redirect_slot24_to_body(bank_with(0xE21D, bad), 0xE21D, bad)
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bank_with(0xE21D, 0xFFED, (0x60, 0xEA)),
                                         0xE21D, 0xFFED)
        with self.assertRaises(ValueError):
            beb._redirect_slot24_to_body(bank_with(0xE21D, 0xEFFF), 0xE21D, 0xEFFF)

    def test_windows_superset(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        base = beb.unified_api_windows(0xE10A)
        w24 = beb.unified_api_windows_24(0xE10A)
        w4a = beb.unified_api_windows_4a(0xE10A)
        w25 = beb.unified_api_windows_25(0xE10A)
        w4a25 = beb.unified_api_windows_4a_25(0xE10A)
        wall = beb.unified_api_windows_4a_25_24(0xE10A)
        # Re-pinned for the linked $02 CD_BASE override + G5 table redirect (3 B $02 window).
        self.assertEqual(len(base), 3 + 3 + 3)
        self.assertEqual(len(w24), 3 + 3 + 3 + 3)
        self.assertTrue(base < w24)
        self.assertEqual(w24 - base, set(range(3 * 0x24, 3 * 0x24 + 3)))
        self.assertEqual(len(wall), 3 + 3 + 3 + 3 + 3 + 3)
        self.assertTrue(w4a25 < wall)
        self.assertTrue(w24 < wall)
        self.assertEqual(wall - w4a25, set(range(3 * 0x24, 3 * 0x24 + 3)))
        # Default entry point unchanged (three windows only).
        import build_ipl_loader_g5_2base as b2
        self.assertEqual(b2.api_windows_for(0xE10A), base)


if __name__ == "__main__":
    unittest.main()
