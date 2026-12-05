; Multibank dispatch trampoline for slot $34 (EX_DMAMOD, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $34 -> bank 2 (MPR6), body at $C000.
; Body: src/bank2/slot_34_bank2.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Provenance: project-own algorithm lineage from PR #1011 (Issue #62);
; no reference BIOS/System Card ROM bytes copied. S>=0x0A dispatcher
; entry precondition (body S>=4 + dispatcher 6); below precondition is
; out of contract and behavior is undefined (caller responsibility).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_34
FAR_SLOT  = $34
FAR_BANK  = 2        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
FAR_RESULT_CARRY = 1 ; R2-01: preserve body CLC/SEC result through dispatcher PLP
api_slot_34:
.include "far_call.inc"
