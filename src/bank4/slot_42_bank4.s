; MA_DIV16S — slot $42 bank4 body for the multibank experimental profile
; (Issue #447; multibank Refs #1020, #81). Dispatcher: src/trampoline/multibank_dispatcher_42.s.
; Dispatcher-entry precondition: S >= $0D (body S >= $07 + dispatcher net 6);
; caller SP >= $0F before the public JSR. MPR6 is managed by the trampoline;
; MPR7 stays bank0, so div16u_finish (slot $43, bank0) is reached by tail JMP.
; DEV ONLY / EXPERIMENTAL; ABI UNVERIFIED; release_eligible: false.
;
; Project-own routine, NOT the reference BIOS MA_DIV16S ABI (remains UNVERIFIED). Same restoring-division
; algorithm as src/math/ma_div16s.s; the DEV override only changes the segment (OVERRIDES instead of MATHLIB),
; because the DEV ROM has no MATHLIB segment. The routine uses the stack only: no zero page, no BSS.
;   in : X:A = dividend (signed 16-bit; X high, A low)
;        caller pushes the divisor before JSR: divisor low first, then divisor high (high on top)
;   out: X:A = quotient (truncated toward zero); the two divisor stack bytes become the remainder
;        (the top byte, pulled first, is the remainder high; the byte below it is the remainder low)
;        C=1 divide by zero (quotient 0, remainder = dividend); V=1 overflow (X:A = $8000)
;        N/Z reflect the quotient; I, D and T are taken from the caller's saved P (the $2C mask at @finish, PLP at
;        exit); B is not a stored flag (PHP pushes B=1, PLP drops it)
;   precondition: caller T=0 at entry. The routine copies the caller's T bit into the restored P, so a caller that
;        could raise T would get T=1 back; T=1 is therefore OUT OF CONTRACT. On the pinned core (Geargrafx
;        b49ae82) the T flag is consumed by the instruction that follows SET: the core samples P.T into its
;        memory-to-memory mode flag and clears P.T at the start of every instruction, and PHP always pushes T=0.
;        A caller's SET before the JSR is therefore swallowed by the JSR, so the routine's own instructions never
;        run with T=1 and P.T is 0 wherever the guest can observe it. The contract still requires T=0 (the routine
;        copies the bit), so the real-core test records one SET-before-JSR run as characterisation only.
;   precondition: S at routine entry >= $07 (7 bytes pushed by the routine), MPR1 maps the stack page
;        (RAM, as for any JSR). The real-core test checks the boundary at entry S=$07.
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "CODE"
.import div16u_finish
.export api_slot_42
api_slot_42:
    php
    cld
    pha                  ; dividend low  (becomes quotient low)
    phx                  ; dividend high (becomes quotient high)
    cla
    pha                  ; flags: $01 C (div0), $02 quotient negative, $04 dividend negative, $40 V
    lda #16
    pha                  ; restoring-division loop counter
    cla
    pha                  ; remainder high
    pha                  ; remainder low
    tsx                  ; $2101 R lo, $2102 R hi, $2103 count, $2104 flags, $2105 N hi,
                         ; $2106 N lo, $2107 P, $2108/$2109 return, $210A divisor hi, $210B divisor lo
    lda $210A,x
    ora $210B,x
    bne @divide
    lda $2105,x          ; divide by zero: remainder := dividend, quotient := 0, C := 1
    sta $210A,x
    lda $2106,x
    sta $210B,x
    stz $2105,x
    stz $2106,x
    lda $2104,x
    ora #$01
    sta $2104,x
    jmp @finish
@divide:
    lda $2105,x          ; |dividend| (remember its sign)
    bpl @dividend_pos
    lda $2106,x
    eor #$FF
    clc
    adc #1
    sta $2106,x
    lda $2105,x
    eor #$FF
    adc #0
    sta $2105,x
    lda $2104,x
    ora #$04
    eor #$02             ; quotient sign = dividend sign XOR divisor sign
    sta $2104,x
@dividend_pos:
    lda $210A,x          ; |divisor|
    bpl @divisor_pos
    lda $210B,x
    eor #$FF
    clc
    adc #1
    sta $210B,x
    lda $210A,x
    eor #$FF
    adc #0
    sta $210A,x
    lda $2104,x
    eor #$02
    sta $2104,x
@divisor_pos:
@loop:                   ; restoring division: (R:N) <<= 1; if R >= D then R -= D, N |= 1
    asl $2106,x
    rol $2105,x          ; C = msb of the dividend, shifted out
    rol $2101,x
    rol $2102,x
    lda $2102,x
    cmp $210A,x
    bcc @no_sub
    bne @sub
    lda $2101,x
    cmp $210B,x
    bcc @no_sub
@sub:
    sec
    lda $2101,x
    sbc $210B,x
    sta $2101,x
    lda $2102,x
    sbc $210A,x
    sta $2102,x
    lda $2106,x
    ora #$01
    sta $2106,x
@no_sub:
    dec $2103,x
    bne @loop
    lda $2104,x          ; quotient: negate when its sign flag is set
    and #$02
    beq @qpos
    lda $2106,x
    eor #$FF
    clc
    adc #1
    sta $2106,x
    lda $2105,x
    eor #$FF
    adc #0
    sta $2105,x
    bra @qdone
@qpos:
    lda $2105,x          ; +32768 only arises from -32768 / -1
    cmp #$80
    bne @qdone
    lda $2106,x
    bne @qdone
    lda $2104,x
    ora #$40
    sta $2104,x
@qdone:
    lda $2104,x          ; remainder: negate when the dividend was negative
    and #$04
    beq @rpos
    lda $2101,x
    eor #$FF
    clc
    adc #1
    sta $2101,x
    lda $2102,x
    eor #$FF
    adc #0
    sta $2102,x
@rpos:
    lda $2101,x          ; store remainder into the caller's divisor slots
    sta $210B,x
    lda $2102,x
    sta $210A,x
@finish:
    lda $2107,x          ; P := caller I/D/T kept, then C/V from flags, then N/Z from quotient
    and #$2C
    sta $2107,x
    lda $2104,x
    and #$41              ; V kept for the signed overflow case (slot $43 masks C only)
    jmp div16u_finish    ; shared tail in slot $43: byte-identical from `ora $2107,x` through RTS
