; AD_RESET -- slot $10, candidate entry $E030. DEV ROM only (Issue #25).
;
; Project-own routine, NOT the reference System Card AD_RESET ABI (remains
; UNVERIFIED / UNKNOWN). The genuine inputs, outputs, flags, work-RAM effects,
; IRQ contract, error codes and generation differences are UNKNOWN in
; spec/api_contracts.json slot 16 and docs/api-inventory.md; this body claims
; none of them. It is grounded only in this project's own measured ADPCM
; device behaviour (src/ad_reset_idle.s, Issue #295) on the pinned core.
;
; DEV contract (project-own, ADPCM reset-to-idle):
;   in : nothing read. A, X and Y are not inputs; X and Y are preserved.
;   out: A = $00 and C = 0 when the ADPCM controller reports idle after the
;        reset within a bounded poll (status $180C & $8D == 0).
;        A = status & $8D and C = 1 when it is still playing/busy/END-IRQ
;        after the bounded poll. A failure is never reported as success.
;        N/Z reflect A; V/D/I come from the caller's saved P; T is outside the
;        contract (T=0 required; B is not a stored flag: PHP pushes B=1 and
;        PLP drops it).
;   kept: X, Y, SP (balanced), MPR0-7. The caller's P is restored except that
;        C carries the result above and N/Z reflect A.
;   hw  : $180D CONTROL write $80 (bit 7 reset, bit 5 play clear);
;        $180C STATUS read with mask $8D (play $08 | read-busy $80 |
;        write-busy $04 | END IRQ $01), at most 256 reads.
;        No VDC, CD, PSG, joypad or BURAM access.
;   ram : none (no zero page, no work RAM, no result block).
;   window: for each bounded read MPR0 is set to $FF (hardware page), the
;        status is read, and MPR0 is restored before any branch. The
;        set/read/restore run is straight-line with no label, branch, call or
;        return inside it, as the C3 static MPR contract requires; the poll
;        branch sits after the restore. SEI masks IRQs for each window and
;        the caller's I is restored by PLP. MPR1 is never written. NMI is
;        assumed absent; the stack bound below reserves one NMI frame.
;   stack: PHP + PHX + PHY = 3 transient bytes plus one balanced PHA inside
;        each window (4 at the deepest point) below the JSR return address.
;        Caller SP (before JSR) must be >= $09 so one 3-byte NMI frame still
;        fits. The body is bounded: a 256-iteration counter, never an
;        unbounded wait.
;   precondition: T=0 at entry. The immediate-form accumulator instructions
;        (the ORA after PLP, and the earlier LDA/AND) are only well-defined
;        with T=0; with T=1 the HuC6280 memory-to-memory mode can redirect
;        them to a zero-page address. T=1 is OUT OF CONTRACT (as for slots
;        $42/$43).
;
; The host model tests/host/test_ad_reset_slot10_dev.py checks the contract
; and the linked structure only, not these bytes on hardware.
;
; ABI UNKNOWN, reference JSR 0/81, DEV_CALLABLE 0, release_eligible: false.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_10

AD_STATUS  = $180C
AD_CONTROL = $180D
AD_IDLE_MASK = $8D
AD_RESET_VALUE = $80

api_slot_10:
    php
    phx
    phy
    ldx #$00                 ; bounded 256-poll counter
    sei                      ; mask IRQs for the reset write window
    tma #$01
    pha
    lda #$FF
    tam #$01                 ; MPR0 = hardware page
    lda #AD_RESET_VALUE      ; reset, play bit clear
    sta AD_CONTROL
    pla
    tam #$01                 ; restore caller MPR0
@poll:
    sei                      ; mask IRQs for this window; PLP restores I
    tma #$01                 ; A = current MPR0
    pha                      ; save it (balanced inside the window)
    lda #$FF
    tam #$01                 ; MPR0 = hardware page ($1800-$180D)
    lda AD_STATUS
    tay                      ; keep the status across the MPR0 restore
    pla
    tam #$01                 ; restore caller MPR0 before any branch
    tya
    and #AD_IDLE_MASK
    beq @idle
    dex
    bne @poll
    bra @done                ; timeout: A = remaining status bits, C set below
@idle:
    lda #$00                 ; idle: A = $00
@done:
    ply                      ; restore caller Y
    plx                      ; restore caller X
    plp                      ; caller P (I/D/T/V and the caller's B)
    ora #$00                 ; N/Z from the result; C is set below
    beq @ok
    sec
    rts
@ok:
    clc
    rts
