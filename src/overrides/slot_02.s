; CD_BASE — slot $02, candidate entry $E006. DEV ROM only (Round 48 lane B).
;
; Bank0 wrapper for the project-own DEV CD_BASE body in bank2
; (src/bank2/code_cd_read.s, CBASE segment at $C800). This is NOT the
; reference System Card CD_BASE ABI (remains UNVERIFIED/UNKNOWN) and NOT
; DEV_CALLABLE (no owner approval). ABI UNVERIFIED, release_eligible false.
;
; Bank2 is either fully linked ($D000=$5A) or $FF padding; the single-byte
; signature check ($5A at $D000) distinguishes the two. When bank2 is absent
; the wrapper returns error 9 instead of executing padding.
;
; Required behavior shape (36 B measured):
;   php; phx; tma #$40; tax; sei; lda #2; tam #$40; lda $D000; cmp #$5A;
;   bne @absent; jsr $C800; @restore: pha; txa; tam #$40; pla; plx; plp;
;   cmp #$01; ora #$00; rts; @absent: lda #9; bra @restore
;
; PLP restores the caller's P, so the body's flags are rebuilt afterwards from
; A: CMP #$01 sets C=1 iff A>=1, ORA #$00 sets N/Z from A. The caller reads the
; same C/N/Z contract the body produced.
;
; The original MPR6 is held in X across the call (PHX/PLX preserve the caller's
; X); no RAM scratch and no stack-page assumption is used. The body contract
; requires X to be preserved, which the CD_BASE body does (PHX/PLX).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_02

CD_BASE_BANK  = 2
CD_BASE_ENTRY = $C800
CD_BASE_DATA  = $D000
CD_BASE_MAGIC = $5A
ERR_BANK_ABSENT = 9

api_slot_02:
    php
    phx
    tma #$40
    tax
    sei
    lda #CD_BASE_BANK
    tam #$40
    lda CD_BASE_DATA
    cmp #CD_BASE_MAGIC
    bne @absent
    jsr CD_BASE_ENTRY
@restore:
    pha
    txa
    tam #$40
    pla
    plx
    plp
    cmp #$01
    ora #$00
    rts
@absent:
    lda #ERR_BANK_ABSENT
    bra @restore
