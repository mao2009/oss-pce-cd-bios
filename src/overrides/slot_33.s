; EX_DSPOFF ($33) + shared $30/$31/$33 display-control family body. DEV ROM only (Issue #61).
;
; Project-own routine, NOT the reference System Card EX_DSPOFF ABI (remains UNVERIFIED).
; Clears the HuC6270 background and sprite display bits (CR R05, bit 7: BB
; background, bit 6: SB sprite) and preserves every other CR bit via a work-RAM
; shadow. Public hardware facts used (no BIOS code): NEC HuC6270 manual
; (R05 bit 7 = BB; bit 6 = SB) and the pinned Geargrafx hardware notes
; (huc6270.h k_register_mask[5] = 0x1FFF, RenderLine latched_cr & 0x80/0x40).
;
; Family: $30 EX_SPRON (ORA bit 6), $31 EX_SPROFF (AND ~bit 6) and $33 EX_DSPOFF
; (AND ~bits 7+6) share this one body so the three 2-byte-mask entries fit the
; bank0 OVERRIDES budget below the $E800 diagnostic overlay floor without
; touching any other API. Entry modules src/overrides/slot_30.s and slot_31.s
; each link a 6-byte head (PHX; LDX #selector; JMP cr_family_common); this
; module holds the head for $33 and the shared body. Selector: X = 0 -> $30,
; 1 -> $31, 2 -> $33 (X is caller state: saved by PHX and restored by PLX on
; both paths). The AND/OR masks are read from the two 3-byte tables below.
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
;           outside this family (including the $2E/$2F/$32 siblings, which
;           share the same shadow), the caller must re-seed $2502/$2503 before
;           the next call. Out-of-sync state is out of contract: behavior is
;           defined only as "CR low := f(stale shadow)" (no error is reported),
;           so a desynced caller gets a wrong-but-deterministic CR.
;   competing VDC users audited: EX_SETWRT (slot $3A) touches only MAWR (R00,
;           leaves AR=0) and never CR; no other in-tree routine writes VDC CR.
;           The only writers of $2502/$2503 are this family and the caller's own
;           seeding code. Because no mechanism can observe a bypassing CR write,
;           this API is generally callable ONLY under the no-direct-CR-write
;           discipline above; without it, correct operation cannot be claimed.
;           DEV ONLY in any case (release_eligible: false).
;   in : nothing read (A/X/Y are not inputs; X is transiently used as the family
;        selector and restored before return).
;   ok (shadow initialized): VDC CR low = (shadow & and_mask[sel]) | or_mask[sel];
;        shadow updated; CR high untouched; C=0 (same result convention as
;        EX_SETWRT). A, X, Y, MPRs, N/Z/V/D/I/T preserved.
;        $30: or_mask=$40, and_mask=$FF (SB set). $31: or=$00, and=$BF (SB clear).
;        $33: or=$00, and=$3F (BB+SB clear).
;   reject (shadow not initialized): no VDC write and no RAM write outside the
;        call's own transient stack slots (see below), C=1. A, X, Y,
;        MPRs and other flags preserved. Seed $2502/$2503 from work RAM before
;        the first call (the harness does this).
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
;   stack: max 4 bytes simultaneous below the JSR return (saved X, flags, A,
;        MPR0); caller SP (before JSR) must be >= $06. SP=$05 or lower is out of
;        contract. PHP/PHA/PHX (and the caller's own JSR) DO write stack RAM, so
;        "no RAM write" would be inaccurate: the transient pushes touch exactly
;        $21(caller_SP)..$21(caller_SP-4) on the reject path (JSR return address
;        + PHX + PHP + PHA) and additionally $21(caller_SP-5) on the ok path
;        (MPR0 save), all inside the caller's own stack area and balanced before
;        RTS (SP restored; the written bytes keep their pushed values). No other
;        RAM is written on either path: no shadow, sentinel, zero-page, VRAM,
;        joypad, CD, ADPCM or BURAM access. The real-core harness therefore
;        allows only STORE, shadow, sentinel and $21(SP-5)..$21(SP) in its
;        loaded/cold RAM diff - the rest of the stack page is checked, not
;        blanket-excluded.
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
;   Reference-survey note (HYPOTHESIS, not a contract): Zeograd's tentative table
;        says EX_DSPOFF "clears bit 6+7 in $20F3. It does not update the VDC reg #5!"
;        (siblings: BGON sets bit 7, BGOFF clears bit 7, SPRON sets bit 6, SPROFF
;        clears bit 6, DSPON sets bits 6+7). The $20F3 address disagrees with that
;        page's own register table ($20F3 = current VDC register selected;
;        $20F7 = value of VDC reg #5), so the shadow address is unresolved. This
;        DEV family intentionally DIFFERS from Zeograd on the "no VDC update" note:
;        like slot_2E.s (EX_BGON) it writes the new CR low to the VDC immediately.
;        Do not use this file as evidence for the reference ABI.
;   Provenance: ORIGINAL project-own code, MIT (repository LICENSE), no reference
;        BIOS bytes, no third-party copy.
; Real-core evidence: tests/integration/geargrafx_dev_cr_family.py (pinned Geargrafx, DEV ROM),
;        judged against the independent vdc_cr probe observation (GetState()->R[5]).
; The host model tests/host/test_cr_family_30_31_33_dev.py checks the contract only, not these bytes.
.setcpu "huc6280"
.segment "OVERRIDES"
.export cr_family_common
.export api_slot_33
api_slot_33:
    php                       ; save caller P
    pha                       ; save caller A
    phx                       ; save caller X (selector scratch below)
    ldx #$02                  ; family selector: 2 = $33 EX_DSPOFF
    jmp cr_family_common

; Shared body for $30/$31/$33. Entered with P, A and X already saved on the
; stack and X = selector (0/$30, 1/$31, 2/$33); every exit restores P/A/X.
cr_family_common:
    lda $2503                 ; shadow valid? (MPR1=$F8 work RAM; absolute form)
    cmp #$A5
    bne @reject
    sei                       ; no IRQ while MPR0 points at the I/O page
    tma #$01                  ; A = caller MPR0
    pha                       ; save MPR0
    lda #$FF
    tam #$01                  ; MPR0 = $FF: VDC ports at $0000/$0002 (stack unaffected)
    st0 #$05                  ; select VDC register 5 (CR)
    lda $2502                 ; CR-low image
    and cr_family_and,x       ; per-entry AND mask (table below)
    ora cr_family_or,x        ; per-entry OR mask (table below)
    sta $2502                 ; publish the new image first
    sta a:$0002               ; CR low = image (ST1; high byte never touched)
    pla                       ; A = caller MPR0
    tam #$01                  ; restore MPR0
    plx                       ; X = caller X (pop order: MPR0, X, A, P)
    pla                       ; A = caller A
    plp                       ; restores caller flags incl. C (PLX's N/Z discarded)
    clc                       ; ok: C=0 (same result convention as EX_SETWRT)
    rts
@reject:
    plx                       ; reject: pop order X, A, P (nothing else written)
    pla                       ; A = caller A
    plp                       ; restores caller flags
    sec                       ; uninitialized shadow: C=1 (no other flag changed here)
    rts

; Selector-indexed CR-low masks (data, never executed):
;   X=0 $30 EX_SPRON : keep every bit, then set SB
;   X=1 $31 EX_SPROFF: clear SB
;   X=2 $33 EX_DSPOFF: clear BB+SB
cr_family_and:
    .byte $FF, $BF, $3F
cr_family_or:
    .byte $40, $00, $00
