# Slot $50 MA_DIV8U: BLOCKED_CAPACITY on bank0 headroom

**Status: BLOCKED_CAPACITY. No `src/overrides/slot_50.s`, no map entry, no normal bank0 change.**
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

## Evidence boundaries

Host-only: measured build output, assembled body size, and source-level contract checks.
No linked ROM containing `$50`, no real core, no boot, no ABI verification, no
compatibility claim.
