; EX_SPROFF — slot $31, candidate entry $E093. DEV ROM only (Issue #59).
;
; Project-own routine, NOT the reference System Card EX_SPROFF ABI (remains UNVERIFIED).
; Clears the HuC6270 sprite-display bit (CR R05, bit 6: SB) and preserves every
; other CR bit via a work-RAM shadow. Public hardware facts used (no BIOS code):
; NEC HuC6270 manual (R05 bit 7 = BB background, bit 6 = SB sprite) and the
; pinned Geargrafx hardware notes (huc6270.h k_register_mask[5] = 0x1FFF,
; RenderLine latched_cr & 0x80/0x40).
;
; Why a shadow: the pinned Geargrafx core returns the stale m_read_buffer (only
; VRAM reads update it) for a CR data-port read, and portable practice keeps RAM
; copies. A port read-modify-write would destroy the other CR bits on the
; verification platform, so the DEV contract owns CR low in work RAM instead of
; reading the port.
;
;   shadow: $2502 = CR-low image (this family's single writer for CR low),
;           $2503 = $A5 iff initialized, $2504 reserved (CR-high image for the
;           $2E-$33 family, which shares this discipline).
;           $2503 == $A5 is ONLY an initialization marker: it records that the
;           shadow was seeded, and does NOT prove the shadow still matches the
;           real VDC CR. Any direct CR write that bypasses this family silently
;           desyncs the shadow, and the next call rewrites CR from the stale
;           image. MPR1 must map work RAM ($F8) when calling (same precondition
;           as EX_RND/EX_BGON/EX_DSPON); the routine does not remap MPR1.
;   sync responsibility: the CALLER owns synchronization. While using this family,
;           never write VDC CR directly; if any code path writes CR outside this
;           family the caller must re-seed $2502/$2503 before the next call.
;           Out-of-sync state is out of contract: behavior is defined only as
;           "CR low := stale shadow & $BF" (no error is reported).
;   competing VDC users audited: EX_SETWRT (slot $3A) touches only MAWR (R00,
;           leaves AR=0) and never CR; the only in-tree writers of $2502/$2503
;           are this family and the caller's own seeding code.
;   in : nothing read (A/X/Y are not inputs; X/Y are never written either).
;   ok (shadow initialized): VDC CR low = shadow & $BF (SB cleared, BB and every
;        other bit kept); shadow updated; CR high untouched; C=0 (same result
;        convention as EX_SETWRT/EX_BGOFF). A, X, Y, MPRs, N/Z/V/D/I/T preserved.
;   reject (shadow not initialized): no VDC write and no RAM write outside the
;        call's own transient stack slots; C=1. A, X, Y, MPRs and other flags
;        preserved. Seed $2502/$2503 from work RAM before the first call.
;   side effects: ST0 selects VDC register 5 (AR left at 5). CR low rewritten on
;        ok. The new SB value is effective from the next horizontal display
;        period. Work RAM $2502/$2503 is the owned shadow; otherwise no
;        zero-page, VRAM, joypad, CD, ADPCM or BURAM access.
;   window: MPR0 = $FF while touching the VDC ports at $0000/$0002, IRQs masked
;        (SEI); MPR0 restored before RTS. MPR1 (stack page $2100-$21FF) is never
;        remapped. NMI assumed absent. The validity check runs before the window.
;   stack: max 3 bytes simultaneous below the JSR return (flags, A, MPR0);
;        caller SP (before JSR) must be >= $05. SP=$04 or lower is out of contract.
;        Transient pushes touch only $21(caller_SP)..$21(caller_SP-3) on reject
;        and additionally $21(caller_SP-4) on ok, all inside caller stack and
;        balanced before RTS.
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;   Reference-survey note (HYPOTHESIS, not a contract): Zeograd's tentative table
;        says EX_SPROFF "clears bit 6 in $20F3. It does not update the VDC reg #5!"
;        (sibling of EX_DSPON/EX_BGON/EX_BGOFF/EX_SPRON). The $20F3 address
;        disagrees with that page's own register table ($20F3 = current VDC
;        register selected; $20F7 = value of VDC reg #5), so the shadow address is
;        unresolved. This DEV head intentionally DIFFERS from Zeograd on the
;        "no VDC update" note: like slot_2F.s (EX_BGOFF) and slot_32.s (EX_DSPON)
;        it writes the new CR low to the VDC immediately. Do not use this file as
;        evidence for the reference ABI.
;   Provenance: ORIGINAL project-own code, MIT (repository LICENSE), no reference
;        BIOS bytes, no third-party copy.
; Real-core evidence: tests/integration/geargrafx_dev_spr.py (pinned Geargrafx, DEV ROM),
;        judged against the independent vdc_cr probe observation (GetState()->R[5]).
; The host model tests/host/test_ex_spron_sproff_dev.py checks the contract only,
;        not these bytes.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_31
api_slot_31:
    php
    pha                       ; caller A (scratch below; restored on exit)
    lda $2503                 ; shadow valid? (MPR1=$F8 work RAM; absolute form)
    cmp #$A5
    bne @reject
    sei                       ; no IRQ while MPR0 points at the I/O page
    tma #$01                  ; A = caller MPR0
    pha                       ; save MPR0 (3 pushes max: flags, A, MPR0)
    lda #$FF
    tam #$01                  ; MPR0 = $FF: VDC ports at $0000/$0002 (stack unaffected)
    st0 #$05                  ; select VDC register 5 (CR)
    lda $2502                 ; CR-low image
    and #$BF                  ; clear SB (sprite display off)
    sta $2502                 ; publish the new image first
    sta a:$0002               ; CR low = image (ST1; high byte never touched)
    pla                       ; A = caller MPR0
    tam #$01                  ; restore MPR0
    pla                       ; A = caller A
    plp                       ; restores caller flags incl. C
    clc                       ; ok: C=0 (same result convention as EX_SETWRT)
    rts
@reject:
    pla                       ; reject: A = caller A (nothing written anywhere)
    plp                       ; restores caller flags
    sec                       ; uninitialized shadow: C=1 (no other flag changed here)
    rts
