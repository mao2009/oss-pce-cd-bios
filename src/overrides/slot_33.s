; EX_DSPOFF - slot $33, candidate entry $E099 (Issue #61). DEV ROM only.
;
; PREPARED, NOT LINKED. This file lives outside src/overrides/ on purpose: the
; normal DEV OVERRIDES segment has no room for it below the $E800 diagnostic
; overlay floor (BLOCKED_CAPACITY). Measured on main 4c169997 with main's
; $30/$31 from dev.map: without $33 OVERRIDES ends at $E7F7 (8 bytes below the
; $E7FF limit); linking this standalone 41-byte $33 body (net +36 bytes after
; reclaiming the 5-byte fallback stub) ends at $E81B, 28 bytes beyond the limit
; (exclusive end $E81C vs floor $E800). Banking $33 would raise its caller SP
; bound from $05 to >= $0A, which Owner ruling 1.A forbids for existing caller
; bounds (docs/1020-multibank-formal.md). It is
; reviewed project-own source kept ready for a later capacity decision;
; tools/build_rom.py:overrides() does not link it, so $33 stays a stub and
; spec/dev_implementations.json keeps implementation: null (26/81 DEV, 55
; stubs). Do not copy it into src/overrides/ without resolving the capacity.
;
; Project-own routine, NOT the reference System Card EX_DSPOFF ABI (remains UNVERIFIED).
; Clears the HuC6270 background and sprite display bits (CR R05, bit 7: BB
; background, bit 6: SB sprite) and preserves every other CR bit via a work-RAM
; shadow. Public hardware facts used (no BIOS code): NEC HuC6270 manual
; (R05 bit 7 = BB; bit 6 = SB) and the pinned Geargrafx hardware notes
; (huc6270.h k_register_mask[5] = 0x1FFF, RenderLine latched_cr & 0x80/0x40).
; Sibling entries EX_SPRON ($30, Issue #58) and EX_SPROFF ($31, Issue #59) are
; separate DEV routines in slot_30.s/slot_31.s that share this shadow discipline.
;
; Why a shadow: the pinned Geargrafx core returns the stale m_read_buffer (only
; VRAM reads update it; see huc6270.cpp ReadRegister/ProcessVramRead) for a CR
; data-port read, and portable practice keeps RAM copies (HuDK vdc_crl/vdc_crh;
; vdcdox names VRR the only valid data-port read). A port read-modify-write
; would therefore destroy the other CR bits on the verification platform, so
; the DEV contract owns CR low in work RAM instead of reading the port.
;
;   shadow: $2502 = CR-low image (this family's single writer for CR low),
;           $2503 = $A5 iff initialized, $2504 reserved (CR-high image for the
;           $2F-$33 display family, which shares this discipline).
;           $2503 == $A5 is ONLY an initialization marker: it records that the
;           shadow was seeded, and does NOT prove the shadow still matches the
;           real VDC CR. Any direct CR write that bypasses this family (port
;           ST1/ST2 to R05, or another routine touching CR) silently desyncs the
;           shadow, and the next call will then rewrite CR from the stale image.
;           MPR1 must map work RAM ($F8) when calling (same precondition as
;           EX_RND's $2500/$2501 state); the routine does not remap MPR1.
;   sync responsibility: the CALLER owns synchronization. While using this
;           family, never write VDC CR directly; if any code path writes CR
;           outside this family, the caller must re-seed $2502/$2503 before
;           the next call. Out-of-sync state is out of contract: behavior
;           is defined only as "CR low := f(stale shadow)" (no error is
;           reported), so a desynced caller gets a wrong-but-deterministic CR.
;   competing VDC users audited: EX_SETWRT (slot $3A) touches only MAWR (R00,
;           leaves AR=0) and never CR; no other in-tree routine writes VDC CR.
;           The only writers of $2502/$2503 are this family and the caller's own
;           seeding code. Because no mechanism can observe a bypassing CR write,
;           this API is generally callable ONLY under the no-direct-CR-write
;           discipline above; without it, correct operation cannot be claimed.
;           DEV ONLY in any case (release_eligible: false).
;   in : nothing read (A/X/Y are not inputs; X/Y are never written either).
;   ok (shadow initialized): VDC CR low = shadow & $3F (BB+SB cleared, every
;        other bit kept); shadow published to $2502; CR high untouched; C=0
;        (same result convention as EX_SETWRT). A, X, Y, MPRs, N/Z/V/D/I/T
;        preserved.
;   reject (shadow not initialized): no VDC write and no shadow write; no RAM
;        write outside the call's own transient stack slots (see below), C=1.
;        A, X, Y, MPRs and other flags preserved. Seed $2502/$2503 from work
;        RAM before the first call (the harness does this).
;   side effects: ST0 selects VDC register 5 (AR left at 5, documented per the
;        per-API convention: SETWRT leaves AR=0/MAWR). CR low rewritten on ok.
;        The new BB/SB value is effective from the next horizontal display period.
;        Work RAM $2502/$2503 is the owned shadow (see above); otherwise no
;        zero-page, VRAM, joypad, CD, ADPCM or BURAM access.
;   window: MPR0 = $FF while touching the VDC ports at $0000/$0002, IRQs masked
;        (SEI); MPR0 restored before RTS. Same discipline as EX_SETWRT (slot $3A).
;        MPR1 (stack page $2100-$21FF) is never remapped. NMI assumed absent.
;        The validity check runs before the window so the MPR0 window stays one
;        straight-line run (static-analysis contract).
;   stack: max 3 bytes simultaneous below the JSR return (flags, A, MPR0);
;        caller SP (before JSR) must be >= $05. SP=$04 or lower is out of
;        contract. PHP/PHA DO write stack RAM, so "no RAM write" would be
;        inaccurate: the transient pushes touch exactly $21(caller_SP)..$21
;        (caller_SP-3) on the reject path (JSR return address + PHP + PHA) and
;        additionally $21(caller_SP-4) on the ok path (MPR0 save), all inside
;        the caller's own stack area and balanced before RTS (SP restored; the
;        written bytes keep their pushed values). The ok path additionally
;        publishes the new image to the owned shadow at $2502 (that is the
;        intended publish, not an incidental write); the reject path writes no
;        shadow. No other RAM is written on either path: no sentinel,
;        zero-page, VRAM, joypad, CD, ADPCM or BURAM access. The real-core
;        harness therefore allows only STORE, shadow, sentinel and
;        $21(SP-4)..$21(SP) in its loaded/cold RAM diff.
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;   Reference-survey note (HYPOTHESIS, not a contract): Zeograd's tentative table
;        says EX_DSPOFF "clears bit 6+7 in $20F3. It does not update the VDC reg #5!"
;        (siblings: BGON sets bit 7, BGOFF clears bit 7, SPRON sets bit 6, SPROFF
;        clears bit 6, DSPON sets bits 6+7). The $20F3 address disagrees with that
;        page's own register table ($20F3 = current VDC register selected;
;        $20F7 = value of VDC reg #5), so the shadow address is unresolved. This
;        DEV routine intentionally DIFFERS from Zeograd on the "no VDC update"
;        note: like slot_2E.s (EX_BGON) it writes the new CR low to the VDC
;        immediately. Do not use this file as evidence for the reference ABI.
;   Provenance: ORIGINAL project-own code, MIT (repository LICENSE), no reference
;        BIOS bytes, no third-party copy.
; Real-core evidence: BLOCKED (no $33 override is linked, so there is no entry to call).
;        The prepared probe design is preserved in docs/61-dspoff-contract.md.
; The host model tests/host/test_ex_dspoff_prepared_dev.py checks the contract only, not these bytes.
.setcpu "huc6280"
.segment "OVERRIDES_HI"
.export api_slot_33
api_slot_33:
    php                       ; save caller P
    pha                       ; save caller A (scratch below; restored on exit)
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
    and #$3F                  ; clear BB+SB (bits 7+6), keep every other bit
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
