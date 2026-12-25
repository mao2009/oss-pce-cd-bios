; CD_BASE — slot $02, candidate entry $E006. DEV ROM only (Round 48 lane B).
;
; Bank0 wrapper for the project-own DEV CD_BASE body in bank2
; (src/bank2/code_cd_read.s, CBASE segment at $C800). This is NOT the
; reference System Card CD_BASE ABI (remains UNVERIFIED/UNKNOWN) and NOT
; DEV_CALLABLE (no owner approval). ABI UNVERIFIED, release_eligible false.
;
; Bank2 is either fully linked ($D000=$5A) or $FF padding; the single-byte
; signature check distinguishes linked vs absent BY BIT 7 ONLY
; (Round 67 CR67-01): `bit $D000 / bmi @absent` accepts bit7=0 (linked
; $5A) and rejects bit7=1 (absent $FF padding). Sound under the build
; invariant that bank2 is either fully linked (dev-multibank build) or
; entirely $FF padding (bank0-only diagnostic images); a partially
; written bank2 image is not producible by the toolchain. When bank2
; is absent the wrapper returns error 9 instead of executing padding.
;
; Required behavior shape (34 B measured after the Round 67 BIT shrink):
;   php; phx; tma #$40; tax; sei; lda #2; tam #$40; bit $D000;
;   bmi @absent; jsr $C800; @restore: pha; txa; tam #$40; pla; plx; plp;
;   cmp #$01; ora #$00; rts; @absent: lda #9; bra @restore
;
; PLP restores the caller's P, so the body's flags are rebuilt afterwards from
; A: CMP #$01 sets C=1 iff A>=1, ORA #$00 sets N/Z from A. The caller reads the
; same C/N/Z contract the body produced.
;
; The original MPR6 is held in X across the call (PHX/PLX preserve the caller's
; X); no RAM scratch is used. The body contract requires X to be preserved,
; which the CD_BASE body does (PHX/PLX).
;
; Preconditions (CR60-03; caller obligations, NOT checked here): entry pushes
; (PHP/PHX, then the body's PHP/PHX/PHY and JSR return address) write the
; stack unconditionally, before any validation can run -- so a valid stack
; in writable RAM is assumed, in the stack page's mapped window and, for the
; body's $2400-$240C state writes, with MPR1 mapping work RAM ($F8; contract
; CD_BASE_DEV_V1). No safe refusal is possible once entry is reached: if
; those preconditions do not hold, the pushes/writes themselves are the
; hazard. The bank2-absent path (bit7=1 padding) refuses with error 9 and
; performs no body call; its pushes are balanced by the restore path, but it
; still relies on the same stack validity. IRQ state: SEI masks interrupts
; before the MPR6 switch, and caller I is restored by PLP only after MPR6
; has been restored. T flag (CR62-01): accumulator immediates after PLP
; (CMP #$01 / ORA #$00 here and in the body) ARE T-sensitive on HuC6280:
; with T=1 the memory-to-memory mode can redirect them to a zero-page
; address (docs/10-ad-reset-contract.md). T=0 is therefore a hard caller
; precondition, not a formality. A T=1 entry characterization on the
; pinned core (T set by PLP at payload entry (no SET opcode); caller T restored by PLP)
; is recorded in tests/integration/test_cd_base_dev_contract_realcore.py
; and is NOT T=1 support.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_02

CD_BASE_BANK  = 2
CD_BASE_ENTRY = $C800
CD_BASE_DATA  = $D000
CD_BASE_MAGIC = $5A
ERR_BANK_ABSENT = 9

api_slot_02:
    php
    phx
    tma #$40
    tax
    sei
    lda #CD_BASE_BANK
    tam #$40
    bit CD_BASE_DATA
    bmi @absent
    jsr CD_BASE_ENTRY
@restore:
    pha
    txa
    tam #$40
    pla
    plx
    plp
    cmp #$01
    ora #$00
    rts
@absent:
    lda #ERR_BANK_ABSENT
    bra @restore
