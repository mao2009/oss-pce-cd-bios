# 純正BIOS受動観測正本 Wave 10（frame-aware fused genuine 3-index pilot）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
caller/entry の数値PC・スタック値・レジスタ値・RAM内容・バンク値）は公開物に含めない。
#914 で除去された数値PC・バンク値の再引用は行わない。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、Reference JSR 0/81、G5_OBSERVED=false、
ALLOW/DENY不変を維持する。

本書は Wave 5／6／7／9 各正本を破棄せず、frame-aware fused probe による
genuine 3-index pilot（M2・N2・O2）のみを追加する。既測値の遡及確定・合算は行わない。
旧世代（Gen1/Gen2）の扱いは Wave 3 正本の世代分離規則を継承する。
Tracer／GUI の既測は対照として引用し、本書の fused 数値と合成しない。

## 0. 目的・許可・位置づけ

- 目的：frame-aware RUN＋TABLE＋CD を同一 run・同一 cycle 内で観測し、
  (a) fused TABLE ゼロ vs UNOBSERVED の分離確定、(b) CD-start の tracer exact-SCSI 面と
  fused end-state 面の分離記録、(c) INPUT 発行／反映／完了の同一 run 対照を、
  3媒体 index（0/1/2）× cold/warm の pilot 範囲で記録すること。
  互換BIOSの実装優先順位の根拠とするための観測であり、ABI の検証・昇格を含まない。
- 許可根拠（historical producer-reported permission basis）：各席は Wave10 §19 を
  許可根拠として記録し、純正BIOS＋ローカル媒体ディレクトリ read-only、CUE明示ソート
  index、有限スケジュール、cold/warm、ローカル限定ログの範囲で行使した
  （各1 finite pilot＋lstat 対。媒体 contact 最小化。延長なし）。Wave10 §19 自体は
  安全制約であり、無条件のアクセス許可ではない。Owner許可原記録は独立確認
  できていない（permission not independently confirmed）。本書は過去の実行記録を
  producer-reported basis として継承するものであり、遡及的な新規許可付与ではなく、
  無許可実行だったとの断定も行わない。
  本書の限定観測 readiness：適用した限定条件は有限 budget（M2 1M／N2 79835 steps／
  O2 1.5M）・commercial fail-closed・guest 非改変・媒体 read-only・per-cycle 集計
  分離・延長なし。未確認機能は event-time CD onset・TABLE arrival・HANDOFF であり、
  これらの verdict は UNKNOWN／provisional とする。正式
  FRAME_FUSED_OBSERVATION_READY ではない。
- 設計根拠：PR #911 `docs/run-button-experiment-design.md`（§4の8段階conjunction・
  anti-fallacy規則・M5タイトル規則）。本書は実測正本であり設計の再掲ではない。
- 媒体表記規則：ソート済み CUE 順 index 0／1／2 のみ（byte-sort）。
  index→内容の対応表はローカル限定・非公開であり、本書に掲載しない。
  全 verdict は index 番号でのみ媒体を識別する。

## 1. 基準・条件・世代

- 基準SHA: `11023f4`（origin/main。本ブランチ `agent/wave10-genuine-canon` の基点。
  #917 マージ済みを確認）。
- 観測プローブSHA: **`1093b7b`**（`agent/wave10-frameaware`。
  frame-aware RUN＋TABLE probe に CD time-series module を fuse した世代）。
  各席が `git show` 抽出＋自ビルド＋smoke で検証した同一 SHA（§16）。
- 固定版: Geargrafx **`b49ae82a`**、g++ 13.3.0。cc65 `71746c8`（synthetic fixture 範囲）。
- ROM: 純正BIOS 1件 read-only（サイズ確認のみ。名称・ハッシュ非公開）。
- 媒体: ローカル CUE ソート順 index 0／1／2（対応表はローカル限定・非公開）。
  M2＝index 0、N2＝index 1、O2＝index 2。重複なし（各席が相互確認）。
- 実行予算単位: エミュレーション step 数（命令単発 stepping）。M2＝1M、N2＝79835、
  O2＝1.5M。いずれも有限・timeout-bound。進展信号があっても本書範囲では延長しない
  （O2 の CD_OBSERVED は同一 pilot 内の観測事実であり、延長の根拠にしない）。
- 入力方式: public `KeyPressed`／`KeyReleased`＋`IsKeyPressed` readback のみ
  （guest-schedule 方式）。BIOS 受理の主張ではない（§5）。
- モード: `commercial`（genuine 範囲。RAM dump は C++ 境界で fail-closed）。
  labels は never-executed halt set（halt 証明の主張なし）。
- 対応レビュー: L-final review は `1093b7b` に対し synthetic scope で
  CONTRACT-CONFORMANT、must-fix blocker なし（MB: NONE）。ただし J2-10 RED は
  FAIL として維持し、pre-PR follow-up（§15 FU-2）が PR-open 条件。safety blocker
  ではない。PR 推奨は HOLD（§15 の FU-1／FU-2／FU-3 が PR-open 条件）。

## 2. Run／cycle matrix（本書範囲で実際に走ったもの）

| 席 | index | 予算 | schedule | cold＋warm | TABLE verdict/cycle |
|---|---|---|---|---|---|
| M2 control | 0 | 1M | no-input（`-`） | native 両 cycle | TABLE total 0（0／nontable 51）。producer-reported valid＋complete。最終verdict provisional（§15 U-5） |
| N2 late | 1 | 79835 steps | frame-domain `6p,8r`（未発火） | native 両 cycle | TABLE total 0（0／nontable 19）。producer-reported valid＋complete。最終verdict provisional（§15 U-5） |
| O2 ready | 2 | 1.5M | frame-domain `40p,42r`（完了） | native 両 cycle | TABLE total 0（0／nontable 62）。producer-reported valid＋complete。最終verdict provisional（§15 U-5） |

対照引用（本書で再実行せず。数値の合算・クロス合成を禁ずる）：

- Step-fused 先行（Wave7 G＋Wave9 G／H、index 0／1／2、no-input＋0p pilot、
  1M／2M／10M）：全 cycle producer-reported valid＋complete で TABLE total 0
  （§6 既測ゼロ。最終verdict provisional。§15 U-5）。
- Gen3 no-input matrix（20M／80M／160M 全 index＋320M 全 index＋640M 全 index
  ＝M0 Wave5＋M1 Wave6-F＋M2 Wave6-G）：完了 cycle は全て producer-reported
  valid＋complete で TABLE total 0（15 runs×cold/warm＝30 cycles FINAL。
  #914 マージ済み。#921 §11／FU-4 確定値を継承。最終観測verdict は provisional：
  J2-10影響未確定。§15 U-5）。TABLE-under-RUN at Gen3 depths は
  UNOBSERVED（matrix は no-input のみ。no-input complete とは別 matrix）。
- Frame tracer（Wave9 I R1–R11：f12／f20 hold-3、cold/warm、30f／60f／150f／300f、
  onset press＋1、f299 hint）：CD-start の event-time exact-SCSI 面のみ。
  TABLE 面なし（§8）。
- GUI（Wave9 L-gui：cold、1 RUN press、3 screens）：構造 screen class のみ（§9）。
  Wave10 U-gui／V-guiaudit は本書時点で空（新規 GUI 証拠なし）。
- H-corresp 43/43（frame-aware 対応。warm＋1 caveat 付き）＋J-fixture mandatory
  10/10 GREEN＋拡張 J2 12/13（J2-10 RED を FAIL として維持。exact cause UNKNOWN の
  seat-local 報告。unissued half は J2-05／J2-11＋H2-08／10 で独立 GREEN（§15 U-5）。
  J2-10 の exact contract・期待値・実測値は seat-local L-review 証拠であり in-repo
  ではない（証拠 gap として記録。§15 FU-2）。halt-label 契約に依存する genuine
  budget-exit 解釈は provisional／UNKNOWN）：機構証拠（§16）。
- M2／N2／O2 は媒体 index・予算・schedule がいずれも異なるため、相互に matched
  control ではない（INPUT 有無以外の差あり。差は各席条件として記録）。

Cross-run 規則（拘束）：以下の全 verdict は same-run（same cycle）のみ。
Cross-run 行は対照・参考（n=1／cell）に留め、transfer／title／因果の主張に合成しない。

## 3. Frame／step contracts

- 拘束：step index は命令 index（cycle＋step タイムライン）、frame 番号は
  harness loop counter（VBlank 境界）。step index ≠ frame 番号。
  唯一の合法 bridge は clock equality（one-directional）。逆方向 frame→step の
  番号流用は lossy のため禁止。M2／N2／O2 のいずれでも frame→step 変換は行っていない。
- 各 probe の actuations／reads：frame tracer は VBlank 境界で 1 press／release pair を
  発行（actuation readback 付き）。fused／frame-aware probe は step-domain または
  frame-domain の schedule を TABLE／CD と同一タイムライン上で適用する
  （same-step TABLE 集計→INPUT 行の到着順序。arrival-before-input）。
  全 INPUT 行は harness-actuation readback であり、BIOS 受理ではない。
- 確立 schedule 集合（分離維持・等値化しない）：tracer f2（early・inert in-window）／
  f6／f12／f20／f40 hold（onset press＋1 再現）、fused step-domain no-input／0p-hold／
  `5p,8r`、frame-aware frame-domain `6p,8r`（N2・未到達）／`40p,42r`（O2・完了）。
- CD timing 帰属の上限：TRACE_SCSI event-time feed は `1093b7b` に code-present
  である（enable／filter／entry＋loop-top＋terminal drain／`entry.cycle` 記録／
  `note_scsi_event`／`note_input`／`note_table_arrival`。§8b）。fused run 上で
  runtime に実際に何種の SCSI event が発生したか、sample 由来 phase／load との
  分離、厳密な #911 onset conjunction の充足は、確定証拠の範囲では UNKNOWN の
  ままである。frame-domain position と step-domain TABLE arrival を同一 scalar
  順序として比較しない。tracer run 上の frame-of-consumption が finest safe
  attribution。step run 上の derived-frame overlay は correspondence gate が
  通るまで hypothesis-cap 付き。

## 4. Cold／warm

- M2／N2／O2 いずれも cold＋warm native の両 cycle を同一 invocation 内で実行・記録した。
  分離 cycle。集計値の cold==warm（TABLE total・nontable・valid／complete・CD summary）は
  構造 conjunction としてのみ記録し、index 同一性・決定性の証明には使わない。
- Warm＋1 caveat（genuine 上で再観測）：frame ≥2 の FRAME／INPUT step は
  warm＝cold＋1（entry-VPOS phase effect。非累積。frame 帰属 intact）。
  frame 番号・`master_clock` は cold／warm 同一。frame-1 clock は entry phase 差のみ。
  M2（1–36 frames）／N2（1–4 frames）／O2（1–49 frames）で同一 signature。
- Cold／warm の RAM／register 値の volatility は local-only 記録（Wave3 §B3 の既知
  volatility クラス）。本書は数値を掲載しない。

## 5. INPUT 発行／反映／完了

| 席 | INPUT 行 | issued／unissued／complete | 判定 |
|---|---|---|---|
| M2（no-input） | 0行（silent released baseline） | N/A（scheduled event なし。parser 対象外） | OBSERVED（baseline reflect のみ） |
| N2（`6p,8r`） | 0行（両 cycle） | schedule parsed OBSERVED（event 2）／issued 0／unissued 2／complete false（両 cycle） | 未発火（parsed≠fired。発行 OBSERVED ではなく未到達 frame と consistent） |
| O2（`40p,42r`） | 4行（press frame 40／release frame 42 ×cold/warm、readback press-true／release-false） | schedule parsed OBSERVED（event 2）／issued 2／unissued 0／complete true（両 cycle） | 発行＋反映＋完了 OBSERVED（parsed と fired を分離記録） |

- N2 未発火分析：79835-step 予算の genuine 到達は frames 1–4 のみ（FRAME 行で検証。
  予算算術による到達推定は行っていない）。target frames 6／8 UNREACHED のため
  2 event は正しく未発火（phantom fire なし。correspondence の unreached-frame と
  同一 fail-safe semantics）。genuine steps／frame 実測 ≈27.7k steps／frame
  （frame-boundary step の REPORT 値。変換入力に使わない。fixture 較正 ≈7k は
  genuine 予算設計に使わない）。late-press 受理は UNOBSERVED のまま。
- O2 完了：target frames 40／42 に両 cycle 到達（FRAME 行で検証）。
  frames・readbacks・clocks は cold／warm 同一、steps は warm＋1（§4）。
  INPUT reflect は harness-actuation readback であり、BIOS 受理の主張ではない。
- INPUT→CD／TABLE の因果は主張しない（§12）。

## 6. TABLE slot／counts／first-order（ゼロ vs UNOBSERVED の分離）

判定規則（β・fused probe のみ）：
`detector_valid_over_full_range && table_complete-lossless && table_total==0`
→ 当該 cycle の executed window につき ZERO_OBSERVED（provisional）。
valid＋complete は producer-reported flags であり、生の集計値（total 0）は保持する。
最終観測verdict の確定には J2-10 影響の確定を要する（§15 U-5）。
producer-reported valid＋complete のゼロ TABLE は有効な記録であり、非結果ではない。

| 席 | cold TABLE | warm TABLE | valid／complete | verdict |
|---|---|---|---|---|
| M2 | total 0（nontable 51） | total 0（nontable 51） | true／true 両 cycle（producer-reported） | provisional（§15 U-5） |
| N2 | total 0（nontable 19） | total 0（nontable 19） | true／true 両 cycle（producer-reported） | provisional（§15 U-5） |
| O2 | total 0（nontable 62） | total 0（nontable 62） | true／true 両 cycle（producer-reported） | provisional（§15 U-5） |

- 全 fused genuine run（全 index・全予算・全 schedule）で nonzero TABLE slot は
  存在しない。順序の主張なし（first-order なし）。window 外の順序は主張しない。
  TABLE ZERO_OBSERVED は CD 非発生の証明ではない（TABLE plane と CD plane は
  独立。M2／N2 の end-state silence からの drive-level 非発生証明は行わない）。
- TABLE 該当範囲：eligible logical caller 帯の payload-caller 範囲のみ
  （Wave3 正本 B2 の帯域定義を継承。TABLE該当は aligned 3-byte slot のみ）。
  範囲外 BIOS 呼出しの不存在は主張しない。
- Detail-window truncation は totals level で lossless（retained＋dropped＝nontable）。
  truncation は cap bound であり gap ではない（§7）。
- N2 の未発火 schedule は TABLE verdict を弱めも強めもしない（same-run co-present のみ）。
- **Tracer run の TABLE verdict は全て UNOBSERVED**（plane 不在。§8）。
  tracer の CD onset を TABLE 証拠に読まない。control silence を TABLE ゼロに読まない。

## 7. Validity／complete／drain／gaps

- M2／N2／O2：`detector_valid_over_full_range true`＋`table_complete true`（両 cycle。
  いずれも producer-reported flags。最終解釈は provisional。§15 U-5）。
  exact-once drain（cold＋warm の TABLE_SUMMARY／CD_SUMMARY が重複なし）。
  `gap_spans 0`、`lost_entries 0`、`discontinuous false`。
  M2／N2 は measured-channel gap-free control を live 観測。O2 も measured-channel
  では gap-free（ring 計数は totals lossless）。gap=0 は消費可能 trace＋sample
  coverage の測定 channel 限定であり、drive 全体の完全観測への一般化はしない。
- 終了状態：全 run `reason budget`、`halt_confirmed false`
  （genuine run は設計上 halt しない。budget stop は hang／death／failure ではない）。
- APICALL detail cap（M2：retained＋dropped＝nontable 51、N2：8＋11＝19、O2：cap 8）は
  bounded DETAILED accounting。totals complete。window 外の per-APICALL 主張はしない。
- CD ring（O2：kept／dropped は totals lossless。live gap／overflow 経路は構造 attested のみ。
  CD_SUMMARY の `cd_activity` は gap-free 時のみ OBSERVED／ZERO_OBSERVED をとり、
  gap／discontinuity 時は NOT_OBTAINED に fail-closed する）。

## 8. CD-start conjunction（三 scope 分離。TABLE との同一 run 結合は未達成）

### 8a. Tracer scope：event-time exact SCSI（TABLE-blind）

- Control（30f、no-input）：retained event 0、per-frame SCSI MEASURED exact 0、
  gap-free → in-window CD silence（NOT_OBSERVED。window 限定。非発生の証明ではない）。
- RUN f12 hold-3、30f、全 index × cold／warm（6 cells、lossless full retention）：
  全 cell で onset＝press-frame＋1（onset-frame event＋後続 frame 群）、
  SCSI MEASURED exact 同一値、同一 phase set、相関 memory frames。
  warm は CD 面で cold を exact 再現（差は reset-frame accounting のみ）。
  → cell 毎に CD_ACCESS_STARTED OBSERVED（retained events＋MEASURED SCSI maximum＋
  相関 memory の conjunction、gap-free）。timing 一般化（f20 hold-3 60f でも
  onset press＋1）は same-matrix replication（n=1／timing。timing law ではない）。
- Extended 150f（2 index）／300f（1 index）：cumulative field は lossless
  （core gap-free）。bounded output ring は overflow（late-window retention のみ。
  retained-window event count は CD-progress 測度ではない）。
  correlated-progress plateau（mid-window 以降の新規相関なし。hang／stop／death ではない）。
  f299 HANDOFF-candidate hint（non-correlated frame）→ hint のみ。transfer 未確定。
  cross-run に export しない。
- **本 scope の TABLE verdict は全 cell UNOBSERVED**（plane 不在）。
  tracer の CD 値を fused TABLE 値と結合しない（§6）。

### 8b. Fused scope：end-state のみ（narrow by construction）

- Fused probe の CD coverage＝per-frame sample snapshot（AUXILIARY、sample time-base）＋
  同一 run 終了時 field＋lossless 集計 counter＋TRACE_SCSI event-time feed
  （`1093b7b` に code-present：enable／filter／entry＋loop-top＋terminal drain／
  `entry.cycle` 記録／`note_scsi_event`。§3）。`table_arrival` は M2／N2／O2 全 cycle で null
  （causality NOT_CLAIMED）。event-time feed の runtime event coverage（実際に何種の
  SCSI event が発生したか。`scsi_total_`／`scsi_counts[]` の per-kind 内訳）および
  厳密な #911 onset conjunction の充足は、確定証拠の範囲では UNKNOWN のままである。
  `phase_changes_` は event-time と sample-time を共有 counter で集計するため（`last_phase_`
  共有）、phase 由来の onset 帰属は event-time 証拠として単独では使えない。
- M2（index 0、no-input、1M）：event 0、phase／load counter 0 → 実行 window 内 CD silence
  （ZERO_OBSERVED end-state scope。same-run のみ）。start-time 値は寄与しない。
- N2（index 1、`6p,8r`、79835 steps）：event 0、phase／load counter 0 → 同上 silence。
  schedule 未発火（§5）のため silence は未到達 frame と consistent。drive finding ではない。
- 結論：fused end-state scope は現状、TABLE ゼロと同時に silent な CD scope（M2／N2）か、
  end-state-only activity（O2、§8c）しか寄与しない。**start-time 値を寄与しない。**

### 8c. O2 ready scope：INPUT-complete＋TABLE-zero＋CD_OBSERVED end-state（同一 run triple）

- O2（index 2、`40p,42r`、1.5M、frame domain）：INPUT 4行
  （issued 2／unissued 0／complete true、両 cycle。§5）＋ TABLE total 0
  （producer-reported valid＋complete、§6。最終verdict provisional。§15 U-5）の
  co-presence を same-run で観測（因果の主張ではない）。
- 同一 run CD（end-state scope のみ）：event total nonzero（両 cycle、counter sum 一致）。
  ただし `scsi_total_`／`scsi_counts[]` の per-kind 内訳は確定証拠の範囲では分離不能
  であり、phase／load 系（`phase_changes_`／`load_updates_`。sample 由来を含む）の
  寄与と切り分けられない。`phase_changes_` は event-time と sample-time の共有集計
  のため（`last_phase_` 共有）、phase 由来の onset 帰属には単独で使えない。厳密な
  #911 onset conjunction の充足は UNKNOWN のままである。
  kept／dropped ring accounting は totals lossless、start-position record あり
  （per cycle。end-state-scope latch であり onset 証明ではない）、activity flag OBSERVED。
  「全 end-state silent」との要約は O2 には適用しない（O2 は end-state-only activity
  あり。M2／N2 のみ silent）。
  per-frame snapshot は early-silence→activity。detail line は phase／load kind のみ
  （synthetic smoke の input-kind detail なし。観測された probe-behavior 差。failure ではない）。
- **CD-start＋TABLE の同一 run 結合は未達成であることを明示する：**
  O2 の start-position record は fused timeline 上の end-state-scope 値であり、
  tracer-scope onset frame（§8a）と等値化しない。tracer SCSI maximum と結合しない。
  TABLE arrival として読まない。frame-domain position と step-domain TABLE arrival
  を同一 scalar 順序として比較しない。三 scope（§8a／§8b／§8c）は timeline を共有せず、
  scope 間の verdict 合成は行わない。すなわち、RUN input＋TABLE watch＋CD event-time
  timeline を併せ持つ単一 run は本書範囲に存在しない（fused CD scope が silent の
  window では TABLE を測り、O2 の CD end-state-only の window では TABLE ゼロを測り、
  tracer の CD loud の window では TABLE が不在）。CD開始＋TABLE の同一 run 成功は
  0／6 cycle（M2／N2／O2×cold/warm）であり、本書の全体判定は PARTIAL_OBSERVED とする。

## 9. GUI 画面観測の結果（構造 class のみ。M5 未充足）

- Wave9 L-gui 引用：cold、1 RUN press、3 screens。構造 screen class のみ
  （boot screen／disc-boot transitional（video-mode switch）／opening-candidate frame
  （untitled、pictorial、medium-playback corroboration））。title は主張しない（stop rule 遵守）。
- M5 conjunction 未充足。G5_OBSERVED=false 維持。画面単独≠M5。
- Wave10 U-gui／V-guiaudit は本書時点で空。新規 GUI 証拠なし（UNOBSERVED）。
- GUI は fused TABLE 観測の gate にしない。

## 10. Wave5–9 deltas（引用のみ。重複記述しない）

| Wave | 本書への寄与（delta のみ） | 非重複 |
|---|---|---|
| Wave5 | Gen3 no-input matrix 確定値、PR #911 §6 RUN入力実験の段階別到達判定、fused gap 確定 | Gen3 deep budget 値・到達段階表は Wave5 正本に帰属。本書は再掲しない |
| Wave6 | frame tracer 15 runs（timing）＋progressed 9 rows（IPL）＋fused probe synthetic 検証、warm範囲限定・tally qualifier 解消（#914 R1 対応） | tracer timing 値・I-matrix は Wave6 正本に帰属。本書は再掲しない |
| Wave7 | fused genuine-TABLE 初測（index-0 pilot、no-input＋`5p,8r`、1M-step、TABLE 0／nontable 51、INPUT 0行／4行） | G-RUN-01／02 値は Wave7 正本に帰属。本書は再掲しない |
| Wave8 | frameaware 基盤（本書 producer の前段） | 機構値は Wave8 記録に帰属 |
| Wave9 | I-tracer R1–R11（§8a の exact-SCSI 面）、L-gui（§9 の構造 class。Wave9時点の user-space frontend 取得分。現環境は desktop binary 不在）、G／H fused run（§6 既測ゼロ）、Gen3 remainder（§6 深窓ゼロ。#914 FINAL 準拠） | 各値は Wave9 正本・各席 summary に帰属。本書は verdict 分離規則のみ継承する。Wave9 L-gui／tracer は引用であり Wave10 新規実測ではない（§9） |

- #914 R1-1（640M FINAL 値＋30-cycle 閉成）・R1-3（tally qualifier 解消）・
  R1-5（warm範囲限定）の対応を継承し、除去値の再引用を禁ずる（冒頭宣言）。
- #917（fused probe synthetic 検証 PR）は本書 producer の検証前提。
  マージ判断は owner 権限。本書は merge しない。

## 11. Per-cycle verdicts（段階別。語彙は §12 H3 に従う）

| 段階 | M2 control | N2 late | O2 ready |
|---|---|---|---|
| BIOS_BOOT | OBSERVED（前進＋budget 終了。boot 成功の主張ではない） | OBSERVED（同左） | OBSERVED（同左） |
| SYSTEM_CARD_READY | UNOBSERVED（本 fused／frame-aware probe に画面手段なし。Wave9 L-gui 等の既測手段は別 scope の引用。M5 conjunction 不充足） | UNOBSERVED（同左） | UNOBSERVED（同左） |
| RUN_INPUT_ACCEPTED (a)発行 | N/A（scheduled event なし。parser 対象外） | schedule parsed OBSERVED（event 2）／発行未発火（issued 0。発行 OBSERVED ではない。§5） | OBSERVED（schedule parsed＋issued 2。§5） |
| (b)反映 | OBSERVED（0行 silent baseline） | 0行。未到達 frame と consistent（反映 OBSERVED ではなく未発火の記録。§5） | OBSERVED（4行。readback==action） |
| (c)guest 読取り | N/A（scheduled event なし。読取対象なし） | N/A（未発行のため読取対象 event なし） | UNKNOWN（genuine guest block の読取りは UNOBSERVABLE。harness readback≠guest 読取り） |
| (d)BIOS 受理 | UNKNOWN（fused 受理証拠なし） | UNKNOWN（同左。未発火のため受理の主張なし） | UNKNOWN（fused 受理証拠なし。reflect≠accept） |
| CD_ACCESS_STARTED（fused event-time conjunction） | UNKNOWN（end-state silence は補助のみ。§8b） | UNKNOWN（同左） | UNKNOWN（end-state OBSERVED は補助のみ。event-time 非該当。§8c） |
| CD_ACCESS_STARTED（tracer event-time conjunction） | NOT_RUN（tracer run なし） | NOT_RUN（同左） | NOT_RUN（同左。O2 は fused run のみ） |
| IPL_PROGRESS | UNKNOWN（INFO／BODY／IPLJMP 記録なし。非TABLE移動からの推定を禁止） | UNKNOWN（同左） | UNKNOWN（同左） |
| GAME_CONTROL_TRANSFER | UNKNOWN（HANDOFF 検出機構なし。機構不在。§14） | UNKNOWN（同左） | UNKNOWN（同左。f299 hint は tracer scope のみ） |
| GAME_TITLE_OBSERVED | UNOBSERVED（M5 未充足） | UNOBSERVED（同左） | UNOBSERVED（同左） |
| GAME_STARTED | UNKNOWN／BLOCKED（game-start 入力保留） | UNKNOWN／BLOCKED（同左） | UNKNOWN／BLOCKED（同左） |

Tracer cells（Wave9 I 引用。TABLE plane は UNOBSERVED）：
CD_ACCESS_STARTED＝OBSERVED（§8a の conjunction cell 毎）。
TABLE verdict＝UNOBSERVED（全 cell）。cross-run 合成なし。

## 12. H1–H5 状態（Wave10 時点。ABI 昇格の根拠にしない）

| 仮説 | 内容 | Wave10 状態 |
|---|---|---|
| H1 | Frame／step honesty。timeline を明示し cross-timeline 変換を禁ずる | STANDS（強化）：N2 未到達-frame 予算 vs O2 到達 triple vs tracer onset frames vs GUI opening frame（clock anchor なし）。結合禁止の timeline が増えた |
| H2 | No same-run causality。INPUT＋CD event-time＋TABLE の同一 run triple が falsifier | STANDS（gap を bounded）：閉じたのは (a) tracer INPUT-issue／reflect＋CD onset conjunction（cell 毎）、(b) fused INPUT-issue／reflect＋TABLE-zero conjunction（O2 ready。N2 は正しい unfired accounting）。閉じていないのは同一 run・同一 timeline の INPUT＋CD-event-time＋TABLE triple（§8c 明示） |
| H3 | Vocabulary discipline。conjunction 充足でのみ OBSERVED | STANDS（適用済み）：§11 の語彙。fused CD silence＝ZERO_OBSERVED（end-state scope 限定）。tracer control silence＝NOT_OBSERVED。IPL／transfer／title-started＝UNKNOWN。system-ready／title-bytes／hardware 一般化＝UNOBSERVED。TABLE in tracer＝UNOBSERVED。深予算＝BLOCKED |
| H4 | Anti-fallacy。interface-call≠title、screen-change≠title、synthetic≠commercial、emulator≠hardware、single-index≠all、silence／plateau／budget-stop≠hang／death／failure | STANDS（全て遵守）：O2 input-detail 差は failure ではなく observed difference。M2／N2 silence は drive finding ではない。warm 再現は n=1／cell（決定性の証明ではない） |
| H5 | Gates untouched。観測≠検証≠release | CONFIRMED UNCHANGED：M2／N2／O2・既測のいずれも ABI／release 昇格を生まない（§15） |

## 13. 事実 vs 仮説（ledger）

### FACTS（same-run、conjunction-met、n 明示）

1. Fused genuine pilot 3席×2 cycles＝6 cycle verdicts（window 限定）：
   M2（index 0、1M、no-input）、N2（index 1、79835 steps、`6p,8r` 未発火）、
   O2（index 2、1.5M、`40p,42r` 完了）。いずれも TABLE total 0、producer-reported
   valid＋complete。最終観測verdict は provisional（J2-10影響未確定。§15 U-5）。
   先行 fused ゼロ（1M／2M／10M）＋Gen3 no-input ゼロ（20M–640M 完了 cell）を継承
   （いずれも producer-reported flags。最終verdict provisional）。
2. Fused CD end-state scope：M2／N2 は全 cycle silent（event／phase／load 0）、
   O2 は全 cycle OBSERVED（nonzero event total、phase／load 系 nonzero、start-position record、
   ring lossless at totals。`scsi_counts[]` per-kind 内訳と #911 onset conjunction は UNKNOWN）。
   各 scope same-run のみ。相互 merge なし。「全 end-state silent」との要約は O2 に適用しない。
3. O2 INPUT issued＋reflected＋completed same-run（両 cycle。4行、issued 2／
   unissued 0／complete true）と TABLE-zero same-run の co-presence（因果の主張ではない）。
4. N2 schedule correctly unfired same-run（両 cycle。issued 0／unissued 2／
   complete false、frames 1–4 到達のみ）。genuine ≈27.7k steps／frame は
   frame-boundary step の REPORT 値（budget-depth fact。timing law ではない）。
5. Tracer RUN onset-next-frame replication（f12 全 cell＋f20。SCSI MEASURED exact、
   gap-free、warm は CD 面で cold exact 再現）。extended run の progress＋plateau、
   f299 hint-only（transfer 未確定・非 export）。
6. GUI 構造 screen class（cold、1 RUN press、3 screens）。title 主張なし。
7. 媒体 invariance：M2／N2／O2＋既測 run の size／mtime before==after。repo 書込みは
   各席 summary のみ（worktree clean）。
8. Gen3 no-input TABLE ゼロは完了 deep cell に拡張（15 runs／30 cycles FINAL。#914 マージ済み。
   producer-reported flags。最終verdict provisional。§15 U-5）。
   TABLE-under-RUN at depth は UNOBSERVED のまま。

### HYPOTHESES（未確定。falsifier 明示。因果の主張なし）

1. RUN 受理→CD onset：tracer conjunction と consistent だが BIOS-accept／guest-read
   link は in-tracer UNOBSERVABLE。falsifier：fused same-run INPUT＋event-time CD＋TABLE triple。
2. 共通 late-stage execution location（matched HANDOFF-candidate field）：
   same-design reference contrast のみ（n=1・条件差あり）。
   closer：単一 run 内の arrival／restore position＋state-pattern＋order gate。
3. First-phase CD identity across indices＝medium-independence：bounded first-phase
   観測のみ（n=1／cell）。second-phase divergence が in-window で反証済み。
   証明としては棄却。
4. Warm equivalence：short-window cold／warm identity（＋1／reset-frame caveat 付き）。
   single-sample／cell。決定性の主張ではない。
5. Deeper budgets extend the zero：activity growth は watch-activity linearity であり
   TABLE／CD signal ではない。Gen3-depth RUN 行動は UNOBSERVED。progress signal なしの
   拡張は gated off のまま。

### REJECTED INFERENCES（明示的に行わない）

- Tracer run からの TABLE ゼロ、M2／N2 end-state silence からの CD 非発生証明、
  O2 end-state start record からの TABLE arrival、HANDOFF hint からの transfer、
  budget／API／execution／screen frame からの title／start、plateau／silence／
  budget stop からの hang／death／failure、emulator からの hardware 行動、
  n=1 match からの medium-independence／warm-equivalence 証明、§§6–9 を跨ぐ
  cross-run 因果鎖。

## 14. Compat 示唆（ABI 昇格なし）

- Reference／ABI の変更を示唆しない（genuine ABI verification はゼロのまま。
  eligibility false 維持）。以下は観測 scope の示唆であり、ABI promotion ではない。
- S-1（schedule-shift invariance）：O2 と同一 1.5M short budget で adjacent frame pin
  （例：`42p,44r`）の finite pilot。予算拡張・scope 拡大なし。
- S-2（late-press acceptance）：N2 の measured genuine frame-boundary data を基に
  sized した larger finite budget で frames 6／8 到達を狙う finite pilot
  （cold／warm、同一 index、同一 prohibitions）。fixture 算術の使用を禁ずる。
- S-3（input-detail scoping）：O2 R-2（genuine run に input-kind CD detail なし）を
  D／G に照会（medium／timing-dependent か domain-gated か UNKNOWN のまま保持）。
  pilot failure ではない。
- S-4（fused CD event-time）：`TRACE_SCSI` consumption は `1093b7b` に land 済み
  （§3、§8b）。CD-start conjunction は、runtime per-kind event coverage と厳密な #911
  conjunction の検証が通るまで tracer scope に留める。fused CD verdict basis の
  変更は D 監査の follow-up（下記 FU-3）。
- S-5（HANDOFF watch）：tracer 機構の progressed line（J／I 系）のみ supervisor 承認の
  follow-up 対象。fused probe に同機構なし（機構不在≠探索済み未検出）。

## 15. 未解決＋FOLLOW_UPs

- U-1：Late-press acceptance on genuine BIOS は UNOBSERVED（N2 未到達）。
- U-2：CD-start＋TABLE の同一 run 結合は未達成（§8c 明示）。TRACE_SCSI event-time feed
  は `1093b7b` に code-present だが、runtime per-kind event coverage と厳密な #911
  onset conjunction の充足は UNKNOWN のままである。CD開始＋TABLE 同一 run 成功 0／6。
- U-3：TABLE-under-RUN at Gen3 depths は UNOBSERVED（Gen3 matrix は no-input のみ）。
- U-4：欠番（#914 FINAL 15 runs／30 cycles により Gen3 deep 欠落は解消済み。
  TABLE-under-RUN at depth は U-3 に集約）。
- U-5：J2-10 RED を FAIL として維持（exact cause は UNKNOWN。by-construction halt
  finding との seat-local 報告に留め、原因確定とは扱わない。unissued half は
  J2-05／J2-11＋H2-08／10 で独立 GREEN）。J2-10 の exact contract・期待値・実測値は
  seat-local L-review 証拠であり in-repo ではない（§15 FU-2）。halt-label 契約に依存
  する genuine budget-exit 解釈、および TABLE detector validity／completeness・
  terminal drain・schedule 未発行会計・CD集計・cold/warm の J2-10 影響範囲は、
  契約が in-repo 化または written carve-out されるまで provisional／UNKNOWN とする。
  本 track で FAIL を除外しない。正式 FRAME_FUSED_OBSERVATION_READY は未達成。
- U-6：GUI は現環境の frontend 不在のため新規観測なし（Wave9 L-gui は過去の
  user-space frontend 取得分を引用。§9）。M5 未充足。
- FU-1（pre-PR、body-or-evidence）：H2 residuals＋G5-scope statement（L §9.1）。
- FU-2（pre-PR、body-or-evidence）：J2-10 labeled-halt follow-up 又は written carve-out
  （exact contract・期待値・実測値の in-repo 化を含む）、
  K2 live-gap scope statement、D blessing of `emit_summary(domain, cycle)` overload（L §9.2–9.3）。
- FU-3（post-PR／Track D）：runtime per-kind SCSI event coverage の検証、
  H2 R-3 `table_arrival` non-null re-run、long-run step-domain snapshot cost
  confirmation（L §9）。G event-time consumption の code-present は `1093b7b`
  で確認済み（§3、§8b）。
- U-7（#914 系統）：初版 Wave6 正本の数値PC・バンク値の公開履歴は Owner 判断確定済み
  として継承（squash merge `c6282d8`。今回限りの既公開履歴残存例外。新規の禁止情報
  公開を許可せず、過去履歴消去も意味しない。#921 確定内容に準拠）。
  以後の版は数値を再引用しない（本書も再引用しない）。

## 16. Gates（不変）

- Reference JSR 0/81、genuine ABI VERIFIED 0/81、`release_eligible=false`、
  G5_OBSERVED=false、ALLOW／DENY 不変。観測≠検証≠release。
- 観測事実の主張・ABI契約の昇格を含まない。
- **マージはしない。MERGE には owner 指示が必要。** 本書 PR の merge approval を
  求めない（owner プロセス外の merge 要求なし）。

## 17. 証拠目録・再現条件・sanitization audit

- 構造証拠（ローカル限定・非公開）：M2／N2／O2 各席の自ビルドバイナリ、
  synthetic smoke ログ（49 PASS lines each 席。fail-closed 8-case 含む）、
  genuine pilot ログ（M2 1M／N2 79835／O2 1.5M）、lstat before／after、
  H-corresp 43／43・J-fixture mandatory 10／10 GREEN＋拡張 J2 12／13（J2-10 RED を FAIL
  として維持）・K 200／200 host＋52／52 real-core＋
  49／49 smoke・I-mirror 157／157・E2 22／22（C-scope）・L-final CONTRACT-CONFORMANT。
  本文の引用は counts／slots／stages／frames／steps のみ。
- 再現条件：probe `1093b7b` 自ビルド（extract sha は各席 §1／§4 に記録。
  F binary と bit-identical（O2）又は build-id delta のみ（M2／N2）。
  いずれも smoke 49／49 GREEN）、argv（§2 予算・schedule・commercial・cap 8・
  frame／step domain）、dummy halt labels、index 0／1／2 CUE、cold／warm native。
- 公開検証：host 200／200・real-core 52／52・smoke 49／49・correspondence 43／43・
  mirror 157／157 は synthetic／機構範囲の証拠。genuine 値は M2／N2／O2 の
  per-cycle 記録に限定。
- Sanitization audit（本正本 commit 前。repo 公開面のみ）：
  媒体タイトル・絶対パス・CUE名・ハッシュ・CRC・sector・音声・数値PC・バンク・
  レジスタ値・スタック値・RAM内容・LBA／track表・APICALL entry-PC数値の混入なし。
  index→内容対応表なし。grep audit 済み（§18 の記録コマンド）。
  #914 除去値の再引用なし。
- repo 書込みは本正本ファイルのみ。他ファイル不変。main 直接 commit なし。
  force-push・amend・history-rewrite なし。

## 18. 検証コマンド記録（本席＝Agent P）

- 基点検証：`git worktree add -b agent/wave10-genuine-canon <path> origin/main`
  → HEAD `11023f4`（#917 マージ済み）を確認。
- 一次合成の読取り：N-analyze summary（M2／N2／O2 pass-2＋tracer／GUI／
  correspondence／Gen3 の verdict 行・tally のみ。proprietary byte の copy なし）。
- Sanitization audit：禁止語 grep（下記コマンド。repo 公開面のみ。一般化済み
  パターン。proprietary byte・パス・名称を含まない）。通過後に commit＋push＋PR。

  ```sh
  git grep -n -i -E '\.cue$|\.iso$|/rom/|lba|track[_ ]?[0-9]|sector|\.wav$|\.ogg$|\.mp3$|bank|\.pce$|syscard' -- docs/genuine-blackbox-wave10-20261130.md
  echo "exit=$?"
  ```
  期待結果：本書の正当な記述（`.cue` 言及等）を除き、媒体固有値・パス・hash・
  sector 内容・音声・数値PC／バンク・レジスタ値の混入なし（ヒット行は一件ずつ目視確認）。
