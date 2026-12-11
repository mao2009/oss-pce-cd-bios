; Multibank dispatch trampoline for slot $43 (DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $43 -> bank 4 (MPR6), body at $C200.
; Body: src/bank4/slot_43_bank4.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Dispatcher-entry precondition: S >= $0D (body S >= $07 + dispatcher net cost 6).
; Below that precondition behavior is undefined (caller responsibility).
; MPR1 = work RAM ($F8) is a caller precondition; MPR7 stays bank0.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_43
FAR_SLOT  = $43
FAR_BANK  = 4        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C200    ; body entry in the MPR6 window (spec/multibank_map.json)
FAR_RESULT_CARRY = 1 ; preserve body CLC/SEC result through dispatcher PLP
api_slot_43:
.include "far_call.inc"
