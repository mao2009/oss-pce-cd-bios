; KEY_BIOS / EX_MEMOPEN — slot $4A, entry $E0DE. DEV ROM only.
;
; Project-own DEV override (Issue #84, Round 70). It is written from the
; genuine natural-path observation records, NOT from any proprietary BIOS code:
;   docs/research/4A-genuine-natural-path-observation.md
;   docs/research/4A-genuine-natural-path-differential.md
;   docs/research/4A-genuine-read-trace.md (section 8)
; Genuine observation basis: 10 calls + Dec19 re-observation, constant outputs
; (A=$68, X=$83, P=$00) across varied entries. The genuine System Card ABI
; remains UNKNOWN / UNVERIFIED; this is a DEV-only project spec, not a
; reference ABI claim (ABI VERIFIED 0/81, reference JSR permitted 0/81,
; release_eligible=false unchanged).
;
; In:  A/X/Y/P are NOT read (observed entries varied, outputs constant).
;      Caller preconditions (not enforced in-body, no safe in-body gate):
;        - MPR1=$F8 with the stack in work RAM (the JSR push itself requires
;          it; no in-body check can be safe);
;        - T=0 (immediates are T-sensitive; genuine entries had T=0).
; Out: A=$68, X=$83, P=$00 (N,V,D,I,Z,C cleared; T is NOT cleared by this
;      body -- T=0 is a caller precondition and T stays as entered), Y preserved (body
;      never touches Y), SP balanced, MPR0-7 unchanged, no memory/MMIO side
;      effects (no pushes at all in body).
; G5 exclusion rationale: $4A is moved from G5_REQUIRED_API_SLOTS to
;   G5_EXCLUDABLE_API_SLOTS so G5 stub images keep the fail-closed stub
;   byte-identical; G5 experimental images redirect $E0DE to the unchanged
;   BOOT preservation body src/ex_memopen.s; the normal DEV ROM links this OVERRIDES body
;   body. See tools/build_rom.py decision record.
; NOT DEV_CALLABLE, no owner approval recorded; genuine ABI remains UNKNOWN.
; Provenance: ORIGINAL project-own code, MIT (repository LICENSE), no reference
;        BIOS bytes, no third-party copy.
.setcpu "huc6280"
.segment "OVERRIDES"
.export api_slot_4A
api_slot_4A:
    clv
    clc
    cld
    cli
    ldx #$83
    lda #$68
    rts
