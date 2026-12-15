; Multibank dispatch trampoline for slot $41 (MA_MUL16U, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $41 -> bank 6 (MPR6), body at $C000.
; Body: src/bank6/slot_41_bank6.s (shares mul16s_epilogue with slot $4F, bank6).
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Dispatcher-entry precondition: S >= $0A (body S >= $04 + dispatcher net 6);
; caller SP >= $0C after pushing the four operand bytes and before the public JSR.
; The body's 4 pushes reach S = $00 exactly at the floor, without wrapping.
; No runtime SP guard is installed here (no proven destructive case); below the
; floor the pushes wrap through $FF and the call is OUT OF CONTRACT.
; MPR6 is saved/restored by the shared far_call.inc; MPR7 is never touched.
; Y passes through, A/X are the body's, and the final PLP restores caller P.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_41
FAR_SLOT  = $41
FAR_BANK  = 6        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map_dev.json)
api_slot_41:
.include "far_call.inc"
