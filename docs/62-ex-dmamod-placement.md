# $34 EX_DMAMOD placement and bring-up preparation (Issue #62)

Status: **DEV ONLY. PROJECT_SPEC_ONLY. Genuine System Card ABI UNVERIFIED /
HYPOTHESIS. `release_eligible: false`.** This note adds no implementation and
changes no ABI, release, or reference-JSR gate. It reuses the existing `$34`
artifacts instead of restating them.

No reference BIOS was read, disassembled, executed, or copied. No commercial
media was accessed. `./rom/` was not touched (no existence check, listing, or
read).

Branch basis: `round7/laneD-exdmamod`, now synced with `origin/main`
`3be78adc` by a normal merge. Counts are therefore main's **28 implemented /
81 entries (53 stubs)**; §3's older capacity table remains historical where it
differs. `$34` is still not linked, so these counts do not move.

## 1. Existing artifacts (reuse map)

| Need | Existing artifact | State |
|------|-------------------|-------|
| DEV contract (registers, flags, stack, MPR, IRQ, RAM, VDC window, fail-closed) | `docs/62-ex-dmamod-contract.md` §3 rows 1-12 | Normative, complete |
| Four stack bounds and P/flag layers | `docs/62-ex-dmamod-predev.md` §3.1/§3.2, `tests/fixtures/ex_dmamod_contract.json` | Normative, fixture-checked |
| Bank2 body | `src/bank2/slot_34_bank2.s` (40 B) | Implemented, mb-exp only |
| Bank0 dispatcher | `src/trampoline/multibank_dispatcher_34.s` + `far_call.inc` | Implemented, mb-exp only |
| Static/host contract checker | `tests/host/test_062_ex_dmamod_dev.py`, `tests/host/test_62_ex_dmamod_predev.py` | GREEN |
| Dispatcher/stack verifier | `tests/host/test_wave4_laneB_dispatcher.py` (`STACK_BOUNDS[$34]`) | GREEN |
| Real-core public-API test | `tests/integration/test_multibank_ex_dmamod_carry.py` | GREEN |
| Capacity surveys | `docs/1020-mb-laneE-capacity-survey.md`, `docs/1020-mb-laneB-dispatcher.md` | Numbers reused below |

Nothing above is duplicated by this note.

## 2. Consolidated contract index (no restatement)

The contract is already consolidated in `docs/62-ex-dmamod-contract.md` §3.
This index only maps the requested categories to it:

| Category | Contract location |
|----------|-------------------|
| Registers A/X/Y and preservation | §3 rows 2, 3, 4, 5, 11 |
| Flags (Carry result vs body N/Z vs caller P) | §3 rows 4, 5, 11; predev §3.2 |
| Stack (body entry, body caller, dispatcher entry, public caller) | §3 row 9; predev §3.1 |
| MPR0 window and MPR1/MPR6/MPR7 | §3 rows 7, 8, 9 |
| IRQ/NMI/timing | §3 row 10 |
| Work RAM `$2243` mirror | §3 row 7 |
| VDC window (ST0 select 15, ST1 low byte, no ST2) | §3 row 6 |
| Fail-closed (reserved modes, no side effects) | §3 rows 5, 12 |

Remaining genuine ABI fields stay UNKNOWN: input domain, outputs, flags,
VDC effects, `$2243` ownership/direction, MPR/stack preconditions, timing,
and generation differences (`docs/62-ex-dmamod-predev.md` §4).

## 3. Placement options and measured capacity

All sizes are linked bytes, not estimates, except the explicitly labelled
arithmetic.

| Option | Bank0 cost | Body location | Caller SP before JSR | Capacity |
|--------|-----------:|---------------|---------------------:|----------|
| A. Existing bank2 body + per-slot dispatcher | 85 B dispatcher | bank2 `$C000-$C027` (40 B) | `$0C` (dispatcher entry `$0A`) | Works in mb-exp (bank0 headroom 246 B). Normal DEV would need 85 B contiguous bank0: not available. |
| B. Direct body in `OVERRIDES_HI` | 40 B | bank0 tail `$FF7A-$FFF5` | `$06` (body entry `$04`) | Tail is 124 B; after #1204 `$47` (62 B) and #1193 `$33` (41 B) only **21 B** remains -> does not fit. |
| C. Direct body in lower `OVERRIDES` after #1233 | 40 B (net 35 B) | bank0 `$E215-$E7F7` region | `$06` | At `06edc14a` only **8 B** free. #1233 frees 43 B -> **51 B**, so 40 B fits with 16 B left (per #1233's own measurement). |

Current measured state at `06edc14a`:

- Normal DEV bank0: `OVERRIDES` `$E215-$E7F7` (1507 B), **8 B** headroom to
  `$E800`; `OVERRIDES_HI` (`$FF7A-$FFF5`, 124 B) is empty.
- Multibank-experimental bank0: `OVERRIDES` `$E21A-$E709`, 246 B headroom to
  the `$E800` overlay; the `$34` dispatcher is `$E5A6-$E5FA` (**85 B**), the
  bank2 body `$C000-$C027` (**40 B**).

#1233 frees the **lower** `OVERRIDES` region, not the `OVERRIDES_HI` tail.
It therefore enables option C, not option B. Option B stays blocked while
`$47` and `$33` occupy the tail.

## 4. Which option is consistent with the Owner rulings

Applicable rulings: Owner ruling 1.A (existing caller-SP bounds are not
raised), the multibank-first Owner decision (`AGENTS.md`), and the
`OVERRIDES_HI`-is-for-new-APIs rule (`tools/build_rom.py`,
`docs/1020-multibank-formal.md` §7).

- **1.A:** all three options comply. Option A keeps the already-documented
  `$0C`; options B/C lower it to `$06`. None raises an existing bound.
- **Multibank-first:** option A is the bank-placement shape. Options B/C put
  the body back in bank0. That is not forbidden for a NEW API, but it is not
  the multibank-first default and it creates a second body for the same API
  while the bank2 body stays in mb-exp.
- **`OVERRIDES_HI` policy:** `$34` is absent from `EXISTING_OVERRIDE_SLOTS`,
  so the tail is policy-permitted for it. Capacity, not policy, blocks
  option B today.
- **No unnecessary size optimization:** option C is a capacity placement,
  not byte shaving, and does not change an existing API body. It still
  duplicates the `$34` algorithm, so it needs an explicit Owner decision.

Conclusion: **option A remains the ruling-consistent implementation and is
already fully validated in mb-exp.** Wiring it into normal DEV is capacity-
infeasible even after #1233 (85 B dispatcher vs 51 B lower + 21 B tail,
split). **Option C is the only capacity-feasible normal-DEV route after
#1233.** Option B is blocked after #1204/#1193. **Owner ruling 3.A now approves
option C** (recorded in §8.6); the placement is approved, but it is still not
linked because #1233 is not merged and lower `OVERRIDES` has only 18 B.

## 5. Bring-up in this worktree

The existing bank2 implementation was validated without changing any ABI,
release, or JSR gate:

- Focused host tests (`test_062_ex_dmamod_dev`, `test_62_ex_dmamod_predev`,
  `test_wave4_laneB_dispatcher`): **87 tests OK**.
- Multibank-experimental debug build: bank2 body 40 B, dispatcher 85 B,
  bank0 headroom 246 B.
- Real-core public-API test (`test_multibank_ex_dmamod_carry`, pinned
  Geargrafx): **5 tests OK** (carry matrix, caller-P patterns, MPR/SP
  boundaries, mirror-store mutant detection, mutant-judge negatives).
- Normal DEV debug build: succeeds unchanged, 8 B bank0 headroom.

Validated domain remains T=0, I=1. T=1 entry and IRQ reentrancy across the
MPR6 switch window stay UNVERIFIED (#1024).

## 6. Verification still needed after #1233 integration

Only if the Owner selects a normal-DEV placement (option C), in this order:

1. **Single-source decision:** either include the bank2 algorithm from a
   shared file with a segment parameter, or add a bank0 body and teach
   `test_062_ex_dmamod_dev.py` to check both. Never maintain two silently
   divergent copies.
2. **Placement test:** linked body at `$E800`-boundary-safe address, no
   overlap with the probe overlay, `OVERRIDES_HI` untouched, 262144 B image.
3. **Count/ledger update:** slot `$34` stub -> DEV implementation in
   `spec/dev_implementations.json` and the generated inventory; counts move
   by exactly one (27/81 after #1204; never re-count #1204 here).
   `release_eligible` stays false, ABI stays UNKNOWN.
4. **G5 classification:** `$34` is neither in `G5_REQUIRED_API_SLOTS` nor
   `G5_EXCLUDABLE_API_SLOTS`; a new bank0 body is therefore kept in G5 builds
   (fail-safe). Prove the G5 build still links and re-pin its identity, or
   record an Owner decision for exclusion.
5. **Stack-bound tests for the direct path:** body entry `$04`, body caller
   `$06`; add the direct path to `STACK_BOUNDS`/fixture checks. Do not reuse
   the `$0C` dispatcher bound.
6. **Real-core normal-DEV test:** entry `$E09C`, A={`$00`,`$01`,`$02`,`$FF`}
   x C_in, A/X/Y/MPR0/MPR1/SP/P preservation, `$2243` and DCR-low writes,
   reject no-write, MPR0/MPR1 initial variants, minimum SP, canaries, and the
   mirror-store mutant. Keep the mb-exp test as the dispatcher-path test.
7. **Exclusive-writer check:** confirm no normal-DEV code writes `$2243` or
   VDC DCR outside `$34`.
8. **Hash/manifest re-pin:** default-image hash and multibank bank hashes in
   their own approved change, after the placement is settled.
9. **Full suite:** `OSS_PCE_REQUIRE_CC65=1 python3 -m unittest discover -s
   tests/host`, plus the focused integration tests.

Not planned: any ABI field promotion, `release_eligible` change, reference
JSR change, DEV_CALLABLE approval, or #1024 T=1/IRQ claim.

## 7. Re-confirmation on `origin/main` `9d485815` (#1193 merged)

Every number below is measured from the linked `dev.map` of a pinned-cc65
debug build of `origin/main` `9d485815` (the branch basis of §3 is older
`06edc14a`; the §3 table is historical where it differs). No reference BIOS
and no `./rom/` input was involved.

| Metric | `9d485815` |
|--------|-----------|
| bank0 used / free | 2135 B / 6057 B |
| `OVERRIDES` extent | `$E20B-$E7ED` (1507 B), **18 B** headroom to `$E800` |
| `OVERRIDES_HI` extent | `$FF7A-$FFE0` (103 B = `$33` 41 B + `$47` 62 B), **21 B** free to `VECTORS` `$FFF6` |
| Normal-DEV multibank map | `$3F` and `$45` only (`spec/multibank_map_dev.json`); `$34` is absent |
| `$34` dispatcher (mb-exp) | 85 B (`$E5A6-$E5FA`, 59 instructions) |
| `$34` bank2 body (mb-exp) | 40 B (`$C000-$C027`), bank0 headroom 246 B |

A direct new API removes its 5-byte `FALLBACK` stub (`ldx #slot; jmp
api_unimplemented`), so its **net** bank0 cost is `body - 5`; a dispatcher
placement removes the same stub. The `OVERRIDES_HI` window has no such net
effect: the body itself must fit in the 21 B free tail.

| Option | Gross bank0 | Net bank0 | Window capacity at `9d485815` | After #1233 (+43 B lower `OVERRIDES`) |
|--------|------------:|----------:|-------------------------------|---------------------------------------|
| A. bank2 body + `$34` dispatcher | 85 B | 80 B | lower 18 B, tail 21 B -> **infeasible** | lower 61 B -> **still infeasible** (80 B) |
| B. direct body in `OVERRIDES_HI` | 40 B | 35 B | tail 21 B -> **infeasible** (19 B short) | unchanged -> **infeasible** |
| C. direct body in lower `OVERRIDES` | 40 B | 35 B | lower 18 B -> **infeasible** (17 B short net) | lower 61 B -> **fits**, 26 B net (21 B gross) left |

`#1233` is **not merged** in `9d485815`; the +43 B column is the projection
from its branch (`$44` bank5 migration, `105 - 62 = 43 B`). That branch also
proposes raising the existing `$44` caller-SP floor `$06 -> $09`, which needs
its own Owner confirmation (ruling 1.A), so it is not free capacity.

Impact on later APIs: option A or B leaves no spare capacity; option C after
#1233 leaves 26 B, still short of `$50` MA_DIV8U (64 B net) and of any further
new API. Option C also duplicates the `$34` algorithm while the bank2 body
stays in mb-exp, so it needs an explicit Owner decision on single-source
sharing before implementation.

### Caller-SP boundary of the bank2 path (same class as #1233)

The public `$34` floor `$0C` is re-proved here from the linked mb-exp bytes,
not from the fact that the existing tests pass. Below the caller's pre-JSR SP
the call consumes **12 B**: caller JSR 2 + dispatcher net 6 + body transient
pushes 4 (`php`, `phy`, `pha`, `pha`-MPR0).

| Caller SP | Deepest S | Wraps via `$FF`? | Verdict |
|----------:|----------:|------------------|---------|
| `$FF` | `$F3` | no | works |
| `$0C` | `$00` | no | **minimum non-wrapping = documented floor**, zero margin |
| `$0B` | `$FF` | yes | out of contract; no runtime guard |
| `$0A` | `$FE` | yes, and writes `$FF` **above caller SP** | out of contract; corrupts caller stack |

Finding: unlike the pre-#1233 `$44` floor `$06`, `$0C` is not understated --
it is exactly the non-wrapping boundary, and `STACK_BOUNDS[$34]
.dispatcher_entry_min = $0A` equals `$0C - 2`. But it has **zero margin** and
no runtime guard: any later dispatcher growth or body push silently wraps.
`tests/host/test_34_sp_boundary.py` pins the boundary from linked bytes
(`$0C` no wrap, `$0B` wrap, `$0A` write above caller SP, row consistency) and
the prepared direct-body floor (`$06` no wrap, `$05` wraps) for options B/C.
At the deepest `S=$00` the body has already executed `SEI`, so an IRQ cannot
push through `$FF` there; an NMI has no source on PCE. T=1 entry and IRQ
reentrancy across the MPR6 window remain UNVERIFIED (#1024).

## 8. Option C preparation (Lane D)

Status: **DEV ONLY. PROJECT_SPEC_ONLY. Genuine ABI UNKNOWN/HYPOTHESIS.
`release_eligible: false`. Owner ruling 3.A approves the Option C placement
(§8.6); the ledger `approval` stays null because the slot is not linked.**
No reference firmware was read, disassembled, executed, or copied. `./rom/`
was not accessed. This section prepares Option C; the link is **BLOCKED on
#1233**, so it changes no count and the direct body stays staged.

### 8.1 Algorithm reuse (single source, no API refactor)

The bank2 body and the prepared direct body now share one algorithm source,
`src/ex_dmamod_body.inc` (40 B, 27 instructions). Each body file is a thin
wrapper that owns `.setcpu`/`.segment`/`.export` and includes the algorithm:

| Wrapper | Segment | Entry path | MPR6 |
|---------|---------|------------|------|
| `src/bank2/slot_34_bank2.s` | `CODE` (bank2, `$C000`) | dispatcher `far_call.inc` | switched by `multibank_dispatcher_34.s` |
| `src/overrides_pending/slot_34.s` | `OVERRIDES` (bank0) | direct JSR, no dispatcher | never touched |

A plain include (not a `.macro`) is deliberate for the same reason as
`src/trampoline/far_call.inc`: macro-expanded bytes collapse into one ld65 line
span, which would break the instruction-by-instruction structural verifiers.

This is a source-only refactor: no ABI, gate, ledger, segment, or linked byte
changes. Evidence: a pinned-cc65 debug build of the multibank-experimental
profile is byte-identical before and after for every bank image
(`bank0 03fff9f7…`, `bank2 a7696faf…`, and the other banks); only `dev.dbg`
line spans move. The normal DEV build is unchanged (8 B headroom in this
worktree). Duplication cost avoided: the 40 B algorithm would otherwise be
maintained twice, with the real risk that the experimental and normal-DEV
bodies silently diverge. Reuse cost: one tracked include
(`include:src/ex_dmamod_body.inc`, recorded automatically from `--create-dep`
in the multibank provenance manifest). The two wrappers never co-link: the
multibank-experimental profile skips `src/overrides/slot_34.s` because `$34`
is a mapped dispatcher slot, and the normal DEV map does not map `$34`.

### 8.2 Prepared C source and test status

`src/overrides_pending/slot_34.s` is staged outside `src/overrides/`, so no
build matches it (`src/overrides/slot_*.s` is the only override glob). It is
declared as a non-BIOS fixture in `spec/c3_static_contracts.json` so the C-3
static scope check stays fail-closed instead of treating it as linked firmware.

Host checks in `tests/host/test_062_ex_dmamod_dev.py`:
- both wrappers include the one algorithm and contain no duplicated
  instruction copy;
- the direct wrapper is `OVERRIDES` and contains no MPR6 switch
  (`tam6`/`tma6`/`tam #$06`/`tma #$06`);
- its header records the `NOT LINKED` / `#1233` dependency and the `$06`
  caller floor;
- with pinned cc65 it assembles and links standalone to an `OVERRIDES`
  segment of exactly **40 B**.

The direct caller-SP floor `$06` is already proved from linked bytes by
`tests/host/test_34_sp_boundary.py::test_direct_body_caller_floor_is_06`
(`$06` no wrap, `$05` wraps). That proof uses the same shared body bytes, so it
applies to C unchanged. It is a zero-margin boundary in both paths: at `$06`
the deepest S is `$00`.

`tests/host/test_34_direct_placement.py` adds the remaining post-#1233 link
checks that do not need the link: byte-identical 40 B bodies from both
wrappers (one algorithm, no wrapper-local instructions), explicit Carry on
both exits, MPR0-only window (MPR6 never touched), the exact memory writers
(`$2243` mirror, VDC ST0/ST1, no ST2) plus the exclusive `$2243` writer in
`src/`, the `$06`/`$05` direct stack floor, the unchanged table entry `$E09C`,
fail-safe G5 classification (neither required nor excludable), the reference
JSR gate staying DENY, and the slot staying unlinked/unledgered in normal DEV.

Real-core: **not run for the direct path.** It cannot be linked into the normal
DEV ROM at the current capacity (8 B in this worktree, 18 B on `9d485815`), so
there is no direct-path image to execute. The existing multibank-experimental
real-core test (`tests/integration/test_multibank_ex_dmamod_carry.py`) remains
the only real-core evidence and it exercises the same algorithm through the
dispatcher, not the direct entry.

Counts stay at main's **28 implemented / 81 entries**: slot `$34` is not
linked in normal DEV, so no ledger is updated.

### 8.3 Capacity dependency (#1233, not merged here)

| State | Lower `OVERRIDES` headroom | C (net 35 B) |
|-------|--------------------------:|--------------|
| `origin/main` `3be78adc` (this worktree after the normal sync) | 18 B | does not fit |
| historical `06edc14a` branch basis (before #1204/#1193) | 8 B | does not fit |
| after #1233 with its `$44` SP guard | **46 B** (measured by #1233) | **fits, 11 B net left** (6 B gross after the 40 B body) |

`OVERRIDES_HI` is not involved: it has 21 B free and C is a lower-`OVERRIDES`
placement. #1233 is not merged in this branch, and its `$44` caller-SP raise
`$06 -> $09` needs its own Owner confirmation (ruling 1.A). The 46 B is
therefore a dependency on an unmerged, unapproved change, not available
capacity today.

Link status: **BLOCKED**. Owner ruling 3.A approves the placement, but #1233
is not merged in `3be78adc`; the measured 18 B lower-`OVERRIDES` headroom cannot
hold the 40 B gross / 35 B net body. Do not fake capacity or move the file into
the linked glob early.

Apply step after #1233 merges: move `src/overrides_pending/slot_34.s` to
`src/overrides/slot_34.s`, move its C-3 classification from fixture to BIOS
scope, update the DEV implementation ledger and counts by exactly one, classify
it for G5, add the direct path to the stack-bound tests, run the normal-DEV
real-core matrix from step 6 of §6, and re-pin hashes in a separate approved
change.

### 8.4 Bank2 route `SP $0C` risk vs C

The public bank2 route consumes 12 B below caller SP (caller JSR 2 +
dispatcher net 6 + body 4). `$0C` is the exact non-wrapping floor -- not an
understated bound -- with **zero margin and no runtime guard**: any later
dispatcher or body growth silently wraps into caller stack. A #1233-style
runtime guard would add bytes to an already infeasible 85 B dispatcher
(net 80 B), making A less feasible, and it only converts a wrap into a
rejection. Option C removes the dispatcher and the MPR6 switch, so the normal
DEV path depends on one 40 B body instead of a 40 B body plus an 85 B
dispatcher. Its `$06` floor is equally zero-margin, but it has one component
fewer, 6 fewer bytes of consumption, and no MPR6 window (the #1024 IRQ
reentrancy concern does not apply to the direct path; T=1 entry stays
UNVERIFIED for both).

Re-confirmed on this branch (`test_34_sp_boundary` GREEN, 8 tests): the bank2
public path still consumes exactly 12 B below caller SP; `$0C` is the exact
non-wrapping floor (`min S = $00`, margin 0, no write at or above caller SP);
`$0B` wraps through `$FF`; `$0A` also writes `$FF` above the caller's live
stack; and neither the dispatcher nor the body contains a runtime stack guard.
The direct `$06` floor has the same zero margin (`min S = $00`), now re-proved
from the direct body's own linked bytes.

### 8.5 A/B/C comparison after #1233

| Option | Gross bank0 | Net | Placement capacity | Fit after #1233 | Caller SP |
|--------|------------:|----:|--------------------|-----------------|----------:|
| A. bank2 body + `$34` dispatcher | 85 B | 80 B | lower 46 B | **no** (34 B short net) | `$0C` |
| B. direct body in `OVERRIDES_HI` | 40 B | 35 B | tail 21 B | **no** (19 B short gross) | `$06` |
| C. direct body in lower `OVERRIDES` | 40 B | 35 B | lower 46 B | **yes, 11 B net left** | `$06` |

A keeps the multibank-first shape and is already fully validated in mb-exp,
but normal DEV cannot hold its dispatcher. B is blocked by the `$47`/`$33`
tail. C is the only capacity-feasible normal-DEV route, at the cost of a
second body placement for the same API (mitigated by the shared include) and
without the MPR6 window.

### 8.6 Owner decision and link status

**Recorded: Owner ruling 3.A approves Option C** as the normal-DEV placement
(lower `OVERRIDES`, direct entry, 40 B body, net 35 B, caller-SP floor `$06`, no
MPR6 switch, shared algorithm include with bank2). This approves the placement;
it is not an ABI verification and it does not approve the bank2 body's removal.

Still open:

1. #1233's own `$44` caller-SP floor raise (`$06 -> $09`) is a separate question
   under ruling 1.A; 3.A does not decide it.
2. Whether to land C together with the #1233 integration or as a separate
   change after it.

**Link status: BLOCKED on #1233.** At `origin/main` `3be78adc` the pinned-cc65
normal-DEV debug build has `OVERRIDES` `$E20B-$E7ED` (1507 B) with **18 B**
headroom to `$E800`; C needs 40 B gross. #1233's projected 46 B headroom is not
merged capacity. Until it lands: ABI stays UNKNOWN, `approval` stays null,
`release_eligible` stays false, counts stay **28/81 (53 stubs)**, and no `$34`
body is linked in normal DEV.
