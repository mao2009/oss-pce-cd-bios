"""Host tests for BM_FILES_DEV_V1 fixture builder + reference enumerator.

The DEV contract is project-defined (genuine $1D ABI UNKNOWN); these tests
pin the fixture/enumerator mirror of src/overrides/slot_1D.s +
src/bank2/code_cd_read.s (BMFILES segment) semantics.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import bm_files_dev_fixture as fx


class TestBuildDevBramImage(unittest.TestCase):
    def test_empty_formatted(self):
        img = fx.build_dev_bram_image()
        self.assertEqual(len(img), 2048)
        self.assertEqual(img[:8], fx.DEV_MAGIC)
        self.assertEqual(img[8], 0)  # terminator

    def test_entries_layout(self):
        img = fx.build_dev_bram_image([(b"SAVE01", 0x1234), (b"OPTION", 16)])
        self.assertEqual(img[8:20], b"SAVE01\x00\x00\x00\x00\x00\x00")
        self.assertEqual(img[20:22], bytes((0x34, 0x12)))
        self.assertEqual(img[22:34], b"OPTION\x00\x00\x00\x00\x00\x00")
        self.assertEqual(img[36], 0)  # terminator after 2 entries

    def test_corrupt_truncate_last_lengths(self):
        for k in (1, 7, 13):
            img = fx.build_dev_bram_image([(b"SAVE01", 5)], corrupt_truncate_last=k)
            self.assertEqual(len(img), 2048)
            # tail of the (only) entry from offset 8+k is zeroed
            self.assertEqual(img[8 + k:8 + 14], b"\x00" * (14 - k))

    def test_corrupt_truncate_last_invalid(self):
        with self.assertRaises(ValueError):
            fx.build_dev_bram_image([(b"A", 1)], corrupt_truncate_last=15)
        with self.assertRaises(ValueError):
            fx.build_dev_bram_image([], corrupt_truncate_last=3)

    def test_name_validation(self):
        with self.assertRaises(ValueError):
            fx.build_dev_bram_image([(b"TOOLONGNAME12", 1)])
        with self.assertRaises(ValueError):
            fx.build_dev_bram_image([(b"A\x00B", 1)])
        with self.assertRaises(ValueError):
            fx.build_dev_bram_image([(b"", 1)])


class TestEnumerateDevBram(unittest.TestCase):
    def test_empty_directory(self):
        err, entries = fx.enumerate_dev_bram(fx.build_dev_bram_image(), 0x3400)
        self.assertEqual((err, entries), (fx.ERR_NONE, []))

    def test_multiple_files_insertion_order(self):
        img = fx.build_dev_bram_image([(b"SAVE01", 300), (b"OPTION", 16), (b"X", 0)])
        err, entries = fx.enumerate_dev_bram(img, 0x3400)
        self.assertEqual(err, fx.ERR_NONE)
        self.assertEqual(entries, [(b"SAVE01", 300), (b"OPTION", 16), (b"X", 0)])

    def test_bad_magic(self):
        img = bytearray(fx.build_dev_bram_image([(b"A", 1)]))
        img[0] = 0x58
        err, entries = fx.enumerate_dev_bram(bytes(img), 0x3400)
        self.assertEqual((err, entries), (fx.ERR_BAD_MAGIC, []))

    def test_bad_buffer_range(self):
        img = fx.build_dev_bram_image()
        for bad in (0x1FFF, 0x4000, 0x0000):
            err, _ = fx.enumerate_dev_bram(img, bad)
            self.assertEqual(err, fx.ERR_BAD_BUF, hex(bad))

    def test_buffer_capacity_end_bound(self):
        img = fx.build_dev_bram_image([(b"F%d" % i, 1) for i in range(10)])
        # 10*14=140 bytes; end bound is $3F60 (CR64-02): $3F80 bad, $3E00 ok
        err, _ = fx.enumerate_dev_bram(img, 0x3F80)
        self.assertEqual(err, fx.ERR_BAD_BUF)
        err, entries = fx.enumerate_dev_bram(img, 0x3E00)
        self.assertEqual(err, fx.ERR_NONE)
        self.assertEqual(len(entries), 10)

    def test_exact_end_ok(self):
        img = fx.build_dev_bram_image([(b"A", 1)] * 1)
        err, _ = fx.enumerate_dev_bram(img, 0x3F60 - 14)
        self.assertEqual(err, fx.ERR_NONE)
        err, _ = fx.enumerate_dev_bram(img, 0x3F60 - 14 + 1)
        self.assertEqual(err, fx.ERR_BAD_BUF)

    def test_buffer_range_excludes_scratch_stack_and_toc(self):
        img = fx.build_dev_bram_image([(b"A", 1)])
        for bad in (0x2000, 0x20FA, 0x2100, 0x21FF, 0x3F60):
            err, _ = fx.enumerate_dev_bram(img, bad)
            self.assertEqual(err, fx.ERR_BAD_BUF, hex(bad))
        for good in (0x2200, 0x3400):
            err, _ = fx.enumerate_dev_bram(img, good)
            self.assertEqual(err, fx.ERR_NONE, hex(good))

    def test_unterminated_directory_is_corrupt(self):
        img = fx.build_dev_bram_image([(b"A", 1)], terminate=False)
        err, entries = fx.enumerate_dev_bram(img, 0x3400)
        self.assertEqual(err, fx.ERR_CORRUPT)
        self.assertEqual(len(img), 2048)

    def test_name_without_nul_is_corrupt(self):
        img = bytearray(fx.build_dev_bram_image())
        img[8:20] = b"ABCDEFGHIJKL"  # 12 nonzero bytes, no NUL
        err, _ = fx.enumerate_dev_bram(bytes(img), 0x3400)
        self.assertEqual(err, fx.ERR_CORRUPT)

    def test_entry_straddling_end_is_corrupt(self):
        img = bytearray(fx.build_dev_bram_image())
        # place a valid-looking entry at 2040 (only 8 bytes remain)
        img[2040:2048] = b"NAME\x00\x00\x00\x00"
        # entries before it: make all preceding bytes terminator-free by
        # filling with a 1-byte-name entry pattern is complex; instead
        # truncate: build image whose first entry starts at 8 and chain
        # entries to the end via direct construction
        img = bytearray(b"\x00" * 2048)
        img[0:8] = fx.DEV_MAGIC
        off = 8
        while off + 14 <= 2040:
            img[off:off + 12] = b"F\x00" + b"\x00" * 10
            img[off + 12:off + 14] = b"\x01\x00"
            off += 14
        # off now at last full entry start <= 2026... force a straddle:
        img[off:off + 8] = b"LAST\x00\x00\x00\x00"
        err, _ = fx.enumerate_dev_bram(bytes(img), 0x3400)
        self.assertEqual(err, fx.ERR_CORRUPT)

    def test_cd_state_overlap_refused(self):
        img = fx.build_dev_bram_image([(b"A", 1), (b"B", 2)])
        for bad in (0x2400, 0x23F8, 0x240F):
            err, _ = fx.enumerate_dev_bram(img, bad)
            self.assertEqual(err, fx.ERR_BAD_BUF, hex(bad))
        for good in (0x2410, 0x23E4):
            err, _ = fx.enumerate_dev_bram(img, good)
            self.assertEqual(err, fx.ERR_NONE, hex(good))

    def test_zero_entry_at_cd_state_refused(self):
        # R66 review: asm refuses any start in $2400-$240F even when empty
        err, _ = fx.enumerate_dev_bram(fx.build_dev_bram_image(), 0x2400)
        self.assertEqual(err, fx.ERR_BAD_BUF)
        err, _ = fx.enumerate_dev_bram(fx.build_dev_bram_image(), 0x23F0)
        self.assertEqual(err, fx.ERR_NONE)

    def test_wrong_image_size(self):
        err, _ = fx.enumerate_dev_bram(b"\x00" * 1024, 0x3400)
        self.assertEqual(err, fx.ERR_CORRUPT)


class TestDevContractGuards(unittest.TestCase):
    def test_slot_1d_sources_exist_and_ledger_not_ready(self):
        import json
        self.assertTrue((ROOT / "src/overrides/slot_1D.s").is_file())
        bank2 = (ROOT / "src/bank2/code_cd_read.s").read_text()
        self.assertIn('.segment "BMFILES"', bank2)
        self.assertIn("bm_files_dev_entry", bank2)
        cfg = (ROOT / "src/bank2.cfg").read_text()
        self.assertIn("BMFILES", cfg)
        ledger = json.loads((ROOT / "spec/dev_implementations.json").read_text())
        e = [s for s in ledger["slots"] if s["id"] == 29][0]
        self.assertEqual(e["state"], "NOT_READY")
        self.assertEqual(e["abi_contract"]["status"], "UNKNOWN")
        self.assertIsNotNone(e["implementation"])


if __name__ == "__main__":
    unittest.main()
