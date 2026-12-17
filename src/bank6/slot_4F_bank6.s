; MA_MUL16S — slot $4F, bank6 body for the normal DEV multibank profile. DEV ROM only (Issue #494).
; Dispatcher: src/trampoline/multibank_dispatcher_4F.s. Frame derivation:
; docs/research/mb41-4f-mul16-bank6.md (Owner ruling 2.A, body-side operand offset).
; Design docs/ma-mul16s.md, Issue #479.
;
; Project-own routine, NOT the reference System Card MA_MUL16S ABI (remains UNVERIFIED).
; Same algorithm, ABI contract and shared epilogue as src/overrides/slot_4F.s; only the
; caller-operand addressing differs. The 16-bit operands are signed (two's complement):
;   caller: PHA multiplicand lo, PHA multiplicand hi, PHA multiplier lo, PHA multiplier hi, JSR
;   in   : the 4 pushed bytes (signed 16x16, -32768..32767; every pair is valid, no overflow exists)
;   out  : the same 4 bytes hold the 32-bit signed product (two's complement), bits 0-7 in the first
;          pushed byte, 8-15 in the second, 16-23 in the third, 24-31 in the fourth. The caller pops
;          them (4 x PLA). A and X are clobbered. No error return.
;   precondition: dispatcher entry S >= $0E (body entry S >= $08), i.e. caller SP >= $10 after the
;          four operand pushes and before the public JSR. This is the conservative floor; the
;          measured no-wrap floor is caller SP $0E (dispatcher entry $0C, body entry $06, S = $00
;          after the 6 pushes). The highest indexed access is $2112,X, in the stack page for 8-bit X.
;   precondition: caller T (P bit 5) must be 0 at entry; T=1 is OUT OF CONTRACT (as slot_4F.s).
;   kept: Y. P is restored by PLP from the value PHP pushed at entry (C,Z,I,D,V,N as the caller left
;          them; T is 0 and B is not stored). D is cleared inside.
;   uses: stack page $2100-$21FF only. No zero page, work RAM, I/O or MPR access; I is never changed.
;   MPR6 is switched to bank6 by the dispatcher and restored before its return; MPR7 is never touched.
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Banked stack layout (X = SP after the 6 inside pushes; offsets are $2100 + X + n):
;   X+1,X+2 high word (scratch)   X+3,X+4 multiplier copies   X+5 saved Y   X+6 saved P
;   X+7,X+8 dispatcher JSR return   X+9 saved MPR6   X+10 saved X   X+11 saved A
;   X+12 caller P   X+13,X+14 caller JSR return
;   X+15 multiplier hi   X+16 multiplier lo   X+17 multiplicand hi   X+18 multiplicand lo
; The caller operands are +6 from the direct frame ($2109..$210C there; the early
; multiplier copy reads $2105/$2106 there). Body temporaries are never offset.
; The shared epilogue mul16s_epilogue stays in this file (bank6) and is NOT offset:
; it is pure stack order (body P, then the dispatcher return address, then RTS).
.setcpu "huc6280"
.segment "CODE"
.export api_slot_4F
.export mul16s_epilogue
; Banked caller-operand window (+6 = the dispatcher's fixed net cost).
OP = 6
MUL_HI = $2109 + OP
MUL_LO = $210A + OP
MC_HI  = $210B + OP
MC_LO  = $210C + OP
EARLY_MUL_HI = $2105 + OP
EARLY_MUL_LO = $2106 + OP
; Body temporaries (high word and multiplier copies), never offset.
HIGH_LO = $2101
HIGH_HI = $2102
MULCP_HI = $2104
MULCP_LO = $2103
api_slot_4F:
    php
    cld                  ; ADC/SBC must be binary
    phy                  ; Y preserved
    tsx
    lda EARLY_MUL_HI,x   ; multiplier hi
    pha                  ; copy for the sign correction (the shift destroys the original)
    lda EARLY_MUL_LO,x   ; multiplier lo
    pha
    lda #0
    pha                  ; high word, low byte
    pha                  ; high word, high byte
    tsx                  ; X = S
    ldy #16              ; round counter (Y was saved above and is restored below)
@round:
    lda MUL_LO,x         ; C = multiplier bit 0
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
    ror HIGH_HI,x        ; C enters high hi bit 15
    ror HIGH_LO,x
    ror MUL_HI,x
    ror MUL_LO,x         ; multiplier lo bit 0 is the next C
    dey                  ; N/Z only, C is kept
    bne @round
    lda MC_HI,x          ; multiplicand hi: negative -> high -= multiplier
    bpl @multiplicand_done
    sec
    lda HIGH_LO,x
    sbc MULCP_LO,x       ; - multiplier lo
    sta HIGH_LO,x
    lda HIGH_HI,x
    sbc MULCP_HI,x       ; - multiplier hi - borrow
    sta HIGH_HI,x
@multiplicand_done:
    lda MULCP_HI,x       ; multiplier hi: negative -> high -= multiplicand
    bpl @multiplier_done
    sec
    lda HIGH_LO,x
    sbc MC_LO,x          ; - multiplicand lo
    sta HIGH_LO,x
    lda HIGH_HI,x
    sbc MC_HI,x          ; - multiplicand hi - borrow
    sta HIGH_HI,x
@multiplier_done:
    lda MUL_LO,x         ; product bits 0-7   -> first pushed byte
    sta MC_LO,x
    lda MUL_HI,x         ; product bits 8-15  -> second pushed byte
    sta MC_HI,x
    lda HIGH_LO,x        ; product bits 16-23 -> third pushed byte
    sta MUL_LO,x
    lda HIGH_HI,x        ; product bits 24-31 -> fourth pushed byte
    sta MUL_HI,x
    pla                  ; discard high word high byte (shared tail below drops the rest)
    pla                  ; discard high word low byte
mul16s_epilogue:
    pla                  ; discard multiplier copy hi (slot $41: high word hi)
    pla                  ; discard multiplier copy lo (slot $41: high word lo)
    ply                  ; Y = caller's Y
    plp                  ; caller's P
    rts
