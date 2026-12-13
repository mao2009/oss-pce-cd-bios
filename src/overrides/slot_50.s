; MA_DIV8U — slot $50, candidate entry $E0F0. PREPARED, UNLINKED (Issue #90).
;
; BLOCKED_CAPACITY. This body is NOT part of any built ROM: it lives under tests/fixtures/
; so tools/build_rom.py's src/overrides glob never links it. At base fbc089d7 the normal
; DEV / dev-multibank bank0 has 8 B headroom below the $E800 overlay floor (bank0
; 2042/8192 used) while this body is 69 B; a multibank dispatcher (62 B, net ~57 B after
; replacing the 5-byte fallback stub) does not fit either. See
; docs/research/90-ma-div8u-capacity-blocked.md for the measurements and unblock condition.
;
; Project-own routine, NOT the reference BIOS MA_DIV8U ABI (remains UNVERIFIED). Original 8-bit
; restoring division (8 iterations), unsigned. Register-only passing mirrors MA_MUL8U (slot $3F):
; 8-bit operands fit in A/X, so unlike the 16-bit divides (slots $42/$43) no caller stack pushes
; are required. MA_CBASIS (radix conversion, colliding name on slot $50) is explicitly out of
; scope and remains unimplemented.
;   in : A = dividend (unsigned 8-bit); X = divisor (unsigned 8-bit); every pair is valid
;   out: A = quotient (unsigned); X = remainder (unsigned; remainder < divisor, or = dividend on div0)
;        C = 1 on divide by zero, else 0 (project contract, the 8-bit analogue of slot $43
;        quotient $FFFF); V = 0 always; N/Z reflect the quotient
;   kept: Y (PHY/PLY); I, D and T are taken from the caller's saved P (PHP/PLP, then only N/Z/C/V
;        are re-applied, so I/D/T are preserved). D is forced binary inside via CLD. B is not a
;        stored flag (PHP pushes B=1, PLP drops it)
;   uses: zero page $F7 (quotient), $F8 (divisor copy), $F9 (remainder); stack page only for the
;        JSR return plus PHP/PHY (balanced before RTS). No BSS, no I/O, no MPR access, I never changed.
;        Not reentrant (shared ZP, same class as src/math/ma_div16u.s): do not call from an
;        interrupt that may preempt another call
;   precondition: caller S >= $04 (entry S >= $02 for the PHP/PHY pair); MPR1 maps the stack page
;        (RAM, as for any JSR)
;   precondition: caller T=0 at entry. T=1 is OUT OF CONTRACT (same discipline as slots $42/$43)
; The carry-out branch after the remainder shift (bcs @sub) is UNREACHABLE for 8-bit operands.
; Before each shift the remainder is below $80: for a divisor below $80 it is below the divisor;
; for a divisor of $80 or more the first 7 iterations subtract nothing, so the remainder is the
; 7-bit prefix of the dividend. Shifting a value below $80 never reaches $100, so the 9th bit
; never appears. The branch is kept for parity with src/math restoring-division style.
; tests/host/test_90_ma_div8u_prepared.py checks this exhaustively (no carry-out on any of the
; 65,280 non-zero pairs).
; ABI remains UNVERIFIED; reference JSR stays 0/81; release_eligible: false.
.setcpu "huc6280"
.segment "OVERRIDES_HI"
.export api_slot_50
api_slot_50:
    php
    cld                  ; binary SBC regardless of the caller's D
    phy                  ; save caller's Y (Y is the round counter below)
    sta $F7              ; q = dividend (becomes the quotient)
    stx $F8              ; divisor copy
    stz $F9              ; remainder = 0
    cpx #$00
    beq @div0
    ldy #8               ; round counter (caller's Y is on the stack)
@loop:                   ; restoring division: (R:Q) <<= 1; if R >= D then R -= D, Q |= 1
    asl $F7              ; Q <<= 1, C = msb of the quotient, shifted out
    rol $F9              ; R <<= 1 | C, C = remainder bit 8 (the shifted remainder no longer fits 8 bits)
    bcs @sub             ; unreachable for 8-bit operands (see header); kept for parity
    lda $F9
    cmp $F8              ; C = 1 when remainder >= divisor
    bcc @no_sub
@sub:
    sec
    lda $F9
    sbc $F8
    sta $F9
    lda $F7
    ora #$01
    sta $F7
@no_sub:
    dey                  ; N/Z only, C is kept
    bne @loop
    ply                  ; restore caller's Y
    plp                  ; restore caller's P (I/D/T kept)
    clv                  ; V = 0 always
    clc                  ; C = 0 for a non-zero divisor
    ldx $F9              ; X = remainder (N/Z clobbered, fixed by the next LDA)
    lda $F7              ; A = quotient; N/Z reflect the quotient
    rts
@div0:                   ; project contract: quotient $FF, remainder = dividend, C = 1
    lda $F7
    sta $F9
    lda #$FF
    sta $F7
    ply
    plp
    clv
    sec                  ; C = 1 divide by zero
    ldx $F9
    lda $F7
    rts
