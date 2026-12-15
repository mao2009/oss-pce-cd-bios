; EX_DMAMOD (slot $34) shared DEV algorithm (Issue #62, Refs #1011).
;
; DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED.
; Genuine System Card ABI remains UNKNOWN/HYPOTHESIS; release_eligible: false.
;
; One algorithm source for every $34 body. The including file owns
; .setcpu/.segment/.export and this file contributes instructions only, so each
; instruction keeps its own ld65 line span (same reason far_call.inc is a plain
; include, not a .macro).
;
;   src/bank2/slot_34_bank2.s       multibank-experimental body (bank2/MPR6
;                                  switched by src/trampoline/multibank_dispatcher_34.s)
;   src/overrides/slot_34.s direct normal-DEV body (Option C; linked
;                                  after the #1233 capacity release)
;
; MPR6 is never touched here: the experimental dispatcher switches it before
; this body runs, and the direct path runs in bank0 (MPR7 fixed) with no switch.
;
; in : A = DMA-mode byte, legal $00/$01 only (bit 0; bits 7-1 reserved).
; ok : mirror $2243 := A; VDC ST0 selects register 15 (DCR), ST1 := A (low byte
;      only; ST2/high byte never written); C=0; A/X/Y/MPRs preserved and
;      caller I/D/T/N/V/Z restored from the entry PHP.
; ng : A >= $02 -> C=1, no VDC access, no $2243 write; one P save/restore
;      (PHP/PLP) so caller I/D/T/N/V/Z are restored too.
; MPR1 must map work RAM ($F8) at call time; this file never remaps MPR1.
; MPR0 is windowed to $FF under SEI and restored before RTS.
;
; Stack: at most 4 transient pushes (PHP/PHY/PHA/PHA-MPR0), balanced before
; RTS; the reject exit pushes only PHP and pops it with PLP. Body entry S >= $04.
; A direct caller (no dispatcher) therefore needs caller SP >= $06 before JSR. The multibank-experimental public entry goes
; through the dispatcher (net 6) and keeps its own caller floor $0C.
;
; No reference firmware was read, disassembled, executed, or copied.
api_slot_34:
    php                       ; save caller P first: the range CMP below sets N/Z
    cmp #$02                  ; legal modes are $00/$01 only (bits 7-1 reserved)
    bcs dmamod_reject         ; A >= $02: reject with nothing touched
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
    plp                       ; restores caller N/Z/V/I/D/T (C is the result)
    clc                       ; ok: C=0 (same result convention as EX_SETWRT)
    rts
dmamod_reject:
    plp                       ; discard the range CMP's N/Z: restore caller P
    sec                       ; rejected range: C=1 (CMP already set C; made explicit)
    rts
