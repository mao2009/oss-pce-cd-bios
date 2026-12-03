; EX_SETRCR — slot $38, candidate entry $E0A8. DEV ROM only.
;
; Project-own contract (Issue #66, docs/66-ex-setrcr-contract.md), NOT the reference
; System Card EX_SETRCR ABI. Reference contract is UNCONFIRMED/HYPOTHESIS;
; this ROM stays DEV ONLY (release_eligible: false).
; in : A = VDC RCR (raster counter, register $06) bits 7-0,
;      X = bits 15-8. Valid range $0000..$7FFF (SETWRT rule: X < $80).
;      Y is not read (preserved, not an input).
; pre: caller MPR0 = $FF (VDC ports at $0000-$0003; the routine performs no
;      TAM/TMA and preserves MPRs by never touching them). Caller SP >= $04.
; ok : X < $80 -> VDC RCR ($06) = X:A, C=0. A, X, Y, MPRs preserved.
;      I/D/T preserved (PLP restore). N/Z are the post-CPX values (PHP is made
;      after CPX, same convention as EX_SETWRT); V is the caller's V.
; ng : X >= $80 -> C=1, no I/O access, nothing modified (A, X, Y unchanged).
; Scope (minimal safe subset): RCR only. CR ($05), MAWR/MARR/VRR ($00-$02),
; the DMA group DCR/SOUR/DESR/LENR/DVSSR ($0F-$13) and all other VDC registers
; are never selected or written. The routine latches X:A into the RCR low/high
; ports; it makes no claim about how the core interprets latched bits >= 10
; (out of scope, hardware behavior unverified). AR is left at $06.
; VDC side effects (ok path only): ST0 selects register $06 (RCR), ST1 = low,
; ST2 = high. VRAM and the VDC data port are not traced, so no claim is made
; that they are unwritten. MPR1 (the stack page $2100-$21FF) is never remapped.
; Window: caller MPR0 = $FF, IRQs masked inside by SEI (PHP/PLP saves and
; restores the caller flags). The routine never remaps MPR0, so unlike SETWRT
; no MPR0 save/restore exists; the window covers logical $0000-$0003 only.
; Evidence (src/huc6280.h of the pinned Geargrafx, non-GG_TESTING build):
; ZERO_PAGE_ADDR = $2000 and STACK_ADDR = $2100, both in MPR1, so zero page and
; stack are outside the VDC page. The routine uses NO zero-page addressing:
; the three VDC accesses are written with a: (absolute) so ca65 does not
; choose the zero-page form, which would address $2000-$0003 instead of
; $0000-$0003. The routine is linked into OVERRIDES segment (src/bank0.cfg),
; in MPR7, so instruction fetch is not affected by MPR0. Body = 24 bytes.
; Ceiling: NMI is assumed not to occur (PCE has no NMI source in use). Not
; observed on a real core. No VBlank wait (timing not constrained).
; Stack: max 2 bytes simultaneous below the JSR target (P, A).
; JSR return address adds 2 bytes; total max depth below caller SP = 4 bytes.
; SP=$04 is the contract lower bound (deepest write at $2101, inside stack
; page $2100-$21FF). SP=$03 or lower wraps SP and is out of contract.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_38
api_slot_38:
    cpx #$80
    bcs setrcr_reject         ; X >= $80: out of range, C=1 with nothing touched
    php
    sei                       ; no IRQ inside the ST0/ST1/ST2 sequence
    pha                       ; caller A (RCR low byte)
    lda #$06                  ; RCR (raster counter); CR/MAWR/DMA group denied
    sta a:$0000               ; ST0: select VDC register $06; a: forces absolute form
    pla                       ; A = caller A (N/Z = caller A until PLP)
    sta a:$0002               ; ST1: RCR low (absolute form)
    stx a:$0003               ; ST2: RCR high (absolute form; X preserved)
    plp                       ; restores I/D/T and the caller carry
    clc                       ; PLP also restored C, so set the result after it
    rts
setrcr_reject:
    sec
    rts
