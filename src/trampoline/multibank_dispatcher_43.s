; Multibank dispatch trampoline for slot $43 (MA_DIV16U, DEV ONLY / EXPERIMENTAL).
; Wires the map: slot $43 -> bank 6 (MPR6), body at $C0D9.
; Body: src/bank6/slot_43_bank6.s
; Shared tail: div16u_finish stays in bank0 (src/overrides/slot_43.s); MPR7 is
; never switched, so the body's tail JMP resolves in bank0.
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;
; Dispatcher-entry precondition: S >= $0D (body S >= $07 + dispatcher net 6);
; caller SP >= $0F after pushing the two divisor bytes and before the public JSR
; (>= $11 before them). MPR6 is saved/restored by the shared far_call.inc.
; Y passes through, A/X are the body's.
;
; FAR_RESULT_P: the body's C/V/N/Z result flags are delivered to the caller
; while the caller's I is preserved (the MPR6 window runs with I=1).
;
; FAR_SP_GUARD enables the parameterized runtime caller-SP guard in
; far_call.inc; FAR_SP_MIN = $0F is this API's caller-SP floor
; (= dispatcher entry min $0D + the caller's 2-byte JSR). The default
; FAR_SP_MAX = $FF is the wrap threshold: the caller pushes only the two
; divisor bytes, so no multi-byte operand block can cross the stack page.
; The guard rejects caller_SP < $0F (or the wrapped $00-$03) before the MPR6
; save/switch, with a balanced stub: C = 1 (auxiliary), A/X/Y and every other
; P bit are the caller's.
;
; IRQ: `sei` follows the entry `php`, so the guard, the MPR6 switch, the body
; and the MPR6 restore run masked; the final `plp` restores caller I and only
; `rts` follows. T=0, I=1 is the verified domain; T=1 entry and IRQ reentrancy
; remain UNVERIFIED (#1024).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_43
FAR_SLOT  = $43
FAR_BANK  = 6        ; physical bank selected in MPR6 ($C000-$DFFF window)
FAR_ENTRY = $C0D9    ; body entry in the MPR6 window (spec/multibank_map_dev.json; after $41/$4F)
FAR_RESULT_P = 1     ; deliver body C/V/N/Z while keeping caller I
FAR_SP_GUARD = 1     ; #1233 runtime caller-SP guard
FAR_SP_MIN = $0F     ; caller-SP floor = dispatcher entry min $0D + JSR 2
api_slot_43:
.include "far_call.inc"
