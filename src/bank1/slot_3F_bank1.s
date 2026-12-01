; MA_MUL8U bank1 body (slot $3F) for multibank experimental PoC (Issue #1021).
; Dispatcher-entry precondition: S >= $0B at the Bank0 dispatcher entry.
; The dispatcher performs 4 stack saves + JSR (6 bytes) before this body runs,
; and this body requires S >= $05 at its own entry; hence S >= $0B overall.
; The normal single-bank DEV ROM keeps S >= $05. MPR6 is managed by the
; trampoline (MPR6=bank1 on entry here, restored after); MPR7 stays bank0.
; Y is preserved by this body, which the dispatcher relies on only for the
; caller-Y contract (MPR6 itself travels on the stack, not in Y).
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
