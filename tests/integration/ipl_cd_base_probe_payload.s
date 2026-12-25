; CR62-03: synthetic payload probing the DEV $02 CD_BASE contract on the
; pinned Geargrafx core. Not a genuine ABI test; synthetic media only.
; Defines (assembler -D): TOC_STATE, LBA_HI, LBA_MID, LBA_LO (bytes).
; Records at PRES ($2F80): +0 A, +1 P, +2 X, +3 Y, +4 SP, +5 MPR6,
; +6..+8 recbase HI/MID/LO ($2400..$2402), +9 $240B, +10 $240C,
; +11 MPR6 before call, +15 $AB return marker.
.setcpu "huc6280"
.segment "CODE"

PRES = $2F80
TOC_RES = $3F60

payload_entry:
    lda #$04            ; P byte: I=1, T=0 (contract precondition)
.ifdef T1
    lda #$44            ; P byte: I=1, T=1 (CR62-01 characterization only)
.endif
    pha
    plp
    ldx #$00            ; clear record buffer PRES..PRES+15
@clr:
    lda #$00
    sta PRES,x
    inx
    cpx #16
    bne @clr
    tma #$40            ; record pre-call MPR6
    sta PRES+11
    lda #$C0
    sta $2400
    lda #$C1
    sta $2401
    lda #$C2
    sta $2402
    lda #$00
    sta $240B
    sta $240C
    lda #TOC_STATE
    sta TOC_RES
    lda #LBA_LO
    sta TOC_RES+4
    lda #LBA_MID
    sta TOC_RES+5
    lda #LBA_HI
    sta TOC_RES+6
    ldx #$11
    ldy #$22
    php
    pla
    sta PRES+12         ; P at API entry (CR67-02 T-flag evidence)
    jsr $E006           ; DEV $02 CD_BASE wrapper
    sta PRES            ; A (flags untouched by STA)
    php
    pla
    sta PRES+1          ; P as returned (C=result, N/Z from A)
    stx PRES+2
    sty PRES+3
    tsx
    stx PRES+4
    tma #$40
    sta PRES+5          ; MPR6 after call
    lda $2400
    sta PRES+6
    lda $2401
    sta PRES+7
    lda $2402
    sta PRES+8
    lda $240B
    sta PRES+9
    lda $240C
    sta PRES+10
    lda #$AB
    sta PRES+15
payload_halt:
    bra payload_halt
