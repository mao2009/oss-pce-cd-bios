; BM_FILES — slot $1D, candidate entry $E057. DEV ROM only (Round 64).
;
; Bank0 wrapper for the project-own DEV BM_FILES body in bank2
; (src/bank2/code_cd_read.s, BMFILES segment at $C900). This is NOT the
; reference System Card BM_FILES ABI (remains UNVERIFIED/UNKNOWN, Issue
; #39) and NOT DEV_CALLABLE (no owner approval). ABI UNVERIFIED,
; release_eligible false. Contract: BM_FILES_DEV_V1 (project-defined,
; see docs/research/r64-bram-1d-dev-contract.md).
;
; Follows the slot_03 wrapper pattern (bank2 signature check, MPR6
; save/restore on the stack, error 9 when bank2 is absent padding).
; Body exit convention (BM_FILES_DEV_V1): A=0 + count in zp $1D +
; C=0 on success; A=error code (1..3) + C=1 on failure. The wrapper
; preserves that C signal and the count across its own restore:
;   success: A = entry count (zp $1D), C=0, N/Z from A
;   failure: A = error code (1 bad magic, 2 corrupt, 3 bad buffer),
;            C=1, N/Z from A; bank absent: A=9, C=1
; X/Y preserved (body saves them; wrapper MPR6 save is stack-based).
; Preconditions: T=0, valid stack in work RAM under MPR1=$F8. Scratch:
; zp $1C/$1D (wrapper) and $F0-$F7 + $20FA/$20FB (body), documented.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_1D

BM_FILES_BANK  = 2
BM_FILES_ENTRY = $C900
BM_FILES_DATA  = $D000
ERR_BANK_ABSENT = 9

rcsave = $1C
countsave = $1D

api_slot_1D:
    php
    tma #$40
    pha
    sei
    lda #BM_FILES_BANK
    tam #$40
    lda BM_FILES_DATA
    cmp #$5A
    bne @absent
    jsr BM_FILES_ENTRY
    sta rcsave
    pla
    tam #$40
    plp
    lda rcsave
    bne @err
    clc
    lda countsave
    ora #$00
    rts
@err:
    sec
    ora #$00
    rts
@absent:
    pla
    tam #$40
    plp
    lda #ERR_BANK_ABSENT
    sec
    ora #$00
    rts
