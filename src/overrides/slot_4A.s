; EX_MEMOPEN preservation-only experimental body -- slot $4A, DEV override.
;
; Promoted from BOOT-region ex_memopen_entry (src/ex_memopen.s) into the
; normal DEV ROM OVERRIDES_HI segment as an experimental DEV override.
; NOT the genuine KEY_BIOS/EX_MEMOPEN ABI (UNKNOWN/BLOCKED).
.setcpu "huc6280"
.segment "OVERRIDES_HI"
.export api_slot_4A
api_slot_4A:
EX_MEMOPEN_BODY_ONLY = 1
.include "../ex_memopen.s"
