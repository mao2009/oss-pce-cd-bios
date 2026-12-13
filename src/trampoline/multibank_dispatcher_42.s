; Multibank dispatch trampoline for slot $42 (MA_DIV16S, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $42 -> bank 4 (MPR6), body at $C000.
; Body: src/bank4/slot_42_bank4.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Dispatcher-entry precondition: S >= $0D (body S >= $07 + dispatcher net 6);
; caller SP >= $0F after pushing the two divisor bytes (>= $11 before them) and before the public JSR.
; FAR_RESULT_P: the body's C/V/N/Z result flags and A/X/Y are delivered to the
; caller; the caller's I is preserved (the MPR6 window runs with I=1).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_42
FAR_SLOT  = $42
FAR_BANK  = 4        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
FAR_RESULT_P = 1     ; deliver body C/V/N/Z while keeping caller I
api_slot_42:
.include "far_call.inc"
