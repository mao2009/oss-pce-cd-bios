# 純正BIOS受動観測ベースライン（Wave 1–2、匿名3媒体）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・ sector 内容・音声・
セーブ・caller/entry の数値PC・スタック値・RAM内容）は公開物に含めない。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、G5_OBSERVED=false を維持する。

## 1. 基準・条件

- 基準SHA: `12431d2`（origin/main、PR #904統合）。開始HEAD `b6908f1` → 終了HEAD `12431d2`
- branch: `mao2009/ブラックボックステスト-2`（専用worktree、本ファイル以外クリーン）
- 固定版: Geargrafx `b49ae82a`（debugger objects使用）、cc65 `71746c8`（本プローブ compile には未使用）、g++ 13.3.0
- プローブ: `tests/integration/geargrafx_api_entry_probe.cpp` を commercial モードのみで使用
  （C++境界でRAMダンプ抑止、状態ポインタ読取りのみ、ゲスト書込み・レジスタ書換・割込み注入なし）
- ROM: 純正BIOS 1件を read-only 使用（256KiB＋512ヘッダのサイズ確認のみ、名称・ハッシュ非公開）
- 媒体: 同一リポジトリの `./rom/` フォールバック参照、CUE 3件をソート順 index 0/1/2 で選択
  （匿名A/B/Cに対応、対応表はローカル限定）。各 run 前後で CUE/BIN の lstat 照合、変化なし
- labels: ダミー halt 3件のみ（低域・ genuine が64 step保持しない値）、`api_unimplemented` なし
  （stub 未検証のため TABLE 判定は行わず、IN_TABLE の有無のみ記録）
- 予算: 20M steps×3回＋80M steps×1回／媒体。各 invocation が cold＋warm を実行
- 比較器: `tools/probe_to_path.py`＋`tools/api_path_compare.py`（経路比較専用。MATCHをABI等価の証明にしない）
- producer世代（B1/B3・R2-1）: 本書の観測はGen1（#905前の `geargrafx_api_entry_probe`。record-cap-64のみで、超過分は件数計数のみ。TABLE/nontable全区間集計・`TABLE_SUMMARY`・valid window・上限2Gを含まない）。Gen2/Gen3の定義はWave 3正本§1。本書は全区間TABLE主張を行わない（変更なし）。基準SHA `12431d2` はbuild baseであり、観測時点作業ツリーの未追跡差分の有無を問わず純正 `12431d2` ソースとの同一性は主張しない（source identityはunconfirmed。producerのfile SHAsはローカル限定・非公開）
- TABLE判定範囲（B2）: callerはpayload帯（`$3000`–`$DFFF`）→entry `$E000`以上。TABLE該当は `$E000`-`$E0F2` の3byte alignedのみ。`$E0F3`以降・非alignedはTABLE非該当（判定範囲の定義。範囲外の使用の不存在は主張しない）
- 最終命令edge（B1・Gen1・R2-1）: loop-top評価のため、予算到達で終了した最終実行命令の着地PCは未評価（final-instruction drop）。保証されるvalid windowは記録された先頭N件の逐次detailに限定。drop部分のTABLE内訳はUNKNOWNであり、ゼロと仮定しない
- 依存: #905はマージ済み（Gen3成立）。本書はGen1観測のみを扱い、全区間TABLE主張を行わない（変更なし）

## 2. 実行サマリ（Wave 1–2）

- invocation 総数: 12（媒体×4：20M×3＋80M×1）。各 invocation が cold＋warm＝計24 cycles
  （cold 12、warm 12。媒体ごと cold 4／warm 4。20M条件に限れば cold 3／warm 3 で Wave 2要求を満たす）
- 記録 APICALL: 1536件（cycleあたり64件上限）。drop: 27648件（Gen1は超過分を件数計数のみ。TABLE内訳はUNKNOWN。§3参照）。総転送 29184件
  （20M: 702/cycle＝64＋638、80M: 2758/cycle＝64＋2694）
- RUN: 全24 cycles `reason=budget`、`halt_confirmed=false`、HIT 0、PHASE 0（PHASE記録0件＋終了時RUNのscsi/load値の観測範囲に限定。CD進展の不存在の証明ではない）、commercial クリーン
  （`_hex`・スタック値なし）。`git status` クリーン、媒体 unchanged、孤児プロセスなし
- 最大並列度: 3（Wave 1・Wave 2とも3媒体を同時起動。独立実行dir・独立ログ・独立エミュレータ。
  Wave 1壁時間約28秒、Wave 2は rep約28秒×2＋ext約119秒を3並列）
- P0〜P5: 本 watch では全て BUDGET/TRUNCATED。COMPLETE なし。タイトル・ゲーム開始は本プローブで未観測
  （NOT_OBSERVED）。入力操作は未実施（タイトル到達の前提が本 watch で成立せず）

## 3. 観測事実（構造のみ）

- TABLE 該当（`$E000-$E0F2` 3byte aligned）: **記録された先頭windowのみで 0件／1536記録**。drop 27648件分のTABLE内訳は **UNKNOWN**（Gen1は超過分をTABLE判定せず件数のみ計数のため、総転送29184件に対するTABLE主張は行わない。ゼロの仮定禁止）。
  slot 0は非TABLE時のプレースホルダであり `$00` 観測と扱わない。81 API中の記録window内テーブル観測数は 0/81
- 非TABLE転送: 呼出し元は単一4K帯に集中（PUBLICロード範囲内）、入口は17種、最多1種が約73%
  （具体PCはBIOS内部配置のため非公開・ローカル限定。件数・分布のみ公開）
- `sp_delta`: cycleあたり delta3=47、delta2=16、delta254=1（cold/warm同一）。
  `stack_check`: MATCH=16、MISMATCH=48（MPR1前提の内部判定。正常・異常の判定はしない）
- MPR/IDR/IRR: cold/warm一致（先頭window）。caller Y/P等の一部 entry レジスタにのみ run間 volatility
  （rep間で2〜6件、slot・delta・step・caller/entry・MPRは不変）
- steps: 記録windowは早期（20M・80Mとも先頭64件の step 骨格が同一）。80Mでも先頭window不変、
  drop のみ 638→2694に増加（打切り深度の証拠。後続windowの内容は未観測）
- 媒体間: 記録された先頭windowの範囲では、3媒体の APICALL 骨格（step・caller帯・entry分布・slot・delta・stack）が全 suffix で一致
  （wave1・rep2・rep3・ext80のいずれも cross-medium identical、記録detailの一致の観測）。非TABLE転送の媒体固有差異の不存在は主張しない（drop部分は未観測・全区間集計なしのため対象外）
- cold/warm: slot・entry分布・delta・件数は一致。step は+1ずれ、一部レジスタ差あり。
  構造的順序の再現性は高い（特定レジスタの一致までは主張しない）

## 4. 比較器の適用（経路比較専用）

- 変換: genuine の記録先頭windowのテーブルイベント列は空（`events_from_probe([])`）。terminal は EMPTY
  （空列に BUDGET/TRUNCATED を宣言すると比較器が CORRUPT で拒否する。RAW の BUDGET と混同しない）
- 同一条件の空 vs 空（SAME_BIOS_REPRODUCIBILITY）は `EMPTY`（差分なし）。ABI等価の証明ではない
- genuine空（記録先頭windowの空列） vs 互換 baseline（例: A `$1E→$1D`、B `$02`、C `$1E→$4A`。公開済み構造要約の再利用）は
  `EMPTY`＋`EXTRA_EVENT` 差分（互換側の2件等が genuine 側にない）。経路差分類のみであり、
  復帰状態・ABI契約の比較ではない。ハーネス差（genuine syscard直接 vs 互換 DEV/PUBLIC loader ROM）に注意

## 5. 再現性・共通／固有（Wave 4）

- 媒体ごと再現性: 高（20M×3の骨格同一、cold/warmの順序・件数・分布一致。レジスタ一部 volatility を除く）
- cold/warm差: step +1・一部 entry レジスタのみ。順序・分布に差なし
- 共通起動経路: 記録先頭64件の範囲で3媒体共通の非TABLE boot prefix（先頭64件の順序・分布一致のみ確定。702/cycle＠20M・2758/cycle＠80Mは分類不明分込みの総転送であり、非TABLE総数でも共通経路の長さでもない。後続内容・タイトル因果は UNKNOWN）
- 媒体固有: 記録された先頭windowの範囲で媒体固有のTABLE分岐の検出なし。非TABLE転送の媒体固有差異の不存在は主張しない（UNKNOWN。後続 window 未観測・drop部分未観測のため固有なしと断定しない）
- タイトルまでに使われるAPI: TABLE 0件のため特定なし（UNKNOWN）
- ゲーム開始後に使われるAPI: 未観測（UNKNOWN）
- 高頻度API: TABLE では該当なし。非TABLE最多入口が約73%（内部配置のためAPI候補としない）
- 起動必須API候補: 本観測からは特定しない（相関と因果を区別。未観測を不要としない）
- エラー・未完了・観測不能: 全 cycles BUDGET＋TRUNCATED（打切り）。ERROR halt なし。
  再現性不足のAPI: TABLE 観測自体がないため該当なし

## 6. 互換BIOSとの差分（Wave 5、公開 baseline 対照）

- 一致条件の限界: 媒体は同一3件・固定コア・cold/warm・予算・観測方式（commercial）が一致するが、
  BIOS ROM が異なる（genuine syscard vs 互換 DEV/PUBLIC loader）。直接の ABI 差分ではなく経路差分類とする
- 最初の分岐: 互換 baseline は TABLE 到達（A `$1E→$1D`、B `$02`、C `$1E→$4A`）で停止分類
  `API_ENTRY_CONFIRMED`／`STUB_HALT`。genuine は記録先頭windowのテーブルイベント列が空（EMPTY）のため比較器入力なし、記録内の非TABLE転送のみで BUDGET（drop分のTABLE内訳はUNKNOWN）
- 欠落API: genuine 側に記録window内の TABLE 呼出しの記録がないため、互換の `$02/$1D/$1E/$4A` に対応する genuine 呼出しは本 watch で未観測
- 余分: 互換 TABLE 列は genuine 記録空列に対する EXTRA_EVENT（比較器の差分類。ABI の過剰・不足の証明ではない）
- 順序・回数・復帰差: 記録・集計の範囲でTABLE列が得られないため比較不能（UNKNOWN）。記録された先頭window内の非TABLE回数は上記の通り（drop部分のTABLE内訳はUNKNOWN）
- スタブ停止位置: genuine 側に stub halt なし（ダミー labels のため halt 確認自体が対象外）
- 次に実装すべき候補: 本観測は既存順位（`$4A`→`$1D`→`$02`）を変更しない。真正の TABLE 使用が未観測のため、
  契約調査（#84・#39・#11）の前提は維持し、実装着手条件は充足されない

## 7. 全81 API優先順位（Wave 6、暫定更新なし）

- G（純正受動）: 0/81（記録window内のTABLE 観測なし。drop分はUNKNOWN。本観測は G の空観測として記録し、不要の証拠としない）
- 既存 P0/P1/P1-infra/P2/P4 の割当は維持（実測による昇格・降格なし。ABI VERIFIED 0/81不変）
- `$4A` P0、`$02/$1D` P1、`$1E` P1-infra、`$03/$21/$23/$33` P2-research、その他 P4 のまま
- 根拠: genuine TABLE 使用が本 watch で未観測のため、真正契約の充足・実装着手条件は不変。
  非TABLE prefix の存在は優先順位の根拠にしない（内部配置の推測を禁止）
- 次の調査方針: 後続 window（drop 638→2694分以降）の取得方式の検討、TABLE watch との併用可否の検討、
  タイトル到達には別途の観測設計が必要（本PRの範囲外・FOLLOW_UP）

## 8. タスク・未解決・再現手順・限界

- 独立並列タスク: S-02（#11）、S-1D（#39）、S-4A（#84）、S-1E、S-03、S-2123（いずれも契約調査・並列可）、
  O-1/O-2（合成再演・CI配線検討）。O-3は本観測で boot prefix のみ PARTIAL、C-群は契約充足待ち
- 未解決: P1〜P5 COMPLETE、タイトル・ゲーム開始、媒体固有分岐、TABLE API の genuine 使用有無・入口/復帰レジスタ・
  フラグ・SP/MPR・ネスト・tail call・割込み・エラー経路・CD操作分類・副作用（いずれも UNKNOWN）
- 再現手順（ローカル専用・read-only）: 本worktreeで `tools/commercial_media.py` により CUE index 選択→
  単一BIOS（サイズのみ確認）→ `compile_probe` で `geargrafx_api_entry_probe.cpp` を /tmp に build→
  ダミー labels→予算20M/80M・cap64・commercial で実行→前後 lstat 照合→構造集計のみ保存（`./rom/` 書換なし）
- 限界: cap64による打切り（後続 window 未観測）、drop部分TABLE内訳UNKNOWN、最終命令edge未評価、ダミー labels のため halt 検証なし、
  entry PC 等のBIOS内部配置は非公開、観測が動作を変えないことの証明は合成対照の一致と cold/warm 再現性による運用確認に留める

## 9. 検証・レビュー（Wave 8）

- 正確性・再現性・証拠と結論の整合・非公開混入の確認は本書の範囲で実施（数値PC・名称・ハッシュなし）
- host比較器テスト: `test_api_path_compare` 97件・`test_probe_to_path` 24件 PASS（SHA `12431d2`）
- Required CI・安全ゲート: 変更なし（本worktreeクリーン、本ファイル未追跡。ALLOW/DENY緩和なし、根拠なき昇格なし）
- 独立 Beam Free レビュー: 本セッションで利用可能な Beam 手段がなく BLOCKED（Muse レビューは起動せず）
- MERGE_BLOCKER: なし（マージ自体が Owner 明示承認まで禁止）。FOLLOW_UP は #635・#802・#894 および
  #11・#39・#84 の既存 Issue へ移管し、重複起票しない
