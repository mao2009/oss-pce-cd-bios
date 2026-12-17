; Common far-call trampoline body for the multibank-experimental profile
; (Refs #1020 lane B; PoC precedent Issue #1021 slot $3F MA_MUL8U).
;
; One source of truth for every migrated slot's Bank0 trampoline. Each slot
; owns a thin instance file in `src/trampoline/` (e.g.
; `multibank_dispatcher.s` holds the $3F instance) that defines FAR_BANK and
; includes this file; the body below assembles inline with only the
; target-bank immediate parameterized. Byte shape is identical for every
; instance, so review, decode, and host verification effort is shared while
; each instance keeps inline bytes (no inter-slot JMP coupling, no size
; regression at N=1). Plain include (not a .macro) is deliberate: ca65
; attributes all macro-expanded bytes to the single invocation line, which
; would collapse the ld65 line spans the structural verifiers decode
; instruction-by-instruction; included lines keep one span per instruction.
;
; Contract (aligned with docs/1020-multibank-formal.md, PR #1042 review):
; - MPR6 save/switch/restore is guaranteed: caller MPR6 is pushed on the
;   stack (`tma6`/`pha`), MPR6 is switched to FAR_BANK (`tam6`), and the
;   saved value is restored from the stack before return. MPR7 (bank0) is
;   NEVER touched: no `tam7`/`tma7` anywhere in this file.
; - MPR1 = work RAM ($F8) is a CALLER precondition: every stack access below
;   (`$21xx,X`, pushes) assumes the stack page is RAM. MPR1 != $F8 is out of
;   contract (validated by the harness, never by this code).
; - Register transparency is per-API, not per-dispatcher: the dispatcher
;   never writes Y (caller Y flows into the body, which preserves-or-returns
;   it per its own contract); caller A/X are ferried from stack slots into
;   the body and the body's A/X results are stashed on the stack across the
;   MPR6 restore, then reloaded. P travels via PHP/PLP (D is the body's
;   business; I masks only the MPR switch window via SEI/PLP pairing). An
;   I=0 caller therefore leaves the MPR6 restore window interruptible (the
;   body tail PLP restores caller I before `tam6`); this is pre-existing for
;   every far-call slot.
;   Leftover save slots are DROPPED with TSX/INX/TXS (never popped into
;   A/X/Y, which would clobber results); TSX destroys X, so results are
;   stashed first and reloaded with LDA $2100,X (no LDX abs,X on HuC6280)
;   using X as the exact in-page stack offset, never a nonzero $21xx base.
; - No WRAM scratch: stack page only. `$20FE` and every other fixed RAM cell
;   are untouched, so call-irrelevant cells (e.g. CD-read inputs) are
;   unchanged across the call.
; - Two return paths, distinguished (PR #1042):
;   (1) API body -> Bank0 dispatcher: the dispatcher `jsr` to the fixed body
;   window start ($C000) stacks a logical bank0 address (the dispatcher
;   lives in $E000-$FFFF under fixed MPR7), so the body `rts` returns to the
;   dispatcher even while MPR6 still selects the body bank.
;   (2) Bank0 dispatcher -> original caller: the caller `jsr` to the
;   dispatcher stacks a logical address in the CALLER's window -- a caller
;   in $C000-$DFFF stacks an address in that window, NOT a bank0 address.
;   Only the dispatcher->body `jsr` stacks a bank0 address. The dispatcher
;   restores MPR6 from the stack before its own `rts`, so that `rts` returns
;   to the original caller bank/window.
; - Stack bound is per-API, NOT blanket: this body has a fixed net cost of
;   6 bytes before the body runs (4 stack saves + 1 balanced transient push
;   + 2-byte `jsr` return address), so dispatcher entry S must satisfy
;   S >= body_entry_min + 6. The $3F instance's $0B bound ($05 body + 6) is
;   the PoC precedent only; every new instance MUST declare and re-prove its
;   own bound (see tests/host/test_wave4_laneB_dispatcher.py STACK_BOUNDS --
;   unlisted slots fail closed). Do NOT blindly apply $0D/$0B/$05 elsewhere.
; - T-flag/IRQ scope: `sei` runs immediately after the entry `php`, so IRQs
;   are masked from there through the final `plp`: the guard, the MPR6
;   save/switch, the body call and the MPR6 restore all run at I=1. The
;   final `plp` restores caller P (incl. I) and only `rts` follows it, so
;   for an I=0 caller the IRQ-exposed regions are OUTSIDE this file's
;   protection: (1) caller JSR + entry PHP before `sei` (S >= caller_SP-3),
;   (2) after the final PLP, before RTS (S = caller_SP-2: the two stashed
;   result bytes stay below caller SP). In both, a 3-byte
;   IRQ entry frame stays below caller SP for caller_SP >= $09; the IRQ
;   handler's own stack use is outside this contract. Verified domain is
;   T=0, I=1 (guest enters with SEI); this file contains no block-transfer
;   instructions (TIA/TDD/TII/TIN/TAI -- host-enforced). T=1 entry and IRQ
;   reentrancy are UNVERIFIED (tracked in #1024; this file does not settle
;   all of #1024).
.ifndef FAR_BANK
.error "far_call.inc requires FAR_BANK to be defined by the including slot file"
.endif
.ifndef FAR_ENTRY
; Historical default: one body per bank at the window start. An instance may
; override it when a bank holds more than one body (the map's body_start must
; agree; the build verifies the linked label against it).
FAR_ENTRY = $C000
.endif
    php              ; [1] save caller P (I/D/C/N/Z incl. T via PLP)
    sei              ; IRQs off across the MPR6 switch window
.ifdef FAR_SP_GUARD
.ifndef FAR_SP_MIN
.error "FAR_SP_GUARD requires FAR_SP_MIN (the API's caller-SP floor) in the slot instance"
.endif
.ifndef FAR_SP_MAX
; No ceiling beyond the 8-bit wrap threshold by default ($44). An API whose
; caller pushes a 4-byte operand block must declare $FB in its slot instance.
FAR_SP_MAX = $FF
.endif
    ; Runtime caller-SP guard (#1233), before the MPR6 save/switch and before
    ; any frame push. FAR_SP_MIN is the per-API floor: the caller SP
    ; immediately before the public JSR (slot instance file; = the trusted
    ; dispatcher entry bound + 2 for the caller's JSR).
    ;
    ; The compare values are DERIVED from this prologue, never hardcoded:
    ;   caller JSR          pushes 2 (PCH, PCL)  S = caller_SP - 2
    ;   entry PHP (above)   pushes 1             S = caller_SP - 3
    ;   guard PHX           pushes 1             S = caller_SP - 4
    ;   TSX                                      X = S = caller_SP - 4
    ; in 8-bit arithmetic, so ACCEPT <=> FAR_SP_MIN - 4 <= X <= FAR_SP_MAX - 4.
    ; FAR_SP_MAX (default $FF) is the caller-SP CEILING; the upper compare
    ; rejects X >= FAR_SP_MAX - 3.
    ; - $44 (default $FF): the upper compare is the WRAP threshold, not a
    ;   second floor: X = $FC..$FF is exactly caller_SP = $00..$03 (the
    ;   subtraction wrapped), which the lower compare alone would accept for
    ;   any floor <= $FC.
    ; - $41/$4F (FAR_SP_MAX = $FB): the caller pushes four operand bytes
    ;   before the JSR, so caller_SP > $FB means those pushes start at
    ;   caller_SP + 4 > $FF and wrap through $00; the 4-byte stack operand
    ;   access can then cross the $2100-$21FF stack page. Owner ruling:
    ;   JSR-before SP $FC-$FF is REJECTED for these APIs. The same compare
    ;   still rejects the wrapped $00-$03 (X = $FC..$FF >= $F8).
    ;
    ; FAR_SP_MIN-1..FAR_SP_MIN-4 (every floor here exceeds 4): no push wraps;
    ; the guard rejects only because of the floor. The stack is balanced and
    ; nothing was written above caller SP.
    ; caller_SP $00..$03: X is $FC..$FF and the second compare rejects. S has
    ; already wrapped through $00, and the wrapping push differs per value
    ; (it is not always the caller's JSR):
    ;   $00  caller JSR writes $00,$FF (JSR itself wraps; $FF is above SP)
    ;   $01  caller JSR writes $01,$00 (S $00->$FF); PHP writes $FF
    ;   $02  caller JSR writes $02,$01; PHP writes $00 (S->$FF); PHX $FF
    ;   $03  caller JSR writes $03,$02; PHP $01; PHX $00 (S->$FF)
    ; At $00..$02 a byte above caller SP was written before the guard could
    ; stop it, and the guard cannot undo it. At $03 no byte above caller SP
    ; was written, but X=$FF is indistinguishable from a large SP, so the
    ; reject is conservative. Only the return contract is asserted for
    ; $00..$03, NOT live-stack protection for arbitrary SP. The reject RTS
    ; restores S to caller_SP in all four cases.
    ;
    ; Reject returns normally (RTS) with a DEFINED but AUXILIARY signal:
    ; C = 1, A/X/Y preserved, every other P bit = caller P. C = 1 alone does
    ; NOT identify a reject: the normal path restores caller P (C included),
    ; so a caller that entered with C = 1 also returns C = 1 after a
    ; successful call. The body never runs on reject, so A is not a result
    ; there; an out-of-contract return must not be used as one.
    ; IRQs are already masked by the SEI above; the guard restores caller P
    ; (including I) on both paths, so the reject path does not change I.
    ; NMI is NOT masked by SEI (3-byte entry frame assumed). Per-API
    ; boundaries are derived per slot from the normal deepest S = caller_SP
    ; - D (D = 2 JSR + 6 dispatcher net + the body's pushes) and recorded in
    ; each slot instance file; the handler's own stack use is UNSETTLED.
    ; (a) The pinned Geargrafx core has no NMI execution path: NMI is
    ; NOT_APPLICABLE as a measurable path, which is NOT a safety proof.
    ; (b) Real-hardware NMI is UNKNOWN (unmeasured here).
    ; (c) $34's "NMI assumed absent" design note is $34's own DEV
    ; assumption and is NOT a contract of any guarded slot.
    ; (d) A guarded slot's DEV call condition is caller SP >= FAR_SP_MIN,
    ; T=0, I=1, and NMI absent across the call (per-API). MPR6 is held at the
    ; body bank across the body window, so an NMI handler must be
    ; bank-agnostic or preserve MPR6. This is NOT a genuine ABI VERIFIED,
    ; DEV_CALLABLE or release approval. T=1 entry and IRQ/NMI reentry are
    ; UNVERIFIED (#1024).
    ; Evidence limits: the real-core run observes the FINAL MPR6 value only;
    ; that MPR6 is actually switched to the body bank is proven by the
    ; static verifier + host model, not by that observation. P preservation
    ; is structural (entry PHP / final PLP pairing): the pinned core's PLP is
    ; partial, so P values after the call are evidence only.
    FAR_SP_PROBE_BYTES = 4          ; JSR 2 + entry PHP 1 + guard PHX 1
    FAR_SP_MIN_X       = FAR_SP_MIN - FAR_SP_PROBE_BYTES
    FAR_SP_MAX_X       = FAR_SP_MAX - FAR_SP_PROBE_BYTES + 1
    phx              ; [G1] save X (TSX below clobbers it)
    tsx              ; X = S = caller_SP - FAR_SP_PROBE_BYTES
    cpx #FAR_SP_MIN_X  ; caller_SP - 4 >= FAR_SP_MIN - 4  <=>  caller_SP >= FAR_SP_MIN
    bcc @far_sp_reject
    cpx #FAR_SP_MAX_X  ; X >= FAR_SP_MAX - 3  <=>  caller_SP > FAR_SP_MAX (or wrapped)
    bcs @far_sp_reject
    plx              ; restore X
.endif
    pha              ; [2] save A (TMA6 below clobbers A)
    phx              ; [3] save X (Y passes through untouched)
    tma6             ; A = current MPR6
    pha              ; [4] save MPR6 on stack (no fixed RAM, no $20FE)
    lda #FAR_BANK
    tam6             ; MPR6 = body bank ($C000-$DFFF window)
    ; Restore body inputs from stack slots (X = S after 4 pushes):
    ; $2101,x=top=MPR6, $2102,x=Xin, $2103,x=Ain, $2104,x=P.
    ; (No LDX abs,X on HuC6280: Xin is ferried through A + 1 transient push.)
    tsx
    lda $2103,x      ; A = body input A
    pha              ; [5] transient Ain (X still S, so the base below is valid)
    lda $2102,x      ; A = body input X
    tax              ; X = body input X
    pla              ; A = body input A
    jsr FAR_ENTRY    ; body bank entry: Y/P per body contract, results per body contract
.ifdef FAR_RESULT_P
    php              ; [6] save body P (result C/V/N/Z, I=1 from the SEI window)
.endif
    pha              ; [6] save result A (TAM6 needs A next)
    phx              ; [7] save result X
    ; Frame from the current SP (X=SP after TSX): SP+1=result X,
    ; SP+2=result A, then, with FAR_RESULT_P's body P saved first,
    ; SP+3=body P, SP+4=MPR6, SP+5=Xin, SP+6=Ain, SP+7=P; without it
    ; SP+3=MPR6, SP+4=Xin, SP+5=Ain, SP+6=P.
    ; All accesses below use base $2100 with X as the exact in-page offset:
    ; $21xx,X is a 16-bit add, so a nonzero base plus X>page-remainder would
    ; leave the stack page at low S (e.g. $2103+$FE=$2201). $2100,X never
    ; crosses the page for any 8-bit X, so the offset is computed by INX.
    tsx
.ifdef FAR_RESULT_CARRY
    ; Preserve body result carry (C) in caller P0 bit 0 while keeping
    ; caller I/D/T/N/V/Z restored at PLP. Body C is still in P here
    ; (PHA/PHX/TSX/INX/LDA do not affect C). P0 is at SP+6.
    inx              ; X = SP+1
    inx              ; X = SP+2
    inx              ; X = SP+3
    inx              ; X = SP+4
    inx              ; X = SP+5
    inx              ; X = SP+6 = P0
    bcc @rc_clr
    lda $2100,x      ; P0
    ora #$01
    bra @rc_set
@rc_clr:
    lda $2100,x      ; P0
    and #$FE
@rc_set:
    sta $2100,x
    dex              ; X = SP+5
    dex              ; X = SP+4
    dex              ; X = SP+3 = MPR6
.else
.ifdef FAR_RESULT_P
    ; X = SP+1..SP+4: with body P saved first the frame is
    ; SP+1=result X, SP+2=result A, SP+3=body P, SP+4=MPR6.
    inx              ; X = SP+1
    inx              ; X = SP+2
    inx              ; X = SP+3
    inx              ; X = SP+4 = MPR6
.else
    inx              ; X = SP+1
    inx              ; X = SP+2
    inx              ; X = SP+3 = MPR6
.endif
.endif
    lda $2100,x      ; A = saved MPR6
    tam6             ; MPR6 restore (single return path; no early exit above)
.ifdef FAR_RESULT_P
    ; FAR_RESULT_P contract: deliver the body's C/V/N/Z and keep the
    ; caller's I (the body's P always has I=1 from this SEI window, so the
    ; body P is not the caller's P). merged = callerP ^ ((callerP^bodyP)
    ; & ~$04): bit 2 stays caller I, every other bit comes from body P.
    ; X = MPR6 slot; body P is one below it, caller P is four above it.
    dex              ; X = body P
    lda $2100,x      ; A = body P
    inx              ; X = caller P (SP+7)
    inx
    inx
    inx
    eor $2100,x      ; A = body P ^ caller P
    and #$FB         ; keep all bits except I
    eor $2100,x      ; A = caller P ^ diff = merged P
    sta $2100,x      ; caller P slot := merged P
.endif
    plx              ; X = result X (kept)
    pla              ; A = result A (kept)
    ; Drop the leftover saves (MPR6/Xin/Ain) without touching A/X/Y.
    pha              ; stash A (A is now scratch-safe)
    txa              ; A = result X
    pha              ; stash X (X is now scratch-safe)
    tsx              ; X = current S
.ifdef FAR_RESULT_P
    inx              ; skip hiStash, loStash, body P, MPR6, Xin, Ain
    inx
    inx
    inx
    inx
    inx
.else
    inx              ; skip hiStash, loStash, MPR6, Xin, Ain (N/Z churn
    inx              ; is covered by the final PLP)
    inx
    inx
    inx
.endif
    txs              ; S = entry-1; garbage below is abandoned, P0 on top
.ifdef FAR_RESULT_P
    dex              ; rebase X to the stash frame (5 bytes down)
    dex
    dex
    dex
    dex              ; X = stash X; X+1 = stash A
.else
    dex              ; rebase X to the stash frame (4 bytes down)
    dex
    dex
    dex              ; X = stash X; X+1 = stash A
.endif
    lda $2100,x      ; A = stashed result X
    pha              ; park Xres in the dead Ain slot (above the P byte)
    inx              ; X = stash A
    lda $2100,x      ; A = stashed result A
    plx              ; X = parked result X
    plp              ; restore caller P (incl. I from SEI window)
    rts
.ifdef FAR_SP_GUARD
@far_sp_reject:
    ; Defined reject convention (#1233): C = 1; A, X, Y and every other P
    ; bit are the caller's. The stack is balanced: PLX pops the guard PHX,
    ; PLP pops the entry PHP, RTS pops the caller JSR return address.
    plx
    plp
    sec
    rts
.endif
