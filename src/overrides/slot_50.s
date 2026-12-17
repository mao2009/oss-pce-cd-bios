; MA_DIV8U / MA_CBASIS method at slot $50, candidate entry $E0F0. DEV ROM only (Issue #90).
;
; Project-own routine, NOT the reference System Card ABI (genuine ABI remains UNKNOWN).
; The DEV contract is the WRAM method (Owner ruling, Lane C): AL/BL are inputs and
; CL/DL are outputs in BIOS work RAM. The CPU A/X fixture in
; tests/fixtures/div8u/slot_50.s is a separate project fixture, not this contract.
; Full contract: docs/90-ma-div8u-wram-dev-contract.md.
;
;   in : AL = $20F8 dividend (unsigned 8-bit)
;        BL = $20FA divisor  (unsigned 8-bit; BH at $20FB is not read)
;   out: BL > 0: CL = $20FC = AL / BL, DL = $20FE = AL % BL
;                (invariant AL = DL + CL*BL, with 0 <= DL < BL)
;        BL = 0: fail-closed encoding CL = $FF, DL = AL (no division is performed;
;                this is not a canonical quotient/remainder)
;        CL >= BL is a valid output when BL > 0 (e.g. AL=$FF, BL=1 -> CL=$FF);
;        incoming CL/DL values are ignored and overwritten.
;   kept: Y and P. PHP/PLP bracket the body and PHY/PLY save Y, so every caller
;        flag (C, Z, I, D, V, N, T) is restored exactly. D is forced binary inside.
;   clobbered: A and X (internal working registers only; they are not the API).
;   uses: WRAM $20F8 (read), $20FA (read), $20FC and $20FE (write). No other RAM,
;        no zero page, no I/O, no MPR access, I is never changed.
;   precondition: MPR1 maps the WRAM bank ($F8) over $2000-$3FFF. The routine
;        performs no TAM/TMA, so it neither changes nor saves/restores MPR1.
;        MPR1=$FF (I/O) or any other mapping is DENY / out of contract.
;   precondition: caller T = 0. T = 1 is out of contract (as for slots $42/$43).
;   stack: JSR return (2) + PHP + PHY (2). Balanced before RTS. The floor also
;        reserves one 3-byte IRQ/NMI frame: caller S >= $07, entry S >= $05.
;        Deeper handler use is the handler's own stack contract.
;   IRQ/NMI: not masked (I preserved); the routine is NOT reentrant because it owns
;        the shared WRAM fields $20F8-$20FF. An interrupt handler that calls it or
;        writes those fields corrupts the operation.
;
; Algorithm: original 8-bit restoring division, 8 rounds. CL starts as AL and DL as 0;
; each round shifts (DL:CL) left and subtracts BL when DL >= BL. The quotient is built
; in CL from bit 0 upward. The carry-out branch after the DL shift is unreachable for
; 8-bit operands (same argument as docs/90-ma-div8u-contract.md); it is kept so a set
; carry would still take the subtract path instead of comparing a truncated value.
; ABI UNKNOWN, reference JSR 0/81, DEV_CALLABLE 0, release_eligible: false.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_50
api_slot_50:
    php
    cld                  ; binary SBC regardless of the caller's D
    phy                  ; Y is the round counter below
    lda $20F8            ; AL
    sta $20FC            ; CL = AL (quotient register, shifted left)
    stz $20FE            ; DL = 0 (remainder)
    lda $20FA            ; BL
    beq @div0
    ldy #8
@loop:
    asl $20FC            ; CL <<= 1, next dividend bit into C
    rol $20FE            ; DL = DL << 1 | C
    bcs @sub             ; unreachable for 8-bit operands; kept for a 9th bit
    lda $20FE
    cmp $20FA
    bcc @no_sub
@sub:
    sec
    lda $20FE
    sbc $20FA
    sta $20FE
    lda $20FC
    ora #$01
    sta $20FC
@no_sub:
    dey
    bne @loop
@done:
    ldx $20FE
    lda $20FC
    ply                  ; caller's Y
    plp                  ; caller's P (exact, including I/D/T)
    rts
@div0:                   ; fail-closed project encoding, not a canonical divmod
    lda #$FF
    sta $20FC
    lda $20F8
    sta $20FE
    bra @done
