# Open Issue Inventory & Development Blocker Re-evaluation (2026-12-12) — historical snapshot

- Repo: `mao2009/oss-pce-cd-bios`
- Baseline: `origin/main` = `48e55cbcc109eeb010aa8b79b8451fad6d8821f7` (2026-12-12)
- Previous inventory: `docs/open-issue-inventory-2026-12-03.md` (main `195175ff`, 276 open issues)
- Open issues now: **268**; open PRs: **11** (including 2 drafts)
- This document is a **historical snapshot** of evidence at one SHA (`48e55cbc`); referenced PR/main state has advanced since. It is **not** a claim of compatibility, ABI verification, or release readiness, and it is not the current state.
- No `./rom/` access; no proprietary firmware or commercial media bytes were read or copied; no ABI VERIFIED / JSR ALLOW / release-gate state was changed.

## Method

1. Snapshot all open issues, all comments, merged PRs since 2026-12-03, and closed issues since 2026-12-03 from GitHub (read-only).
2. Load the previous inventory as a *lead*, not as proof.
3. Run independent read-only survey lanes in parallel (API/ABI, blackbox observation, capacity/multibank, IPL/CD/boot, tests/CI) plus a cross-cutting follow-up review, each grounded in files at the baseline SHA and the canonical ledgers.
4. Aggregate into one class per issue, cross-check for duplicates, cycles, and owner-decision items.
5. Independently audit every close candidate in a separate reviewer context.
6. Record priorities and the next parallel development round.

Classes: `RESOLVED | DUPLICATE | SUPERSEDED | OBSOLETE | READY | IN_PROGRESS | BLOCKED | FOLLOW_UP | NEEDS_RESEARCH | NEEDS_OWNER_DECISION | DEFERRED`. `BLOCKED` carries a blocker type (`BLOCKED_SPEC | BLOCKED_ABI_EVIDENCE | BLOCKED_CAPACITY | BLOCKED_ARCHITECTURE | BLOCKED_DEPENDENCY | BLOCKED_TEST_INFRA | BLOCKED_ENV | BLOCKED_OWNER_DECISION`). These are inventory categories and do not replace the project's formal ABI or release-gate states.

`IN_PROGRESS` means an open PR or an active work stream exists; merged partial work with no active stream is `FOLLOW_UP`, never `RESOLVED`.

## Summary

15 issues are audited close candidates (10 RESOLVED-class, 5 FOLLOW_UP with residual process items); none was closed. The dominant blockers are unchanged in kind but sharper in number: genuine-ABI evidence (50 issues), dependencies (32), and owner decisions (9). Capacity is now a single decision point (#1192, NEEDS_OWNER_DECISION) plus the one BLOCKED_CAPACITY row (#81) and the relief PRs (#1206, #1212), not a diffuse "ROM is full" claim.

### Classification counts (268 = 268)

| Class | Count |
|---|
| RESOLVED | 10 |
| DUPLICATE | 0 |
| SUPERSEDED | 0 |
| OBSOLETE | 0 |
| READY | 22 |
| IN_PROGRESS | 41 |
| BLOCKED | 99 |
| FOLLOW_UP | 62 |
| NEEDS_RESEARCH | 29 |
| NEEDS_OWNER_DECISION | 5 |
| DEFERRED | 0 |
| **Total** | **268** |

Blocked (`class=BLOCKED`) by type: ABI evidence 50, dependency 32, owner decision 9, environment 5, capacity 1, architecture 1, test infra 1 (sum 99). Non-BLOCKED rows may also carry a blocker note (for example `NEEDS_RESEARCH` + `BLOCKED_SPEC`).

### Project progress at the baseline

| Metric | Value | Source |
|---|---|
| DEV implementations / 81 | **26** (54 stubs) | `spec/dev_implementations.json` |
| Genuine System Card ABI VERIFIED / 81 | **0** | `spec/api_contracts.json`, `spec/blackbox_contracts.json` |
| Owner-approved DEV_CALLABLE | **0** | `spec/dev_implementations.json` approval fields |
| Reference JSR permitted / 81 | **0** (gate recorded for 1 slot, BLOCKED) | `spec/reference_jsr_gate.json` |
| Blackbox states | **81 BB_UNTESTED**; pure-bios observation 0 | `spec/blackbox_contracts.json`, `spec/blackbox_wave0_inventory.json` |
| ROM capacity, normal DEV bank0 | **8 B headroom** (measured at `fbc089d7`) | PR #1212 body; lane C |
| ROM capacity, multibank-experimental | **0 B** at the `$E800` overlay floor | `docs/research/slot-47-multibank-capacity-blocked.md`; #1192 |
| Real-title boot | **Not achieved**; G5 observations stop at the `$4A` stub; `G5_OBSERVED=false` | `docs/status.md`, `docs/compatibility.md` |
| Release gate | `release_eligible=false` for all slots | ledgers above |

The three ABI axes stay separate: a DEV body (26 slots) is not genuine ABI (0/81), and neither implies Owner-approved DEV_CALLABLE (0).

## Most important blockers

| Rank | Blocker | Issues | What it blocks | Recommended resolution |
|---|---|---|---|
| 1 | `$E800` capacity floor in multibank-experimental | #1192 | $33 family, $47 MA_ATNI, $50 MA_DIV8U, $2C, display family |
| 2 | Genuine-ABI evidence and JSR execution gate | #173 | all 81 blackbox slots, every CD callee contract, reference measurement |
| 3 | CD_BOOT `$00` entry contract | #291 | real-title boot entry |
| 4 | CD_BASE `$02` callable service | #147 | first title JSR; fans out to #149/#186/#187 |
| 5 | Trusted VERIFIED path disabled | #124, #171 | CD_READ verdict promotion, production verification |
| 6 | PSG_BIOS `$48` stub | #82 | nine 48/NN PSG issues (#91-#99) |
| 7 | Multibank migration parent | #1020 | capacity placement, dispatcher trust |
| 8 | Spec/ROM contract hubs | #1, #2, #3, #6, #8 | largest hubs by incoming dependency edges in the issue graph |

The most cross-cutting evidence gate is #173 (12 incoming edges), while #1/#6/#2/#8 are larger architectural hubs by raw edge count. The loader-level gap in `docs/635-public-dev-gap.md` also blocks real-title reachability before slot `$02` is even called.

## Capacity map

| Constraint | Blocked issues | Relief option | Risk |
|---|---|---|
| Normal DEV bank0 (8 B) | new API bodies; slot `$47`/`$50`/`$33` family (issues #81/#90/#61) | #1206 `OVERRIDES_HI` tail segment (4,081 B, new bodies only) | split override placement; verifier and image baselines must be re-pinned |
| Experimental `$E800` floor (0 B) | #1192 family; slot `$47`/`$50`/`$2C` (issues #81/#90) | #1192 option A2/A2a (dispatcher + `$44` relocation, +104/+90 B) | needs verifier extension and Owner approval of `$44` caller-SP change `$06→$0C` |
| Experimental `$E800` floor | display family | #1192 option D (keep family in normal DEV only) | no experimental headroom; family stays on the DEV profile |
| `$34` bank2 body | `$34` future work | #1192 option B (unwind `$34`) | loses the only `$34` implementation; not recommended |

Project policy is multibank-first: do not shave bytes or shrink existing APIs to fit. Old headroom numbers (2 B, 75 B, 96 B, 80 B) are stale; the current measured figures are 8 B normal DEV and 0 B experimental.

## Dependency graph

- Hub issues by incoming dependency edges: #1 (88), #6 (75), #2 (71), #8 (70), #3 (47), #173 (12). The first five are architectural hubs; #173 is the evidence gate.
- After normalizing parent containment, two distinct cycles remain in the extracted graph: #173↔#361↔#365 (the #173↔#361 pair is a subset edge) and #171↔#124. They are hierarchy-plus-dependency artifacts and must be normalized before using the graph for scheduling.
- 107 dependency edges point to already-closed issues; follow them only after confirming the target is truly satisfied.

## Boot critical path

Ordered chain from the boot-path lane (first boot, not full compatibility):

1. Reset/vector path: #4 (production reset is still a halt loop, `src/boot.s:6-17`) → depends on #1/#3.
2. IPL loader: PUBLIC-format info sectors are refused by the DEV loader (`docs/635-public-dev-gap.md`) → #635/#802 loader work.
3. CD media state and low-level READ: #190 transport, #149 callable READ, device-layer diagnostics merged.
4. CD_BASE `$02`: #147 (callable) ← #186/#187 (reference) ← #173 (genuine gate).
5. CD_EXEC `$05` / load-handoff: #243 → #145 integration → #291 CD_BOOT `$00`.
6. First title JSR sequence: observed `$02 → $33 → $4A` and `$1E → $4A`; `$4A` remains the stub stop (#84).
7. API calls used by the title after load: #82 (PSG), #32/#33 (ADPCM), #34-#39 (BURAM), EX family.

Compatibility-only work (not first boot): CD-DA play/seek/search/pause/subq/pcm/fade (#15-#24), ADPCM streaming, BURAM file APIs, most EX display control, PSG sub-functions.

## Close and merge candidates

These are candidates for Owner closure after this audit. **None was closed by this inventory.**

Independent audit by a separate read-only review context at `48e55cbc`. **All ten UPHOLD.** The relevant host tests for #172, #225, #364, #584, #1055 and #1059 were also run and passed (49+5+8+68 tests). #1209's real-linker test requires cc65 and SKIPs in this environment (cc65/ld65 not installed). Residuals carried as follow-ups: #172 uses `BLOCKED_ABI` instead of a literal `NOT_RUN` state; #364's measurement point is still self-declared (authenticity is #124/#171); #584's Windows junction case is untested; #1059's PASS/FAIL ledger binding is pending #1056; #1097's GitHub-side audit record is not reproducible from the repo.

The same audit reviewed nine soft candidates. **UPHOLD for #140, #265, #283, #303, #735** (close-capable once the Owner confirms process items: independent review and required-CI records are not stored in the repo). **DOWNGRADE and keep open for #272** (grounded Q request-kind is still a HYPOTHESIS; #825 open), **#634** (`docs/compatibility.md:7` still states current 23/81 DEV / 58 stubs, and `test_public_docs_current.py` does not cover that file), **#909** (wall-time savings UNMEASURED), and **#1021** (T=1 entry, IRQ reentrancy and dynamic MPR restore value unverified; #1024). No candidate was closed.

No DUPLICATE, SUPERSEDED, or OBSOLETE candidate survived review. The Fixture/Diagnostic/ROM-Primitive/ROM-Entry chains are intentional stage decomposition, not duplicates; #825 is a deliberate split child of #272; #284 received migrated scope from #283.

## FOLLOW_UP re-evaluation

62 issues are `FOLLOW_UP`. Grouping:

- **Do early (concrete, small, unblocks verification):** #908, #1120, #1123, #873, #884, #1174, #1185, #1186, #1194, #1210, #1190, #1191, #1149.
- **Later phase:** #926 (capacity tracker, fold into #1192), #961, #977, #1089, #1099-#1102, #1154, #1168, #1211, #833.
- **Wait for another issue:** #272 (grounded-kind evidence #825), #1125/#1130/#1141-#1144/#1155 (API evidence), #634 (doc residual), #309 (legal/unknown residual).
- **Close-candidate (owner approval) or shipped-but-unmeasured:** #140/#265/#283/#303/#735 are audited close candidates; #909 is shipped but unmeasured and stays open.
- **Not needed under current design:** none proven. No safety, data-integrity, or ABI-contract item was dropped for speed.

No issue was kept merely because it was previously labelled FOLLOW_UP, and none was dropped merely because it is old.

## Owner decisions

Answer format: `1.A 2.B ...`

1. **Capacity strategy (#1192, #1206).**
   - A. Merge #1206 `OVERRIDES_HI` tail segment first, re-measure, then decide the experimental option. (Recommended)
   - B. Approve #1192 option A2/A2a (dispatcher + `$44` relocation) including the `$44` caller-SP change.
   - C. Defer all experimental-profile work; keep normal DEV only.
   - Merit: A gives 4,081 B for new bodies without moving existing ones; risk: override placement split. B gives less space but fixes the dispatcher path; risk: SP-boundary change. C is safe but leaves the family blocked.
2. **Trusted VERIFIED (#124, #171).**
   - A. Appoint an independent human approver and enable `VERIFIED_PATH_ENABLED`. (Recommended if staffable)
   - B. Keep disabled and continue DEV-only evidence.
   - Merit A: unblocks production verdict promotion. Risk: human process required. B preserves the current fail-closed state.
3. **Required checks (#440).**
   - A. Make `core-harness` and `bcdbin-core` required, and refresh the stale `docs/ruleset-required-checks-proposal.md`. (Recommended)
   - B. Accept guard-only gating.
   - Merit A: closes the merge-protection gap; cost: slower CI. B is faster but a failed upstream can be skipped-as-success.
4. **Artifact-guard contract for failure-time evidence (#1088) and YAML dedup (#1037).**
   - A. Approve a tested grammar extension for failure upload (`if:`, `if-no-files-found: warn`); keep YAML duplication. (Recommended)
   - B. Keep the guard unchanged; no failure upload, no YAML dedup.
   - Merit A: preserves evidence on failure. Risk: guard scope change must keep fail-closed tests.
5. **Safety mechanism (#473).**
   - A. Continue research/verification children; no production claim yet. (Recommended)
   - B. Select and implement a production mechanism now.
   - Merit A follows the existing unlock conditions; B is premature while #459/#367 gates are open.
6. **Close the audited candidates.**
   - A. Approve closure of the UPHOLD list. (Recommended)
   - B. Keep them open.
7. **Information-hygiene history (#1102).**
   - A. Document risk and leave history as-is. (Recommended)
   - B. Owner-approved separate history-remediation task.
8. **OSS reuse / legal (#105, #309).**
   - A. Reference-only reuse; no code adoption without legal approval. (Recommended)
   - B. Seek legal review for code adoption.
9. **GitHub comments for this inventory.**
   - A. Post short, targeted comments on the key issues (close candidates, capacity, boot blockers) linking this inventory. (Recommended)
   - B. Keep the inventory PR only; no per-issue comments.

## Next parallel development round

Parallelism is bounded by available host capacity; review and integration are serialized.

| Lane | Target issues | Existing PR | Purpose / scope | Acceptance / verification | Deps | Unblocks | Conflict risk |
|---|---|---|---|---|---|---|---|
| 1 Capacity | #1192, #1206, #1182, #1183, #1173, #1174, #1186 | #1206, #1182, #1183 | tail segment + verifier hardening | capacity and verifier tests green; no body moves; owner decision recorded | Owner decision 1 | $47, $50, $33 family, $2C | `src/bank0.cfg`, `tools/build_multibank_experimental.py`, `tools/verify_multibank.py`, dispatcher |
| 2 API families | #82 then #91-#99; #51; #52; #54/#55; #1070 | #1207 | add DEV bodies and contracts | `make test`, real-core where applicable, ledger updated | capacity | PSG family, EX family | `src/overrides/*`, `spec/dev_implementations.json` |
| 3 Observation | #1068, #1070, #84, #915/#932/#979, #1016/#1019 | #1208 | genuine-observation runner and fixtures | blackbox tests; no ABI promotion | #173 owner path | #1056/#1057, $4A contract | `tools/`, `tests/integration/`, `spec/blackbox_*` |
| 4 Boot path | #291, #147, #149, #190, #243, #145, #635, #802 | #1203 | loader gap and CD service chain | boot integration test spec; no compatibility claim | #173, lane 1 | real-title reachability | `src/cd_*`, `src/dev_boot_internal.s`, `docs/635-*` |
| 5 CI/tests | #1088, #440, #1033, #1034, #873, #884, #1120, #1123 | - | evidence upload, required checks, staging jobs/shards, small test fixes | required CI green; no safety-gate removal | Owner decisions 3-4 | developer throughput | `.github/workflows/*`, `tools/ci_*`, `tests/host/*` |
| 6 PR convergence | open PRs (#1182, #1183, #1193, #1203-#1208, #1212, #1214) | all | review, fix, merge or close one by one | per-PR required CI + independent review | lanes 1-5 | main freshness | shared files across PRs |
| 7 Info hygiene | #1099-#1102 | - | sanitize/audit/document | acceptance checklists | Owner decision 7 | public hygiene | docs/comments only |

Integration order: lane 1 (capacity/verifier) → lane 2 (bodies) → lane 4 (boot) → lane 6 (PR merge order); lanes 3 and 5 run in parallel; lane 7 is independent. Do not run two writers on the same file: `src/bank0.cfg`, `spec/dev_implementations.json`, `.github/workflows/*`, and `tools/build_multibank_experimental.py` are the main conflict points.

## Process record

- Survey: independent read-only lanes covering API/ABI, blackbox observation, capacity/multibank, IPL/CD/boot, tests/CI, plus a cross-cutting follow-up review, each in a separate context at `48e55cbc`.
- Audit: every close candidate was re-checked by a separate read-only review context at the same SHA; no candidate was accepted on the survey's word alone.
- Re-runs: none. Failures: none.
- Unsurveyed scope: per-lane unchecked scope in `docs/open-issue-inventory-2026-12-12.lanes.md`: no builds, no emulator runs, no `./rom`, long issue threads sampled, medium/low-confidence rows marked in the table.
- Environment constraint: no cc65/ld65 was available, so capacity figures are in-tree measurements at named commits and the #1209 linker test SKIPs.

## GitHub reflection

- Created in this round: one docs-only inventory PR (#1213) on branch `inventory/2026-12-12` (this document, appendix table, CSV, lane records, API matrix). No source code changed. The PR is a record for review; it does not merge itself.
- Reflected under the Owner rulings: ruling/inventory comments on #82, #105, #124, #147, #171, #173, #291, #309, #440, #473, #1020, #1088, #1102, #1192; and closure of the 15 audited candidates.
- Not reflected: no issue outside the approved 15 was closed; no PR was merged; no label, milestone, acceptance criterion or formal priority was changed; no ABI, JSR, ALLOW/DENY or release-gate state was changed.
- Pending Owner action: merge or reject PR #1213, and any consolidation or formal reprioritisation.

## Post-snapshot delta (historical; snapshot counts unchanged)

The counts and tables above are the snapshot at `48e55cbc`. The following changes happened during the cleanup round and are recorded separately so the two states are not confused.

- **main advanced** `48e55cbc` → `46aabddd` (PR #1197: EX_DMAMOD pre-development docs/tests). `spec/dev_implementations.json` is unchanged at 27/81. Only #62 was affected: its work is merged and its current class is `FOLLOW_UP` (residuals #1081-#1084).
- **Owner rulings recorded** (2026-12-12) on #1192 (1.A), #124/#171 (2.B), #440 (3.A), #1088 (4.A), #473 (5.A), #1102 (7.A), #105/#309 (8.A). No implementation was started for 1.A/3.A/4.A/5.A.
- **15 audited close candidates closed** under ruling 6.A: #140, #172, #225, #265, #283, #303, #311, #364, #584, #735, #894, #1055, #1059, #1097, #1209. Open issues: 268 → 253.
- **IN_PROGRESS reconciliation (current classes, nothing closed from this list):** #58/#59/#61 `BLOCKED` (capacity); #1069 `BLOCKED` (Owner permission); #84 `NEEDS_OWNER_DECISION`; #62, #330, #339, #909, #919, #1016, #1018, #1021, #1033, #1039, #1056, #1066, #1067, #1085 `FOLLOW_UP`. #1021 stays OPEN by Owner instruction.
- **Open PRs at the delta**: 12 (11 at snapshot; #1197 merged, and #1213/#1214 opened afterwards).
- **Superseded by (known merged PRs after the snapshot, non-exhaustive)**: #1197 (EX_DMAMOD pre-development docs/tests), #1206 (OVERRIDES_HI tail capacity for new DEV APIs), #1207 (EX_RCRON experimental head). These do not change the 268 snapshot rows; affected rows are reconciled only in the delta above and in follow-up inventory passes. #1213/#1214 remain open (this PR and its companion).
- **Unchanged**: genuine ABI VERIFIED 0/81, Owner-approved DEV_CALLABLE 0, reference JSR permitted 0/81, `release_eligible=false`, ALLOW/DENY behavior, and bank/ROM boundaries.

## Limits and final verdict

- This inventory is a static evidence audit at `48e55cbc` plus read-only GitHub metadata. It did not execute the full test suite, build the ROM, run an emulator, or use private media.
- Classifications marked medium/low confidence in the table need a per-issue deep read before any closure.
- Inventory completion does not mean development completion, genuine ABI verification, or release readiness.

**Verdict: INVENTORY_COMPLETE** for all 268 open issues (every issue has a class and evidence note); residual low-confidence rows and unchecked deep reads are recorded above rather than hidden.
