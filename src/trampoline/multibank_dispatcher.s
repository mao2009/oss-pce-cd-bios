; Multibank dispatch trampoline for slot $3F (EX_GETFNT, DEV ONLY / EXPERIMENTAL).
; 6-byte NMI-safe MPR6 save/switch/restore shim (Refs #1020 lane B, Issue #1021).
; Dispatcher-entry precondition: S >= $0B (body S>=5 + dispatcher 6).
; Wires the PoC single-slot map: slot $3F -> bank 1 (MPR6), body at $C000.
; Body: src/bank1/slot_3F_bank1.s  (single assembled copy at $C000 in bank 1)
; Trampoline body: far_call.inc (shared template; FAR_BANK is the only param).
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Provenance: JSR trace on System Card 3 / 0x5BB66EF4 2026-04-27 (Issue #1021).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
FAR_SLOT  = $3F
FAR_BANK  = 1        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
api_slot_3F:
.include "far_call.inc"
