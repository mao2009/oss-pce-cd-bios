; Logo data unit for bank7 (Issue #1248). UNLINKED / DEV ONLY.
;
; This is the exact data source that unmerged PR #1263 expects for a map entry
;   "7": {"role": "data_only", "window": "0xC000-0xDFFF", "mpr": 6,
;         "source": "src/bank7/data_logo.s"}
; linked with src/bank7.cfg. It carries data only: the display code lives in
; src/display/logo_display_main.s and is not linked here. No map declares bank7
; on this branch, so this file is not part of any ROM.
;
; The merged #1247 conversion output is the only content: 3360 B (tiles 2816,
; BAT 512, palette 32). The segment starts at $D000 (bank7.cfg), leaving
; $C000-$CFFF reserved for the display main entry. ABI UNVERIFIED; no reference
; BIOS code is used or copied.
.setcpu "huc6280"
.segment "LOGO_DATA"
.include "../branding/logo_data.inc"
.export logo_tiles, logo_bat, logo_palette
