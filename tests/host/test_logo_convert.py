"""Issue #1247: deterministic logo conversion (PNG -> VDC tiles/palette/BAT).

The source asset is the Owner-provided original branding image. Synthetic PNGs
are generated in memory here; no firmware, disc or game data is involved.
"""
from pathlib import Path
import hashlib
import struct
import sys
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import logo_convert as lc  # noqa: E402

ASSET = ROOT / "assets/branding/logo-pce.png"
INCLUDE = ROOT / "src/branding/logo_data.inc"
ASSET_SHA256 = "14f6345580c3603589a77c5c6259b36100404451c6a2b1e4191912824d2fa581"


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)


def make_png(width, height, indices, palette, depth=4, color_type=3, interlace=0,
             filters=None, trns=None):
    """Build a small indexed PNG. `indices` is row-major palette indices."""
    rows = []
    for y in range(height):
        row = indices[y * width:(y + 1) * width]
        packed = bytearray()
        per_byte = 8 // depth
        for start in range(0, len(row), per_byte):
            byte = 0
            for value in row[start:start + per_byte]:
                byte = (byte << depth) | value
            byte <<= depth * (per_byte - len(row[start:start + per_byte]))
            packed.append(byte)
        rows.append(bytes(packed))
    raw = bytearray()
    previous = bytes(len(rows[0])) if rows else b""
    for y, row in enumerate(rows):
        kind = filters[y] if filters else 0
        filtered = bytearray()
        for i, value in enumerate(row):
            left = row[i - 1] if i else 0
            up = previous[i] if previous else 0
            upper_left = previous[i - 1] if i and previous else 0
            if kind == 0:
                predict = 0
            elif kind == 1:
                predict = left
            elif kind == 2:
                predict = up
            elif kind == 3:
                predict = (left + up) >> 1
            elif kind == 4:
                predict = lc._paeth(left, up, upper_left)
            else:
                raise AssertionError(kind)
            filtered.append((value - predict) & 0xFF)
        raw.append(kind)
        raw.extend(filtered)
        previous = row
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, interlace)
    plte = b"".join(bytes(entry) for entry in palette)
    out = lc.PNG_SIGNATURE + chunk(b"IHDR", ihdr)
    if plte:
        out += chunk(b"PLTE", plte)
    if trns is not None:
        out += chunk(b"tRNS", trns)
    return out + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


def source_indices(record):
    """Rebuild the pixel indices from the converted unique tiles and BAT."""
    width = record["width"]
    pixels = [0] * (width * record["height"])
    columns = record["bat_columns"]
    for n, entry in enumerate(record["bat"]):
        tx, ty = (n % columns) * 8, (n // columns) * 8
        tile = lc.decode_tile(record["tiles"][entry & 0x0FFF])
        for y in range(8):
            for x in range(8):
                pixels[(ty + y) * width + tx + x] = tile[y * 8 + x]
    return pixels


class LogoConvertTests(unittest.TestCase):
    def test_source_asset_is_pinned(self):
        self.assertEqual(hashlib.sha256(ASSET.read_bytes()).hexdigest(), ASSET_SHA256)

    def test_conversion_counts(self):
        record = lc.convert(ASSET.read_bytes())
        stats = lc.summary(record)
        self.assertEqual((stats["width"], stats["height"]), (128, 128))
        self.assertEqual(stats["palette_entries_defined"], 16)
        self.assertEqual(stats["palette_entries_used"], 4)
        self.assertEqual(stats["unique_tiles"], 88)
        self.assertEqual(stats["tile_bytes"], 2816)
        self.assertEqual(stats["bat_entries"], 256)
        self.assertEqual(stats["bat_bytes"], 512)
        self.assertEqual(stats["palette_bytes"], 32)
        self.assertEqual(stats["total_bytes"], 3360)

    def test_committed_include_is_current(self):
        text, _ = lc.generate(ASSET.read_bytes())
        self.assertEqual(INCLUDE.read_text(encoding="utf-8"), text,
                         "src/branding/logo_data.inc is stale; run tools/logo_convert.py --write")

    def test_conversion_is_deterministic(self):
        first = lc.generate(ASSET.read_bytes())
        second = lc.generate(ASSET.read_bytes())
        self.assertEqual(first, second)

    def test_tile_layout_round_trips_every_unique_tile(self):
        record = lc.convert(ASSET.read_bytes())
        width, height, indices, _ = lc.decode_indexed_png(ASSET.read_bytes())
        seen = {}
        for ty in range(0, height, 8):
            for tx in range(0, width, 8):
                block = [indices[(ty + y) * width + tx + x] for y in range(8) for x in range(8)]
                encoded = lc.encode_tile(block)
                self.assertEqual(lc.decode_tile(encoded), block)
                seen[encoded] = True
        self.assertEqual(len(seen), 88)
        self.assertEqual(sorted(seen), sorted(record["tiles"]))

    def test_palette_words(self):
        record = lc.convert(ASSET.read_bytes())
        # (R,G,B) from the branding record: (0,0,36) (73,109,109) (182,255,219) (255,255,219)
        self.assertEqual(record["palette"][:4], [0x0001, 0x00D3, 0x01EE, 0x01FE])
        self.assertEqual(record["palette"][4:], [0] * 12)

    def test_bat_uses_unique_tile_indices_and_palette_zero(self):
        record = lc.convert(ASSET.read_bytes())
        self.assertEqual(len(record["bat"]), 256)
        for entry in record["bat"]:
            self.assertLess(entry & 0x0FFF, len(record["tiles"]))
            self.assertEqual(entry >> 12, 0)

    def test_rebuilt_pixels_match_the_source(self):
        record = lc.convert(ASSET.read_bytes())
        _, _, indices, _ = lc.decode_indexed_png(ASSET.read_bytes())
        self.assertEqual(source_indices(record), indices)

    def test_duplicate_tiles_are_removed(self):
        indices = [0] * 64 + [0] * 64  # 16x8: two identical blocks
        png = make_png(16, 8, indices, [(0, 0, 0)])
        record = lc.convert(png)
        self.assertEqual(len(record["tiles"]), 1)
        self.assertEqual(record["bat"], [0, 0])

    def test_all_indexed_bit_depths_decode(self):
        palette = [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255)]
        for depth in (1, 2, 4, 8):
            with self.subTest(depth=depth):
                limit = min(1 << depth, len(palette))
                indices = [((x + y) % limit) for y in range(8) for x in range(8)]
                png = make_png(8, 8, indices, palette, depth=depth)
                _, _, decoded, _ = lc.decode_indexed_png(png)
                self.assertEqual(decoded, indices)

    def test_png_filters_decode_to_the_same_pixels(self):
        indices = [((x * 3 + y * 5) % 4) for y in range(8) for x in range(8)]
        palette = [(0, 0, 0), (255, 0, 0), (0, 255, 0), (0, 0, 255)]
        for kind in (0, 1, 2, 3, 4):
            with self.subTest(filter=kind):
                png = make_png(8, 8, indices, palette, filters=[kind] * 8)
                _, _, decoded, _ = lc.decode_indexed_png(png)
                self.assertEqual(decoded, indices)

    def test_rejects_non_indexed_png(self):
        with self.assertRaisesRegex(lc.LogoError, "not indexed"):
            lc.decode_indexed_png(make_png(8, 8, [0] * 64, [], color_type=0))

    def test_rejects_interlaced_png(self):
        with self.assertRaisesRegex(lc.LogoError, "interlaced"):
            lc.decode_indexed_png(make_png(8, 8, [0] * 64, [(0, 0, 0)], interlace=1))

    def test_rejects_trns(self):
        with self.assertRaisesRegex(lc.LogoError, "tRNS"):
            lc.decode_indexed_png(make_png(8, 8, [0] * 64, [(0, 0, 0)], trns=b"\x00"))

    def test_rejects_non_rgb333_channel(self):
        with self.assertRaisesRegex(lc.LogoError, "3-bit"):
            lc.vce_color(100, 0, 0)

    def test_rejects_odd_dimensions(self):
        with self.assertRaisesRegex(lc.LogoError, "multiple of 8x8"):
            lc.decode_indexed_png(make_png(9, 8, [0] * 72, [(0, 0, 0)]))


if __name__ == "__main__":
    unittest.main()
