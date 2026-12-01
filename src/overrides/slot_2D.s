; EX_IRQOFF — slot $2D, candidate entry $E087. DEV ROM only (Issue #55).
;
; Project-own routine, NOT the reference System Card EX_IRQOFF ABI (remains UNVERIFIED).
; Genuine inputs/outputs, work-RAM, VDC (CR IE bit 3), IRQ-controller (IDR/IRR),
; status (SR), handler/vector, timing and error behavior are UNKNOWN per
; docs/55-ex-irqoff-contract.md; this DEV implementation claims none of them.
; No reference code is used or copied. No VDC, IRQ-controller, timer, joypad,
; CD, ADPCM or BURAM access is performed.
;
; DEV contract (mask-only, project-own):
;   in : nothing read (A/X/Y are not inputs and are left untouched).
;   out: CPU I flag := 1 (interrupts masked); every other P bit (N/Z/V/D/C/T)
;        reflects the caller's P (preserved — SEI touches I only).
;   kept: A, X, Y, SP, and all MPRs. No zero-page, work-RAM, VRAM, PSG, joypad,
;         VDC, CD, ADPCM, or BURAM state is touched.
;   stack: balanced (the JSR return address is the only transient use; RTS returns
;          to the caller with SP unchanged). Caller SP (before JSR) must be >= $02
;          so the JSR/RTS pair itself is well-defined; no extra stack is consumed.
;   ABI remains UNVERIFIED and this ROM stays DEV ONLY (release_eligible: false).
; The host model tests/host/test_055_ex_irqoff_dev.py checks the contract only,
; not these bytes.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_2D
api_slot_2D:
    sei                       ; DEV mask: I := 1 (the only guest-visible effect)
    rts
