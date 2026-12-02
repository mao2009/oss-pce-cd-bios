# Issue #1024 lane C: Bank1 dispatcher T=1 / IRQ / MPR / stack / caller-bank (F-6)

Experimental profile only (`multibank-experimental`, slot $3F). Bank0 common
dispatcher (MPR7 fixed, MPR6 temporary) + Bank1 body. Default DEV ROM
unchanged. `release_eligible=false`. API entry `$E0BD` unchanged.

PoC success is **NOT ABI VERIFIED**. Genuine System Card ABI stays
`VERIFIED 0/81`; G5 unobserved states are never promoted.

## Verified domain (inherited from #1021)

- `MPR1=$F8` work RAM is a caller precondition; `MPR1!=$F8` is out of contract.
- Verified domain is **T=0, I=1** (guest enters with `SEI`; `T` never set).
  The dispatcher and body contain no block-transfer instructions
  (`TIA/TDD/TII/TIN/TAI`), enforced by static + link-time checks.
- Stack precondition: dispatcher entry `S >= $0B` (4 saves + transient + JSR
  = 6 bytes before the body, which needs `S >= $05` itself). Normal
  single-bank DEV keeps `S >= $05`.

## UNVERIFIED scope (this lane characterises, never promotes)

| Condition | Status | Ground |
| --- | --- | --- |
| T=1 entry (SET before JSR) | UNVERIFIED (characterisation only) | Pinned Geargrafx consumes SET at the next instruction (JSR T-latch); dispatcher entered with T=0, PHP observes T=0. Mid-stream T=1 is out of contract. |
| IRQ reentrancy inside the MPR6 window | UNVERIFIED | Dispatcher masks with SEI, restores caller I via PLP (I=0/1 preserved). No IRQ source in the synthetic harness, so safe reentrancy is unproven. R-SEI is a static RED. |
| Caller MPR6 != $F8 | Verified per-case (GREEN: $F8/$00/$02 restored) | Generic stack save/restore, not an $F8-only path. |
| Stack bounds | Verified: caller SP=$0D GREEN (= dispatcher entry $0B, body $05); caller SP=$0C RED (wrap, out of contract) | Caller SP is measured before the caller's JSR (2 bytes). Dispatcher-entry S = caller SP − 2; body entry S = caller SP − 8. |
| Caller in switched window ($Dxxx alias, MPR6=0) | Verified GREEN (single alias case) | Return address is logical; MPR6 restored before RTS. One alias geometry only, not all windows. |
| Genuine System Card ABI / retail boot | UNVERIFIED, never promoted by this PoC | Project-own slot-$3F contract only. |

## Fault injection (RED->GREEN sensitivity)

| Mutant | Class | Expected | Sensitivity |
| --- | --- | --- | --- |
| R-SAVE (MPR6 PHA->NOP) | save leak | detected (MPR/result mismatch) | RED fails, GREEN passes |
| R-RESTORE (TAM #$40->#$20) | restore leak | MPR6 mismatch | RED fails, GREEN passes |
| R-REGX (PLX->NOP) | register corruption | X mismatch | RED fails, GREEN passes |
| R-BANK (LDA #$01->#$02) | bad bank | no halt | RED fails, GREEN passes |
| R-ENTRY (table low byte) | bad entry | no halt | RED fails, GREEN passes |
| R-STACK (caller SP=$0C) | stack floor | SP/result mismatch | RED fails, GREEN passes |
| R-SEI (SEI->NOP) | IRQ window unmasked | static gate rejects | host RED fails, trusted passes |

Real-core runner: `tests/integration/geargrafx_multibank_t1irq.py --all`
(pinned Geargrafx revision from `tools/dependencies.json`, currently
`b49ae82a012eade566d72e9d61c9d95a5caa4da3`). Host sensitivity (mocked rows):
`tests/host/test_1024_multibank_t1irq.py`.

## Evidence binding (post-#1043 diet re-run)

Real-core evidence regenerated from the post-sync HEAD (merge of
`origin/main` fda163c0, incl. the #1043 slot_44 diet): trusted
multibank-experimental debug image SHA256
`f9b1c96b65492785d7f611fc696ece33454ad8d6d5bd3b4a16ce67b6c85425fd`
(pre-diet `1d6a7e03...`). All 7 GREEN observations byte-identical;
RED stray-PC notes moved with the diet (R-REGX `$E7EC`->`$E7E9`, same
no-halt class) while every mutant stays detected. T=1/IRQ stay UNVERIFIED.

Durable record: `docs/evidence/1024-laneC-t1irq/evidence.json` (7 GREEN +
6 RED, rerun bound to PR HEAD `a876eea7`/tree `3678e11a...`, trusted ROM /
probe / runner / host-gate / build / dispatcher / bank1 / variant SHA-256
in the `binding` object; R-SEI is a static host gate). The evidence commit
is docs-only, so the bound code/run HEAD remains `a876eea7` (docs-only
evidence-commit distinction).
