#!/usr/bin/env python3
"""Generate a PUBLIC-format IPL boot disc for genuine-BIOS boot observation (Issue #1068).

Reuses existing disc-building functions from tests/integration/geargrafx_ipl_loader.py.
Synthetic media only. No third-party data. No genuine IPL format claim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from geargrafx_ipl_loader import (  # type: ignore  # noqa: E402
    SEL, SECTORS, SECTOR, RAW_BYTES, USER_OFFSET,
    info_sector, make_disc,
)
from make_cd_image import BIN_NAME, CUE_NAME  # type: ignore  # noqa: E402

# Minimal payload: LDA #imm; STA $2FFF; BRA * (writes execution marker to WRAM, then loops)
MARKER_ADDR = 0x2FFF
MARKER_VALUE = 0x42
MARKER_PAYLOAD = bytes([0xA9, MARKER_VALUE, 0x8D, MARKER_ADDR & 0xFF, (MARKER_ADDR >> 8) & 0xFF, 0x80, 0xFE])


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_u16(name: str, value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not (0 <= value <= 0xFFFF):
        raise ValueError(f"{name} must be 0..0xFFFF")
    return value


def _validate_u8(name: str, value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not (0 <= value <= 0xFF):
        raise ValueError(f"{name} must be 0..0xFF")
    return value


def build_disc(out: Path, *, layout: str = "index01", n: int = 1, iplblk: int | None = None,
               sta: int = 0x3000, entry: int = 0x3000, mprs=None, openmode: int = 0,
               payload: bytes = MARKER_PAYLOAD) -> dict:
    if layout not in ("index01", "index01_plus1"):
        raise ValueError("layout must be index01 or index01_plus1")
    if not isinstance(n, int) or isinstance(n, bool) or not (1 <= n <= 31):
        raise ValueError("n must be 1..31")
    # Default iplblk matches layout: body immediately after info sector.
    if iplblk is None:
        iplblk = 1 if layout == "index01" else 2
    if not isinstance(iplblk, int) or isinstance(iplblk, bool) or not (1 <= iplblk <= 255):
        raise ValueError("iplblk must be 1..255")
    _validate_u16("sta", sta)
    _validate_u16("entry", entry)
    _validate_u8("openmode", openmode)

    if mprs is None:
        mprs = [0, 1, 2, 3, 4]  # PUBLIC raw bank indices
    if not isinstance(mprs, (list, tuple)) or len(mprs) != 5:
        raise ValueError("mprs must contain exactly 5 entries")
    mprs = list(mprs)
    for i, v in enumerate(mprs):
        _validate_u8(f"mprs[{i}]", v)

    total = n * SECTOR
    if not isinstance(payload, (bytes, bytearray)) or len(payload) < 1:
        raise ValueError("payload must be non-empty bytes")
    if len(payload) > total:
        raise ValueError(f"payload size out of range: {len(payload)} > {total}")
    body = bytes(payload).ljust(total, b"\x00")

    # Entry must be inside the declared load image.
    load_end = sta + total
    if load_end > 0x10000:
        raise ValueError("load region overflows 16-bit address space")
    if not (sta <= entry < load_end):
        raise ValueError("entry must be within the declared load region")

    info_frame = SEL if layout == "index01" else SEL + 1
    body_start = SEL + iplblk
    body_end = body_start + n - 1

    # Normal-case generator refuses out-of-range fixtures (shared make_disc would silently drop them).
    if not (0 <= info_frame < SECTORS):
        raise ValueError("info_frame is outside disc range")
    if not (0 <= body_start < SECTORS):
        raise ValueError("body_start is outside disc range")
    if body_end >= SECTORS:
        raise ValueError("body range is outside disc range")
    # Info/body overlap check (range, not only equality).
    body_frames = set(range(body_start, body_start + n))
    if info_frame in body_frames:
        raise ValueError("body range collides with info_frame; adjust iplblk/layout")

    cksum = sum(body) & 0xFFFF
    info = info_sector(iplblk, n, sta, entry, mprs, openmode, cksum)
    if len(info) != SECTOR:
        raise ValueError("info sector must be exactly 2048 bytes")

    frames = {info_frame: bytes(info)}
    for i in range(n):
        chunk = body[i * SECTOR:(i + 1) * SECTOR]
        if len(chunk) != SECTOR:
            raise ValueError("body sector must be exactly 2048 bytes")
        frames[body_start + i] = chunk

    out.mkdir(parents=True, exist_ok=True)
    cue = make_disc(out, frames)

    # Remove stale manifest inherited from build_image(); make_disc rewrites CUE/BIN after it.
    stale_manifest = out / "disc-manifest.json"
    if stale_manifest.exists():
        stale_manifest.unlink()

    bin_path = out / BIN_NAME
    cue_path = out / CUE_NAME
    manifest = {
        "format": "oss-pce-public-ipl-boot-disc-v1",
        "generator": "tools/make_public_ipl_boot_disc.py",
        "layout": layout,
        "sel_index01_lba": SEL,
        "disc_sectors": SECTORS,
        "info_frame": info_frame,
        "body_start_frame": body_start,
        "body_end_frame": body_end,
        "n_sectors": n,
        "iplblk": iplblk,
        "sta": sta,
        "entry": entry,
        "mprs_raw": mprs,
        "openmode": openmode,
        "payload_bytes": len(payload),
        "body_total_bytes": total,
        "marker_addr": MARKER_ADDR,
        "marker_value": MARKER_VALUE,
        "bin_name": BIN_NAME,
        "cue_name": CUE_NAME,
        "bin_size": bin_path.stat().st_size,
        "cue_size": cue_path.stat().st_size,
        "bin_sha256": _sha256(bin_path),
        "cue_sha256": _sha256(cue_path),
    }
    (out / "boot-disc-manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--layout", choices=["index01", "index01_plus1"], default="index01")
    p.add_argument("--iplblk", type=int, default=None, help="default: 1 for index01, 2 for index01_plus1")
    p.add_argument("--n", type=int, default=1)
    p.add_argument("--sta", type=lambda x: int(x, 0), default=0x3000)
    p.add_argument("--entry", type=lambda x: int(x, 0), default=0x3000)
    p.add_argument("--openmode", type=lambda x: int(x, 0), default=0)
    args = p.parse_args()
    m = build_disc(args.out, layout=args.layout, n=args.n, iplblk=args.iplblk,
                   sta=args.sta, entry=args.entry, openmode=args.openmode)
    # Print only manifest fields (no local absolute paths).
    public = {k: v for k, v in m.items() if k not in ("bin_name", "cue_name")}
    print(json.dumps(public, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
