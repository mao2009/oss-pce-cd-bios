# Slot $50 MA_DIV8U: BLOCKED_CAPACITY on bank0 headroom

> **Lane C update:** placement is no longer blocked. At origin/main
> `bdd97dd4` the lower `OVERRIDES` region has 213 B headroom below `$E800`; the
> 78 B WRAM-method DEV body links there, leaving 140 B. The measurements and
> the unblock reasoning below are retained as history. Genuine ABI remains
> UNKNOWN and the A/X fixture remains unlinked.

**Status: PREPARED / UNLINKED / BLOCKED_SPEC (spec/ABI freeze) with BLOCKED_CAPACITY (placement).**
The prepared body is `tests/fixtures/div8u/slot_50.s` (69 B, unlinked); `src/overrides/slot_50.s` does **not** exist and the body is **not** linked into any ROM. No dispatcher; caller SP contract unchanged. Genuine reference ABI remains UNKNOWN; the ROM stays DEV only (`release_eligible: false`, reference JSR 0/81). MA_CBASIS remains out of scope. `spec/dev_implementations.json` id 80 stays `NOT_READY` / ABI `UNKNOWN` / `implementation: null`.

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
8 B of headroom at that historical measurement (origin/main `ce7cb341` currently has
10 B). Multibank placement does not help by itself: the dispatcher nets ~57 B.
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
- Byte-shrinking the body to fit 10 B is neither possible for a real 8-bit division nor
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
3 B `jmp`), so a 69 B body needs ~67 B against 10 B of headroom at origin/main
`ce7cb341` (8 B at the historical `fbc089d7` measurement).

Old-main vs new-main capacity numbers: the original "80 B headroom" predates the
merged `$30`/`$31` overrides and other work; the measured value at `fbc089d7` is
8 B. After #1215, experimental frees 203 B (bank0 1847/8192) while normal DEV
was 8 B in that historical measurement. Those low-region figures are historical
and do not choose a placement. At origin/main `ce7cb341`, `OVERRIDES_HI` is the
fixed `$FF7A`-`$FFF5` window (124 B total): `$33` (41 B) + `$47` (62 B) = 103 B
used, **21 B free**, and the lower `OVERRIDES` region has **10 B free**. The
4081 B (`$F005`-`$FFF5`) figure is the historical pre-#1217 measurement only.
`$50` is still unlinked and no placement is chosen.

## Promotion attempt and revert (Refs #90, #1020)

A prior commit (`b48e0ffb`, "feat(dev): promote 0 MA_DIV8U body to OVERRIDES_HI
(DEV only)") placed the body at `src/overrides/slot_50.s` in `OVERRIDES_HI`.
That promotion was reverted by `95422920` ("revert(dev): keep $50 frozen pending
explicit Owner unfreeze; retain capacity analysis") because it lifted the frozen
slot without independent evidence: slot `$50` is frozen as `MA_DIV8U / MA_CBASIS`
with UNKNOWN ABI, and the frozen `$50` DIV8U-vs-CBASIS conflict must be resolved
by an explicit Owner ruling before any implementation or placement. Promoting the
body to `OVERRIDES_HI` did not reconcile the conflict and did not provide genuine
ABI evidence. The capacity analysis itself is retained; only the implementation
placement was reverted.

## Blocker taxonomy (keep distinct)

1. **Capacity problem (BLOCKED_CAPACITY):** the prepared 69 B body does not fit
   the normal DEV bank0 low region below `$E800` (10 B headroom at origin/main
   `ce7cb341`; 8 B at the historical `fbc089d7` measurement), and the
   multibank dispatcher does not fit either. This is a *placement/capacity*
   blocker only. It says nothing about the function's identity or ABI.
2. **DIV8U/CBASIS spec conflict (frozen slot, BLOCKED_SPEC / BLOCKED_ABI):**
   slot `$50` carries two colliding names across sources/generations, the genuine
   System Card 3.0 ABI is UNKNOWN, and the reference JSR gate is closed. This is
   a *spec/ABI-evidence* blocker and requires an explicit Owner ruling to
   unfreeze. It is independent of capacity: even with enough bank0 space, `$50`
   stays frozen until the conflict is resolved.

Neither blocker is resolved by this document. No `$50` placement is chosen:
capacity is **NOT** satisfied in `OVERRIDES_HI` (21 B free < 69 B), and the
spec/ABI freeze also remains. Both the spec/ABI freeze and placement remain.

## Evidence boundaries

Host-only: measured build output, assembled body size, and source-level contract checks.
No linked ROM containing `$50`, no real core, no boot, no ABI verification, no
compatibility claim.

## Re-evaluation after #1215 (merge base `27c2c4a1`, origin/main `0b535ab1`)

`#1215` migrated `$42` MA_DIV16S to bank4 in the experimental profile, freeing
203 B of bank0 headroom there. Normal DEV still keeps `$42` in bank0, so its
low-region budget is unchanged.

| Profile | bank0 used/free | headroom to `$E800` | OVERRIDES_HI tail at that time (pre-#1217; start/end, remaining) |
| --- | --- | --- | --- |
| Normal DEV (`dev-multibank`) | 2042 / 6150 | 8 B | `$F005`-`$FFF5`, 4081 B free |
| Multibank-experimental | 1847 / 6345 | 203 B | `$F005`-`$FFF5`, 4081 B free |

`$50` prepared body: 69 B. Multibank dispatcher for a new slot: 85 B gross,
+80 B net after replacing the 5 B fallback stub. Bank4 currently holds `$42`
(288 B used, 7904 B free); adding the 69 B body there would leave 7835 B free,
so there is no bank4 conflict.

Outcome:
- Normal DEV low region (`OVERRIDES` below `$E800`): BLOCKED at that measurement (8 B < 69 B); at origin/main `ce7cb341` it is 10 B free, still < 69 B.
- Multibank-experimental low region: fits the dispatcher (80 B net <= 203 B),
  but this changes the caller SP contract (dispatcher entry bound), which is
  not approved here.
- `OVERRIDES_HI` tail: a FUTURE OPTION only, and not currently feasible. When
  the tail was 4081 B it could have held the 69 B body directly in both profiles
  with no low-region or SP-contract change, because slot `$50` is a genuinely new
  API slot and may use `OVERRIDES_HI` (Owner ruling 1.A). At origin/main
  `ce7cb341` the fixed window has only 21 B free, so the 69 B body does not fit.
  No placement is chosen; any placement needs explicit Owner approval before
  implementation and is NOT an approved or implemented placement today.

Measured requirements for the future `OVERRIDES_HI` option (do not add them to
the low region and do not merge the two budgets):
- prepared body size: 69 B (`$45`), assembled from `tests/fixtures/div8u/slot_50.s`;
- `OVERRIDES_HI` fixed window: `$FF7A`-`$FFF5`, 124 B total, 21 B free after `$33` (41 B) + `$47` (62 B);
- normal DEV bank0 headroom below `$E800`: 10 B at origin/main `ce7cb341` (historical `fbc089d7`: 8 B; must remain untouched);
- multibank-experimental bank0 headroom below `$E800`: 203 B (must remain untouched).
- Ledger stays `NOT_READY` / `UNKNOWN` / `implementation: null`; no source,
  map, or caller-SP change was made.

## Current capacity after #1217 (OVERRIDES_HI fixed absolute start; origin/main `ce7cb341`)

`#1217` fixed `OVERRIDES_HI` to a fixed absolute start `$FF7A` (see
`src/bank0.cfg`, `tools/build_rom.py` `OVERRIDES_HI_START = 0xFF7A`). At
origin/main `ce7cb341` the tail is no longer the 4081 B `$F005`-`$FFF5` free
region; it is a fixed `$FF7A`-`$FFF5` window of 124 B, with `$33` (41 B) +
`$47` (62 B) = 103 B used and **21 B free**. The lower `OVERRIDES` region has
**10 B free**.

| Item | Value |
| --- | --- |
| OVERRIDES_HI fixed region | `$FF7A`-`$FFF5` = **124 B** maximum |
| $47 MA_ATNI body | **62 B** |
| $50 MA_DIV8U body | **69 B** |
| $47 + $50 combined | **131 B** = **7 B over** the 124 B region (BLOCKED_CAPACITY) |
| $33 EX_DSPOFF body (separate, measured) | **~41 B** |
| $33 + $47 currently linked | **103 B** used, **21 B free** of 124 B |
| $50 alone vs current free | **69 B** > **21 B** -> does not fit |
| $47 + $50 + $33 combined | **172 B** = **48 B over** the 124 B region |

The old 4081 B figure (`$F005`-`$FFF5`) is a **historical measurement
(pre-#1217)** taken at SHA `fbc089d7` (base origin/main before #1206/#1217);
it is retained above for provenance only and is not the current capacity.
No `$50` body is linked: `src/overrides/slot_50.s` does not exist and the
slot stays `NOT_READY` / ABI `UNKNOWN` / `implementation: null` (BLOCKED_SPEC).
