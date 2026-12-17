; Logo display uploader (Issue #1248), code+data bank7 side. DEV ONLY.
;
; This routine runs in bank7, which also holds the logo data (code+data bank,
; Issue #1266). It is entered through src/display/logo_display_call.s, which
; saves MPR6, switches it to bank7 and restores it afterwards. This routine
; therefore NEVER switches MPR6; it may only run with MPR6 already selecting the
; logo bank. Both code and data share the same bank, so no MPR switch is needed
; between them.
;
; Entry contract:
;   MPR6 = logo data bank, MPR1 = $F8 (work RAM / stack page), IRQs may be on.
;   Caller SP before JSR to the wrapper must be >= $0E (wrapper 3 pushes + JSR,
;   then this routine's 4 register pushes, 2 zero-page saves and MPR0 save).
; Out: A, X, Y, P, SP, MPR0, MPR6 and the saved zero-page scratch restored.
;   VDC: 32x32 BAT at VRAM word 0 with the compact 16-column logo rows written
;   at stride 32, tile patterns at VRAM word $1000, palette block 0 loaded from
;   logo_palette, background display enabled (sprites and VDC IRQs off).
;   VCE: 16 color words at $0000.
; Refusal: when LOGO_DATA_PRESENT = 0 (G5 profile), the routine is a plain RTS:
;   no MPR switch, no VDC/VCE access, no state change.
;
; ABI remains UNVERIFIED; this is not a System Card routine. No reference BIOS
; code is used or copied.
.setcpu "huc6280"
.include "../display/logo_display.inc"

.segment "LOGO_MAIN"
.export logo_display_main

logo_display_main:
.if LOGO_DATA_PRESENT
    ; Kept inside the guard: the G5 refusal build must not import the data
    ; symbols, since G5 images have no logo data bank to satisfy them.
    .import logo_tiles, logo_bat, logo_palette
    php
    cld
    pha
    phx
    phy
    lda LOGO_ZP_SOURCE
    pha
    lda LOGO_ZP_SOURCE+1
    pha
    sei
    tma #$01
    pha
    lda #$FF
    tam #$01                  ; MPR0 = hardware I/O page: VDC $0000/$0002, VCE $0400

    ; --- VDC setup: display off, 32x32 BAT, no scroll, staged 256x224 timing ---
    st0 #$05                  ; CR
    st1 #$00
    st2 #$00
    st0 #$09                  ; MWR
    st1 #LOGO_VDC_MWR
    st2 #$00
    st0 #$07                  ; BXR
    st1 #$00
    st2 #$00
    st0 #$08                  ; BYR
    st1 #$00
    st2 #$00
    st0 #$0A                  ; HSR
    st1 #LOGO_VDC_HSR_L
    st2 #LOGO_VDC_HSR_H
    st0 #$0B                  ; HDR
    st1 #LOGO_VDC_HDR_L
    st2 #LOGO_VDC_HDR_H
    st0 #$0C                  ; VPR
    st1 #LOGO_VDC_VPR_L
    st2 #LOGO_VDC_VPR_H
    st0 #$0D                  ; VDW
    st1 #LOGO_VDC_VDW_L
    st2 #LOGO_VDC_VDW_H
    st0 #$0E                  ; VSW
    st1 #LOGO_VDC_VSW_L
    st2 #LOGO_VDC_VSW_H

    ; --- tile patterns: 88 tiles x 32 B = 11 pages of 256 B ---
    st0 #$00                  ; MAWR
    st1 #<LOGO_VDC_TILE_VRAM_WORD
    st2 #>LOGO_VDC_TILE_VRAM_WORD
    st0 #$02                  ; VWR: $0002/$0003 now write VRAM and increment MAWR
    lda #<logo_tiles
    sta LOGO_ZP_SOURCE
    lda #>logo_tiles
    sta LOGO_ZP_SOURCE+1
    ldx #LOGO_TILE_PAGES
    ldy #0
@tile_page:
@tile_byte:
    lda (LOGO_ZP_SOURCE),y
    sta a:$0002               ; VDC data low
    iny
    lda (LOGO_ZP_SOURCE),y
    sta a:$0003               ; VDC data high: VRAM word written, MAWR++
    iny
    bne @tile_byte
    inc LOGO_ZP_SOURCE+1
    dex
    bne @tile_page

    ; --- BAT: fixed at VRAM word 0; 32-word stride, 16-word logo row + padding.
    ; Converter BAT entries are bare tile indices; bias each by the tile
    ; upload pattern index ($100) so the VDC fetches patterns at $1000.
    ; Padding/clear words use that same index for tile 0 (the blank tile). ---
    st0 #$00
    st1 #$00
    st2 #$00
    st0 #$02                  ; VWR for the BAT writes
    lda #<logo_bat
    sta LOGO_ZP_SOURCE
    lda #>logo_bat
    sta LOGO_ZP_SOURCE+1
    ldx #LOGO_BAT_ROWS
@bat_row:
    ldy #0
@bat_copy:
    lda (LOGO_ZP_SOURCE),y
    sta a:$0002
    iny
    lda (LOGO_ZP_SOURCE),y
    clc
    adc #>LOGO_VDC_TILE_PATTERN
    sta a:$0003
    iny
    cpy #LOGO_BAT_COLUMNS*2
    bne @bat_copy
    lda LOGO_ZP_SOURCE
    clc
    adc #LOGO_BAT_COLUMNS*2
    sta LOGO_ZP_SOURCE
    bcc @bat_no_carry
    inc LOGO_ZP_SOURCE+1
@bat_no_carry:
    ldy #LOGO_BAT_PADDING_WORDS
@bat_pad:
    lda #<LOGO_VDC_TILE_PATTERN
    sta a:$0002
    lda #>LOGO_VDC_TILE_PATTERN
    sta a:$0003
    dey
    bne @bat_pad
    dex
    bne @bat_row

    ; Rows below the 128x128 logo: 512 words naming the blank tile 0 (biased
    ; to pattern $100) keep the rest of the 32x32 BAT blank.
    ldx #LOGO_BAT_CLEAR_WORDS / 128
    ldy #0
@bat_clear:
    lda #<LOGO_VDC_TILE_PATTERN
    sta a:$0002
    lda #>LOGO_VDC_TILE_PATTERN
    sta a:$0003
    iny
    iny
    bne @bat_clear
    dex
    bne @bat_clear

    ; --- VCE palette: 16 words, auto-increment on the data-high write ---
    stz $0402                 ; color table address low
    stz $0403                 ; color table address high
    ldx #16
    ldy #0
@palette:
    lda logo_palette,y
    sta $0404                 ; data low
    iny
    lda logo_palette,y
    sta $0405                 ; data high: entry written, address++
    iny
    dex
    bne @palette

    ; --- enable background display (sprites and IRQs stay off) ---
    st0 #$05
    st1 #LOGO_VDC_CR_ON_L
    st2 #LOGO_VDC_CR_ON_H

    pla
    tam #$01                  ; restore caller MPR0
    pla
    sta LOGO_ZP_SOURCE+1
    pla
    sta LOGO_ZP_SOURCE
    ply
    plx
    pla
    plp                       ; restores caller I (SEI was window-local)
.endif
    rts
