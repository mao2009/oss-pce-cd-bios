; BM_FILES — slot $1D, candidate entry $E057. DEV ROM only (Round 64).
;
; Bank0 wrapper for the project-own DEV BM_FILES body in bank2
; (src/bank2/code_cd_read.s, BMFILES segment at $C900), following the
; slot_02 wrapper shape. This is NOT the reference System Card BM_FILES
; ABI (remains UNVERIFIED/UNKNOWN, Issue #39) and NOT DEV_CALLABLE.
; Contract: BM_FILES_DEV_V1 (project-defined, see
; docs/research/r64-bram-1d-dev-contract.md).
;
; Bank2 signature ($5A at $D000) distinguishes linked vs $FF padding;
; absent bank returns error 9 (C=1) via the shared restore. Body exit:
; A=0 + count in zp $1D + C=0 on success; A=error code (1..3) + C=1 on
; failure. The shared restore rebuilds C from A via CMP #$01 (success
; A=0 -> C=0; errors >=1 -> C=1) and loads the count on success.
; X/Y preserved by the body; caller MPR6 held in X across the call.
; Buffer pointer input: $20FA=lo, $20FB=hi, set by caller before JSR.
; Preconditions: T=0, valid stack in work RAM under MPR1=$F8. Body
; scratch zp $F0-$F7 + $20FA/$20FB (documented in the body header).
; Wrapper-sized to keep the MA_MUL16S trampoline diagnostic placeable
; below $E800 (see tests/integration/geargrafx_dev_mul16s.py).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_1D

BM_FILES_BANK  = 2
BM_FILES_ENTRY = $C900
BM_FILES_DATA  = $D000
ERR_BANK_ABSENT = 9

countsave = $1D

api_slot_1D:
    php
    phx
    tma #$40
    tax
    sei
    lda #BM_FILES_BANK
    tam #$40
    lda BM_FILES_DATA
    cmp #$5A
    bne @absent
    jsr BM_FILES_ENTRY
@restore:
    pha
    txa
    tam #$40
    pla
    plx
    plp
    cmp #$01
    bcs @done
    lda countsave
    ora #$00
@done:
    rts
@absent:
    lda #ERR_BANK_ABSENT
    bra @restore
