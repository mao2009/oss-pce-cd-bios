; Multibank dispatch trampoline for slot $45 (MA_SIN, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $45 -> bank 3 (MPR6), body at $C000.
; Body: src/bank3/slot_45_bank3.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; S>=0x08 dispatcher-entry precondition (body S>=2 + dispatcher 6); caller SP >= $0A before public JSR (R2-03).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_45
FAR_SLOT  = $45
FAR_BANK  = 3        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
api_slot_45:
.include "far_call.inc"
