; Issue #144: firmware-side CD media-state observation point. DEVELOPMENT-ONLY; not a BIOS API, not CD_READ,
; not CD_BOOT. Called once from reset_entry (src/reset_entry.s built with -D CD_MEDIA_STATE).
; Basis: the READ(6) select/command/data/status sequence already run on the pinned Geargrafx by src/cd_read_probe.s
; (#5/#133, docs/cd-read-diagnostic.md); ms_wait_phase/ms_ack_byte are the same logic. No other SCSI command is sent:
; TEST UNIT READY answers GOOD with or without a disc in Geargrafx b49ae82a (source reading), and READ TOC ($DE)
; is unverified. Polling only; the I flag set by reset_entry stays set. Uses only MPR0 (I/O) and MPR1 (work RAM).
; Returns A = X = state; result block at $2300 (+0 state, +1 stage, +2/+3 bytes, +4 SCSI status, +5 message, +6 last $1800).
;   $01 MEDIA_SIGNATURE_OK  LBA 0 read, GOOD, user data starts with this project's synthetic-disc magic
;   $02 MEDIA_UNRECOGNISED  LBA 0 read, GOOD, magic absent (not a claim about real discs)
;   $03 NO_DATA             STATUS phase without DATA_IN, status GOOD, message 0 (Geargrafx no-disc answer)
;   $81..$8A                bus/timeout/status errors (never a media state); bus left as-is
.setcpu "huc6280"
.segment "BOOT"
.export cd_media_state, ms_select, ms_command_sent, ms_status, ms_done

CD_STATUS = $1800
CD_DATA   = $1801
CD_ACK    = $1802
CD_RESET  = $1804
SCSI_REQ  = $40
PH_MASK   = $F8
PH_FREE   = $00
PH_COMMAND = $D0
PH_DATA_IN = $C8
PH_STATUS  = $D8
PH_MSG_IN  = $F8
TMO_HI    = 8

tmo0 = $00
tmo1 = $01
tmo2 = $02
ptr    = $04
remain = $06
wmask  = $08
want   = $09
last   = $0A
alt    = $0B
; Result block address. Default $2300 (reset_entry path, #144). Issue #501 passes -D MS_RES=$3F40 so the
; DEV-only internal boot result never shares $2300 with the cd_load_exec result block.
.ifndef MS_RES
MS_RES = $2300
.endif
RES    = MS_RES
BUF    = $2800
BUF_PAGES = 8

cd_media_state:
    lda #$00
    ldx #$20
@ms_clear:
    sta RES-1,x
    dex
    bne @ms_clear
    lda #$FF
    sta RES
    sta alt
    lda #$00
    sta CD_ACK               ; ACK off and every CD IRQ enable off
    lda #<BUF
    sta ptr
    lda #>BUF
    sta ptr+1
    ldx #BUF_PAGES
    lda #$5A                 ; sentinel: stale RAM can never look like a sector
    ldy #0
@ms_fill:
    sta (ptr),y
    iny
    bne @ms_fill
    inc ptr+1
    dex
    bne @ms_fill
    lda #>BUF
    sta ptr+1
    lda #8                   ; 2048 bytes
    sta remain+1
    lda #0
    sta remain
    lda #1
    sta RES+1
    lda #$02
    sta CD_RESET
    jsr ms_delay
    lda #$00
    sta CD_RESET
    jsr ms_delay
    lda #PH_FREE
    jsr wait_full
    bcc @ms_selecting
    lda #$81
    jmp ms_finish
@ms_selecting:
    lda #2
    sta RES+1
    lda #$81
    sta CD_DATA
ms_select:
    sta CD_STATUS
    lda #PH_COMMAND
    jsr wait_full
    bcc @ms_send
    lda #$82
    jmp ms_finish
@ms_send:
    lda #3
    sta RES+1
    ldy #0
@ms_cmd:
    lda #PH_COMMAND
    jsr wait_full
    bcc @ms_put
    lda #$83
    jmp ms_finish
@ms_put:
    lda ms_cdb,y
    sta CD_DATA
    jsr ms_ack_byte
    bcc @ms_next
    lda #$8A
    jmp ms_finish
@ms_next:
    iny
    cpy #6
    bne @ms_cmd
ms_command_sent:
    lda #4
    sta RES+1
@ms_data:
    lda #PH_STATUS
    sta alt
    lda #PH_DATA_IN
    jsr wait_full
    bcc @ms_take
    lda last
    and #PH_MASK
    cmp #PH_STATUS
    beq @ms_status_now
    lda #$84
    jmp ms_finish
@ms_status_now:
    lda remain+1             ; STATUS before any byte = no data; after some bytes = short read
    cmp #8
    beq ms_status
    lda #$85
    jmp ms_finish
@ms_take:
    lda CD_DATA
    sta (ptr)
    inc ptr
    bne @ms_counted
    inc ptr+1
@ms_counted:
    jsr ms_ack_byte
    bcc @ms_more
    lda #$8A
    jmp ms_finish
@ms_more:
    lda remain
    bne @ms_low
    dec remain+1
@ms_low:
    dec remain
    lda remain
    ora remain+1
    bne @ms_data
ms_status:
    lda #5
    sta RES+1
    lda #PH_STATUS
    jsr wait_full
    bcs @ms_tail_timeout
    lda CD_DATA
    sta RES+4
    jsr ms_ack_byte
    bcs @ms_tail_timeout
    lda #PH_MSG_IN
    jsr wait_full
    bcs @ms_tail_timeout
    lda CD_DATA
    sta RES+5
    jsr ms_ack_byte
    bcs @ms_tail_timeout
    lda #PH_FREE
    jsr wait_full
    bcc @ms_classify
    lda #$88
    jmp ms_finish
@ms_tail_timeout:
    lda #$87
    jmp ms_finish
@ms_classify:
    lda #6
    sta RES+1
    lda RES+4
    ora RES+5
    beq @ms_good
    lda #$86
    jmp ms_finish
@ms_good:
    lda remain+1
    cmp #8
    bne @ms_compare
    lda #$03                 ; NO_DATA
    bra ms_finish
@ms_compare:
    ldy #0
@ms_cmp:
    lda BUF,y
    cmp ms_magic,y
    bne @ms_unrecognised
    iny
    cpy #18
    bne @ms_cmp
    lda #$01
    bra ms_finish
@ms_unrecognised:
    lda #$02

; A = state. Stores it with the byte count and returns to reset_entry.
ms_finish:
    sta RES
    pha
    lda last
    sta RES+6
    sec
    lda ptr
    sbc #<BUF
    sta RES+2
    lda ptr+1
    sbc #>BUF
    sta RES+3
    pla
    tax
ms_done:
    rts

; A = wanted phase under PH_MASK.
wait_full:
    sta want
    lda #PH_MASK
    sta wmask
; Bounded poll of $1800: (status & wmask) == want. C clear = reached, C set = timeout or `alt` phase.
ms_wait_phase:
    lda #0
    sta tmo0
    sta tmo1
    lda #TMO_HI
    sta tmo2
@ms_poll:
    lda CD_STATUS
    sta last
    and wmask
    cmp want
    beq @ms_reached
    cmp alt
    beq @ms_timeout
    lda tmo0
    bne @ms_d0
    lda tmo1
    bne @ms_d1
    lda tmo2
    beq @ms_timeout
    dec tmo2
@ms_d1:
    dec tmo1
@ms_d0:
    dec tmo0
    bra @ms_poll
@ms_reached:
    lda #$FF
    sta alt
    clc
    rts
@ms_timeout:
    lda #$FF
    sta alt
    sec
    rts

ms_ack_byte:
    lda #$80
    sta CD_ACK
    lda #SCSI_REQ
    sta wmask
    lda #0
    sta want
    jsr ms_wait_phase
    lda #$00
    sta CD_ACK
    rts

ms_delay:
    ldy #$20
@ms_outer:
    ldx #0
@ms_inner:
    dex
    bne @ms_inner
    dey
    bne @ms_outer
    rts

; READ(6) LBA 0, one sector.
ms_cdb:
    .byte $08, $00, $00, $00, $01, $00
; tools/make_cd_image.py MAGIC (project synthetic disc only).
ms_magic:
    .byte "OSSPCE-CD-TEST-V1", $00
