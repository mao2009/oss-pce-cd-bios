; Exhaustive 64 KiB CD-ROM RAM verification (banks $80-$87) on the pinned Geargrafx core.
; Original synthetic DEV probe: no commercial data, no reference BIOS, no ./rom input.
; Every byte of every bank is written and read back with two address-derived patterns
; (A = lo ^ hi ^ bank, B = (lo + 2*hi + bank) mod 256), and per-bank match counts are
; dumped from work RAM $2800.
;
; Guarantee: full 64 KiB write/read coverage with an address-discriminating pattern pair.
; For any two distinct CPU addresses in the 64 KiB window with the same bank, (lo ^ hi)
; and (lo + 2*hi) cannot both agree, so a mis-decoded address changes at least one pattern
; (brute-force checked over all 65536 (lo, hi) pairs by the host-side test). Alias and
; bank-independence checks elsewhere in this probe are sampled, not exhaustive. This is
; NOT exhaustive memory-fault detection: it catches address aliasing and stuck/retained
; bytes at the sampled patterns, not every possible fault model.
;
; Also measures the $5FFF/$6000 boundary, MPR2/MPR3 physical mapping, bank independence,
; MPR switch state, and the out-of-contract bank $88 behavior (observation only).
.setcpu "huc6280"

RES     = $2800
PTR     = $00           ; zero page is WRAM while MPR0 = $F8
BANK    = $02
MODE    = $03           ; 0 = pattern A (xor), 1 = pattern B (add)
IDX     = $04
BASE    = $05           ; match-table offset: 0 for pattern A, 8 for pattern B
PAGE    = $06
TMP     = $07
TMP2    = $08
FIRST   = $09
CNTLO   = $0A
CNTHI   = $0B

MATCHLO = RES+8         ; 16 x 16-bit per-bank match counts (A: 0-7, B: 8-15)
MATCHHI = RES+24

.segment "CODE"
reset:
    sei
    cld
    lda #$F8
    tam #$01            ; MPR0 = work RAM: zero page and stack page are usable
    tam #$02            ; MPR1 = work RAM: the result area lives at $2800
    ldx #$FF
    txs

    ; clear the 128-byte result area
    ldx #0
    lda #0
clr:
    sta RES,x
    inx
    bpl clr

    lda #$A5
    sta RES+0           ; magic
    lda #1
    sta RES+1           ; version
    lda #0
    sta FIRST
    lda #$FF
    sta RES+42          ; no first mismatch recorded yet

    ; ---- MPR switch state: selecting one MPR must not disturb the other ----
    lda #$84
    tam #$04
    lda #$85
    tam #$08
    tma #$04
    sta RES+60
    tma #$08
    sta RES+61
    lda #$86
    tam #$04
    tma #$08
    sta RES+62
    lda #$87
    tam #$08
    tma #$04
    sta RES+63
    lda RES+60
    eor #$84
    sta TMP
    lda RES+61
    eor #$85
    ora TMP
    sta TMP
    lda RES+62
    eor #$85
    ora TMP
    sta TMP
    lda RES+63
    eor #$86
    ora TMP
    sta RES+3           ; nonzero = an MPR switch disturbed the other MPR

    ; ---- pattern A: lo ^ hi ^ bank over every byte of every bank ----
    lda #0
    sta BASE
    sta MODE
    jsr fill_all
    jsr verify_all

    ; ---- pattern B: (lo + 2*hi + bank) mod 256 over the same 64 KiB ----
    lda #8
    sta BASE
    lda #1
    sta MODE
    jsr fill_all
    jsr verify_all

    ; ---- MPR2/MPR3 physical mapping: the same bank through both windows ----
    lda #$85
    tam #$04
    tam #$08
    lda #0
    sta PTR
    lda #$40
    sta PTR+1
    lda #0
    sta CNTLO
    sta CNTHI
    ldy #0
cp_loop:
    lda (PTR),y
    cmp $6000,y
    bne cp_next
    inc CNTLO
    bne cp_next
    inc CNTHI
cp_next:
    iny
    bne cp_loop
    lda CNTLO
    sta RES+40
    lda CNTHI
    sta RES+41

    ; ---- bank independence: one marked offset read through all eight banks ----
    lda #$84
    tam #$04
    lda #$AA
    sta $5123
    ldx #0
bi_loop:
    txa
    clc
    adc #$80
    tam #$04
    lda $5123
    sta RES+48,x
    inx
    cpx #8
    bne bi_loop

    ; ---- $5FFF/$6000 boundary across MPR2 ($80) and MPR3 ($81) ----
    lda #$80
    tam #$04
    lda #$5F
    sta $5FFF
    lda #$81
    tam #$08
    lda #$60
    sta $6000
    lda #$80
    tam #$04
    lda $5FFF
    sta RES+56
    lda #$81
    tam #$08
    lda $6000
    sta RES+57
    lda #$81
    tam #$04
    lda $5FFF
    sta RES+58
    lda #$80
    tam #$08
    lda $6000
    sta RES+59

    ; ---- alias: the same bank in MPR2 and MPR3 shares physical bytes ----
    lda #$82
    tam #$04
    tam #$08
    lda #$AA
    sta $4000
    lda $4000
    sta RES+64
    lda $6000
    sta RES+65
    lda #$55
    sta $6000
    lda $4000
    sta RES+66
    lda $6000
    sta RES+67

    ; ---- $88 is outside the 64 KiB CD RAM contract: record existing behavior only ----
    lda #$88
    tam #$04
    lda $4000
    sta RES+68
    lda #$33
    sta $4000
    lda $4000
    sta RES+69
    lda #$44
    sta $5000
    lda $5000
    sta RES+70
    lda #$55
    sta $5FFF
    lda $5FFF
    sta RES+71
    lda #$80
    tam #$04
    lda $4000
    sta RES+72

    lda #$3F
    sta RES+2           ; all phases completed
    lda #$C3
    sta RES+73          ; sentinel
cd_halt_ok:
    bra cd_halt_ok
cd_halt_fail:
    bra cd_halt_fail
cd_unexpected_interrupt:
    bra cd_unexpected_interrupt
irq_stub:
    jmp cd_unexpected_interrupt

; Fill the 8 KiB window at PTR in all eight CD RAM banks.
; Pattern A writes lo ^ hi ^ bank; pattern B writes (lo + 2*hi + bank) mod 256.
fill_all:
    lda #0
    sta IDX
fa_bank:
    lda IDX
    clc
    adc #$80
    sta BANK
    tam #$04
    lda #0
    sta PTR
    lda #$40
    sta PTR+1
    jsr fill_window
    inc IDX
    lda IDX
    cmp #8
    bne fa_bank
    rts

fill_window:
    lda #0
    sta PAGE
fw_page:
    lda MODE
    bne fw_add_page
    lda PTR+1
    eor BANK
    sta TMP
    ldy #0
fw_xor_byte:
    tya
    eor TMP
    sta (PTR),y
    iny
    bne fw_xor_byte
    jmp fw_next_page
fw_add_page:
    lda PTR+1
    asl a               ; 2*hi mod 256 (hi is $40-$5F here)
    clc
    adc BANK
    sta TMP
    ldy #0
fw_add_byte:
    tya
    clc
    adc TMP
    sta (PTR),y
    iny
    bne fw_add_byte
fw_next_page:
    inc PTR+1
    inc PAGE
    lda PAGE
    cmp #32
    bne fw_page
    rts

; Verify the same window; X = match-table index (bank index + BASE).
verify_all:
    lda #0
    sta IDX
va_bank:
    lda IDX
    clc
    adc #$80
    sta BANK
    tam #$04
    lda #0
    sta PTR
    lda #$40
    sta PTR+1
    lda IDX
    clc
    adc BASE
    tax
    jsr verify_window
    inc IDX
    lda IDX
    cmp #8
    bne va_bank
    rts

verify_window:
    lda #0
    sta PAGE
vw_page:
    lda MODE
    bne vw_add_page
    lda PTR+1
    eor BANK
    sta TMP
    ldy #0
vw_xor_byte:
    tya
    eor TMP
    sta TMP2
    jsr check_byte
    iny
    bne vw_xor_byte
    jmp vw_next_page
vw_add_page:
    lda PTR+1
    asl a
    clc
    adc BANK
    sta TMP
    ldy #0
vw_add_byte:
    tya
    clc
    adc TMP
    sta TMP2
    jsr check_byte
    iny
    bne vw_add_byte
vw_next_page:
    inc PTR+1
    inc PAGE
    lda PAGE
    cmp #32
    bne vw_page
    rts

; Compare the byte at (PTR),y with TMP2; X = per-bank match-table index.
check_byte:
    lda (PTR),y
    cmp TMP2
    beq cb_match
    lda FIRST
    bne cb_done
    lda #1
    sta FIRST
    lda BASE
    lsr
    lsr
    lsr
    sta RES+42          ; 0 = pattern A, 1 = pattern B
    lda BANK
    sta RES+43
    lda PAGE
    sta RES+44
    tya
    sta RES+45
    lda TMP2
    sta RES+46
    lda (PTR),y
    sta RES+47
    rts
cb_match:
    inc MATCHLO,x
    bne cb_done
    inc MATCHHI,x
cb_done:
    rts

.segment "VECT"
.word irq_stub, irq_stub, irq_stub, irq_stub, reset
