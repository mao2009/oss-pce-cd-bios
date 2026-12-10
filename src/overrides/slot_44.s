; MA_SQRT — slot $44, candidate entry $E0CC. DEV ROM only (Issue #78).
;
; Project-own routine, NOT the reference System Card MA_SQRT ABI (remains UNVERIFIED).
; Integer square root by the bit-by-bit restoring method:
;   rem = 0; root = 0
;   repeat 8 times:
;       pair = top2bits(n);  n <<= 2
;       rem = (rem << 2) | pair
;       trial = (root << 2) + 1   (= 4*root + 1, fits in 9 bits)
;       if rem >= trial: rem -= trial; root = (root << 1) | 1
;       else: root = root << 1
;   return root
;
;   in : X:A = input (unsigned 16-bit; X high, A low); every value 0..65535 is valid
;   out: X:A = floor(sqrt(input)) (unsigned; X = 0, A = root 0..255)
;   kept: Y and P (caller's flags restored by PLP; B is not a stored flag)
;   clobbered: A and X (the result)
;   uses: zero page $F7-$FF only. No I/O, no MPR access, I is never changed.
;   precondition: caller SP (before JSR) >= $06, so that at routine entry
;                 (after the JSR push of 2 return bytes) S >= $04. The routine
;                 then pushes php (P, 1 byte); Y is never modified, so it is
;                 not saved. The minimum SP during the routine is
;                 entry_SP - 1 = caller_SP - 3 (the $06 floor stays conservative).
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Zero-page layout:
;   $F7  trial_lo   trial = 4*root+1, low byte
;   $F8  trial_hi   trial = 4*root+1, high byte (0 or 1)
;   $FA  bits       loop counter (8 iterations)
;   $FB  root       current root (built bit by bit)
;   $FC  rem_lo     remainder low byte
;   $FD  rem_hi     remainder high byte
;   $FE  n_hi       input high byte
;   $FF  n_lo       input low byte
;
; Stack usage (from caller's perspective):
;   JSR pushes 2 return-address bytes (caller_SP -> caller_SP - 2 = entry_SP).
;   Routine pushes php (P) and pops it before rts; Y is never touched.
;   RTS pops the JSR return address. SP is balanced back to caller_SP.
;   Maximum stack depth during the routine is caller_SP - 3 = entry_SP - 1.
;
; 16-bit overflow safety:
;   trial = 4*root + 1 <= 509 (root <= 127), fits in 9 bits.
;   rem < 4^8 = 65536 always, fits in 16 bits.
;
;   Zero Page $00-$07 is deliberately NOT used: adt_dma_routine.s clobbers
;   ZP $00-$0B. $F7-$FF is used instead.
;
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_44
api_slot_44:
    php                 ; save caller's P
    cld                 ; binary arithmetic
    sta $FF             ; n_lo = A
    txa                 ; A = n_hi
    sta $FE             ; n_hi = X
    stz $FD             ; rem_hi = 0
    stz $FC             ; rem_lo = 0
    stz $FB             ; root = 0
    lda #8
    sta $FA             ; bits = 8
loop:
    ; Capture pair = top 2 bits of n (n_hi bit 7 = n bit 15, n_hi bit 6 = n bit 14)
    lda #0
    sta $F7             ; scratch = 0  (reuse trial_lo slot temporarily)
    lda $FE             ; A = n_hi
    asl a               ; C = n bit 15
    rol $F7             ; scratch = n bit 15
    asl a               ; C = n bit 14
    rol $F7             ; scratch = {n bit 15, n bit 14} = pair
    ;
    ; n <<= 2
    asl $FF             ; n_lo <<= 1
    rol $FE             ; n_hi <<= 1 | C
    asl $FF             ; n_lo <<= 1
    rol $FE             ; n_hi <<= 1 | C
    ;
    ; rem = (rem << 2) | pair
    asl $FC             ; rem_lo <<= 1, C = bit 7
    rol $FD             ; rem_hi <<= 1 | C
    asl $FC             ; rem_lo <<= 1, C = bit 7
    rol $FD             ; rem_hi <<= 1 | C
    ; rem_lo low 2 bits are 0, so OR pair into rem_lo:
    lda $FC             ; A = rem_lo
    ora $F7             ; A = rem_lo | pair
    sta $FC             ; rem_lo = result
    ;
    ; trial = (root << 2) + 1  (= 4*root + 1, 9-bit: trial_hi:trial_lo)
    lda $FB             ; A = root
    asl a               ; C = root bit 7
    asl a               ; C = root bit 6 = trial_hi
    ora #1              ; A = trial_lo = (root << 2) | 1
    sta $F7             ; trial_lo
    lda #0              ; A = 0 (LDA keeps C; N=0, Z=1)
    rol a               ; A = trial_hi (old C into bit 0; new C = 0, dead: next LDA/CMP reset flags)
    sta $F8             ; trial_hi
    ;
    ; if rem >= trial: rem -= trial; root = (root << 1) | 1
    ; else: root = root << 1
    ; Compare rem (16-bit) vs trial (9-bit: trial_hi:trial_lo)
    lda $FD             ; rem_hi
    cmp $F8             ; rem_hi vs trial_hi
    bcc rem_lt          ; rem_hi < trial_hi => rem < trial
    bne rem_ge          ; rem_hi > trial_hi => rem >= trial
    ; rem_hi == trial_hi: compare low bytes
    lda $FC             ; rem_lo
    cmp $F7             ; rem_lo vs trial_lo
    bcc rem_lt          ; rem_lo < trial_lo => rem < trial
rem_ge:
    ; rem >= trial: rem -= trial (16-bit minus 9-bit)
    ; C is already 1 on every path into rem_ge (bne after cmp, or fall-through
    ; from the equal-high compare with bcc not taken), so no SEC is needed.
    lda $FC             ; rem_lo
    sbc $F7             ; rem_lo -= trial_lo
    sta $FC             ; rem_lo
    lda $FD             ; rem_hi
    sbc $F8             ; rem_hi -= trial_hi + borrow
    sta $FD             ; rem_hi
    ; C=1 here (rem >= trial, so the 16-bit subtract cannot borrow):
    ; root = (root << 1) | 1
    rol $FB             ; root = (root << 1) | C
    bra next_bit
rem_lt:
    ; C=0 here (the compare above branched on borrow): root = root << 1
    rol $FB             ; root = (root << 1) | C
next_bit:
    ; bits--
    dec $FA             ; bits--
    bne loop            ; if bits != 0, continue (8 iterations total)
    ;
    ; Return: A = root, X = 0
    lda $FB             ; A = root (floor(sqrt(n)))
    clx                 ; X = 0 (root fits in a byte)
    plp                 ; P = caller's P
    rts                 ; RTS pops JSR return address -> SP balanced to caller
