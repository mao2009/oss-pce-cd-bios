; MA_ATNI bank4 body (slot $47) for the multibank layout (Issue #81, Refs #1020).
;
; BLOCKED_CAPACITY: this file is NOT referenced by spec/multibank_map.json yet.
; The experimental profile's bank0 OVERRIDES segment already ends exactly at the
; $E800 diagnostic-overlay floor ($E21A-$E800), so the 62-byte per-slot Bank0
; dispatcher cannot be linked without an Owner-approved capacity source. See
; docs/research/slot-47-multibank-capacity-blocked.md. The build ignores an
; unreferenced bank source; linking it is the only remaining step once unblocked.
;
; Dispatcher-entry precondition (multibank): S >= $07 at the Bank0 dispatcher
; entry (body S>=1 + dispatcher 6); caller SP >= $09 before the public JSR.
; Direct single-bank body entry keeps the published caller SP >= $06 (the body
; pushes php only, maximum depth caller_SP - 3).
; MPR6 is managed by the trampoline (MPR6=bank4 on entry here, restored after);
; MPR7 stays bank0. Y is never touched by this body.
; DEV ONLY / EXPERIMENTAL; ABI UNVERIFIED; release_eligible: false.
;
; MA_ATNI — slot $47, candidate entry $E0D5. DEV ROM only (Issue #81).
;
; Project-own routine, NOT the reference System Card MA_ATNI ABI (remains UNVERIFIED).
; LIMITED implementation: direct 17-entry lookup of the Q15 slope magnitude with
; per-cell minimax angle constants and proven error bounds (see below), mirroring the
; fixed-point convention of MA_SIN (slot $45, Issue #79) and MA_COS (slot $46, Issue #80):
;
;   in : X:A = signed 16-bit Q15 slope s (X high byte, A low byte), value s/32768
;        in [-1, +1). Every value -32768..32767 is valid, including $8000 (-1.0).
;        Y is not read.
;   out: A = LIMITED binary angle for atan(s/32768): T[m >> 11] negated mod 256 for
;        negative inputs (T below; 1 LSB = 360/256 degrees). X = $00 (zero-extended,
;        same shape as MA_SQRT slot $44 which returns X = 0 for a byte result).
;        Y is never touched (no PHY/PLY pair); P is restored by PLP.
;   kept: Y (untouched) and P (restored by PLP)
;   clobbered: A and X (the result)
;   uses: zero page $F8 (m_hi) and $FA (sign copy) only. No I/O, no MPR access,
;   I is never changed. $00-$07 are not used (adt_dma_routine.s clobbers them).
;   precondition: direct body entry caller SP (before JSR) >= $06 (same as slots
;                 $44/$45/$46): the routine pushes php (1 byte, no PHY since Y is
;                 unused), so the minimum SP is caller_SP - 3. Multibank dispatcher
;                 entry requires S >= $07 at dispatcher entry / caller SP >= $09
;                 before the public JSR (body S>=1 + dispatcher net 6).
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Algorithm (m = |s| as an unsigned 16-bit magnitude; $8000 negates to itself, i.e.
; magnitude 32768, whose index 16 reads the pinned rail value 32):
;   h = m >> 11 (from m_hi >> 3; the low 11 bits select inside the cell, 0..16).
;   T[i] (i = 0..16) = minimax angle constant of cell i (m in [2048*i, 2048*i+2047],
;   cell 16 = {32768}): the mid-range of the round-half-up oracle values the cell
;   attains, pinned T[0] = 0 (zero identity: atni(0) == 0) and T[15] = T[16] = 32
;   (rails: atni(+32767) == 32, atni(-32767) == atni(-32768) == 224).
;   The stored sign byte then negates the magnitude mod 256 for negative inputs.
;   Odd symmetry holds exactly: atni(-s) == -atni(s) mod 256 for every input.
;   No DENY cases: atan is total over the Q15 domain.
;
; Proven error bounds (LIMITED contract, asserted exhaustively over all 65536 inputs by
; tests/host/test_081_ma_atni_dev.py against the independent oracle
; floor(128/pi * atan(s/32768) + 0.5)): exact on 31032 inputs; |err| <= 1 on 63554;
; |err| <= 2 on 65468; max |err| = 3 on 68 inputs (cell 0 top, |slope| in
; [0.0614, 0.0625)). Zero, rails, symmetry and magnitude-monotonicity are exact.
;
; Zero-page layout:
;   $F8  m_hi    magnitude high byte (index source)
;   $FA  sign    copy of the input high byte (bit 7 set = negative)
;
; Stack usage: JSR pushes 2 return bytes; the routine pushes php only and pops it
; before rts. Maximum stack depth is caller_SP - 3. No other stack use.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_47
api_slot_47:
    php                 ; save caller's P (1 byte; Y is never touched, so no PHY)
    cld                 ; binary arithmetic (negation uses ADC)
    stx $F8             ; m_hi = in_hi (tentative; STX sets no flags)
    stx $FA             ; sign = in_hi (bit 7 set means negative; STX sets no flags)
    bit $FA             ; N = sign bit of the input (refresh: STX left N stale)
    bpl indexed         ; non-negative input: m = s, skip the negation
    eor #$FF            ; A = ~s_lo (A still holds the input low byte: STX/BPL keep A)
    clc
    adc #1              ; C = (s_lo == 0); m_lo itself is discarded (index uses hi only)
    lda $F8             ; A = in_hi
    eor #$FF
    adc #0              ; m_hi = ~in_hi + (s_lo == 0); $8000 negates to $80 (magnitude 32768)
    sta $F8             ; m_hi
indexed:
    lda $F8             ; m_hi (0..128)
    lsr a               ; \
    lsr a               ;  > h = m_hi >> 3 = m >> 11 (0..16)
    lsr a               ; /
    tax                 ; X = h
    lda at_t17,x        ; A = T[h]
    bit $FA             ; N = sign bit of the input high byte
    bpl positive        ; non-negative input: angle = T[h]
    eor #$FF            ; negate the magnitude angle mod 256
    clc
    adc #1              ; A = -T[h] mod 256
positive:
    ldx #0              ; X = 0 (zero-extended byte result, as in MA_SQRT)
    plp                 ; P = caller's P
    rts                 ; RTS pops JSR return address; SP balanced to caller

; Minimax angle table T[0..16], one byte per 2048-wide magnitude cell (cell 16 holds the
; single magnitude 32768 from input $8000). T[i] is the mid-range of the round-half-up
; oracle values the cell attains (floor(128/pi*atan(m/32768)+0.5)), pinned T[0] = 0 and
; T[15] = T[16] = 32. Checked byte-exact by tests/host/test_081_ma_atni_dev.py.
at_t17:
    .byte $00, $04, $06, $09, $0B, $0D, $10, $12
    .byte $14, $16, $18, $19, $1B, $1C, $1E, $20
    .byte $20
