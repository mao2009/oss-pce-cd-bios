; Multibank dispatch trampoline for slot $41 (MA_MUL16U, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $41 -> bank 6 (MPR6), body at $C000.
; Body: src/bank6/slot_41_bank6.s (shares mul16s_epilogue with slot $4F, bank6).
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Dispatcher-entry precondition: S >= $0A (body S >= $04 + dispatcher net 6);
; caller SP >= $0C after pushing the four operand bytes and before the public JSR.
; The body's 4 pushes reach S = $00 exactly at the floor, without wrapping.
; MPR6 is saved/restored by the shared far_call.inc; MPR7 is never touched.
; Y passes through, A/X are the body's, and the final PLP restores caller P.
;
; Caller-SP boundary (#1233, Owner rulings 4.A/5.A/6.A). Normal deepest
; S = caller_SP - 12 (caller JSR 2 + dispatcher net 6 + body 4 pushes), so a
; 3-byte NMI entry frame at the deepest point writes S, S-1, S-2:
;   $0C  normal no-interrupt floor only: entry writes $00,$FF,$FE (two bytes
;        above caller SP)
;   $0D  entry writes $01,$00,$FF (one byte above caller SP)
;   $0E  NMI-ENTRY-ONLY boundary: entry writes $02,$01,$00, nothing above
;        caller SP, but S ends at $FF so the handler's own pushes still
;        overwrite above caller SP -- NOT wrap-free
;   $0F  combined normal+NMI-entry NO-WRAP floor (entry ends S = $00)
;   >= $10 entry stays below caller SP; handler use still UNSETTLED
; The NMI handler's own additional stack use is UNSETTLED at every value.
; NMI facts kept separate: (a) the pinned Geargrafx core has no NMI execution
; path (NOT_APPLICABLE as a path, not a safety proof); (b) real-hardware NMI
; is UNKNOWN; (c) $34's "NMI assumed absent" note is $34's own DEV assumption.
; DEV call condition: caller SP >= $0C, T=0, I=1 and NMI absent across the call.
; This is NOT a genuine ABI VERIFIED, DEV_CALLABLE or release approval.
;
; IRQ: `sei` follows the entry `php`, so the guard, the MPR6 switch, the body
; and the MPR6 restore run masked; the final `plp` restores caller I and only
; `rts` follows. For I=0 callers the exposed regions are before `sei` and after
; that PLP (S = caller_SP-2: the two stashed result bytes stay below) -- both
; outside this file's protection. Verified domain is T=0, I=1; T=1 entry and
; IRQ reentrancy remain UNVERIFIED (#1024).
;
; FAR_SP_GUARD enables the parameterized runtime caller-SP guard in
; far_call.inc; FAR_SP_MIN = $0C is this API's caller-SP floor
; (= dispatcher entry min $0A + the caller's 2-byte JSR) and FAR_SP_MAX = $FB
; is its ceiling: the caller's four operand pushes start at caller_SP + 4, so
; above $FB they wrap through $00 and the 4-byte operand access can cross the
; $2100-$21FF stack page (Owner ruling: $FC-$FF rejected). The guard rejects
; caller_SP < $0C or > $FB before the MPR6 save/switch, with a balanced stub:
; C = 1 (auxiliary; the normal path also returns caller C), A/X/Y and every
; other P bit are the caller's. $08-$0B reject safely; $FC-$FF and the
; wrapped $00-$03 are rejected with only the return contract asserted (no
; live-stack guarantee).
; Evidence limits: the real-core run observes the FINAL MPR6 value only; the
; actual switch to the body bank is proven by the static verifier + host
; model. P preservation is structural (PHP/PLP); the pinned core's PLP is
; partial, so P values after the call are evidence only.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_41
FAR_SLOT  = $41
FAR_BANK  = 6        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map_dev.json)
FAR_SP_GUARD = 1     ; #1233 runtime caller-SP guard
FAR_SP_MIN = $0C     ; caller-SP floor = dispatcher entry min $0A + JSR 2
FAR_SP_MAX = $FB     ; caller-SP ceiling: 4-byte operand pushes must not wrap (Owner ruling)
api_slot_41:
.include "far_call.inc"
