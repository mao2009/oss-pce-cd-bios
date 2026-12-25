"""Host tests for the $35 EX_SPRDMA B1-analogous experimental wiring (Issue #63).

Synthetic only, no ./rom probing. RED->GREEN: missing source/wiring fails
first; implementation passes after. Real behavior is proved by
tests/integration/test_g5_sprdma_35.py; these host tests pin the builder
contract (stub default preserved, experimental opt-in, fail-closed guards).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path[:0] = [str(ROOT / "tools")]
from rom_pins import family_pins  # noqa: E402

# B1-analogous preservation-only scaffold bytes: PHP PHA PHX PHY PLY PLX PLA PLP RTS.
B1_BODY = bytes((0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60))

# Issue #835 item B-1 (Pair-1 evidence): the $35 table vector bytes shared
# by the overlapping 16 stub-$35 configurations across the $35-introduction
# boundary. Pre-$35 SHA 65b0cb5 and post-$35 SHA 195c425 (direct
# parent-child, same DEV input 2589facb:, same toolchain cc65 71746c8)
# produce byte-identical full ROMs for all 16 overlapping configs; the
# current tree keeps the same vector. Full evidence (16 SHA pairs, diff
# map, method) is recorded in PR #891; these pins keep the runnable
# continuity guard. Combined-diet re-pin (this merge of
# agent/w13-g-arith-diet 9816516c + origin/main 51cd80a2: diets C -39B
# $42/$43 tail share + D -4B slot_44 fold + H -18B slot_3C/3D/3F +
# G-sin -8B slot_45 MA_SIN arith diet + G-extra -4B slot_41/3E;
# OVERRIDES start $E23D end $E7B4 size 0x578/1400B, headroom 0x4B below
# $E800): rebuilt in the merged worktree with pinned cc65 71746c8;
# deterministic (DEV ROM SHA 08652c9b... across rebuilds); cross-checked
# vs test-reported actuals. Byte-diff (DEV ROM file offsets): vs HEAD
# 9816516c 1112B in file 0xBE-0x7B8 = G-extra only; vs MAIN 51cd80a2
# 328B in file 0xD3-0x7BC = G-sin only; zero diffs at/above file 0x800.
# $2D re-pin (Issue #55, this branch): +2B SEI/RTS body; FALLBACK 63->62
# stubs so api_unimplemented $E23B->$E236 (hence PAIR1_STUB35_VECTOR
# 4CF0E1->4CE6E1: the linked $35 FALLBACK stub address, same -5 move) and
# OVERRIDES $E238-$E7B1 size 0x57A, headroom 0x4F below $E800. 16 fresh
# SHAs below (same matrix, pinned cc65 71746c8, debug); the overlapping-16
# stub-$35 == all-stub-baseline invariant is unchanged and still enforced
# per-combo above; zero diffs at/above file 0x800 verified on an
# experimental combo (1357 diff bytes, all in file <0x800).
# $38 re-pin (Issue #66, merged): +24B slot_38 body; FALLBACK 60->59;
# OVERRIDES $E229-$E7EA size 0x5C2 (net +19B), headroom 0x15; 16 fresh
# SHAs below (same matrix, pinned cc65 71746c8, debug); cross-checked
# vs test-reported actuals.
# $39 re-pin (Issue #67, merged): +24B slot_39 body; FALLBACK 61->60;
# OVERRIDES $E22E-$E7D7 size 0x5AA (net +19B), headroom 0x28; 16 fresh
# SHAs below (same matrix, pinned cc65 71746c8, debug); cross-checked
# vs test-reported actuals.
# $3B re-pin (Issue #69, merged with $2D/Issue #55): +24B slot_3B body
# (VDC DESR); FALLBACK 62->61 stubs so api_unimplemented $E236->$E231
# and all later overrides shift -5 more; OVERRIDES $E233-$E7C4 size
# 0x592 (net +19B), $E800 floor intact (headroom 0x3B); DEV ROM
# 3b533774... (deterministic across rebuilds); merged-vs-main bindiff
# 1468 bytes in file 0x5B-0x7C4, zero at/above file 0x800. 16 fresh
# SHAs below (same matrix, pinned cc65 71746c8, debug); cross-checked
# vs test-reported actuals.
# Full-ROM SHA
# pins below are drift detectors for the
# overlapping 16: intentional builder changes need Owner-approved pin
# updates, never silent expectation edits.
# R45 multibank normal-dev base re-pin (formal dev-multibank layout, 2293d0ec):
# slot $3F/$45 moved to bank1/bank3 with bank0 dispatchers, shifting bank0
# OVERRIDES/FALLBACK layout; $35 FALLBACK stub moved $E1E6->$E1EB (+5). The 16
# overlapping SHAs below were refreshed in 2293d0ec; this vector is refreshed to
# the actual deterministic all-stub multibank-dev value.
PAIR1_STUB35_VECTOR = (0x4C, 0xC3, 0xE1)  # $03 CD_READ (G5 redirect) removes its 5-byte FALLBACK stub ($E1D2->$E1CD), $02 CD_BASE proto link and $1D BM_FILES DEV link remove theirs (-10 more: $E1CD->$E1C3) (Round 67 re-pin under O-02)
# $32 EX_DSPON re-pin (Issue #60): +35B slot_32 body (shared publish tail with
# slot_2E); FALLBACK 59->58 stubs so api_unimplemented $E229->$E226 and all
# later stubs/overrides shift -5/-3; OVERRIDES end $E7FE, $E800 floor intact.
# 16 fresh SHAs below (same matrix, pinned cc65 71746c8, debug); cross-checked
# vs test-reported actuals; stub-$35 == all-stub-baseline invariant unchanged.
# R66 #1233 re-pin: the $44 bank5 dispatcher gained a 15 B runtime caller-SP
# guard (caller SP < $09 now rejected), so bank0 OVERRIDES shifts +15 B in
# every G5 stub-default image. Base 671c8a90 (parent 31e27a6a, origin/main
# 9d485815); pinned cc65 71746c8; cross-checked vs test-reported actuals.
# Pre-guard values started at af103c4b...
# #1236 R1 (history): the $34 EX_DMAMOD direct body grew 40 -> 41 B (+1 B) in
# lower OVERRIDES, shifting later bank0 bodies; same 32-build matrix and
# pinned cc65 71746c8; regenerated from the builder, not hand-derived.
# PR #1254 re-pinned this family for the $42 MA_DIV16S normal-DEV bank4
# migration; the approved values live in spec/rom_pins.json.
PINNED_OVERLAPPING_16_STUB = family_pins("g5-stub-default")


def redirect_window_changed(diff, base, size=3, skip_first=True):
    """At least one operand byte of one redirect window changed.

    A legal redirect can share one address byte with the previous target
    (e.g. a coinciding low byte), so requiring every operand byte to
    change over-constrains. Only the opcode byte (offset 0, always JMP
    here) is guaranteed stable. Issue #835 item 4: callers require >=1
    changed operand byte per selected redirect window instead of all
    operand bytes; exact 3-byte targets stay pinned by the callers.
    """
    offsets = range(1, size) if skip_first else range(size)
    return any(base + i in diff for i in offsets)


def assert_stub35_table_unchanged(testcase, data, default_table35, man):
    """Issue #835 item 1: a stub-$35 configuration must carry the exact
    $35 table bytes of the all-stub baseline (the $35 scaffold adds no
    bytes unless experimental) and list no $35 slot/source."""
    testcase.assertEqual(tuple(data[3 * 0x35:3 * 0x35 + 3]),
                         default_table35)
    testcase.assertNotIn("$35", man["experimental_slots"])
    testcase.assertNotIn("src/ex_sprdma.s", man["experimental_sources"])


class BuildSprdma35HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        from unittest.mock import patch
        import build_rom
        cls._tmp = tempfile.TemporaryDirectory(prefix="pce-35-devrom-")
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
        src = (ROOT / "src" / "ex_sprdma.s").read_text(encoding="utf-8")
        self.assertIn(".export ex_sprdma_entry", src)
        self.assertIn('.segment "BOOT"', src)
        self.assertIn("Issue #63", src)
        self.assertIn("docs/63-ex-sprdma-contract.md", src)
        self.assertIn("B1-analogous", src)

    def test_builder_default_stub_unchanged(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-stub-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-stub",
                ["-D", "IPL_PUBLIC"], track=2)
            data = rom.read_bytes()
            tab = data[3 * 0x35:3 * 0x35 + 3]
            fb = syms["api_slot_35"]
            self.assertEqual(tuple(tab), (0x4C, fb & 0xFF, (fb >> 8) & 0xFF))
            self.assertEqual(data[3 * 0x35:3 * 0x35 + 3],
                             self.normal_excluded[3 * 0x35:3 * 0x35 + 3])
            # Stub default must not link the experimental body.
            self.assertNotIn("ex_sprdma_entry", syms)
            self.assertNotIn(B1_BODY, data,
                             "stub default ROM must not contain the experimental body")
            import json
            man = json.loads((Path(td) / "manifest-host-stub-g5.json").read_text())
            self.assertEqual(man["cd_35"], "stub")
            self.assertNotIn("$35", man["experimental_slots"])
            self.assertNotIn("src/ex_sprdma.s", man["experimental_sources"])

    def test_stub_default_matches_pre_35_baseline(self):
        # Stub-default G5 ROM must be byte-for-byte identical to the pre-$35
        # baseline (same bytes as the pre-$25 baseline: the (stub x5)
        # default links proto/link/glue in the same order, so adding the
        # opt-in $35 path must not move a single byte).
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-byteid-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "byteid-stub",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_24="stub", cd_36="stub", cd_35="stub")
            data = rom.read_bytes()
            self.assertEqual(len(data), 262144)
            self.assertNotIn("ex_sprdma_entry", syms)
            # #1236 R1 (history): $34 body 40 -> 41 B; same matrix value as the
            # all-stub baseline above (cross-checked vs test-reported actual).
            # PR #1254: current value from spec/rom_pins.json ($42 bank4 migration).
            pinned = PINNED_OVERLAPPING_16_STUB["stub-stub-stub-stub"]  # $2D re-pin (Issue #55); see PINNED_OVERLAPPING_16_STUB note
            self.assertEqual(hashlib.sha256(data).hexdigest(), pinned,
                             "stub-default G5 ROM differs from the Issue #843 baseline")

    def test_builder_experimental_wiring(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-exp-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-exp",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="stub", cd_25="stub", cd_35="experimental")
            data = rom.read_bytes()
            body = syms["ex_sprdma_entry"]
            tab = data[3 * 0x35:3 * 0x35 + 3]
            self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            self.assertGreaterEqual(body, 0xF000)
            self.assertEqual(data[body - 0xE000:body - 0xE000 + 9], B1_BODY)
            self.assertNotEqual(B1_BODY[0], 0x60)  # not a bare RTS
            allowed = {0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60}
            for i, b in enumerate(B1_BODY):
                self.assertIn(b, allowed, f"body byte {i}: unexpected opcode")
            import json
            man = json.loads((Path(td) / "manifest-host-exp-g5.json").read_text())
            self.assertEqual(man["cd_35"], "experimental")
            self.assertIn("$35", man["experimental_slots"])
            self.assertIn("src/ex_sprdma.s", man["experimental_sources"])

    def test_builder_others_only_keep_35_stub(self):
        # Matrix corner (cd_4a/cd_25 experimental, cd_35 stub): $E09F stays on
        # the linked fallback; manifest lists $4A/$25 but not $35.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-others-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-others",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental", cd_24="stub", cd_36="stub", cd_35="stub")
            data = rom.read_bytes()
            self.assertNotIn("ex_sprdma_entry", syms)
            at_35 = 3 * 0x35
            self.assertEqual(data[at_35:at_35 + 3], self.normal_excluded[at_35:at_35 + 3])
            import json
            man = json.loads((Path(td) / "manifest-host-others-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertNotIn("$35", man["experimental_slots"])
            self.assertEqual(man["cd_35"], "stub")

    def test_builder_combined_4a_25_35_wiring(self):
        # All three opt-ins together: $E0DE/$E06F/$E09F wired, windows are the
        # 6-window union, manifest lists all three slots.
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-both-") as td:
            rom, syms = b2.build_ipl_loader_g5_rom(
                self.orig, Path(td), 0x109, "debug", "host-both",
                ["-D", "IPL_PUBLIC"], track=2,
                cd_4a="experimental", cd_25="experimental", cd_24="stub", cd_36="stub",
                cd_35="experimental")
            data = rom.read_bytes()
            for slot, entry in ((0x4A, "ex_memopen_entry"),
                                (0x25, "ex_scrmod_entry"),
                                (0x35, "ex_sprdma_entry")):
                body = syms[entry]
                tab = data[3 * slot:3 * slot + 3]
                self.assertEqual(tuple(tab), (0x4C, body & 0xFF, (body >> 8) & 0xFF))
            import json
            man = json.loads((Path(td) / "manifest-host-both-g5.json").read_text())
            self.assertIn("$4A", man["experimental_slots"])
            self.assertIn("$25", man["experimental_slots"])
            self.assertIn("$35", man["experimental_slots"])

    def test_builder_rejects_bad_cd_35(self):
        import sys
        import tempfile
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        with tempfile.TemporaryDirectory(prefix="pce-35-bad-") as td:
            with self.assertRaises(ValueError):
                b2.build_ipl_loader_g5_rom(
                    self.orig, Path(td), 0x109, "debug", "host-bad",
                    ["-D", "IPL_PUBLIC"], track=2, cd_35="sometimes")

    def test_symlinked_sprdma_leaf_refused(self):
        # PR #834 MAJOR: a pre-planted symlink at ex_sprdma_{variant}.o
        # must be refused by the R2 preflight BEFORE any output write and
        # BEFORE any assembler execution (same discipline as $4A/$25/$24/$36).
        # Both plain (existing target) and dangling targets refuse.
        import sys
        import tempfile
        import hashlib
        sys.path[:0] = [str(ROOT / "tools")]
        import build_ipl_loader_g5_2base as b2
        self.assertIn("ex_sprdma_victim.o", b2._g5_leaf_names("victim"))
        for tag in ("plain", "dangling"):
            with self.subTest(target=tag):
                with tempfile.TemporaryDirectory(prefix="pce-35-symlink-") as td:
                    out = Path(td)
                    if tag == "plain":
                        sentinel = out / "sentinel.bin"
                        sentinel.write_bytes(b"SENTINEL-834")
                        sha_before = hashlib.sha256(sentinel.read_bytes()).hexdigest()
                        (out / "ex_sprdma_victim.o").symlink_to(sentinel)
                    else:
                        # Temp-only nonexistent target (Issue #835 item 7):
                        # no fixed global path, refused before creation and
                        # still absent afterwards.
                        missing = out / "definitely-missing-35-target.bin"
                        self.assertFalse(missing.exists())
                        (out / "ex_sprdma_victim.o").symlink_to(missing)
                    with self.assertRaises(ValueError):
                        b2.build_ipl_loader_g5_rom(
                            self.orig, out, 0x109, "debug", "victim",
                            ["-D", "IPL_PUBLIC"], track=2,
                            cd_35="experimental")
                    # No outputs created through the symlink; sentinel intact.
                    if tag == "plain":
                        self.assertEqual(sorted(p.name for p in out.iterdir()),
                                         ["ex_sprdma_victim.o", "sentinel.bin"])
                        self.assertEqual(sentinel.read_bytes(), b"SENTINEL-834")
                        self.assertEqual(hashlib.sha256(sentinel.read_bytes()).hexdigest(),
                                         sha_before)
                    else:
                        self.assertEqual(sorted(p.name for p in out.iterdir()),
                                         ["ex_sprdma_victim.o"])
                        self.assertFalse(missing.exists())
                    self.assertTrue((out / "ex_sprdma_victim.o").is_symlink())

    def test_redirect_window_change_rule(self):
        # Issue #835 item 4 RED/contract pins (synthetic, no builds):
        # a legal single-byte-coinciding redirect passes the per-window
        # rule while the old all-operand-bytes rule would reject it; an
        # untouched window still fails.
        base = 3 * 0x35
        coinciding = {base + 1}  # low byte changed, high byte coincides
        self.assertTrue(redirect_window_changed(coinciding, base, 3, True))
        self.assertFalse(all(base + i in coinciding for i in (1, 2)))
        self.assertFalse(redirect_window_changed(set(), base, 3, True))
        self.assertTrue(redirect_window_changed({base}, base, 5, False))
        self.assertFalse(redirect_window_changed(set(), base, 5, False))

    def test_stub35_table_bytes_pinned(self):
        # Issue #835 item 1 contract pins (synthetic, no builds): the
        # comparison is discriminating -- one flipped $35 byte breaks it.
        man = {"experimental_slots": ["$02", "$03", "$33"],
               "experimental_sources": ["src/ex_memopen.s"]}
        data = bytearray(0x1000)
        data[3 * 0x35:3 * 0x35 + 3] = bytes((0x4C, 0x1D, 0xE2))
        default_table35 = (0x4C, 0x1D, 0xE2)
        assert_stub35_table_unchanged(self, bytes(data), default_table35,
                                      man)
        bad = bytearray(data)
        bad[3 * 0x35 + 2] ^= 0x01
        with self.assertRaises(AssertionError):
            assert_stub35_table_unchanged(self, bytes(bad), default_table35,
                                          man)

    def test_redirect_helper_guards(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        bank = bytearray(b"\xff" * 0x2000)
        bank[3 * 0x35:3 * 0x35 + 3] = bytes((0x4C, 0x1D, 0xE2))
        body_at = 0xFA10
        bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x08, 0x48))
        out = beb._redirect_slot35_to_body(bytes(bank), 0xE21D, body_at)
        self.assertEqual(tuple(out[3 * 0x35:3 * 0x35 + 3]),
                         (0x4C, body_at & 0xFF, (body_at >> 8) & 0xFF))
        bank2 = bytearray(b"\xff" * 0x2000)
        bank2[3 * 0x35:3 * 0x35 + 3] = bytes((0x4C, 0x00, 0x00))
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bytes(bank2), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bytes(bank), 0xE21D, 0xE100)
        bank3 = bytearray(bytes(bank))
        assert len(bank3) >= 0x2000
        bank3[body_at - 0xE000:body_at - 0xE000 + 2] = bytes((0x60, 0xEA))
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bytes(bank3), 0xE21D, body_at)
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bytes(bank), 0x1000, body_at)

    def test_redirect_span_boundaries(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        self.assertEqual(beb._SLOT35_BODY_LEN, 9)
        self.assertEqual(beb._SLOT35_BODY_LEN, len(B1_BODY))

        def bank_with(stub_addr, body_at, prologue=(0x08, 0x48)):
            bank = bytearray(b"\xff" * 0x2000)
            bank[3 * 0x35:3 * 0x35 + 3] = bytes((0x4C, stub_addr & 0xFF,
                                                  stub_addr >> 8))
            bank[body_at - 0xE000:body_at - 0xE000 + 2] = bytes(prologue)
            return bytes(bank)

        out = beb._redirect_slot35_to_body(bank_with(0xE21D, 0xFFED), 0xE21D, 0xFFED)
        self.assertEqual(tuple(out[3 * 0x35:3 * 0x35 + 3]), (0x4C, 0xED, 0xFF))
        for bad in (0xFFEE, 0xFFF5, 0xFFF6):
            with self.subTest(entry=hex(bad)):
                with self.assertRaises(ValueError):
                    beb._redirect_slot35_to_body(bank_with(0xE21D, bad), 0xE21D, bad)
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bank_with(0xE21D, 0xFFED, (0x60, 0xEA)),
                                         0xE21D, 0xFFED)
        with self.assertRaises(ValueError):
            beb._redirect_slot35_to_body(bank_with(0xE21D, 0xEFFF), 0xE21D, 0xEFFF)

    def test_windows_superset(self):
        import sys
        sys.path[:0] = [str(ROOT / "tools")]
        import build_experimental_bios_boot as beb
        base = beb.unified_api_windows(0xE10A)
        w35 = beb.unified_api_windows_35(0xE10A)
        w4a = beb.unified_api_windows_4a(0xE10A)
        w25 = beb.unified_api_windows_25(0xE10A)
        w4a25 = beb.unified_api_windows_4a_25(0xE10A)
        wall = beb.unified_api_windows_4a_25_24_36_35(0xE10A)
        self.assertEqual(len(base), 5 + 3 + 3)
        self.assertEqual(len(w35), 5 + 3 + 3 + 3)
        self.assertTrue(base < w35)
        self.assertEqual(w35 - base, set(range(3 * 0x35, 3 * 0x35 + 3)))
        self.assertEqual(len(wall), 5 + 3 + 3 + 3 + 3 + 3 + 3 + 3)
        self.assertTrue(w4a25 < wall)
        self.assertTrue(w35 < wall)
        # Max 5-opt minus 4a_25 leaves $24/$36/$35 windows (3x3 bytes).
        expect_rest = (set(range(3 * 0x24, 3 * 0x24 + 3))
                       | set(range(3 * 0x36, 3 * 0x36 + 3))
                       | set(range(3 * 0x35, 3 * 0x35 + 3)))
        self.assertEqual(wall - w4a25, expect_rest)
        # Default entry point unchanged (three windows only).
        import build_ipl_loader_g5_2base as b2
        self.assertEqual(b2.api_windows_for(0xE10A), base)

    def test_all_16_variants_persistent_regression(self):
        # Permanent 5-opt-in (cd_4a/cd_25/cd_24/cd_36/cd_35) x stub/experimental
        # matrix: replaces one-off local runs with automated regression.
        # Bodies $25/$24/$35 share the B1 opcode row, so an unselected body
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
        import build_ipl_loader_g5_2base as b2
        normal = bytes(self.normal)
        normal_excluded = bytes(self.normal_excluded)
        slots = ((0x4A, "cd_4a", "$4A", "ex_memopen_entry", "src/ex_memopen.s", None),
                 (0x25, "cd_25", "$25", "ex_scrmod_entry", "src/ex_scrmod.s", B1_BODY),
                 (0x24, "cd_24", "$24", "ex_dotmod_entry", "src/ex_dotmod.s", B1_BODY),
                 (0x36, "cd_36", "$36", "ex_satclr_entry", "src/ex_satclr.s", B1_BODY),
                 (0x35, "cd_35", "$35", "ex_sprdma_entry", "src/ex_sprdma.s", B1_BODY))
        names, shas, base_sources, default_sha = set(), set(), None, None
        default_table35 = None
        for combo in itertools.product(["stub", "experimental"], repeat=5):
            cfg = dict(zip(("cd_4a", "cd_25", "cd_24", "cd_36", "cd_35"), combo))
            variant = "m-" + "".join("e" if v == "experimental" else "s" for v in combo)
            with tempfile.TemporaryDirectory(prefix="pce-35-matrix-") as td:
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
                    # Issue #1248: the G5 variant link excludes the LOGO_CALL
                    # wrapper that the excluded-layout normal reference links
                    # (19 B after its shorter OVERRIDES); that region is a
                    # documented extra diff window here when present in $E000-$EFFF.
                    _wrapper = bytes.fromhex("08 48 43 40 48 78 a9 07 53 40 20 00 c0 68 53 40 68 28 60")
                    _logo_at = normal_excluded[:0x1000].find(_wrapper)
                    _logo_window = set(range(_logo_at, _logo_at + len(_wrapper))) if _logo_at >= 0 else set()
                    windows |= _logo_window
                    self.assertEqual(len(windows), 11 + 3 * sum(v == "experimental" for v in combo) + len(_logo_window))
                    diff = {i for i in range(0x1000) if data[i] != normal_excluded[i]}
                    self.assertLessEqual(diff, windows)
                    # Issue #835 item 4: per selected redirect window,
                    # at least one operand byte changed (a legal redirect
                    # may share one address byte). Exact 3-byte targets,
                    # routing, and window subset/size stay pinned above.
                    pending_windows = [(slot02 - 0xE000, 5, False)]
                    pending_windows += [(3 * s, 3, True)
                                        for s in (0x33, 0x03)]
                    for (slot, _, _, _, _, _), val in zip(slots, combo):
                        if val == "experimental":
                            pending_windows.append((3 * slot, 3, True))
                    for base, size, skip_first in pending_windows:
                        self.assertTrue(
                            redirect_window_changed(diff, base, size,
                                                  skip_first),
                            f"redirect window at {base:#x} unchanged")
                    # Vector area: this build's irq_stub x4 + reset (SEI entry).
                    vec = [struct.unpack("<H", data[o:o + 2])[0] for o in range(0x1FF6, 0x2000, 2)]
                    self.assertEqual(vec[:4], [syms["irq_stub"]] * 4)
                    self.assertEqual(vec[4], syms["reset"])
                    self.assertEqual(data[(syms["reset"] & 0xFFFF) - 0xE000], 0x78)
                    if all(v == "stub" for v in combo):
                        default_sha = hashlib.sha256(data).hexdigest()
                        default_table35 = tuple(data[3 * 0x35:3 * 0x35 + 3])
                    elif cfg["cd_35"] == "stub":
                        # Issue #835 item 1: overlapping stub-$35
                        # configurations share the exact $35 table bytes
                        # with the all-stub baseline (side-by-side pin),
                        # pinned to the Pair-1 cross-SHA vector for
                        # continuity with the 65b0cb5/195c425 evidence, and
                        # the full ROM SHA pinned as a drift detector.
                        assert_stub35_table_unchanged(self, data,
                                                    default_table35, man)
                        self.assertEqual(default_table35,
                                         PAIR1_STUB35_VECTOR,
                                         "stub-$35 vector broke Pair-1 "
                                         "continuity (65b0cb5/195c425 agree "
                                         "on 4CE6E1; R45 multibank base 4CEBE1)")
                        self.assertEqual(
                            hashlib.sha256(data).hexdigest(),
                            PINNED_OVERLAPPING_16_STUB["-".join(combo[:4])],
                            f"overlapping stub-$35 ROM drifted: {combo}")
        self.assertEqual(len(names), 32)
        self.assertEqual(len(shas), 32)
        self.assertEqual(default_sha,
                         # combined-diet re-pin (C -39B + D -4B + G-sin
                         # -8B + H -18B + G-extra -4B; see
                         # PINNED_OVERLAPPING_16_STUB note).
                         # $2D re-pin (Issue #55): same 4b19e48a image.
                         # $3B re-pin (Issue #69, merged): same 7f8487c9 image.
                         # #1236 R1 (history): $34 body 40 -> 41 B (same regenerated
                         # all-stub baseline as PINNED_OVERLAPPING_16_STUB).
                         # PR #1254: current value from spec/rom_pins.json.
                         PINNED_OVERLAPPING_16_STUB["stub-stub-stub-stub"],
                         "all-stub default differs from pinned baseline")


if __name__ == "__main__":
    unittest.main()
