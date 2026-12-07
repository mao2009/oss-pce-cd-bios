; Route A structured real-core payload (Issue #844 / G5 R7).
; Sequence: $02 -> $33 -> $4A -> $23 -> $25 (JSR through real jump-table entries).
; DEV-only synthetic observation. No commercial content.
; Records per-call return snapshots in $2F40 report area and halts.
.setcpu "huc6280"
.segment "CODE"

PRES = $2F80
RPT  = $2F40
MARK = $A5

; Report layout ($2F40, 48 bytes):
; +0  calls_completed
; +1  last_slot
; +2  last_A  +3 last_X +4 last_Y +5 last_P +6 last_SP
; +8..+15  call0 post (slot,A,X,Y,P,SP,0,0)
; +16..+23 call1 post
; +24..+31 call2 post
; +32..+39 call3 post
; +40..+47 call4 post

.macro CALL_SLOT slot, entry, idx
    lda #slot
    sta RPT+1
    lda #$00
    pha
    plp
    jsr entry
    php
    sta RPT+(8 + idx*8 + 1)
    stx RPT+(8 + idx*8 + 2)
    sty RPT+(8 + idx*8 + 3)
    pla
    sta RPT+(8 + idx*8 + 4)
    tsx
    stx RPT+(8 + idx*8 + 5)
    lda #slot
    sta RPT+(8 + idx*8 + 0)
    lda #(idx+1)
    sta RPT+0
.endmacro

payload_entry:
    ; clear report
    ldx #47
    lda #$00
:   sta RPT,x
    dex
    bpl :-

    ; minimal CR shadow precondition for $33 (explicit seed; do not rely on loader residue)
    ; $2502=CR shadow lo, $2503=marker $A5, $2504=reserved
.ifdef SEED_CR
    lda #$00
    sta $2502
    lda #$A5
    sta $2503
    lda #$00
    sta $2504
.endif

    ; Route A sequence
    CALL_SLOT $02, $E006, 0
    CALL_SLOT $33, $E099, 1
    CALL_SLOT $4A, $E0DE, 2
    CALL_SLOT $23, $E069, 3
    CALL_SLOT $25, $E06F, 4

    ; done marker
    lda #MARK
    sta PRES
payload_halt:
    bra payload_halt
