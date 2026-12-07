#!/usr/bin/env python3
"""Generate a PUBLIC-format IPL boot disc for genuine-BIOS boot observation (Issue #1068).

Reuses existing disc-building functions from tests/integration/geargrafx_ipl_loader.py.
Synthetic media only. No third-party data. No genuine IPL format claim.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
from geargrafx_ipl_loader import (  # type: ignore  # noqa: E402
    SEL, SECTOR, RAW_BYTES, USER_OFFSET, MPRS_STD,
    info_sector, body_for, case_disc, make_disc,
)
from make_cd_image import BIN_NAME, CUE_NAME  # type: ignore  # noqa: E402

# Minimal payload: LDA #imm; STA $2FFF; BRA * (writes execution marker to WRAM, then loops)
MARKER_ADDR = 0x2FFF
MARKER_VALUE = 0x42
MARKER_PAYLOAD = bytes([0xA9, MARKER_VALUE, 0x8D, MARKER_ADDR & 0xFF, (MARKER_ADDR >> 8) & 0xFF, 0x80, 0xFE])


def build_disc(out: Path, *, layout: str = "index01", n: int = 1, iplblk: int | None = None,
               sta: int = 0x3000, entry: int = 0x3000, mprs=None, openmode: int = 0,
               payload: bytes = MARKER_PAYLOAD) -> dict:
    if mprs is None:
        mprs = [0, 1, 2, 3, 4]  # PUBLIC raw bank indices
    if not (1 <= n <= 31):
        raise ValueError("n must be 1..31")
    if layout not in ("index01", "index01_plus1"):
        raise ValueError("layout must be index01 or index01_plus1")
    # Default iplblk matches layout: body immediately after info sector.
    if iplblk is None:
        iplblk = 1 if layout == "index01" else 2
    if not (1 <= iplblk <= 255):
        raise ValueError("iplblk must be 1..255")
    body = payload + bytes(SECTOR - (len(payload) % SECTOR or SECTOR))
    body = body[: n * SECTOR]
    cksum = sum(body) & 0xFFFF
    info = info_sector(iplblk, n, sta, entry, list(mprs), openmode, cksum)
    info_frame = SEL if layout == "index01" else SEL + 1
    body_start = SEL + iplblk
    if body_start == info_frame:
        raise ValueError("body_start collides with info_frame; adjust iplblk/layout")
    frames = {info_frame: bytes(info)}
    for i in range(n):
        frames[body_start + i] = body[i * SECTOR:(i + 1) * SECTOR]
    cue = make_disc(out, frames)
    manifest = {
        "generator": "tools/make_public_ipl_boot_disc.py",
        "layout": layout,
        "sel_index01_lba": SEL,
        "info_frame": info_frame,
        "body_start_frame": body_start,
        "n_sectors": n,
        "iplblk": iplblk,
        "sta": sta,
        "entry": entry,
        "mprs_raw": list(mprs),
        "openmode": openmode,
        "payload_bytes": len(payload),
        "marker_addr": MARKER_ADDR,
        "marker_value": MARKER_VALUE,
        "cue": str(cue),
    }
    (out / "boot-disc-manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--layout", choices=["index01", "index01_plus1"], default="index01")
    p.add_argument("--iplblk", type=int, default=1)
    p.add_argument("--sta", type=lambda x: int(x, 0), default=0x3000)
    p.add_argument("--entry", type=lambda x: int(x, 0), default=0x3000)
    args = p.parse_args()
    m = build_disc(args.out, layout=args.layout, iplblk=args.iplblk, sta=args.sta, entry=args.entry)
    print(json.dumps(m, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
