; Issue #1274: normal DEV boot continuation after the logo display.
; DEV-ONLY. NOT a compatible System Card BIOS, NOT a BIOS ABI, NOT DEV_CALLABLE.
;
; src/boot.s jumps here only when assembled with -D BOOT_CD_CONTINUE (the
; normal DEV multibank build). The logo call has already returned with MPR6
; restored. This unit establishes the minimum CD state, observes media
; presence through the existing cd_media_state probe (READ(6) LBA 0), and:
;   * MEDIA_SIGNATURE_OK ($01) -> jmp cd_entry, the existing READ(6)/RAM/execute
;     path in src/cd_load_exec_probe.s (it re-initialises every MPR and SP).
;     This keeps the project synthetic-disc regression unchanged.
;   * MEDIA_UNRECOGNISED ($02) -> guest READ TOC (src/cd_toc_select.s) selects
;     the first DATA track, then the INDEX 01 LBA is handed to the PUBLIC IPL
;     loader core (tests/integration/ipl_loader_rom.s, linked with
;     IPL_SEL_RUNTIME): it reads the information sector at INDEX 01 + 1,
;     validates the PUBLIC fields, loads the body and transfers to IPLJMP.
;     The DEV PCEX path below stays the synthetic-disc regression.
;   * anything else ($03 NO_DATA or a bus/timeout error) -> park at
;     dev_media_halt (state kept in MS_RES=$3F40 and A=X), never issuing the
;     payload READ(6).
;
; The park is a deliberate safe stop, not a boot success. No VDC/IRQ setup is
; added: the loader owns its own CPU/MPR contract and the logo already left
; the VDC in its documented display state.
.setcpu "huc6280"
.segment "BOOT"
.export boot_cd_continue, dev_media_halt
.import cd_media_state, cd_entry
.import cd_toc_select
.import ipl_set_sel

boot_cd_continue:
    cld
    lda #$FF
    tam #$01                 ; MPR0 = hardware I/O ($1800 CD-ROM2)
    lda #$F8
    tam #$02                 ; MPR1 = work RAM ($2000-$3FFF)
    ldx #$FF
    txs                      ; stack page for the JSR below and for cd_entry
    jsr cd_media_state       ; A = X = state; result block at MS_RES ($3F40)
    cmp #$01
    beq @synthetic           ; project synthetic disc: existing LBA 5 path
    cmp #$02
    bne dev_media_halt       ; NO_DATA or a bus/timeout error: park
    lda #$FF                 ; re-state MPR0 straight-line before the next CD
    tam #$01                 ; unit (static MPR contract; already $FF here)
    jsr cd_toc_select        ; READ TOC: first DATA track; A/X/Y = INDEX 01 LBA
    bcs dev_media_halt       ; no data track / timeout / malformed TOC: park
    jmp ipl_set_sel          ; A/X/Y = INDEX 01 LBA -> INFO at INDEX 01+1 -> PUBLIC loader
@synthetic:
    jmp cd_entry             ; existing loader entry: READ(6) LBA 5 -> $2800 -> $3000 -> jmp

; Not a success label: no media, unrecognised media, or a bus/timeout error
; stops here before any payload READ(6). Observed by PC and MS_RES.
dev_media_halt:
    bra dev_media_halt
