# Slot $50 MA_DIV8U: BLOCKED_CAPACITY on bank0 headroom

**Status: IMPLEMENTED in OVERRIDES_HI (DEV only). `src/overrides/slot_50.s` placed in OVERRIDES_HI; no dispatcher; caller SP contract unchanged.**
Genuine reference ABI remains UNKNOWN; the ROM stays DEV only (`release_eligible: false`,
reference JSR 0/81). MA_CBASIS remains out of scope.

The prepared body and its project contract are `tests/fixtures/div8u/slot_50.s` and
`docs/90-ma-div8u-contract.md`. `spec/dev_implementations.json` id 80 stays `NOT_READY`
with `implementation: null`.

## Measured bank0 budget (base origin/main `fbc089d7`, pinned cc65 `71746c8`)

| Item | Value |
| --- | --- |
| Normal DEV profile | `dev-multibank` (`spec/multibank_map_dev.json`), `python3 tools/build_rom.py --mode debug` |
| bank0 | used **2042**/8192, free 6150, `headroom_to_overlay` **8 B** below `$E800` |
| Archived `$50` body (`archive/div8u-dev-20261211:src/overrides/slot_50.s`) | **69 B** (`$45`) assembled |
| Multibank dispatcher (`src/trampoline/far_call.inc` instance) | 62 B; after replacing the 5-byte fallback stub, net **~57 B** in bank0 |

Direct single-bank wiring would need 69 B minus the 2 B table-entry saving (the fallback
`ldx #slot; jmp api_unimplemented` is 5 B, the override `jmp` is 3 B), i.e. ~67 B against
8 B of headroom. Multibank placement does not help by itself: the dispatcher nets ~57 B.
Neither path fits without eroding the `$E800` overlay floor.

The earlier "80 B headroom" figure in the task material predates the current main
(slot `$30`/`$31` EX_SPRON/EX_SPROFF overrides and other merged work). It is not the
measured value at `fbc089d7`.

## Why this is blocked

- `$E800` is a hard invariant; the experimental profile already rejects builds that
  erode it, and the normal DEV profile must not be re-baselined.
- A capacity-companion migration (moving another bank0 override into its own bank) is a
  separate approved work unit that depends on #1202 and is not part of this lane.
- A bank0 budget change is not approved.
- Byte-shrinking the body to fit 8 B is neither possible for a real 8-bit division nor
  the project's preferred response (AGENTS.md: resolve capacity by bank placement).

## Unblock condition

After #1202 merges and the `$42` MA_DIV16S migration frees bank0, `$50` can be placed
(either directly if the freed space exceeds the body, or through the multibank
dispatcher). Placement then needs its own stack-bound row, pin re-baseline decision,
and re-review. Until then the body stays an unlinked fixture.

## Capacity number reconciliation (review fix)

The earlier measurements cite two different dispatcher figures; they are not
contradictory, they describe different dispatcher kinds:

- **62 B** (`src/trampoline/far_call.inc` instance) is the *shared* multibank
  dispatcher template; replacing the 5 B fallback stub (`ldx #slot; jmp api_unimplemented`)
  with the 3 B override `jmp` reclaims 2 B, netting **~57 B** in bank0.
- **85 B** is the *per-new-slot* multibank dispatcher variant evaluated for slot
  $50 in the re-evaluation; replacing the same 5 B fallback stub reclaims 5 B,
  netting **80 B** in bank0.

Direct single-bank wiring reclaims only the 2 B table-entry saving (5 B stub ->
3 B `jmp`), so a 69 B body needs ~67 B against 8 B of headroom.

Old-main vs new-main capacity numbers: the original "80 B headroom" predates the
merged `$30`/`$31` overrides and other work; the measured value at `fbc089d7` is
8 B. After #1215, experimental frees 203 B (bank0 1847/8192) while normal DEV
remains 8 B. Neither low-region figure changes the placement chosen here:
OVERRIDES_HI holds the 69 B body directly in both profiles (4081 B free) without
any dispatcher or caller-SP-contract change.

## Evidence boundaries

Host-only: measured build output, assembled body size, and source-level contract checks.
No linked ROM containing `$50`, no real core, no boot, no ABI verification, no
compatibility claim.
