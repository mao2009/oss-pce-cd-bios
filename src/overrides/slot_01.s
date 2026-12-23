; CD_RESET -- slot $01, candidate CPU-visible entry $E003. Project-defined DEV contract.
;
; This is an ORIGINAL HuC6280 routine written for this project. It is NOT the genuine
; System Card CD_RESET ABI: no reference BIOS callee has been executed, and the reference
; contract stays UNKNOWN / NOT_RUN in spec/api_contracts.json slot 1. The routine is a
; low-level SCSI bus reset only, grounded in the project's own measured bus-reset
; diagnostic src/cd_reset_probe.s (Geargrafx b49ae82a, synthetic CD) and in the
; caller-side sources recorded for slot 1 (HuCC: no arguments).
;
; Full contract: docs/01-cd-reset-contract.md.
;
;   in  : none (no A/X/Y input; X/Y are preserved)
;   out : A = 0  success: the reset pulse was issued and the bus reached FREE
;               ((status & $F8) == 0) within the bounded poll budget.
;         A = 1  bounded timeout: the bus did not reach FREE within the budget.
;         Z and N reflect A (ORA #$00 after PLP); C and V are the caller's.
;   kept: X, Y, MPR0, MPR1, SP (balanced), P (PLP restores the caller's I/D/T then
;         only Z/N are updated from A)
;   clobbered: A (the return value)
;   irq : I = 1 for the whole body (SEI); the caller's I is restored by PLP.
;         NMI cannot be masked; no NMI contract is claimed.
;   ram : none (no zero page, no work RAM, no result block)
;   hw  : $1804 bit 1 SCSI bus reset (assert, delay, release, delay);
;         $1800 polled with mask $F8 for bus FREE. $1804 readback is NOT checked.
;   stack: PHP + PHX + PHY + PHA = 4, plus the delay JSR = 2 -> 8 bytes below the
;         JSR return address. Caller S >= $0B so one 3-byte NMI frame still fits.
;   precondition: none beyond the caller stack bound. MPR0 is set to $FF (hardware
;         page) here and restored before return; MPR1 is never written.
;
; Bounded, never unbounded: the bus-free wait is a 16-bit X:Y poll counter
; (256 * 256 = 65536 polls); the delay is a fixed 32 * 256 loop. There is no
; branch to self and no wait on any other hardware condition.
;
; ABI UNKNOWN, reference JSR 0/81, DEV_CALLABLE 0, release_eligible: false.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_01
api_slot_01:
    php
    sei
    phx
    phy
    tma #$01             ; caller MPR0
    pha
    lda #$FF
    tam #$01             ; MPR0 = hardware page ($1800-$1804)
    lda #$02             ; assert SCSI bus reset
    sta $1804
    jsr @delay
    lda #$00             ; release
    sta $1804
    jsr @delay
    ldx #$00             ; bounded 16-bit poll counter (X low, Y high)
    ldy #$00
@poll:
    lda $1800
    and #$F8             ; BSY REQ MSG C/D I/O
    beq @free
    inx
    bne @poll
    iny
    bne @poll
    ldy #$01             ; timeout: A = 1 below
    bra @restore
@free:
    ldy #$00             ; success: A = 0 below
@restore:
    pla
    tam #$01             ; caller MPR0
    tya
    ply
    plx
    plp
    ora #$00             ; Z/N from A, C/V stay the caller's
    rts

; Fixed delay (~32 * 256 iterations), used after asserting and after releasing reset.
@delay:
    ldy #$20
@outer:
    ldx #$00
@inner:
    dex
    bne @inner
    dey
    bne @outer
    rts
