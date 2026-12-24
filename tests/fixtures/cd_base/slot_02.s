; CD_BASE ($02) PREPARED DEV FIXTURE -- NEVER LINKED INTO A ROM.
;
; Project-defined contract CD_BASE_DEV_V1 (docs/02-cd-base-dev-contract.md).
; NOT the reference System Card CD_BASE ABI (UNKNOWN). NOT DEV_CALLABLE.
; ABI UNVERIFIED, release_eligible: false.
;
; This file exists so the contract is executable and size-measurable. No
; src/overrides/slot_02.s exists and no build input references this fixture.
; Linking needs an Owner capacity decision (bank0 62 B reserve).
;
; in : none (X and Y preserved)
; out: A = $00, C = 0 on success (recbase0 seeded from the boot TOC INDEX 01);
;      A = $82, C = 1 when TOC_RES state != 0 (no selected data track);
;      A = $83, C = 1 when the LBA is outside the 21-bit READ(6) range.
;      N/Z reflect A; the caller's I/D/V/T come from PLP.
; precondition: MPR1 = $F8, T = 0, stack in work RAM.
; ram: $2400/$2401/$2402 recbase0 HI/MID/LO, $240B magic, $240C valid bits
;      (written only on success).
; hw : none (no CD/SCSI, VDC, PSG, joypad or BURAM access; no MPR write).
; stack: 2 transient bytes (PHX, PHY) below the JSR return address.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_02

TOC_RES   = $3F60
TOC_STATE = TOC_RES + 0
TOC_LBA   = TOC_RES + 4          ; low, middle, high (21-bit)
ST_HI     = $2400
ST_MID    = $2401
ST_LO     = $2402
ST_MAGIC  = $240B
ST_VALID  = $240C
MAGIC     = $A5
ERR_NO_TOC = $82
ERR_RANGE  = $83

api_slot_02:
    php
    phx
    phy
    lda TOC_STATE
    bne @err_toc
    lda TOC_LBA+2
    cmp #$20                    ; 21-bit READ(6) range: high byte < $20
    bcs @err_range
    sta ST_HI
    lda TOC_LBA+1
    sta ST_MID
    lda TOC_LBA
    sta ST_LO
    lda #MAGIC
    sta ST_MAGIC
    lda ST_VALID
    ora #$01
    sta ST_VALID
    lda #$00
    bra @done
@err_toc:
    lda #ERR_NO_TOC
    bra @done
@err_range:
    lda #ERR_RANGE
@done:
    ply
    plx
    plp
    ora #$00                    ; N/Z from A (T = 0 precondition)
    beq @ok
    sec
    rts
@ok:
    clc
    rts
