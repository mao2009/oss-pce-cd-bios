; CD_READ engine (slot $03) for the bank2 code+data unit. DEV ROM only (Issue #12, Round 44).
;
; Project-own DEV implementation, NOT the reference System Card CD_READ ABI (remains
; UNVERIFIED/UNKNOWN) and NOT DEV_CALLABLE (no owner approval). This routine implements
; only the caller-ledger modes the project has source descriptions for:
;   mode 0 (_dh=0): read _ax bytes from the absolute-LBA sector triple to local RAM _bx.
;   mode 3 (_dh=3): transfer _al sectors to MPR3 card-RAM bank _bl (8 KiB window at $6000).
; Every other mode ($FE/$FF VRAM, 1/2/4/5/6) fails closed with error 9 and no bus access.
; See docs/03-cd-read-contract.md for the full project-defined contract and non-claims.
;
; Transport: the same polled READ(6) sequence already measured on the pinned Geargrafx
; (src/cd_read_probe.s, src/cd_read_link.s): bus reset, select, command, DATA_IN, STATUS,
; MESSAGE_IN, bus free; IRQs masked; every wait bounded. No reference BIOS code used.
;
;   in : _al/$20F8, _ah/$20F9, _bl/$20FA, _bh/$20FB, _cl/$20FC, _ch/$20FD,
;        _dl/$20FE, _dh/$20FF (work RAM bank $F8, CPU $20F8-$20FF).
;   out: A = 0 success, nonzero project error code (below); N/Z from A;
;        C/V/T/D/I restored from the caller's P; X/Y preserved.
;   MPR: MPR0 and MPR3 restored; MPR1 must map work RAM ($F8) on entry (precondition).
;   RAM: ZP $2000-$201A is transient scratch (clobbered); arguments are only read.
;   stack: caller SP before the JSR must be >= $0C; every path is balanced.
;
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "CODE"
.export cd_read_engine

; --- CD-ROM2 I/O (MPR0 = $FF maps hardware at $0000-$1FFF) ---
CD_STATUS = $1800
CD_DATA   = $1801
CD_ACK    = $1802
CD_RESET  = $1804

; --- caller argument block (work RAM via MPR1) ---
ARG_AL = $20F8
ARG_AH = $20F9
ARG_BL = $20FA
ARG_BH = $20FB
ARG_CL = $20FC
ARG_CH = $20FD
ARG_DL = $20FE
ARG_DH = $20FF

; --- zero-page scratch (CPU $2000-$201A) plus the CDB at $201D-$2022; documented as clobbered ---
tmo0  = $00
tmo1  = $01
tmo2  = $02
ptr   = $04
ptr1  = $05
store = $06
store1 = $07
remain = $08
remain1 = $09
sctr   = $0A
wmask = $0B
want  = $0C
last  = $0D
alt   = $0E
errcode = $0F
lba0  = $10
lba1  = $11
lba2  = $12
db    = $13
scsi  = $14
msg   = $15
cdb   = $201D           ; 6-byte READ(6) CDB at absolute $201D-$2022 (see the scratch note)

SCSI_REQ  = $40
PH_MASK   = $F8
PH_FREE   = $00
PH_COMMAND = $D0
PH_DATA_IN = $C8
PH_STATUS  = $D8
PH_MSG_IN  = $F8
TMO_HI    = 8

MPR3_WINDOW = $6000
SECTOR_BYTES = 2048

; Writable MPR3 destination banks: Super CD card RAM. docs/system-card-rom.md
; lists CD RAM at banks $80-$87 and the 192 KiB Super CD expansion at $68-$7F;
; docs/635-public-ipl-format.md shows the IPL loader mapping MPR2..6 to $80..$87.
; Everything else in this image (ROM/file banks, BRAM, work RAM, I/O) is not the
; Super CD RAM window.
CARD_RAM_FIRST = $68
CARD_RAM_LAST  = $87


cd_read_engine:
    php
    phx
    phy
    tma #$01
    pha                  ; save caller MPR0
    tma #$08
    pha                  ; save caller MPR3
    sei
    cld
    lda #$FF
    tam #$01             ; MPR0 = hardware I/O
    lda #$FF
    sta alt              ; no early-abort phase yet
    lda ARG_DH
    cmp #$00
    bne :+
    jmp @mode0
:
    cmp #$03
    beq :+
    jmp @bad
:
    ; --- mode 3: bank transfer, _al sectors (1..4 fit the 8 KiB MPR3 window) ---
    lda ARG_AL
    bne :+
    jmp @bad
:
    cmp #5
    bcc :+
    jmp @bad
:
    sta sctr
    asl a
    asl a
    asl a                ; sectors * 256 -> high byte of byte count
    sta store1
    lda #0
    sta store
    lda #<MPR3_WINDOW
    sta ptr
    lda #>MPR3_WINDOW
    sta ptr1
    lda ARG_BL
    ; Only card RAM is a writable mode-3 destination (docs/03-cd-read-contract.md):
    ; CD RAM banks $80-$87 and the Super CD expansion banks $68-$7F. Refuse every
    ; other bank before any CD bus access: ROM/file banks (including our own bank0
    ; and engine bank 2), BRAM, work RAM/stack and the I/O page are not writable
    ; card RAM, and a "successful" transfer into them would be a false success.
    cmp #CARD_RAM_FIRST
    bcc @bank_bad
    cmp #CARD_RAM_LAST+1
    bcs @bank_bad
    tam #$08             ; MPR3 = destination bank
    jmp @lba
@bank_bad:
    jmp @bad
@mode0:
    ; --- mode 0: _ax bytes to local RAM _bx ---
    lda ARG_AH
    sta store1
    lda ARG_AL
    sta store
    ora store1
    bne :+
    jmp @success
:         ; 0 bytes: defined no-op success, no bus access
    lda ARG_BH
    cmp #$22             ; destination must stay clear of ZP, args and the $2100 stack page
    bcs :+
    jmp @bad
:
    clc
    lda ARG_BL
    adc store
    tax
    lda ARG_BH
    adc store1
    bcc :+
    jmp @bad
:
    cmp #$40
    bcs :+
    jmp @dest_ok
:
    beq :+
    jmp @bad
:
    cpx #0
    beq :+
    jmp @bad
:
@dest_ok:
    lda ARG_BL
    sta ptr
    lda ARG_BH
    sta ptr1
    ; sectors = (_ax + 2047) >> 11 = ceil(_ax / 2048)
    clc
    lda store
    adc #$FF
    sta remain
    lda store1
    adc #$07
    sta remain1
    ldx #11
@shr:
    lsr remain1
    ror remain
    dex
    bne @shr
    lda remain
    sta sctr
    bne :+
    jmp @bad
:
@lba:
    ; absolute 21-bit LBA = _cl:_ch:_dl (project-defined, same discipline as the
    ; measured READ(6) path); reject values that do not fit READ(6).
    lda ARG_CL
    cmp #$20
    bcc :+
    jmp @bad
:
    sta lba2
    lda ARG_CH
    sta lba1
    lda ARG_DL
    sta lba0
    ; READ(6) CDB
    lda #$08
    sta cdb
    lda lba2
    and #$1F
    sta cdb+1
    lda lba1
    sta cdb+2
    lda lba0
    sta cdb+3
    lda sctr
    sta cdb+4
    lda #$00
    sta cdb+5
    ; total bytes the drive will send = sctr * 2048
    lda sctr
    asl a
    asl a
    asl a
    sta remain1
    lda #$00
    sta remain
    ; --- bus reset ---
    lda #$02
    sta CD_RESET
    jsr cr_delay
    lda #$00
    sta CD_RESET
    jsr cr_delay
    lda #PH_MASK
    sta wmask
    lda #PH_FREE
    sta want
    jsr cr_wait
    bcc @select
    lda #1
    jmp @fail
@select:
    lda #$81
    sta CD_DATA
    sta CD_STATUS
    lda #PH_MASK
    sta wmask
    lda #PH_COMMAND
    sta want
    jsr cr_wait
    bcc @send
    lda #2
    jmp @fail
@send:
    ldy #0
@cmd:
    lda #PH_MASK
    sta wmask
    lda #PH_COMMAND
    sta want
    jsr cr_wait
    bcc @put
    lda #3
    jmp @fail
@put:
    lda cdb,y
    sta CD_DATA
    jsr cr_ack
    bcc @next
    lda #10
    jmp @fail
@next:
    iny
    cpy #6
    bne @cmd
    ; --- data transfer ---
@data:
    lda #PH_MASK
    sta wmask
    lda #PH_DATA_IN
    sta want
    lda #PH_STATUS
    sta alt
    jsr cr_wait
    bcc @take
    lda last
    and #PH_MASK
    cmp #PH_STATUS
    beq @premature
    lda #4
    jmp @fail
@premature:
    lda #5
    jmp @fail
@take:
    lda CD_DATA
    sta db
    lda store
    ora store1
    beq @nostore
    lda db
    sta (ptr)
    inc ptr
    bne @inc1
    inc ptr1
@inc1:
    lda store
    ora store1
    beq @nostore         ; store counter already zero: never wrap it
    lda store
    bne @decl
    dec store1
@decl:
    dec store
@nostore:
    jsr cr_ack
    bcc @more
    lda #10
    jmp @fail
@more:
    lda remain
    bne @rlo
    dec remain1
@rlo:
    dec remain
    lda remain
    ora remain1
    bne @data
    ; --- tail: STATUS, MESSAGE_IN, bus free ---
    lda #PH_MASK
    sta wmask
    lda #PH_STATUS
    sta want
    jsr cr_wait
    bcs @tail_tmo
    lda CD_DATA
    sta scsi
    jsr cr_ack
    bcs @tail_tmo
    lda #PH_MASK
    sta wmask
    lda #PH_MSG_IN
    sta want
    jsr cr_wait
    bcs @tail_tmo
    lda CD_DATA
    sta msg
    jsr cr_ack
    bcs @tail_tmo
    lda #PH_MASK
    sta wmask
    lda #PH_FREE
    sta want
    jsr cr_wait
    bcs @tail_tmo
    lda scsi
    ora msg
    bne :+
    jmp @success
:
    lda #6
    jmp @fail
@tail_tmo:
    lda #7
    jmp @fail
@bad:
    lda #9
@fail:
    sta errcode
    jmp @exit
@success:
    lda #$00
    sta errcode
@exit:
    pla
    tam #$08             ; restore MPR3
    pla
    tam #$01             ; restore MPR0
    ply
    plx
    plp
    lda errcode
    ora #$00             ; N/Z from the result; C/V/T/D/I stay the caller's
    rts

; Bounded poll of $1800: (status & wmask) == want. C clear = reached, C set = timeout.
; `alt` (one-shot, reset to $FF on return) names a phase that aborts the wait early.
cr_wait:
    lda #0
    sta tmo0
    sta tmo1
    lda #TMO_HI
    sta tmo2
@poll:
    lda CD_STATUS
    sta last
    and wmask
    cmp want
    beq @reached
    cmp alt
    beq @timeout
    lda tmo0
    bne @d0
    lda tmo1
    bne @d1
    lda tmo2
    beq @timeout
    dec tmo2
@d1:
    dec tmo1
@d0:
    dec tmo0
    bra @poll
@reached:
    lda #$FF
    sta alt
    clc
    rts
@timeout:
    lda #$FF
    sta alt
    sec
    rts

; Manual REQ/ACK handshake: ACK on, wait REQ low, ACK off. C set = REQ never dropped.
cr_ack:
    lda #$80
    sta CD_ACK
    lda #SCSI_REQ
    sta wmask
    lda #0
    sta want
    jsr cr_wait
    lda #$00             ; LDA/STA keep the carry from cr_wait
    sta CD_ACK
    rts

cr_delay:
    ldy #$20
@outer:
    ldx #0
@inner:
    dex
    bne @inner
    dey
    bne @outer
    rts

; CD_BASE DEV body (slot $02) in bank2 CBASE segment (Round 48 lane B).
; Project-defined contract CD_BASE_DEV_V1. NOT reference ABI.
; Preconditions (enforced by caller/wrapper contract, not checked here):
; valid stack in work RAM and MPR1 = work RAM window for the $2400 state
; writes. Entry PHP/PHX/PHY push before any validation; see slot_02.s.
.setcpu "huc6280"
.segment "CBASE"
.export cd_base_entry

TOC_RES   = $3F60
TOC_STATE = TOC_RES + 0
TOC_LBA   = TOC_RES + 4
ST_HI     = $2400
ST_MID    = $2401
ST_LO     = $2402
ST_MAGIC  = $240B
ST_VALID  = $240C
MAGIC     = $A5
ERR_NO_TOC = $82
ERR_RANGE  = $83

cd_base_entry:
    php
    phx
    phy
    lda TOC_STATE
    bne @err_toc
    lda TOC_LBA+2
    cmp #$20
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
    ora #$00
    beq @ok
    sec
    rts
@ok:
    clc
    rts

; BM_FILES DEV body (slot $1D) in bank2 BMFILES segment (Round 64).
; Project-defined contract BM_FILES_DEV_V1. NOT reference ABI (genuine
; $1D semantics UNKNOWN/BLOCKED, Issue #39). DEV ONLY, NOT DEV_CALLABLE.
; Entry via bank0 wrapper src/overrides/slot_1D.s (MPR6=bank2, JSR $C900).
; Preconditions (caller obligations): T=0, valid stack in work RAM under
; MPR1=$F8. Entry PHP/PHA/PHX/PHY push before any validation.
; Inputs: buffer pointer lo/hi in $20FA/$20FB ($2000-$3FFF), set by
; caller before JSR (X/Y are entry-transformed by the wrapper and are
; preserved but carry no input meaning). Scratch: zp $F0-$F7 and
; $20FA/$20FB. Read-only: no BRAM/MMIO writes. See slot_1D.s header and
; docs/research/r64-bram-1d-dev-contract.md for the full contract.
.setcpu "huc6280"
.segment "BMFILES"
.export bm_files_dev_entry

DEV_BM_BAD_MAGIC = $01
DEV_BM_CORRUPT   = $02
DEV_BM_BAD_BUF   = $03

ZP_PTR_LO  = $F0
ZP_PTR_HI  = $F1
ZP_DST_LO  = $F2
ZP_DST_HI  = $F3
ZP_COUNT   = $F4
ZP_LEFT    = $F5
ZP_TMP     = $F6
ZP_TMP_HI  = $F7
AB_BUF_LO  = $20FA
AB_BUF_HI  = $20FB

bm_files_dev_entry:
    php
    pha
    phx
    phy
    tma #$10
    pha
    sei
    cld                   ; CR64-03: decimal mode off for ADC arithmetic
    lda #$F7
    tam #$10
    lda AB_BUF_HI
    cmp #$22
    bcs @buf_lo_ok
    jmp @err3
@buf_lo_ok:
    cmp #$40
    bcc @buf_hi_ok
    jmp @err3
@buf_hi_ok:
    lda $8000
    cmp #$48
    beq @magic1_ok
    jmp @err1
@magic1_ok:
    lda $8001
    cmp #$55
    beq @magic2_ok
    jmp @err1
@magic2_ok:
    lda $8002
    cmp #$42
    beq @magic3_ok
    jmp @err1
@magic3_ok:
    lda $8003
    cmp #$4D
    beq @magic4_ok
    jmp @err1
@magic4_ok:
    lda $8004
    cmp #$00
    beq @magic5_ok
    jmp @err1
@magic5_ok:
    lda $8005
    cmp #$A0
    beq @magic6_ok
    jmp @err1
@magic6_ok:
    lda $8006
    cmp #$10
    beq @magic7_ok
    jmp @err1
@magic7_ok:
    lda $8007
    cmp #$80
    beq @magic8_ok
    jmp @err1
@magic8_ok:
    lda #$08
    sta ZP_PTR_LO
    lda #$80
    sta ZP_PTR_HI
    lda #$00
    sta ZP_COUNT
@pass1:
    lda ZP_PTR_HI
    cmp #$88
    bcc @bounds_ok
    jmp @err2
@bounds_ok:
    ldy #$00
    lda (ZP_PTR_LO),Y
    beq @pass1_done
    lda ZP_PTR_HI
    cmp #$87
    bcc @entry_ok
    bne @entry_bad
    lda ZP_PTR_LO
    cmp #$F3
    bcc @entry_ok
@entry_bad:
    jmp @err2
@entry_ok:
    ldy #$01
@name_scan:
    lda (ZP_PTR_LO),Y
    beq @name_ok
    iny
    cpy #$0C
    bne @name_scan
    jmp @err2
@name_ok:
    inc ZP_COUNT
    lda ZP_PTR_LO
    clc
    adc #14
    sta ZP_PTR_LO
    lda ZP_PTR_HI
    adc #$00
    sta ZP_PTR_HI
    bra @pass1
@pass1_done:
    lda #$00
    sta ZP_TMP
    sta ZP_TMP_HI
    ldx ZP_COUNT
    beq @needed_done
@needed_loop:
    lda ZP_TMP
    clc
    adc #14
    sta ZP_TMP
    lda ZP_TMP_HI
    adc #$00
    sta ZP_TMP_HI
    dex
    bne @needed_loop
@needed_done:
    lda AB_BUF_LO
    clc
    adc ZP_TMP
    sta ZP_TMP
    lda AB_BUF_HI
    adc ZP_TMP_HI
    sta ZP_TMP_HI
    cmp #$3F
    bcc @capacity_ok
    bne @cap_bad
    lda ZP_TMP
    cmp #$61
    bcc @capacity_ok
@cap_bad:
    jmp @err3
@capacity_ok:
    ; CR65-01: reject overlap with CD state $2400-$240F (end in ZP_TMP/HI)
    lda AB_BUF_HI
    cmp #$24
    bcs @cd_hi24
    lda ZP_TMP_HI
    cmp #$24
    bcc @cd_ok
    bne @cd_bad
    lda ZP_TMP
    beq @cd_ok
    bra @cd_bad
@cd_hi24:
    bne @cd_ok
    lda AB_BUF_LO
    cmp #$10
    bcs @cd_ok
@cd_bad:
    jmp @err3
@cd_ok:
    lda AB_BUF_LO
    sta ZP_DST_LO
    lda AB_BUF_HI
    sta ZP_DST_HI
    lda ZP_COUNT
    sta ZP_LEFT
    lda #$08
    sta ZP_PTR_LO
    lda #$80
    sta ZP_PTR_HI
@pass2:
    lda ZP_LEFT
    beq @success
    ldy #$00
@copy_loop:
    lda (ZP_PTR_LO),Y
    sta (ZP_DST_LO),Y
    iny
    cpy #14
    bne @copy_loop
    lda ZP_PTR_LO
    clc
    adc #14
    sta ZP_PTR_LO
    lda ZP_PTR_HI
    adc #$00
    sta ZP_PTR_HI
    lda ZP_DST_LO
    clc
    adc #14
    sta ZP_DST_LO
    lda ZP_DST_HI
    adc #$00
    sta ZP_DST_HI
    dec ZP_LEFT
    bra @pass2
@success:
    lda ZP_COUNT
    sta $1D                   ; count out via zp $1D (wrapper reads it)
    pla
    tam #$10
    ply
    plx
    pla
    plp
    lda #$00
    clc
    ora #$00
    rts
@err1:
    lda #DEV_BM_BAD_MAGIC
    bra @fail
@err2:
    lda #DEV_BM_CORRUPT
    bra @fail
@err3:
    lda #DEV_BM_BAD_BUF
@fail:
    sta ZP_TMP
    pla
    tam #$10
    ply
    plx
    pla
    plp
    lda ZP_TMP
    sec
    ora #$00
    rts
