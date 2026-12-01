; Bank0 trampoline: far-call dispatcher for slot $3F (Issue #1021 multibank PoC).
; MPR7 stays bank0. MPR6 temporarily switched to bank1 ($C000-$DFFF).
; Precondition: S >= $08 at entry (stack pointer). The dispatcher's php + jsr $C000
; consume 3 bytes beyond the slot body's own 5 pushes, so S=$05..$07 would wrap.
; MPR6 is saved in Y (bank1 body preserves Y), so the CD-read input
; cell IN_DL/IN_BASE_HI/CBLK_LO is never clobbered.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
api_slot_3F:
    php
    sei
    tma6
    tay
    lda #$01
    tam6
    jsr $C000
    tya
    tam6
    plp
    rts
