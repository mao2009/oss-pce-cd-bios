; EX_DMAMOD bank2 body (slot $34) for multibank experimental profile (Issue #62, Refs #1011).
; Dispatcher-entry precondition: S >= $0A at the Bank0 dispatcher entry.
; The dispatcher performs 4 stack saves + JSR (6 bytes) before this body runs,
; and this body requires S >= $04 at its own entry (4 pushes: PHP,PHY,PHA,PHA-MPR0);
; hence S >= $0A overall. A direct single-bank body entry would require caller SP >= $06
; before JSR (body entry S >= $04). MPR6 is managed by the trampoline (MPR6=target bank on entry here,
; restored after); MPR7 stays bank0.
; Y is preserved by this body, which the dispatcher relies on only for the
; caller-Y contract (MPR6 itself travels on the stack, not in Y).
; Byte-identical algorithm to 1011 src/overrides/slot_34.s; only segment changed.
; DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED. Genuine ABI remains UNKNOWN/HYPOTHESIS.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_34
api_slot_34:
    cmp #$02                  ; legal modes are $00/$01 only (bits 7-1 reserved)
    bcs dmamod_reject         ; A >= $02: reject with nothing touched
    php
    sei                       ; no IRQ while MPR0 points at the I/O page
    phy                       ; save caller Y (ok path clobber fix; restored by ply)
    pha                       ; caller A (mode byte; restored below)
    tma #$01                  ; A = caller MPR0
    pha                       ; save MPR0 (4 pushes max: flags, Y, A, MPR0)
    lda #$FF
    tam #$01                  ; MPR0 = $FF: VDC ports at $0000/$0002 (stack unaffected)
    lda #$0F
    sta a:$0000               ; ST0: select VDC register 15 (DCR); a: forces absolute form
    pla                       ; A = caller MPR0
    tay                       ; park MPR0 in Y (Y saved by PHY, X never touched)
    pla                       ; A = caller A (mode byte)
    sta $2243                 ; publish the mirror first (MPR1 work RAM)
    sta a:$0002               ; ST1: DCR low = mode (high byte never written)
    pha                       ; keep A (mode) while restoring MPR0
    tya
    tam #$01                  ; restore MPR0
    pla                       ; A = caller A
    ply                       ; Y = caller Y (must precede PLP: PLY sets N/Z)
    plp                       ; restores caller flags incl. C
    clc                       ; ok: C=0 (same result convention as EX_SETWRT)
    rts
dmamod_reject:
    sec                       ; rejected range: C=1 (CMP already set C; made explicit)
    rts
