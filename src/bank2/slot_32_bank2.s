; EX_DSPON — slot $32 bank2 body for normal-dev multibank profile (Issue #60).
; Dispatcher-entry precondition: follows far_call.inc (body S>=2 + dispatcher 6);
; caller SP must be >= $05 before public JSR (see stack note). MPR6 managed by
; trampoline; MPR7 stays bank0. Algorithm identical to src/overrides/slot_32.s.
; DEV ONLY / EXPERIMENTAL; ABI UNVERIFIED; release_eligible: false.
;
; Project-own routine, NOT the reference System Card EX_DSPON ABI (remains UNVERIFIED).
; Sets the HuC6270 background and sprite display bits (CR R05, bit 7: BB background,
; bit 6: SB sprite) and preserves every other CR bit via a work-RAM shadow. Public
; hardware facts used (no BIOS code): NEC HuC6270 manual (R05 bit 7 = BB; bit 6 = SB)
; and the pinned Geargrafx hardware notes (huc6270.h k_register_mask[5] = 0x1FFF,
; RenderLine latched_cr & 0x80/0x40).
;
; Shadow/contract/side effects: see src/overrides/slot_32.s (authoritative notes).
.setcpu "huc6280"
.segment "CODE"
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
