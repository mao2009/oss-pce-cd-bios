# Open Issue Inventory & Roadmap (R3 convergence, 2026-12-03 snapshot)

> **R3 convergence draft (R3-A1 independent review AUDIT_PASS; CI green + Owner approval pending for MERGE_READY).** Snapshot-based audit; no Issue/PR closed or merged. Close candidates require independent audit and Owner approval before any closure action. INVENTORY_COMPLETE and PR MERGE_READY are independent judgments.

## Snapshot / Scope

- Repo: `mao2009/oss-pce-cd-bios`
- `origin/main`: `195175ff0e71802bfbb38dce98951efc64bf3356`
- Snapshot collected: `2026-12-03T08:19:00Z`
- R2 audit branch/PR: `mao2009/open-issue-audit-roadmap` / [#1077](https://github.com/mao2009/oss-pce-cd-bios/pull/1077)
- Open issues (PRs excluded): **276**
- Open PRs at snapshot: **10** (see PR overlap section for live refresh)
- Constraints: no `./rom` access; no proprietary/commercial media disclosure; no ABI VERIFIED/JSR ALLOW/release-eligible promotion without evidence; safety gates preserved.

## R2/R3 Blocker Status

| R2 | Status | Notes |
|---|---|---|
| R2-01 全276再監査 | DONE (draft) | 12 batch workers audited all 276 with body/acceptance/PR/main evidence; supervisor aggregation applied. |
| R2-02 集計不整合是正 | DONE | domain sum = 276; status sum = 276; single-source JSON->CSV/MD generation; `security-gate`/`safety-gate` taxonomy documented. |
| R2-03 close候補精査 | DONE (candidates identified) | 35 CLOSE_CANDIDATE; 0 auto-close; priority merged-PR-open issues all individually reviewed. |
| R2-04 依存グラフ | DONE | explicit/implicit/parent edges extracted; 0 explicit-dep cycles after parent-child normalization; 0 READY/BLOCKED contradictions after 6 supervisor fixes (496,833,147,183,245,473); missing refs to closed issues recorded. |
| R2-05 open PR/active session overlap | DONE (snapshot+live refresh) | 10 open PRs at snapshot; #1078 observed; overlap table included. PR CI/mergeability may drift; table is snapshot/live-refresh evidence, not a real-time guarantee. |
| R2-06 BIOS API 81-slot matrix | DONE (evidence-based) | 22 DEV present / 59 STUB from `spec/dev_implementations.json`; all ABI VERIFIED/JSR ALLOW/DEV_CALLABLE remain NO/NOT_READY. |
| R2-07 優先度再評価 | DONE | supervisor_priority recorded separately; issue labels unchanged. |
| R2-08 branch protection | DONE | Live-verified 2026-12-03 via `gh api repos/mao2009/oss-pce-cd-bios/rulesets/25220357`: active `protect-main`, required checks = bios-dev, verify, guard-bios-dev, guard-verify, guard-core-harness, guard-bcdbin-core. Note: `docs/ruleset-required-checks-proposal.md` describes stale/unapplied proposal state; live ruleset API is source of truth. |
| R3-01 API matrix canonical consistency | DONE (R3-A1 AUDIT_PASS) | Regenerated 81-slot matrix from canonical specs: candidate_name/dev_impl_source/provenance/verification/evidence counts mapped to spec fields; slot 63 MA_MUL8U slot_3F.s reflected; unregistered JSR fail-closed. |
| R3-02 READY_TO_START permission/owner audit | DONE (R3-A1 AUDIT_PASS) | Audited 13 READY_TO_START issues; #635 reclassified to BLOCKED_PERMISSION with preparation_ready=true, execution_ready=false. |
| R3-03 Audit record consistency | DONE (R3-A1 AUDIT_PASS) | Permanent audit record added at docs/open-issue-inventory-2026-12-03.audit.md; JSON meta points to permanent record, no /tmp-only evidence reference. |

## Status Counts

| Status | Count |
|---|---:|
| PARTIALLY_IMPLEMENTED | 75 |
| TRACKING_PARENT | 52 |
| BLOCKED_DEPENDENCY | 45 |
| CLOSE_CANDIDATE | 35 |
| NEEDS_RESEARCH | 26 |
| READY_TO_START | 12 |
| BLOCKED_ABI | 9 |
| PR_IN_PROGRESS | 7 |
| BLOCKED_OWNER_DECISION | 6 |
| BLOCKED_ENVIRONMENT | 4 |
| BLOCKED_PERMISSION | 2 |
| BACKLOG | 2 |
| SUPERSEDED_CANDIDATE | 1 |
| **Total** | **276** |

## Supervisor Priority Counts

| Priority | Count |
|---|---:|
| P0 | 28 |
| P1 | 98 |
| P2 | 72 |
| P3 | 76 |
| P4 | 2 |

## Domain Counts

| Domain | Count |
|---|---:|
| cd-rom | 73 |
| other | 34 |
| ex | 34 |
| security-gate | 20 |
| validation | 18 |
| ci | 14 |
| adpcm | 13 |
| emulator | 10 |
| blackbox | 10 |
| buram | 9 |
| math | 9 |
| ext | 9 |
| psg-sub | 9 |
| multibank | 4 |
| build-rom | 2 |
| boot-init | 2 |
| policy | 2 |
| reuse-license | 2 |
| research | 1 |
| safety-gate | 1 |
| **Total** | **276** |

### Domain taxonomy note (R2-02)

- `security-gate`: guard/boundary enforcement, fail-closed checks, provenance/attestation/security workflow issues.
- `safety-gate`: safety process/monitor issues not primarily security-boundary guards (currently #473).
- Domain sum is validated against open-issue total (276).

## Domain x Status Matrix

| Domain | TRACKING_PARENT | PARTIALLY_IMPLEMENTED | NEEDS_RESEARCH | PR_IN_PROGRESS | BLOCKED_ABI | BLOCKED_DEPENDENCY | BLOCKED_OWNER_DECISION | CLOSE_CANDIDATE | BLOCKED_ENVIRONMENT | READY_TO_START | SUPERSEDED_CANDIDATE | BLOCKED_PERMISSION | BACKLOG | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| adpcm | 8 | 5 |  |  |  |  |  |  |  |  |  |  |  | 13 |
| blackbox | 1 | 2 |  | 5 |  |  |  |  |  | 2 |  |  |  | 10 |
| boot-init | 2 |  |  |  |  |  |  |  |  |  |  |  |  | 2 |
| build-rom | 1 | 1 |  |  |  |  |  |  |  |  |  |  |  | 2 |
| buram | 6 | 1 |  |  |  |  |  |  |  | 2 |  |  |  | 9 |
| cd-rom | 17 | 9 | 3 |  | 2 | 36 |  | 3 | 2 | 1 |  |  |  | 73 |
| ci | 1 | 3 | 2 |  |  |  | 1 | 5 |  | 2 |  |  |  | 14 |
| emulator | 3 | 2 |  |  |  |  |  | 1 | 1 | 2 |  | 1 |  | 10 |
| ex | 2 | 20 | 10 | 1 |  |  | 1 |  |  |  |  |  |  | 34 |
| ext |  | 1 | 7 |  | 1 |  |  |  |  |  |  |  |  | 9 |
| math |  | 9 |  |  |  |  |  |  |  |  |  |  |  | 9 |
| multibank | 1 | 3 |  |  |  |  |  |  |  |  |  |  |  | 4 |
| other | 3 | 12 | 2 | 1 |  | 4 | 1 | 5 |  | 3 |  | 1 | 2 | 34 |
| policy | 1 | 1 |  |  |  |  |  |  |  |  |  |  |  | 2 |
| psg-sub |  |  |  |  | 6 | 3 |  |  |  |  |  |  |  | 9 |
| research | 1 |  |  |  |  |  |  |  |  |  |  |  |  | 1 |
| reuse-license | 1 | 1 |  |  |  |  |  |  |  |  |  |  |  | 2 |
| safety-gate | 1 |  |  |  |  |  |  |  |  |  |  |  |  | 1 |
| security-gate | 2 | 4 | 2 |  |  |  | 1 | 10 |  |  | 1 |  |  | 20 |
| validation | 1 | 1 |  |  |  | 2 | 2 | 11 | 1 |  |  |  |  | 18 |

## CLOSE_CANDIDATE (No closure performed)

All items below remain OPEN. **No issue was closed.** Each requires independent audit and Owner approval before any closure action. "Merged PR exists" is not sufficient.

| Issue | Title | Merged PR refs | Main commits | Owner decision | Rationale / unmet audit |
|---:|---|---|---:|---:|---|
| #150 | [P1][CD_PLAY][Research] CD_PLAYの引数・終了・レジスタ副作用ABI台帳 | #938 | ? |  | PR #938 merged; ledger+guard test match stated research acceptance. Still needs independent audit/owner approval before close. |
| #230 | [P1][CD_STAT][Fixture] $09 純正参照の非実行シナリオとBLOCKEDゲート | #441 | ? |  | PR#441 merged on main adding synthetic CD_STAT $09 non-exec fixture and BLOCKED gate tests; commit describes 4 cases, JSR=0, unknown ABI fie |
| #231 | [P1][CD_STAT][Diagnostic] 合成媒体で状態問い合わせを実コア観測 | #409 | ? |  | Main contains CD_STAT device-layer judge/runner/doc and recorded fixed-Geargrafx real-core paired observation (media/no media) with bounded  |
| #634 | [P2][Docs][Status] 公開文書を DEV 14/81 に同期し、9/81 との矛盾を解消、実験BIOS・Frame Tracer の状態を反映（ | #1022 | ? |  | Merged PR #1022 on main updates public docs to current ledger-derived counts and preserves historical snapshots; issue remains open only pen |
| #636 | [Safety][Guard] Piece D：同一コマンド内の symlink 付け替え・ディレクトリ移動・.. による rm 判定の迂回（chain rul | #815 | ? |  | Merged PR #815 and follow-up #636 fixes are on main; issue remains open pending independent audit/owner approval against acceptance. |
| #637 | [Safety][Guard] Issue Y：パイプ・heredoc など標準入力経由の Python コードの判定 | #814, #965 | ? |  | Merged stdin-guard PRs (#965/#814) and fix commits are on main; issue remains open pending independent audit/owner approval. |
| #639 | [X3a][Guard] command-position / external launcher classification（#630 子） | #643, #952 | ? |  | Merged X3a PRs/fixes are on main; issue remains open pending independent audit/owner approval. |
| #640 | [X3b][Guard] program-naming options（#630 子） | #652 | ? |  | X3b implementation PR #652 and related blocker fixes (#664/#665) are merged on main; issue remains open pending independent audit/owner appr |
| #641 | [X3c][Guard] wrapper / shell parser（#630 子） | #968 | ? |  | Merged X3c PR #968 is on main; issue remains open pending independent audit/owner approval. |
| #642 | [X3d][Guard] interpreters and tools（#630 子） | #967 | ? |  | Merged X3d PR #967 is on main; issue remains open pending independent audit/owner approval. |
| #653 | [Safety][S7][#473] 命令内部で新規発生する IRQ の観測（TAM 実行中・ブロック転送の各ステップ、Timer 起点、IRQ1/IRQ2/T | #656 | ? |  | Merged PR #656 and real-core observation commits for #653 are on main; issue remains open pending independent audit/owner approval. |
| #654 | [Safety][S8][#473] m_mpr_buffer と TMA #$00 の観測（TAM の正常完了・拒否、単一・複数 MPR、IRQ との競合、方 | #657 | ? |  | Merged PR #657 and real-core observation commits for #654 are on main; issue remains open pending independent audit/owner approval. |
| #664 | [Guard][Issue A] 外部ランチャー・外部コマンドへの引き継ぎ・PATH 経由の暗黙起動（#640 X3b の範囲外） | #971 | ? |  | Merged PR #971 for Issue A is on main; issue remains open pending independent audit/owner approval. |
| #665 | [Guard][Issue B] 別セグメント PATH 変更・環境変数の実行時構築・判定時と実行時の環境不一致（#640 X3b の範囲外） | #970 | ? |  | Merged PR #970 for Issue B is on main; issue remains open pending independent audit/owner approval. |
| #684 | guard: python -c の読み取り専用 open() 許可を AST allowlist で再設計する（#626 後続） | #966 | ? | Y | Merged PR #966 pins bare open() DENY fail-closed, providing an explicit decision and tests/docs; issue remains open pending independent audi |
| #698 | [P1][CI][Guard] api-unimplemented-integration の CI 接続（信頼された許可リスト変更と変異検証） | #946 | ? | Y | PR #946 merged and wired api-unimplemented-integration into core-harness workflow/Makefile; closure still needs independent verification of  |
| #716 | [Safety][#473][P01] A+D+T 本番配線位置と停止意味論の設計 | #760 | ? | Y | Merged deliverable(s) present on origin/main (PR #760 merged 05a4dcc5); acceptance appears satisfied as design/test artifact; independent au |
| #717 | [Safety][#473][P02] 副作用なし peek と転送オペランド取得の可否・失敗時遮断 | #766 | ? | Y | Merged deliverable(s) present on origin/main (PR #766 merged e81aba2f); acceptance appears satisfied as design/test artifact; independent au |
| #720 | [Safety][#473][P05] D/T 停止・計算・自己上書きの mutation RED 証明 | #775 | ? | Y | Merged deliverable(s) present on origin/main (PR #775 merged 0f6ed87d); acceptance appears satisfied as design/test artifact; independent au |
| #721 | [Safety][#473][P06] 停止後の全状態・TransferEnd 順序・no-resume 契約 | #770 | ? | Y | Merged deliverable(s) present on origin/main (PR #770 merged b604dd8b); acceptance appears satisfied as design/test artifact; independent au |
| #722 | [Safety][#473][P07] TII/TIN/TDD/TIA/TAI 全5命令と境界長の回帰表 | #776 | ? | Y | Merged deliverable(s) present on origin/main (PR #776 merged fa93624f); acceptance appears satisfied as design/test artifact; independent au |
| #723 | [Safety][#473][P08] cold/warm observer と IRQ/JSR 区別の安全記録 | #773 | ? | Y | Merged deliverable(s) present on origin/main (PR #773 merged dcb43498); acceptance appears satisfied as design/test artifact; independent au |
| #724 | [Safety][#473][P09] debug/release 経路差と検証専用パッチ非混入 | #771 | ? | Y | Merged deliverable(s) present on origin/main (PR #771 merged 0c7157e7); acceptance appears satisfied as design/test artifact; independent au |
| #725 | [Safety][#473][P10] release gate fail-closed 維持と未検証昇格防止 | #769, #808 | ? | Y | Merged deliverable(s) present on origin/main (PR #769 merged 5a514b8c; PR #808 merged 9ddb461b); acceptance appears satisfied as design/test |
| #726 | [Safety][#473][P11] #367 証拠受取と転送安全主張の範囲照合 | #764 | ? | Y | Merged deliverable(s) present on origin/main (PR #764 merged f5d12966); acceptance appears satisfied as design/test artifact; independent au |
| #850 | [CI][P2] テスト段階化による開発効率改善の調査・設計 (L0-L4) | #851 | ? | Y | PR #851 merged the requested investigation/design markdown deliverable on main; independent audit/owner approval still required before close |
| #853 | [CI][P2] テスト段階化 Phase 1/3: #848統合後のCI台帳・計測ベースライン整合 | #899, #987 | ? | Y | PR #987 merged the requested ledger/baseline alignment doc changes; independent audit/owner approval still required before close. |
| #855 | [CI][P2] Phase 3: test-staging perf baseline ( comparison reference ) | #858, #899 | ? | Y | PR #858 merged the requested perf-baseline doc and PR #899 added comparison tooling; independent audit/owner approval still required before  |
| #867 | test(#865/D-1): forbidden-area non-contact regression (enumerator exclusion + en | #950 | ? |  | PR #950 merged to main; dedicated K-1 regression test file present; issue body states no Required/CI changes and synthetic fixtures only. In |
| #869 | test(#865/D-3): selector L3 fail-closed completeness (single full sequence, no s | #937 | ? |  | PR #937 merged to main; dedicated K-3 regression test present. Independent audit/owner approval still required. |
| #870 | test(#865/D-4): evidence identity regression (content-aware fingerprint, fail-cl | #948 | ? |  | PR #948 merged to main; dedicated K-4 regression test present. Independent audit/owner approval still required. |
| #871 | test(#865/D-5): CLI canonical-loader connection regression (provisional isolated | #951 | ? |  | PR #951 merged to main; dedicated K-5 regression test present. Independent audit/owner approval still required. |
| #885 | [CI][DEV] Investigate intermittent MA_MUL16S T5_mpr_change rejection classificat | #886 | ? |  | Investigation record merged on main and satisfies documented-investigation path of AC; natural reproduction not observed, residual risk/open |
| #892 | FOLLOW_UP (#888/#872): selector docstring accuracy + fixed /tmp test paths | #945 | ? |  | Both issue items are present on main and merged via PR #945. Independent audit/owner approval required before close. |
| #913 | [Wave5 FOLLOW_UP] Fused RUN-schedule + TABLE probe (same-run INPUT/TABLE evidenc | #917 | ? |  | Merged PR #917 delivered the requested synthetic fused probe on main; issue scope appears satisfied. Independent audit/owner approval requir |

## R2-03 Priority Merged-PR/Open-Issue Check

| Issue | Primary status | Close candidate | Open PRs | Merged PR refs | Unmet / reason not closed |
|---:|---|---:|---|---|---|
| #634 | CLOSE_CANDIDATE | Y |  | #1022 | Independent audit/owner approval not recorded in this audit.; Issue acceptance mentioned experimental BIOS/Frame Tracer reflection and specific test/check comma |
| #926 | PARTIALLY_IMPLEMENTED | N |  | #1043, #1046 | Issue is a tracking issue still OPEN; combined fit / remaining diet steps not shown as fully complete in this audit.; No closure evidence or owner-approved comp |
| #1021 | PARTIALLY_IMPLEMENTED | N |  | #1023 | Issue #1021 remains OPEN; full acceptance checklist needs consolidated verification on main.; #1024 records residual UNVERIFIED by design: T=1 mid-stream entry, |
| #1024 | PARTIALLY_IMPLEMENTED | N |  | #1044 | Issue OPEN. Residual UNVERIFIED by design: T=1 mid-stream entry, actual IRQ reentrancy inside MPR6 window.; Independent review/tooling constraints noted in comm |
| #1025 | PARTIALLY_IMPLEMENTED | N |  | #1045, #1048 | Issue OPEN. Comments defer T1 (non-git manifest contract), T2 (mode mismatch), T3 (verifier input-path restriction). |
| #1033 | PARTIALLY_IMPLEMENTED | N |  | #1041 | Issue OPEN; acceptance requires result-set equivalence tests, abnormal-case tests, existing staging tests PASS, measured 1/2/4/8/16 comparison table, and indepe |
| #1034 | PARTIALLY_IMPLEMENTED | N |  | #1060 | Core resplit/shard equalization work (integration-direct split, rc-1/rc-2 split, host split evaluation) not evidenced as merged.; Measured comparison table, ano |
| #1055 | PARTIALLY_IMPLEMENTED | N | #1064 | #1057 | PR #1064 is OPEN/BLOCKED and not merged; issue remains OPEN.; Full acceptance including inventory artifact/correction closure needs PR #1064 review/merge/owner  |
| #1056 | PARTIALLY_IMPLEMENTED | N |  | #1058 | Issue remains OPEN; acceptance includes broader PoC criteria (all listed capabilities, batch/single consistency, guard destruction detection, etc.) needing cons |
| #1016 | PARTIALLY_IMPLEMENTED | N |  | #1027 | Issue acceptance requires gate change as separate PR and Beam Free independent review before genuine execution; full acceptance not evidenced as satisfied.; No  |
| #1018 | PARTIALLY_IMPLEMENTED | N |  | #1032 | Issue remains OPEN; acceptance includes full affected-module/CI verification and independent review/owner approval before close.; Spot checks show named guard s |
| #1019 | PARTIALLY_IMPLEMENTED | N |  | #1026, #1030 | Item 2 observation-permit requests explicitly require Owner approval; not granted.; Issue comment records remaining MPR0 pre-call/entry-state doc inconsistency  |

## Owner Decision List

| Issue | Status | Domain | Decision needed |
|---:|---|---|---|
| #42 | TRACKING_PARENT | ex | Keep open; follow #707 research then #708 only after owner material/license decision and ABI evidence. |
| #81 | PARTIALLY_IMPLEMENTED | math | Keep open; decide OVERRIDES headroom/capacity ownership before any re-wire, then pursue genuine ABI corroboration and real-core verification. |
| #84 | NEEDS_RESEARCH | ext | Keep open; resolve generation/name semantics and owner-approved ABI scope before any ROM implementation claim. |
| #90 | BLOCKED_ABI | ext | Obtain owner decision on $50 naming/semantics scope after lineage review; only then define ABI and consider implementation. |
| #124 | BLOCKED_OWNER_DECISION | validation | Resolve #171 (independent approver + ruleset + VERIFIED_PATH_ENABLED flip + real main rerun) before closing #124. |
| #171 | BLOCKED_OWNER_DECISION | validation | Owner: secure independent human approver, change protect-main ruleset, then land reviewed VERIFIED_PATH_ENABLED flip and re-verify on main. |
| #271 | PARTIALLY_IMPLEMENTED | cd-rom | Owner/maintainer decision: restore or replace the removed ledger in a public-boundary-safe form, then re-audit #271 acceptance against current main. |
| #324 | BLOCKED_OWNER_DECISION | other | Prepare owner decision brief for remaining items (3-5) and any pending DEV_CALLABLE approvals; do not change gates. |
| #440 | PARTIALLY_IMPLEMENTED | security-gate | Get owner decision on required checks and apply/update ruleset+docs accordingly; keep guard skip semantics in mind. |
| #473 | TRACKING_PARENT | safety-gate | Continue child issue verification plan (#716 onward) without promoting to production safety claim; require owner approval before gate changes. |
| #476 | BLOCKED_DEPENDENCY | other | Obtain owner-confirmed canonical ROM identity; then regenerate/verify 81-slot triage under non-distribution rules. |
| #511 | SUPERSEDED_CANDIDATE | security-gate | Close or retitle/split #511 based on owner decision: track runner-trust hardening under #688 and keep any remaining artifact-guard scope as a new focused issue. |
| #626 | BLOCKED_OWNER_DECISION | security-gate | Keep closed-to-implementation as withdrawn; track any redesign under #684/#630 with owner-approved scope. |
| #635 | BLOCKED_PERMISSION | emulator | PREP_ONLY: prepare sanitized measurement plan/probe/output schema and fail-closed media-handling checks without private inputs. DO NOT execute commercial media measurement or acces |
| #649 | NEEDS_RESEARCH | security-gate | Research each listed form on current main with decision-level tests, then propose owner decisions (accept residual ALLOW vs DENY) and implementation slices. |
| #684 | CLOSE_CANDIDATE | security-gate | Owner/independent audit should confirm deny-pin satisfies #684 acceptance despite redesign title; close only after approval. |
| #698 | CLOSE_CANDIDATE | security-gate | Independently verify main CI job success, mutation checks, and owner-approved trusted allowlist handling; close only after approval. |
| #708 | BLOCKED_OWNER_DECISION | ex | Obtain owner decision on adoptable font assets/licensing after #707; confirm ABI minimum evidence and #173 gate constraints before any implementation PR. |
| #716 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #717 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #720 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #721 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #722 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #723 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #724 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #725 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #726 | CLOSE_CANDIDATE | validation | Run independent audit of deliverable against acceptance criteria; if satisfied, close with owner approval. |
| #735 | PARTIALLY_IMPLEMENTED | other | Perform independent audit against acceptance checklist (ABI table, host tests, synthetic harness, review/CI evidence); close only with owner approval. |
| #802 | BLOCKED_PERMISSION | other | Do not access ./rom or commercial media. Prepare/maintain sanitized synthetic prechecks and owner-permission procedure; execute commercial P0-D only after explicit owner permission |
| #850 | CLOSE_CANDIDATE | ci | Audit PR #851 deliverable against #850 acceptance criteria; close with owner approval if satisfied. |
| #853 | CLOSE_CANDIDATE | ci | Audit docs/test-staging-survey-850.md changes against #853 acceptance checklist; close with owner approval if satisfied. |
| #855 | CLOSE_CANDIDATE | ci | Audit baseline doc/tooling against #855 acceptance checklist and owner-judgment items; close or split follow-ups with owner approval. |
| #977 | BACKLOG | other | Draft owner-reviewed design for atomic claim/lock, audit cadence, enforcement points; do not implement before approval. |
| #1037 | BLOCKED_OWNER_DECISION | ci | Owner decision: accept YAML duplication as guard-visibility cost, or approve guarded design change allowing local pinned composites/anchors with updated artifact_guard tests. |

## Open PR / Active Session Overlap (R2-05)

> Snapshot/live-refresh evidence as of 2026-12-03 R2 audit window. PR CI/mergeability/head may drift; re-check live before any merge/dispatch action.

| PR | State | Draft | Merge | Head | Base | Refs/issues | Notes |
|---:|---|---:|---|---|---|---|---|
| #1011 | OPEN | N | BLOCKED | `f6da5890a0e7` | `main` | #62, #55 | checks fail=9 pend=0 |
| #1064 | OPEN | N | BLOCKED | `7bf2ab928951` | `main` | #1055 | checks fail=4 pend=0 |
| #1071 | OPEN | N | CLEAN | `f6e0ce9af895` | `main` | #1065, #1066 | checks fail=0 pend=0 |
| #1072 | OPEN | N | CLEAN | `0fce0fed2f7a` | `main` | #1068, #1065 | checks fail=0 pend=0 |
| #1073 | OPEN | N | CLEAN | `1b56b80dc8bb` | `main` | #1069, #1065 | checks fail=0 pend=0 |
| #1074 | OPEN | N | CLEAN | `e116bf47a8a2` | `main` | #1067, #1065, #1059 | checks fail=0 pend=0 |
| #1075 | OPEN | Y | BLOCKED | `b9c805e2eb55` | `main` | #844 | checks fail=9 pend=0 |
| #1076 | OPEN | N | CLEAN | `c35fcaa019c8` | `main` | #1066, #1065 | checks fail=0 pend=0 |
| #1077 | OPEN | Y | BLOCKED | `062b692f871a` | `main` | #1075, #1076 | checks fail=8 pend=1; audit artifact PR (this PR) |
| #1078 | OPEN | Y | UNSTABLE | `5ec8bfeebf35` | `agent/844-c2-continuity-20261203` | #844, #1075 | checks fail=0 pend=12; targets non-main base |

## BIOS API 81-slot Matrix Summary (R2-06)

Source of truth: `spec/dev_implementations.json` (release_eligible=false), `spec/api_contracts.json`, `spec/reference_jsr_gate.json`. Unregistered JSR slots are fail-closed DENY. No slot is ABI VERIFIED, JSR ALLOW, or DEV_CALLABLE.

| Metric | Value |
|---|---:|
| Slots total | 81 |
| DEV impl present (NOT_READY) | 22 |
| STUB / no DEV impl | 59 |
| ABI VERIFIED (reference) | 0 |
| JSR ALLOW | 0 |
| DEV_CALLABLE | 0 |
| release_eligible | false |

Full per-slot matrix is in `docs/open-issue-inventory-2026-12-03.api-matrix.json` (R3 regenerated from canonical spec fields; missing evidence = UNKNOWN/NOT_RUN).

## Dependency / Critical Path (R2-04, summary)

- Explicit dependency edges were extracted from issue bodies/worker audits; parent-child and mere relations are recorded separately in JSON fields (`depends_explicit`, `depends_implicit`, `parent`).
- No closure/merge actions taken. READY/BLOCKED inconsistencies are flagged in issue notes where found by workers.
- Machine-readable edge/diagnostics: `docs/open-issue-inventory-2026-12-03.deps.json` (435 explicit, 518 implicit, 171 parent edges; 0 cycles; 0 contradictions; 216 missing refs to closed issues).

### Key critical-path anchors

- **#171 VERIFIED path / attestation**: blocks VERIFIED promotion and real-main verify evidence; owner/independent review gate.
- **#324 ABI 3-axis / DEV ledger policy**: owner decision boundary for ABI/DEV status semantics.
- **#476 ROM identity**: blocks `bios.rom` release identity; ROM bytes remain private.
- **#1069 per-slot JSR gate procedure**: blocks JSR ALLOW promotion procedure; no ABI promotion implied.
- **#844 / #895 / #1033 / #1034 / #1036 / #1037**: CI/dev-cycle throughput and staging/provenance path; active PRs exist.
- **#635/#802/#894/#1019**: commercial observation permission/sanitization boundary; no `./rom` access in this audit.

## Dev Environment / CI / Policy / Safety Gate (R2-08)

- Branch protection ruleset **25220357 `protect-main`** is **active** (`refs/heads/main`).
- Required status checks: `bios-dev`, `verify`, `guard-bios-dev`, `guard-verify`, `guard-core-harness`, `guard-bcdbin-core`.
- PR merge requires PR (ruleset includes pull_request rule). No required approving review count was exposed by the retrieved parameters; treat review policy as ruleset-configured, not "unprotected".
- Safety gates preserved: `release_eligible=false`, 81 slots NOT_READY, ABI VERIFIED 0/81, JSR ALLOW 0/81, DEV_CALLABLE 0, reference JSR gate fail-closed.
- CI/dev-env active areas: #895 tracking, #1033/#1034 staging parallelism, #1036 unified staging, #1037 C3 design-review blocked, #844 G5 shadow observation.

## Next Development Wave Plan (A-H)

| Wave | Focus | Candidate issues / PRs | Dependencies / gates | DoD | Risk |
|---|---|---|---|---|---|
| A | PR/CI convergence | #1076,#1064,#1071-#1074,#1075,#1077,#1078,#1011 | CI green, review, no gate weakening | PRs reviewed/updated/merged or explicitly blocked with evidence | Medium: CI drift / stacked PR bases |
| B | Close-candidate audit | 35 CLOSE_CANDIDATE issues | Independent audit + Owner approval | Each has evidence record; no unauthorized closure | Low if audited; High if mass-closed |
| C | CI/dev throughput | #895,#1033,#1034,#1036,#1039,#1055 | Measured before/after, required checks unchanged | Latency reduced with safety gates preserved | Medium: staging equivalence |
| D | ABI/reference evidence | #171,#324,#476,#1065,#1069 | Owner decisions, reference procurement, ruleset/review | Evidence plan/procedure approved; no ungrounded promotion | High: external/proprietary constraints |
| E | G5/commercial observation | #635,#802,#844,#894,#1019 | Owner permission, sanitization, no `./rom` disclosure | Observation evidence recorded safely or BLOCKED | High: permission/provenance |
| F | Blackbox/compat harness | #1055,#1056,#1059,#1061,#1065-#1070 | Existing PRs, fail-closed gates | Harness/tests/docs merged with no ABI overclaim | Medium |
| G | Multibank/toolchain | #926,#1020,#1021,#1024,#1025 | Runtime invariant evidence, staging/toolchain stability | Acceptance criteria met with independent review | Medium |
| H | Domain implementation backlog | READY_TO_START/PARTIALLY_IMPLEMENTED per domain | Domain deps and ABI gates | Small, reviewable PRs with tests/docs | Medium |

## Audit Summary

- Batch worker audits: 12/12 completed, 276/276 issues covered.
- This R2 draft includes aggregation consistency checks and close-candidate/PR overlap review; a separate independent re-audit pass is still required before marking `INVENTORY_COMPLETE`.
- Known residual risks: close-candidate acceptance interpretation, parent-child normalization, dependency cycle exhaustive proof, PR CI drift after snapshot.

## Diff from Prior Inventory (R1)

| Metric | R1 | R2 |
|---|---:|---:|
| BACKLOG | 0 | 2 |
| BLOCKED_ABI | 1 | 9 |
| BLOCKED_DEPENDENCY | 59 | 45 |
| BLOCKED_ENVIRONMENT | 1 | 4 |
| BLOCKED_OWNER_DECISION | 2 | 6 |
| BLOCKED_PERMISSION | 1 | 2 |
| CLOSE_CANDIDATE | 0 | 35 |
| NEEDS_RESEARCH | 41 | 26 |
| PARTIALLY_IMPLEMENTED | 5 | 75 |
| PR_IN_PROGRESS | 9 | 7 |
| READY_TO_START | 46 | 12 |
| SUPERSEDED_CANDIDATE | 0 | 1 |
| TRACKING_PARENT | 111 | 52 |
| CLOSE_CANDIDATE | 0 (conservative) | 35 |
| Total | 276 | 276 |

R2 reclassified many per-API tracker issues from `TRACKING_PARENT` to `PARTIALLY_IMPLEMENTED`/`NEEDS_RESEARCH`/`BLOCKED_*` based on current main evidence, while preserving the rule that parent role != no remaining work.

## Full Issue Ledger (276)

| # | Title | Status | Sup.Prio | Domain | Parent | Deps(exp) | Open PRs | Close | Owner | Next action |
|---:|---|---|---:|---|---:|---|---|---:|---:|---|
| 1 | [P0][Research] Verify Super System Card 3.0 ROM format, reset path and | TRACKING_PARENT | P0 | research |  |  |  |  |  | Keep as tracking research parent; close only after remaining ROM/layout/boot unknowns are  |
| 2 | [P0][Build] Establish deterministic HuC6280 BIOS toolchain and image v | TRACKING_PARENT | P0 | build-rom |  | #1 |  |  |  | Keep tracking; revisit when #1 contract is sufficiently settled and BIOS-specific layout v |
| 3 | [P0][Spec] Inventory System Card 3.0 BIOS APIs and build provenance-aw | TRACKING_PARENT | P0 | other |  |  |  |  |  | Keep as tracking parent; drive child API contracts/evidence through individual issues. |
| 4 | [P0][Boot] Implement minimal HuC6280 System Card ROM startup in real e | TRACKING_PARENT | P0 | boot-init |  | #1,#2,#6 |  |  |  | Keep tracking; prioritize #143/#145 child completion only when dependencies/ABI evidence a |
| 5 | [P0][CD] Implement CD command, sector-read and synthetic homebrew disc | TRACKING_PARENT | P0 | cd-rom |  | #1,#2,#6,#8 |  |  |  | Keep tracking; advance only through child issues with verified ABI/contracts. |
| 6 | [P0][Geargrafx] Build pinned headless MCP emulator harness with real-c | TRACKING_PARENT | P0 | emulator |  |  |  |  |  | Keep tracking; prioritize #103/MCP and cross-core evidence as separate scoped issues. |
| 7 | [P1][Validation] Introduce independent compatibility tests, evidence s | TRACKING_PARENT | P1 | validation |  | #6 |  |  |  | Keep tracking; advance through scoped child issues for evidence hash/pin, field correspond |
| 8 | [P0][Policy] Enforce original-code provenance and prevent proprietary  | TRACKING_PARENT | P0 | policy |  |  |  |  |  | Keep tracking; handle remaining CI/release boundary and review-policy items as scoped chil |
| 9 | [API][P0][CD] $00 CD_BOOT | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 10 | [API][P0][CD] $01 CD_RESET | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 11 | [API][P0][CD] $02 CD_BASE | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 12 | [API][P0][CD] $03 CD_READ | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 13 | [API][P0][CD] $04 CD_SEEK | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 14 | [API][P0][CD] $05 CD_EXEC | TRACKING_PARENT | P0 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 15 | [API][P1][CD] $06 CD_PLAY | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 16 | [API][P1][CD] $07 CD_SEARCH | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 17 | [API][P1][CD] $08 CD_PAUSE | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 18 | [API][P1][CD] $09 CD_STAT | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 19 | [API][P1][CD] $0A CD_SUBQ | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 20 | [API][P1][CD] $0B CD_DINFO | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 21 | [API][P1][CD] $0C CD_CONTNTS | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 22 | [API][P1][CD] $0D CD_SUBRQ / CD_SUBRD | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 23 | [API][P1][CD] $0E CD_PCMRD | TRACKING_PARENT | P1 | cd-rom |  | #1 |  |  |  | Keep open as tracking parent; advance only through child issues with verified ABI and real |
| 24 | [API][P1][CD] $0F CD_FADE | TRACKING_PARENT | P1 | cd-rom |  | #1,#2,#6,#8 |  |  |  | Keep open as tracking parent; prioritize only after dependencies/ABI/provenance evidence a |
| 25 | [API][P1][ADPCM] $10 AD_RESET | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open as tracking parent; drive children #292-#296 through contract/evidence gates bef |
| 26 | [API][P1][ADPCM] $11 AD_TRANS | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open as tracking parent; progress via children with ABI/provenance gates enforced. |
| 28 | [API][P1][ADPCM] $12 AD_READ | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 29 | [API][P1][ADPCM] $13 AD_WRITE | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 30 | [API][P1][ADPCM] $14 AD_PLAY | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 31 | [API][P1][ADPCM] $15 AD_CPLAY | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 32 | [API][P1][ADPCM] $16 AD_STOP | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 33 | [API][P1][ADPCM] $17 AD_STAT | TRACKING_PARENT | P1 | adpcm |  | #1,#2,#6,#8 |  |  |  | Keep open; treat W13 zero-tests as guard scaffolding only. Next meaningful step is contrac |
| 34 | [API][P1][BURAM] $18 BM_FORMAT | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 35 | [API][P1][BURAM] $19 BM_FREE | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 36 | [API][P1][BURAM] $1A BM_READ | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 37 | [API][P1][BURAM] $1B BM_WRITE | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 38 | [API][P1][BURAM] $1C BM_DELETE | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 39 | [API][P1][BURAM] $1D BM_FILES | TRACKING_PARENT | P1 | buram |  | #1,#2,#6,#8 |  |  |  | Keep open; advance contract/provenance/fixture work under existing decomposition before an |
| 40 | [API][P0][EX] $1E EX_GETVER | PARTIALLY_IMPLEMENTED | P0 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Separate DEV project-spec impl from genuine ABI verification; obtain reference  |
| 41 | [API][P2][EX] $1F EX_SETVEC | TRACKING_PARENT | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open as tracking parent; prioritize after dependencies/ABI evidence. |
| 42 | [API][P2][EX] $20 EX_GETFNT | TRACKING_PARENT | P2 | ex |  | #1,#2,#6,#8 |  |  | Y | Keep open; follow #707 research then #708 only after owner material/license decision and A |
| 43 | [API][P2][EX] $21 EX_JOYSNS | PARTIALLY_IMPLEMENTED | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Maintain DEV_EXPERIMENTAL labeling; do not claim reference ABI compatibility. N |
| 44 | [API][P2][EX] $22 EX_JOYREP | PARTIALLY_IMPLEMENTED | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Maintain DEV_EXPERIMENTAL labeling; do not claim reference ABI compatibility. N |
| 45 | [API][P2][EX] $23 EX_SCRSIZ | PARTIALLY_IMPLEMENTED | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Maintain DEV_EXPERIMENTAL labeling; do not claim reference ABI compatibility. N |
| 46 | [API][P2][EX] $24 EX_DOTMOD | PARTIALLY_IMPLEMENTED | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Treat scaffold as experimental only; do not register as ABI-verified impl. Next |
| 47 | [API][P2][EX] $25 EX_SCRMOD | PARTIALLY_IMPLEMENTED | P2 | ex |  | #1,#2,#6,#8 |  |  |  | Keep open. Keep scaffold/observation artifacts labeled experimental; pursue genuine ABI co |
| 48 | [API][P2][EX] $26 EX_IMODE | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_IMODE contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 49 | [API][P2][EX] $27 EX_VMODE | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_VMODE contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 50 | [API][P2][EX] $28 EX_HMODE | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_HMODE contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 51 | [API][P2][EX] $29 EX_VSYNC | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_VSYNC contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 52 | [API][P2][EX] $2A EX_RCRON | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_RCRON contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 53 | [API][P2][EX] $2B EX_RCROFF | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #53 open; treat merged work as DEV-only experimental evidence only. If pursuing genui |
| 54 | [API][P2][EX] $2C EX_IRQON | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #54 open; separate DEV-only D2 evidence from genuine ABI verification. Update ledgers |
| 55 | [API][P2][EX] $2D EX_IRQOFF | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #55 open; do not promote beyond DEV-only PROJECT_SPEC_ONLY without provenance review  |
| 56 | [API][P2][EX] $2E EX_BGON | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #56 open; separate DEV-only BGON override from genuine ABI-verified System Card behav |
| 57 | [API][P2][EX] $2F EX_BGOFF | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_BGOFF contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 58 | [API][P2][EX] $30 EX_SPRON | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_SPRON contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 59 | [API][P2][EX] $31 EX_SPROFF | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_SPROFF contract/provenance (deps #1/#2/#6/#8); do not implement withou |
| 60 | [API][P2][EX] $32 EX_DSPON | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_DSPON contract/provenance (deps #1/#2/#6/#8); do not implement without |
| 61 | [API][P2][EX] $33 EX_DSPOFF | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #61 open; treat DSPOFF code as DEV-only experimental evidence, not ABI-verified closu |
| 62 | [API][P2][EX] $34 EX_DMAMOD | PR_IN_PROGRESS | P2 | ex | #3 | #1,#2,#6,#8 | #1011 |  |  | Review PR #1011 for scope, provenance, CI/review blockers; do not merge without owner appr |
| 63 | [API][P2][EX] $35 EX_SPRDMA | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #63 open; preserve distinction between preservation-only scaffold and genuine ABI-ver |
| 64 | [API][P2][EX] $36 EX_SATCLR | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #64 open; treat SATCLR scaffold as DEV-only experimental evidence, not genuine ABI cl |
| 65 | [API][P2][EX] $37 EX_SPRPUT | NEEDS_RESEARCH | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Research genuine EX_SPRPUT contract/provenance (deps #1/#2/#6/#8); do not implement withou |
| 66 | [API][P2][EX] $38 EX_SETRCR | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #66 open; any genuine EX_SETRCR claim requires provenance review and ABI-verified evi |
| 67 | [API][P2][EX] $39 EX_SETRED | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #67 open; any genuine EX_SETRED claim requires provenance review and ABI-verified evi |
| 68 | [API][P2][EX] $3A EX_SETWRT | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #68 open; do not treat DEV-only SETWRT as genuine ABI closure. |
| 69 | [API][P2][EX] $3B EX_SETDMA | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #69 open; any genuine EX_SETDMA claim requires provenance review and ABI-verified evi |
| 70 | [API][P2][EX] $3C EX_BINBCD | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep #70 open; do not conflate internal DEV BINBCD routine with verified System Card EX_BI |
| 71 | [API][P2][EX] $3D EX_BCDBIN | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep open; if pursuing, separate DEV maintenance from reference-ABI corroboration/verifica |
| 72 | [API][P2][EX] $3E EX_RND | PARTIALLY_IMPLEMENTED | P2 | ex | #3 | #1,#2,#6,#8 |  |  |  | Keep open; treat current impl as DEV-only placeholder until reference EX_RND contract is c |
| 73 | [API][P2][MATH] $3F MA_MUL8U | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; separate DEV impl from reference ABI verification/approval. |
| 74 | [API][P2][MATH] $40 MA_MUL8S | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; preserve DEV impl but require reference ABI corroboration/verification before c |
| 75 | [API][P2][MATH] $41 MA_MUL16U | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; require reference ABI corroboration/verification for closure. |
| 76 | [API][P2][MATH] $42 MA_DIV16S | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; corroborate reference semantics including name/number conflict before any closu |
| 77 | [API][P2][MATH] $43 MA_DIV16U | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; corroborate reference semantics including name/number conflict before any closu |
| 78 | [API][P2][MATH] $44 MA_SQRT | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; use existing DEV impl/prep doc as base, but complete reference ABI corroboratio |
| 79 | [API][P2][MATH] $45 MA_SIN | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; retain DEV impl as non-reference placeholder pending ABI corroboration/verifica |
| 80 | [API][P2][MATH] $46 MA_COS | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  |  | Keep open; retain DEV impl as non-reference placeholder pending ABI corroboration/verifica |
| 81 | [API][P2][MATH] $47 MA_ATNI | PARTIALLY_IMPLEMENTED | P2 | math | #3 | #1,#2,#6,#8 |  |  | Y | Keep open; decide OVERRIDES headroom/capacity ownership before any re-wire, then pursue ge |
| 82 | [API][P2][EXT] $48 PSG_BIOS | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research/corroborate dispatcher ABI before implementation; coordinate with PSG subissues # |
| 83 | [API][P2][EXT] $49 GRP_BIOS | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research/corroborate dispatcher ABI and subcommand contract before implementation. |
| 84 | [API][P2][EXT] $4A KEY_BIOS / EX_MEMOPEN | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  | Y | Keep open; resolve generation/name semantics and owner-approved ABI scope before any ROM i |
| 85 | [API][P2][EXT] $4B PSG_DRIVE / PSG_DRIVER | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research ABI/name/semantics before implementation. |
| 86 | [API][P2][EXT] $4C EX_COLORC / EX_COLORCMD | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research naming/ABI/side effects before implementation; do not silently resolve name confl |
| 87 | [API][P2][EXT] $4D AD_STREAM_START | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research ABI/semantics and confirm System Card version specificity before implementation. |
| 88 | [API][P2][EXT] $4E AD_STREAM_POLL | NEEDS_RESEARCH | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Research alongside #87; define polling ABI/state semantics before implementation. |
| 89 | [API][P2][EXT] $4F MA_MUL16S | PARTIALLY_IMPLEMENTED | P2 | ext | #3 | #1,#2,#6,#8 |  |  |  | Keep open; retain DEV impl pending reference ABI corroboration/verification. |
| 90 | [API][P2][EXT] $50 MA_DIV8U / MA_CBASIS | BLOCKED_ABI | P2 | ext | #3 | #1,#2,#6,#8 |  |  | Y | Obtain owner decision on $50 naming/semantics scope after lineage review; only then define |
| 91 | [API][P2][PSG-SUB] 48/00 PSG_ON | BLOCKED_DEPENDENCY | P3 | psg-sub | #3 | #1,#2,#6,#8… |  |  |  | Block on #82 PSG_BIOS dispatcher ABI; do not implement subcommand before dispatcher contra |
| 92 | [API][P2][PSG-SUB] 48/01 PSG_OFF | BLOCKED_DEPENDENCY | P3 | psg-sub | #3 | #1,#2,#6,#8… |  |  |  | Block on #82 PSG_BIOS dispatcher ABI; do not implement subcommand before dispatcher contra |
| 93 | [API][P2][PSG-SUB] 48/02 PSG_INIT | BLOCKED_DEPENDENCY | P3 | psg-sub | #3 | #1,#2,#6,#8… |  |  |  | Block on #82 PSG_BIOS dispatcher ABI; do not implement subcommand before dispatcher contra |
| 94 | [API][P2][PSG-SUB] 48/03 PSG_BANK | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 95 | [API][P2][PSG-SUB] 48/04 PSG_TRACK | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 96 | [API][P2][PSG-SUB] 48/0B PSG_PLAY | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 97 | [API][P2][PSG-SUB] 48/0C PSG_MSTAT | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 98 | [API][P2][PSG-SUB] 48/10 PSG_ASTOP | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 99 | [API][P2][PSG-SUB] 48/13 PSG_FDOUT | BLOCKED_ABI | P2 | psg-sub | #48 | #48 |  |  |  | Block on verified PSG_BIOS ($48) ABI; then implement/test one subfunction per PR. |
| 103 | [Emulator Integration][Testing] Extend Geargrafx libretro smoke eviden | TRACKING_PARENT | P3 | emulator | #6 |  |  |  |  | Keep open as harness follow-up under #6; tackle when standalone Geargrafx MCP env is avail |
| 105 | [P0][Reuse][License] 既存OSS BIOS/ランタイムの再利用優先とAPI別ライセンス監査 | TRACKING_PARENT | P1 | reuse-license |  |  |  |  |  | Drive #309 to completion; update #105 acceptance checklist with evidence links. |
| 124 | [P1][Validation] 互換性・CD_READ 実行証跡の真正性（署名・CI attestation）を実装する | BLOCKED_OWNER_DECISION | P1 | validation |  | #171 |  |  | Y | Resolve #171 (independent approver + ruleset + VERIFIED_PATH_ENABLED flip + real main reru |
| 140 | [P1][CD_PLAY][Model] CD-DA状態遷移のホストモデルと未解決事項台帳 | PARTIALLY_IMPLEMENTED | P2 | cd-rom | #15 |  |  |  |  | Split remaining unmeasured #135 reconciliation items into follow-up; then re-audit for clo |
| 145 | [P0][CD][Boot] 自作CDのBIOS経由ロード→制御移譲の統合試験 | BLOCKED_DEPENDENCY | P1 | cd-rom | #5 | #4,#149,#241,#291 |  |  |  | Keep blocked until #4 + required CD services are callable through BIOS boot path; then imp |
| 147 | [P0][CD_BASE][Implementation] 検証済みABIに基づく呼出可能CD_BASEサービス | BLOCKED_ABI | P1 | cd-rom | #11 |  |  |  |  | Complete ABI verification (#138/#146/#186/#187 chain as needed) before implementation. |
| 149 | [P0][CD_READ][Implementation] 最小1セクター転送を呼出可能BIOSサービス化 | BLOCKED_DEPENDENCY | P1 | cd-rom | #12 | #11,#148,#188,#189… |  |  |  | Satisfy #188/#189/#190/#11 evidence gates, then wire slot $03 only with real-core tests. |
| 150 | [P1][CD_PLAY][Research] CD_PLAYの引数・終了・レジスタ副作用ABI台帳 | CLOSE_CANDIDATE | P2 | cd-rom | #15 |  |  | Y |  | Request independent audit of #150 ledger/guard against acceptance; close only after approv |
| 151 | [P1][CD_PLAY][Implementation] 検証済み範囲の再生開始をBIOS APIへ接続 | BLOCKED_DEPENDENCY | P2 | cd-rom | #15 | #140,#141,#150 |  |  |  | Promote #150 ledger items to verified ABI evidence (local ref/real-core as allowed) before |
| 171 | [P1][Validation] 本番でtrusted VERIFIEDを有効化する（plan A: 独立した人間の承認者 + VERIFI | BLOCKED_OWNER_DECISION | P1 | validation | #124 | #1 |  |  | Y | Owner: secure independent human approver, change protect-main ruleset, then land reviewed  |
| 172 | [P1][Validation][Reference BIOS] 90機能・270シナリオの参照計画と安全な非実行ゲート（PR #170） | PARTIALLY_IMPLEMENTED | P2 | validation |  |  |  |  |  | Reconcile #172 acceptance against current public-tree artifacts; either restore compliant  |
| 173 | [P1][Validation][Reference BIOS] API JSR用in-core RAM/I/O強制監視とfail-clos | BLOCKED_DEPENDENCY | P1 | validation | #172 | #361,#365,#366,#367 |  |  |  | Close #365/#366/#367/#361 with evidence, then re-audit #173 against full acceptance; keep  |
| 183 | [P0][CD_RESET][ROM-Primitive] 検証済みバスリセット最小処理の独立HuC6280実装 | NEEDS_RESEARCH | P1 | cd-rom | #10 |  |  |  |  | Re-establish #182 ABI/safety evidence; only then implement minimal verified primitive in s |
| 184 | [P0][CD_RESET][ROM-Entry] $01ジャンプ表接続と正常/無媒体の実コア復帰テスト | BLOCKED_DEPENDENCY | P1 | cd-rom | #10 | #182,#183 |  |  |  | After #183+#182, wire only slot $01 with minimal real-core pos/neg tests. |
| 185 | [P0][CD_RESET][Edge] BUSY/timeout/途中RESET負例の追加回帰 | BLOCKED_DEPENDENCY | P1 | cd-rom | #10 | #184 |  |  |  | Implement after #184 real-core PASS; keep unknown expectations as UNKNOWN/BLOCKED. |
| 186 | [P0][CD_BASE][Reference-LBA] 純正$02でLBA/INDEX01基準候補を1条件ずつ観測 | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #11 | #173 |  |  |  | When #173 allows safe reference JSR, run minimal discriminating observations and record ob |
| 187 | [P0][CD_BASE][Reference-State] 純正$02の戻り値・MPR/RAMとRESET後保持の限定観測 | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #11 | #173,#186 |  |  |  | After #186/#173, perform minimal safe reference observations and update ledger with observ |
| 188 | [P0][CD_READ][Reference-Modes] 1セクターの転送先モードとcount境界を観測 | BLOCKED_DEPENDENCY | P0 | cd-rom | #12 | #11,#139,#148 |  |  |  | Satisfy #173/#365/#366/#367 gate and independent approval, then run approved reference obs |
| 189 | [P0][CD_READ][Reference-Errors] 無媒体/範囲外の戻りと副作用の限定観測 | PARTIALLY_IMPLEMENTED | P0 | cd-rom | #12 | #148,#188 |  |  |  | After #188 mode/gate prerequisites, perform approved reference negative-case observation a |
| 190 | [P0][CD_READ][ROM-Transport] 1セクターRAM転送の独立HuC6280処理 | BLOCKED_ABI | P0 | cd-rom | #12 | #11,#148,#188,#189 |  |  |  | Wait for settled #188/#189/#11 ABI/contract; then implement isolated transport routine wit |
| 218 | [P0][CD_SEEK][ROM-Primitive] 検証済み最小モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P0 | cd-rom | #13 | #11,#12 |  |  |  | Establish verified minimal seek ABI/device evidence, then implement isolated primitive wit |
| 219 | [P0][CD_SEEK][ROM-Entry] $04ジャンプ表接続と実コア呼出復帰テスト | BLOCKED_DEPENDENCY | P0 | cd-rom | #13 | #173,#174,#218 |  |  |  | Complete #218 and ABI adjudication first; then wire slot $04 only with real-core evidence. |
| 225 | [P1][Spec][Evidence] OBSERVED証拠とcontract fieldの意味的対応を検証 | PARTIALLY_IMPLEMENTED | P1 | other |  | #3,#7,#207,#208… |  |  |  | Confirm CI/independent review and closure conditions in issue; keep fail-closed/authentici |
| 230 | [P1][CD_STAT][Fixture] $09 純正参照の非実行シナリオとBLOCKEDゲート | CLOSE_CANDIDATE | P1 | cd-rom | #18 | #170,#172,#173,#228 |  | Y |  | Run independent audit against acceptance criteria and close only with owner approval. |
| 231 | [P1][CD_STAT][Diagnostic] 合成媒体で状態問い合わせを実コア観測 | CLOSE_CANDIDATE | P1 | cd-rom | #18 | #6,#133,#135,#144 |  | Y |  | Independent audit of recorded evidence/provenance; close only with owner approval. |
| 232 | [P1][CD_STAT][ROM-Primitive] 1状態照会だけの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #18 | #144,#173 |  |  |  | Settle CD_STAT caller/callee ABI with evidence; then implement one minimal primitive witho |
| 233 | [P1][CD_STAT][ROM-Entry] slot $09接続とJSR復帰の実コア検証 | BLOCKED_DEPENDENCY | P1 | cd-rom | #18 | #173,#174,#232 |  |  |  | Complete #232 and ABI adjudication; then wire slot $09 only with real-core evidence. |
| 236 | [P1][CD_DINFO][Diagnostic] 合成CDのTOC単一照会を実コア観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #20 | #6,#122,#135 |  |  |  | Confirm CD_DINFO fixture/prereqs and implement one bounded real-core TOC diagnostic with s |
| 237 | [P1][CD_DINFO][ROM-Primitive] 1 TOC照会種別の独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #20 | #11,#173 |  |  |  | Settle CD_DINFO contract/diagnostic evidence; then implement one minimal TOC primitive. |
| 238 | [P1][CD_DINFO][ROM-Entry] slot $0B接続と4byte出力の実コア検証 | BLOCKED_DEPENDENCY | P1 | cd-rom | #20 | #173,#174,#237 |  |  |  | Complete #237 and ABI adjudication; then wire one slot $0B mode with real-core evidence. |
| 240 | [P0][CD_EXEC][Fixture] 合成ロードペイロードと安全な非実行参照ケース | PARTIALLY_IMPLEMENTED | P0 | cd-rom | #14 | #145,#170,#172,#173… |  |  |  | Close remaining residuals called out in issue body: real reference input handling, non-exe |
| 241 | [P0][CD_EXEC][ROM-Loader] 1セクター読込済み処理のRAMロード連結 | BLOCKED_DEPENDENCY | P0 | cd-rom | #14 | #11,#14,#149,#190 |  |  |  | Resolve CD_READ/ABI dependencies, then implement loader-only glue with bounded real-core e |
| 243 | [P0][CD_EXEC][ROM-Entry] slot $05の最小ロード→制御移譲接続 | BLOCKED_DEPENDENCY | P0 | cd-rom | #14 | #149 |  |  |  | Complete contract/loader/handoff prerequisites and real-core evidence before slot $05 wiri |
| 244 | [#215] 実測: IRQ による完了通知の正例・負例 | BLOCKED_ENVIRONMENT | P3 | cd-rom | #215 | #215 |  |  |  | Run fixed-Geargrafx measurement for IRQ completion path and record pos/neg evidence withou |
| 245 | [#215] 実測: 無媒体（ディスクなし）の正例・負例 | NEEDS_RESEARCH | P3 | cd-rom | #215 |  |  |  |  | Implement no-media probe case with source-grounded expectations, then collect fixed-Geargr |
| 246 | [#215] 観測: SCSI トレース固有の診断イベント | NEEDS_RESEARCH | P3 | cd-rom | #215 | #215 |  |  |  | Make source-grounded trace capture decision, add minimal probe support, and measure invali |
| 247 | [#215] 確認: 基準実測のサンプル数差（29685 / 29686）と evidence 照合 | BLOCKED_ENVIRONMENT | P3 | cd-rom | #215 | #215 |  |  |  | Obtain user WSL rerun on same SHA plus evidence JSON body; compare hashes/summaries and re |
| 251 | [P1][CD_SEARCH][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #16 | #16 |  |  |  | Confirm fixture/prereqs, then implement bounded device-layer CD_SEARCH diagnostic with syn |
| 252 | [P1][CD_SEARCH][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #16 | #251 |  |  |  | After #251/contract evidence, implement isolated primitive with bounded wait and real-core |
| 253 | [P1][CD_SEARCH][ROM-Entry] slot接続・復帰/副作用の実コア確認 | BLOCKED_DEPENDENCY | P1 | cd-rom | #16 | #252 |  |  |  | Complete #252 and ABI adjudication; then wire slot $07 only with real-core evidence. |
| 256 | [P1][CD_PAUSE][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #17 |  |  |  |  | Confirm fixture/harness prerequisites; prepare synthetic-media real-core diagnostic per ac |
| 257 | [P1][CD_PAUSE][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #17 |  |  |  |  | Keep blocked until Contract/Fixture/Diagnostic provide verified mode facts; then implement |
| 258 | [P1][CD_PAUSE][ROM-Entry] slot接続・復帰/副作用の実コア確認 | BLOCKED_DEPENDENCY | P1 | cd-rom | #17 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 261 | [P1][CD_SUBQ][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #19 |  |  |  |  | Confirm fixture/harness prerequisites; run device-layer synthetic-media diagnostic with bo |
| 262 | [P1][CD_SUBQ][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #19 |  |  |  |  | Keep blocked until prerequisite evidence exists; then implement single verified mode only. |
| 263 | [P1][CD_SUBQ][ROM-Entry] slot接続・復帰/副作用の実コア確認 | BLOCKED_DEPENDENCY | P1 | cd-rom | #19 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 265 | [P1][CD_CONTNTS][Fixture] 合成媒体・非実行参照と境界負例 | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #21 |  |  |  |  | Audit merged fixture against full acceptance checklist (independent review/CI/latest-HEAD  |
| 266 | [P1][CD_CONTNTS][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 | READY_TO_START | P1 | cd-rom | #21 |  |  |  |  | Use merged #265 fixture and existing real-core harness to plan bounded device-layer diagno |
| 267 | [P1][CD_CONTNTS][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #21 |  |  |  |  | Keep blocked until diagnostic/contract evidence identifies a verified single mode. |
| 268 | [P1][CD_CONTNTS][ROM-Entry] slot接続・復帰/副作用の実コア確認 | BLOCKED_DEPENDENCY | P1 | cd-rom | #21 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 271 | [P1][CD_SUBRQ_SUBRD][Contract] caller ABI・戻り値の出典別裁定 | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #22 |  |  |  | Y | Owner/maintainer decision: restore or replace the removed ledger in a public-boundary-safe |
| 272 | [P1][CD_SUBRQ_SUBRD][Fixture] 非実行参照と合成境界ケース | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #22 |  |  |  |  | Resolve #825 with publicly grounded request-kind semantics (or owner-approved scope update |
| 273 | [P1][CD_SUBRQ_SUBRD][Diagnostic] 合成媒体での実コアデバイス観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #22 |  |  |  |  | After #825 grounds request-kind semantics (or owner scopes a device-layer-only observation |
| 274 | [P1][CD_SUBRQ_SUBRD][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #22 |  |  |  |  | Keep blocked until contract/grounded-kind/diagnostic evidence is sufficient for one verifi |
| 275 | [P1][CD_SUBRQ_SUBRD][ROM-Entry] slot接続・実コア呼出復帰検証 | BLOCKED_DEPENDENCY | P1 | cd-rom | #22 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 278 | [P1][CD_PCMRD][Diagnostic] 合成媒体での実コアデバイス観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #23 |  |  |  |  | Confirm fixture/harness prerequisites; prepare bounded synthetic-media device-layer diagno |
| 280 | [P1][CD_PCMRD][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #23 |  |  |  |  | Keep blocked until prerequisite evidence exists; implement single verified mode only. |
| 281 | [P1][CD_PCMRD][ROM-Entry] slot接続・実コア呼出復帰検証 | BLOCKED_DEPENDENCY | P1 | cd-rom | #23 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 283 | [P1][CD_FADE][Fixture] 非実行参照と合成境界ケース | PARTIALLY_IMPLEMENTED | P1 | cd-rom | #24 |  |  |  |  | Independent audit of revised 10 criteria against latest main and CI/review records; close  |
| 284 | [P1][CD_FADE][Diagnostic] 合成媒体での実コアデバイス観測 | BLOCKED_DEPENDENCY | P1 | cd-rom | #24 |  |  |  |  | Plan bounded real-core diagnostic for the migrated grounded single fade mode transition on |
| 285 | [P1][CD_FADE][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | BLOCKED_DEPENDENCY | P1 | cd-rom | #24 |  |  |  |  | Keep blocked until diagnostic/contract evidence identifies a verified single mode. |
| 287 | [P1][CD_FADE][ROM-Entry] slot接続・実コア呼出復帰検証 | BLOCKED_DEPENDENCY | P1 | cd-rom | #24 |  |  |  |  | Keep BLOCKED_ABI; do not wire slot before reviewed contract and merged primitive. |
| 291 | [P0][CD_BOOT][ROM-Entry] slot $00のレビュー済み契約に限定した起動連結 | BLOCKED_DEPENDENCY | P0 | cd-rom | #9 |  |  |  |  | Keep BLOCKED; do not implement ROM-entry until #145/contract/ABI prerequisites are evidenc |
| 295 | [P1][AD_RESET][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | PARTIALLY_IMPLEMENTED | P1 | adpcm | #25 |  |  |  |  | Split/complete remaining busy-boundary observation and wire reproducible CI/review evidenc |
| 296 | [P1][AD_RESET][ROM-Entry] slot $10呼出・復帰の実コア検証 | PARTIALLY_IMPLEMENTED | P1 | adpcm | #25 |  |  |  |  | After #295/contract grounding, implement slot $10 entry verification with full register/MP |
| 299 | [P1][AD_TRANS][Diagnostic] 固定Geargrafxで1正常系と1負例の実コア観測 | PARTIALLY_IMPLEMENTED | P1 | adpcm | #26 |  |  |  |  | Add remaining negative-boundary observations (transfer-count overflow, busy, no-media, exa |
| 300 | [P1][AD_TRANS][ROM-Primitive] 検証済み1モードの独立HuC6280処理 | PARTIALLY_IMPLEMENTED | P1 | adpcm | #26 |  |  |  |  | Prove or explicitly scope post-negative bus recovery with real-core evidence; then re-audi |
| 301 | [P1][AD_TRANS][ROM-Entry] slot $11呼出・復帰の実コア検証 | PARTIALLY_IMPLEMENTED | P1 | adpcm | #26 |  |  |  |  | After #300/contract grounding, implement slot $11 entry verification with full ABI/boundar |
| 303 | [P1][BM_FORMAT][Fixture] 隔離された合成バックアップRAMに対するFORMATの非実行安全モデル | PARTIALLY_IMPLEMENTED | P1 | buram | #34 |  |  |  |  | Audit merged PR #548 against full acceptance (review/CI/evidence ledger/scope) and either  |
| 304 | [P1][BM_FORMAT][Diagnostic] 固定Geargrafxの合成バックアップRAMでFORMAT安全境界を観測 | READY_TO_START | P1 | buram | #34 |  |  |  |  | Implement diagnostic on isolated synthetic/temp backup RAM with pinned Geargrafx, record h |
| 307 | [P1][BM_FREE][Diagnostic] 固定Geargrafxの合成RAMで読み取り専用空き容量観測 | READY_TO_START | P1 | buram | #35 |  |  |  |  | Build isolated synthetic RAM diagnostic for BM_FREE read-only observation with pinned Gear |
| 309 | [P1][OSS-Reuse][API-Decision] 優先CD API別に既存OSSコードの再利用可否と実装依存を決定表に分離 | PARTIALLY_IMPLEMENTED | P1 | reuse-license | #105 |  |  |  |  | Audit PR #520/#422 against acceptance (review/CI/evidence ledger) and close only if all cr |
| 311 | [P1][Measurement][Harness] API契約の実コア計測に必要な安全前提の点検（純正JSRはBLOCKED） | PARTIALLY_IMPLEMENTED | P1 | other |  |  |  |  |  | Verify PR #342 met review/CI/process acceptance; if complete, prepare close evidence packa |
| 324 | [Policy][Spec] ABI証拠の3軸分離とDEV専用実装台帳の導入可否（オーナー判断） | BLOCKED_OWNER_DECISION | P3 | other |  |  |  |  | Y | Prepare owner decision brief for remaining items (3-5) and any pending DEV_CALLABLE approv |
| 330 | [Testing] 実コアテストを通常 make test から分離し、Linux固定の明示的ターゲットに集約 | PARTIALLY_IMPLEMENTED | P3 | other |  |  |  |  |  | Re-scope/decide acceptance around cc65 prerequisite and required vs opt-in real-core gates |
| 337 | security: 未知の成果物公開経路を artifact guard が見逃す問題を封じる | TRACKING_PARENT | P3 | security-gate |  |  |  |  |  | Re-triage #337 scope against #511/#688 outcomes; split remaining artifact-guard gaps vs ru |
| 339 | [CI][Validation] #338 マージ後の nightly・CD_READ verdict・Pages 公開ガードを実ジョブで検 | PARTIALLY_IMPLEMENTED | P3 | policy | #338 |  |  |  |  | Consolidate latest-main run evidence against each checklist item; close only when all requ |
| 361 | [P0][Validation] #173 子: ST0/ST1/ST2・割込み入口・ブロック転送の副作用前遮断プローブ（V01〜V08） | BLOCKED_DEPENDENCY | P0 | other | #173 | #365,#366,#367 |  |  |  | Track child issue completion and synthesize V01-V08 evidence; keep gates/JSR prohibition i |
| 364 | OBSERVED 証拠に測定点の識別子を持たせ、observation_kind の自己宣言を検証可能にする | PARTIALLY_IMPLEMENTED | P3 | other |  |  |  |  |  | Design minimal evidence-side measurement identity schema and fail-closed adjudication path |
| 365 | [#173子][Research] ST0/ST1/ST2 の命令境界での副作用前遮断（opcode 検査）の実測 | PARTIALLY_IMPLEMENTED | P3 | other | #173 |  |  |  |  | Complete unknown/first-PC opcode boundary refusal, restart refusal, mutation/falsification |
| 429 | [#173子][Validation] ST0/ST1/ST2 の自由実行中の副作用前拒否（コア内フック）の実コア検証 | PARTIALLY_IMPLEMENTED | P3 | other | #173 |  |  |  |  | Run/record Linux/WSL real-core PASS with required positive/negative/mutation cases and ind |
| 440 | [CI] main の必須チェックが bios-dev と verify のみで、core-harness・bcdbin-core・guar | PARTIALLY_IMPLEMENTED | P3 | security-gate |  |  |  |  | Y | Get owner decision on required checks and apply/update ruleset+docs accordingly; keep guar |
| 473 | [Safety][#459/#367] TransferStart 以降のブロック転送で、スタック push/pop を守る本番用安全機構の | TRACKING_PARENT | P3 | safety-gate |  | #647,#648,#653,#654 |  |  | Y | Continue child issue verification plan (#716 onward) without promoting to production safet |
| 476 | [Phase ABI-3][Identity BLOCKED] 81スロット暫定静的台帳の正本ROM同一性・再生成確認 | BLOCKED_DEPENDENCY | P3 | other |  |  |  |  | Y | Obtain owner-confirmed canonical ROM identity; then regenerate/verify 81-slot triage under |
| 496 | [Phase ABI-3][Evidence] states_without_guaranteed_return の証跡ベースライン更新と  | BLOCKED_DEPENDENCY | P3 | other | #476 | #476 |  |  |  | In authorized local env, reproduce UNBASELINED (exit 3), regenerate 81-slot indicator from |
| 511 | [Safety][#337 子] artifact guard: run: 内の送信コマンド（curl・git push・gh gist・g | SUPERSEDED_CANDIDATE | P3 | security-gate | #337 |  |  |  | Y | Close or retitle/split #511 based on owner decision: track runner-trust hardening under #6 |
| 584 | Makefile clean cwd safety handoff from PR 580 | PARTIALLY_IMPLEMENTED | P3 | security-gate |  |  |  |  |  | Audit remaining acceptance criteria (dry-run, TOCTOU, owner-approval workflow, junction/ne |
| 595 | Baseline publication-boundary violations on main (9087ab0): individual | TRACKING_PARENT | P3 | other |  |  |  |  |  | Review each tracked violation, create/link child issues or remediation PRs, and update par |
| 626 | guard: python -c の open() を AST で読み取り専用判定し、危険語を拡張（#594 分割 Piece B） | BLOCKED_OWNER_DECISION | P3 | security-gate |  |  |  |  | Y | Keep closed-to-implementation as withdrawn; track any redesign under #684/#630 with owner- |
| 630 | guard: python -c の denylist を AST allowlist へ再設計（シェル語層・オプション層・AST層・グロブ | TRACKING_PARENT | P3 | security-gate |  |  |  |  |  | Reconcile parent checklist against child issue states (#649 open, any remaining layer gaps |
| 633 | [P1][Boot][Experimental] 実験BIOSイメージ（#606〜#609）の成果追跡と、DEV ROM・互換BIOSとの境 | TRACKING_PARENT | P1 | boot-init |  |  |  |  |  | Audit #606-#609 artifacts against acceptance checklist; produce boundary doc/test evidence |
| 634 | [P2][Docs][Status] 公開文書を DEV 14/81 に同期し、9/81 との矛盾を解消、実験BIOS・Frame Trac | CLOSE_CANDIDATE | P2 | other |  |  |  | Y |  | Run/confirm required checks and independent audit against #634 acceptance; close only afte |
| 635 | [P0][CD][Measurement] 商用CDで最初に失敗するAPIと実行境界を特定するローカル計測（opt-in、非公開入力、サニタ | BLOCKED_PERMISSION | P0 | emulator |  |  |  |  | Y | PREP_ONLY: prepare sanitized measurement plan/probe/output schema and fail-closed media-ha |
| 636 | [Safety][Guard] Piece D：同一コマンド内の symlink 付け替え・ディレクトリ移動・.. による rm 判定の迂回 | CLOSE_CANDIDATE | P2 | security-gate |  |  |  | Y |  | Run independent audit against #636 acceptance (real-fs temp tests, mutation, Linux PASS, n |
| 637 | [Safety][Guard] Issue Y：パイプ・heredoc など標準入力経由の Python コードの判定 | CLOSE_CANDIDATE | P2 | security-gate |  |  |  | Y |  | Independently audit #637 acceptance (behavior table, policy, mutation, no weakened expecta |
| 638 | [Frame-Tracer][Tracking] Frame Tracer の追跡親（#619 Close 後の後継。#631 ほか未完了課 | TRACKING_PARENT | P2 | emulator |  |  |  |  |  | Review child issue states (#631 etc.), update checklist with evidence, split/track remaini |
| 639 | [X3a][Guard] command-position / external launcher classification（#630  | CLOSE_CANDIDATE | P1 | security-gate | #630 |  |  | Y |  | Independently audit X3a acceptance and close only after owner approval. |
| 640 | [X3b][Guard] program-naming options（#630 子） | CLOSE_CANDIDATE | P1 | security-gate | #630 |  |  | Y |  | Audit X3b acceptance and confirm blocker issues #664/#665 disposition; close only after ow |
| 641 | [X3c][Guard] wrapper / shell parser（#630 子） | CLOSE_CANDIDATE | P1 | security-gate | #630 |  |  | Y |  | Independently audit X3c acceptance and close only after owner approval. |
| 642 | [X3d][Guard] interpreters and tools（#630 子） | CLOSE_CANDIDATE | P1 | security-gate | #630 |  |  | Y |  | Independently audit X3d acceptance and close only after owner approval. |
| 649 | [X3e][Guard] PowerShell の未対応構文（X3a 範囲外の残存リスク）（#630 子） | NEEDS_RESEARCH | P1 | security-gate | #630 |  |  |  | Y | Research each listed form on current main with decision-level tests, then propose owner de |
| 653 | [Safety][S7][#473] 命令内部で新規発生する IRQ の観測（TAM 実行中・ブロック転送の各ステップ、Timer 起点、I | CLOSE_CANDIDATE | P1 | validation | #473 |  |  | Y |  | Independently audit S7 acceptance checklist and regression evidence; close only after owne |
| 654 | [Safety][S8][#473] m_mpr_buffer と TMA #$00 の観測（TAM の正常完了・拒否、単一・複数 MPR、 | CLOSE_CANDIDATE | P1 | validation | #473 |  |  | Y |  | Independently audit S8 acceptance checklist and regression evidence; close only after owne |
| 655 | [Safety][HW][#473] 実機での TAM・ブロック転送・IRQ 境界の観測計画（機材の利用可能性は UNKNOWN） | BLOCKED_ENVIRONMENT | P2 | validation | #473 |  |  |  |  | Record hardware availability (or unavailability) and prepare diagnostic ROM/record templat |
| 664 | [Guard][Issue A] 外部ランチャー・外部コマンドへの引き継ぎ・PATH 経由の暗黙起動（#640 X3b の範囲外） | CLOSE_CANDIDATE | P3 | security-gate | #630 | #640 |  | Y |  | Independently audit Issue A acceptance and close only after owner approval. |
| 665 | [Guard][Issue B] 別セグメント PATH 変更・環境変数の実行時構築・判定時と実行時の環境不一致（#640 X3b の範囲外 | CLOSE_CANDIDATE | P3 | security-gate | #630 | #640 |  | Y |  | Independently audit Issue B acceptance and close only after owner approval. |
| 684 | guard: python -c の読み取り専用 open() 許可を AST allowlist で再設計する（#626 後続） | CLOSE_CANDIDATE | P3 | security-gate | #630 | #626 |  | Y | Y | Owner/independent audit should confirm deny-pin satisfies #684 acceptance despite redesign |
| 688 | security: harden GitHub Actions runner trust, secrets, permissions and | PARTIALLY_IMPLEMENTED | P3 | other | #337 |  |  |  |  | Split remaining acceptance items into tracked sub-tasks/PRs (provenance docs, settings dec |
| 698 | [P1][CI][Guard] api-unimplemented-integration の CI 接続（信頼された許可リスト変更と変異検 | CLOSE_CANDIDATE | P1 | security-gate |  |  |  | Y | Y | Independently verify main CI job success, mutation checks, and owner-approved trusted allo |
| 708 | [P2][EX_GETFNT][Implementation] 12x12/16x16フォント変換・ROM格納とslot $20の段階的実装 | BLOCKED_OWNER_DECISION | P2 | ex | #42 | #42,#707 |  |  | Y | Obtain owner decision on adoptable font assets/licensing after #707; confirm ABI minimum e |
| 716 | [Safety][#473][P01] A+D+T 本番配線位置と停止意味論の設計 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 717 | [Safety][#473][P02] 副作用なし peek と転送オペランド取得の可否・失敗時遮断 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 720 | [Safety][#473][P05] D/T 停止・計算・自己上書きの mutation RED 証明 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 721 | [Safety][#473][P06] 停止後の全状態・TransferEnd 順序・no-resume 契約 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 722 | [Safety][#473][P07] TII/TIN/TDD/TIA/TAI 全5命令と境界長の回帰表 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 723 | [Safety][#473][P08] cold/warm observer と IRQ/JSR 区別の安全記録 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 724 | [Safety][#473][P09] debug/release 経路差と検証専用パッチ非混入 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 725 | [Safety][#473][P10] release gate fail-closed 維持と未検証昇格防止 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 726 | [Safety][#473][P11] #367 証拠受取と転送安全主張の範囲照合 | CLOSE_CANDIDATE | P3 | validation | #473 | #473 |  | Y | Y | Run independent audit of deliverable against acceptance criteria; if satisfied, close with |
| 727 | [Safety][#473][P12] #173 統合前提：ST 迂回遮断と generic 副作用前フック | BLOCKED_DEPENDENCY | P3 | validation | #473 | #173,#367,#473,#712… |  |  |  | Resolve/advance #173 ST/generic pre-side-effect blocking evidence; when unblocked, produce |
| 735 | [P0][Boot][DEV] CD_BASE minimal exploration (host + diagnostic only, N | PARTIALLY_IMPLEMENTED | P1 | other |  | #120,#173,#186,#228… |  |  | Y | Perform independent audit against acceptance checklist (ABI table, host tests, synthetic h |
| 802 | [G5 P0][Commercial IPL] PUBLIC loader + $02/$03/$33 実測・最初の起動ブロッカー特定（#8 | BLOCKED_PERMISSION | P1 | other | #635 | #635,#800,#801 |  |  | Y | Do not access ./rom or commercial media. Prepare/maintain sanitized synthetic prechecks an |
| 825 | [ABI][CD_SUBRQ/SUBRD] Establish publicly grounded request-kind semanti | NEEDS_RESEARCH | P3 | other | #272 | #272 |  |  |  | Collect/publicly cite primary sources for slot13 request-kind semantics; if unresolved, re |
| 833 | [Follow-up][G5] Harden ExpD synthetic NEXT probe SP and ROM assertions | BLOCKED_DEPENDENCY | P3 | other | #802 | #802,#832 |  |  |  | Implement a focused test-only PR addressing #833 checklist; keep synthetic ExpC/ExpD behav |
| 835 | [Follow-up][G5] Harden $35 scaffold tests – 32-variant evidence, probe | PARTIALLY_IMPLEMENTED | P3 | other | #802 | #802,#834 |  |  |  | Decide whether to implement deferred item 3 window helper generalization; if accepted/defe |
| 836 | [Guard][#637 follow-up] brace-group stdin scope: residual fail-open an | NEEDS_RESEARCH | P3 | security-gate |  | #637 |  |  |  | Reproduce items 2/4 with harmless decision-only fixtures on current main; implement narrow |
| 844 | [G5 P1] CR shadow / PUBLIC loader BUF overlap + marker validity (follo | PR_IN_PROGRESS | P1 | other |  | #842 | #1075,#1078 |  |  | Review open PRs #1075/#1078 CI/review status; keep draft until acceptance criteria and ind |
| 849 | [CI][P2] Evaluate prebuilt pinned toolchain images (GHCR) for faster a | NEEDS_RESEARCH | P2 | ci |  |  |  |  |  | Produce the required investigation report (comparison, measurements, safety/provenance, re |
| 850 | [CI][P2] テスト段階化による開発効率改善の調査・設計 (L0-L4) | CLOSE_CANDIDATE | P2 | ci |  |  |  | Y | Y | Audit PR #851 deliverable against #850 acceptance criteria; close with owner approval if s |
| 853 | [CI][P2] テスト段階化 Phase 1/3: #848統合後のCI台帳・計測ベースライン整合 | CLOSE_CANDIDATE | P2 | ci |  | #848,#850 |  | Y | Y | Audit docs/test-staging-survey-850.md changes against #853 acceptance checklist; close wit |
| 855 | [CI][P2] Phase 3: test-staging perf baseline ( comparison reference ) | CLOSE_CANDIDATE | P2 | ci |  | #850 |  | Y | Y | Audit baseline doc/tooling against #855 acceptance checklist and owner-judgment items; clo |
| 865 | レビュー指摘の一般化による横断的回帰テスト・再発防止基盤の整備 | TRACKING_PARENT | P3 | other |  |  |  |  |  | Review child issue states and close/completed evidence; keep parent open until root-cause  |
| 866 | Follow-up polish for #38 $1C blocker harness (PR #863 review notes) | PARTIALLY_IMPLEMENTED | P3 | other | #38 |  |  |  |  | Owner/auditor decide whether optional item 5 blocks close; if waived, close after independ |
| 867 | test(#865/D-1): forbidden-area non-contact regression (enumerator excl | CLOSE_CANDIDATE | P3 | other | #865 |  |  | Y |  | Run independent audit against K-1 taxonomy criteria and close only with owner approval. |
| 869 | test(#865/D-3): selector L3 fail-closed completeness (single full sequ | CLOSE_CANDIDATE | P3 | other | #865 |  |  | Y |  | Independent audit against K-3 criteria; close with owner approval. |
| 870 | test(#865/D-4): evidence identity regression (content-aware fingerprin | CLOSE_CANDIDATE | P3 | other | #865 |  |  | Y |  | Independent audit against K-4 criteria; close with owner approval. |
| 871 | test(#865/D-5): CLI canonical-loader connection regression (provisiona | CLOSE_CANDIDATE | P3 | other | #865 |  |  | Y |  | Independent audit against K-5 criteria; close with owner approval. |
| 873 | test(#865/D-7): measurement-doc evidence-field lint (SHA/run/attempt p | READY_TO_START | P4 | other | #865 |  |  |  |  | Confirm K-7 taxonomy criteria and implement small host lint test if still desired; keep sc |
| 884 | [FOLLOW_UP][#852] Selector の特殊 repo パス対応・追加境界回帰を独立管理 | READY_TO_START | P3 | ci |  |  |  |  |  | Evaluate whether special-path support is needed beyond #857 refusal; if not, document refu |
| 885 | [CI][DEV] Investigate intermittent MA_MUL16S T5_mpr_change rejection c | CLOSE_CANDIDATE | P3 | ci |  |  |  | Y |  | Independent audit of investigation quality; owner decides whether to close as investigated |
| 892 | FOLLOW_UP (#888/#872): selector docstring accuracy + fixed /tmp test p | CLOSE_CANDIDATE | P3 | ci |  |  |  | Y |  | Independent audit confirms doc precision and temp-path hygiene; close with owner approval. |
| 894 | [FOLLOW_UP][G5] 商用観測の公開証拠契約とサニタイザ拒否境界の明確化（#893） | PARTIALLY_IMPLEMENTED | P3 | other | #635 |  |  |  |  | Add synthetic fixture tests covering positive/negative sanitizer cases and no-write-on-ref |
| 895 | [CI][P1] CI最適化統合ロードマップ：段階化・PRラベル制御・全回帰の高速化 | TRACKING_PARENT | P1 | ci |  |  |  |  |  | Use as tracker; split remaining independent implementation/investigation into child issues |
| 908 | [FOLLOW_UP][#905] probe follow-ups: max_steps strict parsing, end-to-e | READY_TO_START | P3 | other |  |  |  |  |  | Implement items independently (can split): strict max_steps parsing + tests; extend real-b |
| 909 | [CI][P1] 通常PRでの advisory L3 重複実行を削減する（#900 follow-up） | PARTIALLY_IMPLEMENTED | P1 | ci | #895 |  |  |  |  | Audit remaining AC items against current workflow/tests/docs; produce/attach missing equiv |
| 913 | [Wave5 FOLLOW_UP] Fused RUN-schedule + TABLE probe (same-run INPUT/TAB | CLOSE_CANDIDATE | P3 | emulator |  |  |  | Y |  | Independent audit for scope/safety/acceptance; close with owner approval if satisfied. |
| 915 | [Wave7 Track G][P1] MCP screenshot-gate survey: get_screenshot + contr | PARTIALLY_IMPLEMENTED | P2 | emulator | #6 |  |  |  |  | Complete #932 live frontend evidence when environment available; resolve/triage #978/#979/ |
| 919 | [Wave8 Track E][P0] Frame-aware fused probe: finite frame-indexed RUN  | PARTIALLY_IMPLEMENTED | P1 | emulator |  |  |  |  |  | Finalize acceptance checklist against current merged probe behavior; run/record independen |
| 926 | [diet] OVERRIDES $E800 pressure: measured 2B headroom, staged shrink f | PARTIALLY_IMPLEMENTED | P0 | build-rom |  |  |  |  |  | Recompute current OVERRIDES/headroom on latest main; confirm remaining blockers for $2C fi |
| 932 | [#915 follow-up] MCP screenshot-gate: live frontend evidence + K-revie | BLOCKED_ENVIRONMENT | P3 | emulator | #915 |  |  |  |  | When env has libGL/dev deps, produce live pinned-frontend evidence on synthetic fixtures;  |
| 961 | [Docs][FOLLOW_UP] Wave1 A12: docs/Pages品質の非必須(advisory)改善候補 | BACKLOG | P4 | other |  |  |  |  |  | Split into small independent PRs only if prioritized; keep advisory and required-CI-neutra |
| 977 | [FOLLOW_UP][Parallel-Ops] Mechanical cross-session exclusion + registr | BACKLOG | P3 | other | #975 |  |  |  | Y | Draft owner-reviewed design for atomic claim/lock, audit cadence, enforcement points; do n |
| 978 | [#924][P1] 同一 PREFIX の並行 fetch/build における marker とインストール整合性の検証 | NEEDS_RESEARCH | P1 | other |  |  |  |  |  | Run isolated deterministic concurrency reproduction for same PREFIX build/build and reuse/ |
| 979 | [#924 follow-up][MEDIUM] MCP screenshot-gate: clarify cleanup timeout  | READY_TO_START | P3 | emulator | #915 |  |  |  |  | Add isolated regression reproducing timed_out+gone; decide contract (PASS with warning vs  |
| 980 | [#924 follow-up][MEDIUM] MCP screenshot-gate: prevent zero-screenshot  | READY_TO_START | P3 | emulator | #915 |  |  |  |  | Write isolated failing tests for schedule=[] and cycles=(); enforce fail-closed nonzero sc |
| 1008 | [FOLLOW_UP][Wave3] Classify 7 test-local-model pins as non-BIOS regres | READY_TO_START | P3 | other |  |  |  |  |  | Pick one checkbox at a time: add explicit HOST_MODEL/internal scope or wire through produc |
| 1016 | [R5 Wave1] Genuine $4A limited observation gate (slot 74 only, tempora | PARTIALLY_IMPLEMENTED | P3 | security-gate |  |  |  |  |  | Verify remaining #1016 acceptance items (gate separation, independent review record, no sp |
| 1018 | [FOLLOW_UP][Wave3] Allow canonical DEV progress in merged host ledger  | PARTIALLY_IMPLEMENTED | P3 | security-gate |  |  |  |  |  | Audit PR #1032 diff against each #1018 checkbox and run named host tests; if all acceptanc |
| 1019 | [R5 FOLLOW_UP] G5 follow-ups: media_identity CUE[1] D-gate + $25/$1C o | PARTIALLY_IMPLEMENTED | P3 | other |  |  |  |  |  | Split/track remaining #1019 sub-items: resolve MPR0 doc follow-up; keep $25/$1C observatio |
| 1020 | [P0][multibank] 256KiB ROM容量活用マルチバンク移行 (親Issue) | TRACKING_PARENT | P0 | multibank |  |  |  |  |  | Keep as tracking parent; reconcile child issue states and update wave status; do not close |
| 1021 | [P0][multibank-PoC] Bank1単独移行PoC: slot $3F MA_MUL8U (実験プロファイル) | PARTIALLY_IMPLEMENTED | P0 | multibank |  |  |  |  |  | Reconcile #1021 acceptance checklist against merged PoC + #1024/#1025 evidence; close with |
| 1024 | [FOLLOW_UP][#1021] PoC実コア実行証明: Bank1 dispatcher runtime + fault-inject | PARTIALLY_IMPLEMENTED | P3 | multibank |  |  |  |  |  | Confirm whether remaining T=1/IRQ residuals are accepted out-of-scope for #1024; if yes, d |
| 1025 | [FOLLOW_UP][#1021] provenance追跡: bank1/dispatcher inputs (F-3) | PARTIALLY_IMPLEMENTED | P3 | multibank |  |  |  |  |  | Decide whether T1/T2/T3 remain in #1025 scope or split; implement fail-closed fixes with R |
| 1033 | [CI高速化 Wave 2][P0] Staging execute並列化（逐次互換・DAG波スケジューリング） | PARTIALLY_IMPLEMENTED | P1 | ci |  |  |  |  |  | Audit PR #1041 against #1033 acceptance checklist; update issue with measured evidence and |
| 1034 | [CI高速化 Wave 3][P1] Required CI再分割（実測時間基準のシャード均等化） | PARTIALLY_IMPLEMENTED | P1 | ci |  |  |  |  |  | Continue with PR B/C per design proposal; keep aggregate/Required-check invariants; requir |
| 1036 | [CI高速化 Wave 5a][P2] ツールチェーン並列ビルド（JOBS lever・cold setup削減） | NEEDS_RESEARCH | P2 | ci |  |  |  |  |  | Collect runner-representative setup measurements before changing JOBS defaults; keep cc65  |
| 1037 | [CI高速化 Wave 5b][P2] CI YAML重複整備（composite化・scope一元化） | BLOCKED_OWNER_DECISION | P3 | ci |  |  |  |  | Y | Owner decision: accept YAML duplication as guard-visibility cost, or approve guarded desig |
| 1039 | [CI高速化][FOLLOW_UP][#1033] Wave 8レビュー残件 F3/F7/F8（minor） | READY_TO_START | P3 | ci |  |  |  |  |  | Implement remaining minor items in small PR(s) with deterministic tests; keep fail-closed  |
| 1055 | [blackbox][Wave1] 全81候補APIのブラックボックステスト契約台帳 | PARTIALLY_IMPLEMENTED | P3 | blackbox |  |  | #1064 |  |  | Review PR #1064 for correctness/safety/scope; resolve BLOCKED merge state; do not merge wi |
| 1056 | [blackbox][Wave2+8] 共通ブラックボックスランナーPoC（代表API・合成のみ） | PARTIALLY_IMPLEMENTED | P3 | blackbox |  |  |  |  |  | Verify PR #1058 against #1056 acceptance checklist; address #1061 diagnostic gap; keep syn |
| 1059 | [blackbox][FOLLOW_UP][#1055] Case result state model (PASS/FAIL/NOT_RU | PR_IN_PROGRESS | P3 | blackbox |  |  | #1074 |  |  | Clarify whether PR #1074 covers #1059 scope or only #1067; if separate, create/track a ded |
| 1061 | [blackbox][FOLLOW_UP][#1056] R3-1-DIAG-001: judge() reports trunc/drop | READY_TO_START | P3 | blackbox |  |  |  |  |  | Implement diagnostic reporting in judge() with host tests for len(calls)==0 truncated/drop |
| 1065 | [blackbox][Parent] 純正PC Engine CD-ROM² BIOS 全81 APIブラックボックステスト完全実装・検証 | TRACKING_PARENT | P3 | blackbox |  |  | #1071,#1072,#1073 |  |  | Maintain as tracking parent; advance child issues in wave order with safety gates; do not  |
| 1066 | [blackbox][Wave1] 81-slot public spec/caller-source research consolida | PR_IN_PROGRESS | P3 | blackbox | #1065 |  | #1071,#1076 |  |  | Review/merge #1071/#1076 after evidence-quality check; complete ADPCM 10-13 and external-s |
| 1067 | [blackbox][Wave2/8] Reference-BIOS blackbox evidence schema & lifecycl | PR_IN_PROGRESS | P3 | blackbox | #1065 |  | #1074 |  |  | Review PR #1074 for safety invariants and schema completeness; split implementation/tests  |
| 1068 | [blackbox][Wave2] Pure-BIOS external observation runner (Geargrafx, sy | PR_IN_PROGRESS | P3 | blackbox | #1065 |  | #1072 |  |  | Review #1072 design; implement Track A only after schema (#1067) and fixture/gate constrai |
| 1069 | [blackbox][Wave3] Per-slot reference-JSR gate evidence/procedure desig | PR_IN_PROGRESS | P3 | blackbox | #1065 |  | #1073 |  |  | Review #1073 as design draft only; keep fail-closed gate invariants; require owner approva |
| 1070 | [blackbox][Wave5] Deterministic synthetic fixtures for pure-BIOS black | READY_TO_START | P3 | blackbox | #1065 |  |  |  |  | Define minimal fixture manifest/schema and start with small deterministic CD/BRAM/memory f |
