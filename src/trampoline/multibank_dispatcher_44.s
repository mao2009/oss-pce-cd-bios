; Multibank dispatch trampoline for slot $44 (MA_SQRT, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $44 -> bank 4 (MPR6), body at $C000.
; Body: src/bank4/slot_44_bank4.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; S>=$08 dispatcher-entry precondition (body push depth 2 + dispatcher net 6);
; caller SP >= $0A before the public JSR (same derived bound as the $45 instance). Below the precondition is out of
; contract and behavior is undefined (caller responsibility).
; No FAR_RESULT_CARRY: the body restores the caller P via PLP and returns no
; result flags (A/X only), so the plain return path is sufficient.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_44
FAR_SLOT  = $44
FAR_BANK  = 4        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map*.json)
api_slot_44:
.include "far_call.inc"
