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

**Real-core execution on this branch: PASS.** With the pinned Geargrafx
debugger objects provisioned, `tests/integration/test_ex_dspoff_real_core.py`
ran on the pinned core (`b49ae82a`) at HEAD `119d2da0`:

* ROM `dev-only-not-compatible-syscard3.pce`, profile `dev-multibank`,
  SHA256 `79aa01f92a7a880e0f71c333ac9c4c0dcec9d8e25b0e86a59374761861e94bed`.
* Derived entry `api_slot_33 = $FF7A`; `$E099` = `4C 7A FF`; the BOOT copy is
  never executed (the test fails if the entry resolves there).
* 9 tests OK (8 real-core runs, 6 mutants rejected, 1 documented skip).
  Each run checks MPR0 save/restore, MPR1 unchanged, stack balanced,
  A/X/Y/P preservation, VDC CR low/high and AR, shadow publish/reject and
  the RAM sentinel through the independent hardware oracle.

This is project-own DEV behavior, not reference ABI or commercial evidence.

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
* Cross-PR seam: with #1218 HEAD `79452d38` combined (scratch only, never
  committed into #1193) and #1204's `slot_47.s` present, the IPL-loader G5
  identity check no longer stops at
  `G5 pre-patch bank changed the API table/override area`. #1218 compares the
  pre-patch API area against an API-only reference linked from the same
  excluded object set, not against the normal DEV ROM, so the excluded `$47`
  (and `$33`) entries are expected rather than a mismatch. The seam is
  resolved by that mechanism; it needs the #1218/#1204 merges, not a new
  decision in #1193.

### 3.1 IPL-loader G5 + `cd_2b=experimental`: `$33` exclusion formal check

Scratch tree = this branch merged with #1218 HEAD `79452d38` (never committed
into #1193) plus #1204's `slot_47.s`; pinned cc65 `71746c8`.

| Build | `OVERRIDES_HI` | BOOT | CODE | Result |
| --- | --- | --- | --- | --- |
| normal DEV, `$33` only | `$FF7A-$FFA2` (41 B, 83 free) | - | - | link OK, SHA `79aa01f9...` |
| normal DEV, `$33+$47` | `$FF7A-$FFE0` (103 B, 21 free) | - | - | link OK, SHA `13c69d3b...` |
| IPL G5 2base + `cd_2b`, no exclusion | would start `$FF97` (29 B past `$FF7A`) | `$F000-$FA65` (2662 B) | `$FA66-$FF96` (1329 B) | **link overflow (BLOCKED_CAPACITY)** |
| IPL G5 2base + `cd_2b`, `$33` excluded | absent (0 B, 124 free) | `$F000-$FA65` | `$FA66-$FF96` | **link OK; 41 B freed** |
| same, `$33+$47` excluded | absent (0 B, 124 free) | `$F000-$FA65` | `$FA66-$FF96` | **link OK; 103 B freed** |

`$33`-excluded dispatch and guards:

* Normal DEV: `$E099` = `4C 7A FF` -> `api_slot_33` `$FF7A` (the linked
  `OVERRIDES_HI` body).
* G5 pre-patch: `api_slot_33` = `$E1CD` fallback stub (`A2 33 4C 13 E2`),
  `$E099` = `4C CD E1`. Post-patch: `$E099` = `4C 10 FA` ->
  `experimental_slot_33` = `$FA10` in BOOT (starts `08 48`).
* `_redirect_slot33_to_body` DENY paths confirmed: non-stub table, body
  outside BOOT, stub outside the BIOS window, wrong body prologue. The
  measured `$E1CD`/`$FA10` pair is the ALLOW case.
* Pre-patch identity: the G5 bank0 `$E000-$EFFF` is byte-identical to the
  API-only reference linked from the same excluded set (`cmp` over 4096 B).
* `$47` present: normal `$47` = `$FFA3` (62 B); G5 `$47` = `$E1E6` stub. G5
  bank0 bytes are identical to the `$33`-only exclusion (bank SHA
  `923ce380...`), so the extra excluded body costs nothing in G5.
* Other APIs: all 81 entries stay `JMP`; every fallback stub encodes its own
  slot and jumps to the single `api_unimplemented`; non-excluded override
  body sizes are unchanged from the normal map. #1218's contract stays
  ALLOW/DENY as before: excluded `{33,47}` allowed, required `$02` conflict
  denied, unclassified `$10` denied, unknown profile denied.

Re-derivation vs the prior `$E099`/`$FA10` report: the current link map gives
`experimental_slot_33 = $FA10` and `$E099 = 4C 10 FA`. **Unchanged**, because
exclusion removes only the `OVERRIDES_HI` body; the BOOT loader/proto/link/CR
head layout is untouched, so the CR head stays at BOOT offset `$0A10` and the
stub it replaces is still the `$E099` fallback.

Decision: the minimal mechanism is `G5_EXCLUDABLE_API_SLOTS = {0x33, 0x47}`
with `$33` removed from `G5_REQUIRED_API_SLOTS`. It belongs to a **#1218
follow-up**, not #1193: those constants, the contract and its tests live only
in #1218, and #1193 must not carry a duplicate copy. Pinned #1218
expectations that the follow-up must update: `test_assemble_33_only_rejected`,
`test_assemble_both_rejected`, the `test_profile_g5_*_has_slot33_body` cases,
`test_eighteen_overrides_kept_and_4a_stub`,
`test_api_area_diff_is_exactly_three_windows`, and the module docstring.

### BLOCKED_CAPACITY before the exclusion

`tests.host.test_ipl_loader_g5_host_800.test_2base_manifest_defines_and_c4_consistency`
(`python3 -m unittest tests.host.test_ipl_loader_g5_host_800`, pinned cc65)
fails at the `ld65` link on this branch, not at an assertion:

```
bank0-ipl-loader-g5.cfg:21: Warning: Segment 'OVERRIDES_HI' start address is too low in 'ROM0' by 29 bytes
ld65: Error: Cannot generate most of the files due to memory area overflow
```

Measured segment map for that exact build: **BOOT `$F000-$FA65`** (2662 B),
**CODE `$FA66-$FF96`** (1329 B), VECT `$FFF6-$FFFF`. `OVERRIDES_HI` is fixed at
`$FF7A`, so the linked `$33` body would need to start at **`$FF97`**: **29 B
past `$FF7A`**. In the #1218 scratch with `$33` excluded the same build
succeeds (table in 3.1); #1193 alone cannot apply that because the contract is
#1218's. The test is left in place (not weakened, deleted or skipped).

## 4. Evidence boundaries (kept distinct)

| Kind | Result |
|------|--------|
| Host targeted (`tests/host/test_ex_dspoff_wired.py`, 13 tests) | **PASS** with the linked-entry guard: `$E099` → `api_slot_33` in `$FF7A-$FFF5`, never the experimental BOOT copy; normal-ROM probe overlay stays padding; ledger stays 27/54 |
| IPL-loader G5 2base + `cd_2b` (`test_ipl_loader_g5_host_800`) | **BLOCKED_CAPACITY on this branch** (link overflow, `OVERRIDES_HI` would start at `$FF97`, 29 B past `$FF7A`); **link OK in the #1218 scratch with `$33` excluded** (41 B freed, 3.1) |
| Focused integration (`tests/integration/test_ex_dspoff_real_core.py`) | **PASS** on the pinned Geargrafx core: 9 tests OK, 8 runs, 6 mutants rejected, 1 documented skip; entry `$FF7A` from the normal DEV link |
| Pinned real-core regressions | **PASS** (same run); no commercial or hardware claim |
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
  ledger becomes **28/81 DEV, 53 stubs**. Update condition: change the count
  only in the #1204 merge (never ahead of it), and update the ledger, public
  figures and guards together. Files that must change together to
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
* Real-core execution of the linked `OVERRIDES_HI` body: **PASS** on the
  pinned Geargrafx core (see section 1). Hardware, a second emulator and
  commercial media remain **NOT_RUN**.
* The #1204 × #1218 G5 identity-check seam is resolved in the scratch by
  #1218's API-only reference; merging #1204 and #1218 (with the `$33`
  exclusion follow-up) is still an integration step, not a #1193 change.

## 7. Provenance / reproduction

Original project-own code (MIT, repository `LICENSE`); no reference BIOS bytes;
S1–S4 stay `REFERENCE_ONLY`; no `vendor/` payload; `./rom/` never read.
Reproduce (host, no emulator):
`python3 -m unittest tests.host.test_ex_dspoff_wired`. Real-core where the
debugger objects exist: `python3 -m unittest
tests.integration.test_ex_dspoff_real_core` (`OSS_PCE_REQUIRE_CC65=1` in
required CI: missing tools fail, never skip; without it a missing probe is
reported as `BLOCKED_ENV`, never PASS).
