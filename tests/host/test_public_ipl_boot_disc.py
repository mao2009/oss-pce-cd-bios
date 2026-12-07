import importlib.util
import json
import sys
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

from geargrafx_ipl_loader import info_sector, SEL, SECTOR, RAW_BYTES, USER_OFFSET
from make_cd_image import BIN_NAME


def _read_user_sector(out: Path, frame: int) -> bytes:
    raw = (out / BIN_NAME).read_bytes()
    off = frame * RAW_BYTES + USER_OFFSET
    return raw[off:off + SECTOR]


def test_index01_layout_places_info_and_body(tmp_path: Path):
    m = _mod.build_disc(tmp_path / "d", layout="index01", iplblk=1, sta=0x2800, entry=0x2800)
    d = tmp_path / "d"
    assert m["info_frame"] == SEL
    assert m["body_start_frame"] == SEL + 1
    info = _read_user_sector(d, SEL)
    body = _read_user_sector(d, SEL + 1)
    # info sector fields
    assert info[0:3] == (1).to_bytes(3, "big")  # iplblk
    assert info[3] == 1  # n
    assert int.from_bytes(info[4:6], "little") == 0x2800
    assert int.from_bytes(info[6:8], "little") == 0x2800
    assert list(info[8:13]) == [0, 1, 2, 3, 4]
    assert info[32:55] == b"PC Engine CD-ROM SYSTEM"
    # payload marker present at start of body
    assert body[:7] == bytes([0xA9, 0x42, 0x8D, 0xFF, 0x2F, 0x80, 0xFE])
    # manifest
    manifest = json.loads((d / "boot-disc-manifest.json").read_text())
    assert manifest["marker_addr"] == 0x2FFF
    assert manifest["marker_value"] == 0x42


def test_index01_plus1_layout_matches_dev_loader_convention(tmp_path: Path):
    m = _mod.build_disc(tmp_path / "d", layout="index01_plus1", iplblk=2, sta=0x3000, entry=0x3000)
    d = tmp_path / "d"
    assert m["info_frame"] == SEL + 1
    assert m["body_start_frame"] == SEL + 2
    info = _read_user_sector(d, SEL + 1)
    assert info[32:55] == b"PC Engine CD-ROM SYSTEM"
    body = _read_user_sector(d, SEL + 2)
    assert body[0] == 0xA9  # payload starts


def test_body_collision_rejected(tmp_path: Path):
    try:
        _mod.build_disc(tmp_path / "d", layout="index01_plus1", iplblk=1)
    except ValueError as e:
        assert "collides" in str(e)
    else:
        raise AssertionError("expected collision")
