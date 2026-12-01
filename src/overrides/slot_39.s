; EX_SETRED — slot $39, candidate entry $E0AB. DEV ROM only.
;
; Project-own contract (Issue #67, docs/67-ex-setred-contract.md), NOT the reference
; System Card EX_SETRED ABI. Reference contract is UNCONFIRMED/HYPOTHESIS;
; this ROM stays DEV ONLY (release_eligible: false).
; in : A = VDC MARR (VRAM read address, register $01) word-address bits 7-0,
;      X = bits 15-8. Valid range $0000..$7FFF (32K-word VRAM, SETWRT rule).
;      Y is not read (preserved, not an input).
; pre: caller MPR0 = $FF (VDC ports at $0000-$0003; the routine performs no
;      TAM/TMA and preserves MPRs by never touching them). Caller SP >= $04.
; ok : X < $80 -> VDC MARR ($01) = X:A, C=0. A, X, Y, MPRs preserved.
;      I/D/T preserved (PLP restore). N/Z are the post-CPX values (PHP is made
;      after CPX, same convention as EX_SETWRT); V is the caller's V.
; ng : X >= $80 -> C=1, no I/O access, nothing modified (A, X, Y unchanged).
; Scope (minimal safe subset): MARR only. MAWR ($00, the write path), VRR/VWR
; ($02), CR ($05), RCR ($06), SOUR ($10), DESR ($11), LENR ($12), DCR ($0F)
; and DVSSR ($13) are never selected or written. R05/R06 distinction: clearing
; or setting CR bit 2 is NOT writing RCR R06; the two registers are distinct
; (docs/53 precedent). This routine touches the VDC read path (R01) only and
; never the RCR register (R06) nor the CR register (R05). All other VDC
; registers untouched; AR left at $01 (per-API convention: SETWRT leaves AR=0/
; MAWR, BGON leaves AR=5/CR, SETDMA leaves AR=$11/DESR).
; VDC side effects (ok path only): ST0 selects register $01 (MARR), ST1 = low,
; ST2 = high. VRAM and the VDC data port are not traced, so no claim is made
; that they are unwritten. MPR1 (the stack page $2100-$21FF) is never remapped.
; Window: caller MPR0 = $FF, IRQs masked inside by SEI (PHP/PLP saves and
; restores the caller flags). The routine never remaps MPR0, so unlike SETWRT
; no MPR0 save/restore exists; the window covers logical $0000-$0003 only.
; Evidence (src/huc6280.h of the pinned Geargrafx, non-GG_TESTING build):
; ZERO_PAGE_ADDR = $2000 and STACK_ADDR = $2100, both in MPR1, so zero page and
; stack are outside the VDC page. The routine uses NO zero-page addressing:
; the three VDC accesses are written with a: (absolute) so ca65 does not
; choose the zero-page form, which would address $2000-$2003 instead of
; $0000-$0003. The routine is linked into OVERRIDES segment (src/bank0.cfg),
; in MPR7, so instruction fetch is not affected by MPR0. Body = 24 bytes.
; Measured debug build with this routine linked: OVERRIDES $E238-$E7C7
; (size $590); without it $E23D-$E7B4 (size $578): delta exactly +$18.
; $E7C7 is within the solo ceiling $E7D0 (slack 9; $39 to the $E800 probe
; overlay). The 5-byte gap versus a naive base+$18 prediction is the FALLBACK
; reclaim: one fewer stub when this slot becomes an override (bank0.cfg places
; OVERRIDES immediately after FALLBACK, no fixed start).
; Ceiling: NMI is assumed not to occur (PCE has no NMI source in use). Not
; observed on a real core. No VBlank wait (timing not constrained).
; Stack: max 2 bytes simultaneous below the JSR target (P, A).
; JSR return address adds 2 bytes; total max depth below caller SP = 4 bytes.
; SP=$04 is the contract lower bound (deepest write at $2101, inside stack
; page $2100-$21FF). SP=$03 or lower wraps SP and is out of contract.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_39
api_slot_39:
    cpx #$80
    bcs setred_reject         ; X >= $80: out of VRAM, C=1 with nothing touched
    php
    sei                       ; no IRQ inside the ST0/ST1/ST2 sequence
    pha                       ; caller A (read-address low byte)
    lda #$01                  ; MARR (VRAM read address); MAWR/CR/RCR/DMA denied
    sta a:$0000               ; ST0: select VDC register $01; a: forces absolute form
    pla                       ; A = caller A (N/Z = caller A until PLP)
    sta a:$0002               ; ST1: MARR low (absolute form)
    stx a:$0003               ; ST2: MARR high (absolute form; X preserved)
    plp                       ; restores I/D/T and the caller carry
    clc                       ; PLP also restored C, so set the result after it
    rts
setred_reject:
    sec
    rts
