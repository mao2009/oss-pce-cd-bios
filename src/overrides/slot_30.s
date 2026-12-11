; EX_SPRON - slot $30, candidate entry $E090 (Issue #48). DEV ROM only.
;
; Project-own routine, NOT the reference System Card EX_SPRON ABI (remains UNVERIFIED).
; Sets the HuC6270 sprite-display bit (CR R05, bit 6: SB) through the shared
; $2502/$2503 shadow family body in src/overrides/slot_33.s, which documents
; the full contract (shadow, sync responsibility, MPR0 window, stack, evidence).
; This head only selects the family selector X=0; X is saved by PHX and
; restored by PLX inside the shared body; P and A are saved here too.
;
;   in : nothing read (A/X/Y are not inputs).
;   ok : VDC CR low = shadow | $40 (SB set, every other bit kept); shadow
;        updated; CR high untouched; C=0; A/X/Y/MPRs and N/Z/V/D/I/T preserved.
;   reject (shadow not initialized): no VDC write and no RAM write outside the
;        call's own transient stack slots; C=1; A/X/Y/MPRs and other flags preserved.
;   stack: caller SP (before JSR) must be >= $06 (see slot_33.s; one extra saved
;        register versus the $2E/$2F/$32 single-body pattern).
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; Real-core evidence: tests/integration/geargrafx_dev_cr_family.py.
.setcpu "huc6280"
.segment "OVERRIDES"
.import cr_family_common
.export api_slot_30
api_slot_30:
    php                       ; save caller P
    pha                       ; save caller A
    phx                       ; save caller X (selector scratch below)
    ldx #$00                  ; family selector: 0 = $30 EX_SPRON
    jmp cr_family_common      ; shared body in slot_33.s (restores P/A/X)
