; Multibank dispatch trampoline for slot $44 (MA_SQRT, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $44 -> bank 5 (MPR6), body at $C000.
; Body: src/bank5/slot_44_bank5.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; S>=0x07 dispatcher-entry precondition (body S>=1 + dispatcher 6); caller SP >= $09 before public JSR.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_44
FAR_SLOT  = $44
FAR_BANK  = 5        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
api_slot_44:
.include "far_call.inc"
