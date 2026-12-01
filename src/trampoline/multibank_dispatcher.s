; Bank0 trampoline: far-call dispatcher for slot $3F (Issue #1021 multibank PoC).
; MPR7 stays bank0. MPR6 temporarily switched to bank1 ($C000-$DFFF).
; Experimental-only precondition: S >= $0B at dispatcher entry. The dispatcher
; performs 4 stack saves (P/A/X/MPR6) plus one balanced transient push and the
; JSR (6 bytes total) before the bank1 body runs, and the body itself requires
; S >= $05 at its own entry (5 pushes, indexed $21xx,X without wrap). Hence
; dispatcher entry needs S >= $0B (body entry S = dispatcher entry - 6). The normal single-bank DEV ROM
; (src/overrides/slot_3F.s linked directly) keeps its own S >= $05 contract;
; this $0B requirement applies only to the multibank-experimental profile and
; must be satisfied before promoting any dispatcher-based call to normal DEV.
; Results are saved on the stack before the MPR6 restore (TAM needs A), then
; reloaded. The three leftover save slots (MPR6/Xmult/Amult) are DROPPED with
; TSX/INX/TXS, never popped into A/X/Y: popping them would clobber the results.
; TSX destroys X, so both results are stashed on the stack first and reloaded
; with LDA abs,X (LDX abs,X does not exist on HuC6280) + TAX after the drop.
; Y is never written anywhere in this routine (caller Y flows into the body,
; which preserves it). All N/Z churn from INX/DEX/LDA/TAX is covered by the
; final PLP, which restores the caller P (incl. I masking the MPR6 window).
; Y passes through untouched (dispatcher never writes Y; the body PHY/PLY
; preserves it), so only P/A/X/MPR6 are stacked. The HuC6280 has no LDX abs,X
; (LDX indexes with Y), so Xmult is ferried through A with one transient push.
; Caller Bank6-window return: the JSR/RTS return address is a logical bank0
; address (MPR7 fixed), so restoration via indexed stack access is valid even
; when the caller issued JSR $E0BD from the $C000-$DFFF window; MPR6 is
; restored before RTS to the caller. T flag: preserved via PHP/PLP pairing
; (body also PHP/PLP); runtime T-semantics proof is required (Issue #1024).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
api_slot_3F:
    php              ; [1] save caller P (I/D/C/N/Z incl. T via PLP)
    sei              ; IRQs off across the MPR6 switch window
    pha              ; [2] save A (multiplicand; TMA6 below clobbers A)
    phx              ; [3] save X (multiplier; Y passes through untouched)
    tma6             ; A = current MPR6
    pha              ; [4] save MPR6 on stack (no fixed RAM, no $20FE)
    lda #$01
    tam6             ; MPR6 = bank1 ($C000-$DFFF window)
    ; Restore body inputs from stack slots (X = S after 4 pushes):
    ; $2101,x=top=MPR6, $2102,x=Xmult, $2103,x=Amult, $2104,x=P.
    ; (No LDX abs,X on HuC6280: Xmult is ferried through A + 1 transient push.)
    tsx
    lda $2103,x      ; A = multiplicand
    pha              ; [5] transient Amult (X still S, so the base below is valid)
    lda $2102,x      ; A = multiplier
    tax              ; X = multiplier
    pla              ; A = multiplicand
    jsr $C000        ; bank1 body: Y/P preserved, A=product low, X=product high
    pha              ; [6] save result low (TAM6 needs A next)
    phx              ; [7] save result high
    tsx              ; top=result high: $2101=high, $2102=low, $2103=MPR6
    lda $2103,x      ; A = saved MPR6
    tam6             ; MPR6 restore (single return path; no early exit above)
    plx              ; X = result high (kept)
    pla              ; A = result low (kept)
    ; Drop the leftover saves (MPR6/Xmult/Amult) without touching A/X/Y.
    pha              ; stash low (A is now scratch-safe)
    txa              ; A = result high
    pha              ; stash high (X is now scratch-safe)
    tsx              ; X = current S
    inx              ; skip hiStash, loStash, MPR6, Xmult, Amult (N/Z churn
    inx              ; is covered by the final PLP)
    inx
    inx
    inx
    txs              ; S = entry-1; garbage below is abandoned, P0 on top
    dex              ; rebase X to the stash frame (4 bytes down)
    dex
    dex
    dex
    lda $2101,x      ; A = stashed low
    pha              ; park low in the garbage zone (above P0)
    lda $2100,x      ; A = stashed high (X base unchanged by PHA)
    tax              ; X = result high
    pla              ; A = result low
    plp              ; restore caller P (incl. I from SEI window)
    rts
