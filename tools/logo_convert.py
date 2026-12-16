#!/usr/bin/env python3
"""Deterministic converter for the original branding logo (Issue #1247).

Decodes the Owner-provided indexed PNG into PC Engine display data:

* 4bpp VDC tiles (32 bytes each, HuC6270 pattern layout),
* a 16-entry RGB333 palette in VCE color-table word order,
* a row-major BAT tilemap with duplicate tiles removed.

The image is never modified. Only the data derived from it is generated. The
converter uses the Python standard library only (struct + zlib), so it runs in
the ordinary host test environment without an imaging dependency.

Formats are the ones the pinned Geargrafx core implements (reference only; no
emulator code is copied):

* HuC6270 pattern word layout: for each tile row the first VRAM word holds
  plane 0 in the low byte and plane 1 in the high byte; the word 8 words later
  holds plane 2/3. A pixel index is p0 | p1<<1 | p2<<2 | p3<<3.
* BAT entry: bits 0-10 pattern index, bits 12-15 palette block.
* HuC6260 color word (9 bits): bits 8-6 Green, 5-3 Red, 2-0 Blue.

Output is a ca65 include file. `--check` verifies the committed include is
exactly what the current source asset and this converter produce.
"""
import argparse
import hashlib
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_PNG = ROOT / "assets/branding/logo-pce.png"
OUTPUT_INC = ROOT / "src/branding/logo_data.inc"

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
TILE_WORDS = 16          # 32 bytes per 8x8 4bpp tile
BAT_PALETTE_BLOCK = 0    # the logo uses one 16-color block
MAX_PALETTE_ENTRIES = 16


class LogoError(ValueError):
    """The source image cannot be converted without guessing."""


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def _unfilter(raw, height, row_bytes, bpp):
    rows = []
    previous = bytearray(row_bytes)
    offset = 0
    for _ in range(height):
        if offset + 1 + row_bytes > len(raw):
            raise LogoError("truncated PNG scanline data")
        kind = raw[offset]
        current = bytearray(raw[offset + 1:offset + 1 + row_bytes])
        offset += 1 + row_bytes
        for i in range(row_bytes):
            left = current[i - bpp] if i >= bpp else 0
            up = previous[i]
            upper_left = previous[i - bpp] if i >= bpp else 0
            if kind == 0:
                pass
            elif kind == 1:
                current[i] = (current[i] + left) & 0xFF
            elif kind == 2:
                current[i] = (current[i] + up) & 0xFF
            elif kind == 3:
                current[i] = (current[i] + ((left + up) >> 1)) & 0xFF
            elif kind == 4:
                current[i] = (current[i] + _paeth(left, up, upper_left)) & 0xFF
            else:
                raise LogoError(f"invalid PNG filter type {kind}")
        rows.append(bytes(current))
        previous = current
    if offset != len(raw):
        raise LogoError("extra bytes after the last PNG scanline")
    return rows


def decode_indexed_png(data):
    """Return (width, height, indices, palette) for an indexed, non-interlaced PNG.

    `indices` is a row-major list of palette indices; `palette` is a list of
    (r, g, b) 8-bit tuples. Anything the converter cannot represent exactly is
    rejected instead of approximated.
    """
    if not data.startswith(PNG_SIGNATURE):
        raise LogoError("not a PNG file (bad signature)")
    offset = len(PNG_SIGNATURE)
    header = None
    palette = None
    idat = []
    saw_end = False
    while offset < len(data):
        if offset + 8 > len(data):
            raise LogoError("truncated PNG chunk header")
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        offset += 8
        if offset + length + 4 > len(data):
            raise LogoError(f"truncated PNG chunk {kind!r}")
        body = data[offset:offset + length]
        offset += length
        crc = struct.unpack(">I", data[offset:offset + 4])[0]
        offset += 4
        if zlib.crc32(kind + body) & 0xFFFFFFFF != crc:
            raise LogoError(f"PNG chunk {kind!r} has a bad CRC")
        if kind == b"IHDR":
            if header is not None:
                raise LogoError("duplicate PNG IHDR")
            if length != 13:
                raise LogoError("PNG IHDR has the wrong length")
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            if palette is not None:
                raise LogoError("duplicate PNG PLTE")
            if length % 3 or not length:
                raise LogoError("PNG PLTE length is not a multiple of 3")
            palette = [tuple(body[i:i + 3]) for i in range(0, length, 3)]
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            saw_end = True
            break
        elif kind == b"tRNS":
            raise LogoError("indexed PNG with tRNS alpha is not supported")
        elif kind[0] & 0x20 == 0:
            raise LogoError(f"unknown critical PNG chunk {kind!r}")
    if header is None:
        raise LogoError("PNG has no IHDR")
    if not saw_end:
        raise LogoError("PNG has no IEND")
    if not idat:
        raise LogoError("PNG has no IDAT")
    width, height, depth, color_type, compression, filtering, interlace = header
    if color_type != 3:
        raise LogoError(f"PNG colour type {color_type} is not indexed (3)")
    if depth not in (1, 2, 4, 8):
        raise LogoError(f"indexed PNG bit depth {depth} is unsupported")
    if compression != 0 or filtering != 0:
        raise LogoError("unsupported PNG compression or filter method")
    if interlace != 0:
        raise LogoError("interlaced PNG is not supported")
    if not width or not height or width % 8 or height % 8:
        raise LogoError(f"image {width}x{height} is not a non-zero multiple of 8x8")
    if palette is None:
        raise LogoError("indexed PNG has no PLTE")
    if len(palette) > MAX_PALETTE_ENTRIES:
        raise LogoError(f"palette has {len(palette)} entries; 4bpp allows at most 16")
    row_bytes = (width * depth + 7) // 8
    expected = height * (1 + row_bytes)
    decompressor = zlib.decompressobj()
    raw = decompressor.decompress(b"".join(idat), expected + 1)
    if len(raw) != expected or decompressor.unconsumed_tail:
        raise LogoError("PNG image data does not have the expected size")
    if decompressor.unused_data:
        raise LogoError("extra data after the PNG zlib stream")
    bpp = max(1, depth // 8)
    rows = _unfilter(raw, height, row_bytes, bpp)
    mask = (1 << depth) - 1
    indices = []
    for row in rows:
        values = []
        for byte in row:
            for shift in range(8 - depth, -1, -depth):
                values.append((byte >> shift) & mask)
        indices.extend(values[:width])
    if max(indices) >= len(palette):
        raise LogoError("pixel index is outside the PNG palette")
    return width, height, indices, palette


def rgb333(component):
    """Map an 8-bit channel to its 3-bit value, accepting both common expansions.

    The pinned core expands 3-bit values with truncating `k * 255 / 7`; the
    branding record used rounding. Both differ by at most one for the same
    3-bit value, so a value one away from either expansion is still unambiguous.
    """
    value = (component * 7 + 127) // 255
    for candidate in (value - 1, value, value + 1):
        if 0 <= candidate <= 7:
            truncated = candidate * 255 // 7
            rounded = (candidate * 255 + 3) // 7
            if component in (truncated, rounded):
                return candidate
    raise LogoError(f"colour channel {component} is not an exact 3-bit expansion")


def vce_color(red, green, blue):
    """HuC6260 color word: bits 8-6 Green, 5-3 Red, 2-0 Blue."""
    return (rgb333(green) << 6) | (rgb333(red) << 3) | rgb333(blue)


def encode_tile(pixels):
    """Encode one 8x8 index block as a 32-byte HuC6270 4bpp pattern."""
    out = bytearray(TILE_WORDS * 2)
    for y in range(8):
        for x in range(8):
            index = pixels[y * 8 + x]
            for plane in range(4):
                if (index >> plane) & 1:
                    bit = 7 - x
                    if plane < 2:
                        out[y * 2 + plane] |= 1 << bit
                    else:
                        out[16 + y * 2 + (plane - 2)] |= 1 << bit
    return bytes(out)


def decode_tile(tile):
    """Inverse of encode_tile, used by tests to prove the layout round-trips."""
    return [((tile[y * 2] >> (7 - x)) & 1) |
             (((tile[y * 2 + 1] >> (7 - x)) & 1) << 1) |
             (((tile[16 + y * 2] >> (7 - x)) & 1) << 2) |
             (((tile[16 + y * 2 + 1] >> (7 - x)) & 1) << 3)
             for y in range(8) for x in range(8)]


def convert(png_bytes):
    """Convert PNG bytes into a deterministic data record."""
    width, height, indices, palette = decode_indexed_png(png_bytes)
    tiles = []
    tile_index = {}
    bat = []
    for ty in range(0, height, 8):
        for tx in range(0, width, 8):
            block = [indices[(ty + y) * width + tx + x] for y in range(8) for x in range(8)]
            encoded = encode_tile(block)
            index = tile_index.get(encoded)
            if index is None:
                index = len(tiles)
                tile_index[encoded] = index
                tiles.append(encoded)
            bat.append(index | (BAT_PALETTE_BLOCK << 12))
    colors = [vce_color(*entry) for entry in palette]
    colors.extend([0] * (MAX_PALETTE_ENTRIES - len(colors)))
    return {
        "source_sha256": hashlib.sha256(png_bytes).hexdigest(),
        "width": width,
        "height": height,
        "palette_entries_defined": len(palette),
        "palette_entries_used": len(set(indices)),
        "palette": colors,
        "tiles": tiles,
        "bat": bat,
        "bat_columns": width // 8,
        "bat_rows": height // 8,
    }


def summary(record):
    tile_bytes = len(record["tiles"]) * TILE_WORDS * 2
    bat_bytes = len(record["bat"]) * 2
    palette_bytes = len(record["palette"]) * 2
    return {
        "source_sha256": record["source_sha256"],
        "width": record["width"],
        "height": record["height"],
        "palette_entries_defined": record["palette_entries_defined"],
        "palette_entries_used": record["palette_entries_used"],
        "unique_tiles": len(record["tiles"]),
        "tile_bytes": tile_bytes,
        "bat_entries": len(record["bat"]),
        "bat_bytes": bat_bytes,
        "palette_bytes": palette_bytes,
        "total_bytes": tile_bytes + bat_bytes + palette_bytes,
    }


def _format_rows(values, directive, per_line):
    lines = []
    for start in range(0, len(values), per_line):
        chunk = values[start:start + per_line]
        lines.append(f"    {directive} " + ", ".join(chunk))
    return "\n".join(lines)


def render_inc(record):
    """Render the ca65 include. The output depends only on `record`."""
    stats = summary(record)
    header = [
        "; Generated by tools/logo_convert.py from assets/branding/logo-pce.png.",
        f"; Source SHA-256: {stats['source_sha256']}",
        f"; Image: {stats['width']}x{stats['height']}; unique tiles: {stats['unique_tiles']}; "
        f"palette entries defined/used: {stats['palette_entries_defined']}/"
        f"{stats['palette_entries_used']}.",
        f"; Bytes: tiles {stats['tile_bytes']}, BAT {stats['bat_bytes']}, "
        f"palette {stats['palette_bytes']}, total {stats['total_bytes']}.",
        "; VDC pattern layout: row word = plane 0/1, +8 words = plane 2/3.",
        "; BAT entries are row-major image columns; the VDC BAT row stride is at",
        "; least 32 tiles, so a display routine must place row r at VRAM + r*32.",
        "; VCE color words: bits 8-6 Green, 5-3 Red, 2-0 Blue. Do not edit by hand.",
        "; UNLINKED data unit: do not .include it from a bank before the #1248",
        "; placement decision (tools/build_rom.py fingerprints src/**/*.inc).",
        "",
        "logo_tile_count = %d" % len(record["tiles"]),
        "logo_bat_columns = %d" % record["bat_columns"],
        "logo_bat_rows = %d" % record["bat_rows"],
        "",
        "logo_palette:",
    ]
    body = [
        _format_rows([f"${word:04X}" for word in record["palette"]], ".word", 8),
        "",
        "logo_tiles:",
        _format_rows([f"${byte:02X}" for tile in record["tiles"] for byte in tile], ".byte", 16),
        "",
        "logo_bat:",
        _format_rows([f"${entry:04X}" for entry in record["bat"]], ".word", 8),
        "",
    ]
    return "\n".join(header + body)


def generate(png_bytes):
    record = convert(png_bytes)
    return render_inc(record), summary(record)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--png", type=Path, default=SOURCE_PNG)
    parser.add_argument("--out", type=Path, default=OUTPUT_INC)
    parser.add_argument("--check", action="store_true",
                        help="verify --out is exactly the current conversion (no write)")
    parser.add_argument("--write", action="store_true", help="write --out")
    args = parser.parse_args(argv)
    if args.check and args.write:
        parser.error("--check and --write are mutually exclusive")
    try:
        text, stats = generate(args.png.read_bytes())
    except OSError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    except LogoError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    for key, value in stats.items():
        print(f"{key}: {value}")
    if args.check:
        try:
            current = args.out.read_text(encoding="utf-8")
        except OSError as error:
            print(f"ERROR: {error}", file=sys.stderr)
            return 2
        if current != text:
            print(f"FAIL: {args.out} is out of date; run tools/logo_convert.py --write",
                  file=sys.stderr)
            return 1
        print(f"PASS: {args.out} is up to date")
    elif args.write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
