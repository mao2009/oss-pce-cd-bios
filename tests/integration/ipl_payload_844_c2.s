; Issue #844 C2: loader->CR continuity harness payload (TEST-ONLY, synthetic only).
; NO commercial bytes, NO ./rom access. NOT a compatible System Card BIOS.
; NOT genuine ABI. release_eligible=false.
;
; Proves single-ROM continuity on the PUBLIC loader execution path:
;   loader stages last body sector -> $2502-$2504 residue at IPLJMP ->
;   payload programs real VDC CR independently -> JSR $E081 ($2B) ->
;   observe CR/shadow/marker/C/regs.
;
; Byte-identical PRES layout to ipl_payload.s (+9/+10 sum, +11-14 MPR3-6,
; +8 done $5A) so geargrafx_ipl_loader.judge() accepts the standard loader
; contract. C2 continuity results are written to C2RPT ($2F40, RB spare).
;
; Defines (ca65 -D):
;   PAY_TAG  (required) - PRES+0 tag
;   REAL_LO  (default 0) - real VDC CR low programmed before JSR (independent)
;   REAL_HI  (default 0) - real VDC CR high programmed before JSR
;   RCR_LO   (default 0) - VDC RCR low sentinel programmed before JSR
;   ENTRY_AR (default 5) - VDC AR set before JSR
;   AREG     (default $11) - A at JSR entry
;   XREG     (default $22) - X at JSR entry
;   YREG     (default $33) - Y at JSR entry
;   PSEED    (default $24) - P seed at JSR entry (T=1, I=1; bit5 always set in PHP image)
;
; Source of truth for the loader staging path: tests/integration/ipl_loader_rom.s
; read_sector fills BUF $2200-$29FF ($5A) then READ(6) transfers sector data into
; BUF. $2502-$2504 are at BUF offsets $0302-$0304. The disc body sector carries
; the crafted triple there; last-sector-wins at IPLJMP (Issue #862 L5).
.setcpu "huc6280"
.segment "CODE"

.ifndef PAY_TAG
    .error "PAY_TAG is required"
.endif
.ifndef REAL_LO
REAL_LO = 0
.endif
.ifndef REAL_HI
REAL_HI = 0
.endif
.ifndef RCR_LO
RCR_LO = 0
.endif
.ifndef ENTRY_AR
ENTRY_AR = 5
.endif
.ifndef AREG
AREG = $11
.endif
.ifndef XREG
XREG = $22
.endif
.ifndef YREG
YREG = $33
.endif
.ifndef PSEED
; Default $24: T=1 (preserved from original) + I=1. I=1 matches loader
; entry state (SEI at reset; loader never CLI before IPLJMP) and prevents
; intermittent VDC IRQ -> cd_unexpected_interrupt when $2B restores caller P.
PSEED = $24
.endif
; Optional explicit re-seed (for C4 case 2): if RESEED_LO is defined, payload
; writes RESEED_LO to $2502 and RESEED_MARKER (default $A5) to $2503 before
; calling $2B. This models a caller that explicitly seeds after loader.
.ifndef RESEED_MARKER
RESEED_MARKER = $A5
.endif
.ifndef CALL_ENTRY
CALL_ENTRY = $E081
.endif

PRES = $2F80
C2RPT = $2F40
; C2RPT layout (20 bytes, $2F40-$2F53):
;  +0..+2  residue $2502,$2503,$2504 at IPLJMP (payload entry, before CR prog)
;  +3      REAL_LO echo (payload param; NOT VDC readback)
;  +4      REAL_HI echo (payload param; NOT VDC readback)
;  +5      RCR_LO echo (payload param)
;  +6      post-call A
;  +7      post-call P
;  +8      post-call X
;  +9      post-call Y
;  +10     post-call SP
;  +11     post-call $2502 (shadow, observed proxy)
;  +12     post-call $2503 (marker, observed)
;  +13     post-call VDC data-port read lo ($0002, AR=5). NOT CR readback:
;          Geargrafx read buffer is VRAM-only. SOURCE_CONFIRMED: ex_cr_family.s
;          publishes same value to $2502 and VDC CR low.
;  +14     post-call VDC data-port read hi ($0003). NOT CR readback (see +13).
;  +15     pre-call VDC data-port read lo ($0002, AR=5). NOT CR readback.
;  +16     pre-call VDC data-port read hi ($0003). NOT CR readback.
;  +17     entry MPR0 at payload start
;  +18     entry MPR1 at payload start
;  +19     C2 done marker ($C2)

payload_entry:
    ; ---- capture residue at IPLJMP before any mutation ----
    tma #$01
    sta C2RPT+17              ; entry MPR0 (expect $FF)
    tma #$02
    sta C2RPT+18              ; entry MPR1 (expect $F8, work RAM window)
    lda $2502
    sta C2RPT+0               ; residue shadow low (loader-staged)
    lda $2503
    sta C2RPT+1               ; residue marker (loader-staged)
    lda $2504
    sta C2RPT+2               ; residue $2504 (loader-staged)

    ; ---- standard PRES layout (ipl_payload.s compatible) ----
    lda #PAY_TAG
    sta PRES                 ; +0 tag
    lda $3FFF
    sta PRES+1               ; +1 byte at logical $3FFF
    lda $4000
    sta PRES+2               ; +2 byte at logical $4000 (MPR2 boundary)
    lda $5FFF
    sta PRES+3               ; +3 byte at logical $5FFF
    lda $6000
    sta PRES+4               ; +4 byte at logical $6000 (MPR3 boundary)
    tma #$04
    sta PRES+5               ; +5 MPR2 bank as loaded
    lda $4000
    sta PRES+6               ; +6 $4000 before bank switch
    lda #$81                 ; switch MPR2 to bank $81
    tam #$04
    lda #$EE
    sta $5F00
    lda PRES+5
    tam #$04                 ; restore the loaded bank
    lda $4000
    sta PRES+7               ; +7 $4000 after bank switch round trip
    ; +9/+10: 16-bit sum of $4000-$5FFF
    lda #$00
    sta $02
    lda #$40
    sta $03
    lda #$00
    sta $04
    sta $05
    ldx #$20
    ldy #0
sumloop:
    lda ($02),y
    clc
    adc $04
    sta $04
    bcc sumnc
    inc $05
sumnc:
    iny
    bne sumloop
    inc $03
    dex
    bne sumloop
    lda $04
    sta PRES+9
    lda $05
    sta PRES+10
    tma #$08
    sta PRES+11
    tma #$10
    sta PRES+12
    tma #$20
    sta PRES+13
    tma #$40
    sta PRES+14

    ; ---- C2 continuity: program real VDC CR independently of residue ----
    ; MPR0 is $FF at IPLJMP (loader contract); standard PRES did not change it.
    ; Program VDC R05 (CR) = REAL_LO/REAL_HI, R06 (RCR) = RCR_LO/$00,
    ; then set AR = ENTRY_AR. This is INDEPENDENT of $2502-$2504 residue.
    lda #$05
    sta a:$0000               ; AR = 5 (CR)
    lda #REAL_LO
    sta a:$0002               ; CR lo = REAL_LO
    lda #REAL_HI
    sta a:$0003               ; CR hi = REAL_HI
    lda #$06
    sta a:$0000               ; AR = 6 (RCR)
    lda #RCR_LO
    sta a:$0002               ; RCR lo
    lda #$00
    sta a:$0003               ; RCR hi
    lda #ENTRY_AR
    sta a:$0000               ; AR = ENTRY_AR

    ; Read back pre-call CR (AR=5 select, then read data port)
    lda #$05
    sta a:$0000
    lda a:$0002
    sta C2RPT+15              ; pre-call CR lo
    lda a:$0003
    sta C2RPT+16              ; pre-call CR hi

    ; Echo parameters
    lda #REAL_LO
    sta C2RPT+3
    lda #REAL_HI
    sta C2RPT+4
    lda #RCR_LO
    sta C2RPT+5

    ; ---- optional explicit re-seed (C4 case 2) ----
.ifdef RESEED_LO
    lda #RESEED_LO
    sta $2502
    lda #RESEED_MARKER
    sta $2503
.endif

    ; ---- call $2B (EX_RCROFF) through real table entry ----
    ; Entry regs: A=AREG, X=XREG, Y=YREG, P from PSEED (T=1, I=1).
    ; $2B saves/restores MPR0, A, P, C; returns with CLC on ok, SEC on reject.
    ldy #YREG
    ldx #XREG
    lda #PSEED
    pha
    lda #AREG
    plp                       ; P = PSEED image; A stays AREG
    jsr CALL_ENTRY            ; real table entry (default $2B/$E081)

    ; ---- capture post-call state ----
    sta C2RPT+6               ; post-call A
    php
    pla
    sta C2RPT+7               ; post-call P (includes C result)
    stx C2RPT+8               ; post-call X
    sty C2RPT+9               ; post-call Y
    tsx
    txa
    sta C2RPT+10              ; post-call SP
    lda $2502
    sta C2RPT+11              ; post-call shadow
    lda $2503
    sta C2RPT+12              ; post-call marker

    ; Read VDC CR (AR may be 5 after ok path; select explicitly)
    lda #$05
    sta a:$0000
    lda a:$0002
    sta C2RPT+13              ; post-call CR lo
    lda a:$0003
    sta C2RPT+14              ; post-call CR hi

    ; ---- done ----
    lda #$C2
    sta C2RPT+19              ; C2 report done
    lda #$5A
    sta PRES+8                ; standard PRES done marker (judge)
payload_halt:
    bra payload_halt
