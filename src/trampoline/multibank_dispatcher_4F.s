; Multibank dispatch trampoline for slot $4F (MA_MUL16S, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $4F -> bank 6 (MPR6), body at $C000.
; Body: src/bank6/slot_4F_bank6.s (owns mul16s_epilogue, still in bank6).
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Dispatcher-entry precondition: S >= $0E (body S >= $08 + dispatcher net 6);
; caller SP >= $10 after pushing the four operand bytes and before the public JSR
; (conservative floor; the measured no-wrap floor is caller SP $0E, dispatcher
; entry $0C, body entry $06, S = $00 after the body's 6 pushes).
; No runtime SP guard is installed here (no proven destructive case); below the
; floor the pushes wrap through $FF and the call is OUT OF CONTRACT.
; MPR6 is saved/restored by the shared far_call.inc; MPR7 is never touched.
; Y passes through, A/X are the body's, and the final PLP restores caller P.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_4F
FAR_SLOT  = $4F
FAR_BANK  = 6        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C04F    ; body entry in the MPR6 window (spec/multibank_map_dev.json; after the $41 body)
api_slot_4F:
.include "far_call.inc"
