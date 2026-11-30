# 純正BIOS受動観測正本 Wave 5（RUN入力つき・Gen3再観測＋到達段階判定）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
caller/entry の数値PC・スタック値・RAM内容）は公開物に含めない。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、G5_OBSERVED=false を維持する。

前回正本 `docs/genuine-blackbox-wave1-2-20261129.md`（記録window先頭64件のみ確定）、
`docs/genuine-blackbox-wave3-20261129.md`（Gen1/Gen2、terminal除外CONDITIONAL_ZERO）を破棄せず、
本書は以下を追加する。(a) Gen3 producer（#905）による入力なしmatrix再観測の確定値、
(b) PR #911 §6のRUN入力実験（Control/RUN-Early/Hold/Ready＋late）の段階別到達判定、
(c) 観測機構gap（fused probe不在）の確定と最小補完設計の所在。
旧run（Gen1/Gen2）への遡及確定はしない。世代間・pre/post-fix runの混在・合算を禁ずる。

## 0. 観測目的・許可・位置づけ

- 目的：RUN入力なし/ありでの純正BIOS動作、System Card→タイトルへの進行、実際に使用される
  BIOS TABLE API（番号・順序・回数・再現性）を観測し、互換BIOSの実装優先順位の根拠とする。
- 許可（本タスク§2のOwner明示許可を根拠として記録）：純正System Card BIOSの実行、
  `./rom/` 内3商用媒体への読取り専用アクセス（CUE index明示）、通常コントローラ操作としての
  有限RUN押下・保持・解放・再押下、冷温リセット、ローカル限定の画面確認・ログ取得。
  禁止（逆アセンブル・改変、ゲスト注入、内部コード直接呼出し、固有情報の混入、ABI昇格、
  安全ゲート緩和）の遵守は、各Agentの記録に加え、Fレビュー（公開時点の既着分）およびWave6 B-audit（B-summary・C-summary・E・A-remainderの初回独立レビュー）が確認した。Supervisorの再確認は独立レビューと区別し、§9に記録する。
- 設計根拠：PR #911 `docs/run-button-experiment-design.md`（§4の8段階conjunction・anti-fallacy規則、
  M5タイトル規則、fused gapの二択）。本書は実測正本であり設計の再掲ではない。

## 1. 基準・条件

- 基準SHA：`e7a7726`（origin/main、PR #911統合）。開始HEAD＝`e7a7726`
  （supervisor worktree `wave5-supervisor`、detached・クリーン）。
  終了HEADは本PRの canon commit（`e7a7726` からの単一doc追加のみ）。
- producer世代：本書の全TABLE値はGen3（#905マージ済みdrain-fix：loop-top評価＋終了時exact-once
  drain、cap非依存集計）。(β)規則：valid && complete-lossless(drain含む) && table_total==0 の
  場合のみZERO_OBSERVED。Gen1/Gen2 runは本書に含めない（旧値はWave 3正本のまま保存）。
- 固定版：Geargrafx `b49ae82a`、cc65 `71746c8`、g++ 13.3.0。
- プローブ：
  - `tests/integration/geargrafx_table_entry_probe.cpp`（Gen3 TABLE集計：`table_total`/
    `nontable_total`/`table_hist[81]`/`TABLE_SUMMARY`/`detector_valid_over_full_range`、
    予算上限2G）
  - `tests/integration/geargrafx_frame_tracer.py`＋`geargrafx_frame_tracer.cpp`
    （frame単位実行・`RunToVBlank`境界・単一press/release対＋INPUT readback・SCSI/CDイベント・
    HANDOFF candidate hint。TABLE面なし）
  - `run_input_guest`系は合成fixture専用のため純正runには未使用（fused gap§6）。
- ROM：純正BIOS 1件 read-only（256KiB＋512ヘッダのサイズ確認のみ）。
- 媒体：匿名M0/M1/M2（同一リポジトリ `./rom/` のCUE 3件ソート順 index 0/1/2に対応。
  対応表はローカル限定・非公開）。各run前後で lstat 照合（全run `media_unchanged=true`）。
- labels：ダミーhaltのみ。`api_unimplemented` なし。
- 出力：全てGit管理外（`/tmp/wave5/*`）。公開は構造的集計のみ（slot・件数・verdict・
  停止分類・再現条件）。生ログ・商用画面・CUE名略称つき文件名は非公開（§9 MB-2）。

## 2. 実行サマリ

### 2.1 Gen3入力なし再観測（Agent A、exact-once drain、cold/warm、入力`-`）

| 予算 | 媒体 | probe | wall/run | table_total/cycle | nontable/cycle | validity | 終了 |
|---|---|---|---|---|---|---|---|
| 20M | M0/M1/M2 | table | 約28秒 | 0 | 702 | valid+complete | budget |
| 80M | M0/M1/M2 | table | 約112秒 | 0 | 2758 | valid+complete | budget |
| 160M | M0/M1/M2 | table | 約223–226秒 | 0 | 5499 | valid+complete | budget |
| 320M | M0/M1/M2 | table | 約452–489秒 | 0 | 10982 | valid+complete | budget |
| 640M | M0のみ | table | 約919秒 | 0 | 21947 | valid+complete | budget |

- 全13 runs（各cold/warm＝26 cycles）で `rc=0`、`phase=0`、`load 0/0`、`table_hist[81]`全ゼロ、
  cold/warm完全一致。各runは(β)でZERO_OBSERVED（当該runのGen3全区間のみ）。
- 未実行（FOLLOW_UP、#635へ移管）：640M × M1/M2。旧Gen2のterminal除外値はUNKNOWNのまま
  保存し、本再観測で遡及確定しない。

### 2.2 RUN入力実験（Agent B/C、frame tracer、層別完全性つき）

- 証拠範囲の限定（Wave5/Wave6混在禁止）：本書のRUN主張はWave5実測セル（`/tmp/wave5/B-gui` 19 runs・`/tmp/wave5/C-runschedule` 15 runs）のみに基づく。Wave6 H-timing（`/tmp/wave6/H-timing`、f6/f40再現・warm2・hold比較の15 runs）は別タスクの独立観測であり、本正本の証拠ではない。Wave6値を本書の分母・再現性主張に合算しない。
- 完全性の層別（C/B全runをローカルraw再照合。exact-claimは集計層に限定）：
  (i) core-traceは全C/B runでgap-free（`lost=0`、`gap_frames=0`、
  `discontinuity_frames=0`、MEASURED）。(ii) SCSI集計 `max_frame_scsi_events` は
  全C/B runでMEASURED exact（core-trace gapなしを条件とするexact。run別に0/12/24）。
  (iii) 保持ring（`events` listing、容量256）はoverflow runで欠落あり。
  保持listingの欠落区間から不存在を証明しない。
  保持欠落（pushed/retained/dropped、保持span）：control f30は1欠落
  （frame coverage 1–30は維持）；control f150は49欠落（保持span 23–150、
  listing欠落1–22）；RUN-Ready f150は208欠落（保持76–150、欠落1–75）；
  RUN-Ready f300は1263欠落（保持288–300、欠落1–287）；RUN-Ready f600は
  13298欠落（保持594–600の7 framesのみ、欠落1–593）。
  B 8f/60f全runおよびC 60f全run（初期応答runを含む）はdropped=0で3層とも完全。
- CD_STARTと後続RAM継続の分離（PR #911 §4のgap-free同一run drive-level規則）：
  CD_STARTの根拠は同一runのcd events＋SCSI maxのdrive-level conjunctionのみとし、
  cdrom_ram更新（継続）は別判定とする。初期応答runの対応づけ：B RUN-late 8fは
  cd 16＋SCSI max 12（dropped=0）でCD_START、cdrom_ram 0は継続NOT_OBSERVED；
  C RUN-Ready 60fはcd 44＋SCSI max 24（dropped=0）でCD_START、cdrom_ram 0は
  継続NOT_OBSERVED。0継続はCD_STARTを否定しない。

- GUI確認：画素/framebuffer/VCE/音声手段なしのため SYSTEM_CARD_READY の画面確定は
  UNOBSERVABLE（理由記録）。公開入力APIによる観測へ継続（指示通り）。
- 入力検証：全RUN runで発行→`IsKeyPressed` readback（press→true/release→false）がPASS。
  guest読取り(c)とBIOS受理(d)はfused不在のためUNOBSERVABLE（link分離§3）。
- 条件（B：press f6/hold2＝RUN-late、press f2/hold2＝early・hold6、control `-`、warm-reset対照。
  C：press f40/hold2＝RUN-Ready proxy、press f2系＝early/hold、control、warm対照）：
  短予算先行（8f/30f/60f）、進展条件のみ延長（60f→150f→300f→600f）。連打・無制限掃引・
  最大予算一斉実行なし。

| run群 | CD events | SCSI max/frame | cdrom_ram更新 | 対照との差分 |
|---|---|---|---|---|
| Control 8/60f（dropped=0で3層完全。B：3媒体cold 8f/60f各n=1＋A warm 8f n=1。C：M0/M1/M2 cold f60各n=1・M2 warm f60 n=1） | 0（3層完全） | MEASURED 0（exact） | 0 | —（boot prefix、bank-1 loop域） |
| Control f30（C、M2 cold n=1、pilot、dropped=1） | 0（保持listingの範囲のみ。1 evictedのため不存在証明なし。保持span 1–30のframe coverageは維持、pushed 65/retained 64） | MEASURED 0（exact、lossless集計層。core-trace gap-freeが条件） | 0 | 延長対照（window限定）。§2.2保持欠落のcontrol f30＝1欠落runと同一runであり別runではない |
| Control f150（C、M2 cold n=1、dropped=49） | 0（保持listingの範囲のみ。49 evictedのため不存在証明なし） | MEASURED 0（exact、lossless集計層） | 0 | 延長対照（window限定） |
| RUN-early/hold（f2開始。B 3媒体cold 8f各n=1・C M2 cold f60各n=1） | 0 | 0 | 0 | controlと全サンプル同一（不活性） |
| RUN-late f6→（B 8f、3媒体cold各n=1。B warm RUNはNOT_RUN） | 16（f7:3、f8:13、CD_START根拠） | 12（MEASURED exact、CD_START根拠） | 0（継続NOT_OBSERVED、STARTとは分離） | f6-7でPC/bank/clock分岐、3媒体cold再現 |
| RUN-late 60f（B、3媒体cold各n=1、dropped=0で完全） | 55–66（第二・第三phase） | 24 | M0:2、M1:8、M2:0 | 媒体別第二phase形状差 |
| RUN-Ready f40→（C f60、4 cells各n=1） | 44（f41–44、CD_START根拠。保持listingはdropped=0で完全） | 24、PHASE{0,3,4}（MEASURED exact・lossless集計層、CD_START根拠） | 0（継続NOT_OBSERVED、STARTとは分離） | M0/M1/M2 cold各n=1でバイト同一シグネチャ＋M2 warm n=1で再現。他媒体warmはNOT_RUN |
| RUN-Ready f150（C、M2 cold n=1） | f41–44＋f75,76,99,100,103,126–142（保持listingの範囲のみ。dropped=208、欠落1–75の不存在証明なし） | 24（MEASURED exact・lossless集計層） | 20 upd frames（f100,103,141相関、lossless `ram_deltas`＋`scsi_update_frames`集計層） | cdrom_ram REGION実行開始 |
| RUN-Ready f300（C、M2 cold n=1） | 相関f239/f177まで継続（保持listingの範囲のみ。dropped=1263の不存在証明なし） | 24（MEASURED exact・lossless集計層） | 57 upd frames（lossless集計層） | HANDOFF candidate×1 f297（hintのみ） |
| RUN-Ready f600（C、M2 cold n=1） | 集計plateau（cdrom_ram updates=57はf300と同一、scsi_update_frames追加なし。保持listing欠落1–593の不存在証明には使わない） | 24（MEASURED exact、集計層） | cdrom_ram updates 57（集計、f300と同一）。保持listingはwram 7＋region 243のみ（cd/cdrom_ram 0 retainedは欠落の結果であり不存在証明ではない） | window制限、ring dropped 13298（保持594–600のみ） |

- 因果言語の上限：Control沈黙 vs RUN条件進展の一致は参考・対照であり、確定因果ではない（仮説H1）。分母は実測セルのみで数える。C f60第一phase：RUN-Ready 4 cells（M0/M1/M2 cold各n=1＋M2 warm n=1）vs control 4 cells（M0/M1/M2 cold各n=1＋M2 warm n=1）。C延長はM2 coldのみ（RUN f150/f300/f600各n=1 vs control f150 n=1＋pilot f30 n=1）。B RUN-late 8f/60f：3媒体cold各n=1 vs control 3媒体cold各n=1。B warmはcontrol（A 8f n=1）のみでwarm RUNはNOT_RUN。他媒体warm RUN・反復再押下はNOT_RUNであり、同等性を主張しない。

## 3. 観測事実（構造のみ・同一run証拠に限定）

- TABLE該当（`$E000-$E0F2` 3byte aligned）：Gen3全完了runで `table_hist[81]` 全要素ゼロ・
  cold/warm独立に一致。順序の観測はvacuous（ゼロ件のため）。RUN入力下のTABLEは
  UNOBSERVED（fused不在。ゼロとの合成禁止）。
- 非TABLE転送：予算に概ね比例（702→2758→5499→10982→21947）。定常spin・同一経路の
  確定ではなく仮説（Wave 3読取り規則を維持）。
- SCSI/CD（§4）：Control＝NOT_OBSERVED（cd 0＋SCSI exact 0。dropped=0 runの3層完全範囲）。
  CD_START（drive-level）＝OBSERVEDの根拠は、同一run・gap-freeのcd events＋SCSI maxの
  conjunctionのみとする（PR #911 §4の同一run drive-level規則）。初期応答runの対応づけ：
  B RUN-late 8fはcd 16＋SCSI max 12（dropped=0）でCD_START；C RUN-Ready 60fは
  cd 44＋SCSI max 24（dropped=0）でCD_START。いずれもcdrom_ram updates=0であり、
  後続のcdrom_ram継続（f150以降のupdates 20→57とscsi相関）は別判定とする。
  0継続はCD_STARTを否定しない。単一max値の切出し主張なし。
  overflow runの保持listing欠落区間から不存在を主張しない。
- IPL：UNKNOWN（INFO/BODY/IPLJMP記録なし。cdrom_ram実行域はhintのみで昇格しない）。
- 制御移転：UNKNOWN（f297 HANDOFF candidateはmapped-WRAM PC＋直近WRAM更新のhint。
  arrival/復帰/SP-MPR/順序gateなしのため確定せず、他runへ輸出しない）。
- タイトル・開始：UNOBSERVABLE/BLOCKED（M5 conjunction未充足のためG5_OBSERVED=false維持。
  ゲーム開始入力は未実施のstop rule遵守）。
- 媒体間：第一phase（B f7-8、C f41-44）は3媒体同一。第二phase以降は形状差（B 60fの
  event数・C f150以降のcdrom更新有無）。媒体固有分岐の不存在は主張しない。
- cold/warm：沈黙baselineでは完全一致。RUN応答は実際に比較した範囲でのみ一致を述べる：B RUN-late 8f（f7-8に16 events・SCSI max 12、3媒体cold各n=1。B warm RUNはNOT_RUN）および60f第二・第三phase、C RUN-Ready f60第一phase（f41-44に44 events・SCSI max 24・PHASE{0,3,4}、M0/M1/M2 cold各n=1＋M2 warm n=1。他媒体warm RUNはNOT_RUN）。

## 4. 比較器の適用（経路比較専用）

- genuineのGen3 TABLE列は空（terminal EMPTY）。互換baselineとの差分は `EMPTY`＋`EXTRA_EVENT`
  （Wave 3と同様）。ABI等価の証明ではない。
- ハーネス差：genuine syscard直接 vs 互換 DEV/PUBLIC loader ROM。TABLE沈黙は判定範囲内
  （§1）の観測であり、「TABLE不使用」の証明ではない。

## 5. 再現性・共通／固有

- 媒体ごと再現性：高（Gen3はper-cycle値一致、RUN第一phaseは3/3媒体同一シグネチャ。
  C第二phase以降・B第二phase形状は媒体差あり）。
- cold/warm：入力なしGen3集計はper-cycle件数がcold/warmで一致（13 runs×2 cycles、table_total=0・nontableは予算別702/2758/5499/10982/21947・counts[81]全ゼロ。順序・分布の主張はしない — ゼロ件のため順序はvacuous）。RUN応答は実際に比較した範囲でのみ一致を述べる：B RUN-late 8f（f7-8に16 events・SCSI max 12、3/3媒体cold各n=1。B warm RUNはNOT_RUN）および60f第二・第三phase、C RUN-Ready f60（f41–44に44 events・SCSI max 24・PHASE{0,3,4}、M0/M1/M2 cold各n=1＋M2 warm n=1。他媒体warm RUNはNOT_RUN）。cold/warmの順序・分布の同等性は主張しない。RUN入力下のTABLEはUNOBSERVED(fused不在。ゼロとの合成禁止。§3・§6と同一判定)。合成fixture上のentryレジスタvolatilityは純正証拠ではないため本書の残差としない。
- 共通起動経路：記録先頭window＋Gen3集計の範囲で3媒体共通の非TABLE boot prefix。
  総転送数は分類不明分込みの総数であり共通経路長ではない。
- タイトルまでに使われるAPI：特定なし（TABLE検出なし・RUN下はUNOBSERVEDのためUNKNOWN）。
- ゲーム開始後に使われるAPI：未観測（UNKNOWN）。

## 6. 観測機構gapと最小補完（Agent E）

- 確定：単一probeに入力日程＋TABLE watch＋CD時間軸の併有なし（api/table probeの
  `KeyPressed`系ゼロ件・argvに入力項目なし、tracerは単一press/release対・TABLE面ゼロ、
  run_input_guestは合成fixture専用でTABLE/SCSI面なし）。
- 最小設計（独立変更単位、実装修了）：`tests/integration/geargrafx_fused_run_table_probe.cpp`
  （Gen3 verbatim＋約77行追加：任意8th argv `schedule`（step-indexed、≤64 events、
  不正時rc 2）、cycle毎released baseline、loop-topでの公開API適用＋INPUT行、
  CAPに `input_plane:true` 等追加。既存probe・gate無改変）。
- 検証：合成fixtureのみ（default/`-`でINPUT 0行・TABLE完全、"5p,8r"で4行・readback正、
  不正でrc 2、Gen3との集計一致）。純正・商用での検証は未実施（独立Issue/PRの範囲）。
- 位置づけ：純正RUN実験はfused待ちで停止しない（既存機構のframe-tracer対照で継続）。
  基盤改善のみでの終了としない（本書の実測が主成果）。

## 7. 互換BIOSへの示唆（仮説H1–H5、ABI昇格なし）

- H1（最優先）：入力なしbaselineは320M/640M(M0)までTABLE沈黙を維持。RUNが初の非ゼロ
  TABLEを誘発する変数という仮説をfused同一run（schedule→readback→TABLE非ゼロ＋phase進展）で検証。
- H2：RUN誘発時はIPL隣接の小番号slotが先行出現（順序仮説。現状UNOBSERVED）。
- H3：CD_ACCESS_STARTED（phase/load進展）が初TABLEに先行（現状UNOBSERVED）。
- H4：cold/warm分岐は入力・CD進展後にのみ出現（現状一致のためUNOBSERVED）。
- H5：媒体別slot/順序差は制御移転開始後にのみ出現（現状UNOBSERVED）。
- いずれも実装優先順位の候補であり、真正ABI VERIFIED（0/81）の昇格・release含意ではない。

## 8. 未観測・観測不能・実施不能（事実と仮説の分離）

- 未観測（実施可能・将来runで取得）：640M M1/M2のGen3値、RUN下TABLE（fused要）、
  RUN再押下・warm+RUNの反復（n=1のため）、C第二phaseの媒体差の確定、f297 candidateの追跡。
- 観測不能（現行手段なし）：menu/ready画面内容・タイミング、genuineのRUN受理・処理、
  入力→CD→TABLE→title因果の確定証明、記録window外DETAIL順序・分布、制御移転確定、
  タイトル・開始（M5/S7手段なし）、全slot ABI。
- 実施不能（許可・安全）：M5充足前のタイトル認定、S7充足前のゲーム開始入力・in-game観測。
- C残差Q-1（f60 RUN-Ready 3媒体の集計同一）：press f40＋60f windowが第一phase（f41–44）のみ
  捉えるための期待動作と判定（媒体差はf75以降に出現。B 60fの差と整合）。媒体間証拠として
  単独引用する場合はf150以上の延長runと併記すること。
- Q-2（C raw文件名の媒体略称）：本文は清浄だが文件名が媒体同一性を漏らすため、公開前に
  匿名index化またはローカル限定とすること。本書はM0/M1/M2表記に統一した。
- fused probeの追跡管理は #913（独立Issue/PR）。#913の合成検証はstep-indexed入力の範囲であり、frame-indexed日程やper-frame CD観測は非目標のため、#913の検証をもって同一runのCD因果の保証とはしない。純正RUN実験は既存frame-tracer対照で継続し、fusedは同一run INPUT+TABLE証拠の将来取得手段と位置づける。

## 9. レビュー・検証・ゲート

- 独立レビューとSupervisor確認の区別：独立レビューはAgent F（read-only。A部分・D・B/C-rawをPASS、FOLLOW_UPつき）とWave6 B-audit（F時点で未着だったB-summary・C-summary・E・A-remainderの初回独立レビュー。anti-fallacy＋gate＋leakageいずれもPASS。E/A-remainder本文の絶対パス2件は引用禁止・ローカル限定、raw log・lstat・略称文件名は非公開MB-2）である。Supervisorの再確認（§10のgrep・status・orphan確認）は機械的な到達確認であり、独立レビューとは別枠として記録する。正式再レビューは本PR上で取得する。
- 過去の指摘と現在の状態の分離：R1（R1-1..R1-4、CHANGES_REQUESTED）は対応済み。R1-2はR2で解消確認、R1-1の3層分離は概ね解消（残留注意は§2.2のlossless/保持の明示で対応）、R1-3はf623a61で修正、R1-4はB-audit初回独立レビュー＋#635/#913 linkageで対応。旧§9見出しのMB-1/MB-2は本PRの受入条件としては解消している：MB-1（未実測分＝640M M1/M2＋fused純正検証）は本書の主張を実測済み26 cycles＋RUN対照セルに限定することで充足し、残分は独立FOLLOW_UP（#635／#913）として部分正本の受入条件から分離する（本PRの必須修正としない）。MB-2（公開ゲート）は本PRがsanitizedの本書＋既存docのみを公開し、raw log・lstat・C略称文件名を非公開とすることで充足する。現在の未決はR2の2件（R2-1 warm範囲限定・R2-2 本§9の過去/現在分離）であり、本commitで修正した。追加実測は不要（R2明記）。Owner再レビュー待ちであり、mergeはowner承認まで行わない。
- 部分正本の受入条件：Gen3入力なし13 runs×2 cyclesの全区間TABLEゼロ（β）＋Wave5 RUN対照セル（§2.2の分母つき）の範囲で完結し、未実測分（640M M1/M2、RUN下TABLE、warm反復、re-press、f150超の媒体差確定）への外挿はしない。未実測分は受入条件外のFOLLOW_UPとする。
- 公開ゲート監査結果：Wave6 B-auditは4件の独立監査いずれもPASS（2件のパス非引用guard付き）。本PRの公開差分は本書1件のみであり、商用バイナリ・媒体固有名称・ハッシュ・sector内容・音声・固有パスは含まない。raw log・lstat・略称文件名はローカル限定のまま公開しない。
- FOLLOW_UP：640M M1/M2（#635へ移管。部分正本の受入条件とは分離し、本PRの必須修正としない）、fused probe独立Issue/PR（#913。E成果。純正・商用検証は含まず、step-indexed合成検証の範囲）、C/E/A-remainderの独立再レビュー（本PR上。Wave6 B-auditが初回独立レビュー。Q-2文件名規則の恒久化）。
- 必須テスト・CI：本PRはdoc追加のみ。Required CIの結果はPR上で確認する。
- 安全ゲート：Reference JSR 0/81、genuine ABI VERIFIED 0/81、`release_eligible=false`、
  G5_OBSERVED=false、ALLOW/DENY不変。観測事実とABI検証・release可否は独立判定。

## 10. 実測事実と仮説の境界（再掲）

- 事実：Gen3入力なし13 runsの全区間TABLEゼロ（β）、ControlのSCSI exact 0
  （core-trace＋SCSI集計層でgap-free。dropped=0 runの範囲に限定。C f150 controlのcd listing 0は保持window限定＋49 evictedであり、exactはSCSI max 0のlossless集計層のみ）、
  RUN-late/ReadyのCD onset（press後1 frame。B RUN-late 8fは3媒体cold各n=1、C RUN-Ready f60第一phaseはM0/M1/M2 cold各n=1＋M2 warm n=1。他媒体warm RUN・B warm RUNはNOT_RUN。
  初期runの根拠はcd＋SCSIのdrive-level conjunction。cdrom_ram継続は別判定）、
  RUN-Ready f600の集計plateau（cdrom_ram updates=57・f300と同一。
  保持listing欠落1–593からの不存在証明はしない）、媒体完全性（lstat不変）、
  fused不在の確定。
- 仮説：定常spin、RUN必要性・タイミング要件の一般化、H1–H5、f297の移転関連、第二phaseの媒体固有性。
- 断定の禁止：TABLEゼロ⇒起動失敗、phase 0⇒drive死、非TABLE増加⇒spin確定、INPUT readback⇒
  受理、cdrom実行⇒IPL、HANDOFF⇒移転、画面・API・budget⇒タイトル。
