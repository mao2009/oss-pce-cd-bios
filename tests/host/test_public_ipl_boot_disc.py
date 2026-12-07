import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

# Import generator without making tools a package.
_spec = importlib.util.spec_from_file_location(
    "make_public_ipl_boot_disc", ROOT / "tools" / "make_public_ipl_boot_disc.py")
_mod = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_mod)

from geargrafx_ipl_loader import info_sector, SEL, SECTORS, SECTOR, RAW_BYTES, USER_OFFSET
from make_cd_image import BIN_NAME


def _read_user_sector(out: Path, frame: int) -> bytes:
    raw = (out / BIN_NAME).read_bytes()
    off = frame * RAW_BYTES + USER_OFFSET
    return raw[off:off + SECTOR]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PublicIplBootDiscTests(unittest.TestCase):
    def test_index01_layout_places_info_and_body(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d"
            m = _mod.build_disc(out, layout="index01", iplblk=1, sta=0x2800, entry=0x2800)
            self.assertEqual(m["info_frame"], SEL)
            self.assertEqual(m["body_start_frame"], SEL + 1)
            self.assertEqual(m["body_end_frame"], SEL + 1)
            info = _read_user_sector(out, SEL)
            body = _read_user_sector(out, SEL + 1)
            # info sector fields
            self.assertEqual(info[0:3], (1).to_bytes(3, "big"))  # iplblk
            self.assertEqual(info[3], 1)  # n
            self.assertEqual(int.from_bytes(info[4:6], "little"), 0x2800)
            self.assertEqual(int.from_bytes(info[6:8], "little"), 0x2800)
            self.assertEqual(list(info[8:13]), [0, 1, 2, 3, 4])
            self.assertEqual(info[32:55], b"PC Engine CD-ROM SYSTEM")
            # payload marker present at start of body
            self.assertEqual(body[:7], bytes([0xA9, 0x42, 0x8D, 0xFF, 0x2F, 0x80, 0xFE]))
            # manifest
            manifest = json.loads((out / "boot-disc-manifest.json").read_text())
            self.assertEqual(manifest["marker_addr"], 0x2FFF)
            self.assertEqual(manifest["marker_value"], 0x42)
            self.assertEqual(manifest["format"], "oss-pce-public-ipl-boot-disc-v1")

    def test_index01_plus1_layout_matches_dev_loader_convention(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d"
            m = _mod.build_disc(out, layout="index01_plus1", iplblk=2, sta=0x3000, entry=0x3000)
            self.assertEqual(m["info_frame"], SEL + 1)
            self.assertEqual(m["body_start_frame"], SEL + 2)
            self.assertEqual(m["body_end_frame"], SEL + 2)
            info = _read_user_sector(out, SEL + 1)
            self.assertEqual(info[32:55], b"PC Engine CD-ROM SYSTEM")
            body = _read_user_sector(out, SEL + 2)
            self.assertEqual(body[0], 0xA9)  # payload starts

    def test_body_collision_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                _mod.build_disc(Path(td) / "d", layout="index01_plus1", iplblk=1)
            self.assertIn("collides", str(ctx.exception))

    def test_multisector_body_n2_preserves_bin_size_and_sector_lengths(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d"
            m = _mod.build_disc(out, layout="index01", n=2, iplblk=2, sta=0x3000, entry=0x3000)
            bin_path = out / BIN_NAME
            raw = bin_path.read_bytes()
            self.assertEqual(len(raw), SECTORS * RAW_BYTES)
            # body occupies two full sectors
            self.assertEqual(m["body_start_frame"], SEL + 2)
            self.assertEqual(m["body_end_frame"], SEL + 3)
            b0 = _read_user_sector(out, SEL + 2)
            b1 = _read_user_sector(out, SEL + 3)
            self.assertEqual(len(b0), SECTOR)
            self.assertEqual(len(b1), SECTOR)
            # payload marker at start of first body sector; rest padded
            self.assertEqual(b0[:7], bytes([0xA9, 0x42, 0x8D, 0xFF, 0x2F, 0x80, 0xFE]))
            self.assertEqual(b0[7:], b"\x00" * (SECTOR - 7))
            self.assertEqual(b1, b"\x00" * SECTOR)

    def test_n31_body_fills_to_disc_end(self):
        # SEL=265, iplblk=2 => body_start=267, n=31 => end=297 (< 300)
        # Use sta=0x0000 so the 31-sector load region (0xF800 bytes) fits in 16-bit space.
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d"
            m = _mod.build_disc(out, layout="index01_plus1", n=31, iplblk=2, sta=0x0000, entry=0x0000)
            self.assertEqual(m["body_end_frame"], 297)
            self.assertEqual((out / BIN_NAME).stat().st_size, SECTORS * RAW_BYTES)
            last = _read_user_sector(out, 297)
            self.assertEqual(len(last), SECTOR)

    def test_payload_size_bounds(self):
        with tempfile.TemporaryDirectory() as td:
            # payload length 1 is accepted
            m = _mod.build_disc(Path(td) / "d1", layout="index01", n=1, iplblk=1, payload=b"\xEA")
            self.assertEqual(m["payload_bytes"], 1)
            # exact capacity accepted
            p = bytes(range(256)) * 8  # 2048
            m2 = _mod.build_disc(Path(td) / "d2", layout="index01", n=1, iplblk=1, payload=p)
            self.assertEqual(m2["payload_bytes"], SECTOR)
            # empty rejected
            with self.assertRaises(ValueError):
                _mod.build_disc(Path(td) / "d3", layout="index01", n=1, iplblk=1, payload=b"")
            # oversize by one rejected
            with self.assertRaises(ValueError):
                _mod.build_disc(Path(td) / "d4", layout="index01", n=1, iplblk=1, payload=b"\x00" * (SECTOR + 1))
            # n=2 allows 4096
            m3 = _mod.build_disc(Path(td) / "d5", layout="index01", n=2, iplblk=2, payload=b"\xAA" * (2 * SECTOR))
            self.assertEqual(m3["payload_bytes"], 2 * SECTOR)
            # n=2 rejects 4097
            with self.assertRaises(ValueError):
                _mod.build_disc(Path(td) / "d6", layout="index01", n=2, iplblk=2, payload=b"\x00" * (2 * SECTOR + 1))

    def test_out_of_range_body_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            # iplblk=35 => body_start=300 == SECTORS: out of range
            with self.assertRaises(ValueError) as ctx:
                _mod.build_disc(Path(td) / "d1", layout="index01", n=1, iplblk=35, sta=0x3000, entry=0x3000)
            self.assertIn("outside disc range", str(ctx.exception))
            # body fully out of range
            with self.assertRaises(ValueError):
                _mod.build_disc(Path(td) / "d2", layout="index01", n=1, iplblk=100)
            # last sector overflows (n=31, iplblk=5 => start=270 end=300 == SECTORS)
            with self.assertRaises(ValueError):
                _mod.build_disc(Path(td) / "d3", layout="index01", n=31, iplblk=5, sta=0x0000, entry=0x0000)
            # boundary accepted: iplblk=4, n=31 => start=269 end=299
            m = _mod.build_disc(Path(td) / "d4", layout="index01", n=31, iplblk=4, sta=0x0000, entry=0x0000)
            self.assertEqual(m["body_end_frame"], 299)

    def test_manifest_reflects_final_files_and_stale_manifest_removed(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "d"
            m = _mod.build_disc(out, layout="index01", n=2, iplblk=2, sta=0x3000, entry=0x3000)
            # stale disc-manifest.json from build_image/make_disc must not remain
            self.assertFalse((out / "disc-manifest.json").exists())
            # manifest matches final files
            manifest = json.loads((out / "boot-disc-manifest.json").read_text())
            bin_path = out / BIN_NAME
            cue_path = out / "oss-pce-cd-test.cue"
            self.assertEqual(manifest["bin_sha256"], _sha256(bin_path))
            self.assertEqual(manifest["cue_sha256"], _sha256(cue_path))
            self.assertEqual(manifest["bin_size"], bin_path.stat().st_size)
            self.assertEqual(manifest["cue_size"], cue_path.stat().st_size)
            self.assertEqual(manifest["body_end_frame"], manifest["body_start_frame"] + manifest["n_sectors"] - 1)
            self.assertEqual(manifest["body_total_bytes"], manifest["n_sectors"] * SECTOR)
            # returned manifest agrees
            self.assertEqual(m["bin_sha256"], manifest["bin_sha256"])

    def test_identical_conditions_produce_identical_content(self):
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "a"
            b = Path(td) / "b"
            ma = _mod.build_disc(a, layout="index01_plus1", n=2, iplblk=2, sta=0x4000, entry=0x4000)
            mb = _mod.build_disc(b, layout="index01_plus1", n=2, iplblk=2, sta=0x4000, entry=0x4000)
            self.assertEqual(ma["bin_sha256"], mb["bin_sha256"])
            self.assertEqual(ma["cue_sha256"], mb["cue_sha256"])
            self.assertEqual((a / BIN_NAME).read_bytes(), (b / BIN_NAME).read_bytes())

    def test_input_validation(self):
        with tempfile.TemporaryDirectory() as td:
            base = dict(out=Path(td) / "d", layout="index01", n=1, iplblk=1, sta=0x3000, entry=0x3000)
            def bad(**kw):
                args = dict(base)
                args["out"] = Path(td) / f"d{len(list(Path(td).iterdir()))}"
                args.update(kw)
                with self.assertRaises(ValueError):
                    _mod.build_disc(**args)

            bad(mprs=[0, 1, 2, 3])          # wrong length
            bad(mprs=[0, 1, 2, 3, 4, 5])     # wrong length
            bad(mprs=[0, 1, 2, 256, 4])      # out of range
            bad(mprs=[0, -1, 2, 3, 4])       # negative
            bad(sta=-1)
            bad(sta=0x10000)
            bad(entry=-1)
            bad(entry=0x10000)
            bad(openmode=-1)
            bad(openmode=256)
            bad(n=0)
            bad(n=32)
            bad(iplblk=0)
            bad(iplblk=256)
            bad(layout="bad")
            # entry outside load region
            bad(entry=0x2FFF)  # below sta
            bad(entry=0x3000 + SECTOR)  # at end (one past)
            # load region overflow
            bad(sta=0xFFFF, n=1, entry=0xFFFF)

    def test_cli_default_iplblk_matches_layout(self):
        # The generator default (None -> auto) must not collide for either layout.
        with tempfile.TemporaryDirectory() as td:
            m1 = _mod.build_disc(Path(td) / "a", layout="index01")
            self.assertEqual(m1["iplblk"], 1)
            self.assertNotEqual(m1["info_frame"], m1["body_start_frame"])
            m2 = _mod.build_disc(Path(td) / "b", layout="index01_plus1")
            self.assertEqual(m2["iplblk"], 2)
            self.assertNotEqual(m2["info_frame"], m2["body_start_frame"])


if __name__ == "__main__":
    unittest.main()
