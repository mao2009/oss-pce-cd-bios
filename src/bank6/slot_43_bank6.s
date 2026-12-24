; MA_DIV16U -- slot $43, bank6 body for the normal DEV multibank profile
; (Issue #478; multibank Refs #1020, #81). Dispatcher:
; src/trampoline/multibank_dispatcher_43.s; the shared P-assembly/epilogue tail
; div16u_finish stays in bank0 (src/overrides/slot_43.s) and is reached by a
; same-bank tail JMP with MPR7 still mapped to bank0.
;
; Project-own routine, NOT the reference System Card MA_DIV16U ABI (remains
; UNVERIFIED). Same restoring-division algorithm and ABI contract as
; src/overrides/slot_43.s; only the divisor/remainder addressing differs.
;
; Public-caller argument frame (the ONLY reason this copy differs from
; src/overrides/slot_43.s): the caller pushes divisor low, divisor high and
; JSRs the bank0 dispatcher, which saves P/A/X/MPR6 and JSRs this body. With
; X = S after the body's seven pushes (S_body - 7):
;   caller pushes:      divisor high = X+$10 ($2110,x), divisor low = X+$11 ($2111,x)
;   dispatcher saves:   MPR6 = X+$0A, X entry = X+$0B, A entry = X+$0C,
;                       caller P = X+$0D, caller return = X+$0E/$0F
;   body locals:        $2101..$2107 (remainder, count, flags, quotient, body P)
; The divisor is therefore read from, and the remainder written back to,
; $2110/$2111 -- never $210A/$210B, which hold the dispatcher's saved MPR6 and
; X. The body P slot stays $2107 so the shared div16u_finish tail is unchanged.
;
;   in : X:A = dividend (unsigned 16-bit; X high, A low)
;        caller pushes the divisor before JSR: divisor low first, then divisor high (high on top)
;   out: X:A = quotient (unsigned); the two divisor stack bytes become the remainder
;        (the top byte, pulled first, is the remainder high; the byte below it is the remainder low)
;        divisor 0 (project contract): quotient $FFFF, remainder = dividend, C=1, V=0
;        N/Z reflect the quotient; C=0 for a non-zero divisor; V is always 0; I, D and T are taken from the
;        caller's saved P (the $2C mask at @finish, PLP at exit); B is not a stored flag
;   kept: Y
;   precondition: caller T=0 at entry (T=1 is OUT OF CONTRACT, as for slot $42).
;   precondition: dispatcher entry S >= $0D (body S >= $07 + dispatcher net 6);
;        caller SP >= $0F after pushing the two divisor bytes and before the
;        public JSR (>= $11 before them). MPR1 maps the stack page (RAM).
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "CODE"
.import div16u_finish
.export api_slot_43
; Divisor/remainder argument slots in the PUBLIC caller frame (see header).
DIV_HI = $2110
DIV_LO = $2111
api_slot_43:
    php
    cld                  ; binary SBC regardless of the caller's D
    pha                  ; dividend low  (becomes quotient low)
    phx                  ; dividend high (becomes quotient high)
    cla
    pha                  ; flags: $01 C (divide by zero)
    lda #16
    pha                  ; restoring-division loop counter
    cla
    pha                  ; remainder high
    pha                  ; remainder low
    tsx                  ; $2101 R lo, $2102 R hi, $2103 count, $2104 flags, $2105 N hi,
                         ; $2106 N lo, $2107 P, $2108/$2109 return, $210A MPR6, $210B X in,
                         ; $210C A in, $210D caller P, $210E/$210F caller return,
                         ; $2110 divisor hi, $2111 divisor lo
    lda DIV_HI,x
    ora DIV_LO,x
    bne @divide
    lda $2105,x          ; divide by zero: remainder := dividend, quotient := $FFFF, C := 1
    sta DIV_HI,x
    lda $2106,x
    sta DIV_LO,x
    lda #$FF
    sta $2105,x
    sta $2106,x
    lda $2104,x
    ora #$01
    sta $2104,x
    bra @finish
@divide:
@loop:                   ; restoring division: (R:N) <<= 1; if R >= D then R -= D, N |= 1
    asl $2106,x
    rol $2105,x          ; C = msb of the dividend, shifted out
    rol $2101,x
    rol $2102,x          ; C = remainder bit 16 (the shifted remainder no longer fits 16 bits)
    bcs @sub             ; unreachable for 16-bit operands (see slot_43.s header); kept for parity
    lda $2102,x
    cmp DIV_HI,x
    bcc @no_sub
    bne @sub
    lda $2101,x
    cmp DIV_LO,x
    bcc @no_sub
@sub:
    sec
    lda $2101,x
    sbc DIV_LO,x
    sta $2101,x
    lda $2102,x
    sbc DIV_HI,x
    sta $2102,x
    lda $2106,x
    ora #$01
    sta $2106,x
@no_sub:
    dec $2103,x
    bne @loop
    lda $2101,x          ; remainder := result of the division
    sta DIV_LO,x
    lda $2102,x
    sta DIV_HI,x
@finish:
    lda $2107,x          ; P := caller I/D/T kept, then C from flags, then N/Z from quotient
    and #$2C
    sta $2107,x
    lda $2104,x
    and #$01
    jmp div16u_finish    ; shared tail in slot $43 (bank0): byte-identical from `ora $2107,x` through RTS
