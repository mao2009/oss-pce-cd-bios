"""R3 Lane B: media identity stays measurable for sync-mismatched CUE shapes."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path

from tools.cue_analysis import analyze
from tools.experimental_track_selection import (
    SelectionError, media_identity, verify_media_identity, selection_from_cue)
from tools.g5_progress_model import check_embedded_selection_vs_executed
from tools.synthetic_boot_media import write_case, CUE_NAME, BIN_NAME


class R3LaneBMediaIdentityTests(unittest.TestCase):
    def _case(self, tmp, mutation="NONE", layout="V1"):
        root = Path(tmp)
        write_case(root, mutation, layout)
        return root / CUE_NAME

    def test_v1_and_v2_identity_measurable(self):
        for layout in ("V1", "V2"):
            with tempfile.TemporaryDirectory() as tmp:
                cue = self._case(tmp, "NONE", layout)
                ident = media_identity(cue)
                self.assertEqual(ident["cue"], CUE_NAME)
                self.assertIn("layout", ident)

    def test_sync_mismatch_identity_measurable_but_selection_rejects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V2")
            cue = root / CUE_NAME
            data = bytearray((root / BIN_NAME).read_bytes())
            off = 241 * 2352
            data[off] = 1  # break sync
            (root / BIN_NAME).write_bytes(data)
            # Content validation still detects the corruption.
            report = analyze(cue)
            self.assertFalse(report["structurally_valid"])
            self.assertTrue(report["findings"])
            # Layout-only identity remains measurable for D-gate comparison.
            ident = media_identity(cue)
            self.assertEqual(ident["cue"], CUE_NAME)
            self.assertEqual(len(ident["layout"]), 2)
            # Strict selection/analyze path still rejects invalid content.
            with self.assertRaises(SelectionError):
                selection_from_cue(cue, cue)
            # D-gate identity comparison itself is measurable on identical content.
            verify_media_identity(ident, cue)

    def test_multi_bin_and_pregap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cue_text = ('FILE "a.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n'
                        'FILE "b.bin" BINARY\n  TRACK 02 MODE1/2352\n    INDEX 00 00:00:00\n    INDEX 01 00:02:00\n')
            (root / "a.bin").write_bytes(b"\x00" * (4 * 2352))
            (root / "b.bin").write_bytes(b"\x00" * (154 * 2352))
            (root / "t.cue").write_text(cue_text)
            ident = media_identity(root / "t.cue")
            self.assertEqual(len(ident["files"]), 2)
            self.assertEqual(len(ident["layout"]), 2)

    def test_index_00_and_01(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V2")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            track = [t for t in ident["layout"] if t["number"] == 2][0]
            self.assertIn("0", track["index"])
            self.assertIn("1", track["index"])

    def test_bad_index_order_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.bin").write_bytes(b"\x00" * (4 * 2352))
            (root / "t.cue").write_text('FILE "a.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:01:00\n')
            with self.assertRaises(SelectionError):
                media_identity(root / "t.cue")

    def test_index_beyond_file_frames_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.bin").write_bytes(b"\x00" * (10 * 2352))
            (root / "t.cue").write_text(
                'FILE "a.bin" BINARY\n'
                '  TRACK 01 MODE1/2352\n'
                '    INDEX 01 00:00:00\n'
                '  TRACK 02 MODE1/2352\n'
                '    INDEX 01 00:20:00\n'  # beyond 10 frames
            )
            with self.assertRaises(SelectionError):
                media_identity(root / "t.cue")

    def test_bin_size_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            (root / BIN_NAME).write_bytes(b"\x00" * 100)  # not multiple
            cue = root / CUE_NAME
            with self.assertRaises(SelectionError):
                media_identity(cue)

    def test_invalid_sector_form_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.bin").write_bytes(b"\x00" * (4 * 2352))
            (root / "t.cue").write_text('FILE "a.bin" BINARY\n  TRACK 01 FOOBAR\n    INDEX 01 00:00:00\n')
            with self.assertRaises(SelectionError):
                media_identity(root / "t.cue")

    def test_cue_change_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            cue.write_text(cue.read_text() + "REM x\n")
            with self.assertRaises(SelectionError):
                verify_media_identity(ident, cue)

    def test_bin_change_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            data = bytearray((root / BIN_NAME).read_bytes()); data[0] ^= 1
            (root / BIN_NAME).write_bytes(data)
            with self.assertRaises(SelectionError):
                verify_media_identity(ident, cue)

    def test_sha_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            # tamper sha in identity copy
            tampered = dict(ident)
            tampered["files"] = [dict(f, sha256="0"*64) for f in ident["files"]]
            with self.assertRaises(SelectionError):
                verify_media_identity(tampered, cue)

    def test_medium_swap_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            # second distinct cue
            root2 = Path(tmp) / "other"
            write_case(root2, "NONE", "V2")
            other_cue = root2 / CUE_NAME
            with self.assertRaises(SelectionError):
                verify_media_identity(ident, other_cue)

    def test_d_gate_embedded_equals_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            ident = media_identity(cue)
            # build minimal manifest
            manifest = {"selection_contract": {"lba": 241 if False else 16, "track": 2 if False else 2, "media_identity": ident}}
            # Need correct lba/track from selection
            sel = selection_from_cue(cue, cue)
            manifest = {"selection_contract": {"lba": sel["lba"], "track": sel["track"], "media_identity": sel["media_identity"]}}
            executed = {"lba": sel["lba"], "track": sel["track"], "identity": media_identity(cue)}
            check_embedded_selection_vs_executed(manifest, executed)

    def test_non_ascii_cue_filename_identity_measurable(self):
        """UTF-8 non-ASCII FILE name: identity must decode CUE as UTF-8 (not ASCII
        replacement) so the referenced BIN resolves. Structural class for #1019
        D-gate 'unmeasurable' (commercial normal arm uses UTF-8 CUE parsing)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            bin_name = "ゲームディスク.bin"
            (root / BIN_NAME).rename(root / bin_name)
            cue.write_text(cue.read_text().replace(BIN_NAME, bin_name), encoding="utf-8")
            ident = media_identity(cue)
            self.assertEqual(ident["files"][0]["path"], bin_name)
            self.assertEqual(len(ident["layout"]), 2)
            verify_media_identity(ident, cue)
            sel = selection_from_cue(cue, cue)
            manifest = {"selection_contract": {"lba": sel["lba"], "track": sel["track"],
                                               "media_identity": sel["media_identity"]}}
            check_embedded_selection_vs_executed(
                manifest, {"lba": sel["lba"], "identity": media_identity(cue)})

    def test_non_ascii_cue_filename_mismatch_still_rejected(self):
        """Non-ASCII identity is measurable but a different medium is still rejected."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            bin_name = "ゲームディスク.bin"
            (root / BIN_NAME).rename(root / bin_name)
            cue.write_text(cue.read_text().replace(BIN_NAME, bin_name), encoding="utf-8")
            ident = media_identity(cue)
            data = bytearray((root / bin_name).read_bytes())
            data[100] ^= 1
            (root / bin_name).write_bytes(data)
            with self.assertRaises(SelectionError):
                verify_media_identity(ident, cue)

    def test_utf8_bom_cue_identity_measurable(self):
        """UTF-8 BOM CUE is accepted (utf-8-sig)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_case(root, "NONE", "V1")
            cue = root / CUE_NAME
            cue.write_bytes(b"\xef\xbb\xbf" + cue.read_bytes())
            ident = media_identity(cue)
            self.assertEqual(len(ident["layout"]), 2)
            verify_media_identity(ident, cue)

    def test_invalid_utf8_cue_rejected_fail_closed(self):
        """Invalid UTF-8 CUE is rejected (fail-closed), not guessed."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.bin").write_bytes(b"\x00" * (2352 * 16))
            cue = root / "test.cue"
            cue.write_bytes(b'FILE "a.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n\xff\xfe\n')
            with self.assertRaises(SelectionError):
                media_identity(cue)

    def test_cp932_cue_rejected_fail_closed(self):
        """Non-UTF-8 encoding (cp932) is rejected (fail-closed), not guessed."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_name = "ゲーム.bin"
            (root / bin_name).write_bytes(b"\x00" * (2352 * 300))
            cue = root / "test.cue"
            cue.write_text(
                f'FILE "{bin_name}" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n',
                encoding="cp932")
            with self.assertRaises(SelectionError):
                media_identity(cue)


if __name__ == "__main__":
    unittest.main()
