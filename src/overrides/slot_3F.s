; MA_MUL8U — slot $3F, candidate entry $E0BD. DEV ROM only (Issue #436).
;
; Project-own routine, NOT the reference System Card MA_MUL8U ABI (remains UNVERIFIED).
; Same shift-add algorithm as src/math/ma_mul8u.s, but the state lives on the stack instead of
; zero page, so the DEV ROM needs no ZP/BSS segment:
;   in : A = multiplicand, X = multiplier (unsigned 8-bit; every pair is valid)
;   precondition: S (stack pointer) at entry >= $05, so the 5 pushes do not wrap the stack page;
;         the indexed $21xx,X addressing below assumes this (the real-core test checks S=$05 at entry)
;   out: A = product bits 0-7, X = product bits 8-15
;   kept: Y and P (D is cleared inside for binary ADC; PLP restores the caller's flags)
;   uses: stack page $2100-$21FF only (7 bytes including the JSR return; Y is a round counter and
;         is restored). The stack page must be RAM, as for any JSR. Not checked: other RAM untouched
;         (the real-core test checks MPR, SP and result bytes only). No I/O; I is never changed
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
api_slot_3F:
    php
    cld                  ; ADC must be binary
    phy                  ; Y preserved
    pha                  ; m  (multiplicand)
    txa
    pha                  ; lo (multiplier, shifted out as the product fills)
    lda #0
    pha                  ; hi (product high byte)
    tsx                  ; X = S: hi $2101,x  lo $2102,x  m $2103,x
    lsr $2102,x          ; C = multiplier bit 0 (lo >>= 1 in place); each ROR lo below leaves the next bit in C.
                         ; Diet (-4 bytes, class G): single RMW instead of LDA/LSR-A/STA. A is dead here (reloaded
                         ; in every round) and P is restored by PLP, so N/Z/C/RAM end state is identical. Stack-only,
                         ; no I/O; IRQ window shrinks (one instruction instead of three). Link parity kept (even delta).
    ldy #8               ; round counter (Y was saved above and is restored below)
@round:
    bcc @skip
    clc
    lda $2101,x
    adc $2103,x          ; hi += m; C = carry out
    sta $2101,x
@skip:
    ror $2101,x          ; hi: carry enters bit 7, bit 0 becomes C (A is dead;
                         ; reloaded below/next round, P restored by PLP)
    ror $2102,x          ; lo: hi bit 0 enters bit 7, lo bit 0 becomes the next C.
                         ; Diet (-8 bytes, class G): single RMWs instead of two LDA/ROR-A/STA
                         ; triples. Memory/C/N/Z end state identical; stack-only, no I/O.
    dey                  ; N/Z only, C is kept
    bne @round
    plx                  ; X = product high
    pla                  ; A = product low
    ply                  ; discard m
    ply                  ; Y = caller's Y
    plp                  ; caller's P
    rts
