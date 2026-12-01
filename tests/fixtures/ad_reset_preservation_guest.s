; Project-own caller-observable preservation guest for INTERNAL ad_reset_idle (Issue #296).
; Test fixture only: not a BIOS, not an ABI, not a System Card result.
; Measures the caller-observable frame around an INTERNAL JSR ad_reset_idle
; (never via slot $10, never via a jump table, no BIOS call).
; Runs on the real CPU (guest code) inside the Geargrafx probe. Results go to work RAM.
;   case 0 (pos-idle): ADDRESS preset $1234, CONTROL write $80 from idle.
;   case 1 (neg-playing): playback started with CONTROL $20, then ad_reset_idle with $A0
;     (play bit kept, so the pinned core keeps PLAYING=1).
; Each case record is 36 bytes (base = RES + 36*case):
;   +0  A_pre  +1 X_pre  +2 Y_pre  +3 P_pre  +4 S_pre  +5..+12 MPR0-7 pre
;   +13 status_before (guest $180C read)  +14 playing observed before (0/1)
;   +15 control input ($80/$A0)
;   +16 A_post  +17 C_post (0/1)  +18 X_post  +19 Y_post  +20 P_post  +21 S_post
;   +22..+29 MPR0-7 post
;   +30 status_after (guest $180C)  +31 control_after (guest $180D)
;   +32 dma_after (guest $180B)  +33 sample_rate_after (guest $180E)
;   +34 addr_lo read ($1808, not bus-readable, expected 0)
;   +35 addr_hi read ($1809, not bus-readable, expected 0).
; Done marker RES+72 = $A5 after both cases; then the guest halts with BRA *.
; Preservation contract (checked host-side by the judge): X/Y/S/MPR equal pre/post,
; I and D bits of P equal pre/post. A/C are results (pos: A=0 C=0; neg: C=1, A has $08).
; The authoritative post-reset device snapshot (playing/status/dma/address/length/irq)
; is read host-side by the probe and judged together with this block.
.setcpu "huc6280"
.segment "CODE"
.import ad_reset_idle
.export ad_guest_entry
.export ad_halt
RES        = $2300           ; result block, CPU $2300 (MPR1 = work RAM)
AD_STATUS  = $180C
AD_CONTROL = $180D
AD_DMA     = $180B
AD_RATE    = $180E
AD_ADDR_LO = $1808
AD_ADDR_HI = $1809
PLAY_WAIT_OUTER = $40

.macro SNAP dst
    tma #$01
    sta dst+0
    tma #$02
    sta dst+1
    tma #$04
    sta dst+2
    tma #$08
    sta dst+3
    tma #$10
    sta dst+4
    tma #$20
    sta dst+5
    tma #$40
    sta dst+6
    tma #$80
    sta dst+7
.endmacro

; Save the post-call frame. Entry: A = routine result A. Clobbers A by design
; (A_post already saved), X/Y/S/MPR saves use non-flag stores first.
.macro SAVE_POST base
    sta base+16              ; A_post (STA leaves flags alone)
    stx base+18              ; X_post
    sty base+19              ; Y_post
    php
    pla
    sta base+20              ; P_post (full flags after the call)
    and #$01
    sta base+17              ; C_post
    tsx
    stx base+21              ; S_post
    SNAP base+22             ; MPR post
    lda AD_STATUS
    sta base+30              ; status_after (bus-visible)
    lda AD_CONTROL
    sta base+31              ; control_after (readback)
    lda AD_DMA
    sta base+32              ; dma_after
    lda AD_RATE
    sta base+33              ; sample_rate_after
    lda AD_ADDR_LO
    sta base+34              ; not bus-readable on this core (documents 0)
    lda AD_ADDR_HI
    sta base+35
.endmacro

; Save the pre-call frame. Entry: A = control input, X = $A5, Y = $3C.
; Saves A/X/Y pre, then P/S/MPR pre. Clobbers A/X by design; caller reloads
; A/X/Y before the JSR.
.macro SAVE_PRE base
    sta base+0               ; A_pre
    stx base+1               ; X_pre
    sty base+2               ; Y_pre
    php
    pla
    sta base+3               ; P_pre
    tsx
    stx base+4               ; S_pre
    SNAP base+5              ; MPR pre
.endmacro

ad_guest_entry:
    sei
    cld
    ldx #$FF
    txs
    lda #$FF
    tam #$01                 ; MPR0 = hardware I/O (ADPCM at $1808-$180E)
    lda #$F8
    tam #$02                 ; MPR1 = work RAM ($2000-$3FFF), holds the stack and RES
    lda #$00
    sta RES+72               ; done marker cleared

; --- case 0: reset from idle (control $80) ---
    lda #$34
    sta AD_ADDR_LO
    lda #$12
    sta AD_ADDR_HI           ; preset ADDRESS (internal state; not bus-readable)
    lda #0
    sta RES+14               ; playing observed before = 0 (idle, no wait loop)
    lda AD_STATUS
    sta RES+13               ; status_before
    lda #$80
    sta RES+15               ; control input
    lda #$80
    ldx #$A5
    ldy #$3C
    SAVE_PRE RES
    lda #$80
    ldx #$A5
    ldy #$3C
    jsr ad_reset_idle        ; INTERNAL call, not via slot $10
    SAVE_POST RES

; --- case 1: reset written while playing (control $A0, play bit kept) ---
    lda #0
    sta RES+36+14
    lda #$20
    sta AD_CONTROL           ; start playback
    ldy #PLAY_WAIT_OUTER
@wait_out:
    ldx #0
@wait:
    lda AD_STATUS
    and #$08
    bne @playing
    dex
    bne @wait
    dey
    bne @wait_out
    bra @armed
@playing:
    lda #1
    sta RES+36+14
@armed:
    lda AD_STATUS
    sta RES+36+13            ; status_before (play bit expected)
    lda #$A0
    sta RES+36+15            ; control input
    lda #$A0
    ldx #$A5
    ldy #$3C
    SAVE_PRE RES+36
    lda #$A0
    ldx #$A5
    ldy #$3C
    jsr ad_reset_idle        ; INTERNAL call, not via slot $10
    SAVE_POST RES+36

    lda #$A5
    sta RES+72
ad_halt:
    bra ad_halt
