; Multibank dispatch trampoline for slot $47 (MA_ATNI, DEV ONLY / EXPERIMENTAL).
;
; BLOCKED_CAPACITY: staged instance, NOT wired into spec/multibank_map.json.
; The experimental profile's Bank0 OVERRIDES segment already ends exactly at
; the $E800 overlay floor ($E21A-$E800), so this 62-byte instance cannot be
; linked without an Owner-approved capacity source. See
; docs/research/slot-47-multibank-capacity-blocked.md.
;
; Planned wiring once unblocked: slot $47 -> bank 4 (MPR6), body at $C000.
; Body: tests/fixtures/mb47/slot_47_bank4.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Stack bound (derived from linked bytes, NOT inherited from $3F):
;   - far_call.inc net cost before the body JSR is 6 bytes (4 stack saves +
;     one balanced transient push + the 2-byte JSR return address).
;   - the $47 body pushes php only before its first non-push work (no TSX), so
;     its maximum push depth is 1: body_entry_min = $01.
;   - therefore dispatcher_entry_min = $01 + 6 = $07 and the caller needs
;     SP >= $09 before the public JSR (2-byte caller return address + $07).
;   - the direct single-bank body contract (caller SP >= $06) is unchanged and
;     is not a dispatcher bound.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_47
FAR_SLOT  = $47
FAR_BANK  = 4        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (planned map entry)
api_slot_47:
.include "far_call.inc"
