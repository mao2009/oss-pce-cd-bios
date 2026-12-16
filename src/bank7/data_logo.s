; Logo data unit for bank7 (Issue #1248). DEV ONLY / UNVERIFIED.
;
; Data side of the bank7 code+data unit (Issue #1266 contract). Linked together
; with src/bank7/code_logo_display.s by src/bank7.cfg; the experimental multibank
; map (spec/multibank_map.json) declares bank7 as role code_data with entry
; logo_display_main. Not linked into normal DEV boot and not enabled in normal
; operation.
;
; The merged #1247 conversion output is the only content: 3360 B (tiles 2816,
; BAT 512, palette 32). The segment starts at $D000 (bank7.cfg), leaving
; $C000-$CFFF for the display main entry. ABI UNVERIFIED; no reference BIOS code
; is used or copied.
.setcpu "huc6280"
.segment "LOGO_DATA"
.include "../branding/logo_data.inc"
.export logo_tiles, logo_bat, logo_palette
