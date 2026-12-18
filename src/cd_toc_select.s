; Issue #145: guest-side data-track discovery for the normal DEV boot.
; DEV-ONLY. NOT a System Card BIOS, NOT a BIOS ABI, NOT the slot $0B DINFO API, NOT DEV_CALLABLE.
;
; The normal DEV boot used to decide "is a disc present" from the first 18 user
; bytes of LBA 0 (src/cd_media_state.s). LBA 0 is not where a CD data area is
; addressed from: a disc may start with an AUDIO track, and the data track is
; addressed by its INDEX 01. This unit asks the drive for the track table with
; the READ TOC SCSI command and selects the first DATA track.
;
; Ground for the command shape (not a reference BIOS):
;   pinned Geargrafx src/scsi_controller.h   SCSI_CMD_READ_TOC = 0xDE (10-byte CDB)
;   pinned Geargrafx src/scsi_controller.cpp  CommandReadTOC():
;     CDB[1] = mode, CDB[2] = track (BCD)
;     mode 0 -> 4 bytes: [0]=$01, [1]=track count (BCD)
;     mode 1 -> 4 bytes: disc length MSF (BCD)
;     mode 2 -> 4 bytes: start MSF (BCD, absolute = LBA+150), [3]=type
;                        (bit 2 set = DATA, clear = AUDIO)
; This is the emulator's model of the drive, not a hardware measurement. The
; routine therefore trusts only the four documented bytes and fails closed on
; every other response.
;
; Contract:
;   Preconditions: MPR0=$FF (CD I/O at $1800), MPR1=$F8 (work RAM), I=1,
;     stack in work RAM (the boot continuation sets all of them).
;   Returns: C clear on success with A/X/Y = INDEX 01 LBA low/middle/high
;     (ready for cd_set_read_lba). C set on failure with A=error code.
;   Uses only MPR0/MPR1. Does not touch MPR2..7. Does not enable IRQs.
;   Result block TOC_RES ($3F60), 16 bytes:
;     +0  state (0 success; $91..$9A error, see below)
;     +1  stage (last completed step)
;     +2  track count (BCD as the drive returned it)
;     +3  selected track (BCD)
;     +4  selected INDEX 01 LBA, low byte
;     +5  ... middle byte
;     +6  ... high byte (21-bit READ(6) range: < $20)
;     +7  TOC type byte of the selected track (bit 2 = DATA)
;     +8  last value read from $1800
;     +9  SCSI status
;     +10 SCSI message
;   Error states:
;     $91 selection timeout      $92 command-phase timeout
;     $93 command byte ACK lost  $94 data-in timeout / status before data
;     $95 data byte ACK lost     $96 status/message/bus-free timeout
;     $97 SCSI status/message nonzero
;     $98 no tracks reported     $99 malformed BCD track count
;     $9A no DATA track          $9B malformed MSF / LBA range
;   TOC_RES does not overlap $2300 (loader), $2800 (staging), $3000 (exec),
;   $3F00-$3F12 (payload marker/mailbox) or $3F40 (cd_media_state).
.setcpu "huc6280"
.segment "BOOT"

.export cd_toc_select
.export TOC_RES

; Unit-test seam only (no code, no production symbols). tests/fixtures/toc_msf_harness.s
; links this object and calls the real routines on the pinned core.
.ifdef CD_TOC_UNIT_TEST
.export msf_to_lba
.export bcd_to_bin
.export bcd_inc_track
toc_min = mo
toc_sec = se
toc_frame = fr
.export toc_min, toc_sec, toc_frame
.endif

TOC_RES = $3F60
toc_lba = TOC_RES + 4          ; selected INDEX 01 LBA (3 bytes LE)
TOC_CDB = $3F70               ; 10-byte READ TOC CDB
TOC_RESP = $3F7A             ; 4-byte TOC response
TOC_STATUS = TOC_RES + 9     ; documented result-block fields
TOC_MSG = TOC_RES + 10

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
wmask = $08
want  = $09
last  = $0A
alt   = $0B
trk   = $0C                  ; track being queried (BCD)
cnt   = $0D                  ; track count (BCD)
mode  = $0E
r0    = $10                  ; 24-bit accumulation: result
r1    = $11
r2    = $12
t0    = $13                  ; 24-bit accumulation: shifted term
t1    = $14
t2    = $15
sh    = $16                  ; shift counter
mo    = $17                  ; MSF components (binary after BCD decode)
se    = $18
fr    = $19

cd_toc_select:
    lda #$FF
    sta alt
    ldx #0
    lda #0
@clear_result:
    sta TOC_RES,x
    inx
    cpx #16
    bne @clear_result
    sta trk
    sta cnt
    sta r0
    sta r1
    sta r2
    lda #1
    sta TOC_RES+1
    lda #$00
    sta CD_ACK                ; ACK off, CD IRQ enables off

    ; --- mode 0: number of tracks ---
    lda #$00
    ldx #$00
    jsr toc_command
    bcc @toc0_ok
    jmp @fail
@toc0_ok:
    lda TOC_RESP
    cmp #$01
    beq @cnt_ok
    jmp @bad_count
@cnt_ok:
    lda TOC_RESP+1
    sta cnt
    sta TOC_RES+2
    jsr bcd_valid
    bcc @cnt_ok2
    jmp @bad_count
@cnt_ok2:
    lda cnt
    bne @has_tracks
    jmp @no_tracks
@has_tracks:
    ; --- walk tracks until the first DATA track ---
    lda #$01
    sta trk
@track_loop:
    lda #2
    sta TOC_RES+1
    lda trk
    tax
    lda #$02
    jsr toc_command
    bcc @toc2_ok
    jmp @fail
@toc2_ok:
    lda TOC_RESP+3
    sta TOC_RES+7
    and #$04
    bne @data
    jsr bcd_inc_track
    lda trk
    cmp cnt
    beq @track_loop           ; equal: the last track still has to be queried
    bcc @track_loop           ; more tracks to query
    bra @no_data
@data:
    lda trk
    sta TOC_RES+3
    ; decode MSF (BCD) into binary
    lda TOC_RESP
    jsr bcd_to_bin
    bcc @d1
    jmp @bad_msf
@d1:
    sta mo
    lda TOC_RESP+1
    jsr bcd_to_bin
    bcc @d2
    jmp @bad_msf
@d2:
    sta se
    lda TOC_RESP+2
    jsr bcd_to_bin
    bcc @d3
    jmp @bad_msf
@d3:
    sta fr
    jsr msf_to_lba
    bcs @bad_msf
    lda #7
    sta TOC_RES+1
    lda #0
    sta TOC_RES
    lda toc_lba
    ldx toc_lba+1
    ldy toc_lba+2
    clc
    rts
@no_tracks:
    lda #$98
    bra @fail_code
@bad_count:
    lda #$99
    bra @fail_code
@no_data:
    lda #$9A
    bra @fail_code
@bad_msf:
    lda #$9B
@fail_code:
    sta TOC_RES
@fail:
    sec
    rts

; Increment the BCD track number by one (manual, no decimal mode dependency).
bcd_inc_track:
    lda trk
    and #$0F
    cmp #$09
    beq @carry
    inc trk
    rts
@carry:
    lda trk
    and #$F0
    clc
    adc #$10
    sta trk
    rts

; C clear when A is a valid BCD byte (both nibbles <= 9), C set otherwise.
bcd_valid:
    tay
    and #$0F
    cmp #$0A
    bcs @bad
    tya
    and #$F0
    cmp #$A0
    bcs @bad
    tya                       ; return the original byte, not the masked nibble
    clc
    rts
@bad:
    sec
    rts

; A = BCD byte -> A = binary, C clear. C set when not valid BCD.
bcd_to_bin:
    jsr bcd_valid
    bcs @bad
    pha
    and #$0F
    sta t0
    pla
    lsr
    lsr
    lsr
    lsr
    ; high nibble * 10 + low
    asl                       ; *2
    sta t1
    asl
    asl                       ; *8
    clc
    adc t1                    ; *10
    clc
    adc t0
    clc
    rts
@bad:
    sec
    rts

; mo/se/fr binary -> toc_lba = (mo*60+se)*75+fr-150, 21-bit range. C set on error.
; This routine is the single owner of MSF range validity: se < 60, fr < 75.
msf_to_lba:
    lda se
    cmp #60
    bcs @bad_range
    lda fr
    cmp #75
    bcc @range_ok
@bad_range:
    jmp @bad                  ; @bad is past the short-branch range
@range_ok:
    ; sec16 = mo*60 + se  (16-bit)
    lda mo
    sta r0
    lda #0
    sta r1
    lda r0                    ; *16
    asl
    rol r1
    asl
    rol r1
    asl
    rol r1
    asl
    rol r1
    sta t0
    lda r1
    sta t1
    ; sec16 = mo*16 - mo = mo*15, then <<2 = mo*60
    lda t0
    sec
    sbc mo
    sta r0
    lda t1
    sbc #0
    sta r1
    asl r0
    rol r1
    asl r0
    rol r1
    ; sec16 += se
    lda r0
    clc
    adc se
    sta r0
    lda r1
    adc #0
    sta r1
    ; 24-bit R = sec16 * 75  (75 = 1+2+8+64)
    lda r0
    sta t0
    lda r1
    sta t1
    lda #0
    sta t2
    lda t0
    sta r0
    lda t1
    sta r1
    lda #0
    sta r2
    lda #0
    sta sh
@mul:
    inc sh
    asl t0
    rol t1
    rol t2
    lda sh
    cmp #1
    beq @add
    cmp #3
    beq @add
    cmp #6
    bne @next
@add:
    lda r0
    clc
    adc t0
    sta r0
    lda r1
    adc t1
    sta r1
    lda r2
    adc t2
    sta r2
@next:
    lda sh
    cmp #6
    bne @mul
    ; + frame
    lda r0
    clc
    adc fr
    sta r0
    lda r1
    adc #0
    sta r1
    lda r2
    adc #0
    sta r2
    ; - 150 (lead-in)
    lda r0
    sec
    sbc #150
    sta r0
    lda r1
    sbc #0
    sta r1
    lda r2
    sbc #0
    sta r2
    bcs @range
    sec
    rts
@range:
    lda r2
    cmp #$20
    bcs @bad
    lda r0
    sta toc_lba
    lda r1
    sta toc_lba+1
    lda r2
    sta toc_lba+2
    clc
    rts
@bad:
    sec
    rts

; A = mode, X = track (BCD). Sends the 10-byte READ TOC CDB and stores the
; 4-byte response at TOC_RESP. C set on any bus/timeout/status error.
toc_command:
    sta mode
    stx TOC_CDB+2
    lda mode
    sta TOC_CDB+1
    lda #$DE
    sta TOC_CDB
    ldx #3
    lda #0
@cdb_zero:
    sta TOC_CDB,x
    inx
    cpx #10
    bne @cdb_zero
    lda #$FF
    sta alt
    lda #2
    sta TOC_RES+1
    lda #$02
    sta CD_RESET
    jsr ts_delay
    lda #$00
    sta CD_RESET
    jsr ts_delay
    lda #PH_FREE
    jsr ts_wait_full
    bcc @sel_ready
    jmp @err_select
@sel_ready:
    lda #$81
    sta CD_DATA
    sta CD_STATUS
    lda #PH_COMMAND
    jsr ts_wait_full
    bcc @cmd_ok
    jmp @err_cmd
@cmd_ok:
    ldy #0
@send:
    lda #PH_COMMAND
    jsr ts_wait_full
    bcs @err_cmd
    lda TOC_CDB,y
    sta CD_DATA
    jsr ts_ack_byte
    bcs @err_ack
    iny
    cpy #10
    bne @send
    lda #3
    sta TOC_RES+1
    ldy #0
@recv:
    lda #PH_STATUS
    sta alt
    lda #PH_DATA_IN
    jsr ts_wait_full
    bcs @err_data
    lda CD_DATA
    sta TOC_RESP,y
    jsr ts_ack_byte
    bcs @err_ack_data
    iny
    cpy #4
    bne @recv
    lda #4
    sta TOC_RES+1
    lda #PH_STATUS
    jsr ts_wait_full
    bcs @err_tail
    lda CD_DATA
    sta TOC_STATUS
    jsr ts_ack_byte
    bcs @err_tail
    lda #PH_MSG_IN
    jsr ts_wait_full
    bcs @err_tail
    lda CD_DATA
    sta TOC_MSG
    jsr ts_ack_byte
    bcs @err_tail
    lda #PH_FREE
    jsr ts_wait_full
    bcs @err_tail
    lda TOC_STATUS
    ora TOC_MSG
    bne @err_status
    lda #5
    sta TOC_RES+1
    lda last
    sta TOC_RES+8
    clc
    rts
@err_select:
    lda #$91
    bra @err
@err_cmd:
    lda #$92
    bra @err
@err_ack:
    lda #$93
    bra @err
@err_ack_data:
    lda #$95
    bra @err
@err_data:
    lda #$94
    bra @err
@err_tail:
    lda #$96
    bra @err
@err_status:
    lda #$97
@err:
    sta TOC_RES
    ldx last
    stx TOC_RES+8
    sec
    rts

; Bounded poll of $1800: (status & wmask) == want. C clear = reached,
; C set = timeout or the one-shot `alt` phase. Same protocol as the existing
; CD probes (src/cd_media_state.s, src/cd_load_exec_probe.s).
ts_wait_full:
    sta want
    lda #PH_MASK
    sta wmask
ts_wait_phase:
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

ts_ack_byte:
    lda #$80
    sta CD_ACK
    lda #SCSI_REQ
    sta wmask
    lda #0
    sta want
    jsr ts_wait_phase
    lda #$00
    sta CD_ACK
    rts

ts_delay:
    ldy #$20
@outer:
    ldx #0
@inner:
    dex
    bne @inner
    dey
    bne @outer
    rts
