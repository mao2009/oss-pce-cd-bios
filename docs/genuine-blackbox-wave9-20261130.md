# 純正BIOS受動観測正本 Wave 9（fused genuine TABLE 拡張・tracer CD開始・GUI構造観測）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
数値PC・スタック値・RAM内容・バンク値・レジスタ値）は公開物に含めない。
数値PC・バンク値の再引用は行わない（#914 R1-2 対応を継承）。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、Reference JSR 0/81、G5_OBSERVED=false、
ALLOW/DENY不変を維持する。

本書は Wave 5 正本（PR #912 系統）・Wave 6 正本（PR #914 系統）・
Wave 7 正本（PR #918 系統）を破棄せず、Wave 9 の新規観測
（fused genuine-TABLE 拡張・frame-tracer CD開始・GUI構造観測・
frame-aware synthetic検証・MCP/GUI経路記録）のみを追加する。
Wave 5/6/7 の既測値の遡及確定・合算は行わない。旧世代（Gen1/Gen2）の扱いは
Wave 3 正本の世代分離規則を継承する。媒体は全書で M0/M1/M2
（CUE ソート順 index 0/1/2。対応表はローカル限定・非公開）のみで呼ぶ。

## 1. 目的・基準・条件・世代

- 目的: 純正BIOSに対する受動観測の Wave 9 正本。fused genuine-TABLE の
  深度・媒体拡張、frame-tracer による CD開始の同一run証拠、GUI画面の
  構造観測、frame-aware synthetic検証の記録。互換主張・ABI昇格を含まない。
- 基準SHA: `aa032d9`（origin/main。本ブランチ `agent/wave9-genuine-canon` の基点。
  #912・#914・#918 マージ済み）。
- 観測プローブSHA: **`ddfe2dc`**（`agent/wave6-fused-probe` 系統、PR #917 R1-fix適用 head）。
  fused RUN-schedule＋TABLE プローブ（合成専用検証済み）の genuine 適用。
  Wave7-G の `b8fb27e` からの差分は R1-1/R1-2/R1-3 fix（§13）。
- frame-aware 実装SHA: **`15019b9`**（`origin/agent/wave9-frameaware`、C-only。
  D モジュールは別ブランチで merge 保留。**genuine適用なし・synthetic専用**。§12）。
- 固定版: Geargrafx `b49ae82a`、g++ 13.3.0（G/H の自前ビルドで source SHA 照合済み。
  J/K/L の desktop 経路も同一版）。
- ROM: 純正BIOS 1件 read-only（サイズ確認のみ。名称・ハッシュ非公開）。
- 媒体: ローカル `./rom/` CUE ソート順 index の M0/M1/M2（対応表はローカル限定・非公開）。
- 実行予算単位: fused はエミュレーション step 数（命令単発 stepping）。
  tracer は VBlank frame 数。**両者は換算しない**（§4）。
- Owner許可根拠: Wave9 §18（＝Wave5/6/7 範囲）。純正BIOS＋商用媒体 read-only、
  CUE明示ソート index、有限スケジュール、cold/warm native per-run、ローカル限定ログ。
  本書は根拠を記録するものであり、拡張しない。

## 2. 観測 matrix（全 run 一覧・verdict語彙）

verdict語彙: OBSERVED（conjunction充足の構造観測）/
ZERO_OBSERVED（valid＋complete-lossless＋table_total==0 の全区間ゼロ）/
NOT_OBSERVED（window内非検出。非存在の証明ではない）/
UNKNOWN（証拠不足）/ UNOBSERVABLE（現行機構で取得不能）/
UNOBSERVED（当該面の記録なし）/ NOT_RUN（未実施）/ BLOCKED（実施不能・理由記録）。

| run | 媒体 | 条件 | 予算 | TABLE verdict | CD verdict | INPUT |
|---|---|---|---|---|---|---|
| G-RUN-01 | M0 | `-` control | 10M steps | ZERO_OBSERVED ×2 | UNKNOWN（stage判定不能。PHASEゼロ＋終了時字段ゼロの狭義事実のみ。drive-level timeline は UNOBSERVABLE。§6b） | silent baseline（0行） |
| G-RUN-02 | M1 | `-` control | 1M steps | ZERO_OBSERVED ×2 | UNKNOWN（stage判定不能。PHASEゼロ＋終了時字段ゼロの狭義事実のみ。drive-level timeline は UNOBSERVABLE。§6b） | silent baseline（0行） |
| G-RUN-03 | M2 | `-` control | 1M steps | ZERO_OBSERVED ×2 | UNKNOWN（stage判定不能。PHASEゼロ＋終了時字段ゼロの狭義事実のみ。drive-level timeline は UNOBSERVABLE。§6b） | silent baseline（0行） |
| H-control | M1 | `-` control | 2M steps | ZERO_OBSERVED ×2 | UNKNOWN（stage判定不能。PHASEゼロ＋終了時字段ゼロの狭義事実のみ。drive-level timeline は UNOBSERVABLE。§6b） | silent baseline（0行） |
| H-pilot | M1 | `0p` RUN-hold | 2M steps | ZERO_OBSERVED ×2 | UNKNOWN（stage判定不能。PHASEゼロ＋終了時字段ゼロの狭義事実のみ。drive-level timeline は UNOBSERVABLE。§6b） | 発行＋反映＋完了（2行） |
| I-R1 | M0 | cold control `-` | 30f | UNOBSERVED（TABLE面なし） | NOT_OBSERVED（SCSI exact 0） | —（tracer面） |
| I-R2–R7 | M0/M1/M2 | cold/warm RUN f12h3 | 30f | UNOBSERVED（TABLE面なし） | OBSERVED（CD開始。§6） | 発行＋反映（tracer readback） |
| I-R8 | M2 | cold RUN f20h3 | 60f | UNOBSERVED（TABLE面なし） | OBSERVED（CD開始。§6） | 発行＋反映（tracer readback） |
| I-R9/R10 | M2/M0 | cold RUN f12h3 | 150f | UNOBSERVED（TABLE面なし） | OBSERVED＋拡張（§6） | 発行＋反映（tracer readback） |
| I-R11 | M2 | cold RUN f12h3 | 300f | UNOBSERVED（TABLE面なし） | OBSERVED＋plateau（§6） | 発行＋反映（tracer readback） |
| L-GUI | L-M1（匿名・index 非確定。M2 との対応付けなし） | cold＋RUN 1 press | 時間待機 | UNOBSERVED（TABLE面なし） | OBSERVED（GUI CD-DA再生の構造観測のみ。§9。onset conjunction ではなく CD_ACCESS_STARTED 判定に用いない） | 有限1入力のみ |
| K-MCP p1 | — | genuine path | — | NOT_RUN | NOT_RUN | BLOCKED-without-binary |
| K-MCP p2 | synthetic | MCP synthetic | — | NOT_RUN（genuine） | NOT_RUN（genuine） | PASS（synthetic） |
| E2 frame-aware | synthetic | 22-row matrix | steps | PASS（synthetic TABLE面） | 補助のみ（D-merge保留） | PASS（synthetic） |

- G/H fused run は全 cycle `reason budget` 終了（`halt_confirmed False`。
  budget消費であり halt/fault 診断ではない）。
- I tracer run は全 11 run PASS（core-trace lossless。§6）。
- L-GUI は cold boot のみ（warm path は NOT_RUN。範囲限定として記録）。
- frame-aware genuine run は NOT_RUN（synthetic scope のみ。§12）。
- matched control の定義: 同一媒体・同一 budget の control のみを matched と呼ぶ。
  M0 cold 30f（I-R1）を他媒体・他 budget へ一般化しない。

## 3. Wave7-G vs Wave9-G/H delta（明示記録）

- Wave7-G: probe `b8fb27e`、M0 のみ、budget 1M、schedule `-`＋`5p,8r`
  （pilot 初測。Phase 1 単一媒体）。
- Wave9-G: probe `ddfe2dc`、M0/M1/M2、budget 10M（M0）＋1M（M1/M2）、
  schedule `-` のみ（control・baseline拡張。step RUN pilot は**未実施**。
  進展信号なし→gate により非発火。理由記録あり）。
- Wave9-H: probe `ddfe2dc`、M1、budget 2M、schedule `-` control 対 `0p` pilot
  （同一媒体・同一budget の control-contrast＋pilot。INPUT `0p` は step 0 発火保証の
  SHORT-window pilot）。
- probe 差分（`b8fb27e`→`ddfe2dc`）は PR #917 R1-1/R1-2/R1-3 fix のみ。
  #917 R1 が Wave7-G 既測へ遡及影響しないことは Wave7 正本 §13 の独立監査で記録済み。
  本書はその監査を引用し、再監査・再実行しない。
- TABLE verdict の変化なし: Wave7-G 全 cycle ゼロ → Wave9-G/H 全 10 cycle ゼロ
  （window限定。深度・媒体の拡張であり、ゼロの一般化ではない）。
- Wave9-H の control-vs-pilot delta は TABLE/CD 両面で nil（同一値。
  「RUN効果なし」の証明ではなく、SHORT-window での観測等価。§10）。

## 4. frame/step 対応契約（H-map拘束）

- step index は frame 番号ではない。frame 番号は harness loop
  （`RunToVBlank` 境界）の counter、step index は `(cycle, step)` timeline の
  命令 index。唯一の合法 bridge は master-clock 単方向
  （N free frames ≡ clock-C までの step 実行）。逆方向（frame N ≡ step S）は不存在。
  **frame→step renumbering は禁止**（Wave5 f6/f40 frame番号の step流用なし。
  Wave9 G/H 遵守）。
- frame-tracer の作動/読取り: VBlank 境界の単一 press/release 対。
  INPUT readback は harness作動の readback であり、BIOS受理の証拠ではない。
- fused probe の作動/読取り: step-indexed schedule 文法（`Np,Nr`、上限あり。
  不正→rc 2、guest実行前 fail-closed）。loop-top で public
  `KeyPressed`/`KeyReleased`＋`IsKeyPressed` readback を同一 `(cycle, step)`
  timeline 上で TABLE/PHASE/RUN と記録。INPUT 行は harness作動 readback であり、
  BIOS受理の証拠ではない。step-window の genuine guest可観測性は
  UNMAPPED（synthetic guest の read-point map のみ存在）。
- tracer で確立した press set（f2 早期/hold・f6 hold 2/6・f12 hold 3・
  f20 hold 3・f40 hold 2/3）と fused で確立した schedule set（`-`・`5p,8r`・`0p`）は
  **別 timeline の別集合として保持し、等置しない**。
- warm +1 caveat: fused warm転送 step は cold に対し +1（entry-boundary pattern）。
  tracer warm は cold の CD構造を再現（reset frame 分の1 event差のみ。
  reset frame の SCSI帰属は UNKNOWN）。**cycle間の index等価は主張しない**。
  構造 conjunction のみ cycle毎に記録する。

## 5. cold/warm・INPUT 発行/反映/完了

- G 全3 run・H 全2 run: cold/warm native per-run 2 cycles。TABLE total・
  nontable total・end-state・CD範囲は cycle間で同一値（step index の +1
  entry-boundary offset を除く）。warm等価の証明ではなく、観測等価の記録。
- INPUT 発行: schedule＋parser（`-` は 0 event、`0p` は 1 event）。
  H-pilot `schedule_complete True`（発行→実行の完了。BIOS受理ではない）。
- INPUT 反映: `IsKeyPressed` readback。`-` は 0行 silent released baseline。
  `0p` は cold/warm 各1行（press・readback true）。H-control 対 pilot で
  transfer skeleton（step/caller/entry/slot/sp/stack の同定構造）は同一。
  readback==action は同一run内のみの事実。
- genuine の (c)guest読取り・(d)BIOS受理 link は UNKNOWN/UNOBSERVABLE（現行 fused 機構に
  genuine経路の読取り・受理証拠なし。no-input `-` の (c) のみ N/A〈読取り対象なし〉）。
  INPUT readback true ⇒ 受理の推論を禁止（PR#911 §4）。cold/warm 分離記録。

## 6. CD開始の同一run証拠（tracer）vs fused終了時範囲（分離・非合成）

### 6a. frame-tracer CD証拠（TABLE-blind。TABLE verdict は UNOBSERVED）

全 run core-trace lossless（gap/discontinuity/lost 0。SCSI最大値は MEASURED exact。
ring-overflow run も累積 core 字段で extension 主張）。

- I-R1（M0 cold 30f control `-`）: cd event 0、SCSI最大 MEASURED 0（exact・gap-free）、
  wram相関なし → **NOT_OBSERVED**（window限定の CD静寂。非発生の証明ではない）。
- I-R2–R7（M0/M1/M2 × cold/warm、RUN f12h3、30f lossless full-retention）:
  全6 run で **onset＝press frame＋1**（frame 13）に cd event 列＋SCSI最大
  MEASURED 24＋wram相関（onset frame一致）。warm は cold を再現
  （reset frame 分の1 event差のみ）。→ **OBSERVED**（retained cd event＋
  MEASURED SCSI＋wram相関の conjunction。各 run 独立に充足）。
- I-R8（M2 cold RUN f20h3 60f）: onset frame 21（＝press＋1）＋第二群、
  SCSI最大 24 → **OBSERVED**（timing一般性の matrix replication。n=1/cell）。
- I-R9（M2 150f）/R10（M0 150f）: 累積 wram＋cdrom_ram 相関進展 →
  **OBSERVED＋拡張**（retained window は late-only。extension は lossless
  累積字段のみに依拠）。R10 の card_ram 相関対は M2 と異なる第二相の
  媒体差として記録（n=1。分岐証明ではない）。
- I-R11（M2 300f）: wram相関＋cdrom_ram相関の進展後、実行継続下で
  新規相関 frame なしの plateau（hang/stop/CD死の断定不可）→
  **OBSERVED＋plateau**。mapped-WRAM PC の HANDOFF candidate hint 1件は
  hint のみ（移転確定ではない。他 run へ輸出しない）。
- control-vs-RUN 参照対照: R1（M0 cold 30f control `-`、MEASURED 0）対
  R2–R8（MEASURED 24）。matched control（同一媒体・同一 budget）は
  同一条件の cell のみ（例: M0 cold 30f の対照）。他媒体・他 budget
  （例: M2 60f I-R8）との対照は matched ではなく参照対照
  （reference contrast、n=1/cell）であり、因果帰属は仮説に留める。一般化しない。

### 6b. fused RUN終了時 CD範囲（狭義。進展なし）

- fused probe の CD範囲は Gen3 `PHASE` 行＋同一run RUN終了時 SCSI 字段のみ
  （warm-reset frame は除外。per-frame SAMPLE/CD snapshot は fused 機構になし）。
- Wave9-G 全6 cycles・H 全4 cycles: PHASE行ゼロ・HITゼロ・終了時 SCSI/load/IRQ
  全ゼロ（狭義の sampled-field 記録。§2）。→ stage verdict は **UNKNOWN**
  （#911 §4＋Wave7正本 §§5/6 を継承。fused の PHASE/HIT沈黙＋終了時字段では
  drive-level onset の有無は判定不能。時系列帰属は fused 機構上 UNOBSERVABLE。
  CD非アクセスの主張はしない。非発生の証明ではない）。
- 帰結: fused面は SHORT step深度で TABLEゼロ（§7）＋上記狭義 CD字段ゼロのみを測り、
  tracer面は frame深度で CD開始 onset conjunction を測る（§6a）。両範囲は disjoint
  （steps vs frames、終了時字段 vs per-frame snapshot）であり、
  **「RUN→CD→TABLE」到達の合成主張はしない**。CD-start-success＋TABLE の
  same-run 達成は NOT achieved（同一 timeline の INPUT＋CD＋TABLE triple は未観測。
  §14 H2）。GUI CD-DA再生観測（§9）は onset conjunction とは別件であり、
  CD_ACCESS_STARTED 判定に用いない。tracer CD進展 window の TABLE挙動は
  UNOBSERVED（fused gap の現数値つき再述）。

## 7. TABLE slot/counts/first-order（ゼロ＋同一run順序注記）

- 全 fused genuine run（G 10M/1M/1M、H 2M control/pilot）: `table_total 0`、
  81-slot hist 全ゼロ、jsr/jmp/confirmed sub-count 全ゼロ。
  valid＋complete-lossless → **ZERO_OBSERVED**（10 cycles。実行範囲限定）。
  本ゼロは判定範囲内ゼロ（Wave7 正本 #918 §4 の eligible logical caller 帯・
  entry 3-byte aligned slot 0–80 の範囲に限定。範囲外の呼出しの不存在は主張しない）。
- (β)規則: ゼロ TABLE は valid＋complete の下では有効な結果であり、非結果ではない。
- first-order（detail window `[0,8)` per cycle、cap による truncation あり）:
  cold 先頭8件の到着 step 列＋warm +1 offset、caller/entry band・stack check一致は
  各 run の same-run record として一致（cross-run 到着証明ではなく、
  medium-independence の証明ではない。n=1/cell。一般化しない）。
  H control↔pilot の transfer skeleton も同一（INPUT/CAP schedule字段のみ差分）。
  window外の順序・分布・周期性は UNOBSERVED（定常spinは仮説としない）。
- nonzero TABLE slot は全 fused genuine run に存在しない。order 対象なし。
- control-vs-pilot delta nil: H `0p` vs `-`（M1/2M）同一値、Wave7 `5p,8r` vs `-`
  （M0/1M）同一値。nil delta は観測等価の記録であり、「RUNのTABLE効果なし」の
  証明ではない（window限定）。

## 8. validity/complete/drain/gaps

- G/H 全 cycle: `detector_valid_over_full_range True`、`table_complete True`
  （budget終端 exact-once drain 込み lossless。B1終端 drain は construction）。
- drain整合: detail `recorded＋dropped＝table＋nontable` が exact-once
  （cap-only truncation。GENUINE run の dropped は cap 上限のみ。未発行 schedule 0、
  PHASE cap 未使用）。
- nontable total は watch-activity 量（budget 増に伴う線形増。TABLE/CD信号ではない）。
  Gen3 no-input matrix（20M–640M）は Wave6 正本 §4 で CLOSED
  （15 runs×cold/warm＝30 cycles FINAL。全完了 cycle per-cycle ZERO_OBSERVED。
  #914 マージ済み）。本書の再測対象外。引用のみ（§11）。
  TABLE-under-RUN（Gen3-depth RUN）は別件であり UNOBSERVED のまま。
- tracer ring: R9–R11 は retained EVENT detail が late-window のみ（cap overflow）。
  extension 主張は lossless 累積/core-trace 字段のみに依拠（retained late-only での
  順序主張なし）。
- INPUT 行の tracer PASS ログは validator-consumed（persist なし）。
  発行/反映の再検証は PASS-gating＋private raw stdout（local-only）に依拠する旨を記録。

## 9. GUI 画面観測の結果（Agent L・構造 class のみ）

- 条件: GUI 観測用 medium 1件（CUE index 非確定のため匿名 label L-M1 で記録し、
  M2 との対応付けは主張しない）、cold boot、有限 RUN 1 press（press_and_release）、
  以降は status read＋screenshot のみ。stop rule 遵守（game-start 入力なし）。
- #1 syscard-boot: genuine System Card boot/version 画面（静的 pre-menu）。
  構造 class: syscard-boot。
- #2 disc-boot transitional: game-boot 権利 notice 画面。frame 幅が #1 と異なる
  （CD boot 時の video-mode switch）。構造 class: disc-boot transitional。
- #3 opening-candidate: 全面 illustrated opening scene（untitled・pictorial。
  CD-DA 再生裏付けあり）。title text なし。構造 class: opening-cinematic frame。
- M5 未充足: #1–#3 のいずれも title 画面ではない。#3 は OBSERVED
  （opening-candidate）まで。title 主張なし。human/Owner 確認なし。
- PNG bytes は local eyeball 後 discard（repo/PR/issues への持出しなし）。
  媒体 lstat before==after（read-only 遵守）。

## 10. 段階 verdict（PR#911 §4 の8段階・Wave9 run 対象）

| 段階 | verdict | 根拠 |
|---|---|---|
| BIOS_BOOT | OBSERVED | 全 fused step で実行前進（budget 終了）。boot成功の主張ではない |
| SYSTEM_CARD_READY | UNKNOWN（証拠不十分）/UNOBSERVABLE（確定手段なし） | GUI 観測手段は存在する（L #1–#3 の構造観測あり）が、M5 conjunction 不充足のため ready 確定に足る証拠なし。L #1 は syscard-boot class の構造観測であり ready 確定ではない |
| RUN_INPUT_ACCEPTED (a)発行/(b)反映/(c)guest読取り/(d)BIOS受理 | OBS/OBS/条件分岐/UNK | G/H `-`・`0p`。(a) schedule＋parser。(b) 0行 baseline／`0p` 2行 readback==action（同一run内のみ。cold/warm 分離）。(c) no-input `-` は N/A（読取り対象なし）。RUN `0p` は UNKNOWN/UNOBSERVABLE（genuine 経路の読取り手段なし。cold/warm 分離）。(d) fused受理証拠なし→UNKNOWN（cold/warm 分離）。BIOS受理の主張ではない |
| CD_ACCESS_STARTED | OBSERVED（tracer onset conjunction のみ）／ UNKNOWN（fused範囲） | tracer: R2–R8 onset＋MEASURED SCSI＋wram相関の conjunction（同一run毎。§6a）。fused: PHASEゼロ＋終了時字段ゼロは狭義事実のみ（§6b）。#911 §4 により stage 判定は UNKNOWN（drive-level timeline は UNOBSERVABLE）。両者は別 timeline の別証拠であり合成しない。CD-start-success＋TABLE same-run は NOT achieved。GUI CD-DA観測（§9）は onset conjunction と別件 |
| IPL_PROGRESS | UNKNOWN | INFO/BODY/IPLJMP 記録なし（非TABLE移動からの推定を禁止） |
| GAME_CONTROL_TRANSFER | UNKNOWN | fused probe に HANDOFF 検出機構なし（機構不在）。I-R11 hint は candidate のみ（確定ではない。他 run へ輸出しない） |
| GAME_TITLE_OBSERVED | UNKNOWN/UNOBSERVABLE | M5 conjunction 未充足。G5_OBSERVED=false 維持。L #3 は opening-candidate の構造観測であり title 確定ではない |
| GAME_STARTED | UNKNOWN/BLOCKED | S7未確定・ゲーム開始入力は保留（stop rule 遵守） |

## 11. Wave5–7 delta（引用・非重複）

- 本書は Wave5/6/7 正本（現 main 在）を破棄せず、値を再掲・合算しない。
  世代分離規則（Gen1/Gen2 との混在・合算禁止、Gen2 terminal gap UNKNOWN 保存）を継承する。
- Wave5（PR #912 系統）: press-timing 基礎（early/hold inert vs late onset）、
  RUN-ready f40 proxy、画面 UNOBSERVABLE 規律。Wave9-I の f12/f20 onset＋1 は
  同一 design の matrix replication であり、Wave5 値との因果合成はしない。
- Wave6（PR #914 系統）: onset-next-frame replication、hold-invariance、
  cold/warm 再現性、150f/300f/600f 拡張＋plateau＋HANDOFF hint-only 規律。
  Wave9-I R9–R11 は同 design の 150f/300f 再観測（600f は NOT_RUN）であり、
  hint の cross-run 合成はしない。
- Wave7（PR #918 系統）: fused genuine-TABLE 初測（`b8fb27e`・M0・1M・
  `-`＋`5p,8r` pilot）。Wave9-G/H は同一 design の深度・媒体拡張
  （§3）。Wave7-G の READY監査・R1影響監査は Wave7 正本 §13 の記録を引用する。
- Gen3 no-input matrix（20M–640M）は COMPLETE（Wave6正本 §4:
  15 runs×cold/warm＝30 cycles FINAL。#914 マージ済み）。Gen3-depth
  TABLE-under-RUN は UNOBSERVED のまま（no-input complete とは別 matrix。
  RUN schedule 未 fused の genuine run なし）。本書は拡張しない。

## 12. frame-aware C＋E2＋F（synthetic scope。D-merge 保留。genuine 適用なし）

- C 実装 `15019b9`（`origin/agent/wave9-frameaware`）: 新規1 file（+784/-0）。
  #917 file・gate・ledger・spec 無改変。入力境界は public controller API のみ。
  由来 frame accounting（FRAME/INPUT 対応記録、edge-trigger、由来 rollover 明示）。
  commercial hex-free（C++ boundary guard）。
- E2 pass-2: landed SHA 再構築＋pinned real-core＋synthetic guest で
  **22/22 PASS（C-scope のみ: 必須 14＋既往 8。D-merge・統合検証は保留）**
  （try-1 の budget不足は開示の上で修正再走）。
  CDSNAP は sample-time AUXILIARY scope。event-time 帰属は D-merge 保留
  （FOLLOW_UP。黙って吸収しない）。C-only と統合を分離記録する。
- F final review: I1–I3（diff分離）PASS、FA-01＋R1（契約適合）PASS、
  O1/O2（sanitization）PASS、C1–C3（Gen3 regression）PASS。
  残る hard gate は D1/D2/D4 correspondence checks（本名称は対応確認の check 群を指し、
  G5_OBSERVED=true を前提条件としない。step-primary vs
  `run_input_guest` frame-primary の press/release-set 等価 sweep。E/F host-mirror
  要。未走）。
- **genuine frame-aware run は NOT_RUN**（synthetic のみ。#919 PR 未 open。
  D `79e4647` は別 branch で merge 保留）。本正本の TABLE/CD verdict に
  frame-aware 値を混入しない。

## 13. J env＋K MCP 経路記録（2段階）

- J（P1 env）: user-space で CMake＋SDL3＋desktop tree を解決（sudo なし・
  repo 無改変）。Verdict FEASIBLE。J は env のみ（genuine run なし）。
- K pass-1（J binary 不在時）: skeleton client の dry-run＋schema validation。
  genuine path は **BLOCKED-without-binary**（exit 3。PASS 詐称なし）。
  host suite（fake server）は 17 tests OK（real-core 証拠ではない）。
- K pass-2（J binary 到着後）: live desktop binary に対する MCP stdio validation
  **synthetic PASS**（connect・tools/list 87 tools・load/pause/reset/status・
  screenshot・controller_button・trace。synthetic HuCARD のみ。`./rom/` 非接触）。
  genuine boot は NOT attempted（CUE/media in-task なし・許可再確認不能 →
  BLOCKED-by-precondition。stop rule 遵守）。
- L（K pass-2＋J env 再利用）: genuine GUI 観測を実行（§9）。K 時の BLOCKED と
  L 時の実行は**別 run・別条件の記録**であり、K の BLOCKED を遡及 PASS にしない。
- 既知 limitation: `read_memory`/`get_disassembly` の arg 形式は live server で
  未解決（rpc_error）。code 可視性は trace＋status による（server source 照会が
  follow-up）。

## 14. 互換示唆（H1–H5。ABI昇格なし）

H1–H5 は F-fareview §3 の evidence-honesty checklist を互換示唆の frame とする。
Reference JSR 0/81、genuine ABI VERIFIED 0/81、`release_eligible=false`、
G5_OBSERVED=false、ALLOW/DENY は不変。観測≠検証≠release。

- [ ] H1. frame/step honesty — STANDS（Wave9 で timeline 対が拡大。
  RUN timing の引用は timeline 明示（frame-tracer fN vs fused step N）を必須とし、
  cross-timeline 換算を禁ずる）。
- [ ] H2. no same-run causality — STANDS（gap は精密に bound されたまま。
  tracer INPUT＋CD conjunction と fused INPUT＋TABLE conjunction は別 timeline の
  別証拠。同一 timeline の INPUT＋CD＋TABLE triple は未観測。次の falsifier は
  同一 fused run での nonzero TABLE または nonzero PHASE/HIT/load）。
- [ ] H3. vocabulary discipline — STANDS（OBSERVED は conjunction充足のみ。
  NOT_OBSERVED の非存在への昇格禁止。TITLE/STARTED は M5/S7 conjunction のみ）。
- [ ] H4. anti-fallacy — STANDS（API≠title、画面変化≠title、synthetic≠commercial、
  emulator≠hardware、historic≠現variant、単一媒体≠全体。Wave9 全 run で遵守）。
- [ ] H5. gates untouched — CONFIRMED UNCHANGED（§15）。
- 互換示唆の上限: 「表示条件下の観測構造」まで。ABI/release 昇格は Wave9 から
  生じない。将来の fused nonzero-TABLE・HANDOFF確定は observation として入り、
  gate 変更ではない。

## 15. 未解決＋FOLLOW_UPs

- FU-1（hard）: D1/D2/D4 correspondence checks（本名称は対応確認の check 群を指し、
  G5_OBSERVED=true を前提条件としない。E/F host-mirror＋hold sweep。
  frame-aware arrival-timeline 主張の前提）。
- FU-2: D `geargrafx_fused_cd_timeline.h` merge（event-time TRACE_SCSI 消費。
  C の feed point での textual collision 確認要）。
- FU-3: fused genuine RUN-schedule run の progress-signal gate 継続
  （nonzero TABLE または nonzero PHASE/HIT/load のみ発火。信号なし→拡張しない）。
- FU-4: Gen3-depth（20M–640M）TABLE-under-RUN（現状 UNOBSERVED。Gen3 no-input
  matrix の COMPLETE（15 runs/30 cycles FINAL。#914 マージ済み）とは別件。
  許可＋synthetic smoke＋commercial hex-free＋lstat 対の現 gate 下でのみ）。
- FU-5: MCP `read_memory`/`get_disassembly` arg 形式の server source 照会。
- FU-6: GUI warm-boot path（L は cold のみ。許可＋有限入力の現 gate 下でのみ）。
- n=1/cell（I/G/H。Gen3 no-input 深度を除く）。一致・差異は single-sample の
  対照記録であり、統計主張・ medium-independence 証明としない。

## 16. Gates（不変）

- Reference JSR 0/81、genuine ABI VERIFIED 0/81、`release_eligible=false`、
  G5_OBSERVED=false（L #3 は opening-candidate の構造観測であり title 確定ではない。
  M5 conjunction 未充足）、ALLOW/DENY不変。観測≠検証≠release。
- 観測事実の主張・ABI契約の昇格を含まない。マージ判断は owner 権限。
  本書は merge しない。

## 17. 系統記録（#911・#912・#914・#918・#917・#919・#915・#916）

- **#911 §4**: 8段階到達判定・証拠帰属規則・UNOBSERVABLE 列挙・却下断定集の典拠。
  本書 §10 の段階表は同 §4 の契約に従う。
- **#912 系統**: Wave5 正本 PR。R2 warm範囲・blocker記述の修正を記録する
  （sole-writer 規則のもと適用）。本書は Wave5 値を再掲しない。
- **#914 系統**: Wave6 正本 PR。R1 cold-warm 範囲・tally qualifier の修正を記録する。
  除去値の扱いは Owner 決定済みとして記録する（Issue #914 コメント 7270157574:
  既公開履歴の残存を限定的な例外として受容し、統合時は squash merge を採用。
  履歴は消去されたものとして扱わず、履歴改変・force-push は実施しない。
  一般的な公開規則の緩和ではない）。統合コミット `c6282d8` は当該方針のもとでの
  squash 統合である。最新差分の公開ゲートは引き続き厳守し、除去値を再引用しない。
  実際のマージは別途明示指示を待つ（本書は merge しない）。
- **#918 系統**: Wave7 正本 PR。本書の基点 main（`aa032d9`）に含まれる。
  Wave7-G READY監査・#917 R1影響監査は Wave7 正本 §13 を引用する。
- **#913 / PR #917**: fused probe の synthetic 検証 PR。状態 OPEN。
  **マージ判断は owner 権限。本書は merge しない。**
- **#919**: frame-aware design（Track C）。実装 `15019b9`・E2 22/22（C-scope のみ:
  必須 14＋既往 8）・F final は synthetic scope で PASS（§12）。PR 未 open。
  D `79e4647` の merge・統合検証は保留（C-only と統合を分離記録）。#919 の
  synthetic-PR 受理は genuine 許可と独立であり、title/G5 への昇格を理由に
  本 PR を留めない。新規 raw 開示・ABI 昇格なし。
- **#915**: GUI/MCP screenshot-gate survey（proposal）。L は同 gate のもとで
  §9 の構造観測を実行した（M5 未充足・stop rule 遵守）。
- **#916**: 並列運用停止規則（own-PID のみ。broad pkill 禁止）。G/H/I の run は遵守
  （child PID のみ・全 reaped）。

## 18. 媒体完全性・repo衛生・sanitization audit

- lstat before==after: G（46 records）・H（27 records）・I（全11 run
  `media_unchanged=true`）・L（3 paths 一致）。CUE/BIN 書込みなし。
  全 seat の worktree は clean（repo 書込みは本正本 commit のみ）。
- 本正本 commit 前の sanitization audit（grep 実施・結果クリーン）:
  媒体タイトル・絶対パス・CUE名・ハッシュ・sector・音声・数値PC・バンク値・
  レジスタ値・スタック値・RAM内容の混入なし。M0/M1/M2 呼称のみ。
  #914 除去値の再引用なし。

## 19. 残存リスク

- n=1/cell（I/G/H。Gen3 no-input 深度を除く。§15 参照）。per-cycle 値の一致確認に留め、平均化しない。
- fused genuine は SHORT step深度のみ（最大 10M）。深窓・Gen3-depth RUN は未観測。
- step-window guest可観測性は genuine BIOS 上未 mapping（synthetic のみ）。
- tracer 150f/300f の retained detail は late-window のみ（extension は
  lossless 累積字段のみに依拠）。
- emulator 観測は hardware 証明ではない。title/gameplay 主張なし（M5 未充足）。

## 20. 推奨次手順

- 進展信号（nonzero TABLE: first slot/counts/同一run順序/repro、または
  nonzero PHASE/HIT/load）が出た場合のみ、同一 gate のもとで延長・他媒体へ拡張する。
  信号なし→拡張しない。
- FU-1→FU-2 の順で frame-aware 側を進める（FU-1 未通過の arrival-timeline 主張禁止）。
  genuine frame-aware run は FU-1・FU-2 通過＋許可再確認まで NOT_RUN のまま。
- マージはしない。本書PRは supervisor が開く。

## 21. 証拠目録・再現条件

- 一次合成（本書の唯一の典拠）: Agent N evidence analysis（Wave9 Track I。
  本書は同 verdicts に従う）。G/H/I/L/J/K/C/E2/F の raw は各 seat の
  local-only（repo外。公開物の典拠は本正本の構造 verdict のみ）。
- 再現条件: owner許可（Wave9 §18 範囲）＋read-only media＋明示 CUE index＋
  有限 schedule＋cold/warm native per-run＋local-only log。Pinned core・g++・
  probe SHA は §1。genuine frame-aware 再現は NOT_RUN（gate 未通過）。
- 派生ログは `/tmp` 限定。公開は構造的集計のみ。
