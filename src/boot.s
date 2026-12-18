; DEV-ONLY reset marker, not a boot implementation.
; Reset MPR7=0/vector geometry: spec/rom-contract.json. MPR0..6 are unspecified
; except MPR1 below, which the normal DEV boot sets for the logo call only.
; Does not establish BIOS stack, RAM, interrupt or API preservation contracts.
;
; Normal DEV boot displays the logo once (Issue #1248): MPR1=$F8 (work
; RAM/stack page) and SP=$FF give the wrapper+main call chain its >= $0E
; headroom, then the bank0 wrapper switches MPR6 to bank7, calls the logo
; main at $C000 and restores MPR6. LOGO_DATA_PRESENT=0 (builds without the
; logo bank, e.g. synthetic roots) omits the call entirely; G5 images never
; assemble this file and keep $FF in bank7. No delay/wait/input handling.
;
; BOOT_CD_CONTINUE (Issue #1274): after the logo, the normal DEV boot enters
; src/boot_cd_continue.s, which performs a media-presence check and either
; enters the existing CD load/execute path (cd_entry) or parks safely. It is
; defined only by the normal DEV multibank build; every other build keeps the
; stop loop below byte-identically.
.setcpu "huc6280"
.ifndef LOGO_DATA_PRESENT
LOGO_DATA_PRESENT = 1
.endif
.segment "BOOT"
reset_not_implemented:
    sei
    ldx #$FF             ; X=$FF distinguishes reset from an API call
.if LOGO_DATA_PRESENT
    txs                  ; SP=$FF: stack headroom for the logo call below
    lda #$F8
    tam #$02             ; MPR1 = $F8 (work RAM / stack page, logo contract)
    .import logo_display_call
    jsr logo_display_call
.endif
.ifdef BOOT_CD_CONTINUE
    .import boot_cd_continue
    jmp boot_cd_continue  ; Media check, then cd_entry or a safe park
.endif
@loop:
    bra @loop            ; Never report successful boot

; Interrupt/NMI vectors land here, NOT on the reset entry above: the reset
; body now changes MPR1/SP and calls out (logo), so it is not a pure handler
; (c3 static contract CI-3.05). Maskable IRQs are masked by the SEI above;
; an NMI (if any) parks in this loop instead of re-running the boot setup.
irq_not_implemented:
    bra irq_not_implemented

.segment "VECTORS"
.word irq_not_implemented   ; IRQ2/BRK
.word irq_not_implemented   ; IRQ1/VDC
.word irq_not_implemented   ; Timer
.word irq_not_implemented   ; NMI
.word reset_not_implemented ; Reset
