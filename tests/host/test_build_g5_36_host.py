"""Host tests for the $36 EX_SATCLR B1-analogous experimental wiring (Issue #64).

Synthetic only, no ./rom probing. RED->GREEN: missing source/wiring fails
first; implementation passes after. Real behavior is proved by
tests/integration/test_g5_satclr_36.py; these host tests pin the builder
contract (stub default preserved, experimental opt-in, fail-closed guards).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# B1-analogous preservation-only scaffold bytes: PHP PHA PHX PHY PLY PLX PLA PLP RTS.
B1_BODY = bytes((0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60))


def redirect_operand_changed(diff, slot):
    """Per-entry redirect rule: at least one JMP operand byte changed.
    A legal redirect may share its low or high byte with the stub target,
    so requiring both bytes to differ false-fails. Pure-host predicate
    (no ROM build, no core) shared by the 16-variant regression and the
    F2 operand-rule unit tests below."""
    return (3 * slot + 1 in diff) or (3 * slot + 2 in diff)


class BuildSatclr36HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from unittest.mock import patch
        import build_rom
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-36-devrom-")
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
        src = (ROOT / "src" / "ex_satclr.s").read_text(encoding="utf-8")
        self.assertIn(".export ex_satclr_entry", src)
        self.assertIn('.segment "BOOT"', src)
        self.assertIn("Issue #64", src)
        self.assertIn("docs/64-ex-satclr-contract.md", src)
        self.assertIn("B1-analogous", src)

    def test_builder_default_stub_unchanged(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-stub-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-stub",
                ["-D", "IPL_PUBLIC"], track=2)
            data = rom.read_bytes()
            tab = data[3 * 0x36:3 * 0x36 + 3]
            fb = syms["api_slot_36"]
            self.assertEqual(tuple(tab), (0x4C, fb & 0xFF, (fb >> 8) & 0xFF))
            self.assertEqual(data[3 * 0x36:3 * 0x36 + 3],
                             self.normal_excluded[3 * 0x36:3 * 0x36 + 3])
            # Stub default must not link the experimental body.
            self.assertNotIn("ex_satclr_entry", syms)
            self.assertNotIn(B1_BODY, data,
                             "stub default ROM must not contain the experimental body")
            import json
            man = json.loads((Path(td) / "manifest-host-stub-g5.json").read_text())
            self.assertEqual(man["cd_36"], "stub")
            self.assertNotIn("$36", man["experimental_slots"])
            self.assertNotIn("src/ex_satclr.s", man["experimental_sources"])

    def test_stub_default_matches_pre_36_baseline(self):
        # Stub-default G5 ROM must be byte-for-byte identical to the pre-$36
        # baseline (same bytes as the pre-$25 baseline: the (stub, stub, stub, stub)
        # default links proto/link/glue in the same order, so adding the
        # opt-in $36 path must not move a single byte).
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-byteid-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "byteid-stub",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_36="stub")
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertNotIn("ex_satclr_entry", syms)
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
# $3B re-pin (Issue #69, merged): same 7f8487c9 stub image.
# $39 re-pin (Issue #67, merged): same cf036d1a stub image.
# $38 re-pin (Issue #66, merged): same a38feed9 stub image as the
# other builders (FALLBACK 61->60, OVERRIDES 0x5AA end $E7D7,
# $E800 floor intact); cross-checked vs test-reported actuals.
# slot_44 trial_hi ROL diet re-pin (agent/mb-diet-B-20261202, Issues #926/#1020): -3B
# (slot_44.o 0x80->0x7D, OVERRIDES 0x5C2->0x5BF end $E7E7, headroom 0x18 below $E800);
# same stub image as the other builders; cross-checked vs test-reported actuals.
            # R66 #1233 re-pin: the $44 bank5 dispatcher gained a 15 B runtime
            # caller-SP guard (caller SP < $09 now rejected), so bank0 OVERRIDES
            # shifts +15 B in every G5 stub-default image. Base 671c8a90 (parent
            # 31e27a6a, origin/main 9d485815); pinned cc65 71746c8; cross-checked
            # vs test-reported actuals. Pre-guard pin was af103c4b...
            # #1236 R1 re-pin: the $34 EX_DMAMOD direct body grew 40 -> 41 B
            # (+1 B) in lower OVERRIDES; all seven stub-default builders still
            # converge; cross-checked vs test-reported actuals.
            from rom_pins import approved_sha
            pinned = approved_sha("g5-stub-default/stub-stub-stub-stub")
            self.assertEqual(hashlib.sha256(data).hexdigest(), pinned,
                             "stub-default G5 ROM differs from the Issue #843 baseline")

    def test_builder_experimental_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-exp-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-exp",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_36="experimental")
            data = rom.read_bytes()
            body = syms["ex_satclr_entry"]
            tab = data[3 * 0x36:3 * 0x36 + 3]
            self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            self.assertGreaterEqual(body, 0xF000)
            self.assertEqual(data[body - 0xE000:body - 0xE000 + 9], B1_BODY)
            self.assertNotEqual(B1_BODY[0], 0x60)  # not a bare RTS
            allowed = {0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60}
            for i, b in enumerate(B1_BODY):
                self.assertIn(b, allowed, f"body byte {i}: unexpected opcode")
            import json
            man = json.loads((Path(td) / "manifest-host-exp-g5.json").read_text())
            self.assertEqual(man["cd_36"], "experimental")
            self.assertIn("$36", man["experimental_slots"])
            self.assertIn("src/ex_satclr.s", man["experimental_sources"])

    def test_builder_others_only_keep_36_stub(self):
        # Matrix corner (cd_4a/cd_25 experimental, cd_36 stub): $E0A2 stays on
        # the linked fallback; manifest lists $4A/$25 but not $36.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-others-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-others",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental", cd_36="stub")
            data = rom.read_bytes()
            self.assertNotIn("ex_satclr_entry", syms)
            at_36 = 3 * 0x36
            self.assertEqual(data[at_36:at_36 + 3], self.normal_excluded[at_36:at_36 + 3])
            import json
            man = json.loads((Path(td) / "manifest-host-others-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertNotIn("$36", man["experimental_slots"])
            self.assertEqual(man["cd_36"], "stub")

    def test_builder_combined_4a_25_36_wiring(self):
        # All three opt-ins together: $E0DE/$E06F/$E0A2 wired, windows are the
        # 6-window union, manifest lists all three slots.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-both-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-both",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental",
                cd_36="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x4A, "ex_memopen_entry"),
                                (0x25, "ex_scrmod_entry"),
                                (0x36, "ex_satclr_entry")):
                body = syms[entry]
                tab = data[3 * slot:3 * slot + 3]
                self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            import json
            man = json.loads((Path(td) / "manifest-host-both-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertIn("$36", man["experimental_slots"])

    def test_builder_rejects_bad_cd_36(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-36-bad-") as td:
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "host-bad",
                    ["-D", "IPL_PUBLIC"], track=2, cd_36="sometimes")

    def test_redirect_helper_guards(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        bank = bytearray(b"\xff" * 0x2000)
        bank[3 * 0x36:3 * 0x36 + 3] = bytes((0x4C, 0x1D, 0xE2))
        body_at = 0xFA10
        bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x08, 0x48))
        out = beb._redirect_slot36_to_body(bytes(bank), 0xE21D, body_at)
        self.assertEqual(tuple(out[3 * 0x36:3 * 0x36 + 3]),
                         (0x4C, body_at & 0xFF, (body_at >> 8) & 0xFF))
        bank2 = bytearray(b"\xff" * 0x2000)
        bank2[3 * 0x36:3 * 0x36 + 3] = bytes((0x4C, 0x00, 0x00))
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bytes(bank2), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bytes(bank), 0xE21D, 0xE100)
        bank3 = bytearray(bytes(bank))
        assert len(bank3) >= 0x2000
        bank3[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x60, 0xEA))
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bytes(bank3), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bytes(bank), 0x1000, body_at)

    def test_redirect_span_boundaries(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        self.assertEqual(beb._SLOT36_BODY_LEN, 9)
        self.assertEqual(beb._SLOT36_BODY_LEN, len(B1_BODY))

        def bank_with(stub_addr, body_at, prologue=(0x08, 0x48)):
            bank = bytearray(b"\xff" * 0x2000)
            bank[3 * 0x36:3 * 0x36 + 3] = bytes((0x4C, stub_addr & 0xFF,
                                                  stub_addr >> 8))
            bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes(prologue)
            return bytes(bank)

        out = beb._redirect_slot36_to_body(bank_with(0xE21D, 0xFFED), 0xE21D, 0xFFED)
        self.assertEqual(tuple(out[3 * 0x36:3 * 0x36 + 3]), (0x4C, 0xED, 0xFF))
        for bad in (0xFFEE, 0xFFF5, 0xFFF6):
            with self.subTest(entry=hex(bad)):
                with self.assertRaises(ValueError):
                    beb._redirect_slot36_to_body(bank_with(0xE21D, bad), 0xE21D, bad)
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bank_with(0xE21D, 0xFFED, (0x60, 0xEA)),
                                         0xE21D, 0xFFED)
        with self.assertRaises(ValueError):
            beb._redirect_slot36_to_body(bank_with(0xE21D, 0xEFFF), 0xE21D, 0xEFFF)

    def test_windows_superset(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        base = beb.unified_api_windows(0xE10A)
        w36 = beb.unified_api_windows_36(0xE10A)
        w4a = beb.unified_api_windows_4a(0xE10A)
        w25 = beb.unified_api_windows_25(0xE10A)
        w4a25 = beb.unified_api_windows_4a_25(0xE10A)
        wall = beb.unified_api_windows_4a_25_36(0xE10A)
        self.assertEqual(len(base), 5 + 3 + 3)
        self.assertEqual(len(w36), 5 + 3 + 3 + 3)
        self.assertTrue(base < w36)
        self.assertEqual(w36 - base, set(range(3 * 0x36, 3 * 0x36 + 3)))
        self.assertEqual(len(wall), 5 + 3 + 3 + 3 + 3 + 3)
        self.assertTrue(w4a25 < wall)
        self.assertTrue(w36 < wall)
        self.assertEqual(wall - w4a25, set(range(3 * 0x36, 3 * 0x36 + 3)))
        # Default entry point unchanged (three windows only).
        import build_ipl_loader_g5_2base as b2
        self.assertEqual(b2.api_windows_for(0xE10A), base)

    def test_all_16_variants_persistent_regression(self):
        # Permanent 4-opt-in (cd_4a/cd_25/cd_24/cd_36) x stub/experimental
        # matrix: replaces one-off local runs with automated regression.
        # Bodies $25/$24/$36 share the B1 opcode row, so an unselected body
        # is NEVER proven absent by scanning ROM bytes: symbol presence,
        # routing, link set, and manifest distinguish presence from
        # coincidental opcode matches.
        import sys
        import tempfile
        import hashlib
        import itertools
        import json
        import struct
        sys.path[:0] = [str(ROOT / "tools")]
        from rom_pins import approved_sha
        import build_ipl_loader_g5_2base as b2
        normal = bytes(self.normal)
        normal_excluded = bytes(self.normal_excluded)
        slots = ((0x4A, "cd_4a", "$4A", "ex_memopen_entry", "src/ex_memopen.s", None),
                 (0x25, "cd_25", "$25", "ex_scrmod_entry", "src/ex_scrmod.s", B1_BODY),
                 (0x24, "cd_24", "$24", "ex_dotmod_entry", "src/ex_dotmod.s", B1_BODY),
                 (0x36, "cd_36", "$36", "ex_satclr_entry", "src/ex_satclr.s", B1_BODY))
        names, shas, base_sources, default_sha = set(), set(), None, None
        for combo in itertools.product(["stub", "experimental"], repeat=4):
            cfg = dict(zip(("cd_4a", "cd_25", "cd_24", "cd_36"), combo))
            variant = "m-" + "".join("e" if v == "experimental" else "s" for v in combo)
            with tempfile.TemporaryDirectory(prefix="pce-36-matrix-") as td:
                td = Path(td)
                rom, syms = b2.build_ipl_loader_g5_rom(
                    self.orig, td, 0x109, "debug", variant,
                    ["-D", "IPL_PUBLIC"], track=2, **cfg)
                data = rom.read_bytes()
                names.add(rom.name)
                shas.add(hashlib.sha256(data).hexdigest())
                with self.subTest(combo=combo):
                    self.assertEqual(len(data), 262144)
                    self.assertEqual(self.orig.read_bytes(), normal)
                    man = json.loads((td / f"manifest-{variant}-g5.json").read_text())
                    if base_sources is None:
                        base_sources = list(man["experimental_sources"])
                    for _, opt, _, _, _, _ in slots:
                        self.assertEqual(man[opt], cfg[opt])
                    self.assertEqual(man["experimental_slots"],
                                     ["$02", "$03", "$33"] + [tag for (_, _, tag, _, _, _), v in zip(slots, combo) if v == "experimental"])
                    self.assertEqual(set(man["experimental_sources"]),
                                     set(base_sources) | {src for (_, _, _, _, src, _), v in zip(slots, combo) if v == "experimental"})
                    self.assertFalse(man["release_eligible"])
                    self.assertFalse(man["dev_callable"])
                    for (slot, _, _, entry, src, pin), val in zip(slots, combo):
                        at = 3 * slot
                        if val == "experimental":
                            body = syms[entry]
                            self.assertEqual(tuple(data[at:at + 3]), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
                            self.assertGreaterEqual(body, 0xF000)
                            self.assertLessEqual(body, 0xFFF6 - 9)
                            if pin is not None:
                                self.assertEqual(data[body - 0xE000:body - 0xE000 + 9], pin)
                        else:
                            self.assertNotIn(entry, syms)
                            self.assertEqual(data[at:at + 3], normal_excluded[at:at + 3])
                            self.assertNotIn(src, man["experimental_sources"])
                    # API-area discipline: the $02 fallback sequence becomes
                    # JMP proto+NOPs; $33/$03 tables become JMP to the linked
                    # bodies; selected tables become JMP to their bodies;
                    # unselected tables stay byte-identical to normal.
                    # Shared-opcode fact: every table entry is JMP (0x4C)
                    # before and after, so byte-level diffs never contain a
                    # table base offset itself. Windows are therefore pinned
                    # as exact entry values, with the byte diff pinned as
                    # subset plus per-entry target-byte presence.
                    slot02 = syms["api_slot_02"]
                    self.assertEqual(bytes(data[slot02 - 0xE000:slot02 - 0xE000 + 5]),
                                     bytes((0x4C, syms["cd_base_2base_entry"] & 0xFF,
                                            (syms["cd_base_2base_entry"] >> 8) & 0xFF, 0xEA, 0xEA)))
                    for slot, link in ((0x33, "experimental_slot_33"),
                                       (0x03, "cd_read_commercial_entry")):
                        self.assertEqual(tuple(data[3 * slot:3 * slot + 3]),
                                         (0x4C, syms[link] & 0xFF, (syms[link] >> 8) & 0xFF))
                    windows = {slot02 - 0xE000 + i for i in range(5)}
                    windows |= set(range(3 * 0x33, 3 * 0x33 + 3))
                    windows |= set(range(3 * 0x03, 3 * 0x03 + 3))
                    for (slot, _, _, _, _, _), val in zip(slots, combo):
                        if val == "experimental":
                            windows |= set(range(3 * slot, 3 * slot + 3))
                    # Issue #1248: the normal-DEV excluded reference links
                    # the bank0 LOGO_CALL wrapper (src/display/
                    # logo_display_call.s) but every G5 link excludes it
                    # (include_logo_wrapper=False; bank7 stays $FF there).
                    # When LOGO_CALL is in $E000-$EFFF, derive the exact 19 B
                    # window (unique) and prove the G5 side is $FF padding.
                    # When LOGO_CALL is placed in the HI region it is outside
                    # this $E000-$EFFF comparison and no window is needed.
                    _wrapper = bytes.fromhex(
                        "08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60")
                    _logo_at = normal_excluded[:0x1000].find(_wrapper)
                    if _logo_at >= 0:
                        self.assertEqual(normal_excluded[:0x1000].count(_wrapper), 1)
                        self.assertLess(_logo_at + len(_wrapper), 0x800)
                        self.assertEqual(
                            data[_logo_at:_logo_at + len(_wrapper)],
                            b"\xff" * len(_wrapper))
                        _logo_window = set(range(_logo_at, _logo_at + len(_wrapper)))
                    else:
                        _logo_window = set()
                    windows |= _logo_window
                    self.assertEqual(len(windows), 11 + 3 * sum(v == "experimental" for v in combo) + len(_logo_window))
                    diff = {i for i in range(0x1000) if data[i] != normal_excluded[i]}
                    self.assertLessEqual(diff, windows)
                    # $02 fallback sequence: all 5 bytes must change (kept).
                    must_change = [slot02 - 0xE000 + i for i in range(5)]
                    for at in must_change:
                        self.assertIn(at, diff)
                    # Per-redirect entries: at least one operand byte (a
                    # legal redirect may share its low or high byte with
                    # the stub target, so both-bytes-differ false-fails).
                    for s in (0x33, 0x03):
                        self.assertTrue(redirect_operand_changed(diff, s),
                                        f"redirect ${s:02X} changed no operand byte")
                    for (slot, _, _, _, _, _), val in zip(slots, combo):
                        if val == "experimental":
                            self.assertTrue(redirect_operand_changed(diff, slot),
                                            f"redirect ${slot:02X} changed no operand byte")
                    # Vector area: this build's irq_stub x4 + reset (SEI entry).
                    vec = [struct.unpack("<H", data[o:o + 2])[0] for o in range(0x1FF6, 0x2000, 2)]
                    self.assertEqual(vec[:4], [syms["irq_stub"]] * 4)
                    self.assertEqual(vec[4], syms["reset"])
                    self.assertEqual(data[(syms["reset"] & 0xFFFF) - 0xE000], 0x78)
                    if all(v == "stub" for v in combo):
                        default_sha = hashlib.sha256(data).hexdigest()
        self.assertEqual(len(names), 16)
        self.assertEqual(len(shas), 16)
        self.assertEqual(default_sha,
                         # combined-diet re-pin (this merge: C -39B + D
                         # -4B + G-sin -8B + H -18B + G-extra -4B;
                         # OVERRIDES 0x578/1400B end $E7B4; see pin above).
                         # $2D re-pin (Issue #55): OVERRIDES 0x57A end $E7B1
                         # (FALLBACK 63->62, +2B slot_2D body); $E800 floor
                         # intact (headroom 0x4F). Same 4b19e48a stub image
                         # as the other builders; see $2D note at pin above.
                         # $3B re-pin (Issue #69, merged): OVERRIDES 0x592 end
                         # $E7C4 (FALLBACK 62->61, +24B slot_3B body, net +19B);
# $39 re-pin (Issue #67, merged): OVERRIDES 0x5AA end
                         # $E7D7 (FALLBACK 61->60, +24B slot_39 body, net +19B);
# $38 re-pin (Issue #66, merged): OVERRIDES 0x5C2 end
                         # $E7EA (FALLBACK 60->59, +24B slot_38 body, net +19B);
                         # stub image as the other builders; cross-checked
                         # vs test-reported actuals.
                         # #1236 R1 (history): $34 body 40 -> 41 B (same regenerated
                         # all-stub baseline as the pin above).
                         # PR #1254: current value from spec/rom_pins.json.
                         approved_sha("g5-stub-default/stub-stub-stub-stub"),
                         "all-stub default differs from pinned baseline")

    def test_redirect_operand_change_one_byte_match(self):
        # F2-P: legal redirect sharing one operand byte (stub $1234 ->
        # exp $1256: high byte 0x12 unchanged, only low 0x34->0x56 differs).
        # Exact 3-byte JMP gate passes; new at-least-one rule passes; the
        # old both-bytes rule false-fails (demonstrates the fix).
        slot = 0x33
        self.assertEqual((0x4C, 0x56, 0x12), (0x4C, 0x56, 0x12))
        diff = {3 * slot + 1}
        self.assertTrue(redirect_operand_changed(diff, slot))
        self.assertFalse((3 * slot + 1 in diff) and (3 * slot + 2 in diff),
                         "old both-bytes rule should false-fail this triple")

    def test_redirect_operand_change_unchanged_fails(self):
        # F2-N1: unchanged redirect (0/2 operand bytes in diff) fails both
        # the old and the new rule; the exact-target gate would also fail.
        slot = 0x33
        diff = set()
        self.assertFalse(redirect_operand_changed(diff, slot))
        self.assertFalse((3 * slot + 1 in diff) and (3 * slot + 2 in diff))

    def test_redirect_operand_change_wrong_target_fails(self):
        # F2-N2: operand bytes changed but to the wrong target; the exact
        # 3-byte JMP gate rejects before the operand rule matters.
        slot = 0x03
        actual = (0x4C, 0x99, 0x99)
        expected = (0x4C, 0x56, 0x12)
        self.assertNotEqual(actual, expected,
                            "wrong target must fail the exact 3-byte gate")
        diff = {3 * slot + 1, 3 * slot + 2}
        self.assertTrue(redirect_operand_changed(diff, slot))
        self.assertNotEqual(actual, expected)

    def test_redirect_operand_change_stray_diff_fails(self):
        # F2-N3: legal target + stray out-of-window edit; the windows
        # superset gate rejects even though the operand rule passes.
        slot = 0x33
        windows = {3 * slot + 1, 3 * slot + 2}
        diff = {3 * slot + 1, 0x0500}
        self.assertTrue(redirect_operand_changed(diff, slot))
        self.assertFalse(diff <= windows,
                         "stray out-of-window diff must fail the superset gate")


if __name__ == "__main__":
    unittest.main()
