; EX_DMAMOD — slot $34, candidate entry $E09C. DEV ROM only (Issue #62).
;
; Project-own routine, NOT the reference System Card EX_DMAMOD ABI (remains UNVERIFIED).
; Minimal mode-set discipline for VDC DMA-mode control plus the BIOS mirror update:
; the only public functional hint (Zeograd System Card notes, fact citation only)
; names VDC register #15 and work RAM $2243 with no inputs, outputs, flags, timing
; or value domain, so this contract implements exactly that hinted shape and
; fail-closed DENIES everything else. No reference firmware was read, disassembled,
; executed, or copied.
;
;   in : A = DMA-mode byte, legal $00/$01 only (bit 0 = mode intent; bits 7-1
;        reserved and must be zero). X/Y are not inputs and are never written.
;   ok (A <= $01): mirror $2243 := A; VDC ST0 selects register 15 (DCR), ST1 :=
;        A (DCR low; high byte never touched, no ST2 write); C=0 (same result
;        convention as EX_SETWRT). A, X, Y, MPRs and I/D/T preserved.
;   ng (A >= $02): C=1, no VDC access and no RAM write outside the call's own
;        transient stack slots (see below). A, X, Y, MPRs and other flags
;        preserved (N/Z are the CMP result, not a contract — same class as the
;        EX_SETWRT reject path). Reserved modes, SATB-auto variants, DSI/DSR
;        signaling, transfer widths and wait semantics stay unimplemented by design.
;   side effects (ok path only): AR left at 15 (documented per the per-API
;        convention: SETWRT leaves AR=0/MAWR, BGON leaves AR=5/CR). The new DCR-low
;        value is effective from the next horizontal display period. Mirror $2243
;        is published before the ST1 write. This routine is the exclusive in-tree
;        writer of $2243 in the normal DEV ROM (only other mention is the
;        experimental-only src/ex_sprdma.s comment, never linked into the normal
;        ROM); no other linked code selects VDC register 15. A caller that writes
;        VDC DCR or $2243 directly bypasses this contract and desyncs the mirror.
;        Otherwise no zero-page, VRAM, SATB, VCE, joypad, CD, ADPCM or BURAM access.
;   window: MPR0 = $FF while touching the VDC ports at $0000/$0002, IRQs masked
;        (SEI); MPR0 restored before RTS. Same discipline as EX_BGON (slot $2E)
;        and EX_SETWRT (slot $3A). MPR1 (work RAM $2000-$3FFF, including the
;        $2243 mirror and the stack page $2100-$21FF) is never remapped, so the
;        caller must enter with MPR1 = $F8. NMI assumed absent.
;   stack: max 4 bytes simultaneous below the JSR return (PHP, PHY Y, PHA A,
;        PHA MPR0); caller SP (before JSR) must be >= $06. SP=$05 or lower is
;        out of contract. PHP/PHY/PHA (and the caller's own JSR) DO write stack
;        RAM: on the reject path the routine executes no pushes, so only the
;        caller's JSR return address touches $21(caller_SP)..$21(caller_SP-1);
;        on the ok path the transient pushes touch exactly
;        $21(caller_SP)..$21(caller_SP-5) (JSR return address + PHP + PHY +
;        PHA A + PHA MPR0), all inside the caller's own stack area and balanced
;        before RTS (SP restored; the written bytes keep their pushed values).
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Full contract: docs/62-ex-dmamod-contract.md (DEV-only PROJECT_SPEC_ONLY).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_34
api_slot_34:
    cmp #$02                  ; legal modes are $00/$01 only (bits 7-1 reserved)
    bcs dmamod_reject         ; A >= $02: reject with nothing touched
    php
    sei                       ; no IRQ while MPR0 points at the I/O page
    phy                       ; save caller Y (ok path clobber fix; restored by ply)
    pha                       ; caller A (mode byte; restored below)
    tma #$01                  ; A = caller MPR0
    pha                       ; save MPR0 (4 pushes max: flags, Y, A, MPR0)
    lda #$FF
    tam #$01                  ; MPR0 = $FF: VDC ports at $0000/$0002 (stack unaffected)
    lda #$0F
    sta a:$0000               ; ST0: select VDC register 15 (DCR); a: forces absolute form
    pla                       ; A = caller MPR0
    tay                       ; park MPR0 in Y (Y saved by PHY, X never touched)
    pla                       ; A = caller A (mode byte)
    sta $2243                 ; publish the mirror first (MPR1 work RAM)
    sta a:$0002               ; ST1: DCR low = mode (high byte never written)
    pha                       ; keep A (mode) while restoring MPR0
    tya
    tam #$01                  ; restore MPR0
    pla                       ; A = caller A
    ply                       ; Y = caller Y (must precede PLP: PLY sets N/Z)
    plp                       ; restores caller flags incl. C
    clc                       ; ok: C=0 (same result convention as EX_SETWRT)
    rts
dmamod_reject:
    sec                       ; rejected range: C=1 (CMP already set C; made explicit)
    rts
