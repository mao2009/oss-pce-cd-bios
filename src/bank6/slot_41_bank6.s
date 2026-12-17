; MA_MUL16U — slot $41, bank6 body for the normal DEV multibank profile. DEV ROM only (Issue #448).
; Dispatcher: src/trampoline/multibank_dispatcher_41.s. Frame derivation:
; docs/research/mb41-4f-mul16-bank6.md (Owner ruling 2.A, body-side operand offset).
;
; Project-own routine, NOT the reference System Card MA_MUL16U ABI (remains UNVERIFIED).
; Same algorithm and ABI contract as src/overrides/slot_41.s; only the caller-operand
; addressing differs. The operands and the 32-bit product travel on the stack:
;   caller: PHA multiplicand lo, PHA multiplicand hi, PHA multiplier lo, PHA multiplier hi, JSR
;   in   : the 4 pushed bytes (unsigned 16x16; every pair is valid)
;   out  : the same 4 bytes hold the product, bits 0-7 in the first pushed byte, 8-15 in the second,
;          16-23 in the third, 24-31 in the fourth. The caller pops them (4 x PLA). A and X are clobbered.
;   precondition: dispatcher entry S >= $0A (body entry S >= $04), i.e. caller SP >= $0C after the
;          4 operand pushes and before the public JSR. The body pushes 4 bytes and the highest
;          caller-operand access is $2110,X, which stays in the stack page for the 8-bit X.
;   precondition: caller T (P bit 5) must be 0 at entry; T=1 is OUT OF CONTRACT (as slot_41.s).
;   kept: Y. P is restored by PLP from the value PHP pushed at entry (C,Z,I,D,V,N as the caller left them;
;          T is 0 and B is not stored). D is cleared inside for binary ADC.
;   uses: stack page $2100-$21FF only. No I/O, no MPR access, I is never changed.
;   MPR6 is switched to bank6 by the dispatcher and restored before its return; MPR7 is never touched.
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Banked stack layout (X = SP after the 4 inside pushes; offsets are $2100 + X + n):
;   X+1 product bits 24-31 (scratch, starts 0)   X+2 product bits 16-23 (scratch, starts 0)
;   X+3 saved Y                                  X+4 saved P
;   X+5,X+6 dispatcher JSR return                X+7 saved MPR6   X+8 saved X
;   X+9 saved A                                  X+10 caller P
;   X+11,X+12 caller JSR return
;   X+13 multiplier hi   X+14 multiplier lo       X+15 multiplicand hi   X+16 multiplicand lo
; The caller operands are +6 from the direct frame ($2107..$210A there); every other
; offset is unchanged. The offset is applied ONLY to caller-operand accesses.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_41
; Banked caller-operand window (+6 = the dispatcher's fixed net cost).
OP = 6
MUL_HI = $2107 + OP
MUL_LO = $2108 + OP
MC_HI  = $2109 + OP
MC_LO  = $210A + OP
; Body temporaries: the high word, never offset.
HIGH_LO = $2101
HIGH_HI = $2102
api_slot_41:
    php
    cld                  ; ADC must be binary
    phy                  ; Y preserved
    lda #0
    pha                  ; high word, low byte
    pha                  ; high word, high byte
    tsx                  ; X = S
    ldy #16              ; round counter (Y was saved above and is restored below)
@round:
    lda MUL_LO,x         ; C = multiplier bit 0 (the bit about to be shifted out of the 32-bit register)
    lsr a
    bcc @skip
    clc
    lda HIGH_LO,x        ; high lo
    adc MC_LO,x          ; + multiplicand lo
    sta HIGH_LO,x
    lda HIGH_HI,x        ; high hi
    adc MC_HI,x          ; + multiplicand hi + carry
    sta HIGH_HI,x
@skip:
    ror HIGH_HI,x        ; C enters high hi bit 15, bit 0 out
    ror HIGH_LO,x        ; high hi bit 0 enters high lo bit 7
    ror MUL_HI,x         ; high lo bit 0 enters multiplier hi bit 7
    ror MUL_LO,x         ; multiplier hi bit 0 enters multiplier lo bit 7; lo bit 0 is the next C
    dey                  ; N/Z only, C is kept
    bne @round
    lda MUL_LO,x         ; product bits 0-7   -> first pushed byte
    sta MC_LO,x
    lda MUL_HI,x         ; product bits 8-15  -> second pushed byte
    sta MC_HI,x
    lda HIGH_LO,x        ; product bits 16-23 -> third pushed byte
    sta MUL_LO,x
    lda HIGH_HI,x        ; product bits 24-31 -> fourth pushed byte
    sta MUL_HI,x
    pla                  ; drop high word high byte
    pla                  ; drop high word low byte
    ply                  ; Y = caller's Y
    plp                  ; caller's P
    rts
; NOTE: the $4F body (same bank) keeps mul16s_epilogue for its own tail. The build
; refuses cross-object imports inside a bank (shared_routines supports bank0 only),
; so this 5-byte tail is duplicated here rather than imported; bank6 has ample space.
