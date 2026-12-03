# Open Issue全件棚卸し・開発ロードマップ再整理（2026-12-03）

> **INVENTORY_PARTIAL（監査未完了のドラフト）** — 本文書はSupervisorによる一次棚卸しドラフト。独立監査・最終差分確認・Owner承認前のため、クローズ/マージ/ラベル変更の根拠として使用しない。

## 1. Supervisor総合判定

- **判定: INVENTORY_PARTIAL**
- 理由: 全276件の一次分類と主要証拠収集は完了したが、独立監査（Wave 8）と最終差分再確認（Wave 9）をこのドラフト生成時点では未完了。CLOSE_CANDIDATE等の昇格判定には独立監査が必要。

## 2. 実行環境・スナップショット

| 項目 | 値 |
| --- | --- |
| 実行ホスト | Frey (Linux) |
| Workspace | /home/loach/orca/workspaces/oss-pce-cd-bios/numbfish |
| Branch | mao2009/open-issue-audit-roadmap |
| 開始origin/main SHA | 195175ff0e71802bfbb38dce98951efc64bf3356 |
| 開始時刻(UTC) | 2026-12-03T08:19:00Z |
| Open Issue総数(開始時, PR除外) | 276 |
| Open PR総数(開始時) | 6 (snapshot); 8 at final drift (+#1075,+#1076) |
| CPU | 8 |
| Load avg (取得時) | 1.02 0.35 0.21 |
| MemAvailable (取得時) | ~4.4 GiB |
| Swap used (取得時) | ~1.6 GiB / 2.0 GiB |
| gh | 2.45.0 |
| git | 2.43.0 |
| 最大同時Subagent数(上限) | 24 (本ドラフトではSupervisor主導+機械分類; 独立監査は別途実施) |
| 安全規則 | main直commitなし/Issueクローズなし/PRマージなし/./rom未アクセス/既存worktree無変更 |
| Drift check (2026-12-03T08:29Z/08:53Z) | Open issues 276 (no add/remove), Open PRs +2 => #1075 (Refs #844), #1076 (Refs #1065,#1066, CLEAN) |

## 3. Issue集計

| 主状態 | 件数 |
| --- | --- |
| TRACKING_PARENT | 112 |
| BLOCKED_DEPENDENCY | 59 |
| READY_TO_START | 47 |
| NEEDS_RESEARCH | 40 |
| PR_IN_PROGRESS | 8 |
| PARTIALLY_IMPLEMENTED | 5 |
| BLOCKED_OWNER_DECISION | 2 |
| BLOCKED_ABI | 1 |
| BLOCKED_ENVIRONMENT | 1 |
| BLOCKED_PERMISSION | 1 |
| **合計** | 276 |

確認: 主状態合計 = 276, Open Issue総数 = 276, 一致=True

## 4. 機能領域別進捗

| 領域 | 件数 | close候補 | WIP/PR | 着手可 | BLOCKED |
| --- | --- | --- | --- | --- | --- |
| cd-rom | 69 | 0 | 0 | 8 | 42 |
| other | 51 | 0 | 3 | 15 | 11 |
| ex | 35 | 0 | 1 | 0 | 1 |
| validation | 18 | 0 | 0 | 4 | 2 |
| security-gate | 18 | 0 | 0 | 11 | 3 |
| adpcm | 15 | 0 | 0 | 1 | 4 |
| math | 11 | 0 | 0 | 0 | 0 |
| blackbox | 10 | 0 | 7 | 1 | 0 |
| buram | 9 | 0 | 0 | 2 | 1 |
| psg-sub | 9 | 0 | 0 | 0 | 0 |
| ci | 9 | 0 | 1 | 1 | 0 |
| emulator | 5 | 0 | 0 | 1 | 0 |
| ext | 4 | 0 | 0 | 0 | 0 |
| build-rom | 2 | 0 | 1 | 0 | 0 |
| boot-init | 2 | 0 | 0 | 0 | 0 |
| policy | 2 | 0 | 0 | 1 | 0 |
| reuse-license | 2 | 0 | 0 | 1 | 0 |
| safety-gate | 2 | 0 | 0 | 1 | 0 |
| multibank | 2 | 0 | 0 | 0 | 0 |
| research | 1 | 0 | 0 | 0 | 0 |

## 5. Open PR一覧

| PR | HEAD | 関連Issue | Checks | Review | Merge | Branch | Updated |
| --- | --- | --- | --- | --- | --- | --- | --- |
| #1011 | cf4c0cc2b56d | #62 | SUCCESS:32 SKIPPED:8 | - | CONFLICTING/DIRTY | agent/62-dmamod-dev | 2026-12-03T07:52 |
| #1064 | 7bf2ab928951 | #1055 | SUCCESS:27 SKIPPED:13 FAILURE:4 | - | MERGEABLE/BLOCKED | agent/bb-wave0-inventory | 2026-12-03T07:17 |
| #1071 | 4cb7812b1a3d | #1065,#1066 | SUCCESS:29 SKIPPED:13 QUEUED:2 | - | MERGEABLE/BLOCKED | agent/bb-wave1-research | 2026-12-03T08:06 |
| #1072 | 639947be077d | #1065,#1068 | SUCCESS:17 QUEUED:5 IN_PROGRESS:4 SKIPPED:8 | - | MERGEABLE/BLOCKED | agent/bb-1068-tracka-runner | 2026-12-03T08:14 |
| #1073 | 01a3466d6abd | #1065,#1069 | SUCCESS:17 IN_PROGRESS:9 SKIPPED:8 | - | MERGEABLE/BLOCKED | agent/bb-1069-execution-path | 2026-12-03T08:14 |
| #1074 | 782eac8efca7 | #1059,#1065,#1067 | SUCCESS:16 QUEUED:3 IN_PROGRESS:7 SKIPPED:8 | - | MERGEABLE/BLOCKED | agent/bb-1067-evidence-schema | 2026-12-03T08:14 |
| #1075 | b9c805e2eb55 | #844 | SUCCESS:17 IN_PROGRESS:14 FAILURE:1 | - | MERGEABLE/BLOCKED | agent/844-c2-continuity-20261203 | 2026-12-03T08:36 |
| #1076 | c35fcaa019c8 | #1065,#1066 | SUCCESS:31 SKIPPED:13 | - | MERGEABLE/CLEAN | agent/bb-1066-contradiction-matrix | 2026-12-03T08:47 |

注: mergeable/mergeStateStatusは取得時点のGitHub応答。Required CIはbranch protectionで強制されていない(404)が、ワークフロー上のguard/required check名は存在する。最終判定前に再取得が必要。

## 6. クローズ候補一覧（独立監査前）

現時点で機械的に確定できるCLOSE_CANDIDATEは0件。以下は要精査。

### 要精査（merged PRあり/状態要確認）

| Issue | Status | Merged PR refs | Open PRs | Next |
| --- | --- | --- | --- | --- |
| #38 | TRACKING_PARENT | #1030 |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow |
| #39 | TRACKING_PARENT | #1031 |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow |
| #47 | TRACKING_PARENT | #1030 |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow |
| #66 | TRACKING_PARENT | #1014 |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY.  |
| #67 | TRACKING_PARENT | #1015 |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY.  |
| #69 | TRACKING_PARENT | #1013 |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY.  |
| #81 | NEEDS_RESEARCH | #1028 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| #84 | TRACKING_PARENT | #1027 |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow |
| #90 | TRACKING_PARENT | #1029 |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow |
| #634 | READY_TO_START | #1022 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR imple |
| #926 | PARTIALLY_IMPLEMENTED | #1046,#1043 |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against |
| #1016 | NEEDS_RESEARCH | #1027 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| #1018 | NEEDS_RESEARCH | #1032 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| #1019 | NEEDS_RESEARCH | #1030,#1026 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| #1020 | TRACKING_PARENT | #1053,#1050,#1046,#1043,#1042 |  | Review child issue states and update parent summary; do not close without child/ |
| #1021 | NEEDS_RESEARCH | #1023 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| #1024 | PARTIALLY_IMPLEMENTED | #1044 |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against |
| #1025 | PARTIALLY_IMPLEMENTED | #1048,#1045 |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against |
| #1034 | PARTIALLY_IMPLEMENTED | #1060 |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against |
| #1056 | PARTIALLY_IMPLEMENTED | #1058 |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against |

## 7. 重複・置換・廃止候補

機械検出では確定的なDUPLICATE/SUPERSEDED/OBSOLETEは0件（誤検出2件を除外済み）。ただし以下は監査で確認が必要:

- #909 / #1037: タイトルに「重複」語を含むが、Issue自体は重複IssueではなくCI改善Issue。誤検出除外。
- #1055/#1056: マージ済みPRあり。受入条件チェックボックス未更新のためclose候補に昇格させず、要精査。
- #1034: PR #1060 mergedだが完了条件未充足の可能性。PARTIALLY_IMPLEMENTED候補。
- 親子関係の整理が必要なblackbox cluster (#1065-1070, #1055,#1056,#1059,#1061)。

## 8. 依存関係・クリティカルパス（要約）

- **CD_BOOT/READ/EXEC chain**: #291,#149,#243,#145 等はABI/前提未達でBLOCKED_DEPENDENCY。#188,#189,#190,#148等が前提。
- **Safety gate chain (#473 P01-P12)**: #716-727はtracking。#173/#367/#459のBLOCKED維持が前提。解除はOwner決裁必要。
- **G5 commercial observation**: #635/#802/#844/#894/#1019等。Owner許可・./rom不使用原則・サニタイズ境界が制約。
- **Blackbox pure-BIOS program (#1065)**: #1066-1070が子。#1067 evidence schemaと#1069 gate designがJSR実行系の前提。Ownerがsyscard3.pceローカルread-only観測を許可済み（チャット記録）だが、gate blanket allow/ABI VERIFIED昇格は未許可。
- **Multibank (#1020)**: #1021 PoC実験、#1024 runtime proof、#1025 provenance follow-up。通常DEV不変・安全条件維持。
- **CI optimization (#895 umbrella)**: #1033,#1034,#1036,#1037,#1039など。Required CI不変・証拠真正性維持が制約。

## 9. BIOS API全81件の進捗（origin/main基準）

| 軸 | 値 | 根拠 |
| --- | --- | --- |
| DEV実装あり(NOT_READY含む) | 22 | spec/dev_implementations.json |
| STUB(NOT_READY, no impl) | 59 | spec/dev_implementations.json |
| owner-approved DEV_CALLABLE | 0 | spec/dev_implementations.json release_eligible=false; all NOT_READY |
| reference ABI VERIFIED | 0/81 | project gate/policy; no VERIFIED evidence |
| reference JSR permitted | 0/81 | spec/reference_jsr_gate.json / tools/reference_jsr_gate.py fail-closed |
| release_eligible | false | spec/dev_implementations.json |

実装あり22件: $1E EX_GETVER, $21 EX_JOYSNS, $22 EX_JOYREP, $23 EX_SCRSIZ, $2D EX_IRQOFF, $2E EX_BGON, $38 EX_SETRCR, $39 EX_SETRED, $3A EX_SETWRT, $3B EX_SETDMA, $3C EX_BINBCD, $3D EX_BCDBIN, $3E EX_RND, $3F MA_MUL8U, $40 MA_MUL8S, $41 MA_MUL16U, $42 MA_DIV16S, $43 MA_DIV16U, $44 MA_SQRT, $45 MA_SIN, $46 MA_COS, $4F MA_MUL16S

注: DEV実装あり≠DEV_CALLABLE≠ABI VERIFIED≠JSR ALLOW。合成テスト・hostテストのPASSは真正BIOS互換/リリース可能性を意味しない。

## 10. 主要阻害要因（依存解放効果順・暫定）

| ID | 優先 | 阻害 | 関連Issue | 影響 | 解消条件 |
| --- | --- | --- | --- | --- | --- |
| B1 | P0 | Genuine ABI/JSR gate closed (0/81 VERIFIED, 0/81 JSR ALLOW) | #173,#367,#459,#473,#476,#1069 | 全APIのgenuine検証・リリースに影響 | Owner決裁+安全証拠+独立レビュー |
| B2 | P0 | ROM capacity / multibank migration | #926,#1020,#1021,#1024,#1025,#1011 | 新規DEV実装・大きいAPIの配置 | multibank PoC/runtime証明と安全な移行基盤 |
| B3 | P1 | CI wall time / staging execute / shard skew | #895,#1033,#1034,#1036,#1037,#1039 | 全PRの統合速度 | 実測ベースの段階化・並列化・証拠不変 |
| B4 | P1 | Blackbox pure-BIOS evidence schema & gate procedure | #1065,#1067,#1069 | 純正BIOSブラックボックス検証 | 安全不変のschema+gate設計 |
| B5 | P1 | Commercial observation permission/sanitization boundary | #635,#802,#844,#894,#1019 | G5/商用媒体観測 | Owner許可・サニタイズ契約・./rom不アクセス |
| B6 | P2 | API contract unknowns (78/81 UNKNOWN) | #3,#40 and per-API issues | 実装優先順位・テスト期待値 | 公開根拠調査・UNKNOWN維持 |

## 11. 即時着手可能なIssue（暫定）

| Issue | P | Domain | Title | Next action |
| --- | --- | --- | --- | --- |
| #240 | P0 | cd-rom | [P0][CD_EXEC][Fixture] 合成ロードペイロードと安全な非実行参照ケース | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #309 | P0 | reuse-license | [P1][OSS-Reuse][API-Decision] 優先CD API別に既存OSSコードの再利用可否と実装依存を | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #635 | P0 | emulator | [P0][CD][Measurement] 商用CDで最初に失敗するAPIと実行境界を特定するローカル計測（opt-in | Prep allowed without ./rom: define sanitized measurement plan/probes.  |
| #124 | P1 | validation | [P1][Validation] 互換性・CD_READ 実行証跡の真正性（署名・CI attestation）を実装す | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #140 | P1 | cd-rom | [P1][CD_PLAY][Model] CD-DA状態遷移のホストモデルと未解決事項台帳 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #150 | P1 | cd-rom | [P1][CD_PLAY][Research] CD_PLAYの引数・終了・レジスタ副作用ABI台帳 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #172 | P1 | validation | [P1][Validation][Reference BIOS] 90機能・270シナリオの参照計画と安全な非実行ゲート | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #225 | P1 | other | [P1][Spec][Evidence] OBSERVED証拠とcontract fieldの意味的対応を検証 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #230 | P1 | cd-rom | [P1][CD_STAT][Fixture] $09 純正参照の非実行シナリオとBLOCKEDゲート | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #265 | P1 | cd-rom | [P1][CD_CONTNTS][Fixture] 合成媒体・非実行参照と境界負例 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #271 | P1 | cd-rom | [P1][CD_SUBRQ_SUBRD][Contract] caller ABI・戻り値の出典別裁定 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #272 | P1 | cd-rom | [P1][CD_SUBRQ_SUBRD][Fixture] 非実行参照と合成境界ケース | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #283 | P1 | cd-rom | [P1][CD_FADE][Fixture] 非実行参照と合成境界ケース | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #299 | P1 | adpcm | [P1][AD_TRANS][Diagnostic] 固定Geargrafxで1正常系と1負例の実コア観測 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #303 | P1 | buram | [P1][BM_FORMAT][Fixture] 隔離された合成バックアップRAMに対するFORMATの非実行安全モデル | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #304 | P1 | buram | [P1][BM_FORMAT][Diagnostic] 固定Geargrafxの合成バックアップRAMでFORMAT安全 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #639 | P1 | security-gate | [X3a][Guard] command-position / external launcher classifica | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #641 | P1 | security-gate | [X3c][Guard] wrapper / shell parser（#630 子） | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #642 | P1 | security-gate | [X3d][Guard] interpreters and tools（#630 子） | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #649 | P1 | security-gate | [X3e][Guard] PowerShell の未対応構文（X3a 範囲外の残存リスク）（#630 子） | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #653 | P1 | validation | [Safety][S7][#473] 命令内部で新規発生する IRQ の観測（TAM 実行中・ブロック転送の各ステップ、 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #654 | P1 | validation | [Safety][S8][#473] m_mpr_buffer と TMA #$00 の観測（TAM の正常完了・拒否、 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #698 | P1 | security-gate | [P1][CI][Guard] api-unimplemented-integration の CI 接続（信頼された許 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #634 | P2 | other | [P2][Docs][Status] 公開文書を DEV 14/81 に同期し、9/81 との矛盾を解消、実験BIOS・ | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #636 | P2 | security-gate | [Safety][Guard] Piece D：同一コマンド内の symlink 付け替え・ディレクトリ移動・.. によ | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #637 | P2 | security-gate | [Safety][Guard] Issue Y：パイプ・heredoc など標準入力経由の Python コードの判定 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #853 | P2 | ci | [CI][P2] テスト段階化 Phase 1/3: #848統合後のCI台帳・計測ベースライン整合 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #330 | P3 | other | [Testing] 実コアテストを通常 make test から分離し、Linux固定の明示的ターゲットに集約 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #339 | P3 | policy | [CI][Validation] #338 マージ後の nightly・CD_READ verdict・Pages 公開 | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |
| #364 | P3 | other | OBSERVED 証拠に測定点の識別子を持たせ、observation_kind の自己宣言を検証可能にする | Confirm dependencies and acceptance criteria; prepare focused 1-issue/ |

READY_TO_START合計: 47件（上表は優先度順上位30件）。依存・競合・Owner判断の再確認が必要。

## 12. 推奨次期開発Wave（暫定）

### Wave A: 既存成果の統合（直列統合、並列レビュー可）
| 対象 | 現状 | 開始条件 | リスク | 次アクション |
| --- | --- | --- | --- | --- |
| PR #1011 (Refs #62,#55 EX_DMAMOD) | CONFLICTING/DIRTY | main追従+CI再実行+独立レビュー | 古いbranch、競合解消で挙動変化リスク | rebase/mergeではなく担当者が既存branch上で解消するか方針決定; 本棚卸しでは変更しない |
| PR #1064 (Refs #1055) | MERGEABLE/BLOCKED, FAILURE 4 | CI失敗原因調査 | docs-only想定でもCI失敗あり | 失敗チェックを特定し、担当PRで修正 |
| PR #1071 (Refs #1065/#1066) | MERGEABLE/BLOCKED, CI進行中 | CI完了+独立レビュー | blackbox docs整合 | CI確認後レビュー |
| PR #1072-1074 (Refs #1067-1069) | MERGEABLE/BLOCKED, CI進行中 | CI完了+独立レビュー | 設計docs間の整合 | CI確認後レビュー; #1065子Issueとの対応確認 |

### Wave B: 主要阻害要因の解消
| 対象 | 優先 | 並列度目安 | 開始条件 | 終了条件 |
| --- | --- | --- | --- | --- |
| #1033 staging execute並列化 | P0 | 1-2実装 + 1レビュー | DAG実測根拠・競合書込み分析 | 直列互換+決定的出力+異常系RED+Required不変 |
| #1034 Required CI再分割 | P1 | 1-2実装 + 1レビュー | #846後継として実測 | shard均等化+manifest照合+異常系RED |
| #1067 evidence schema design | P1 | 1設計 + 1安全レビュー | #1065方針 | schema/lifecycleが安全不変と整合 |
| #1069 JSR gate procedure design | P1 | 1設計 + 1安全レビュー | #173/#367/#473制約確認 | bypassなし・Owner決裁境界明確 |

### Wave C: 並列実装・調査（独立ファイル/契約で分離）
| 候補 | 優先 | 並列度 | 競合リスク | 備考 |
| --- | --- | --- | --- | --- |
| #1056 follow-up (#1061) 診断改善 | P2 | 1 | 低 | runnerテスト限定 |
| #1059 case result state model | P2 | 1 | 中 | #1056/#1067と整合必要 |
| #1024 multibank runtime proof | P0 | 1-2 | 中 | 実CPUコア証明。PoCをABI VERIFIEDにしない |
| #1025 multibank provenance | P0 | 1 | 低 | build_multibank_experimental.py入力追跡 |
| #636-637 guard follow-ups | P2 | 1-2 | 低 | guard/security、独立PR |
| #850/#853/#855 CI staging設計 | P2 | 1-2 | 低 | docs/design中心 |

### Wave D: 検証・収束
- 独立レビュー（MERGE_BLOCKER解消）を各PRで実施。
- Required CI成功、証拠SHA/run/attempt確認。
- FOLLOW_UPは別Issueへ移管し、元Issueの受入条件を混ぜない。
- Owner承認なしにマージしない。

### Wave E: Owner判断・外部依存
- #171 VERIFIED_PATH_ENABLED / ruleset承認数変更（人間承認者必要）。
- #324 ABI証拠3軸分離とDEV台帳方針。
- #476 ROM identity unresolved。
- #635/#802/#844/#894/#1019 商用媒体観測（明示許可・./rom不アクセス・サニタイズ）。
- #655 実機観測計画（機材利用可能性UNKNOWN）。

## 13. Owner判断事項（要約）

| 事項 | 関連Issue | 推奨案 | 代替案 | 判断しない場合の影響 |
| --- | --- | --- | --- | --- |
| VERIFIED_PATH_ENABLED有効化 |  #171,#124 | 人間承認者確保後に別PRで切替 | 現状BLOCKED維持 | trusted VERIFIEDは昇格しない（安全側） |
| ABI証拠3軸分離/DEV台帳方針 |  #324 | 証拠軸を分離し既存gate維持 | 現状維持 | DEV実装の昇格経路が曖昧なまま |
| ROM identity / 再生成確認 |  #476 | 独立証拠で同一性確認 | BLOCKED維持 | 静的台帳の出典強度が上がらない |
| 商用媒体観測の実施許可 |  #635,#802,#894,#1019 | opt-in・ローカル・サニタイズ済み証拠のみ | NOT_RUN維持 | G5商用ブロッカー特定が進まない |
| 純正BIOS JSR観測のgate設計承認 |  #1069,#1065 | 安全不変schema+per-slot手順+Owner承認 | 現状0/81 DENY維持 | blackbox実行系が設計止まり |
| 実機観測 |  #655 | 計画のみ先行、実施は機材/許可確定後 | NOT_RUN | ハード境界の不確実性が残る |

## 14. 独立監査結果

- **状態: AUDIT_FAIL（重大指摘あり、修正反映済みドラフト）** — 独立reviewer subagent (run 9c71f5b6-8edc-4b9e-921d-3c2e18baf58c) によるread-only監査。初回監査(run 0bfccc6b...)は入力過大で失敗し、狭い範囲で再実施。

### 指摘と対応
| 重大度 | 対象 | 指摘 | 対応 |
| --- | --- | --- | --- |
| MAJOR | #55 / PR #1011 | PR #1011はRefs #62 (EX_DMAMOD)であり、#55(EX_IRQOFF)への実装PRではない。本文中の#55は無関係な文脈一致。 | PR #1011を#55から除去、#55をTRACKING_PARENTに復帰。#62はPR_IN_PROGRESSのまま維持。 |
| MAJOR | 優先度(P0-P4) | ラベル無しIssueがP3デフォルト化し、タイトルの[P0]/[P1]等が反映されない (#1020,#1033,#1034,#895等)。 | タイトルの[Pn]を優先度として反映(ラベル無し時)。再生成済み。 |
| MAJOR | #1056,#1034,#1024,#1025,#926 | merged PRありopen issueがNEEDS_RESEARCHのまま。 | PARTIALLY_IMPLEMENTEDへ更新。受入条件未充足の確認が必要。 |
| MINOR | #635 | READY_TO_STARTだが商用媒体実行はOwner許可必要。 | next_actionに./rom不アクセス/Owner許可条件を明記。aux_blocker維持。 |
| MINOR | #844 / PR #1075 | Draft PR・CI進行中/FAILUREあり。揮発的。 | aux_blockerにDRAFT/CI進行中を明記。最終判断前に再取得。 |
| UNCERTAIN | coverage vs /tmp/open_issues.json | 監査環境で92KB単行JSONを直接パースできず、内部総数276一致のみ確認。 | Supervisorが再確認: open_issues.json 276件、inventory 276件、番号集合一致。 |
| UNCERTAIN | #55 impl状態 | DEV_IMPL_PRESENT_NOT_READYはdev_implementations整合だが、PR1011誤リンクと混同されていた。 | PRリンク除去で解消。dev_implementations上はslot $2D impl present, NOT_READY。 |

### 安全ゲート確認（監査）
- ABI VERIFIED 0/81, JSR ALLOW 0/81, release_eligible=false, all 81 NOT_READY — dev_implementations.json/reference_jsr_gate.pyと整合。
- release gate誤昇格・実装完了誤判定の表現なし。

### 残存リスク
- 全276件の本文精査は未実施（監査は34件スポットチェック+機械照合）。
- CLOSE_CANDIDATEは保守的に0件。merged PRありopen issueは要精査。
- 親子/依存の全エッジ検証は未完。循環依存は機械検出未実装。
- PR/Issue状態はスナップショット+drift時点。最終報告前に再取得済み/要再取得を明示。

## 15. 成果物・GitHub更新

| 成果物 | パス/状態 |
| --- | --- |
| 本ドラフト(Markdown) | docs/open-issue-inventory-2026-12-03.md |
| 機械可読JSON | docs/open-issue-inventory-2026-12-03.json |
| 機械可読CSV | docs/open-issue-inventory-2026-12-03.csv |
| GitHub Issueコメント | 未実施（独立監査・Owner確認後に必要箇所のみ） |
| Issueクローズ/PRマージ/ラベル一括変更 | 未実施（禁止） |

## 16. 全Issue棚卸し台帳（全276件）

以下は一次分類ドラフト。`status`は主状態、`aux`は補助阻害/注記。根拠は`evidence`と`next_action`を参照。

| # | P | Domain | Status | Title | Open PRs | Merged PR refs | Parent | Deps | Next action |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | P0 | research | TRACKING_PARENT | [P0][Research] Verify Super System Card 3.0 ROM format, reset path and |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 2 | P0 | build-rom | TRACKING_PARENT | [P0][Build] Establish deterministic HuC6280 BIOS toolchain and image v |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 3 | P0 | other | TRACKING_PARENT | [P0][Spec] Inventory System Card 3.0 BIOS APIs and build provenance-aw |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 4 | P0 | boot-init | TRACKING_PARENT | [P0][Boot] Implement minimal HuC6280 System Card ROM startup in real e |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 5 | P0 | cd-rom | TRACKING_PARENT | [P0][CD] Implement CD command, sector-read and synthetic homebrew disc |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 6 | P0 | emulator | TRACKING_PARENT | [P0][Geargrafx] Build pinned headless MCP emulator harness with real-c |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 7 | P1 | validation | TRACKING_PARENT | [P1][Validation] Introduce independent compatibility tests, evidence s |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 8 | P0 | policy | TRACKING_PARENT | [P0][Policy] Enforce original-code provenance and prevent proprietary  |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 9 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $00 CD_BOOT |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 10 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $01 CD_RESET |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 11 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $02 CD_BASE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 12 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $03 CD_READ |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 13 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $04 CD_SEEK |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 14 | P0 | cd-rom | TRACKING_PARENT | [API][P0][CD] $05 CD_EXEC |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 15 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $06 CD_PLAY |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 16 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $07 CD_SEARCH |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 17 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $08 CD_PAUSE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 18 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $09 CD_STAT |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 19 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $0A CD_SUBQ |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 20 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $0B CD_DINFO |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 21 | P1 | cd-rom | NEEDS_RESEARCH | [API][P1][CD] $0C CD_CONTNTS |  |  |  | 1 | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 22 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $0D CD_SUBRQ / CD_SUBRD |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 23 | P1 | cd-rom | NEEDS_RESEARCH | [API][P1][CD] $0E CD_PCMRD |  |  |  | 1 | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 24 | P1 | cd-rom | TRACKING_PARENT | [API][P1][CD] $0F CD_FADE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 25 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $10 AD_RESET |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 26 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $11 AD_TRANS |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 28 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $12 AD_READ |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 29 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $13 AD_WRITE |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 30 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $14 AD_PLAY |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 31 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $15 AD_CPLAY |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 32 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $16 AD_STOP |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 33 | P1 | adpcm | TRACKING_PARENT | [API][P1][ADPCM] $17 AD_STAT |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 34 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $18 BM_FORMAT |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 35 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $19 BM_FREE |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 36 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $1A BM_READ |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 37 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $1B BM_WRITE |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 38 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $1C BM_DELETE |  | 1030 |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 39 | P1 | buram | TRACKING_PARENT | [API][P1][BURAM] $1D BM_FILES |  | 1031 |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 40 | P0 | ex | TRACKING_PARENT | [API][P0][EX] $1E EX_GETVER |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 41 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $1F EX_SETVEC |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 42 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $20 EX_GETFNT |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 43 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $21 EX_JOYSNS |  |  |  | 1 | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 44 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $22 EX_JOYREP |  |  |  | 1 | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 45 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $23 EX_SCRSIZ |  |  |  | 1 | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 46 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $24 EX_DOTMOD |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 47 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $25 EX_SCRMOD |  | 1030 |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 48 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $26 EX_IMODE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 49 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $27 EX_VMODE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 50 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $28 EX_HMODE |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 51 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $29 EX_VSYNC |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 52 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $2A EX_RCRON |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 53 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $2B EX_RCROFF |  |  |  | 1 | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 54 | P2 | ex | NEEDS_RESEARCH | [API][P2][EX] $2C EX_IRQON |  |  |  | 1 | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 55 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $2D EX_IRQOFF |  |  |  |  | Keep tracking; DEV impl exists (slot $2D EX_IRQOFF, NOT_READY) but ABI/JSR/release gates r |
| 56 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $2E EX_BGON |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 57 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $2F EX_BGOFF |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 58 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $30 EX_SPRON |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 59 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $31 EX_SPROFF |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 60 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $32 EX_DSPON |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 61 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $33 EX_DSPOFF |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 62 | P2 | ex | PR_IN_PROGRESS | [API][P2][EX] $34 EX_DMAMOD | 1011 |  |  |  | Review open PR(s) [1011] for CI/review/merge readiness; do not merge without owner approva |
| 63 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $35 EX_SPRDMA |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 64 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $36 EX_SATCLR |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 65 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $37 EX_SPRPUT |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 66 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $38 EX_SETRCR |  | 1014 |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 67 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $39 EX_SETRED |  | 1015 |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 68 | P2 | ex | NEEDS_RESEARCH | [API][P2][EX] $3A EX_SETWRT |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 69 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $3B EX_SETDMA |  | 1013 |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 70 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $3C EX_BINBCD |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 71 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $3D EX_BCDBIN |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 72 | P2 | ex | TRACKING_PARENT | [API][P2][EX] $3E EX_RND |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 73 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $3F MA_MUL8U |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 74 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $40 MA_MUL8S |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 75 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $41 MA_MUL16U |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 76 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $42 MA_DIV16S |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 77 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $43 MA_DIV16U |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 78 | P2 | math | NEEDS_RESEARCH | [API][P2][MATH] $44 MA_SQRT |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 79 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $45 MA_SIN |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 80 | P2 | math | TRACKING_PARENT | [API][P2][MATH] $46 MA_COS |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 81 | P2 | math | NEEDS_RESEARCH | [API][P2][MATH] $47 MA_ATNI |  | 1028 |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 82 | P2 | ext | TRACKING_PARENT | [API][P2][EXT] $48 PSG_BIOS |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 83 | P2 | ext | TRACKING_PARENT | [API][P2][EXT] $49 GRP_BIOS |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 84 | P2 | ext | TRACKING_PARENT | [API][P2][EXT] $4A KEY_BIOS / EX_MEMOPEN |  | 1027 |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 85 | P2 | ext | TRACKING_PARENT | [API][P2][EXT] $4B PSG_DRIVE / PSG_DRIVER |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 86 | P2 | ex | TRACKING_PARENT | [API][P2][EXT] $4C EX_COLORC / EX_COLORCMD |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 87 | P2 | adpcm | TRACKING_PARENT | [API][P2][EXT] $4D AD_STREAM_START |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 88 | P2 | adpcm | TRACKING_PARENT | [API][P2][EXT] $4E AD_STREAM_POLL |  |  |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 89 | P2 | math | TRACKING_PARENT | [API][P2][EXT] $4F MA_MUL16S |  |  |  |  | Keep tracking; DEV impl exists but ABI/JSR/release gates remain NOT_READY/DENY. Decide if  |
| 90 | P2 | math | TRACKING_PARENT | [API][P2][EXT] $50 MA_DIV8U / MA_CBASIS |  | 1029 |  |  | Keep tracking; no DEV impl. Prioritize only when dependencies/ABI evidence allow. |
| 91 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/00 PSG_ON |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 92 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/01 PSG_OFF |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 93 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/02 PSG_INIT |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 94 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/03 PSG_BANK |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 95 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/04 PSG_TRACK |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 96 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/0B PSG_PLAY |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 97 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/0C PSG_MSTAT |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 98 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/10 PSG_ASTOP |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 99 | P2 | psg-sub | TRACKING_PARENT | [API][P2][PSG-SUB] 48/13 PSG_FDOUT |  |  |  |  | Keep tracking; PSG subfunction blocked on $48 PSG_BIOS ABI. |
| 103 | P3 | emulator | TRACKING_PARENT | [Emulator Integration][Testing] Extend Geargrafx libretro smoke eviden |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 105 | P0 | reuse-license | TRACKING_PARENT | [P0][Reuse][License] 既存OSS BIOS/ランタイムの再利用優先とAPI別ライセンス監査 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 124 | P1 | validation | READY_TO_START | [P1][Validation] 互換性・CD_READ 実行証跡の真正性（署名・CI attestation）を実装する |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 140 | P1 | cd-rom | READY_TO_START | [P1][CD_PLAY][Model] CD-DA状態遷移のホストモデルと未解決事項台帳 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 145 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD][Boot] 自作CDのBIOS経由ロード→制御移譲の統合試験 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 147 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_BASE][Implementation] 検証済みABIに基づく呼出可能CD_BASEサービス |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 149 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_READ][Implementation] 最小1セクター転送を呼出可能BIOSサービス化 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 150 | P1 | cd-rom | READY_TO_START | [P1][CD_PLAY][Research] CD_PLAYの引数・終了・レジスタ副作用ABI台帳 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 151 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PLAY][Implementation] 検証済み範囲の再生開始をBIOS APIへ接続 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 171 | P1 | validation | BLOCKED_OWNER_DECISION | [P1][Validation] 本番でtrusted VERIFIEDを有効化する（plan A: 独立した人間の承認者 + VERIFI |  |  |  |  | Prepare decision brief for owner; do not proceed without explicit approval. |
| 172 | P1 | validation | READY_TO_START | [P1][Validation][Reference BIOS] 90機能・270シナリオの参照計画と安全な非実行ゲート（PR #170） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 173 | P1 | validation | NEEDS_RESEARCH | [P1][Validation][Reference BIOS] API JSR用in-core RAM/I/O強制監視とfail-clos |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 183 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_RESET][ROM-Primitive] 検証済みバスリセット最小処理の独立HuC6280実装 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 184 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_RESET][ROM-Entry] $01ジャンプ表接続と正常/無媒体の実コア復帰テスト |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 185 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_RESET][Edge] BUSY/timeout/途中RESET負例の追加回帰 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 186 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_BASE][Reference-LBA] 純正$02でLBA/INDEX01基準候補を1条件ずつ観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 187 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_BASE][Reference-State] 純正$02の戻り値・MPR/RAMとRESET後保持の限定観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 188 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_READ][Reference-Modes] 1セクターの転送先モードとcount境界を観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 189 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_READ][Reference-Errors] 無媒体/範囲外の戻りと副作用の限定観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 190 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_READ][ROM-Transport] 1セクターRAM転送の独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 218 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_SEEK][ROM-Primitive] 検証済み最小モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 219 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_SEEK][ROM-Entry] $04ジャンプ表接続と実コア呼出復帰テスト |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 225 | P1 | other | READY_TO_START | [P1][Spec][Evidence] OBSERVED証拠とcontract fieldの意味的対応を検証 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 230 | P1 | cd-rom | READY_TO_START | [P1][CD_STAT][Fixture] $09 純正参照の非実行シナリオとBLOCKEDゲート |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 231 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_STAT][Diagnostic] 合成媒体で状態問い合わせを実コア観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 232 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_STAT][ROM-Primitive] 1状態照会だけの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 233 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_STAT][ROM-Entry] slot $09接続とJSR復帰の実コア検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 236 | P1 | cd-rom | NEEDS_RESEARCH | [P1][CD_DINFO][Diagnostic] 合成CDのTOC単一照会を実コア観測 |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 237 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_DINFO][ROM-Primitive] 1 TOC照会種別の独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 238 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_DINFO][ROM-Entry] slot $0B接続と4byte出力の実コア検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 240 | P0 | cd-rom | READY_TO_START | [P0][CD_EXEC][Fixture] 合成ロードペイロードと安全な非実行参照ケース |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 241 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_EXEC][ROM-Loader] 1セクター読込済み処理のRAMロード連結 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 243 | P0 | cd-rom | NEEDS_RESEARCH | [P0][CD_EXEC][ROM-Entry] slot $05の最小ロード→制御移譲接続 |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 244 | P3 | other | BLOCKED_DEPENDENCY | [#215] 実測: IRQ による完了通知の正例・負例 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 245 | P3 | other | BLOCKED_DEPENDENCY | [#215] 実測: 無媒体（ディスクなし）の正例・負例 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 246 | P3 | other | BLOCKED_DEPENDENCY | [#215] 観測: SCSI トレース固有の診断イベント |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 247 | P3 | other | BLOCKED_DEPENDENCY | [#215] 確認: 基準実測のサンプル数差（29685 / 29686）と evidence 照合 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 251 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SEARCH][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 252 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SEARCH][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 253 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SEARCH][ROM-Entry] slot接続・復帰/副作用の実コア確認 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 256 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PAUSE][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 257 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PAUSE][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 258 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PAUSE][ROM-Entry] slot接続・復帰/副作用の実コア確認 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 261 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBQ][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 262 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBQ][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 263 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBQ][ROM-Entry] slot接続・復帰/副作用の実コア確認 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 265 | P1 | cd-rom | READY_TO_START | [P1][CD_CONTNTS][Fixture] 合成媒体・非実行参照と境界負例 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 266 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_CONTNTS][Diagnostic] 固定Geargrafx実コアでデバイス動作を観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 267 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_CONTNTS][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 268 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_CONTNTS][ROM-Entry] slot接続・復帰/副作用の実コア確認 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 271 | P1 | cd-rom | READY_TO_START | [P1][CD_SUBRQ_SUBRD][Contract] caller ABI・戻り値の出典別裁定 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 272 | P1 | cd-rom | READY_TO_START | [P1][CD_SUBRQ_SUBRD][Fixture] 非実行参照と合成境界ケース |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 273 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBRQ_SUBRD][Diagnostic] 合成媒体での実コアデバイス観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 274 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBRQ_SUBRD][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 275 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_SUBRQ_SUBRD][ROM-Entry] slot接続・実コア呼出復帰検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 278 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PCMRD][Diagnostic] 合成媒体での実コアデバイス観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 280 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PCMRD][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 281 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_PCMRD][ROM-Entry] slot接続・実コア呼出復帰検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 283 | P1 | cd-rom | READY_TO_START | [P1][CD_FADE][Fixture] 非実行参照と合成境界ケース |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 284 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_FADE][Diagnostic] 合成媒体での実コアデバイス観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 285 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_FADE][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 287 | P1 | cd-rom | BLOCKED_DEPENDENCY | [P1][CD_FADE][ROM-Entry] slot接続・実コア呼出復帰検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 291 | P0 | cd-rom | BLOCKED_DEPENDENCY | [P0][CD_BOOT][ROM-Entry] slot $00のレビュー済み契約に限定した起動連結 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 295 | P1 | adpcm | BLOCKED_DEPENDENCY | [P1][AD_RESET][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 296 | P1 | adpcm | BLOCKED_DEPENDENCY | [P1][AD_RESET][ROM-Entry] slot $10呼出・復帰の実コア検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 299 | P1 | adpcm | READY_TO_START | [P1][AD_TRANS][Diagnostic] 固定Geargrafxで1正常系と1負例の実コア観測 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 300 | P1 | adpcm | BLOCKED_DEPENDENCY | [P1][AD_TRANS][ROM-Primitive] 検証済み1モードの独立HuC6280処理 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 301 | P1 | adpcm | BLOCKED_DEPENDENCY | [P1][AD_TRANS][ROM-Entry] slot $11呼出・復帰の実コア検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 303 | P1 | buram | READY_TO_START | [P1][BM_FORMAT][Fixture] 隔離された合成バックアップRAMに対するFORMATの非実行安全モデル |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 304 | P1 | buram | READY_TO_START | [P1][BM_FORMAT][Diagnostic] 固定Geargrafxの合成バックアップRAMでFORMAT安全境界を観測 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 307 | P1 | buram | BLOCKED_DEPENDENCY | [P1][BM_FREE][Diagnostic] 固定Geargrafxの合成RAMで読み取り専用空き容量観測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 309 | P0 | reuse-license | READY_TO_START | [P1][OSS-Reuse][API-Decision] 優先CD API別に既存OSSコードの再利用可否と実装依存を決定表に分離 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 311 | P1 | other | BLOCKED_DEPENDENCY | [P1][Measurement][Harness] API契約の実コア計測に必要な安全前提の点検（純正JSRはBLOCKED） |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 324 | P3 | other | BLOCKED_OWNER_DECISION | [Policy][Spec] ABI証拠の3軸分離とDEV専用実装台帳の導入可否（オーナー判断） |  |  |  |  | Prepare decision brief for owner; do not proceed without explicit approval. |
| 330 | P3 | other | READY_TO_START | [Testing] 実コアテストを通常 make test から分離し、Linux固定の明示的ターゲットに集約 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 337 | P3 | security-gate | TRACKING_PARENT | security: 未知の成果物公開経路を artifact guard が見逃す問題を封じる |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 339 | P3 | policy | READY_TO_START | [CI][Validation] #338 マージ後の nightly・CD_READ verdict・Pages 公開ガードを実ジョブで検 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 361 | P0 | other | BLOCKED_DEPENDENCY | [P0][Validation] #173 子: ST0/ST1/ST2・割込み入口・ブロック転送の副作用前遮断プローブ（V01〜V08） |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 364 | P3 | other | READY_TO_START | OBSERVED 証拠に測定点の識別子を持たせ、observation_kind の自己宣言を検証可能にする |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 365 | P3 | other | BLOCKED_DEPENDENCY | [#173子][Research] ST0/ST1/ST2 の命令境界での副作用前遮断（opcode 検査）の実測 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 429 | P3 | other | BLOCKED_DEPENDENCY | [#173子][Validation] ST0/ST1/ST2 の自由実行中の副作用前拒否（コア内フック）の実コア検証 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 440 | P3 | security-gate | READY_TO_START | [CI] main の必須チェックが bios-dev と verify のみで、core-harness・bcdbin-core・guar |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 473 | P3 | safety-gate | TRACKING_PARENT | [Safety][#459/#367] TransferStart 以降のブロック転送で、スタック push/pop を守る本番用安全機構の |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 476 | P3 | other | BLOCKED_ABI | [Phase ABI-3][Identity BLOCKED] 81スロット暫定静的台帳の正本ROM同一性・再生成確認 |  |  |  |  | Collect ABI evidence through allowed paths; keep JSR/VERIFIED gates closed. |
| 496 | P3 | other | READY_TO_START | [Phase ABI-3][Evidence] states_without_guaranteed_return の証跡ベースライン更新と  |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 511 | P3 | security-gate | BLOCKED_DEPENDENCY | [Safety][#337 子] artifact guard: run: 内の送信コマンド（curl・git push・gh gist・g |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 584 | P3 | safety-gate | READY_TO_START | Makefile clean cwd safety handoff from PR 580 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 595 | P3 | other | TRACKING_PARENT | Baseline publication-boundary violations on main (9087ab0): individual |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 626 | P3 | security-gate | BLOCKED_DEPENDENCY | guard: python -c の open() を AST で読み取り専用判定し、危険語を拡張（#594 分割 Piece B） |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 630 | P3 | security-gate | TRACKING_PARENT | guard: python -c の denylist を AST allowlist へ再設計（シェル語層・オプション層・AST層・グロブ |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 633 | P1 | boot-init | TRACKING_PARENT | [P1][Boot][Experimental] 実験BIOSイメージ（#606〜#609）の成果追跡と、DEV ROM・互換BIOSとの境 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 634 | P2 | other | READY_TO_START | [P2][Docs][Status] 公開文書を DEV 14/81 に同期し、9/81 との矛盾を解消、実験BIOS・Frame Trac |  | 1022 |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 635 | P0 | emulator | READY_TO_START | [P0][CD][Measurement] 商用CDで最初に失敗するAPIと実行境界を特定するローカル計測（opt-in、非公開入力、サニタ |  |  |  |  | Prep allowed without ./rom: define sanitized measurement plan/probes. Actual commercial-me |
| 636 | P2 | security-gate | READY_TO_START | [Safety][Guard] Piece D：同一コマンド内の symlink 付け替え・ディレクトリ移動・.. による rm 判定の迂回 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 637 | P2 | security-gate | READY_TO_START | [Safety][Guard] Issue Y：パイプ・heredoc など標準入力経由の Python コードの判定 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 638 | P2 | emulator | TRACKING_PARENT | [Frame-Tracer][Tracking] Frame Tracer の追跡親（#619 Close 後の後継。#631 ほか未完了課 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 639 | P1 | security-gate | READY_TO_START | [X3a][Guard] command-position / external launcher classification（#630  |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 640 | P1 | security-gate | BLOCKED_DEPENDENCY | [X3b][Guard] program-naming options（#630 子） |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 641 | P1 | security-gate | READY_TO_START | [X3c][Guard] wrapper / shell parser（#630 子） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 642 | P1 | security-gate | READY_TO_START | [X3d][Guard] interpreters and tools（#630 子） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 649 | P1 | security-gate | READY_TO_START | [X3e][Guard] PowerShell の未対応構文（X3a 範囲外の残存リスク）（#630 子） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 653 | P1 | validation | READY_TO_START | [Safety][S7][#473] 命令内部で新規発生する IRQ の観測（TAM 実行中・ブロック転送の各ステップ、Timer 起点、I |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 654 | P1 | validation | READY_TO_START | [Safety][S8][#473] m_mpr_buffer と TMA #$00 の観測（TAM の正常完了・拒否、単一・複数 MPR、 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 655 | P2 | validation | BLOCKED_ENVIRONMENT | [Safety][HW][#473] 実機での TAM・ブロック転送・IRQ 境界の観測計画（機材の利用可能性は UNKNOWN） |  |  |  |  | Document environment constraint; prepare alternative host-only/synthetic verification wher |
| 664 | P3 | security-gate | READY_TO_START | [Guard][Issue A] 外部ランチャー・外部コマンドへの引き継ぎ・PATH 経由の暗黙起動（#640 X3b の範囲外） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 665 | P3 | security-gate | READY_TO_START | [Guard][Issue B] 別セグメント PATH 変更・環境変数の実行時構築・判定時と実行時の環境不一致（#640 X3b の範囲外 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 684 | P3 | security-gate | READY_TO_START | guard: python -c の読み取り専用 open() 許可を AST allowlist で再設計する（#626 後続） |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 688 | P3 | other | READY_TO_START | security: harden GitHub Actions runner trust, secrets, permissions and |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 698 | P1 | security-gate | READY_TO_START | [P1][CI][Guard] api-unimplemented-integration の CI 接続（信頼された許可リスト変更と変異検 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 708 | P2 | ex | BLOCKED_DEPENDENCY | [P2][EX_GETFNT][Implementation] 12x12/16x16フォント変換・ROM格納とslot $20の段階的実装 |  |  |  |  | Resolve dependencies [] or confirm blockers. |
| 716 | P3 | validation | TRACKING_PARENT | [Safety][#473][P01] A+D+T 本番配線位置と停止意味論の設計 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 717 | P3 | validation | TRACKING_PARENT | [Safety][#473][P02] 副作用なし peek と転送オペランド取得の可否・失敗時遮断 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 720 | P3 | validation | TRACKING_PARENT | [Safety][#473][P05] D/T 停止・計算・自己上書きの mutation RED 証明 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 721 | P3 | validation | TRACKING_PARENT | [Safety][#473][P06] 停止後の全状態・TransferEnd 順序・no-resume 契約 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 722 | P3 | validation | TRACKING_PARENT | [Safety][#473][P07] TII/TIN/TDD/TIA/TAI 全5命令と境界長の回帰表 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 723 | P3 | validation | TRACKING_PARENT | [Safety][#473][P08] cold/warm observer と IRQ/JSR 区別の安全記録 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 724 | P3 | validation | TRACKING_PARENT | [Safety][#473][P09] debug/release 経路差と検証専用パッチ非混入 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 725 | P3 | validation | TRACKING_PARENT | [Safety][#473][P10] release gate fail-closed 維持と未検証昇格防止 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 726 | P3 | validation | TRACKING_PARENT | [Safety][#473][P11] #367 証拠受取と転送安全主張の範囲照合 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 727 | P3 | validation | TRACKING_PARENT | [Safety][#473][P12] #173 統合前提：ST 迂回遮断と generic 副作用前フック |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 735 | P0 | other | NEEDS_RESEARCH | [P0][Boot][DEV] CD_BASE minimal exploration (host + diagnostic only, N |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 802 | P3 | other | BLOCKED_PERMISSION | [G5 P0][Commercial IPL] PUBLIC loader + $02/$03/$33 実測・最初の起動ブロッカー特定（#8 |  |  | 635 |  | Do not access restricted media; prepare sanitized local-only procedure pending owner permi |
| 825 | P3 | other | NEEDS_RESEARCH | [ABI][CD_SUBRQ/SUBRD] Establish publicly grounded request-kind semanti |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 833 | P3 | other | NEEDS_RESEARCH | [Follow-up][G5] Harden ExpD synthetic NEXT probe SP and ROM assertions |  |  | 802 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 835 | P3 | other | NEEDS_RESEARCH | [Follow-up][G5] Harden $35 scaffold tests – 32-variant evidence, probe |  |  | 802 |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 836 | P3 | security-gate | NEEDS_RESEARCH | [Guard][#637 follow-up] brace-group stdin scope: residual fail-open an |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 844 | P3 | other | PR_IN_PROGRESS | [G5 P1] CR shadow / PUBLIC loader BUF overlap + marker validity (follo | 1075 |  |  |  | Review open PR #1075 (MERGEABLE/BLOCKED, 1 FAILURE, CI in progress at snapshot+drift). Do  |
| 849 | P2 | other | NEEDS_RESEARCH | [CI][P2] Evaluate prebuilt pinned toolchain images (GHCR) for faster a |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 850 | P2 | ci | NEEDS_RESEARCH | [CI][P2] テスト段階化による開発効率改善の調査・設計 (L0-L4) |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 853 | P2 | ci | READY_TO_START | [CI][P2] テスト段階化 Phase 1/3: #848統合後のCI台帳・計測ベースライン整合 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 855 | P2 | ci | NEEDS_RESEARCH | [CI][P2] Phase 3: test-staging perf baseline ( comparison reference ) |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 865 | P3 | other | TRACKING_PARENT | レビュー指摘の一般化による横断的回帰テスト・再発防止基盤の整備 |  |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 866 | P3 | other | READY_TO_START | Follow-up polish for #38 $1C blocker harness (PR #863 review notes) |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 867 | P3 | other | READY_TO_START | test(#865/D-1): forbidden-area non-contact regression (enumerator excl |  |  | 865 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 869 | P3 | other | READY_TO_START | test(#865/D-3): selector L3 fail-closed completeness (single full sequ |  |  | 865 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 870 | P3 | other | READY_TO_START | test(#865/D-4): evidence identity regression (content-aware fingerprin |  |  | 865 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 871 | P3 | other | READY_TO_START | test(#865/D-5): CLI canonical-loader connection regression (provisiona |  |  | 865 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 873 | P3 | other | READY_TO_START | test(#865/D-7): measurement-doc evidence-field lint (SHA/run/attempt p |  |  | 865 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 884 | P3 | other | READY_TO_START | [FOLLOW_UP][#852] Selector の特殊 repo パス対応・追加境界回帰を独立管理 |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 885 | P3 | other | NEEDS_RESEARCH | [CI][DEV] Investigate intermittent MA_MUL16S T5_mpr_change rejection c |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 892 | P3 | other | READY_TO_START | FOLLOW_UP (#888/#872): selector docstring accuracy + fixed /tmp test p |  |  |  |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 894 | P3 | other | READY_TO_START | [FOLLOW_UP][G5] 商用観測の公開証拠契約とサニタイザ拒否境界の明確化（#893） |  |  | 635 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
| 895 | P1 | ci | NEEDS_RESEARCH | [CI][P1] CI最適化統合ロードマップ：段階化・PRラベル制御・全回帰の高速化 |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 908 | P3 | other | NEEDS_RESEARCH | [FOLLOW_UP][#905] probe follow-ups: max_steps strict parsing, end-to-e |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 909 | P1 | other | NEEDS_RESEARCH | [CI][P1] 通常PRでの advisory L3 重複実行を削減する（#900 follow-up） |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 913 | P3 | other | NEEDS_RESEARCH | [Wave5 FOLLOW_UP] Fused RUN-schedule + TABLE probe (same-run INPUT/TAB |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 915 | P1 | emulator | NEEDS_RESEARCH | [Wave7 Track G][P1] MCP screenshot-gate survey: get_screenshot + contr |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 919 | P0 | other | NEEDS_RESEARCH | [Wave8 Track E][P0] Frame-aware fused probe: finite frame-indexed RUN  |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 926 | P0 | build-rom | PARTIALLY_IMPLEMENTED | [diet] OVERRIDES $E800 pressure: measured 2B headroom, staged shrink f |  | 1046,1043 |  |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against main and  |
| 932 | P3 | other | NEEDS_RESEARCH | [#915 follow-up] MCP screenshot-gate: live frontend evidence + K-revie |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 961 | P3 | other | NEEDS_RESEARCH | [Docs][FOLLOW_UP] Wave1 A12: docs/Pages品質の非必須(advisory)改善候補 |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 977 | P3 | other | NEEDS_RESEARCH | [FOLLOW_UP][Parallel-Ops] Mechanical cross-session exclusion + registr |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 978 | P1 | other | NEEDS_RESEARCH | [#924][P1] 同一 PREFIX の並行 fetch/build における marker とインストール整合性の検証 |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 979 | P3 | other | NEEDS_RESEARCH | [#924 follow-up][MEDIUM] MCP screenshot-gate: clarify cleanup timeout  |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 980 | P3 | other | NEEDS_RESEARCH | [#924 follow-up][MEDIUM] MCP screenshot-gate: prevent zero-screenshot  |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1008 | P3 | other | NEEDS_RESEARCH | [FOLLOW_UP][Wave3] Classify 7 test-local-model pins as non-BIOS regres |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1016 | P3 | other | NEEDS_RESEARCH | [R5 Wave1] Genuine $4A limited observation gate (slot 74 only, tempora |  | 1027 |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1018 | P3 | security-gate | NEEDS_RESEARCH | [FOLLOW_UP][Wave3] Allow canonical DEV progress in merged host ledger  |  | 1032 |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1019 | P3 | other | NEEDS_RESEARCH | [R5 FOLLOW_UP] G5 follow-ups: media_identity CUE[1] D-gate + $25/$1C o |  | 1030,1026 |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1020 | P0 | multibank | TRACKING_PARENT | [P0][multibank] 256KiB ROM容量活用マルチバンク移行 (親Issue) |  | 1053,1050,1046 |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 1021 | P0 | multibank | NEEDS_RESEARCH | [P0][multibank-PoC] Bank1単独移行PoC: slot $3F MA_MUL8U (実験プロファイル) |  | 1023 |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1024 | P3 | other | PARTIALLY_IMPLEMENTED | [FOLLOW_UP][#1021] PoC実コア実行証明: Bank1 dispatcher runtime + fault-inject |  | 1044 |  |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against main and  |
| 1025 | P3 | other | PARTIALLY_IMPLEMENTED | [FOLLOW_UP][#1021] provenance追跡: bank1/dispatcher inputs (F-3) |  | 1048,1045 |  |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against main and  |
| 1033 | P0 | ci | NEEDS_RESEARCH | [CI高速化 Wave 2][P0] Staging execute並列化（逐次互換・DAG波スケジューリング） |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1034 | P1 | ci | PARTIALLY_IMPLEMENTED | [CI高速化 Wave 3][P1] Required CI再分割（実測時間基準のシャード均等化） |  | 1060 |  |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against main and  |
| 1036 | P2 | ci | NEEDS_RESEARCH | [CI高速化 Wave 5a][P2] ツールチェーン並列ビルド（JOBS lever・cold setup削減） |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1037 | P2 | ci | NEEDS_RESEARCH | [CI高速化 Wave 5b][P2] CI YAML重複整備（composite化・scope一元化） |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1039 | P3 | ci | NEEDS_RESEARCH | [CI高速化][FOLLOW_UP][#1033] Wave 8レビュー残件 F3/F7/F8（minor） |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1055 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][Wave1] 全81候補APIのブラックボックステスト契約台帳 | 1064 | 1057 |  |  | Review open PR(s) [1064] for CI/review/merge readiness; do not merge without owner approva |
| 1056 | P3 | blackbox | PARTIALLY_IMPLEMENTED | [blackbox][Wave2+8] 共通ブラックボックスランナーPoC（代表API・合成のみ） |  | 1058 |  |  | Merged PR(s) present but acceptance criteria not fully confirmed; verify against main and  |
| 1059 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][FOLLOW_UP][#1055] Case result state model (PASS/FAIL/NOT_RU | 1074 |  |  |  | Review open PR(s) [1074] for CI/review/merge readiness; do not merge without owner approva |
| 1061 | P3 | blackbox | NEEDS_RESEARCH | [blackbox][FOLLOW_UP][#1056] R3-1-DIAG-001: judge() reports trunc/drop |  |  |  |  | Investigate current main/codebase evidence and clarify acceptance criteria. |
| 1065 | P3 | blackbox | TRACKING_PARENT | [blackbox][Parent] 純正PC Engine CD-ROM² BIOS 全81 APIブラックボックステスト完全実装・検証 | 1071,1072,1073,1074,1076 |  |  |  | Review child issue states and update parent summary; do not close without child/acceptance |
| 1066 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][Wave1] 81-slot public spec/caller-source research consolida | 1071,1076 |  | 1065 |  | Review open PR(s) [1071] for CI/review/merge readiness; do not merge without owner approva |
| 1067 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][Wave2/8] Reference-BIOS blackbox evidence schema & lifecycl | 1074 |  | 1065 |  | Review open PR(s) [1074] for CI/review/merge readiness; do not merge without owner approva |
| 1068 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][Wave2] Pure-BIOS external observation runner (Geargrafx, sy | 1072 |  | 1065 |  | Review open PR(s) [1072] for CI/review/merge readiness; do not merge without owner approva |
| 1069 | P3 | blackbox | PR_IN_PROGRESS | [blackbox][Wave3] Per-slot reference-JSR gate evidence/procedure desig | 1073 |  | 1065 |  | Review open PR(s) [1073] for CI/review/merge readiness; do not merge without owner approva |
| 1070 | P3 | blackbox | READY_TO_START | [blackbox][Wave5] Deterministic synthetic fixtures for pure-BIOS black |  |  | 1065 |  | Confirm dependencies and acceptance criteria; prepare focused 1-issue/1-PR implementation  |
