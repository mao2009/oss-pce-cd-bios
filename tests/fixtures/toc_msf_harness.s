; Unit harness for msf_to_lba / bcd_to_bin / bcd_inc_track in src/cd_toc_select.s (Issue #145). Not a BIOS.
; Assembled with -D CD_TOC_UNIT_TEST so the source exports the routines and the
; mo/se/fr aliases. Each case records 4 bytes at $2206 + case*4:
;   [0] carry (bit 0 of P after the call)
;   [1..3] A/X/Y: for msf_to_lba, toc_lba low/middle/high (TOC_RES+4..6);
;          for bcd_to_bin, the binary result in A and X=Y=0;
;          for bcd_inc_track, the new track number in A and X=Y=0.
; The smoke marker "PCE!",$F8,$5A at $2200 is written only after all cases.
.setcpu "huc6280"
.import msf_to_lba, bcd_to_bin, bcd_inc_track
; zeropage aliases: importzp keeps these stores zero-page addressed (same address $17, shorter encoding)
.importzp toc_min, toc_sec, toc_frame
.import TOC_RES

res = $1A                    ; result pointer (msf_to_lba uses zero page $10-$19)
tmp_x = $1C
tmp_y = $1D
case = $1E
tmp_a = $1F
trk = $0C                    ; bcd_inc_track's track variable (src/cd_toc_select.s)

case_count = 19

.segment "RESET"
reset:
    sei
    cld
    csh
    lda #$ff
    tam #$01                 ; MPR0: I/O
    lda #$f8
    tam #$02                 ; MPR1: working RAM ($2000-$3fff)
    ldx #$ff
    txs
    lda #<($2206)
    sta res
    lda #>($2206)
    sta res+1
    stz case
@next:
    ldx case
    lda case_kind,x
    cmp #1
    beq @track
    cmp #2
    beq @bcd
    lda msf_min,x
    sta toc_min
    lda msf_sec,x
    sta toc_sec
    lda msf_frame,x
    sta toc_frame
    jsr msf_to_lba
    php
    lda TOC_RES+4
    ldx TOC_RES+5
    ldy TOC_RES+6
    bra @store
@track:
    lda track_in,x
    sta trk
    jsr bcd_inc_track
    php
    lda trk
    ldx #0
    ldy #0
    bra @store
@bcd:
    lda bcd_in,x
    jsr bcd_to_bin
    php
    ldx #0
    ldy #0
@store:
    stx tmp_x
    sty tmp_y
    sta tmp_a
    pla
    and #1
    ldy #0
    sta (res),y              ; [0] carry
    iny
    lda tmp_a
    sta (res),y              ; [1] A
    iny
    lda tmp_x
    sta (res),y              ; [2] X
    iny
    lda tmp_y
    sta (res),y              ; [3] Y
    lda res
    clc
    adc #4
    sta res
    lda res+1
    adc #0
    sta res+1
    inc case
    lda case
    cmp #case_count
    bne @next
    tii marker, $2200, 4
    tma #$02
    sta $2204
    lda #$5a
    sta $2205
checkpoint:
    bra checkpoint

; 0 = msf_to_lba, 1 = bcd_inc_track, 2 = bcd_to_bin.
; Cases 0-10 are MSF, 11-13 tracks, 14-18 BCD bytes. Every table has case_count entries.
case_kind:  .byte 0,0,0,0,0,0,0,0,0,0,0, 1,1,1, 2,2,2,2,2
msf_min:    .byte 0,0,1,1,2,99,0, 0,0,4,0, 0,0,0, 0,0,0,0,0
msf_sec:    .byte 2,59,0,2,0,59,0, 60,0,59,3, 0,0,0, 0,0,0,0,0
msf_frame:  .byte 0,74,0,0,0,74,0, 0,75,0,74, 0,0,0, 0,0,0,0,0
track_in:   .byte 0,0,0,0,0,0,0, 0,0,0,0, $09,$19,$99, 0,0,0,0,0
bcd_in:     .byte 0,0,0,0,0,0,0, 0,0,0,0, 0,0,0, $1A,$00,$59,$74,$99
marker:     .byte "PCE!"

.segment "VECTORS"
    .word checkpoint, checkpoint, checkpoint, checkpoint, reset
