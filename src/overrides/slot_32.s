; EX_DSPON — slot $32, candidate entry $E096. DEV ROM only (Issue #60).
;
; Project-own routine, NOT the reference System Card EX_DSPON ABI (remains UNVERIFIED).
; Sets the HuC6270 background and sprite display bits (CR R05, bit 7: BB background,
; bit 6: SB sprite) and preserves every other CR bit via a work-RAM shadow. Public
; hardware facts used (no BIOS code): NEC HuC6270 manual (R05 bit 7 = BB; bit 6 = SB)
; and the pinned Geargrafx hardware notes (huc6270.h k_register_mask[5] = 0x1FFF,
; RenderLine latched_cr & 0x80/0x40).
;
; Why a shadow: the pinned Geargrafx core returns the stale m_read_buffer (only
; VRAM reads update it; see huc6270.cpp ReadRegister/ProcessVramRead) for a CR
; data-port read, and portable practice keeps RAM copies. A port read-modify-write
; would therefore destroy the other CR bits on the verification platform, so the
; DEV contract owns CR low in work RAM instead of reading the port.
;
;   shadow: $2502 = CR-low image (this family's single writer for CR low),
;           $2503 = $A5 iff initialized, $2504 reserved (CR-high image for the
;           future $2F-$33 family, which shares this discipline).
;           $2503 == $A5 is ONLY an initialization marker: it records that the
;           shadow was seeded, and does NOT prove the shadow still matches the
;           real VDC CR. Any direct CR write that bypasses this family silently
;           desyncs the shadow, and the next call will then rewrite CR from the
;           stale image. MPR1 must map work RAM ($F8) when calling (same
;           precondition as EX_RND/EX_BGON/EX_DSPOFF family); the routine does
;           not remap MPR1.
;   sync responsibility: the CALLER owns synchronization. While using this family,
;           never write VDC CR directly; if any code path writes CR outside this
;           family the caller must re-seed $2502/$2503 before the next call.
;           Out-of-sync state is out of contract: behavior is defined only as
;           "CR low := stale shadow | $C0" (no error is reported).
;   competing VDC users audited: EX_SETWRT (slot $3A) touches only MAWR (R00,
;           leaves AR=0) and never CR; the only in-tree writers of $2502/$2503
;           are this family and the caller's own seeding code.
;   in : nothing read (A/X/Y are not inputs; X/Y are never written either).
;   ok (shadow initialized): VDC CR low = shadow | $C0 (BB+SB set); shadow updated;
;        CR high untouched; C=0 (same result convention as EX_SETWRT/EX_BGON).
;        A, X, Y, MPRs, N/Z/V/D/I/T preserved.
;   reject (shadow not initialized): no VDC write and no RAM write outside the
;        call's own transient stack slots; C=1. A, X, Y, MPRs and other flags
;        preserved. Seed $2502/$2503 from work RAM before the first call.
;   side effects: ST0 selects VDC register 5 (AR left at 5). CR low rewritten on ok.
;        The new BB/SB values are effective from the next horizontal display period.
;        Work RAM $2502/$2503 is the owned shadow; otherwise no zero-page, VRAM,
;        joypad, CD, ADPCM or BURAM access.
;   window: MPR0 = $FF while touching the VDC ports at $0000/$0002, IRQs masked
;        (SEI); MPR0 restored before RTS. Same discipline as EX_BGON/EX_SETWRT.
;        MPR1 (stack page $2100-$21FF) is never remapped. NMI assumed absent.
;   stack: max 3 bytes simultaneous below the JSR return (flags, A, MPR0);
;        caller SP (before JSR) must be >= $05. SP=$04 or lower is out of contract.
;        Transient pushes touch only $21(caller_SP)..$21(caller_SP-3) on reject and
;        additionally $21(caller_SP-4) on ok, all inside caller stack and balanced.
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;   Reference-survey note (HYPOTHESIS, not a contract): Zeograd's tentative table
;        says EX_DSPON "sets bit 6+7 in $20F3. It does not update the VDC reg #5!"
;        (sibling of EX_DSPOFF/EX_BGON/EX_BGOFF/EX_SPRON/EX_SPROFF). The $20F3 address
;        disagrees with that page's own register table ($20F3 = current VDC register
;        selected; $20F7 = value of VDC reg #5), so the shadow address is unresolved.
;        This DEV head intentionally DIFFERS from Zeograd on the "no VDC update" note:
;        like slot_2E.s (EX_BGON) and the EX_DSPOFF CR-family head, it writes the new
;        CR low to the VDC immediately. Do not use this file as evidence for the
;        reference ABI.
;   Provenance: ORIGINAL project-own code, MIT (repository LICENSE), no reference
;        BIOS bytes, no third-party copy.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_32
api_slot_32:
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
    ora #$C0                  ; set BB+SB (background + sprite display on)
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
