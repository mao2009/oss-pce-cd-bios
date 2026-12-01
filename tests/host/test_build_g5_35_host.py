"""Host tests for the $35 EX_SPRDMA B1-analogous experimental wiring (Issue #63).

Synthetic only, no ./rom probing. RED->GREEN: missing source/wiring fails
first; implementation passes after. Real behavior is proved by
tests/integration/test_g5_sprdma_35.py; these host tests pin the builder
contract (stub default preserved, experimental opt-in, fail-closed guards).
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# B1-analogous preservation-only scaffold bytes: PHP PHA PHX PHY PLY PLX PLA PLP RTS.
B1_BODY = bytes((0x08, 0x48, 0xDA, 0x5A, 0x7A, 0xFA, 0x68, 0x28, 0x60))

# Issue #835 item B-1 (Pair-1 evidence): the $35 table vector bytes shared
# by the overlapping 16 stub-$35 configurations across the $35-introduction
# boundary. Pre-$35 SHA 65b0cb5 and post-$35 SHA 195c425 (direct
# parent-child, same DEV input 2589facb:, same toolchain cc65 71746c8)
# produce byte-identical full ROMs for all 16 overlapping configs; the
# current tree keeps the same vector. Full evidence (16 SHA pairs, diff
# map, method) is recorded in PR #891; these pins keep the runnable
# continuity guard. Merged-diet re-pin (this merge of agent/w13-g-arith-diet
# 6ac333c + origin/main 61e6c50: diets C -39B $42/$43 tail share + D -4B
# slot_44 fold + G -8B slot_45 MA_SIN arith diet + H -18B slot_3C/3D
# fall-through + slot_3F dead-A RMW; OVERRIDES start $E23D end $E7B8 size
# 0x57C/1404B, headroom 0x47 below $E800): rebuilt in the merged worktree
# with pinned cc65 71746c8; independent rebuild cross-checked against
# test-reported actuals; deterministic. Byte-diff (DEV ROM file offsets):
# vs main tip 327B = G diet only; vs G tip 1169B = H diet only
# (H sites identical to main tip, cumulative -6/-18 shifts, -3/-6/-18
# APITABLE staircase); max 0x7CA, FALLBACK/BOOT/VECTORS + banks 1-31
# identical. Full-ROM SHA
# pins below are drift detectors for the
# overlapping 16: intentional builder changes need Owner-approved pin
# updates, never silent expectation edits.
PAIR1_STUB35_VECTOR = (0x4C, 0xF0, 0xE1)
PINNED_OVERLAPPING_16_STUB = {
    "stub-stub-stub-stub":
        "a38bf3a10a66284ae71cf89c8868ac3a586721950a97f8ae4b5d7fd03ffd4f62",
    "stub-stub-stub-experimental":
        "2371a4030ac40fb263d2b15e80502f4f41b8902fff8125a6875b80c8ea1aa0e3",
    "stub-stub-experimental-stub":
        "c65ce9acd54d6048432ca0c805d269660bf70ffff436c46d08e4e4423d391d21",
    "stub-stub-experimental-experimental":
        "6956d56df091544e87eadc003e1167ac8ef8dd0be6c9de108fb23157a811fde3",
    "stub-experimental-stub-stub":
        "809c77c97e7d1ec4ee45ce4c0f950d0b1f7c6f8b5f71cc986d42209e502ec37e",
    "stub-experimental-stub-experimental":
        "ea06f4c457ab8f9e80ba6314a1b37fef4b3fdb78e2d9617d98215ef61c42364b",
    "stub-experimental-experimental-stub":
        "bcf0ae642dd6f489fb2460a36b183a9e62c630c365a947be7a5ccf16b8dbde0f",
    "stub-experimental-experimental-experimental":
        "a81417ba7643295e05fc009c34f944ced79524103b87e49289d60c1e70a1c20b",
    "experimental-stub-stub-stub":
        "516a6b073311232836a009e37564abda82b19588376fc499c551899fe0411e85",
    "experimental-stub-stub-experimental":
        "a53a2f64841ca81e4d1fa55a1622a493b4eccf7c291092828887abdd3ffd5f71",
    "experimental-stub-experimental-stub":
        "475a294d29d17bae5ec7fb276438fd6d094cf40ca96d66f7ec9ff7802d5964e5",
    "experimental-stub-experimental-experimental":
        "b9928097de5c4de6f5b53d4e60b9902b1e3e1a92acb4f91dee7649115db714bb",
    "experimental-experimental-stub-stub":
        "b5578222cf7941e0e6c748f950ecd20a072d7e7ebe1dafc3337b6472d0902368",
    "experimental-experimental-stub-experimental":
        "12465b014e533988e422e8f0a47e5a0933a7a49cd8bf532647f607710373c983",
    "experimental-experimental-experimental-stub":
        "69354f2d85a6085ed613a4f3a188ba43414f4b9153758b0a3429f5d5b0e192a2",
    "experimental-experimental-experimental-experimental":
        "d61cf8f1e2526741cfe8aca9527bd7a871743a0a44f6a378299b1fd692880a99",
}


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
                             self.normal[3 * 0x35:3 * 0x35 + 3])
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
            pinned = "a38bf3a10a66284ae71cf89c8868ac3a586721950a97f8ae4b5d7fd03ffd4f62"  # merged-diet re-pin; see PINNED_OVERLAPPING_16_STUB note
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
            self.assertEqual(data[at_35:at_35 + 3], self.normal[at_35:at_35 + 3])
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
                            self.assertEqual(data[at:at + 3], normal[at:at + 3])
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
                    self.assertEqual(len(windows), 11 + 3 * sum(v == "experimental" for v in combo))
                    diff = {i for i in range(0x1000) if data[i] != normal[i]}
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
                                         "on 4CF0E1)")
                        self.assertEqual(
                            hashlib.sha256(data).hexdigest(),
                            PINNED_OVERLAPPING_16_STUB["-".join(combo[:4])],
                            f"overlapping stub-$35 ROM drifted: {combo}")
        self.assertEqual(len(names), 32)
        self.assertEqual(len(shas), 32)
        self.assertEqual(default_sha,
                         # merged-diet re-pin (C -39B + D -4B + G -8B + H -18B; see
                         # PINNED_OVERLAPPING_16_STUB note).
                         "a38bf3a10a66284ae71cf89c8868ac3a586721950a97f8ae4b5d7fd03ffd4f62",
                         "all-stub default differs from pinned baseline")


if __name__ == "__main__":
    unittest.main()
