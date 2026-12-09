; EXPERIMENTAL DEV-ONLY CD exec RAM-load linkage V1 (Issue #241).
; NOT a compatible System Card BIOS. NOT the genuine CD exec ($05) ABI. NOT release eligible.
; NOT a BIOS slot/vector entry: a ROM-resident BOOT helper called by direct JSR.
; It performs NO PC transfer and installs NO jump table (Issue #243 is out of scope).
;
; This file adds only the RAM-load linkage on top of the verified one-sector transfer
; path CD_READ_LINK_V1 (src/cd_read_link.s): destination/length/media validation, then
; the CD_READ link, then a staged copy of exactly one 2048-byte sector from the link
; staging buffer $2800 to the validated destination. The SCSI protocol, error and
; timeout contract are the CD_READ_LINK_V1 ones; this file does not re-implement them.
;
; EXPERIMENTAL contract CD_RAM_LOAD_LINK_V1 (synthetic media only, pinned core only):
;   Entry: JSR cd_ram_load_entry (direct JSR by address; NOT slot $05). RTS returns.
;   Preconditions: identical to CD_READ_LINK_V1 - MPR1=$F8 (work RAM $2000-$3FFF),
;     stack in work RAM, IRQs masked by the caller, MPRs already EXPECTED_MPR. No TAM.
;   Inputs (work RAM, read-only, preserved):
;     $20F8/$20F9 destination start LO/HI (16-bit work-RAM address)
;     $20FA/$20FB requested length LO/HI (must be exactly 2048 = one sector)
;     $20FC media flag (0 = no media; nonzero = media present)
;     plus the CD_READ_LINK_V1 inputs $2400-$2404 and $20F2-$20F7, delegated unchanged.
;   Validation, in this order and BEFORE any $1800 access or transport call:
;     media flag = 0                          -> NO_MEDIA   $65
;     length != $0800                         -> INVALID_LEN $67
;     destination outside [$3000, $3800]      -> INVALID_DEST $66
;         (allowed start range: the 2048-byte sector must fit in $3000-$3FFF)
;   RL_STAGE is this wrapper's OWN progress stage, never the CD_READ link stage:
;     1 = entered/validating, 2 = CD_READ transport called, 3 = copying, 4 = done.
;   Valid input: JSR cd_read_link_entry (CD_READ_LINK_V1 transport/error contract).
;     link error -> RL_CODE = A (the link code); RL_BYTES/RL_BYTES_HI/RL_SCSI/RL_MSG/
;                   RL_LAST are copied from LINK_RES; RL_STAGE stays 2 (it is not
;                   copied from the link); nothing is copied to the destination.
;     link success -> copy exactly 2048 bytes $2800-$2FFF to [dest, dest+2048).
;                   dest >= $3000, so source and destination never overlap.
;   Returns: A=code, C=0/Z=1 on success, C=1/Z=0 on error (N=bit7 of A).
;     X/Y/MPRs preserved (no TAM, no TXS, no I/O mapping change); I/D/V/T preserved
;     (PLP restore, only C/Z/N change); SP balanced (4 pushes/4 pulls on every path,
;     plus the inner JSR to the link).
;   Side effects: RL_RES $2330-$233A updated on every call. On valid media the link
;     writes $2800-$2FFF and LINK_RES $2320-$2329; on full success [dest, dest+2048)
;     is written. No $1800 access, no CDB write and no destination write on a
;     NO_MEDIA / INVALID_LEN / INVALID_DEST / CD_READ refusal path.
;   ZP scratch: this linkage owns exactly ZP $12-$16 (physical work RAM $2012-$2016):
;     cp_src $12-$13, cp_dst $14-$15, cp_pages $16. It writes them only on the copy
;     path (link success); the values are NOT preserved. CD_READ_LINK_V1 owns $00-$11,
;     the stack page is $2100-$21FF, the probe mailbox is $3F00, and the result blocks
;     are $2320-$233A, so none of those overlap $12-$16; no other BOOT source or IPL
;     loader uses $12-$16. CD exec ABI reservations are UNKNOWN and not claimed.
;   Unconfirmed CD exec aspects (Lane B contract is not merged here): slot $05 entry
;     address, caller argument/return ABI, PC transfer on success, and entry MPR/IRQ/SP
;     state are UNKNOWN. This helper assumes none of them and claims none of them.
;
; Genuine ABI status: UNKNOWN/BLOCKED for every CD exec callee item
; (docs/cd-exec-contract-ledger.md). This file never claims VERIFIED, DEV_CALLABLE or
; compatibility. release_eligible=false.
.setcpu "huc6280"
.segment "BOOT"
.export cd_ram_load_entry
.import cd_read_link_entry

; --- experimental-only input placements (NOT confirmed CD exec ABI) ---
DEST_LO = $20F8
DEST_HI = $20F9
LEN_LO  = $20FA
LEN_HI  = $20FB
MEDIA   = $20FC

; --- CD_READ_LINK_V1 result block (read-only here) ---
LINK_RES   = $2320
LR_BYTES   = $2322
LR_BYTES_HI = $2323
LR_SCSI    = $2324
LR_MSG     = $2325
LR_LAST    = $2326

; --- this linkage's result block (11 bytes) ---
RL_RES      = $2330
RL_CODE     = $2330
RL_STAGE    = $2331
RL_BYTES    = $2332
RL_BYTES_HI = $2333
RL_SCSI     = $2334
RL_MSG      = $2335
RL_LAST     = $2336
RL_DEST_LO  = $2337
RL_DEST_HI  = $2338
RL_LEN_LO   = $2339
RL_LEN_HI   = $233A

; --- constants shared with tools/cd_ram_load_model.py ---
SECTOR_BYTES = 2048
STAGING      = $2800
ALLOWED_LO   = $3000
ALLOWED_HI   = $3800      ; inclusive start; dest+2048 must stay <= $4000

ERR_NO_MEDIA = $65
ERR_DEST     = $66
ERR_LEN      = $67

; --- RL_STAGE values: this wrapper's own progress stage (never the CD_READ stage) ---
STAGE_ENTERED   = $01
STAGE_TRANSPORT = $02
STAGE_COPY      = $03
STAGE_DONE      = $04

; --- ZP temps ($00-$11 are used by the probe/link; these are linkage-owned) ---
; cp_src $12-$13, cp_dst $14-$15, cp_pages $16 = work RAM $2012-$2016.
cp_src = $12
cp_dst = $14
cp_pages = $16

cd_ram_load_entry:
    php
    pha
    phx
    phy
    cld
    ; Result block in-progress marker; stage 1 = entered.
    lda #$FF
    sta RL_CODE
    lda #STAGE_ENTERED
    sta RL_STAGE
    lda #$00
    sta RL_BYTES
    sta RL_BYTES_HI
    sta RL_SCSI
    sta RL_MSG
    sta RL_LAST
    lda DEST_LO
    sta RL_DEST_LO
    lda DEST_HI
    sta RL_DEST_HI
    lda LEN_LO
    sta RL_LEN_LO
    lda LEN_HI
    sta RL_LEN_HI

    ; --- no-media: nothing below this point may run ---
    lda MEDIA
    bne @media_ok
    lda #ERR_NO_MEDIA
    bra @fail
@media_ok:
    ; --- length must be exactly one sector ---
    lda LEN_LO
    cmp #<SECTOR_BYTES
    bne @err_len
    lda LEN_HI
    cmp #>SECTOR_BYTES
    bne @err_len
    ; --- destination start in [$3000, $3800]; the sector must fit below $4000 ---
    lda DEST_HI
    cmp #>ALLOWED_LO
    bcc @err_dest
    cmp #>ALLOWED_HI
    bcc @dest_ok
    bne @err_dest            ; high byte above $38
    lda DEST_LO
    bne @err_dest            ; $38xx is allowed only at exactly $3800
    bra @dest_ok
@err_len:
    lda #ERR_LEN
    bra @fail
@err_dest:
    lda #ERR_DEST
@fail:
    sta RL_CODE
    ply
    plx
    pla
    plp
    lda RL_CODE
    sec
    rts

@dest_ok:
    lda #STAGE_TRANSPORT
    sta RL_STAGE
    jsr cd_read_link_entry
    bcc @link_ok
    ; --- CD_READ error: propagate the link code and its result fields ---
    sta RL_CODE
    lda LR_BYTES
    sta RL_BYTES
    lda LR_BYTES_HI
    sta RL_BYTES_HI
    lda LR_SCSI
    sta RL_SCSI
    lda LR_MSG
    sta RL_MSG
    lda LR_LAST
    sta RL_LAST
    ply
    plx
    pla
    plp
    lda RL_CODE
    sec
    rts

@link_ok:
    ; --- copy exactly one sector from the staging buffer to the destination ---
    lda #STAGE_COPY
    sta RL_STAGE
    lda #<STAGING
    sta cp_src
    lda #>STAGING
    sta cp_src+1
    lda DEST_LO
    sta cp_dst
    lda DEST_HI
    sta cp_dst+1
    lda #>SECTOR_BYTES
    sta cp_pages
@copy:
    ldy #$00
@page:
    lda (cp_src),y
    sta (cp_dst),y
    iny
    bne @page
    inc cp_src+1
    inc cp_dst+1
    dec cp_pages
    bne @copy
    lda #<SECTOR_BYTES
    sta RL_BYTES
    lda #>SECTOR_BYTES
    sta RL_BYTES_HI
    lda #STAGE_DONE
    sta RL_STAGE
    lda #$00
    sta RL_CODE
    ply
    plx
    pla
    plp
    lda #$00
    clc
    rts
