; EX_DMAMOD direct body (slot $34) for the normal DEV ROM -- LINKED (Option C).
;
; DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED.
; Genuine System Card ABI remains UNKNOWN/HYPOTHESIS; release_eligible: false.
;
; Placement: option C (direct body in the lower OVERRIDES region, below the
; $E800 probe overlay). No MPR6 switch and no dispatcher: bank0 is fixed in
; MPR7, so this is the whole public entry. Owner ruling 3.A approved this
; placement, and #1233 (main 23a34985) released the lower-OVERRIDES capacity.
;
; Capacity: after #1233 the normal DEV build had 46 B headroom below $E800.
; The 41 B gross body replaces the 5-byte FALLBACK stub, so the net cost is
; 36 B and about 10 B net (5 B gross) remains. See
; docs/62-ex-dmamod-placement.md for the measured comparison of options A/B/C.
;
; Flags: the shared body's entry PHP precedes the range CMP, so both exits
; restore caller I/D/T/N/V/Z from caller P; C is the result (0 ok / 1 reject).
; This is the whole public entry here: there is no dispatcher PLP behind it.
;
; Stack: direct caller path, no dispatcher. Body entry S >= $04 and caller
; SP >= $06 before JSR (4 transient pushes + 2 JSR bytes). This is lower than
; the multibank-experimental dispatcher path's $0C.
;
; The ABI stays UNKNOWN and the ledger approval stays null until an Owner
; approval is recorded; linking is not an ABI verification.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_34
.include "../ex_dmamod_body.inc"
