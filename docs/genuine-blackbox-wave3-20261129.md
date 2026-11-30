# 純正BIOS受動観測正本 Wave 3（匿名3媒体・長時間・TABLE全区間）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
caller/entryの数値PC・スタック値・RAM内容）は公開物に含めない。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、G5_OBSERVED=false を維持する。

前回正本 `docs/genuine-blackbox-wave1-2-20261129.md`（PARTIAL boot prefix、
12 invocations・TABLE先頭windowのみ）を破棄せず、本書が後続区間へ拡張する。
注: 本書の全区間TABLE値はCONDITIONAL（§1）。確定の主張は記録window（先頭64件）の 0/64 に限定される。
producer世代（§1・R2-1）: Gen1＝detail-capのみ（旧B。drop分TABLE UNKNOWN）、Gen2＝cap非依存集計だが
final drain前（R・E640。集計済み範囲と未評価terminalを分離して保存）、Gen3＝#905マージ済み
drain-fix producer（定義された実行範囲をexact-once集計。本書にGen3 runは含まれない）。
旧run（Gen1/Gen2）の最終実行命令の着地は未評価のため、旧ゼロ件数が全区間ZERO_OBSERVEDへ
昇格することはない（再現: 旧loop-topのbudget最終命令がeligible TABLEへ着地するケース。#905のRED→GREENで実証）。
全区間ZEROの解除条件は、固定済みGen3 producerによる対象matrixの再観測（またはterminalを
確定できる同等の既存証拠）＋identity/条件/validity/complete/件数整合の確認であり、新旧混在の
合算による主張を禁ずる。C suite完了・CI greenはproducer機構契約の検証であって旧値の遡及確定ではない。
R/E640の保存値は限定保証のまま維持し（削除しない）、640M再観測は本PRの受入条件としない
（再観測の正式管理はFOLLOW_UP: #635・#802・#894。#908はprobe follow-upであり再観測を含まない。
Gen3再観測の追跡は #635 に正式移管済み: https://github.com/mao2009/oss-pce-cd-bios/issues/635#issuecomment-7258130198）。
Wave 2追補: #905はマージ済み（B1 exact-once drain＋B2 (β) consumer rule:
ZERO_OBSERVED iff valid && complete-lossless && table_total==0。halt/reason/detail打切りはTABLE件数に無影響）。
host 408件＋合成real-core 12/12 PASSは機構契約の検証であり、旧run terminalの遡及確定ではない。

## 1. 基準・条件

- 基準SHA: `12431d2`（origin/main、PR #904統合）。本セッション開始HEAD＝終了HEAD＝`12431d2`。ただし下記producerの通り、観測値は純正 `12431d2` ソース単体の主張ではない（B3）
- producer世代（B1/B3・R2-1）: 本書のrunはGen1/Gen2のみ。Gen3 runは含まない
  - Gen1＝detail-capのみ（旧producer B: 20/80/160M api行。record-cap-64の逐次detailのみで、超過分は件数計数のみ。TABLE/nontable全区間集計・`TABLE_SUMMARY`・valid window・上限2Gを含まない。drop分TABLE UNKNOWN）
  - Gen2＝cap非依存集計だがfinal drain前（新producer R: 20M api/table・320M api/table、E640: 640M table。`table_total`/`nontable_total`・`table_hist[81]`・`TABLE_SUMMARY`・`detector_valid_over_full_range`を集計するが、loop-top評価のためbudget到達で終了した最終実行命令の着地は未評価。集計済み範囲の値と未評価terminalは分離して保存し、R/E640をdrain-fix測定として扱わない）
  - Gen3＝#905マージ済みdrain-fix producer（loop-top評価＋終了時exact-once drain。定義された実行範囲をlossless集計。B1 drain＋B2 (β)規則: ZERO_OBSERVED iff valid && complete-lossless && table_total==0。halt/reason/detail打切りはTABLE件数に無影響。本書のrunはGen3で再観測されていない）
  - Gen1/Gen2の旧観測producerはいずれも `12431d2` ＋観測時点の未追跡差分であり、純正 `12431d2` ソースとの同一性は主張しない（source identityはunconfirmed。producerのfile SHAs・build条件の詳細はローカル限定・非公開）。世代間・pre/post-fix runは混在させない（合算による観測主張の禁止。§2参照）
- 保証されるvalid window（B1・R2-1）: (a) 逐次先頭N件のdetail（record-cap-64、seq/record_index、valid window `[0,64)`。全世代で無条件に保証。本書の確定主張はこの範囲の 0/64 に限定）＋ (b) Gen2の全区間集計（`table_total`/`nontable_total`・`table_hist[81]`・`TABLE_SUMMARY`・`detector_valid_over_full_range`）。(b)は集計済み範囲（terminal除外）に限定されるCONDITIONAL_ZEROであり、確定のZERO_OBSERVEDとは区別する（(β)規則: budget停止・detail打切りはTABLE件数に無影響。ただし旧runの最終1転送は未評価のため対象外）。旧ゼロ件数が全区間ZERO_OBSERVEDへ昇格することはなく、**#905マージ・C suite完了・CI greenによる遡及確定を禁ずる**。全区間ZEROの解除はGen3再観測条件（冒頭）による
- 最終命令edge（B1・R2-1）: Gen1/Gen2はloop-top評価のため、予算到達で終了した最終実行命令の着地は未評価（final-instruction drop。terminal edgeはvalid window外・集計範囲外）。Gen3（#905マージ済み）は終了時exact-once drainで当該着地を集計するが、本書のrunはGen3で再観測されていないため、旧runのterminalはUNKNOWNのまま保存される（遡及確定の禁止）
- TABLE判定範囲（B2）: callerはpayload帯（`$3000`–`$DFFF`。PUBLICロード範囲）→entry `$E000`以上。TABLE該当は `$E000`-`$E0F2` の3byte alignedのみ（slot 0–80）。`$E0F3`以降・非alignedはTABLE非該当（判定範囲の定義。範囲外の使用の不存在は主張しない）
- 依存（B1/B3・R2-1）: #905はマージ済み。ただしマージはGen3 producer機構の成立であって、本書の旧run（Gen1/Gen2）terminalの遡及確定ではない（host 408＋合成real-core 12/12 PASS・C suite・CI greenはいずれも機構契約の検証）。本書の全区間TABLE値はGen2集計範囲（terminal除外）のCONDITIONAL_ZEROに限定し、記録window（先頭64件）0/64の確定主張と区別する
- branch: `mao2009/ブラックボックステスト-2`（本書は別途正本PRへ集約予定。マージはOwner承認待ち）
- 固定版: Geargrafx `b49ae82a`、cc65 `71746c8`、g++ 13.3.0
- プローブ（いずれも commercial モードのみ、C++境界ダンプ抑止、受動読取りのみ。本書実行時点はGen2相当＝drain前。Gen3 drain-fixは #905 マージ後に成立。本書runの再観測なし→§2の全区間値は集計範囲限定CONDITIONAL）:
  - `tests/integration/geargrafx_api_entry_probe.cpp`（Agent A相当の改良: record cap維持＋
    `apicall_total/recorded/capacity`、`table_total/nontable_total`、`table_hist[81]`、
    `coverage`、`valid window`、drop理由と停止理由の分離。予算上限 200M→2G）
  - `tests/integration/geargrafx_table_entry_probe.cpp`（Agent C相当の新設:
    cap非依存TABLE集計 `table_counts[81]`、JSR/JMP/confirmed内訳、TABLE_SUMMARY、
    `detector_valid_over_full_range`、zero/UNOBSERVABLE区別。予算上限 200M→2G）
- ROM: 純正BIOS 1件 read-only（256KiB＋512ヘッダのサイズ確認のみ）
- 媒体: 同一リポジトリ `./rom/` フォールバック参照、CUE 3件ソート順 index 0/1/2
  （対応表はローカル限定）。各run前後で CUE/BIN の lstat 照合、変化なし
- labels: ダミーhalt 3件のみ、`api_unimplemented` なし
- 比較器: `tools/probe_to_path.py`＋`tools/api_path_compare.py`（経路比較専用。
  MATCHをABI等価の証明にしない。空TABLE列は terminal EMPTY）

## 2. 実行サマリ（Wave 3・今セッション実測分）

| 媒体 | 予算 | probe | producer | wall | rec/cycle | drop/cycle | total/cycle | TABLE主張（B1・R2-1世代別） | reason | PHASE/HIT |
|---|---|---|---|---|---|---|---|---|---|---|
| 0/1/2 | 20M | api | Gen1（B） | 約28秒 | 64 | 638 | 702 | 記録0/64のみ（drop分UNKNOWN） | budget | 0/0 |
| 0/1/2 | 20M | api/table | Gen2（R・drain前） | 約28秒 | 64 | 638 | 702 | 記録0/64＋集計範囲0（terminal除外・CONDITIONAL_ZERO） | budget | 0/0 |
| 0/1/2 | 80M | api | Gen1（B）のみ | 約112秒 | 64 | 2694 | 2758 | 記録0/64のみ（drop分UNKNOWN） | budget | 0/0 |
| 0/1/2 | 160M | api | Gen1（B）のみ | 約224秒 | 64 | 5435 | 5499 | 記録0/64のみ（drop分UNKNOWN） | budget | 0/0 |
| 0/1/2 | 320M | api/table | Gen2（R・drain前） | 約456秒 | 64 | 10918 | 10982 | 記録0/64＋集計範囲0（terminal除外・CONDITIONAL_ZERO） | budget | 0/0 |
| 0/1/2 | 640M | table | Gen2（E640・drain前） | 約922秒 | 64 | 21883 | 21947 | 記録0/64＋集計範囲0（terminal除外・CONDITIONAL_ZERO） | budget | 0/0 |

- 今セッション invocation 総数: 24（Gen1 B: 9、Gen2 R: 12＋E640: 3）。全て cold＋warm＝48 cycles。BはGen1（20/80/160M・apiのみ）、R・E640はGen2＝drain前（20M api/table・320M api/table・640M table）。Gen3 runはなし
- producer別内訳（B3・R2-1。世代間・pre/post-fix混在禁止のため合算による観測主張は行わない）:
  - Gen1（B: 9 invocations＝18 cycles）: 記録 1152件、drop 52602件、総転送 53754件（per-cycle値はB-0 rawで直接確認。20M 702・80M 2758・160M 5499。3媒体の記録detail骨格一致は既存観測の範囲）
  - Gen2＝drain前（R＋E640: 15 invocations＝30 cycles）: 記録 1920件、drop 269970件、総転送 271890件（20M 12 cycles×702＝8424、320M 12 cycles×10982＝131784、640M 6 cycles×21947＝131682。per-cycle値は3媒体のrawで確認）。集計値は集計範囲（terminal除外）のCONDITIONAL_ZEROであり、drain-fix測定として扱わない
  - 前回（wave1-2・Gen1）との通算合算は行わない（producer混在のため。比較はper-cycle値の一致に留める）
- 記録率: cap64の設計通り per-cycle 64/total（20M 64/702、80M 64/2758、160M 64/5499、320M 64/10982、640M 64/21947）。Gen2のTABLE/非TABLE全区間内訳は集計範囲（terminal除外）のCONDITIONAL_ZERO（§1参照）。drain-fix測定として扱わない
- 実行budget単位: エミュレーション step 数（命令単発 stepping）。80M約112秒・
  320M約456秒・640M約922秒。総転送数は実行予算に概ね比例（平均約34.3件/Mstep）。転送率の一致は定常スピン・同一経路の証明ではなく、window外の経路・周期変化は未確定（定常スピンは仮説として残し、確定事実としない）
- 最大並列度: 3（媒体並列。独立実行dir・独立ログ・独立エミュレータ。負荷約4.3/12Tで安定）
- 予算上限拡張の検証（上限のみが対象）: 旧上限（200M）で320M要求を拒否（exit 2即時）→新上限（2G。Gen2相当）で実行可能（exit 0・budget）。証明対象は予算上限拡張のみであり、終端集計の正しさは証明しない。上限は依然有界（2G、timeout が operative bound）
- 最終命令edgeの検証（上限検証とは独立）: 旧loop-top producerはbudget最終着地を集計しない。#905のexactly-once drainによる修正は、実producer境界テスト（tests/integration/test_producer_boundary_realcore.py の BudgetFinalTableTests: test_single_jsr_final_counted・test_slot80_final_counted_post_cap・test_budget1_final_counted_flow_model、および BudgetFinalNonTableTests）で RED（旧producer: 最終転送未計数）→GREEN（修正producer: exactly-once計数）を実証。旧ゼロ件数の遡及確定は禁ずる（R2-1）。Gen1/Gen2の旧観測をGen3の検証によって遡及確定してはならない
- 640M超は未実行。20M→640M（32倍）でPHASE/HIT/TABLE検出の範囲に進展イベントなしのため、
  無制限延長ではなく観測方法の検討へ切替え（理由付き停止。COMPLETE化しない）

## 3. 観測事実（構造のみ）

- TABLE 該当（`$E000-$E0F2` 3byte aligned。判定範囲は§1の通り）:
  - (a) 記録detail（無条件に保証されるvalid window `[0,64)`）: **0件／64記録 per cycle**（全予算・cold/warm・3媒体共通。slotは全て非TABLEプレースホルダ0）。80M・160M行のTABLE主張はこの範囲に限定し、drop分（2694・5435/cycle）のTABLE内訳は **UNKNOWN**（Gen1のため。ゼロの仮定禁止）
  - (b) 全区間集計（Gen2行＝20M・320M・640Mのみ。**集計範囲限定CONDITIONAL_ZERO・terminal除外・R2-1**）: `table_hist[81]` 全要素ゼロ、JSR/JMP/confirmed内訳ゼロ、`detector_valid_over_full_range=true`、`table_complete=true`、TABLE/nontable合計が総転送と一致（20M 0/702、320M 0/10982、640M 0/21947、per cycle・cold/warm・3媒体共通）。いずれもdrain前の集計であり、最終実行命令の1転送を含まない。旧ゼロ件数が全区間ZERO_OBSERVEDへ昇格することはなく（遡及確定の禁止）、R/E640をdrain-fix測定として扱わない
- 非TABLE転送・記録detail（B2・先頭64件の範囲の主張。全区間集計はTABLE/nontable件数のみで順序・分布を含まない）: 呼出し元は単一4K帯（PUBLICロード範囲内）に集中、入口17種、
  最多約73%。記録detailの骨格（step・呼出し元帯・入口分布・sp_delta・stack）はcold/warm・媒体・予算間で一致（stepのみ cold/warm で+1ずれ、一部entryレジスタに
  run間 volatility 数件）。具体PCはBIOS内部配置のため非公開・ローカル限定。`sp_delta`: cycleあたり delta3=47、delta2=16、delta254=1（全条件同一）。
  `stack_check`: MATCH=16／MISMATCH=48（MPR1前提の内部判定。正常・異常の判定はしない）。初回転送 step 44（cold）／45（warm）で全 run 一致。先頭64件の最終stepは約1372962（cold）／1372963（warm）で全条件同一
- SCSI/PHASE（B2・PHASE記録＋終了時観測の範囲に限定）: 全 cycles で PHASE イベント 0、終了時 `scsi_phase 0`、
  `load_sector 0`、`load_count 0`。上記範囲では640M step までCD進展の記録なし。CDアクセスの進展の不存在の証明ではない
- P0〜P5: 本 watch では全て BUDGET/TRUNCATED。COMPLETE なし
- タイトル画面・ゲーム開始: NOT_OBSERVED（画面・外部状態の許可証拠なし。
  budget終了・CD・API発生を到達証明にしない）
- 媒体間（B2）: 記録detailの骨格は全予算・全 probe で3媒体一致（一致の観測）。全区間集計ではTABLE(0)/nontable合計の一致を3媒体で確認（Gen2行のみ・集計範囲・terminal除外）。いずれも媒体固有の非TABLE分岐の不存在の証明ではない。媒体固有分岐のTABLE検出は640Mまでなし
  （UNKNOWN。後続の切替え点が存在しないことの証明ではない）
- 入力操作: 未実施（タイトル到達の前提が成立せず。許可コントローラ入力の行使なし）

## 4. 比較器の適用（経路比較専用）

- genuine の記録先頭windowのテーブルイベント列は空（terminal EMPTY。空列に BUDGET/TRUNCATED を
  宣言すると CORRUPT 拒否。RAW の BUDGET と混同しない）
- 空 vs 空（SAME_BIOS）は `EMPTY`（差分なし）。ABI等価の証明ではない
- genuine空（記録先頭windowの空列） vs 互換 baseline（A `$1E→$1D`・B `$02`・C `$1E→$4A`。公開済み構造の再利用）は
  `EMPTY`＋`EXTRA_EVENT`（互換側の列が genuine 側にない）。経路差分類のみ
- ハーネス差に注意: genuine は syscard 直接、互換は DEV/PUBLIC loader ROM。
  TABLE 0 は判定範囲内（§1。caller帯・`$E000`-`$E0F2` aligned）における640Mまでの未検出の観測であり
  （記録0/64確定＋Gen2集計分は集計範囲限定CONDITIONAL_ZERO・terminal除外。R2-1）、
  「genuine が TABLE を一切使わない」の証明ではない。互換 stub halt の真正化・不要化の根拠ではない

## 5. 再現性・共通／固有（Wave 4確定）

- 媒体ごと再現性: 高（記録detailの骨格同一。20M×複数・80M・160M・320M・640Mの先頭window、
  cold/warm の順序・件数・分布一致。全区間集計の一致はGen2行のTABLE/nontable合計（集計範囲・terminal除外）の範囲）
- cold/warm差: step +1・一部entryレジスタのみ。順序・分布に差なし
- 共通起動経路: 記録先頭windowの範囲で3媒体共通の非TABLE boot prefix（先頭64件の順序・分布一致のみ確定。総転送数702〜21947/cycleは分類不明分込みの総数であり、非TABLE総数でも共通経路の長さでもない）。総転送数は予算に概ね比例するが、全区間の同一経路・定常スピンの確定ではない（仮説）。判定範囲内のTABLE・PHASE・HITの検出なし（記録＋集計範囲。CD進展・タイトル因果の証明ではない）。後続内容・タイトル因果は UNKNOWN
- 媒体固有: TABLE検出は640Mまでなし（UNKNOWN）。非TABLE転送の媒体固有差異の不存在は主張しない
- タイトルまでに使われるAPI: 記録＋Gen2集計範囲（terminal除外）でTABLE検出がないため特定なし（UNKNOWN）
- ゲーム開始後に使われるAPI: 未観測（UNKNOWN）
- 高頻度API: TABLE では該当なし
- 起動必須API候補: 本観測からは特定しない（相関と因果を区別。未観測を不要としない）
- エラー・未完了・観測不能: 全 cycles BUDGET＋打切り。エラーhalt なし

## 6. 互換BIOSとの差分（公開 baseline 対照）

- 一致条件の限界: BIOS ROM が異なる（genuine syscard vs 互換 DEV/PUBLIC loader）。
  直接の ABI 差分ではなく経路差分類
- 最初の分岐: 互換は TABLE 到達で停止、genuine は判定範囲内のTABLE到達の記録・集計なし（記録0/64。Gen2集計分は集計範囲限定CONDITIONAL_ZERO・terminal除外）。記録＋集計範囲（terminal除外）内の非TABLE転送のみで BUDGET（範囲外・terminal着地の内訳はUNKNOWN）
- 欠落・余分・順序・回数・復帰差: 記録・集計の範囲でTABLE列が得られないため比較不能（UNKNOWN）。
  互換 TABLE 列は genuine 記録空列に対する EXTRA_EVENT（差分類のみ）
- スタブ停止位置: genuine 側に stub halt なし
- 次に実装すべき候補: 本観測は既存順位を変更しない（§7）

## 7. 全81 API優先順位（実測反映・暫定維持）

- G（純正受動）: 0/81（記録detail 0/64 per cycle＋Gen2集計ゼロは集計範囲限定CONDITIONAL_ZERO・terminal除外・R2-1。
  不要の証拠としない）
- 既存 P0/P1/P1-infra/P2/P4 の割当は維持（実測による昇格・降格なし。
  ABI VERIFIED 0/81不変）。`$4A` P0、`$02/$1D` P1、`$1E` P1-infra、
  `$03/$21/$23/$33` P2-research、他 P4
- 根拠: genuine TABLE 使用が判定範囲内で640Mまで未検出のため（記録確定＋Gen2集計分は集計範囲限定CONDITIONAL_ZERO・terminal除外）、真正契約の充足・
  実装着手条件は不変。契約調査（#84・#39・#11 他）の前提を維持
- E/F 契約調査の反映: `$4A`（#84）・`$02`（#11）・`$1D`（#39）・`$1E`・`$03`・
  `$21`・`$23` の公開資料棚卸しを別途正本化（本書と分離）。真正項目は全て UNKNOWN 維持、
  1 API=1 PR 原則、推測による実装可判定なし

## 8. 観測基盤の変更（Gen2実行基盤。Gen3 #905マージ済み＝機構契約の成立。本書runの遡及確定ではない。R2-1）

- `geargrafx_api_entry_probe.cpp`: 有界全区間集計の追加（record cap維持、
  total/recorded/capacity、table/nontable、hist[81]、coverage、valid window、
  drop理由と停止理由の分離、silent truncation 禁止）。予算上限 200M→2G（有界）
- `geargrafx_table_entry_probe.cpp`: 新設。cap非依存TABLE集計、TABLE_SUMMARY、
  全区間有効宣言、zero/UNOBSERVABLE 区別。予算上限 200M→2G（有界）
- 受動・fail-closed・commercial境界は維持（ゲスト書込み・レジスタ書換・割込み注入なし。
  `assert_commercial_clean` で hex/スタック混入を拒否）
- 検証: host 408件＋既存 focused 回帰 PASS、合成 real-core 12/12 PASS（B1修正後の build で再確認）。
  実producer境界suite（C）・CI greenはいずれもGen3 producer機構契約の検証であって、本書の旧run
  （Gen1/Gen2）terminalの遡及確定ではない（R2-1）。#905はマージ済みだが、本書runはGen3で再観測されて
  いないため、全区間TABLE値は集計範囲限定CONDITIONAL_ZEROを維持する（B1/B3）。確定主張は記録windowに限定
- 記録率: 64/cycle のまま（設計通り）。改善前は超過分が件数のみ、
  改善後は TABLE/非TABLE の全区間内訳が集計される（Gen2範囲・terminal除外のCONDITIONAL_ZERO。drain-fix測定として扱わない）

## 9. タスク・未解決・再現手順・限界

- 独立並列タスク: S-02（#11）・S-1D（#39）・S-4A（#84）・S-1E・S-03・S-2123（契約調査・並列可）、
  O-1/O-2（合成再演・CI配線検討）。C群は契約充足待ち
- 未解決: P1〜P5 COMPLETE、タイトル・ゲーム開始、媒体固有分岐、TABLE API の genuine 使用有無と
  入口/復帰詳細・フラグ・SP/MPR・ネスト・tail call・割込み・エラー経路・CD操作分類・副作用
  （いずれも UNKNOWN）。640M以降の切替え点の有無（未実行・理由付き停止）
- 観測条件matrix（B3・probe×予算×rep×cold/warm。匿名化集計のみ再掲。数値PC・名称・ハッシュなし）:
  - 旧producer api（Gen1 B。3媒体×20/80/160M）: per cycle 記録64・drop（20M 638・80M 2694・160M 5435）。TABLE主張は記録0/64のみ。drop分UNKNOWN
  - 新producer api（Gen2 R・drain前。3媒体×20M・320M）: per cycle 記録64・total（20M 702・320M 10982）・table_total 0・nontable（702・10982）・valid window `[0,64)`・coverage `dropped-capacity`・初回step 44/45。集計範囲限定CONDITIONAL_ZERO（terminal除外。(β)規則適用。C suite完了による遡及確定なし）
  - 新producer table（Gen2 R・drain前: 3媒体×20M・320M、E640: 3媒体×640M）: per cycle 記録64・TABLE_SUMMARY（valid＋complete）・table_total 0・nontable（20M 702・320M 10982・640M 21947）・JSR/JMP/confirmed内訳ゼロ・HIT 0・PHASE 0・終了時scsi/load 0。集計範囲限定CONDITIONAL_ZERO（terminal除外。(β)規則適用。C suite完了による遡及確定なし）
  - cold/warm: いずれの条件でも記録件数・TABLE/nontable合計・分布一致。stepはwarmが+1ずれ、一部entryレジスタにrun間volatility数件（detail範囲の既知差異）
- 再現手順（ローカル専用・read-only）: `tools/commercial_media.py` で CUE index 選択→
  単一BIOS（サイズのみ確認）→ `compile_probe` で両 probe を /tmp に build→
  ダミー labels→予算20M〜640M・cap64・commercial で実行→前後 lstat 照合→
  構造集計のみ保存（`./rom/` 書換なし）。TABLE verdict は TABLE_SUMMARY の
  valid＋complete＋sum で判定（先頭windowの有無では判定しない）。verdict規則は(β)（halt/reason/detail打切りはTABLE件数に無影響。detail分布は記録windowに限定）。ただし旧run terminalは未評価のため、全区間ZERO_OBSERVEDの確定にはGen3再観測（またはterminal確定の同等証拠）＋identity/条件/validity/complete/件数整合の確認が必要。再観測は本PRの受入条件とせず #635・#802・#894 で管理する（#908は再観測を含まない）
- 限界: ダミー labels のため halt 検証なし、entry PC 等のBIOS内部配置は非公開、80M・160M行はGen1のため全区間主張なし（drop分UNKNOWN）、Gen2行は集計範囲限定（terminal除外・遡及確定の禁止）、
  最終命令edgeはGen1/Gen2で未評価（Gen3 drain-fixは本書runに適用なし）、#905マージ済みだが旧値の昇格なし、
  画面観測機構なし（タイトル判定不可）、観測の非干渉性は合成対照の一致と
  cold/warm 再現性による運用確認に留める

## 10. 検証・レビュー（Wave 5）

- 正確性・再現性・証拠と結論の整合・非公開混入の確認は本書の範囲で実施
  （数値PC・名称・ハッシュなし。R2系 raw の runner-echo 行は /tmp 限定・非公開）
- host比較器テスト: `test_api_path_compare` 97件・`test_probe_to_path` 24件 PASS
- focused回帰: 267件 PASS（entry 109＋table 37＋path 97＋probe2path 24）。
  合成 real-core 12/12 PASS。対象base `12431d2`。観測producerは `12431d2` ＋Gen2相当の未追跡差分であり、純正 `12431d2` ソースとの同一性はunconfirmed（producerのfile SHAs・build条件詳細はローカル限定・非公開。#905はマージ済みだが、本書runはGen3で再観測されていないため旧値の昇格なし）
- Beam Free: 本セッションで利用可能な Beam 手段がなく BLOCKED（Muse レビューは最小化方針のため、
  代替として独立 evidence-auditor による read-only 単発レビューを実施・結果はPR側に記録）
- MERGE_BLOCKER: なし（マージ自体が Owner 明示承認まで禁止）。
  FOLLOW_UP は #635・#802・#894 および #11・#39・#40・#12・#43・#45・#84 の既存 Issue へ移管
- R2-1（R2独立差分レビュー・MAJOR/MERGE_BLOCKER）: 本改訂で文書側を解消（Gen1/Gen2/Gen3明示・
  R/E640のdrain-fix扱い禁止・旧terminal UNKNOWN保存・遡及確定の禁止・Gen3再観測条件・
  C suite/CI＝機構契約検証の位置づけ・R/E640限定保存の維持）。PR本文の整合はSupervisorへ報告済み（本PRでは文書のみ修正）
