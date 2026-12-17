# Original BIOS branding asset

## Purpose

`logo-pce.png` is the original brand symbol for this project's BIOS. It is
intended to identify the original BIOS build without reusing any System Card
artwork, logo or trademark.

## Provenance

- Original symbol provided by the project Owner.
- AI-assisted image generation/conversion, adopted by the Owner as the project
  branding asset. The specific AI tool is intentionally not named in this
  public record.
- Source commit: `3217dc6ce178e2b531a01a8c806294f55927bc42` (Owner re-upload on
  `feature/original-branding`).
- No proprietary System Card firmware, game artwork or third-party logo was
  used as source material.
- Do not modify, shrink or regenerate the image without Owner approval.

This record states what is known. It does not claim that copyright is
registered, that no third-party rights exist, or that the symbol is a
registered trademark. Those remain unconfirmed.

## File and measured specifications

- Path: `assets/branding/logo-pce.png`
- Format: PNG, colour type 3 (indexed), bit depth 4, non-interlaced
- Resolution: 128 x 128 pixels
- File size: 1115 bytes
- SHA-256: `14f6345580c3603589a77c5c6259b36100404451c6a2b1e4191912824d2fa581`
- Git blob SHA: `f31f73fd8ae02a01154e3ca1052fa9f4a9166e9a`
- Palette table: 16 entries; 4 entries are used (indices 0-3)

| Index | RGB | PC Engine RGB333 |
|---|---|---|
| 0 | (0, 0, 36) | (0, 0, 1) |
| 1 | (73, 109, 109) | (2, 3, 3) |
| 2 | (182, 255, 219) | (5, 7, 6) |
| 3 | (255, 255, 219) | (7, 7, 6) |

All used palette channels match exact 3-bit values expanded to 8 bits, so the
palette is directly representable in the PC Engine RGB333 palette.

## Conversion estimate

The image is exactly 16 x 16 tiles of 8 x 8 pixels.

- Tiles: 256 total, 88 unique
- 4bpp tile data (88 unique tiles x 32 bytes): 2816 bytes
- BAT tilemap (256 entries x 2 bytes): 512 bytes
- Palette (16 entries x 2 bytes): 32 bytes
- Estimated data total: 3360 bytes (display code is measured separately)

Duplicate-tile removal is applied only at the data level. The image itself is
unchanged.

## License

The repository's MIT license applies to this asset. No additional trademark
usage restriction is recorded at this time. Any future change to the asset
license or trademark policy requires Owner approval.

## Approval

This asset uses the personal-development Owner approval path defined in
`docs/provenance.md` (implemented by PR #1252). The Owner approval comment must
name this PR's exact HEAD SHA and the asset SHA-256 above. It is not approved by
the multi-admin label bootstrap. The approval state is recorded on the PR
timeline, not in this file.

## BIOS integration policy

- DEV-build display first; no ABI, safety-gate or release-gate change.
- Measure ROM usage for data, palette, tilemap and display code.
- No strict logo-only capacity budget. Additional optimization is considered
  only after measured capacity pressure makes the logo an actual obstacle.
- Logo display is not a requirement for real-title boot.

## Maintenance

Keep this record in sync with the file. A replacement image needs a new
SHA-256, a new allowlist entry and Owner approval.
