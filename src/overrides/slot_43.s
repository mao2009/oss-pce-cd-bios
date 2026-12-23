; MA_DIV16U shared P-assembly/epilogue tail -- slot $43, bank0 (Issue #478;
; multibank Refs #1020, #81). DEV ROM only.
;
; The $43 MA_DIV16U main body now lives in bank6
; (src/bank6/slot_43_bank6.s, dispatcher src/trampoline/multibank_dispatcher_43.s).
; Only the tail below stays in bank0 so both banked bodies can reach it with a
; same-bank tail JMP (MPR7 keeps bank0 mapped): MA_DIV16U itself and MA_DIV16S
; (slot $42, bank4), which jumps here past its own `and #$41`. Entered with
; X/S/P unchanged from the caller body, so X still indexes the body's stack
; frame ($2105/$2106 quotient, $2107 P).
;
; Project-own routine, NOT the reference BIOS MA_DIV16U ABI (remains
; UNVERIFIED): ABI stays UNVERIFIED and this ROM stays DEV ONLY
; (release_eligible: false).
.setcpu "huc6280"
.segment "OVERRIDES"
.export div16u_finish
; Shared P-assembly/epilogue tail: MA_DIV16U (slot $43) falls through here and
; MA_DIV16S (slot $42) tail-calls here via JMP (same-bank tail call: no stack
; change, X/S/P identical on entry).
; Bytes from here through RTS are identical in slot $42 past its `and #$41`,
; so the single copy below serves both routines.
div16u_finish:
    ora $2107,x
    sta $2107,x
    lda $2105,x
    and #$80
    ora $2107,x
    sta $2107,x
    lda $2105,x
    ora $2106,x
    bne @nz
    lda $2107,x
    ora #$02
    sta $2107,x
@nz:
    pla                  ; discard remainder low, remainder high, count, flags
    pla
    pla
    pla
    pla                  ; quotient high
    tax
    pla                  ; quotient low
    plp
    rts
