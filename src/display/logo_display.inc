; Logo display unit for Issue #1248. The display main routine + data are linked
; as a bank7 code_data unit in the multibank-experimental profile only (no normal
; DEV boot call). The bank0 wrapper (src/display/logo_display_call.s, LOGO_CALL)
; remains UNLINKED. DEV ONLY / PROJECT_SPEC_ONLY / ABI UNVERIFIED.
;
; Data interface (provided by the #1247 converter as src/branding/logo_data.inc,
; merged in PR #1258). The display unit never includes the data file itself; the
; bank7 data unit (src/bank7/data_logo.s) is the single include site. Names:
;   logo_tile_count    88  (16x16 image, duplicate tiles removed)
;   logo_bat_columns   16
;   logo_bat_rows      16
;   logo_palette       16 RGB333 words (32 B)
;   logo_tiles         88 tiles x 32 B = 2816 B
;   logo_bat           256 words (512 B), compact row-major 16-column map
; The display consumes logo_tiles, logo_bat and logo_palette. Counts are
; compile-time constants here (LOGO_TILE_PAGES etc.) because the converter's
; count symbols may be constants or labels; the host model pins them against
; the measured #1247 output shape.
;
; Placement: LOGO_DATA_BANK = 7 is adopted for the linked bank7 code_data unit
; recorded in docs/1248-logo-display.md (project constant, not a hardware fact).
; BAT words are biased by LOGO_VDC_TILE_PATTERN during upload (see above).
; Bank7 is declared in spec/multibank_map.json (experimental only). Do not enable
; the bank0 call in normal operation before verification/Owner decision.

.ifndef LOGO_DISPLAY_INC
LOGO_DISPLAY_INC = 1

; Adopted logo data bank (MPR6 window $C000-$DFFF). See docs/1248-logo-display.md.
LOGO_DATA_BANK = 7

; HuC6270 register ports under MPR0 = $FF. The HuC6280 ST0/ST1/ST2
; instructions write these ports: ST0 selects a VDC register, ST1/ST2 write its
; data low/high byte. They are CPU instructions, not project macros.
LOGO_VDC_ADDR = $0000
LOGO_VDC_DATA_L = $0002
LOGO_VDC_DATA_H = $0003

; HuC6270 VRAM word addresses (VRAM is word-addressed through $0002/$0003).
; The background map is fixed at VRAM word 0 by the HuC6270; tile patterns are
; addressed by pattern index * 16 words, so keep them clear of the BAT area.
LOGO_VDC_BAT_VRAM_WORD = $0000
LOGO_VDC_TILE_VRAM_WORD = $1000
; Pattern index of the first uploaded tile (16 VRAM words per tile). The
; converter's BAT entries are bare tile indices, so every BAT word written
; by the display routine is biased by this index; without the bias the VDC
; fetches pattern data from the BAT area at VRAM word 0, not the upload.
LOGO_VDC_TILE_PATTERN = LOGO_VDC_TILE_VRAM_WORD / 16

; VCE color-table word address (palette block 0 used by the BAT entries).
LOGO_VCE_PALETTE_WORD = $0000

; Bank7 window layout (src/bank7.cfg): the display main entry is $C000 and the
; data-only segment starts at $D000. The data source is src/bank7/data_logo.s.
LOGO_MAIN_ENTRY = $C000
LOGO_DATA_BASE = $D000

; Measured #1247 data shape: 88 tiles x 32 B = 2816 B = 11 x 256 B pages.
LOGO_TILE_PAGES = 11
; The VDC has no 16-column background map: the minimum stride is 32 tiles.
LOGO_BAT_COLUMNS = 16
LOGO_BAT_ROWS = 16
LOGO_BAT_STRIDE_WORDS = 32
LOGO_BAT_PADDING_WORDS = LOGO_BAT_STRIDE_WORDS - LOGO_BAT_COLUMNS
LOGO_BAT_CLEAR_WORDS = LOGO_BAT_STRIDE_WORDS * (32 - LOGO_BAT_ROWS)

; VDC register values for the staged 256x224 display. These are project-defined
; staging values (HYPOTHESIS), not hardware-verified timing facts; #1249 must
; check them on the pinned core before any of this is called a working display.
LOGO_VDC_MWR = $00             ; 32x32 BAT, 16-wide sprites
LOGO_VDC_HSR_L = $02
LOGO_VDC_HSR_H = $02
LOGO_VDC_HDR_L = $1F
LOGO_VDC_HDR_H = $04
LOGO_VDC_VPR_L = $02
LOGO_VDC_VPR_H = $0F
LOGO_VDC_VDW_L = $DF
LOGO_VDC_VDW_H = $00
LOGO_VDC_VSW_L = $02
LOGO_VDC_VSW_H = $00
LOGO_VDC_CR_ON_L = $80        ; background display on, sprite off, IRQ off
LOGO_VDC_CR_ON_H = $00

; Zero-page scratch used by the copy loops. Saved and restored by the routine;
; NMI is assumed absent inside the window (same assumption as the VDC family).
LOGO_ZP_SOURCE = $F0
LOGO_ZP_DEST = $F2

; 1 = data bank is present (normal DEV staged image). G5 builds pass
; -D LOGO_DATA_PRESENT=0: the wrapper becomes a no-op and the main routine
; refuses before any MPR/VDC/VCE access, because G5 images are bank0 plus $FF
; padding in every other bank. The default stays 1, so an ordinary build is
; unchanged; the .ifndef is what makes the documented G5 override possible.
.ifndef LOGO_DATA_PRESENT
LOGO_DATA_PRESENT = 1
.endif

.endif
