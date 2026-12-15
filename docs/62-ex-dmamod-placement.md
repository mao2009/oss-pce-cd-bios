# $34 EX_DMAMOD placement and bring-up preparation (Issue #62)

Status: **DEV ONLY. PROJECT_SPEC_ONLY. Genuine System Card ABI UNVERIFIED /
HYPOTHESIS. `release_eligible: false`.** This note adds no implementation and
changes no ABI, release, or reference-JSR gate. It reuses the existing `$34`
artifacts instead of restating them.

No reference BIOS was read, disassembled, executed, or copied. No commercial
media was accessed. `./rom/` was not touched (no existence check, listing, or
read).

Branch basis: `round7/laneD-exdmamod` from `origin/main` `06edc14a` (PR #1204
`a2a3735b` is not merged in this branch). Counts here are therefore the
pre-#1204 normal-DEV counts (26 implemented / 81 entries); do not duplicate
#1204's `$47` work or #1193's `$33` work.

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
#1233, but it is a placement/duplication decision that #1233 does not
approve by itself.** Option B is blocked after #1204/#1193. Do not select a
normal-DEV placement without an Owner decision.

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
