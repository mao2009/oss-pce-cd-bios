; Bank0 trampoline instance: far-call dispatcher for slot $3F (Issue #1021
; multibank PoC, MA_MUL8U). Defines FAR_BANK=1 and includes the shared
; src/trampoline/far_call.inc body; see that file for the full contract.
;
; Instance contract (aligned with docs/1020-multibank-formal.md, PR #1042):
; - MPR6 save/switch/restore guaranteed (stack only, never $20FE or any
;   fixed RAM cell); MPR7 stays bank0 (never switched here).
; - MPR1 = work RAM ($F8) is a caller precondition; MPR1 != $F8 is out of
;   contract.
; - Register contract is the $3F body contract: in A = multiplicand,
;   X = multiplier; out A = product low, X = product high; Y and P pass
;   through (body PHY/PLY + PHP/PLP; dispatcher never writes Y). Other APIs
;   have their own contracts -- this instance proves nothing about them.
; - Stack precondition is PoC-scoped, NOT unconditional: dispatcher entry
;   S >= $0B (experimental-only), because this sequence costs a net 6 bytes
;   before the body runs (4 stack saves + 1 balanced transient push + the 2
;   byte JSR return address) and the $3F body requires S >= $05 at its own
;   entry (5 pushes, indexed $21xx,X without wrap). The normal single-bank
;   DEV ROM (src/overrides/slot_3F.s linked directly) keeps its own
;   S >= $05 contract. Do NOT blindly apply $0D/$0B/$05 to other APIs;
;   each new instance must declare and re-prove its own bound.
; - Two return paths, distinguished: (1) body -> dispatcher returns via the
;   dispatcher-stacked logical bank0 address ($E000-$FFFF under fixed MPR7),
;   valid even while MPR6 still selects the body bank; (2) dispatcher ->
;   original caller returns to the CALLER's window (a $C000-$DFFF caller
;   stacks an address in that window, not a bank0 address) after MPR6 is
;   restored from the stack. Indexed stack restoration stays valid because
;   each `rts` consumes the address its own `jsr` stacked.
; - T-flag/IRQ scope: SEI masks only the MPR6 switch window; final PLP
;   restores caller P (incl. I). Verified domain T=0, I=1; no
;   block-transfer instructions here; T=1 entry and IRQ reentrancy across
;   the switch window are UNVERIFIED (tracked in #1024).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
FAR_BANK = 1
api_slot_3F:
.include "far_call.inc"
