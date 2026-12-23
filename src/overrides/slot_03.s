; CD_READ — slot $03, candidate entry $E009. DEV ROM only (Issue #12, Lane F Round 44).
;
; Bank0 wrapper for the project-own DEV CD_READ engine in bank2
; (src/bank2/code_cd_read.s). This is NOT the reference System Card CD_READ ABI
; (remains UNVERIFIED/UNKNOWN) and NOT DEV_CALLABLE (no owner approval).
;
; Why a bank: the engine is larger than bank0's remaining space, and slot $03 is
; required by the G5 loader builds, so it cannot be moved to a standard
; multibank API slot (that would make G5 classify it fail-closed and conflict
; with G5_REQUIRED_API_SLOTS). Bank2 is instead declared as a code+data bank in
; spec/multibank_map_dev.json, exactly like the bank7 logo unit: this wrapper
; saves MPR6, selects bank2, calls the fixed window entry $C000, and restores
; MPR6. G5 images leave bank2 $FF; the signature check then returns error 9
; instead of executing padding (the G5 loader also redirects $E009 to its own
; CD_READ link entry, so this wrapper is not the executed copy there).
;
; Contract: docs/03-cd-read-contract.md. Modes 0 and 3 only; every other mode
; fails closed with error 9 and no bus access.
;
;   in : _al/$20F8, _ah/$20F9, _bl/$20FA, _bh/$20FB, _cl/$20FC, _ch/$20FD,
;        _dl/$20FE, _dh/$20FF (work RAM bank $F8, CPU $20F8-$20FF).
;   out: A = 0 success, nonzero project error code; N/Z from A; C/V/T/D/I from
;        the caller's P; X/Y preserved by the engine.
;   MPR: MPR6 restored; MPR0/MPR3 restored by the engine; MPR1 must map work
;        RAM ($F8) on entry (precondition).
;   RAM: ZP $2000-$201C is transient scratch (clobbered); arguments only read.
;   stack: caller SP before the JSR must be >= $0F (deepest path: caller JSR 2 +
;          wrapper php/pha 2 + wrapper jsr 2 + engine php/phx/phy/pha/pha 5 +
;          engine jsr cr_ack 2 + cr_ack jsr cr_wait 2 = 15 = $0F bytes).
;          Reserve 3 more for one NMI frame: caller SP >= $12.
;
; ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_03

CD_READ_BANK  = 2
CD_READ_ENTRY = $C000       ; src/bank2/code_cd_read.s, cd_read_engine
CD_READ_DATA  = $D000       ; src/bank2/data_cd_read.s, cd_read_signature
CD_READ_MAGIC = $C35A
ERR_BANK_ABSENT = 9

errsave = $1C

api_slot_03:
    php
    tma #$40               ; A = caller MPR6
    pha
    sei                    ; IRQs masked across the MPR6 switch window
    lda #CD_READ_BANK
    tam #$40               ; MPR6 = bank2 ($C000-$DFFF)
    lda CD_READ_DATA
    cmp #<CD_READ_MAGIC
    bne @absent
    lda CD_READ_DATA+1
    cmp #>CD_READ_MAGIC
    bne @absent
    jsr CD_READ_ENTRY      ; engine returns A = project result code
    sta errsave
    pla
    tam #$40               ; restore MPR6 before returning
    plp                    ; restore caller P (incl. I)
    lda errsave
    ora #$00               ; N/Z from A
    rts
@absent:
    pla
    tam #$40
    plp
    lda #ERR_BANK_ABSENT
    ora #$00
    rts
