# RUNボタン入力つき純正BIOS観測の実験設計（Wave 4・観測許可待ち）

調査・設計のみ。本書はいかなる新規実測も含まない。純正BIOS・商用媒体の
実行・観測は **BLOCKED_PERMISSION**（Owner明示許可未確認）のため実施していない。
`./rom/` への存在確認・列挙・読取りも行っていない。本書の手法検証はすべて
合成フィクスチャによる。互換BIOS本体の機能実装を含まない。

## 0. 背景と本書の位置づけ

- Gen1観測（旧producer）: 記録window先頭64件のみ確定（記録0/64）。drop内訳UNKNOWN。640Mまで記録0/64・PHASE/HITは記録＋終了時観測範囲で検出なし・全cycle BUDGET/TRUNCATED（`docs/genuine-blackbox-wave1-2-20261129.md`、
  `docs/genuine-blackbox-wave3-20261129.md`）。いずれも入力なし条件。
- Gen3 producer（#905統合済み）: exact-once drain＋cap非依存TABLE集計。旧runの遡及確定はしない
  （R2-1）。Gen3によるmatrix再観測は #635 へ正式移管済み（未実施）。
- 残る仮説: 640Mまで起動進展が観測されなかった原因が、通常のRUNボタン入力の欠落である可能性。
  本書はこの仮説を検証可能な実験計画に落とす。実行自体は許可待ちであり、本PRの受入条件に含めない。
- 許可状態（2026-11-30時点）: 純正BIOS実行＋商用媒体読取りのOwner明示許可は未確認。
  既往の許可記録は互換BIOS観測に限定（#802系コメントは「参照純正BIOSの実行なし」を明記）。
  #635 Issue本文のopt-in規定およびOwnerコメント「Owner承認なしの実媒体接触は禁止」に従い、
  本セッションでは `./rom/` 非接触・実測不実施とした。必要な許可範囲は §8 に明示する。

## 1. 通常起動操作の調査結果（Agent A・in-repo公開情報のみ）

- System Cardのメニュー画面・起動ロゴ・ボタン prompt を記述した公開済み正本は存在しない
  （`docs/g5-*.md`、`docs/635-*.md`、`docs/802-*.md` のgrep確認。画面 verdict は `G5_OBSERVED=false` のみ）。
- 唯一のRUN-press言及は `docs/635-public-ipl-format.md:40` の一文:
  「A joypad RUN press was supplied as input... Without it the BIOS did not access the drive」
  （TAM実験・単一純正BIOS・単一pinned core・ローカル証拠のみ）。タイミング・保持時間・
  画面との対応は未記録のため、起動タイミング要件への一般化は UNKNOWN（HISTORICALLY_OBSERVED）。
- 対照的に、互換PUBLIC/DEV loaderの全到達記録（INFO/BODY/IPLJMP/API-entry）はRUN操作の
  記録なしに成立（NOT_OBSERVEDでありREFUTEDではない。probeのアイドル入力前提は不記載）。
- GeargrafxのRUN対応付け（pinned `b49ae82a` ソース読取り）:
  libretro `RETRO_DEVICE_ID_JOYSTICK_START` → `GG_KEY_RUN`（`libretro.cpp:912,1281-1283`）、
  port 0..4。desktop既定は keyboard `S`／gamepad `START`（`config_definitions.inc.h`）。
  これは「どのボタンがRUNか」のみ定め、「いつ押すか」は定めない。
- 結論: RUN必要性・タイミングは UNKNOWN。実験で直接検証するほかない。

## 2. 入力機構の検証結果（Agent B・合成実測済み）

- 既存の入力可能ハーネスは `tests/integration/geargrafx_run_input_guest.cpp` 方式:
  frame単位スケジュール（例 `1p,3r,4p,6r`、`-` は無操作）、press/release/hold・
  re-press を `GG_CONTROLLER_1`＋`GG_KEY_RUN` に `RunToVBlank` 境界で適用。
  合成実測 PASS（`test_run_input_guest_real_core.py` 4/4、約3秒）。
  frame tracer は単一press/release対（`--run-start-frame`／`--run-hold-frames`）を扱える。
- 重要: **api_entry／table probe に入力面はない**（argvに入力項目なし、ソース内
  `KeyPressed/KeyReleased` ゼロ件）。RUNつき観測は guest-schedule 方式か、
  frame tracer との併用か、新規 fused probe が必要。現存の単一probeで両立はできない。
- 既存suiteはRUN実験設計に必要な schedule 表現力（hold sweep＋re-press）を満たす。
  新規テストは不要と判定（機構ギャップは fused probe の不存在のみ。設計は §6）。

## 3. 進行条件の検証結果（Agent C・合成対照済み）

- 命令steppingとfree-runはデバイス clocking が同一（`RunToVBlankTemplate` 共通、
  exit条件のみ相違）。新規 /tmp equal-clock differential: free 8 frames
  （master_clock=2861112）と同一clockまでのstepping（55877命令）で PC/regs/MPR/
  WRAM結果/timer/IDR/IRR/VDC-SR/SCSI/CD が一致。run間変動は両mode共通の
  power-on RNG 起源（stepping効果ではない）。
- 既知の相違・限界: steps≠frames（api/table probeはmaster-clock/VBlankを記録しないため、
  step予算に映像時間の等価物はない）。turbo/mouse latch timebase、TraceLogger interior、
  VBlank/timer IRQ数の stepped-vs-free 差分は未測定（残差D1/D2/D4）。
- 640M無進展の読み規則: 「cycle-faithfulなN命令の実行区間で、記録先頭64件の範囲でTABLE検出なし（記録0/64確定）・Gen2集計範囲ではterminal除外CONDITIONAL_ZERO。
  PHASE/HITは記録＋終了時観測範囲で検出なし（CD進展不存在の証明ではない）。記録先頭64件の範囲で一致する非TABLE boot prefixが確認され、後続windowの順序・分布・周期性は未観測（定常spinは仮説）。runは予算消費であり、
  完了・halt・faultではない」。hang・CD経路死・時間的起動失敗の断定は不可。

## 4. 到達判定基準（Agent D・公開可能手段の棚卸し結果）

- 画素・framebuffer・VCE・音声・画面ハッシュを扱う in-repo 手段は存在しない（設計上の欠如）。
  VDC snapshot（整数4件）は構造ヒントであり画面内容ではない。
- したがってタイトル到達の認定は M5（human/Owner確認のfull conjunction:
  `--title-observed`＋`--title-basis`＋`--title-evidence`＋cold/warm一致＋
  sanitizer通過）のみ。画面変化単独・API発生単独・budget消費単独は到達証明にならない
  （anti-fallacy規則6件を採用: API≠title、画面変化≠title、単一媒体≠全体、
  historic≠現variant、synthetic≠commercial、emulator≠hardware）。
- 段階ラベル（各段階は開始条件・終了条件・必要証拠のconjunctionで定義。conjunction充足時はOBSERVEDまたは既存契約に従った到達判定。観測を実施したが検出されなかった場合はNOT_OBSERVED。conjunction欠落時は未到達とは断定せず、必要証拠不足ならUNKNOWN、現行機構で取得不能ならUNOBSERVABLE、許可・環境等で実施不能ならBLOCKEDと理由を記録。証拠の欠落を根拠に未到達や不存在を断定しない）:
  `BIOS_BOOT` / `SYSTEM_CARD_READY` / `RUN_INPUT_ACCEPTED` / `CD_ACCESS_STARTED` /
  `IPL_PROGRESS` / `GAME_CONTROL_TRANSFER` / `GAME_TITLE_OBSERVED` / `GAME_STARTED`。
  最低限の判定表は下記（現行機構の契約にのみ基づく。根拠不足の条件はUNOBSERVABLEと明記）。

| 段階 | 開始条件 | 到達・終了条件 | 必要な証拠（conjunction） | 現行機構で利用可能な観測手段 | 判定不能時の扱い | 誤認定防止 |
|---|---|---|---|---|---|---|
| BIOS_BOOT | BIOS/syscardイメージのload成功＋最初の一命令実行 | 実行前進の観測またはBUDGET/FAIL/BLOCKED終了 | CAP（機種・条件明示）＋実行前進サンプル | frame tracer SAMPLE/REGION/CAP ＋ api probe CAP | 前進なしはUNKNOWN（boot失敗と断定しない） | 前進≠起動成功、spin≠起動、BUDGET≠hang |
| SYSTEM_CARD_READY | BIOS_BOOT到達 | メニュー/ready画面状態の確認 | human/Owner確認の画面観測（根拠明示＋cold/warm一致＋sanitizer通過。M5パターンをready判定に準用） | **UNOBSERVABLE**（画素/framebuffer/VCE/音声手段なし。VDC整数4件は画面内容ではない） | UNKNOWN（RUN-Ready timingはM5手段＋許可があるまで判定不能） | RAM変化・REGION遷移・spin変化からのmenu到達推定を禁止 |
| RUN_INPUT_ACCEPTED | 有限scheduleの発行（例 `1p,3r,4p,6r`、`-`=無操作。cold/warm明示） | 発行→コントローラ反映→guest読取り→（genuineでは）BIOS受理・処理。各link分離 | (a)発行: schedule＋KeyPressed/KeyReleased呼出し記録 (b)反映: IsKeyPressed readback (c)guest読取り: 合成fixtureの`$1000` poll結果block (d)BIOS受理: 同一run内のgenuine行動変化（現行手段なし→UNOBSERVABLE） | (a) run_input_guest（任意schedule・pad 1・frame単位）／frame tracer単一press-release対 (b) frame tracerのみINPUT readback（guest方式にreadbackなし） (c)合成fixtureのみ (d)なし（fused probe不存在） | (a)(b)不一致・guest blockなし→UNKNOWN。(d)は常にUNKNOWN/BLOCKED | 「INPUT readback true⇒guest読取り⇒BIOS受理」を禁止。発行≠反映≠読取り≠受理 |
| CD_ACCESS_STARTED | BIOS_BOOT到達（RUN matrixでは入力条件つき。Controlは入力`-`） | 同一run内のdrive-level進展観測 | SCSI通知（TRACE_SCSI→EVENT kind:cd）またはFRAME_SNAPSHOTのCD項目変化。gap/discontinuity状態を明示 | frame tracer CDイベント＋END core_trace accounting（gap時はNOT_MEASURED＋LOWER_BOUND）。api probe PHASE（先頭64件迄）＋RUN終了時値は補助のみ | gap/discontinuity/overflow/dropped-capacity時はexact最大値NOT_MEASURED。開始主張にはgap-free完全windowが必要、さもなくばUNKNOWN | サンプル値はevent-time状態ではない（RunToVBlank戻り後）。warm-reset frameのSCSI相関はUNKNOWN |
| IPL_PROGRESS | CD_ACCESS_STARTED（入力なしbaselineはBIOS_BOOTから） | IPL INFO/BODY読取り＋IPLJMP到達→最初のBIOS TABLE呼出し、またはPRE_API halt | INFO/BODY読取り記録＋IPLJMP記録＋cold/warm一致 | loader系記録（reset/caller_pc）。loader SEL不一致haltは当該loader条件の記録 | IPLJMP到達はINFERRED扱い（直接tracerなし）。TABLE 0の主張は記録window／Gen2集計範囲に限定 | 非TABLE移動からのIPL進展推定を禁止 |
| GAME_CONTROL_TRANSFER | TABLE activityまたはWRAM実行候補 | BIOS→game制御移転の確認 | arrival＋復帰位置＋SP/MPR＋順序gateのパターン（genuine経路では未実装のため現状UNOBSERVABLE。HANDOFFは同一run内candidate hintのみ） | HANDOFF（mapped WRAM PC＋直近WRAM更新。warm-reset frameは非対象） | HANDOFFなし→UNKNOWN（非移転の証明ではない）。HANDOFFあり→参考candidate、確定ではない | HANDOFF⇒移転確定を禁止。別runのTABLEと別runのHANDOFF/CDの合成による移転証明を禁止 |
| GAME_TITLE_OBSERVED | 制御移転candidate（またはscreening） | タイトル画面の確認 | M5 full conjunction（--title-observed＋--title-basis＋--title-evidence JSON＋cold/warm一致＋sanitizer通過）。Bare observed＋文字列はCLAIMED_UNVERIFIED | **UNOBSERVABLE**（検出未実装。画面変化単独・API単独・budget単独は不可） | UNKNOWN（G5_OBSERVED=false維持） | タイトルcandidate＋任意入力⇒開始としない。System-Card用RUNとゲーム開始入力の混同禁止 |
| GAME_STARTED | GAME_TITLE_OBSERVED確定 | タイトル後のgameplay実行確認 | S7 conjunction＋別途許可の有限ゲーム開始入力＋独立のin-game観測（同等のM5規律） | **UNOBSERVABLE**（S7未確定・入力未許可・in-game観測手段なし） | UNKNOWN/BLOCKED | タイトル＋任意入力⇒開始としない |

  証拠帰属規則（同一run・別runの区別）:
  - 同一run内（同一tracer実行または同一api/table cycle）の字段同士のみ相関可。overflow時は完全性条件
    （tracer pushed==events+dropped、api coverage==complete for DETAIL）を満たす場合のみexact主張。
    warm-reset frameは相関対象外。HANDOFFは同一run内hintに留め、他runへ輸出しない。
    event_cycleのwarm-reset巻戻しを単調時計にしない。
  - 別run（control vs RUN条件、cold vs warm、媒体間）は参考・対照のみ: BIOS・媒体・CUE index・core pin・
    probe＋argv・cold/warm区分・schedule意味の一致を明示し、逸脱があれば比較不能（BLOCKED）とし平均化しない。
    Gen1/Gen2/pre-post-#905の混在・合算を禁じ、Gen1 drop UNKNOWN・Gen2 terminal除外CONDITIONAL_ZEROの
    全区間ZEROへの昇格を禁ずる。因果言語の上限は「一致条件下でRUN条件runは[構造観測]、control runは
    [構造観測]、再現n回。因果帰属は仮説（Wave 5対象）、確定ではない」。
  - 現行機構で取得不能な項目はUNOBSERVABLEと明記する: System-Card menu/ready画面内容・タイミング、
    genuine-BIOSのRUN受理・処理、入力→CD/TABLE/title因果の確定証明、全区間TABLEゼロの確定証明（旧run分）、
    記録window外のDETAIL順序・分布、BIOS→game制御移転の確定、タイトル（M5 conjunction未充足）・ゲーム開始、
    参照ABI（全slot）、warm-reset frameのSCSI帰属、gap/discontinuity時のexact SCSI最大値、
    媒体固有非TABLE分岐の不存在、hang/CD経路死/タイミング失敗の診断。
  - 却下すべき断定集（本書では主張しない）: L1/L2のみ・単一RUN runからの「RUN受理/効いた」、無限定PHASE単発・
    gap-frame最大値からの「CD開始」、非TABLE移動・window外DETAIL・世代混在合算からの「IPL進展/TABLE使用」、
    HANDOFF candidate・cross-run合成からの「移転」、M5 conjunction欠落での「タイトル/開始」、640M spinからの
    「起動失敗/hang/CD経路死/入力欠落が原因」、記録範囲外への「TABLE未使用証明」、G5/REAL_SERVICE/API_ENTRY確定・
    ABI VERIFIED・release含意、VDC整数・RAM件数・REGION遷移・API発生からの「画面到達」。

## 5. Gen3再観測matrix（入力なし・許可取得後に実施）

旧観測との比較条件を保持し、Gen1/Gen2 run と混在・合算しない。

- 匿名媒体A/B/C × 20M/80M/160M/320M/640M × cold/warm × Gen3（#905統合済み）。
- 実行済みのはずの旧条件をそのまま再取得する。新旧の対応は per-cycle 値の一致確認に留める。
- 観測: table_total/nontable_total/table_hist[81]/validity/complete/件数整合、
  detail cap（分布は記録window限定）と集計範囲（Gen3 drain込みlossless全区間）の区別。(β)規則
  （valid && complete-lossless(drain含む) && table_total==0）でのみZERO_OBSERVEDを判定し、
  旧Gen1/Gen2への遡及適用を禁ずる。
- 640MはGen3終端drain込みで新規にlossless再取得し旧runとは混在させずper-cycle値の一致確認に留める
  （旧Gen2の最終1転送gapはUNKNOWNのまま保存。Gen3再取得が旧runのterminalを確定させることはない）。

## 6. RUN入力実験matrix（許可取得後に実施・本書の主眼）

同一媒体・同一BIOS・同一Geargrafx版で以下を比較する。入力は guest-schedule 方式
（run_input_guestパターン: 任意press/releaseスケジュール・pad 1・frame単位・cold/warm）。

| 条件 | 入力 | 狙い |
|---|---|---|
| Control | 入力なし | 仮説としての640M無進展パターン（記録0/64＋Gen2 terminal除外CONDITIONAL_ZERO）のGen3 drain込み再現確認（旧runと混在・合算せず） |
| RUN-Early | 起動直後にRUN押下（短hold→release） | 起動トリガ仮説 |
| RUN-Ready | 起動画面到達後にRUN押下 | メニュー選択仮説。画面到達自体がM5要否の分岐 |
| RUN-Hold | 通常操作相当の有限時間hold後にrelease | hold要求仮説 |

- 入力時期は公開操作仕様と実際の画面状態（M5確認）で決定。無意味な連打・無制限総当りは禁止。
- 記録: BIOS起動画面到達有無、入力反映証拠（`INPUT` press/release readback。同一run内のreadbackに限定）、
  CDアクセス開始有無、PHASE変化、ロード進展、TABLE API発生、非TABLE転送数、
  タイトル到達、エラー・停止・timeout、実行予算と実時間、cold/warm、入力条件。
  TABLE API順序・回数は同一runのapi probe記録window内で取得可能な構造的証拠に限定し、
  取得不能分はUNOBSERVABLEとする（別runのAPI観測は参考情報として分離し合成しない）。
- 短予算から開始し、進展した条件のみ延長。全条件の最大予算一斉実行は禁止。
- タイトル到達前のゲーム開始操作は行わない（System Card起動用RUNと区別）。
- 融合gap: api_entry watchとscheduled inputを併せ持つprobeは現存しない。
  当面は (a) guest-schedule run＋frame tracer HANDOFF相関（異なるrunの結果は参考・対照情報に限定し、単一run内の到達証明として合成しない。入力・CDアクセス・TABLE呼出し・HANDOFF・タイトル到達の因果関係を別runの合成によって確定しない）、(b) 新規fused probe設計
  の二択。(b)は本PRの対象外とし、必要になれば独立Issue化する。同一runで必要な証拠を取得できない項目はUNOBSERVABLEとし、観測可能な項目の実験は継続できる。

## 7. 期待される判定と分岐

- RUN入力でCD_ACCESS_STARTED以降へ進展: Wave 5（段階別ブラックボックステスト）へ進む。
  使用TABLE API・順序・回数・再現性は同一runで取得可能な構造的証拠に限り §4 の段階基準で記録し、
  取得不能な順序・回数はUNOBSERVABLEとする。別runのAPI観測は参考情報として分離する。
  全81 API優先順位の見直しは、適切な観測証拠を取得できた場合に限定する（根拠不足の場合は既存順位を維持）。
  RUN入力による進展と真正ABI検証の成立は独立して判定する。
- RUN入力でも進展なし: Wave 3の切り分け（入力到達・画面到達・進行条件・媒体接続・
  ハーネス差異の順）へ進む。通常GUI対照との差異があればハーネス不整合を先に疑う。
- いずれの場合も到達段階と未到達段階を分離し、未観測をUNKNOWN/BLOCKEDで管理する。

## 8. Ownerへの許可申請（本書の正式要求）

以下が確認できた場合に限り、§5・§6の実観測を実施する。確認できない場合の
フォールバックは「合成検証・設計の維持」であり、実観測の強行はしない。

1. 純正System Card BIOS（単一イメージ、ヘッダつき256KiB級）の実行許可（受動観測のみ、
   逆アセンブル・内部実装抽出・改変の禁止を条件に含む）。
2. 商用CD媒体3種のローカル読取り専用アクセス許可（既存opt-in経路・CUE index明示・
   実行前後lstat不変確認・ROM/媒体改変禁止・ゲストRAM/レジスタ/PC/割込みの非注入）。
3. RUN入力等の通常コントローラ入力を観測目的で与えることの許可（既存ハーネスの
   public入力API経由・frame単位・有限scheduleのみ）。
4. 記録物の扱い: 生ログはローカル専用（Git管理外）、公開は構造的集計のみ
   （slot・順序・verdict・停止分類・再現条件）。商用画面・固有情報の非公開を維持。

## 9. 合成検証の実施記録（本セッション実行分）

- `test_run_input_guest_real_core.py`: 4/4 PASS（約3秒）。入力到達の機構証明。
- host 233件（frame_tracer・input-guest fixture・api_entry・table）＋
  frame_tracer_cd 32件: PASS。stepping/free-run対照の前提を支持。
- /tmp equal-clock differential（free 8 frames vs 同一clockまでのstepping）:
  guest可観測状態が一致（差異はpower-on RNGに帰属）。stepping進行の等価性の直接証拠。
- いずれも合成フィクスチャのみ。`./rom/` 非接触、純正BIOS不実行。

## 10. 安全ゲート（維持）

- Reference JSR: 0/81、genuine ABI VERIFIED: 0/81、release_eligible=false、
  G5_OBSERVED=false（タイトル実測があってもM5条件充足までは昇格しない）、
  ALLOW/DENY不変。観測結果とABI検証・release可否は独立判定。
- 本書は設計文書であり、観測事実の主張・ABI契約の昇格を含まない。

## 11. 残存リスクと次フェーズ

- RUN仮説の真偽は未検証（許可待ち）。640Mまでの無進展パターン（記録0/64確定＋Gen2集計分はterminal除外CONDITIONAL_ZERO・定常spinは仮説）の解釈は読取り規則の範囲に留める。
- fused probe不在のため、特定命令への入力帰属は現行機構では不可（設計課題として残す）。
- Gen3再観測・RUN実験はいずれも許可待ち。許可が得られ次第、§5→§6の順で実行し、
  正本（#906の続編）へ統合する。許可が得られない場合は本設計を維持し追加実測しない。
