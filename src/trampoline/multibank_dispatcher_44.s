; Multibank dispatch trampoline for slot $44 (MA_SQRT, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $44 -> bank 5 (MPR6), body at $C000.
; Body: src/bank5/slot_44_bank5.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; S>=0x07 dispatcher-entry precondition (body S>=1 + dispatcher 6); caller SP >= $09 before public JSR.
; #1233: FAR_SP_GUARD enables a runtime caller-SP guard in far_call.inc. It
; runs before the MPR6 save/switch and rejects caller_SP < $09 with C=1
; (A/X/Y and the rest of P preserved, RTS back to the caller, no MPR write).
; The $09 floor is unchanged; the guard makes it enforced instead of assumed.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_44
FAR_SLOT  = $44
FAR_BANK  = 5        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
FAR_SP_GUARD = 1     ; #1233 runtime caller-SP guard
api_slot_44:
.include "far_call.inc"
