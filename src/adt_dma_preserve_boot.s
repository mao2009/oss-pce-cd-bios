; DEVELOPMENT-ONLY preservation boot for the reusable adt_dma_sector routine (Issue #301 pre-step, parent #26).
; Project-owned HuC6280 code. NOT BIOS, NOT AD_TRANS ($11 / $E033), NOT a System Card ABI, release_eligible=false.
; Fixed synthetic case only: one INTERNAL JSR to adt_dma_sector (never the slot-$11 jump table, never BIOS),
; LBA 5 -> ADPCM RAM $0100, 1 sector, DMA armed, result slot 0.
; The caller sets a fixed pre-call state (A=$A5, X=$5A, Y=$3C, C=0, V=0, I=1, D=0, SP=$FF,
; MPR0=$FF MPR1=$F8 MPR2=$01 MPR3=$02 MPR4=$1F MPR5=$03 MPR6=$04 MPR7=$00), records PRE at $2340,
; calls the routine, records POST at $2350 (A/X/Y/P/SP/carry/MPR0-7), then halts.
; Documented callee-side preserved set (from src/adt_dma_routine.s): MPR0-MPR7 unchanged, P.I=1 and P.D=0
; preserved, SP balanced; A/X/Y are clobbered by contract and recorded only, never required equal.
.setcpu "huc6280"
.import adt_dma_sector
.export cd_entry, cd_halt_ok, cd_halt_fail, cd_unexpected_interrupt

PB          = $2200
PB_LBA_HI   = PB+0
PB_LBA_MID  = PB+1
PB_LBA_LO   = PB+2
PB_DST_LO   = PB+3
PB_DST_HI   = PB+4
PB_ARM      = PB+5
PB_SLOT     = PB+6
RES         = $2300
PRE         = $2340
POST        = $2350
DUMP        = $2300
DUMP_LEN    = $60

.segment "BOOT"

cd_entry:
    sei
    cld
    csh
    lda #$FF
    tam #$01                 ; MPR0: hardware IO
    lda #$F8
    tam #$02                 ; MPR1: work RAM (CPU stack included)
    lda #$01
    tam #$04
    lda #$02
    tam #$08
    lda #$1F
    tam #$10
    lda #$03
    tam #$20
    lda #$04
    tam #$40
    lda #$00
    tam #$80                 ; MPR7: ROM bank 0 (this code)
    ldx #$FF
    txs
    lda #$00                 ; clear the dump area $2300-$235F (result slot, PRE, POST)
    ldx #DUMP_LEN
@clear:
    sta DUMP-1,x
    dex
    bne @clear

    lda #0                   ; PB: LBA 5, ADPCM RAM $0100, armed, slot 0
    sta PB_LBA_HI
    sta PB_LBA_MID
    lda #5
    sta PB_LBA_LO
    lda #$00
    sta PB_DST_LO
    lda #$01
    sta PB_DST_HI
    lda #1
    sta PB_ARM
    lda #0
    sta PB_SLOT

    clc                      ; fixed pre-call state: C=0, V=0 (N/Z come from the loads below)
    clv
    lda #$A5
    ldx #$5A
    ldy #$3C
    sta PRE+0                ; PRE A/X/Y (STA/STX/STY keep their own register)
    stx PRE+1
    sty PRE+2
    php                      ; PRE P (PHP/PLA keep C; A already saved)
    pla
    sta PRE+3
    tsx                      ; PRE SP (TSX keeps C; X is reloaded before the JSR)
    stx PRE+4
    bcc @pre_c0
    lda #1
    sta PRE+5
    bra @pre_mpr
@pre_c0:
    lda #0
    sta PRE+5                ; PRE carry flag (0 here by construction)
@pre_mpr:
    tma #$01                 ; PRE MPR0-MPR7 (TMA keeps X/Y/SP/C)
    sta PRE+6
    tma #$02
    sta PRE+7
    tma #$04
    sta PRE+8
    tma #$08
    sta PRE+9
    tma #$10
    sta PRE+10
    tma #$20
    sta PRE+11
    tma #$40
    sta PRE+12
    tma #$80
    sta PRE+13

    lda #$A5                 ; reload the fixed state (PRE recording clobbered A and X)
    ldx #$5A
    ldy #$3C
    clc
    clv
    jsr adt_dma_sector       ; INTERNAL call, never the slot-$11 jump table

    sta POST+0               ; POST A first (returned result code; STA keeps C)
    bcs @post_c1
    lda #0
    sta POST+5
    bra @post_xy
@post_c1:
    lda #1
    sta POST+5               ; POST carry flag (routine: C set iff code != 0)
@post_xy:
    stx POST+1               ; POST X/Y are recorded only (clobbered by contract)
    sty POST+2
    php
    pla
    sta POST+3               ; POST P (only I/D are required preserved)
    tsx
    stx POST+4               ; POST SP (balanced stack required)
    tma #$01
    sta POST+6
    tma #$02
    sta POST+7
    tma #$04
    sta POST+8
    tma #$08
    sta POST+9
    tma #$10
    sta POST+10
    tma #$20
    sta POST+11
    tma #$40
    sta POST+12
    tma #$80
    sta POST+13

    lda POST+0               ; fixed case must succeed: code 0 selects the OK halt
    beq cd_halt_ok
    bra cd_halt_fail

cd_halt_ok:
    bra cd_halt_ok

cd_halt_fail:
    bra cd_halt_fail

cd_unexpected_interrupt:
    ldx #$EE                 ; an interrupt is NOT success
@halt:
    bra @halt

.segment "VECTORS"
    .word cd_unexpected_interrupt ; IRQ2 / BRK
    .word cd_unexpected_interrupt ; IRQ1
    .word cd_unexpected_interrupt ; Timer
    .word cd_unexpected_interrupt ; NMI
    .word cd_entry                ; Reset
