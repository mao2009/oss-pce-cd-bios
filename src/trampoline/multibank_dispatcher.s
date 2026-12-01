; Bank0 trampoline: far-call dispatcher for slot $3F (Issue #1021 multibank PoC).
; MPR7 stays bank0. MPR6 temporarily switched to bank1 ($C000-$DFFF).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_3F
api_slot_3F:
    php
    sei
    tma6
    sta $20FE
    lda #$01
    tam6
    jsr $C000
    lda $20FE
    tam6
    plp
    rts
