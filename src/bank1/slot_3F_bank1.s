; MA_MUL8U bank1 body (slot $3F) for multibank experimental PoC (Issue #1021).
; Multibank entry precondition: S >= $08 (dispatcher adds 3 bytes: php + jsr $C000)
; on top of this body's own S >= $05 requirement; S=$05..$07 wraps.
; Byte-identical algorithm to src/overrides/slot_3F.s; only segment changed.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_3F
api_slot_3F:
    php
    cld
    phy
    pha
    txa
    pha
    lda #0
    pha
    tsx
    lsr $2102,x
    ldy #8
@round:
    bcc @skip
    clc
    lda $2101,x
    adc $2103,x
    sta $2101,x
@skip:
    ror $2101,x
    ror $2102,x
    dey
    bne @round
    plx
    pla
    ply
    ply
    plp
    rts
