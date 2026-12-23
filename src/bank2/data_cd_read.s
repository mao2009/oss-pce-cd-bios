; CD_READ bank2 data unit (Issue #12, Lane F Round 44). DEV ONLY / UNVERIFIED.
;
; Data side of the bank2 code+data unit (same pattern as the bank7 logo unit,
; Issue #1266). Linked together with src/bank2/code_cd_read.s by src/bank2.cfg;
; spec/multibank_map_dev.json declares bank2 as role code_data.
;
; The bank0 wrapper (src/overrides/slot_03.s) switches MPR6 to bank2 and checks
; cd_read_signature BEFORE calling the engine. When the bank is absent (G5
; bank0-only images leave every other bank $FF) the check fails and the wrapper
; returns project error 9 instead of executing padding. This is a DEV guard, not
; a System Card behaviour and not a substitute for the G5 table redirect.
;
; ABI UNVERIFIED; no reference BIOS code or data is used or copied.
.setcpu "huc6280"
.segment "DATA"
.export cd_read_signature, cd_read_version
cd_read_signature:
    ; Little-endian 16-bit $C35A: the bank0 wrapper compares the low byte
    ; ($5A) at $D000 first and the high byte ($C3) at $D001, matching ca65's
    ; .word/$C35A order. Big-endian here would make every call take the
    ; "bank absent" path (error 9), which the real-core integration caught.
    .byte $5A, $C3          ; "CR" marker checked by the bank0 wrapper
cd_read_version:
    .byte 1                 ; project contract revision, informational only
