# Issue #39: $1D BM_FILES ABI contract ledger

- 対象: System Card candidate slot `$1D` / candidate entry `$E057` / candidate name `BM_FILES` (Issue #39)
- 状態: **契約 UNKNOWN。真正動作の再現根拠なし。判定 `BLOCKED_ABI`。実装なし。実行なし。**
  `release_eligible=false`。真正 ABI 0/81 未検証、参照 JSR 0/81、owner 承認 DEV_CALLABLE 0 を変えない。
- G5 文脈: 商用媒体 A の最初の停止鎖 `$1E → $1D`（compat-structural OBSERVED のみ。真正 `$1D` callee は UNOBSERVED）。
- 本書は呼出側（caller）の公開ソースの行番号とハッシュだけを引用する。純正 BIOS のバイト・逆アセンブル・商用媒体・参照 BIOS は扱わない。`./rom/` には触れていない。

## 0. 判定ラベル

`CONFIRMED-by-source` / `HYPOTHESIS` / `UNKNOWN` / `NOT_RUN` / `PROJECT-INVENTED` / `SIMULATED_NEXT_API`（`docs/38-bm-delete-contract.md` §0 と同じ語彙）。

## 1. 契約/依存関係テーブル

| ID | 項目 | 事実（出典） | 判定 |
| --- | --- | --- | --- |
| D01 | 候補入口 | 呼出側は `bm_files = $00:E057, FUNC` と等号定義（`huc:pcengine.inc` L499、`docs/38-bm-delete-contract.md` R05） | CONFIRMED-by-source（呼出側の等号） |
| D02 | 名前と入口の対応 | `BM_FILES` の名前は `pcengine.inc` L499 と `hugo:bios.c` L65-70 のセレクタラベルで一致するが、呼出先の同一性は未検証 | HYPOTHESIS |
| D03 | 呼出側ラッパー | `hucc-systemcard.asm` に `_bm_files` ラッパーは無い（`grep` 一致なし、`docs/38-bm-delete-contract.md` R05 CONFIRMED-by-source）。DELETE/FREE/FORMAT にはラッパーがある | CONFIRMED-by-source（不在の事実） |
| D04 | Hugo HLE | `handle_bios()` の `switch` に `BM_FILES` の `case` が無い。`BM_FREE` のみ実装（`docs/38-bm-delete-contract.md` S7） | CONFIRMED-by-source（不在の事実。挙動の根拠ではない） |
| D05 | Zeograd | `BM_FILES` は bare heading（IN/OUT なし）（`docs/38-bm-delete-blocker-20261127.md`） | CONFIRMED-by-source（名前/スロットのみ。I/O 証拠ゼロ） |
| D06 | 入力 | 公開ソースに記述なし（ラッパー不在のため呼出側の入力規約も不明） | UNKNOWN |
| D07 | 戻り値（列挙結果の置き場所・終端条件） | 公開ソースに記述なし | UNKNOWN |
| D08 | レジスタ/スタック/MPR/work RAM/フラグ/IRQ の保存破壊 | 公開ソースに記述なし | UNKNOWN |
| D09 | 副作用（BRAM 読取りのみか、書込み・ロック解除の有無） | 公開ソースに記述なし。列挙は読み取り主体と推定されるが未確認 | HYPOTHESIS（呼出先の副作用は UNKNOWN） |
| D10 | エラー集合・不正入力 | 公開ソースに記述なし | UNKNOWN |
| D11 | 終了条件（ファイル数 0、ディレクトリ終端、容量上限） | 公開ソースに記述なし | UNKNOWN |
| D12 | 兄弟 API 依存 | BM_FORMAT/BM_FREE/BM_READ/BM_WRITE/BM_DELETE と同一 BRAM 形式を共有する可能性はあるが、BIOS 内部の共有は UNKNOWN（`docs/38-bm-delete-contract.md` §4） | UNKNOWN |
| D13 | $1E との関係 | 商用媒体 A で `$1E → $1D` 停止鎖の直接原因。`$1E` は DEV `EX_GETVER` の project-defined 復帰であり真正 ABI ではない | compat-structural OBSERVED（真正 callee UNOBSERVED） |
| D14 | $4A との関係 | `$4A` は BLOCKED_ABI のまま。`$1E → $4A` 鎖と並行して扱う | UNKNOWN / BLOCKED_ABI |
| D15 | $02 との関係 | `$02` は P1。`$1D` の契約確定後に評価する（`docs/blackbox-priorities-81.md`） | 依存順序（契約調査） |

## 2. 実装可能部分（今すぐ安全にできる）

- 呼出側台帳の維持（D01-D05 の CONFIRMED-by-source 事実）。
- host guard テスト（BLOCKED_ABI 維持、spec 未昇格、override 未作成、JSR gate 未登録）。
- 合成 in-memory 列挙 oracle（PROJECT-INVENTED、実 BRAM/MMIO には触れない）による read-only / fault-injection の枠組み検証。
- サニタイズ済み構造観測の記録（媒体 A の `$1E → $1D` 停止鎖）。

## 3. genuine 観測待ち部分（未実装のまま維持）

- `$E057` callee の入出力・保存破壊・副作用・終端条件・エラー集合。
- 実 System Card / 実 BRAM 形式の確定。
- `$1D` を使う genuine 呼出しの観測（現在 0/3）。
- JSR 実行ゲートの有効化。

## 4. 合成エビデンス

- 本レーンでは実コア・実媒体を実行していない（NOT_RUN）。
- 既存の compat-structural 観測（`docs/g5-commercial-three-media-baseline.md` §4.3）は構造のみであり、`$1D` callee の証拠ではない。

## 5. 残存 BLOCKED_ABI / EVIDENCE と解除条件

- 状態: `BLOCKED_ABI`。`release_eligible=false`。
- 解除条件:
  1. `$E057` の呼出先仕様を示す第 2 の独立した公開根拠の取得（HuCC ラッパー以外）。
  2. 人間による `$E057` JSR 安全ゲート判断の記録（現状 BLOCKED 維持）。
  3. 読取り専用の opt-in genuine 観測（書込み・フォーマット・削除・実ユーザー保存は対象外）。
  4. 上記後に限り、合成 oracle と genuine 観測の照合を実施する。

## 6. 禁止事項の遵守

- 純正 BIOS のバイト、逆アセンブル、市販データは載せていない。
- `spec/api_contracts.json`、`spec/api_slots.json`、`spec/dev_implementations.json`、Makefile、ジャンプテーブル、共有ビルド設定は変更していない。
- `$1D` を wiring していない（`src/overrides/slot_1D.s` は作成していない）。

## 7. Round 44: 準備したものと、まだ承認が要るもの

状態は変えない: 契約は UNKNOWN、`BLOCKED_ABI`、`release_eligible=false`、実装なし、実行なし。
以下はすべてホスト側の準備であり、`$1D` callee の証拠ではない。

- 合成 in-memory 列挙 oracle（PROJECT-INVENTED）: `tools/refobs/slots/slot_1d.py` に
  `SyntheticBram`、`SyntheticFileEntry`、`enumerate_files` を追加した。実 BRAM/MMIO には触れない。
  `tests/host/test_refobs_slot_1d.py` が、列挙順（挿入順）、終端（`END_OF_LIST`）、空 BRAM、
  容量上限（`CAPACITY_LIMIT` と保存容量の拒否）、読み取り専用（snapshot 不変）、
  障害注入（`SyntheticEnumerationFault`、部分結果なし）を試す。
  これは `$1D` の ABI を記述しない。列挙順・終端条件・容量上限・障害時の振る舞いは UNKNOWN のままである。
- 真正観測の準備記録: `tools/refobs/observation_plan.py` の `SlotPlan`（`slot-1d`）に、entry state（HYPOTHESIS）、
  観測項目（レジスタ、フラグ、作業 RAM、MPR、スタック、戻り）、MMIO 許可リスト（空）、
  禁止範囲（`$1802-$1804`、`$1402-$1403`）、承認後の正確なコマンドを記録した。
  `validate_slot_plan` は構造だけを検証し、`dry_run_slot_plan` は
  `GENUINE_EXECUTION_DISABLED` / `NO_APPROVED_EXECUTOR` で拒否する（期待される PASS、実行なし）。
- `src/overrides/slot_1D.s` は作成していない。JSR ゲートは BLOCKED、permit は NOT_ISSUED のままである。

まだオーナー承認が必要なもの: 実 System Card ROM、使い捨て BRAM イメージ、承認済みエグゼキュータ、
JSR ゲートの ALLOWED 化、MMIO pre-block（#173）、permit の発行、読取り専用 genuine 観測の承認。
