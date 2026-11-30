# RUNボタン入力つき純正BIOS観測の実験設計（Wave 4・観測許可待ち）

調査・設計のみ。本書はいかなる新規実測も含まない。純正BIOS・商用媒体の
実行・観測は **BLOCKED_PERMISSION**（Owner明示許可未確認）のため実施していない。
`./rom/` への存在確認・列挙・読取りも行っていない。本書の手法検証はすべて
合成フィクスチャによる。互換BIOS本体の機能実装を含まない。

## 0. 背景と本書の位置づけ

- Gen1/Gen2観測（旧producer）: 記録window先頭64件のみ確定、drop内訳UNKNOWN。640M stepまで
  TABLE 0/64・PHASE 0・HIT 0・全cycle BUDGET（`docs/genuine-blackbox-wave1-2-20261129.md`、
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
- 640M無進展の読み規則: 「cycle-faithfulなN命令の実行区間で、guestはTABLE呼出しゼロ・
  SCSI-phaseイベントゼロのまま固定の非TABLE転送骨格を反復した。runは予算消費であり、
  完了・halt・faultではない」。hang・CD経路死・時間的起動失敗の断定は不可。

## 4. 到達判定基準（Agent D・公開可能手段の棚卸し結果）

- 画素・framebuffer・VCE・音声・画面ハッシュを扱う in-repo 手段は存在しない（設計上の欠如）。
  VDC snapshot（整数4件）は構造ヒントであり画面内容ではない。
- したがってタイトル到達の認定は M5（human/Owner確認のfull conjunction:
  `--title-observed`＋`--title-basis`＋`--title-evidence`＋cold/warm一致＋
  sanitizer通過）のみ。画面変化単独・API発生単独・budget消費単独は到達証明にならない
  （anti-fallacy規則6件を採用: API≠title、画面変化≠title、単一媒体≠全体、
  historic≠現variant、synthetic≠commercial、emulator≠hardware）。
- 段階ラベル（各段階は開始条件・終了条件・必要証拠のconjunctionで定義、欠落時は未到達）:
  `BIOS_BOOT` / `SYSTEM_CARD_READY` / `RUN_INPUT_ACCEPTED` / `CD_ACCESS_STARTED` /
  `IPL_PROGRESS` / `GAME_CONTROL_TRANSFER` / `GAME_TITLE_OBSERVED` / `GAME_STARTED`。
  詳細定義は本書 §6 のmatrix運用に従う（完全な定義表は設計レビュー時に展開する）。

## 5. Gen3再観測matrix（入力なし・許可取得後に実施）

旧観測との比較条件を保持し、Gen1/Gen2 run と混在・合算しない。

- 匿名媒体A/B/C × 20M/80M/160M/320M/640M × cold/warm × Gen3（#905統合済み）。
- 実行済みのはずの旧条件をそのまま再取得する。新旧の対応は per-cycle 値の一致確認に留める。
- 観測: table_total/nontable_total/table_hist[81]/validity/complete/件数整合、
  detail capと集計範囲の区別。(β)規則でZERO_OBSERVEDを判定。
- 640Mは終端drain込みの再取得により、旧Gen2の1転送gapを確定させる。

## 6. RUN入力実験matrix（許可取得後に実施・本書の主眼）

同一媒体・同一BIOS・同一Geargrafx版で以下を比較する。入力は guest-schedule 方式
（run_input_guestパターン: 任意press/releaseスケジュール・pad 1・frame単位・cold/warm）。

| 条件 | 入力 | 狙い |
|---|---|---|
| Control | 入力なし | 既知の640M spin再現（Gen3での再現確認） |
| RUN-Early | 起動直後にRUN押下（短hold→release） | 起動トリガ仮説 |
| RUN-Ready | 起動画面到達後にRUN押下 | メニュー選択仮説。画面到達自体がM5要否の分岐 |
| RUN-Hold | 通常操作相当の有限時間hold後にrelease | hold要求仮説 |

- 入力時期は公開操作仕様と実際の画面状態（M5確認）で決定。無意味な連打・無制限総当りは禁止。
- 記録: BIOS起動画面到達有無、入力反映証拠（`INPUT` press/release readback）、
  CDアクセス開始有無、PHASE変化、ロード進展、TABLE API発生、非TABLE転送数、
  タイトル到達、エラー・停止・timeout、実行予算と実時間、cold/warm、入力条件。
- 短予算から開始し、進展した条件のみ延長。全条件の最大予算一斉実行は禁止。
- タイトル到達前のゲーム開始操作は行わない（System Card起動用RUNと区別）。
- 融合gap: api_entry watchとscheduled inputを併せ持つprobeは現存しない。
  当面は (a) guest-schedule run＋frame tracer HANDOFF相関、(b) 新規fused probe設計
  の二択。(b)は本PRの対象外とし、必要になれば独立Issue化する。

## 7. 期待される判定と分岐

- RUN入力でCD_ACCESS_STARTED以降へ進展: Wave 5（段階別ブラックボックステスト）へ進む。
  使用TABLE API・順序・回数・再現性を §4 の段階基準で記録し、全81 API優先順位を見直す。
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

- RUN仮説の真偽は未検証（許可待ち）。640M spinの意味は読取り規則の範囲に留める。
- fused probe不在のため、特定命令への入力帰属は現行機構では不可（設計課題として残す）。
- Gen3再観測・RUN実験はいずれも許可待ち。許可が得られ次第、§5→§6の順で実行し、
  正本（#906の続編）へ統合する。許可が得られない場合は本設計を維持し追加実測しない。
