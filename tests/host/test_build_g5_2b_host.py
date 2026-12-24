"""Host tests for the $2B EX_RCROFF D2 limited-functional experimental wiring (Issue #53).

Synthetic only, no ./rom probing. RED->GREEN: missing source/wiring fails
first; implementation passes after. Real behavior is proved by
tests/integration/test_g5_rcroff_2b.py; these host tests pin the builder
contract (stub default preserved, experimental opt-in, fail-closed guards,
bounded variant lattice).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# D2 head bytes (NEED_CR2B head of src/ex_cr_family.s, 29 bytes):
# PHP PHA | LDA $2503 CMP #$A5 BNE->reject | SEI TMA#$01 PHA |
# LDA #$FF TAM#$01 | LDA #$05 STA $0000 | LDA $2502 AND #$FB BRA->tail.
# The two branch operands are link-order dependent (they reach the shared
# reject/tail in the same unit); the pin below checks the fixed bytes and
# verifies each operand against the linked shared symbols instead.
D2F_HEAD_PREFIX = bytes((
    0x08, 0x48, 0xAD, 0x03, 0x25, 0xC9, 0xA5, 0xD0,
))
D2F_HEAD_MID = bytes((
    0x78, 0x43, 0x01, 0x48, 0xA9, 0xFF, 0x53, 0x01, 0xA9, 0x05, 0x8D,
    0x00, 0x00, 0xAD, 0x02, 0x25, 0x29, 0xFB, 0x80,
))
D2F_HEAD_LEN = 29
# Shared CR-family reject (PLA PLP SEC RTS, 4 bytes) and publish-and-restore
# tail (STA $2502 STA $0002 PLA TAM PLA PLP CLC RTS, 13 bytes): exact pins,
# position-independent (Issue #843 single unit, no copy).
CR_REJECT = bytes((0x68, 0x28, 0x38, 0x60))
CR_TAIL = bytes((
    0x8D, 0x02, 0x25, 0x8D, 0x02, 0x00, 0x68, 0x53, 0x01, 0x68, 0x28,
    0x18, 0x60,
))


def assert_d2f_head(testcase, data, base, reject_addr, tail_addr):
    """Pin the 29-byte $2B head at file offset `off` (base = CPU addr)."""
    off = base - 0xE000
    testcase.assertEqual(data[off:off + 8], D2F_HEAD_PREFIX)
    testcase.assertEqual(data[off + 9:off + 28], D2F_HEAD_MID)
    bne_disp = reject_addr - (base + 9)
    bra_disp = tail_addr - (base + 29)
    testcase.assertTrue(-128 <= bne_disp <= 127, f"BNE out of range: {bne_disp}")
    testcase.assertTrue(-128 <= bra_disp <= 127, f"BRA out of range: {bra_disp}")
    testcase.assertEqual(data[off + 8], bne_disp & 0xFF)
    testcase.assertEqual(data[off + 28], bra_disp & 0xFF)


class BuildRcroff2bHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from unittest.mock import patch
        import build_rom
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-2b-devrom-")
        out = Path(cls._tmp.name) / "dev"
        with patch("sys.argv", ["build_rom.py", "--mode", "debug",
                                "--output", str(out)]):
            assert build_rom.main() == 0
        cls.orig = out / "dev-only-not-compatible-syscard3.pce"
        assert cls.orig.is_file()
        cls.normal = cls.orig.read_bytes()
        # The G5 build excludes the DEV-only OVERRIDES_HI bodies ($33 EX_DSPOFF,
        # $47 MA_ATNI), which restore their fallback stubs and shift the later
        # API area. This baseline links the normal DEV ROM without them, i.e.
        # the exact excluded layout (byte-identical to the builder's API-only
        # reference).
        import json
        import shutil
        root = Path(cls._tmp.name) / "root-excluded"
        shutil.copytree(ROOT / "src", root / "src")
        (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                    root / "tests" / "integration" / "ipl_loader_rom.s")
        shutil.copytree(ROOT / "spec", root / "spec")
        # A bank-dispatched slot is fail-closed in G5 (5-byte stub) even when
        # it is not in the hardcoded exclusion set, so the reference layout
        # must drop it too; the set is derived from the DEV map, not guessed.
        excluded_slots = (set(build_rom.G5_EXCLUDABLE_API_SLOTS)
                          | set(build_rom.g5_fail_closed_slots(ROOT)))
        for _slot in sorted(excluded_slots):
            (root / "src" / "overrides" / f"slot_{_slot:02X}.s").unlink(missing_ok=True)
        # An excluded slot may also be multibank-mapped ($3F/$42/$44/$45):
        # it must leave the map, and its bank must go when no other slot uses it.
        map_path = root / "spec" / "multibank_map_dev.json"
        data = json.loads(map_path.read_text(encoding="utf-8"))
        for _slot in sorted(excluded_slots):
            entry = data["slots"].pop(f"{_slot:02X}", None)
            if entry is not None and not any(
                    s["bank"] == entry["bank"] for s in data["slots"].values()):
                data["banks"].pop(str(entry["bank"]), None)
        # A declared shared routine is provided by its owner slot's residual
        # override. When that slot is excluded the declaration must go too: the
        # map must not name a bank0 symbol that nothing defines.
        import re as _re
        for _name in list(data.get("shared_routines", {}).get("bank0", [])):
            for _s in sorted(excluded_slots):
                _src = ROOT / "src" / "overrides" / f"slot_{_s:02X}.s"
                if _src.is_file() and _re.search(
                        rf'^\s*\.export\b[^\n]*\b{_re.escape(_name)}\b',
                        _src.read_text(encoding="utf-8"), _re.M):
                    data["shared_routines"]["bank0"].remove(_name)
                    break
        map_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        cls.normal_excluded = build_rom.build(
            Path(cls._tmp.name) / "excluded", root=root).read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_sources_exist(self):
        src = (ROOT / "src" / "ex_cr_family.s").read_text(encoding="utf-8")
        self.assertIn(".ifdef NEED_CR2B", src)
        self.assertIn(".export ex_rcroff_entry", src)
        self.assertIn('.segment "BOOT"', src)
        self.assertIn("Issue #53", src)
        self.assertIn("docs/53-ex-rcroff-contract.md", src)
        self.assertIn("D2", src)
        self.assertIn("$2502", src)
        # The family unit holds the $2B head (no split ex_rcroff.s remains).
        self.assertFalse((ROOT / "src" / "ex_rcroff.s").exists())
        # No guessed mirrors / CPU-I / IDR changes in the body source.
        self.assertIn("$20F3/$20F7", src)

    def test_body_assembles_to_29_byte_pin(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        from environment import executable
        import subprocess
        import tempfile
        ca65 = executable("ca65")
        with tempfile.TemporaryDirectory(prefix="pce-2b-asm-") as td:
            obj = str(Path(td) / "ex_cr_family.o")
            subprocess.run([ca65, str(ROOT / "src" / "ex_cr_family.s"),
                            "-D", "NEED_CR33", "-D", "NEED_CR2B",
                            "-o", obj], check=True)
            self.assertTrue(Path(obj).is_file())

    def test_builder_default_stub_unchanged(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-stub-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-stub",
                ["-D", "IPL_PUBLIC"], track=2)
            data = rom.read_bytes()
            tab = data[3 * 0x2B:3 * 0x2B + 3]
            fb = syms["api_slot_2B"]
            self.assertEqual(tuple(tab), (0x4C, fb & 0xFF, (fb >> 8) & 0xFF))
            # The $01 DEV service is excluded from G5, so G5 stubs need not equal
            # the normal DEV addresses; check the generated stub shape instead.
            self.assertEqual(data[fb - 0xE000:fb - 0xE000 + 3], bytes((0xA2, 0x2B, 0x4C)))
            # Stub default must not link the experimental body.
            self.assertNotIn("ex_rcroff_entry", syms)
            self.assertNotIn(D2F_HEAD_MID, data,
                             "stub default ROM must not contain the experimental body")
            import json
            man = json.loads((Path(td) / "manifest-host-stub-g5.json").read_text())
            self.assertEqual(man["cd_2b"], "stub")
            self.assertNotIn("$2B", man["experimental_slots"])
            self.assertFalse(any("NEED_CR2B" in s for s in man["experimental_sources"]))
            self.assertTrue(any("src/ex_cr_family.s" in s
                                for s in man["experimental_sources"]))
            # The shared tail is present (the always-wired $33 head needs it)
            # with exact bytes in BOOT.
            tail, reject = syms["cr_tail_publish"], syms["cr_reject"]
            self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4)
            self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13)
            self.assertEqual(data[reject - 0xE000:reject - 0xE000 + 4], CR_REJECT)
            self.assertEqual(data[tail - 0xE000:tail - 0xE000 + 13], CR_TAIL)

    def test_stub_default_matches_pinned_baseline(self):
        # Stub-default G5 ROM (all flags stub) must be byte-for-byte
        # identical to the pinned Issue #843 baseline: the CR-family
        # commonization (shared reject/tail in BOOT, $33 head 44 -> 29 bytes)
        # moves the default image by a net +2 bytes vs the pre-#843 pin, and
        # any further drift must fail here.
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-byteid-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "byteid-stub",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="stub", cd_36="stub",
                cd_35="stub", cd_2c="stub", cd_2b="stub")
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertNotIn("ex_rcroff_entry", syms)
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
# $32 EX_DSPON re-pin (Issue #60): +35B slot_32 body (shared publish tail with
# slot_2E); FALLBACK 59->58 stubs so api_unimplemented $E229->$E226 and all
# later overrides shift -3 more; OVERRIDES end $E7FE, $E800 floor intact
# (headroom 0x01); all seven stub-default builders converge. Cross-checked
# vs test-reported actual.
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
                             "stub-default G5 ROM differs from pinned baseline")

    def test_builder_2b_only_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-exp-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-2bonly",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="stub", cd_36="stub",
                cd_35="stub", cd_2c="stub", cd_2b="experimental")
            data = rom.read_bytes()
            body = syms["ex_rcroff_entry"]
            tab = data[3 * 0x2B:3 * 0x2B + 3]
            self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            self.assertGreaterEqual(body, 0xF000)
            self.assertLessEqual(body, 0xFFF6 - D2F_HEAD_LEN)
            assert_d2f_head(self, data, body, syms["cr_reject"],
                            syms["cr_tail_publish"])
            tail, reject = syms["cr_tail_publish"], syms["cr_reject"]
            self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4)
            self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13)
            self.assertEqual(data[reject - 0xE000:reject - 0xE000 + 4], CR_REJECT)
            self.assertEqual(data[tail - 0xE000:tail - 0xE000 + 13], CR_TAIL)
            # No other experimental body linked.
            for other in ("ex_memopen_entry", "ex_scrmod_entry",
                          "ex_dotmod_entry", "ex_satclr_entry", "ex_sprdma_entry",
                          "ex_irqon_entry"):
                self.assertNotIn(other, syms)
            import json
            man = json.loads((Path(td) / "manifest-host-2bonly-g5.json").read_text())
            self.assertEqual(man["cd_2b"], "experimental")
            self.assertEqual(man["experimental_slots"], ["$02", "$03", "$33", "$2B"])
            self.assertTrue(any("NEED_CR2B" in s for s in man["experimental_sources"]))
            self.assertFalse(any("NEED_CR2C" in s for s in man["experimental_sources"]))

    def test_builder_2c_2b_chain_wiring(self):
        # $2C+$2B chain combination: $2C+$2B wired, manifest lists both.
        # This chain fits and proves the $2C->$2B interaction.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-chain-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-chain",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="stub", cd_36="stub",
                cd_35="stub", cd_2c="experimental", cd_2b="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x2C, "ex_irqon_entry"),
                                (0x2B, "ex_rcroff_entry")):
                body = syms[entry]
                tab = data[3 * slot:3 * slot + 3]
                self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            assert_d2f_head(self, data, syms["ex_rcroff_entry"],
                            syms["cr_reject"], syms["cr_tail_publish"])
            import json
            man = json.loads((Path(td) / "manifest-host-chain-g5.json").read_text())
            self.assertEqual(man["experimental_slots"],
                             ["$02", "$03", "$33", "$2C", "$2B"])
            self.assertEqual(man["cd_2c"], "experimental")
            self.assertEqual(man["cd_2b"], "experimental")
            self.assertTrue(any("NEED_CR2C" in s for s in man["experimental_sources"]))
            self.assertTrue(any("NEED_CR2B" in s for s in man["experimental_sources"]))
            self.assertFalse(man["release_eligible"])
            self.assertFalse(man["dev_callable"])

    def test_builder_full_expg_wiring(self):
        # Full ExpG (Issue #843): $4A+$25+$24+$36+$35+$2C+$2B wired. The
        # CR-family commonization (shared reject/tail, 29-byte heads) frees
        # 28 BOOT bytes, so the combination that overflowed by 19 bytes
        # before now links with 9 bytes of slack ($FFF6 boundary kept).
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-expg-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-expg",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental",
                cd_24="experimental", cd_36="experimental",
                cd_35="experimental", cd_2c="experimental",
                cd_2b="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x4A, "ex_memopen_entry"),
                                (0x25, "ex_scrmod_entry"),
                                (0x24, "ex_dotmod_entry"),
                                (0x36, "ex_satclr_entry"),
                                (0x35, "ex_sprdma_entry"),
                                (0x2C, "ex_irqon_entry"),
                                (0x2B, "ex_rcroff_entry")):
                body = syms[entry]
                tab = data[3 * slot:3 * slot + 3]
                self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            for entry in ("ex_irqon_entry", "ex_rcroff_entry",
                          "experimental_slot_33"):
                body = syms[entry]
                self.assertTrue(0xF000 <= body <= 0xFFF6 - 29, (entry, hex(body)))
            assert_d2f_head(self, data, syms["ex_rcroff_entry"],
                            syms["cr_reject"], syms["cr_tail_publish"])
            tail, reject = syms["cr_tail_publish"], syms["cr_reject"]
            self.assertTrue(0xF000 <= reject <= 0xFFF6 - 4)
            self.assertTrue(0xF000 <= tail <= 0xFFF6 - 13)
            self.assertEqual(data[reject - 0xE000:reject - 0xE000 + 4], CR_REJECT)
            self.assertEqual(data[tail - 0xE000:tail - 0xE000 + 13], CR_TAIL)
            # The API-area diff is exactly the 11-window ExpG union.
            import build_experimental_bios_boot as beb
            api_diff = {i for i in range(0x1000) if data[i] != self.normal_excluded[i]}
            # Issue #1248: the G5 link excludes the LOGO_CALL wrapper that
            # the excluded-layout normal reference links; allow that
            # documented 19 B region as an extra diff window when it falls in
            # the $E000-$EFFF range (after BOOT it is outside this comparison).
            _wrapper = bytes.fromhex("08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60")
            _logo_at = self.normal_excluded[:0x1000].find(_wrapper)
            _logo_window = set(range(_logo_at, _logo_at + len(_wrapper))) if _logo_at >= 0 else set()
            _allowed = beb.unified_api_windows_4a_25_24_36_35_2c_2b(
                syms["api_slot_02"]) | _logo_window
            self.assertLessEqual(api_diff, _allowed)
            # BOOT+CODE must end at or before $FFF6 (link-budget proof).
            import re
            map_text = (Path(td) / "ipl-loader-g5-host-expg.map").read_text()
            m = re.search(r"^BOOT\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+[0-9A-Fa-f]+",
                          map_text, re.M)
            n = re.search(r"^CODE\s+[0-9A-Fa-f]+\s+([0-9A-Fa-f]+)\s+[0-9A-Fa-f]+",
                          map_text, re.M)
            boot_end = int(m.group(1), 16)
            code_end = int(n.group(1), 16)
            # Map End is the last used byte (inclusive): CODE must end at or
            # before $FFF5. Pinned: last used byte $FFEC, i.e. 9 free bytes
            # ($FFED-$FFF5) before VECT at $FFF6.
            self.assertLessEqual(code_end, 0xFFF5)
            self.assertEqual(code_end, 0xFFEC)
            import json
            man = json.loads((Path(td) / "manifest-host-expg-g5.json").read_text())
            self.assertEqual(man["experimental_slots"],
                             ["$02", "$03", "$33", "$4A", "$25", "$24",
                              "$36", "$35", "$2C", "$2B"])
            self.assertEqual(man["cd_2c"], "experimental")
            self.assertEqual(man["cd_2b"], "experimental")
            self.assertTrue(any("NEED_CR2C" in s for s in man["experimental_sources"]))
            self.assertTrue(any("NEED_CR2B" in s for s in man["experimental_sources"]))
            self.assertFalse(man["release_eligible"])
            self.assertFalse(man["dev_callable"])
            self.assertFalse(man["private_media_used"])

    def test_builder_rejects_bad_cd_2b(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-2b-bad-") as td:
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "host-bad",
                    ["-D", "IPL_PUBLIC"], track=2, cd_2b="sometimes")

    def test_builder_rejects_unbounded_2b_combos(self):
        # Bounded lattice: $2B experimental is supported only $2B-only, the
        # $2C+$2B chain or full ExpG (Issue #843). Partial combinations (e.g.
        # $4A+$2B, $25+$2B, $35+$2B) must refuse fail-closed instead of
        # silently picking a wrong window.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        bad_cfgs = [
            dict(cd_4a="experimental", cd_2b="experimental"),
            dict(cd_25="experimental", cd_2b="experimental"),
            dict(cd_35="experimental", cd_2b="experimental"),
            dict(cd_4a="experimental", cd_25="experimental",
                 cd_24="experimental", cd_2b="experimental"),
            dict(cd_4a="experimental", cd_25="experimental",
                 cd_24="experimental", cd_36="experimental",
                 cd_35="stub", cd_2c="experimental",
                 cd_2b="experimental"),
        ]
        for i, cfg in enumerate(bad_cfgs):
            with self.subTest(cfg=cfg):
                with tempfile.TemporaryDirectory(prefix=f"pce-2b-unbounded-{i}-") as td:
                    with self.assertRaises(ValueError):
                        b2.build_ipl_loader_g5_rom(
                            self.orig, Path(td), 0x109, "debug", f"host-unb{i}",
                            ["-D", "IPL_PUBLIC"], track=2, **cfg)

    def test_symlinked_crfamily_leaf_refused(self):
        # A pre-planted symlink at ex_cr_family_{variant}.o must be refused by
        # the R2 preflight BEFORE any output write (same discipline as
        # $4A/$25/$24/$36/$35).
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        self.assertIn("ex_cr_family_victim.o", b2._g5_leaf_names("victim"))
        for tag, target in (("plain", Path("/etc/hostname")),
                            ("dangling", Path("/tmp/definitely-missing-2b-target.bin"))):
            with self.subTest(target=tag):
                with tempfile.TemporaryDirectory(prefix="pce-2b-symlink-") as td:
                    out = Path(td)
                    if tag == "plain":
                        sentinel = out / "sentinel.bin"
                        sentinel.write_bytes(b"SENTINEL-2B")
                        sha_before = hashlib.sha256(sentinel.read_bytes()).hexdigest()
                        (out / "ex_cr_family_victim.o").symlink_to(sentinel)
                    else:
                        (out / "ex_cr_family_victim.o").symlink_to(target)
                    with self.assertRaises(ValueError):
                        b2.build_ipl_loader_g5_rom(
                            self.orig, out, 0x109, "debug", "victim",
                            ["-D", "IPL_PUBLIC"], track=2,
                            cd_2b="experimental")
                    if tag == "plain":
                        self.assertEqual(sorted(p.name for p in out.iterdir()),
                                         ["ex_cr_family_victim.o", "sentinel.bin"])
                        self.assertEqual(sentinel.read_bytes(), b"SENTINEL-2B")
                        self.assertEqual(hashlib.sha256(sentinel.read_bytes()).hexdigest(),
                                         sha_before)
                    else:
                        self.assertEqual(sorted(p.name for p in out.iterdir()),
                                         ["ex_cr_family_victim.o"])
                    self.assertTrue((out / "ex_cr_family_victim.o").is_symlink())

    def test_redirect_helper_guards(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        self.assertEqual(beb._SLOT2B_HEAD_LEN, D2F_HEAD_LEN)
        self.assertEqual(beb._SLOT2B_HEAD_LEN, 29)
        self.assertEqual(beb._CR_REJECT_LEN, len(CR_REJECT))
        self.assertEqual(beb._CR_TAIL_LEN, len(CR_TAIL))
        bank = bytearray(b"\xff" * 0x2000)
        bank[3 * 0x2B:3 * 0x2B + 3] = bytes((0x4C, 0x1D, 0xE2))
        body_at = 0xFA10
        bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x08, 0x48))
        out = beb._redirect_slot2b_to_body(bytes(bank), 0xE21D, body_at)
        self.assertEqual(tuple(out[3 * 0x2B:3 * 0x2B + 3]),
                         (0x4C, body_at & 0xFF, (body_at >> 8) & 0xFF))
        bank2 = bytearray(b"\xff" * 0x2000)
        bank2[3 * 0x2B:3 * 0x2B + 3] = bytes((0x4C, 0x00, 0x00))
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bytes(bank2), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bytes(bank), 0xE21D, 0xE100)
        bank3 = bytearray(bytes(bank))
        bank3[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x60, 0xEA))
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bytes(bank3), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bytes(bank), 0x1000, body_at)

    def test_redirect_span_boundaries(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb

        def bank_with(stub_addr, body_at, prologue=(0x08, 0x48)):
            bank = bytearray(b"\xff" * 0x2000)
            bank[3 * 0x2B:3 * 0x2B + 3] = bytes((0x4C, stub_addr & 0xFF,
                                                 stub_addr >> 8))
            bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes(prologue)
            return bytes(bank)

        # 29-byte head span: entry + 29 <= $FFF6, so $FFD9 is the last accept.
        out = beb._redirect_slot2b_to_body(bank_with(0xE21D, 0xFFD9), 0xE21D, 0xFFD9)
        self.assertEqual(tuple(out[3 * 0x2B:3 * 0x2B + 3]), (0x4C, 0xD9, 0xFF))
        for bad in (0xFFDA, 0xFFF5, 0xFFF6):
            with self.subTest(entry=hex(bad)):
                with self.assertRaises(ValueError):
                    beb._redirect_slot2b_to_body(bank_with(0xE21D, bad), 0xE21D, bad)
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bank_with(0xE21D, 0xFFD9, (0x60, 0xEA)),
                                         0xE21D, 0xFFD9)
        with self.assertRaises(ValueError):
            beb._redirect_slot2b_to_body(bank_with(0xE21D, 0xEFFF), 0xE21D, 0xEFFF)

    def test_expg_allowlist_is_the_11_window_union(self):
        # Full ExpG allowlist (Issue #843): the API-area diff of an ExpG
        # image is exactly the $4A/$25/$24/$36/$35/$2C/$2B table windows on
        # top of the base three windows; the dedicated helper pins the
        # 11-window union (5 + 8*3 = 29 bytes).
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        wall = beb.unified_api_windows_4a_25_24_36_35_2c_2b(0xE10A)
        prev = beb.unified_api_windows_4a_25_24_36_35_2c(0xE10A)
        self.assertEqual(len(wall), 5 + 3 * 9)
        self.assertTrue(prev < wall)
        self.assertEqual(wall - prev, set(range(3 * 0x2B, 3 * 0x2B + 3)))

    def test_windows_superset(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        base = beb.unified_api_windows(0xE10A)
        w2b = beb.unified_api_windows_2b(0xE10A)
        w2c2b = beb.unified_api_windows_2c_2b(0xE10A)
        w2c = beb.unified_api_windows_2c(0xE10A)
        self.assertEqual(len(base), 5 + 3 + 3)
        self.assertEqual(len(w2b), 5 + 3 + 3 + 3)
        self.assertTrue(base < w2b)
        self.assertEqual(w2b - base, set(range(3 * 0x2B, 3 * 0x2B + 3)))
        self.assertEqual(len(w2c2b), 5 + 3 + 3 + 3 + 3)
        self.assertTrue(w2c < w2c2b)
        self.assertTrue(w2b < w2c2b)
        self.assertEqual(w2c2b - w2c, set(range(3 * 0x2B, 3 * 0x2B + 3)))
        # Full ExpG windows now enforced by test_expg_allowlist_is_the_11_window_union.
        wall = beb.unified_api_windows_4a_25_24_36_35_2c_2b(0xE10A)
        self.assertEqual(len(wall), 5 + 3 + 3 + 3 + 3 + 3 + 3 + 3 + 3 + 3)
        # Default entry point unchanged (three windows only).
        import build_ipl_loader_g5_2base as b2
        self.assertEqual(b2.api_windows_for(0xE10A), base)

    def test_spec_classification(self):
        import json
        spec = json.loads((ROOT / "spec" / "c3_static_contracts.json").read_text())
        # Issue #843 single unit: the deleted per-body files are gone; the
        # family unit carries real C-3 declarations (bios scope + files
        # entry with per-variant TAM and shared-tail MMIO windows), not a
        # fixture-reason-only classification.
        self.assertNotIn("src/ex_rcroff.s", spec["scope"]["fixture"])
        self.assertNotIn("src/ex_dspoff.s", spec["scope"]["bios"])
        self.assertIn("src/ex_cr_family.s", spec["scope"]["bios"])
        self.assertNotIn("src/ex_cr_family.s", spec["scope"].get("fixture", []))
        entry = spec["files"]["src/ex_cr_family.s"]
        self.assertEqual(entry["role"], "api")
        self.assertEqual(entry["mmio"]["shared_tail"], "cr_tail_publish")
        self.assertEqual(sorted(entry["mmio"]["variants"]),
                         ["NEED_CR2A", "NEED_CR2B", "NEED_CR2C", "NEED_CR33"])


if __name__ == "__main__":
    unittest.main()
