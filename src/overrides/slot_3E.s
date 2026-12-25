; EX_RND — slot $3E, candidate entry $E0BA. DEV ROM only (Issue #72).
;
; Project-own routine, NOT the reference System Card EX_RND ABI (remains UNVERIFIED).
; One entry, two operations selected by Y:
;   Y = 1 : seed.   in X:A = seed (X high, A low). No output.
;   Y <> 1: next.   out A = random byte. (Y=0 is the documented next selector.)
; State: 16-bit Galois LFSR, 2 bytes of work RAM at $2500 (low) and $2501 (high).
;   Step: shift right; if the bit shifted out was 1, XOR the high byte with $B4 (taps $B400).
;   next runs 8 steps per call and returns the low byte of the state.
;   A zero state (seed 0, or zeroed RAM) is replaced by 1 before stepping, so seed 0 == seed 1.
;   Power-on RAM is not reset here: call the seed operation before the first next.
;   Same seed -> same output sequence every time (period 65535 over non-zero states).
; Preserved: X and Y in both operations. Output flags: N/Z reflect A after next; C is
;   modified by the shifts (unspecified); D and I are not changed.
; Stack: next pushes X (1 byte) plus the JSR return; seed uses no stack.
; Uses: work RAM $2500-$2501 plus the stack page (next pushes X). No I/O.
; State is NOT in zero page: ZP $2000-$20FF is clobbered by adt_dma_routine.s (ZP $00-$0B), and $F7-$FF is DEV scratch.
;   MPR1 must map work RAM ($F8); the routine does not check this.
; Real-core evidence: tests/integration/geargrafx_dev_ex_rnd.py (pinned Geargrafx, DEV ROM).
; The host model tests/host/test_ex_rnd_dev.py checks the contract only, not these bytes.
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3E
api_slot_3E:
    cpy #1
    beq @seed
    phx                      ; X preserved
    lda $2500
    ora $2501                ; Z = (state == 0)
    bne @live
    inc $2500                ; zero state -> 1 (RAM-only RMW, -2B; read has no device side effect)
@live:
    ldx #8                   ; count load re-establishes N/Z (INC flags above are dead)
@step:
    lsr $2501                ; 16-bit shift right; C = old bit 0 of the low byte
    ror $2500
    bcc @nofb
    lda $2501
    eor #$B4                 ; taps $B400 (high byte)
    sta $2501
@nofb:
    dex
    bne @step
    plx                      ; PLX sets N/Z from X, so the output load comes after it
    ; Round 70 capacity recovery (#1192): former layout-parity NOP removed
    ; together with the slot_22 NOP (2 B total, end parity unchanged). NOP
    ; touched no state/flags, so the output load contract is identical.
    lda $2500                ; A = output byte; N/Z from A
    rts
@seed:
    sta $2500
    stx $2501
    rts
