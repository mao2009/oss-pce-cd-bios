; Logo display call wrapper (Issue #1248), bank0 side. UNLINKED / DEV ONLY.
;
; The only part that must live in bank0: save MPR6, switch it to the logo data
; bank, call the fixed data-bank window start ($C000), restore MPR6 and return.
; The data bank is entered at $C000 exactly like an API body, so no cross-bank
; import is needed (bank0 and the data bank are separate ld65 links).
;
; Contract:
;   in : nothing read. Caller SP before JSR must be >= $0E (see the main
;        routine in src/bank7/code_logo_display.s); MPR1 = $F8.
;   out: A, X, Y, P, SP, MPR0 and MPR6 preserved. VDC/VCE state is changed by
;        the callee as documented there.
;   G5 / LOGO_DATA_PRESENT = 0: plain RTS, no MPR switch and no VDC/VCE access
;        (G5 images have $FF padding in every non-bank0 bank).
;   IRQ/NMI: SEI covers the MPR6 switch window; PLP restores the caller I.
; ABI UNVERIFIED; not linked into any ROM by this unit.
.setcpu "huc6280"
.include "logo_display.inc"

.segment "LOGO_CALL"
.export logo_display_call

logo_display_call:
.if LOGO_DATA_PRESENT
    php
    pha
    tma #$40                  ; A = MPR6
    pha
    sei
    lda #LOGO_DATA_BANK
    tam #$40                  ; MPR6 = logo data bank ($C000-$DFFF)
    jsr $C000                 ; logo_display_main is linked at the window start
    pla
    tam #$40                  ; restore MPR6 before returning
    pla
    plp
.endif
    rts
