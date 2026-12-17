# Logo conversion: PNG to PC Engine tile, palette and BAT data (Issue #1247)

Status: **data conversion unit only.** No display code, no boot-path change, no
ROM placement, no ABI, safety-gate or release-gate change. The logo is not yet
shown by the BIOS; that is Issue #1248 and its emulator verification is #1249.

Source asset: `assets/branding/logo-pce.png`, pinned by SHA-256 in
`provenance/allowlist.tsv` and described in `assets/branding/README.md`. The
image is never modified; only data derived from it is generated.

## 1. Converter

`tools/logo_convert.py` (Python standard library only: `struct` + `zlib`):

```sh
python3 tools/logo_convert.py --write   # regenerate src/branding/logo_data.inc
python3 tools/logo_convert.py --check   # fail if the committed include is stale
python3 -B -m unittest discover -s tests/host -p 'test_logo_convert.py' -v
```

It decodes indexed PNGs (bit depth 1/2/4/8, non-interlaced, no `tRNS`), rejects
anything it cannot represent exactly (bad CRC, unknown critical chunk, palette
over 16 entries, non-RGB333 colour channel, non-multiple-of-8 dimensions), then
emits unique tiles in first-occurrence order, the palette and a row-major BAT.
Duplicate-tile removal is a data-level optimization only.

## 2. Measured output

Measured on the pinned asset (`14f63455…`):

| Item | Value |
|---|---|
| Image | 128 x 128 = 16 x 16 tiles |
| Palette entries defined / used | 16 / 4 |
| Unique tiles | 88 |
| Tile bytes (88 x 32) | 2816 |
| BAT entries / bytes (256 x 2) | 512 |
| Palette bytes (16 x 2) | 32 |
| **Data total** | **3360** |

Display code is not part of this unit and is not included in the total.

Emitted as `src/branding/logo_data.inc` (ca65 include), exporting
`logo_tile_count`, `logo_bat_columns`, `logo_bat_rows`, `logo_palette`,
`logo_tiles` and `logo_bat`. It is not linked into any bank yet.

## 3. Data formats

These are the formats implemented by the pinned Geargrafx core (reference only;
no emulator code is copied into this repository):

- **VDC pattern (32 bytes per 8x8 4bpp tile).** For each row `r`, the VRAM word
  at `r` holds plane 0 in the low byte and plane 1 in the high byte; the word at
  `8 + r` holds plane 2/3. Pixel index = `p0 | p1<<1 | p2<<2 | p3<<3`.
- **BAT entry.** Bits 0-10 pattern index, bits 12-15 palette block. The logo
  uses palette block 0.
- **VCE colour word (9 bits used).** Bits 8-6 Green, 5-3 Red, 2-0 Blue. The four
  used colours become `$0001`, `$00D3`, `$01EE`, `$01FE`; the twelve unused
  entries are `$0000`.

### BAT stride

The VDC's smallest background map is **32 tiles wide** (the HuC6270 screen-size
field has no 16-column option), so a row of the BAT occupies 32 VRAM words even
when only 16 are displayed. `logo_data.inc` stores the compact 16-column image
map; a display routine must write row `r` to `VRAM_BAT + r*32`. Writing the 256
entries as one contiguous block would shear the image.

## 4. Capacity and placement (measured, not changed here)

Measured on `origin/main` (`bdd97dd4`) with the normal DEV multibank build:

- bank0: 213 bytes of headroom below the `$E800` probe overlay; the
  `OVERRIDES_HI` tail has 21 bytes before `VECTORS`.
- bank1/3/4/5 hold the mapped API bodies and have several KiB free each; bank2
  is not declared by `spec/multibank_map_dev.json` and is `$FF` padding
  (8192 bytes).

3360 bytes of logo data cannot fit in bank0's remaining 213 + 21 bytes. It must
be placed in a multibank bank under the existing bank contracts (Issue #1020
review), not squeezed into bank0 and not placed at or above `$E800`. Placement
and the display routine belong to Issue #1248; this unit makes no bank change.

## 5. Verification

| Check | Result |
|---|---|
| Host tests `test_logo_convert.py` (16 tests) | PASS |
| Committed include matches the converter (`--check`) | PASS |
| DEV multibank ROM build on `bdd97dd4` | PASS (no source change affects it) |
| Geargrafx logo display | **SKIP**: no display code exists in this unit |

Geargrafx findings would be emulator evidence only, never proof of physical
hardware behaviour, and the VCE palette is write-only on the pinned core, so
palette checks must stay static (source/data) even once display exists.

## 6. Remaining work

1. #1248: VDC/VCE/VRAM initialization, row-strided BAT upload, display, and a
   safe transition to the normal boot path, in a multibank bank. DEV-only.
2. #1249: Geargrafx verification of display, transition, VDC/VRAM snapshots and
   the existing ALLOW/DENY regressions (static palette check only).
