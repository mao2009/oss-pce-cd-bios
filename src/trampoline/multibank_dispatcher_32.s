; Multibank dispatch trampoline for slot $32 (EX_DSPON, DEV ONLY).
; Wires the map: slot $32 -> bank 2 (MPR6), body at $C000.
; Body: src/bank2/slot_32_bank2.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Dispatcher-entry precondition follows far_call.inc (body S>=2 + dispatcher 6).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_32
FAR_SLOT  = $32
FAR_BANK  = 2        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map_dev.json)
api_slot_32:
.include "far_call.inc"
