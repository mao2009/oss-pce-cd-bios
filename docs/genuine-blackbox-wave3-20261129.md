# 純正BIOS受動観測正本 Wave 3（匿名3媒体・長時間・TABLE全区間）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
caller/entryの数値PC・スタック値・RAM内容）は公開物に含めない。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、G5_OBSERVED=false を維持する。

前回正本 `docs/genuine-blackbox-wave1-2-20261129.md`（PARTIAL boot prefix、
12 invocations・TABLE先頭windowのみ）を破棄せず、本書が後続区間へ拡張する。

## 1. 基準・条件

- 基準SHA: `12431d2`（origin/main、PR #904統合）。本セッション開始HEAD＝終了HEAD＝`12431d2`
- branch: `mao2009/ブラックボックステスト-2`（本書は別途正本PRへ集約予定。マージはOwner承認待ち）
- 固定版: Geargrafx `b49ae82a`、cc65 `71746c8`、g++ 13.3.0
- プローブ（いずれも commercial モードのみ、C++境界ダンプ抑止、受動読取りのみ）:
  - `tests/integration/geargrafx_api_entry_probe.cpp`（Agent A改良: record cap維持＋
    `apicall_total/recorded/capacity`、`table_total/nontable_total`、`table_hist[81]`、
    `coverage`、`valid window`、drop理由と停止理由の分離。予算上限 200M→2G）
  - `tests/integration/geargrafx_table_entry_probe.cpp`（Agent C新設:
    cap非依存TABLE集計 `table_counts[81]`、JSR/JMP/confirmed内訳、TABLE_SUMMARY、
    `detector_valid_over_full_range`、zero/UNOBSERVABLE区別。予算上限 200M→2G）
- ROM: 純正BIOS 1件 read-only（256KiB＋512ヘッダのサイズ確認のみ）
- 媒体: 同一リポジトリ `./rom/` フォールバック参照、CUE 3件ソート順 index 0/1/2
  （対応表はローカル限定）。各run前後で CUE/BIN の lstat 照合、変化なし
- labels: ダミーhalt 3件のみ、`api_unimplemented` なし
- 比較器: `tools/probe_to_path.py`＋`tools/api_path_compare.py`（経路比較専用。
  MATCHをABI等価の証明にしない。空TABLE列は terminal EMPTY）

## 2. 実行サマリ（Wave 3・今セッション実測分）

| 媒体 | 予算 | probe | wall | rec/cycle | drop/cycle | total/cycle | table | reason | PHASE/HIT |
|---|---|---|---|---|---|---|---|---|---|
| 0/1/2 | 20M | api/table | 約28秒 | 64 | 638 | 702 | 0 | budget | 0/0 |
| 0/1/2 | 80M | api | 約112秒 | 64 | 2694 | 2758 | 0 | budget | 0/0 |
| 0/1/2 | 160M | api | 約224秒 | 64 | 5435 | 5499 | 0 | budget | 0/0 |
| 0/1/2 | 320M | api/table | 約456秒 | 64 | 10918 | 10982 | 0 | budget | 0/0 |
| 0/1/2 | 640M | table | 約922秒 | 64 | 21883 | 21947 | 0 | budget | 0/0 |

- 今セッション invocation 総数: 24（B: 9、R: 12、E640: 3）。全て cold＋warm＝48 cycles
- 前回と合算した通算: 36 invocations、72 cycles（媒体ごと cold 12／warm 12）、
  記録 4608件、drop 350220件、総転送 354828件
- 記録率: 約1.30%（cap64の設計通り。TABLE集計は全区間 lossless）
- 実行budget単位: エミュレーション step 数（命令単発 stepping）。80M約112秒・
  320M約456秒・640M約922秒の線形（約34.3転送/Mstep）。スピン率は全予算で一定
- 最大並列度: 3（媒体並列。独立実行dir・独立ログ・独立エミュレータ。負荷約4.3/12Tで安定）
- 320Mは旧上限（200M）で RED（exit 2即時）→新上限（2G）で GREEN（exit 0・budget）の
  RED→GREEN 対として実証。上限は依然有界（2G、timeout が operative bound）
- 640M超は未実行。20M→640M（32倍）で進展イベントゼロのため、
  無制限延長ではなく観測方法の検討へ切替え（理由付き停止。COMPLETE化しない）

## 3. 観測事実（構造のみ）

- TABLE 該当（`$E000-$E0F2` 3byte aligned）: **全区間で 0件**
  （20M: 0/702、80M: 0/2758、160M: 0/5499、320M: 0/10982、640M: 0/21947、
  いずれも per cycle・cold/warm・3媒体共通）。`table_hist[81]` 全要素ゼロ、
  JSR/JMP/confirmed 内訳ゼロ。`detector_valid_over_full_range=true`、
  `table_complete=true` のため「観測不能」ではなく **ZERO_OBSERVED**
- 非TABLE転送: 呼出し元は単一4K帯（PUBLICロード範囲内）に集中、入口17種、
  最多約73%。cold/warm・媒体・予算間で骨格（step・呼出し元帯・入口分布・
  sp_delta・stack）完全一致（stepのみ cold/warm で+1ずれ、一部entryレジスタに
  run間 volatility 数件）。具体PCはBIOS内部配置のため非公開・ローカル限定
- `sp_delta`: cycleあたり delta3=47、delta2=16、delta254=1（全条件同一）。
  `stack_check`: MATCH=16／MISMATCH=48（MPR1前提の内部判定。正常・異常の判定はしない）
- SCSI/PHASE: 全 cycles で PHASE イベント 0、終了時 `scsi_phase 0`、
  `load_sector 0`、`load_count 0`。640M step まで CD アクセスの進展なし
- 初回転送: step 44（cold）／45（warm）で全 run 一致。640Mでも先頭64件の骨格不変
- P0〜P5: 本 watch では全て BUDGET/TRUNCATED。COMPLETE なし
- タイトル画面・ゲーム開始: NOT_OBSERVED（画面・外部状態の許可証拠なし。
  budget終了・CD・API発生を到達証明にしない）
- 媒体間: 全予算・全 probe で3媒体の骨格完全一致。媒体固有分岐は640Mまで検出なし
  （UNKNOWN。後続の切替え点が存在しないことの証明ではない）
- 入力操作: 未実施（タイトル到達の前提が成立せず。許可コントローラ入力の行使なし）

## 4. 比較器の適用（経路比較専用）

- genuine のテーブルイベント列は空（terminal EMPTY。空列に BUDGET/TRUNCATED を
  宣言すると CORRUPT 拒否。RAW の BUDGET と混同しない）
- 空 vs 空（SAME_BIOS）は `EMPTY`（差分なし）。ABI等価の証明ではない
- genuine空 vs 互換 baseline（A `$1E→$1D`・B `$02`・C `$1E→$4A`。公開済み構造の再利用）は
  `EMPTY`＋`EXTRA_EVENT`（互換側の列が genuine 側にない）。経路差分類のみ
- ハーネス差に注意: genuine は syscard 直接、互換は DEV/PUBLIC loader ROM。
  TABLE 0 は「genuine が TABLE を 640M まで使わない」観測事実であり、
  互換 stub halt の真正化・不要化の根拠ではない

## 5. 再現性・共通／固有（Wave 4確定）

- 媒体ごと再現性: 高（20M×複数・80M・160M・320M・640Mの骨格同一、
  cold/warm の順序・件数・分布一致）
- cold/warm差: step +1・一部entryレジスタのみ。順序・分布に差なし
- 共通起動経路: 3媒体共通の非TABLE boot prefix（約34.3転送/Mstepの定常スピン。
  640Mまで脱出なし）。後続内容・タイトル因果は UNKNOWN
- 媒体固有: 640Mまで検出なし（UNKNOWN）
- タイトルまでに使われるAPI: TABLE 0のため特定なし（UNKNOWN）
- ゲーム開始後に使われるAPI: 未観測（UNKNOWN）
- 高頻度API: TABLE では該当なし
- 起動必須API候補: 本観測からは特定しない（相関と因果を区別。未観測を不要としない）
- エラー・未完了・観測不能: 全 cycles BUDGET＋打切り。エラーhalt なし

## 6. 互換BIOSとの差分（公開 baseline 対照）

- 一致条件の限界: BIOS ROM が異なる（genuine syscard vs 互換 DEV/PUBLIC loader）。
  直接の ABI 差分ではなく経路差分類
- 最初の分岐: 互換は TABLE 到達で停止、genuine は TABLE 到達なし・非TABLE転送のみで BUDGET
- 欠落・余分・順序・回数・復帰差: TABLE 列が存在しないため比較不能（UNKNOWN）。
  互換 TABLE 列は genuine 空列に対する EXTRA_EVENT（差分類のみ）
- スタブ停止位置: genuine 側に stub halt なし
- 次に実装すべき候補: 本観測は既存順位を変更しない（§7）

## 7. 全81 API優先順位（実測反映・暫定維持）

- G（純正受動）: 0/81（640M全区間で TABLE ゼロを ZERO_OBSERVED として記録。
  不要の証拠としない）
- 既存 P0/P1/P1-infra/P2/P4 の割当は維持（実測による昇格・降格なし。
  ABI VERIFIED 0/81不変）。`$4A` P0、`$02/$1D` P1、`$1E` P1-infra、
  `$03/$21/$23/$33` P2-research、他 P4
- 根拠: genuine TABLE 使用が 640M まで未観測のため、真正契約の充足・
  実装着手条件は不変。契約調査（#84・#39・#11 他）の前提を維持
- E/F 契約調査の反映: `$4A`（#84）・`$02`（#11）・`$1D`（#39）・`$1E`・`$03`・
  `$21`・`$23` の公開資料棚卸しを別途正本化（本書と分離）。真正項目は全て UNKNOWN 維持、
  1 API=1 PR 原則、推測による実装可判定なし

## 8. 観測基盤の変更（Wave 2統合検証済み）

- `geargrafx_api_entry_probe.cpp`: 有界全区間集計の追加（record cap維持、
  total/recorded/capacity、table/nontable、hist[81]、coverage、valid window、
  drop理由と停止理由の分離、silent truncation 禁止）。予算上限 200M→2G（有界）
- `geargrafx_table_entry_probe.cpp`: 新設。cap非依存TABLE集計、TABLE_SUMMARY、
  全区間有効宣言、zero/UNOBSERVABLE 区別。予算上限 200M→2G（有界）
- 受動・fail-closed・commercial境界は維持（ゲスト書込み・レジスタ書換・割込み注入なし。
  `assert_commercial_clean` で hex/スタック混入を拒否）
- 検証: host 146件（entry 109＋table 37）＋既存 121件の focused 回帰 PASS、
  合成 real-core 12/12 PASS（上限変更後の build で再確認）
- 記録率: 64/cycle のまま（設計通り）。改善前は超過分が件数のみ、
  改善後は TABLE/非TABLE の全区間内訳が lossless

## 9. タスク・未解決・再現手順・限界

- 独立並列タスク: S-02（#11）・S-1D（#39）・S-4A（#84）・S-1E・S-03・S-2123（契約調査・並列可）、
  O-1/O-2（合成再演・CI配線検討）。C群は契約充足待ち
- 未解決: P1〜P5 COMPLETE、タイトル・ゲーム開始、媒体固有分岐、TABLE API の genuine 使用有無と
  入口/復帰詳細・フラグ・SP/MPR・ネスト・tail call・割込み・エラー経路・CD操作分類・副作用
  （いずれも UNKNOWN）。640M以降の切替え点の有無（未実行・理由付き停止）
- 再現手順（ローカル専用・read-only）: `tools/commercial_media.py` で CUE index 選択→
  単一BIOS（サイズのみ確認）→ `compile_probe` で両 probe を /tmp に build→
  ダミー labels→予算20M〜640M・cap64・commercial で実行→前後 lstat 照合→
  構造集計のみ保存（`./rom/` 書換なし）。TABLE verdict は TABLE_SUMMARY の
  valid＋complete＋sum で判定（先頭windowの有無では判定しない）
- 限界: ダミー labels のため halt 検証なし、entry PC 等のBIOS内部配置は非公開、
  画面観測機構なし（タイトル判定不可）、観測の非干渉性は合成対照の一致と
  cold/warm 再現性による運用確認に留める

## 10. 検証・レビュー（Wave 5）

- 正確性・再現性・証拠と結論の整合・非公開混入の確認は本書の範囲で実施
  （数値PC・名称・ハッシュなし。R2系 raw の runner-echo 行は /tmp 限定・非公開）
- host比較器テスト: `test_api_path_compare` 97件・`test_probe_to_path` 24件 PASS
- focused回帰: 267件 PASS（entry 109＋table 37＋path 97＋probe2path 24）。
  合成 real-core 12/12 PASS。対象SHA `12431d2`（機構変更は未追跡差分としてPR化予定）
- Beam Free: 本セッションで利用可能な Beam 手段がなく BLOCKED（Muse レビューは最小化方針のため、
  代替として独立 evidence-auditor による read-only 単発レビューを実施・結果はPR側に記録）
- MERGE_BLOCKER: なし（マージ自体が Owner 明示承認まで禁止）。
  FOLLOW_UP は #635・#802・#894 および #11・#39・#40・#12・#43・#45・#84 の既存 Issue へ移管
