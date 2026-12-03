; Multibank dispatch trampoline for slot $34 (EX_DMAMOD, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $34 -> bank 2 (MPR6), body at $C000.
; Body: src/bank2/slot_34_bank2.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Provenance: design-intent from pceas-extracted System Card 3 disassembly
; crosswalk (issue #62); no System Card 3 ROM bytes copied. S>=0x0C dispatcher
; entry precondition.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_34
FAR_SLOT  = $34
FAR_BANK  = 2        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
api_slot_34:
.include "far_call.inc"
