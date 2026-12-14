# EX_DSPOFF ($33 / $E099) real-CPU pathfinder and OVERRIDES_HI convergence

**NOT a compatible System Card BIOS. NOT the reference EX_DSPOFF ABI. NOT game
compatibility. NOT G5 success.** This document records (a) the historical
first real-CPU execution of project-own EX_DSPOFF against the experimental
BOOT-region copy and (b) the #1193 convergence where the normal DEV ROM links
the same family head in `OVERRIDES_HI` and the real-core test targets that
linked body. Both records are kept separate: the historical section is not
silently rewritten.

Related: Issue #61 (target), docs/61-dspoff-contract.md (contract + layout
ceiling), #758 / #759 / PR #772 (SIMULATED return experiments, superseded for
$33 by the real processing), PR #1193 (normal DEV `OVERRIDES_HI` override),
#1204 (pending MA_ATNI $47 slot), #1218 (G5 build exclusion contract).

## 1. Current state on this branch (#1193)

The normal DEV ROM now links `src/overrides/slot_33.s` in the fixed
`OVERRIDES_HI` tail (`src/bank0.cfg`: start `$FF7A`, growing toward `VECTORS`
at `$FFF6`):

* `$E099` API table entry = `JMP api_slot_33`; the link symbol
  `api_slot_33` is at **`$FF7A`** (`dev.lbl`).
* Measured body size: **41 bytes** (`$FF7A-$FFA2`, `OVERRIDES_HI` offset 0,
  alignment 1). `OVERRIDES_HI` spans **`$FF7A-$FFF5` (124 bytes)**, so 83
  bytes stay free with $33 alone.
* The experimental System-Card-sized image still links its own BOOT-region
  copy of the CR-family head and redirects *its* `$E099` entry there. The
  normal linked body and the experimental BOOT copy are different addresses;
  `tests/integration/test_ex_dspoff_real_core.py` derives the entry from the
  normal link and **fails** if it resolves to the BOOT copy.

Measured build fingerprint of this normal DEV image (ROM bytes unchanged by
the test/doc/comment-only edits in this convergence; verified by rebuilding):

| Field | Value |
| --- | --- |
| ROM | `dev-only-not-compatible-syscard3.pce` |
| Build profile | `dev-multibank` |
| ROM SHA256 | `79aa01f92a7a880e0f71c333ac9c4c0dcec9d8e25b0e86a59374761861e94bed` |
| Source HEAD at measurement | `ecb73ffabea09d7081bc5d8b88bdd4187749caf7` (baseline; convergence edits are test/doc/comment-only and do not change ROM bytes) |
| `$33` linked body | `$FF7A`, 41 B |

**Real-core execution on this branch: `BLOCKED_ENV`.** The pinned Geargrafx
debugger source tree (`geargrafx-<rev>-debugger`) is not provisioned in the
convergence environment, so `compile_probe` reports
`BLOCKED: official Geargrafx objects missing; run make setup`. No real-core
run is claimed and no pass is fabricated; the derivation/guard and the host
contracts run without the core. The pinned real-core execution remains
`tests/integration/test_ex_dspoff_real_core.py`, to run where the debugger
objects exist.

## 2. Historical record (G5 Agent B): experimental BOOT-region copy

The following is the earlier record, kept as history. It describes the
experimental image's BOOT copy at `$F055` (debug build), **not** the current
normal DEV linked body. Its ROM SHA/HEAD belong to that earlier tree and are
not current measurements.

On the pinned Geargrafx core (`b49ae82a`, instruction-debugger probe objects)
with the pinned cc65 (`71746c8`), the experimental image's `$E099` table entry
pointed at a BOOT-region body (`$F055` in the debug build) that executes the
`src/ex_dspoff.s` discipline on real hardware state:

* seeded shadow → `VDC CR low = shadow & $3F` (BB+SB cleared, every other CR bit
  kept), CR high untouched, shadow published, `C=0`;
* unseeded shadow → no VDC write, no RAM write outside the call's own transient
  stack slots, `C=1`;
* `A/X/Y` preserved, `N/Z/V/D/I/T` preserved (`C` is the result bit), `MPR0`
  restored after the `SEI` + `MPR0=$FF` window, `MPR1`/`MPR7` untouched, `SP`
  balanced, VDC `AR` left at 5, RAM sentinel untouched;
* the call returned through the real `$E099` table entry (cold and warm phases
  both reached the guest halt loop with identical VDC state).

First-stop cause before that work: the $33 table entry aimed at the FALLBACK
stub (`LDX #$33; JMP api_unimplemented` → `BRA -2`); any guest calling $E099
never returned.

Historical wiring: `src/experimental_bios_boot.s` appended
`experimental_slot_33` (the `NEED_CR33` head of `src/ex_cr_family.s`) and
`tools/build_experimental_bios_boot.py` redirected the experimental `$E099`
entry from the fallback stub to that BOOT body. At that time `OVERRIDES` ended
at `$E7FB`, 5 bytes below the `$E800-$EFFF` probe-overlay window, so no
`src/overrides/slot_33.s` existed and the normal ROM kept its nonreturning
stub. That layout premise is superseded by #1193/#1217: `$33` now links in
`OVERRIDES_HI` at the fixed `$FF7A`.

Historical evidence fingerprint for that BOOT-copy run (not reproducible from
this tree): ROM SHA256
`ca521ad44c019befa236db0e69c65a792f116c941e5ac866b5876ae38dab186e`, HEAD
`03c574e35f285624c9ba7cbf6cc851c0a36c7587`.

## 3. Capacity measurements (this convergence)

Measured with pinned cc65 `71746c8` (`ca65`/`ld65`, `OVERRIDES_HI` at
`$FF7A`). These are measurements, not the earlier 103-106 B estimates:

| Body | Bytes | Placement |
| --- | ---: | --- |
| `$33` EX_DSPOFF (`src/overrides/slot_33.s`) | **41** (`$29`) | `$FF7A-$FFA2` |
| `$47` MA_ATNI (`#1204` tree, temporary scratch copy) | **62** (`$3E`) | `$FFA3-$FFE0` after `$33` |
| Both | **103** (`$67`) | `$FF7A-$FFE0` |

* `OVERRIDES_HI` capacity is 124 bytes (`$FF7A-$FFF5`): **21 bytes free** with
  both bodies, 83 free with `$33` only.
* Both contributions have alignment 1 and are contiguous (offsets `$0000`
  and `$0029`): **no padding** between them.
* G5 experimental link (`build_experimental_bios_boot`, scratch tree with
  #1204's `slot_47.s` and #1218's tools patch present; the $47 exclusion path
  is not used by this builder, so both bodies linked):
  **BOOT `$F000-$F86F` (2160 B)**, `OVERRIDES_HI $FF7A-$FFE0` (103 B),
  `VECTORS $FFF6-$FFFF`. Gap from BOOT end `$F86F` to `$FF7A` is **1802
  bytes**: **G5 BOOT does not overlap `$FF7A`** in this configuration.
* Cross-PR seam (blocker, not decided here): the IPL-loader G5 builders with
  #1218's exclusion patch exclude `$47` from the G5 link, but their pre-patch
  identity check compares `$E000-$EFFF` with the normal DEV ROM, whose `$47`
  table entry is a linked `JMP` once #1204 is in. With `$47` present in the
  tree the build stops at
  `G5 pre-patch bank changed the API table/override area`. #1218's exclusion
  scenario assumes `$47` is *not* a normal DEV override yet; #1204 changes
  that premise and the identity check needs a follow-up decision.

### BLOCKED_CAPACITY: IPL-loader G5 2base + `cd_2b=experimental`

`tests.host.test_ipl_loader_g5_host_800.test_2base_manifest_defines_and_c4_consistency`
(`python3 -m unittest tests.host.test_ipl_loader_g5_host_800`, pinned cc65)
fails at the `ld65` link, not at an assertion:

```
bank0-ipl-loader-g5.cfg:21: Warning: Segment 'OVERRIDES_HI' start address is too low in 'ROM0' by 29 bytes
ld65: Error: Cannot generate most of the files due to memory area overflow
```

Measured segment map for that exact build: **BOOT `$F000-$FA65`** (2662 B),
**CODE `$FA66-$FF96`** (1329 B), VECT `$FFF6-$FFFF`. `OVERRIDES_HI` is fixed at
`$FF7A`, so the linked `$33` body would need to start at **`$FF97`**: **29 B
past `$FF7A`**. `$47` is absent on this branch, so #1218's `$47` exclusion
recovers nothing here. The test is left in place (not weakened, deleted or
skipped); it is the remaining blocker for that module.

Scratch experiment only (option (a), **NOT APPLIED / NOT COMMITTED**): exclude
`$33` from the G5 IPL-loader API objects while the G5 image keeps its BOOT
`experimental_slot_33` and redirects `$E099` to it. Result: the G5 link
succeeds, `OVERRIDES_HI` is empty, BOOT/CODE stay `$F000-$FA65` / `$FA66-$FF96`,
and `$E099` = `4C 10 FA` -> **`$FA10` = `experimental_slot_33`** (the BOOT copy).
Freed capacity: **41 B** (the whole `$33` DEV body). This conflicts with
#1218's current `$33` G5-required classification, so it is an **Owner decision
item (NOT applied)**, not a change in this branch.

## 4. Evidence boundaries (kept distinct)

| Kind | Result |
|------|--------|
| Host targeted (`tests/host/test_ex_dspoff_wired.py`, 13 tests) | **PASS** with the linked-entry guard: `$E099` → `api_slot_33` in `$FF7A-$FFF5`, never the experimental BOOT copy; normal-ROM probe overlay stays padding; ledger stays 27/54 |
| IPL-loader G5 2base + `cd_2b` (`test_ipl_loader_g5_host_800`) | **BLOCKED_CAPACITY**: link overflow, `OVERRIDES_HI` would start at `$FF97` (29 B past `$FF7A`); test left in place |
| Focused integration (`tests/integration/test_ex_dspoff_real_core.py`) | **BLOCKED_ENV** here (Geargrafx debugger objects absent; no run claimed). The derivation/guard runs before the probe; the real-core cases stay unexecuted |
| Pinned real-core regressions | **NOT_RUN** here (same environment block); no result is claimed |
| Commercial CD / System Card reference / second emulator / hardware | **NOT_RUN / SKIP**: `./rom/` is absent and no private bytes, hashes, paths, images, or traces were consumed or published. No title-screen or retail-game claim is made |
| Reference BIOS JSR / ABI VERIFIED / DEV_CALLABLE | 0 / 81 unchanged; `spec/dev_implementations.json` slot EX_DSPOFF stays `implementation` DEV-only, `UNKNOWN`, `NOT_READY`, approval null; counts stay 27 DEV / 54 stubs |

The integration test's mutant set (`AND #$FF` keeps display, `AND #$7F` keeps
BB, `AND #$00` clears kept bits, CR-high-byte rewrite, shadow→stack-page smash,
unseeded-reject bypass) now searches and patches the linked `OVERRIDES_HI`
body, so a mutant can no longer be found in the experimental BOOT copy.

## 5. Counts and ledger reconciliation

* Current branch: **27/81 DEV implementations, 54 stubs**. `$33` was already
  counted in the ledger (`spec/dev_implementations.json` lists
  `src/overrides/slot_33.s`), so #1193 does **not** change the count and no
  slot is double-counted. `docs/status.md`'s old "EX_DSPOFF remains
  experimental-only" line was stale and is corrected.
* #1204 (MA_ATNI `$47`) is **not** counted on this branch. When it merges the
  ledger becomes **28/81 DEV, 53 stubs**. Files that must change together to
  keep the ledger, public figures and guards consistent:
  `spec/dev_implementations.json`, `src/overrides/slot_47.s` (new),
  `tools/build_rom.py`, `docs/status.md`, `docs/roadmap.md`, `docs/pages.md`,
  `docs/architecture.md`, `docs/building.md`, `docs/testing.md`,
  `docs/system-card-rom.md`, `docs/readme-visuals.md`,
  `docs/open-issue-inventory-2026-12-12.md`,
  `docs/open-issue-inventory-2026-12-12.appendix.md`,
  `docs/research/slot-47-ma-atni-reintegration.md`,
  `docs/research/slot-47-multibank-capacity-blocked.md`, `README.md`,
  `readme.jp.md`, `assets/readme/overview.svg`, `site/index.html`,
  `site/ja/index.html`, `site/llms.txt`, `spec/c3_static_contracts.json`,
  `spec/abi1_reference_review.json`, `spec/blackbox_wave0_inventory.json`,
  `docs/api-inventory.md`, `docs/README.md`, `tests/fixtures/slot_47.s`,
  `tests/host/test_081_ma_atni_dev.py`,
  `tests/host/test_1020_mb_slot47_prepared.py`,
  `tests/host/test_api_2123_integration.py`, `tests/host/test_api_build.py`,
  `tests/host/test_abi1_reference_review.py`,
  `tests/host/test_dev_implementations.py`,
  `tests/host/test_ex_dspoff_dev.py`,
  `tests/host/test_ex_dspoff_wired.py`,
  `tests/host/test_overrides_hi_placement_policy.py`,
  `tests/host/test_public_docs_current.py`,
  `tests/host/test_ipl_loader_g5_host_800.py`,
  `tests/host/test_dev_g5_host.py`,
  `tests/integration/geargrafx_dev_atni.py`.

## 6. Remaining unknowns and blockers

* `$20F3` vs `$20F7` shadow-address doc mismatch: **UNKNOWN** (S1's own table
  disagrees with itself; the DEV `$2502/$2503` shadow is project-own, not evidence).
* Display-reflection timing (which horizontal period the new BB/SB takes
  effect): **UNKNOWN** — the harness asserts post-halt state only.
* `SP=$04` and below are out of contract (untested by design).
* Real-core execution of the linked `OVERRIDES_HI` body is **BLOCKED_ENV**
  until the pinned Geargrafx debugger objects are provisioned; the host
  derivation/guard is the only executed check here.
* The #1204 × #1218 G5 identity-check seam in section 3 needs an owner/reviewer
  decision before both are merged.

## 7. Provenance / reproduction

Original project-own code (MIT, repository `LICENSE`); no reference BIOS bytes;
S1–S4 stay `REFERENCE_ONLY`; no `vendor/` payload; `./rom/` never read.
Reproduce (host, no emulator):
`python3 -m unittest tests.host.test_ex_dspoff_wired`. Real-core where the
debugger objects exist: `python3 -m unittest
tests.integration.test_ex_dspoff_real_core` (`OSS_PCE_REQUIRE_CC65=1` in
required CI: missing tools fail, never skip; without it a missing probe is
reported as `BLOCKED_ENV`, never PASS).
