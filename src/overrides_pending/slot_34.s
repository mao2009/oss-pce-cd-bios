; EX_DMAMOD direct body (slot $34) for the normal DEV ROM -- PREPARED, NOT LINKED.
;
; DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED.
; Genuine System Card ABI remains UNKNOWN/HYPOTHESIS; release_eligible: false.
;
; Placement: option C (direct body in the lower OVERRIDES region, below the
; $E800 probe overlay). No MPR6 switch and no dispatcher: bank0 is fixed in
; MPR7, so this is the whole public entry. Owner ruling 3.A approves this
; placement.
;
; Link status: BLOCKED. This file is deliberately staged outside src/overrides/
; and is NOT part of any build. It becomes linkable only after #1233 is merged:
; #1233 releases bank0 OVERRIDES capacity (projected 46 B headroom with its
; $44 caller-SP guard). At 40 B gross / 35 B net (the 5-byte FALLBACK stub is
; replaced) it would then leave about 11 B. On origin/main 3be78adc the normal
; DEV build has only 18 B headroom, so adding it now would break the link. See
; docs/62-ex-dmamod-placement.md for the measured comparison of options A/B/C.
;
; Stack: direct caller path, no dispatcher. Body entry S >= $04 and caller
; SP >= $06 before JSR (4 transient pushes + 2 JSR bytes). This is lower than
; the multibank-experimental dispatcher path's $0C.
;
; Apply after #1233 merges: move this file to src/overrides/slot_34.s, then
; update the ledgers/counts and run the placement steps in
; docs/62-ex-dmamod-placement.md. The ABI stays UNKNOWN and the ledger
; approval stays null until the linked body exists.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_34
.include "../ex_dmamod_body.inc"
