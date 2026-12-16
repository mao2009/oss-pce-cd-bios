; Staged logo display unit for Issue #1248. UNLINKED: no bank cfg declares a
; LOGO_CALL or LOGO_MAIN segment, so an accidental link fails closed instead of
; placing this code in a bank. DEV ONLY / PROJECT_SPEC_ONLY / ABI UNVERIFIED.
;
; Data interface (provided by the #1247 converter as src/branding/logo_data.inc,
; unmerged PR #1258). This unit NEVER includes the data file; the names below are
; the interface contract only:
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
; Placement is NOT fixed. LOGO_DATA_BANK = 7 is the ranked candidate recorded in
; docs/1248-logo-display.md; it is a project constant, not a hardware fact and
; not an approved placement. Change it only with the #1020 placement review.

.ifndef LOGO_DISPLAY_INC
LOGO_DISPLAY_INC = 1

; Candidate data bank (MPR6 window $C000-$DFFF). See docs/1248-logo-display.md.
LOGO_DATA_BANK = 7

; HuC6270 VRAM word addresses (VRAM is word-addressed through $0002/$0003).
; The background map is fixed at VRAM word 0 by the HuC6270; tile patterns are
; addressed by pattern index * 16 words, so keep them clear of the BAT area.
LOGO_VDC_BAT_VRAM_WORD = $0000
LOGO_VDC_TILE_VRAM_WORD = $1000

; VCE color-table word address (palette block 0 used by the BAT entries).
LOGO_VCE_PALETTE_WORD = $0000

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

; 1 = data bank is present (normal DEV staged image). G5 builds set 0: the
; wrapper becomes a no-op and the main routine refuses before any MPR/VDC/VCE
; access, because G5 images are bank0 plus $FF padding in every other bank.
LOGO_DATA_PRESENT = 1

.endif
