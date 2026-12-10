# PR #1161 residual-value disposition (R52 Lane E)

Analysis-only record. No branch was edited, no merge was performed, and no Issue
state was changed. This document disposes of the residual value in PR #1161
against merged main after #1146 (EX_BGOFF `$2F`) and #1163 (`$34` verifier).

| Item | Value |
| --- | --- |
| PR head | `60f59754` (`test(ex_bgoff): make the mutation judge mutation-specific and RAM exact`) |
| Main compared | `a6bf33e4` (`feat(ex): add DEV EX_BGOFF $2F CR-shadow override (#57) (#1146)`) |
| Merge base | `d00af136` |
| True PR range | `d00af136..60f59754` (7 commits) |
| Files in PR range | 48 |
| Analysis branch | `r52/1161-disposition` at `b672a989` |
| Related Issue | #1068 (not touched; remains OPEN) |

## 1. Result

| Classification | Count |
| --- | --- |
| ALREADY_INTEGRATED | 6 |
| SUPERSEDED | 2 |
| UNIQUE_VALID | 9 |
| PARTIAL_VALID | 3 |
| CONFLICTING_CONTRACT | 0 |
| UNVERIFIED | 1 |
| OUT_OF_SCOPE | 0 |
| **Total logical changes** | **21** |

**Close condition: NOT satisfied.** Every logical change is classified, but
unique valid work remains untransferred, including one high-priority item
(mutation-specific EX_BGOFF real-core judging). #1068 was not touched and stays
OPEN.

**Recommendation: KEEP_OPEN.** Re-run this disposition after the transfer
targets in §4 land; at that point CLOSE_AS_SUPERSEDED is the expected outcome.

## 2. Method

1. Resolve the true PR range with `git merge-base 60f59754 a6bf33e4`
   (`d00af136`) and enumerate the seven commits in `d00af136..60f59754`.
2. For each changed file, compare the PR head content with `a6bf33e4` and with
   the merge base, so a later main change is not mistaken for PR value.
3. For `src/overrides/slot_2F.s`, compare the instruction stream with comments
   stripped; comment-only differences are recorded as such.
4. For specs and generated files, use byte equality (`git diff --quiet`).
5. No build, host test, or real-core test was run. This is a source-and-history
   disposition, not new execution evidence. Capacity numbers that conflict are
   therefore UNVERIFIED rather than accepted.

The PR range contains:

- `535c7749` EX_BGOFF implementation, host/real-core tests, static spec
- `f01f10e8` public-doc count sync (24/81 DEV, 57 stubs)
- `fccc0710` merge of `f01f10e8`
- `0e1e50f4` `$2F` in the DEV override list
- `8c746212` isolated `$34` verifier fixture and capacity-survey row
- `260c116a` pin re-derivation after EX_BGOFF
- `60f59754` mutation-specific judge and full-WRAM strictness

## 3. Classification

IDs are used only in this document. `Main state` refers to `a6bf33e4`.

### R47-01: implementation, name map, ledger, generated specs, pins

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U01 | EX_BGOFF assembly implementation (`src/overrides/slot_2F.s`) | ALREADY_INTEGRATED | Main has the same instruction stream. With comment lines removed, `git diff a6bf33e4 60f59754 -- src/overrides/slot_2F.s` is empty. Only comment wording differs. |
| U02 | DEV override wiring (`tools/build_rom.py`, `Makefile` `dev-integration`) | ALREADY_INTEGRATED | `tools/build_rom.py` is byte-identical. Main's `dev-integration` target invokes `geargrafx_dev_bgoff.py`. The only Makefile difference is line ordering (U21). |
| U03 | Static contract spec (`spec/c3_static_contracts.json`) | ALREADY_INTEGRATED | Byte-identical between `60f59754` and `a6bf33e4`. |
| U04 | Name map, reference review, blackbox/wave0 generated specs (`spec/abi1_reference_review.json`, `spec/blackbox_contracts.json`, `spec/blackbox_wave0_inventory.json`) | ALREADY_INTEGRATED | All three are byte-identical between `60f59754` and `a6bf33e4`. |
| U05 | DEV ledger note (`spec/dev_implementations.json`) | SUPERSEDED | The `$2F` entry exists on both sides. Main's note is richer: it records the CR-family shadow discipline, stack bounds, and points at `docs/57-ex-bgoff-contract.md`. The PR's shorter note adds no contract fact that main lacks. |
| U06 | Host pin refresh after `$2F` (`test_696_default_image_hash.py`, `test_build_g5_35_host.py`, `test_api_build.py`, G5 count/hash tests, `test_ex_dspoff*`, `test_abi1_reference_review.py`, `test_dev_implementations.py`) | ALREADY_INTEGRATED | The default-image pin is `2c02287d…` on both sides; the `$35` fallback vector is `(0x4C, 0xE1, 0xE1)` on both sides; the remaining listed files are byte-identical. Only the historical comment text differs. |

### R47-02: isolated `$34` verifier fixture

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U07 | Isolated bank0 fixture for the R3-02 `$34` negative dispatchers (`tests/host/test_multibank_ledger_lanec.py`) | PARTIAL_VALID | #1163 already merged an equivalent fixture on main (`_variant_dispatcher_34_isolated`, plus `test_isolated_dispatcher_fixture_accepts_unmutated`). Main routes 6 of the 9 R3-02 negatives through it; the PR routes all 9. The PR's survey row is U20. Transfer the remaining 3 call sites to main's existing helper; target #1020. |

### R47-03: mutation reasons and RAM strictness

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U08 | Real-core judge hardening: mutation-specific expected reasons, unrelated-reason rejection, exact 8192-byte work-RAM validation, unique mutant anchors, extra cases (`tests/integration/geargrafx_dev_bgoff.py`) | UNIQUE_VALID | Main has no `MUTANT_REASONS`, `UNRELATED_REASONS`, `require_full_wram`, `judge_mutant_rejection`, or unique-anchor helper. The PR rejects a mutant only for its own reason, rejects short/long/invalid WRAM dumps as `InvalidObservation`, bounds anchors by the slot module size from `dev.map`, and adds `bb_set`, `shadow_not_published`, and `sp05-uninit` cases. Transfer target T1. |
| U09 | Host tests for the judge helpers (`IntegrationJudgeTests` in `tests/host/test_ex_bgoff_dev.py`) | UNIQUE_VALID | Main has no equivalent. These tests exercise U08's helpers without a core run. Transfer with U08 to T1. |

### Host tests

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U10 | `test_ipl_loader_g5_host_800.py` asserts `$2F` is in the normal DEV override set | UNIQUE_VALID | Main asserts only `(0x21, 0x23, 0x2D, 0x32)` while also expecting 24 overrides. The PR adds `0x2F`. One-line gap; target #57 or T1. |
| U11 | `test_dev_g5_host.py` duplicate `normal_dev_overrides == 24` assertion removal | UNIQUE_VALID (low) | Main has the literal assertion twice (lines 150 and 190) plus the derived assertion. The PR keeps only the derived check. Test hygiene only. |
| U12 | `test_paddlefish_ex_display.py` moves the limited-DEV simulation from `$2F` to `$30` | UNIQUE_VALID (low) | Once `slot_2F.s` exists, main's simulation no longer models a future addition. The PR preserves that intent with `$30`. Optional test-quality transfer. |
| U13 | EX_BGOFF host model/static checks (`tests/host/test_ex_bgoff_dev.py`) | PARTIAL_VALID | Main has `RamDiffScopeTests` and a contract-doc test that the PR lacks. The PR has stronger exact-count static assertions. Only those assertions are transferable; keep main's RAM-diff tests. |

### Public docs and evidence

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U14 | Count resync in `README.md`, `readme.jp.md`, `site/*`, `assets/readme/overview.svg`, `docs/status.md`, `docs/api-inventory.md` | ALREADY_INTEGRATED | Main already states 24/81 DEV and 57 stubs in these files. Wording differs because of later doc resync; the logical count is present. |
| U15 | Stale 23/81 pointers in `docs/compatibility.md` and `docs/project-guide.md` | UNIQUE_VALID | Main still says “Current counts (23/81 DEV, 58 stubs)” (`compatibility.md:7`) and “23 project-defined DEV routines; 58 stubs” (`project-guide.md:16`), while the ledger and status are 24/81. Target T3. |
| U16 | `docs/architecture.md` “Current multibank layout (implemented)” section | UNIQUE_VALID | Main lacks the section and still describes only flat sources plus overrides. The PR documents bank0/MPR7, MPR6 windows, the `$E800` floor, and bank placement. Target #1020. |
| U17 | `docs/testing.md` stale “18 DEV implementations, 63 stubs” note | UNIQUE_VALID | Main still carries the 2026-11-30 count at line 119. Target T3. |
| U18 | `docs/system-card-rom.md` bank-layout correction | UNIQUE_VALID | Main says “one linked 8 KiB bank plus 31 `$FF`-padded banks” (line 121), which contradicts the merged multibank layout. The PR describes bank0 plus the mapped API banks. Target #1020. |
| U19 | Editorial cleanup in `docs/roadmap.md`, `docs/building.md`, `docs/pages.md`, `docs/readme-visuals.md`, `docs/README.md` | PARTIAL_VALID | Some changes are correct (roadmap work-stream section, building CI wording, current-count wording). Others are policy differences: the PR removes dated snapshot SHAs that main deliberately keeps. Transfer only the factual corrections; leave snapshot policy to the owner. |
| U20 | Capacity-survey row `d00af136 + PR #1161` and deletion of main's section 8 (`docs/1020-mb-laneE-capacity-survey.md`) | UNVERIFIED | The PR records normal-profile headroom **80 B** and experimental **0 B**. Main's `docs/57-ex-bgoff-contract.md` records **60 B** normal, and main's survey section 8 records the experimental profile **20 B past** `$E800`. The two measurements differ by 20 B and cannot both be current. No build was run here. Re-measure on latest main under #1020; do not transfer either number as fact. |

### Non-logical

| ID | Logical change | Classification | Evidence and disposition |
| --- | --- | --- | --- |
| U21 | `Makefile` `dev-integration` ordering of the `bgoff` and `dspon` invocations | SUPERSEDED | Both lines exist on main. Ordering has no contract effect; main's order is retained. |

## 4. Unique-valid items and proposed transfer targets

Do not create these Issues from this document; they are proposals only.

### T1 (new Issue, high): EX_BGOFF real-core judge hardening

Covers U08 and U09; optionally U10, U11 and U13.

Scope:

- Reject a mutant only when its message contains the reason that mutant exists
  to prove; never count “did not reach its halt loop”, “stack not balanced”, or
  an MPR failure as detection.
- Require every cold/loaded `work_ram_hex` dump to be exactly 8192 bytes of
  valid hex; classify short, long, bool, null and non-hex values as
  `InvalidObservation`, not as a contract verdict.
- Require each mutant anchor to be unique inside the linked slot body, bounded
  by the slot's own `ld65` module size from `dev.map`.
- Add the `bb_set`, `shadow_not_published` and `sp05-uninit` cases.
- Add host tests for the pure judge helpers so they run without a core.
- Keep the EX_BGOFF DEV contract, ROM bytes and `$E800` floor unchanged.

Acceptance criteria: the host judge-helper tests pass; a synthetic unrelated
halt/SP/MPR failure is rejected for every mutant; a 8191/8193-byte or invalid
WRAM dump raises `InvalidObservation`; every mutant anchor is unique; the
pinned-core run still reports PASS for the unmutated ROM and MUTANT-REJECTED
for each mutant with its own reason.

### T2 (existing #1020): multibank capacity and layout follow-through

Covers U07 (remaining 3 R3-02 call sites), U16, U18 and U20.

Acceptance criteria: re-measure normal and experimental headroom on latest main
and record one reconciled number in the survey and the `$2F` contract; route
the remaining R3-02 negatives through the existing isolated fixture; document
the implemented multibank layout in architecture and system-card-rom docs.
`$E800` must remain the floor.

### T3 (new Issue, medium): public-doc current-count consistency

Covers U15, U17 and the factual part of U19.

Acceptance criteria: `docs/compatibility.md`, `docs/project-guide.md` and
`docs/testing.md` no longer state 23/81 or 18 DEV; every current-count pointer
agrees with `spec/dev_implementations.json` (24/81 DEV, 57 stubs); dated
historical snapshots remain explicitly labelled.

### T4 (existing #57 if OPEN, otherwise fold into T1): small test pins

Covers U10, U11, U12 and the transferable static assertions in U13.

Acceptance criteria: `$2F` is asserted in the normal DEV override set; the
duplicate G5 assertion is removed; the display-family simulation models a
not-yet-created slot again; no main-only coverage (RAM diff scope, contract doc)
is lost.

## 5. Close-condition assessment

| Condition | Status | Reason |
| --- | --- | --- |
| All logical changes classified | SATISFIED | 21 units in §3; counts total 21. |
| Unique valid transferred | NOT SATISFIED | U08/U09 (high), U15–U18, U10–U12 remain untransferred. |
| No important untransferred | NOT SATISFIED | U08 is important: it is the difference between “a mutant failed for any reason” and “the mutant was detected for the intended reason”. |
| #1068 stays OPEN | SATISFIED | #1068 was not touched by this analysis. |

Therefore the close condition is **not** satisfied.

## 6. Recommendation

**KEEP_OPEN.** PR #1161 is not merely superseded: the EX_BGOFF implementation,
wiring, generated specs and pins are integrated, but the judge-hardening,
several test pins and several current-state docs corrections are unique valid
work. CLOSE_AS_SUPERSEDED becomes appropriate after T1 (and preferably T2/T3)
land. BLOCKED is not appropriate: no external dependency prevents transfer.

## 7. Evidence appendix

Commands used (read-only):

```text
git merge-base 60f59754 a6bf33e4
  -> d00af1363c8241def0ad42124a43e328b5037caf

git log --oneline d00af136..60f59754
  -> 60f59754, 260c116a, 8c746212, 0e1e50f4, fccc0710, f01f10e8, 535c7749

git diff --name-status d00af136 60f59754
  -> 48 files (45 modified, 3 added)

git diff a6bf33e4 60f59754 -- spec/abi1_reference_review.json \
    spec/blackbox_contracts.json spec/blackbox_wave0_inventory.json \
    spec/c3_static_contracts.json tools/build_rom.py
  -> empty (byte-identical)

git show a6bf33e4:src/overrides/slot_2F.s | grep -v '^[[:space:]]*;'
git show 60f59754:src/overrides/slot_2F.s | grep -v '^[[:space:]]*;'
  -> diff empty (same instruction stream)

git grep -n 'MUTANT_REASONS\|require_full_wram\|judge_mutant_rejection\|UNRELATED_REASONS' a6bf33e4
  -> no matches
git grep -n 'MUTANT_REASONS\|require_full_wram\|judge_mutant_rejection\|UNRELATED_REASONS' 60f59754
  -> matches in tests/integration/geargrafx_dev_bgoff.py and tests/host/test_ex_bgoff_dev.py

git show a6bf33e4:tests/host/test_multibank_ledger_lanec.py | grep -n '_variant_dispatcher_34_isolated'
  -> definition at line 571; positive control at line 1025; 6 R3-02 call sites
git show 60f59754:tests/host/test_multibank_ledger_lanec.py | grep -n '_variant_dispatcher_34('
  -> 9 R3-02 call sites, no positive control

git show a6bf33e4:docs/57-ex-bgoff-contract.md | grep -n headroom
  -> 60 bytes
git show 60f59754:docs/1020-mb-laneE-capacity-survey.md | grep -n headroom
  -> 80 B normal, 0 B experimental

git show a6bf33e4:docs/compatibility.md | grep -n '23/81'
  -> line 7
git show a6bf33e4:docs/project-guide.md | grep -n '23 project'
  -> line 16
git show a6bf33e4:docs/testing.md | grep -n '18 DEV'
  -> line 119
git show a6bf33e4:docs/system-card-rom.md | grep -n 'one linked'
  -> line 121
git show a6bf33e4:tests/host/test_ipl_loader_g5_host_800.py | grep -n '0x21, 0x23'
  -> line 75 (no 0x2F)
```

No test was run and no build artifact was produced. No file outside
`docs/research/r52-1161-disposition.md` was written.
