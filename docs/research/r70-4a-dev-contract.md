# $4A (KEY_BIOS/EX_MEMOPEN) DEV contract (Round 70)

## Evidence sources (genuine natural-path observation)

- `docs/research/4A-genuine-natural-path-observation.md`
- `docs/research/4A-genuine-natural-path-differential.md`
- `docs/research/4A-genuine-read-trace.md` (section 8)

## FACT / INFERENCE / HYPOTHESIS / UNKNOWN

- FACT: 10 genuine natural-path calls plus a Dec19 re-observation recorded constant
  outputs A=$68, X=$83, P=$00 across varied entry A/X/Y/P values.
- FACT: genuine entries had T=0 and ran with MPR1=$F8 (stack in work RAM) as
  required by the JSR itself.
- FACT (genuine, differential record): no net change in WRAM/BRAM/CD-ROM
  RAM/VRAM across any observed call; MPR and SP at the return candidate equal
  entry values in all 10 calls.
- INFERENCE: Y is preserved by the genuine routine (Y at return equals Y at
  entry for both observed values $FF and $00; no mid-body Y change observed).
- DEV design (this body, by construction): nine bytes, no pushes, no memory
  or MMIO access, Y never written; SP/MPR therefore unchanged. These are
  properties of the DEV implementation, not separate genuine observations.
- HYPOTHESIS: the genuine reference ABI matches these constant outputs for all
  callers (not verified; generation differences unknown).
- UNKNOWN: genuine ABI VERIFIED (0/81 unchanged); error cases; non-T=0 behavior;
  callers with MPR1 != $F8; generation differences; whether $4A is DEV_CALLABLE.

## DEV contract table

| Item | Value |
|---|---|
| In | A/X/Y/P not read (varied entries, constant outputs) |
| Preconditions (caller obligations) | MPR1=$F8 with stack in work RAM; T=0 |
| Out | A=$68, X=$83, P=$00 (N,V,D,I,Z,C cleared; T not cleared by the body -- T=0 entry precondition, exit T equals entry T) |
| Preserved | Y, SP, MPR0-7 |
| Clobbered | A, X, flags (P) |
| Stack | balanced; no pushes in body |
| MPR | unchanged |
| Flags/T | P=$00 under the T=0 precondition; the body has no T-clearing instruction |
| Side effects | none (no memory/MMIO writes) |
| Errors | none defined beyond preconditions (out of contract if violated) |

## Capacity

- Body placed in OVERRIDES segment (9 bytes), entry $E0DE jumps to
  `api_slot_4A`. Measured with `make dev-rom` on the built image:
  `headroom_to_overlay` 18 B before this change, 16 B after. The 9-byte
  body minus the removed 5-byte fail-closed stub is a net +4 B (14 B);
  the paired slot_22/slot_3E layout-NOP removal (Round 70 capacity
  recovery, #1192 Phase 3: semantically null NOPs, end parity unchanged)
  recovers 2 B, for a net +2 B. The approved 14 B minimum is exceeded;
  OVERRIDES_HI placement was rejected because that window is exactly
  full (124/124 B).

## G5 separation

- $4A moved from `G5_REQUIRED_API_SLOTS` to `G5_EXCLUDABLE_API_SLOTS`.
- G5 stub images keep the fail-closed stub byte-identical.
- G5 experimental images redirect $E0DE to the unchanged BOOT preservation body
  `src/ex_memopen.s`.
- Normal DEV ROM links the OVERRIDES body in `src/overrides/slot_4A.s`.
- `src/ex_memopen.s` (G5 experimental preservation body) is NOT touched.

## What is NOT claimed

- ABI VERIFIED remains 0/81; reference JSR permitted 0/81; release_eligible=false.
- Generation differences UNKNOWN.
- Error cases UNKNOWN / out of contract.
- NOT DEV_CALLABLE; no owner approval recorded.
