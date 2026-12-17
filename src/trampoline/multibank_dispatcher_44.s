; Multibank dispatch trampoline for slot $44 (MA_SQRT, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $44 -> bank 5 (MPR6), body at $C000.
; Body: src/bank5/slot_44_bank5.s
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Caller-SP boundary (#1233). Normal call: caller JSR (2) + dispatcher net 6
; + body php (1) = 9 bytes, so the normal deepest S = caller_SP - 9.
;   precondition  caller SP >= $09 before the public JSR
;                 (dispatcher entry S >= $07 = body_entry_min $01 + 6)
;   $09           normal no-wrap floor / NO-INTERRUPT floor only: a 3-byte
;                 NMI entry frame writes $00,$FF,$FE above caller SP
;   $0A           NMI entry writes $01,$00,$FF (one byte above caller SP)
;   $0B           NMI-ENTRY-ONLY boundary: entry writes $02,$01,$00, nothing
;                 above caller SP, but S ends at $FF so the NMI handler's own
;                 pushes still overwrite above caller SP -- NOT wrap-free
;   $0C           combined normal+NMI-entry NO-WRAP floor (entry ends S=$00)
;   >= $0D        entry stays below caller SP; handler use still UNSETTLED
; The NMI handler's own additional stack use is UNSETTLED at every value.
; NMI facts kept separate: (a) the pinned Geargrafx core has no NMI execution
; path (NOT_APPLICABLE as a path, not a safety proof); (b) real-hardware NMI
; is UNKNOWN; (c) $34's "NMI assumed absent" note is $34's own DEV assumption,
; never reused as a $44 contract; (d) $44 DEV call condition is Owner-approved
; but DEV-limited: caller SP >= $09, T=0, I=1 and NMI absent across the call.
; $0B is the NMI-ENTRY-ONLY boundary, $0C the combined normal+NMI-entry
; no-wrap floor, and the NMI handler's own stack use is UNSETTLED. This is NOT
; a genuine ABI VERIFIED, DEV_CALLABLE or release approval. Real-hardware NMI
; stays UNKNOWN and T=1 entry / IRQ-NMI reentry stay UNVERIFIED (#1024).
;
; IRQ: `sei` follows the entry `php`, so the guard, the MPR6 switch, the body
; and the MPR6 restore run masked; the final `plp` restores caller I and only
; `rts` follows. For I=0 callers the exposed regions are before `sei` and
; after that PLP (S = caller_SP-2: the two stashed result bytes stay below) --
; both outside this file's protection, and both keep a
; 3-byte IRQ entry frame below caller SP at caller SP >= $09. Verified domain
; is T=0, I=1; T=1 entry and IRQ reentrancy remain UNVERIFIED (#1024).
;
; #1233: FAR_SP_GUARD enables a runtime caller-SP guard in far_call.inc. It
; runs before the MPR6 save/switch and rejects caller_SP < $09, with no MPR
; write. The $09 floor is unchanged; the guard makes it enforced instead of
; assumed.
;
; Reject C (#1233): on reject the body does not run; A/X/Y and every other P
; bit are the caller's and C=1. C is AUXILIARY only -- the normal path also
; restores caller P (C included), so C=1 cannot distinguish a reject from a
; success for a caller that entered with C=1. $04-$08 reject safely; $00-$03
; are out of contract with no live-stack guarantee (only the return contract
; is asserted). Out-of-contract returns (reject or caller_SP < $09) must never
; be used as sqrt results.
; Evidence limits: the real-core run observes the FINAL MPR6 value only; the
; actual switch to the body bank is proven by the static verifier + host
; model. P preservation is structural (PHP/PLP); the pinned core's PLP is
; partial, so P values after the call are evidence only.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_44
FAR_SLOT  = $44
FAR_BANK  = 5        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C000    ; body entry in the MPR6 window (spec/multibank_map.json)
FAR_SP_GUARD = 1     ; #1233 runtime caller-SP guard
FAR_SP_MIN = $09     ; caller-SP floor = dispatcher entry min $07 + JSR 2
api_slot_44:
.include "far_call.inc"
