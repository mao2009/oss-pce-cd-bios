# 純正BIOS受動観測正本 Wave 7（fused genuine TABLE 初測・index-0 pilot）

技術調査・記録のみ。互換BIOSの機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行っていない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データ（名称・パス・ハッシュ・sector内容・音声・
caller/entryの数値PC・スタック値・RAM内容・バンク値）は公開物に含めない。
数値PC・バンク値の再引用は行わない（#914 R1-2 対応を継承）。
Geargrafx観測は実機動作の証明ではない。`release_eligible=false`、
真正ABI VERIFIED 0/81、Reference JSR 0/81、G5_OBSERVED=false、
ALLOW/DENY不変を維持する。

本書は Wave 5 正本（PR #912 系統）・Wave 6 正本（PR #914 系統）を破棄せず、
fused genuine-TABLE 初測（Phase 1・単一媒体 pilot）のみを追加する。
Wave 5/6 の既測値の遡及確定・合算は行わない。旧世代（Gen1/Gen2）の扱いは
Wave 3 正本の世代分離規則を継承する。

## 1. 基準・条件・世代

- 基準SHA: `e7a7726`（origin/main。本ブランチ `agent/wave7-genuine-canon` の基点）。
- 観測プローブSHA: **`b8fb27e`**（`origin/agent/wave6-fused-probe`、PR #917 OPEN の head）。
  fused RUN-schedule＋TABLE プローブ（合成専用検証済み）の genuine 初適用。
- producer世代:
  - Gen3＝#905マージ済み drain-fix producer（loop-top評価＋終了時exact-once drain。
    定義実行範囲をlossless集計。(β)規則: ZERO_OBSERVED iff valid && complete-lossless
    && table_total==0）。
  - fused＝Gen3互換集計（`table_probe_compat=gen3-schedule-minus`、CAP確認済み）に
    step-indexed入力面（`(cycle, step)` タイムライン）を加えた世代。入力は
    guest-schedule 方式（public `KeyPressed`/`KeyReleased`＋`IsKeyPressed` readback）のみ。
- 固定版: Geargrafx `b49ae82a`、g++ 13.3.0（D/E/G の3者独立ビルドで同一バイナリを確認）。
- ROM: 純正BIOS 1件 read-only（サイズ確認のみ。名称・ハッシュ非公開）。
- 媒体: ローカル `./rom/` CUE ソート順 index の **index 0 のみ**（対応表はローカル限定・非公開）。
  本書の fused genuine run は Phase 1 につき 1媒体のみ。他媒体は未観測。
- labels: halt名 3件（`0010`/`0011`/`0012` 系）のみ。game address を含めない。
- 実行予算単位: エミュレーション step 数（命令単発 stepping）。
- Owner許可根拠: Wave7 §3（＝Wave5/6 範囲）。純正BIOS＋商用媒体 read-only、
  CUE明示、有限スケジュール、cold/warm native per-run、ローカル限定ログ。

## 2. FUSED_OBSERVATION_READY ゲート証拠（8項目）

Agent G が実行前に全8項目を再検証し READY を宣言した（fused 初測の前提）。

1. Handoff文書の存在: D-913pr（H-913a 92/92・M-913 DONE 40/40・console.log＋30 INPUT JSON）、
   E-verify（39-vs-40解消・独立ビルド byte-identical・40/40 tee-captured）、
   F-review pass-2（`b8fb27e` 対象・COMMENT-ONLY・MERGE_BLOCKERなし）。
2. 自前バイナリ再構築＋合成無入力対照・最短スケジュール smoke:
   自ビルド sha256 が E 独立ビルドと一致。合成 `-`・`5p,8r` とも rc 0、
   valid+complete、INPUT-reflect正（§5）。
3. スケジュール step-timeline 根拠（§5）。frame番号の流用なし。
4. broad `pkill` 不使用（自 child PID のみ・全 reaped）。
5. commercial hex-free（genuine ログに `hex` トークンゼロ。fail-closed 確認）。
6. 許可 Wave7 §3＋read-only 確認（lstat before==after、§7）。
7. H-913a 92/92 を自席で `b8fb27e` に再実行し OK（fused 32＋Gen3 60）。
8. 全 handoff SHA が `b8fb27e` を指名（混在なし）。

## 3. 入力スケジュール＋step根拠（frame変換の禁止）

- Control（G-RUN-01）: `-`（無入力）。native fused基準線。Wave5 パターン
  （記録window＋集計意味、reason=budget）の再記述ではなく、新規 TABLE 事実の主張でもない。
- Pilot（G-RUN-02）: **`5p,8r`**（step 5 で press、step 8 で release。3-step window。
  cold/warm 同一スケジュール）。合成matrix全項目（F-08 到達前/cold/warm 到着、
  F-09 cold/warm mirroring、F-10 cap不変、F-11 ALLOW/DENY、F-12 commercial sanitization）で
  検証済みの最短 RUN スケジュール。fused `(cycle, step)` タイムライン上の
  native step-indexed イベントであり、guest実行前に一度だけ parse（不正は rc 2 fail-closed）。
- H-map 根拠（§2c/§4）: frame→step の番号流用は lossy かつ silent のため**禁止**。
  Wave5 f6/f40 frame値は**変換していない**。step window の guest可観測性は
  read-point 被覆を要するが、1M-step genuine 予算では観測確立（valid/complete＋INPUT-reflect）のみを
  主張し、BIOS受理（INPUT reflect != BIOS accept）は主張しない。
- 予算: 1,000,000 steps、detail cap 8、commercial mode。短尺 pilot（約1.5秒/run）。
  早期BIOS init を覆う。進展なし→延長なし（「進展時のみ延長」規則）。

## 4. Per-run genuine 記録（1媒体・cold/warm native）

共通: 自ビルド probe、argv `probe <syscard> <cue> <labels> 1000000 commercial 8 <sched>`、
exit rc 0、PHASE行ゼロ、CD範囲は同一run RUN終了時 SCSI 字段のみ（§8）。
warm-reset frame は構造上除外（cold/warm分離記録・非統合）。

| run | schedule | TABLE cold/warm | nontable cold/warm | valid/complete | detail | exit |
|---|---|---|---|---|---|---|
| G-RUN-01 control（index 0） | `-` | 0 / 0 | 51 / 51 | true / true | truncated（43 dropped、集計lossless） | budget・halt false |
| G-RUN-02 pilot（index 0） | `5p,8r` | 0 / 0 | 51 / 51 | true / true | truncated（43 dropped、集計lossless） | budget・halt false |

- TABLE: cold/warm とも `table_total 0`、`table_hist[81]` 全ゼロ。
  nonzero slot なし→**順序の主張なし**（同一run内のみ。cross-run非主張）。
- Nontable: cold/warm とも 51（eligible 非TABLE転送を観測。watch は停止していない）。
- 被覆/完全性: `detector_valid_over_full_range true`、`table_complete true`（cold/warm）。
  (β)規則により ZERO_OBSERVED（valid && complete-lossless && table_total==0）。
  ゼロTABLEは valid な結果であり、失敗ではない。
- INPUT reflect: G-RUN-01 は 0行（silent released baseline）。G-RUN-02 は 4行
  （press@5(true)/release@8(false)×cold/warm、readback==action。同一run内のみ。
  BIOS受理の主張ではない）。
- 終了状態: reason `budget`、step 1000000、`halt_confirmed false`（genuine run は設計上 halt しない）。
  pilot と control の終了状態に差分なし（入力スケジュールは 1M-step 範囲で
  同一run終了状態の差を生まなかった）。
- Cold/warm: 分離 cycle。集計値 cold==warm。

## 5. CD 範囲（RUN終了時状態のみ）

- CD主張の範囲は**同一runの RUN終了時 SCSI 字段**に限定する
  （`scsi_phase 0`、load activity なし）。時系列・時系列最大値の主張はしない。
- PHASE行ゼロ（1M-step window 内の SCSI phase 変化なし）。
- 時系列 CD イベント・per-step SCSI 帰属は fused 現行機構に存在しないため UNOBSERVABLE（H-map §2e）。
- INPUT readback と BIOS受理・CD進展の因果は主張しない（§9）。

## 6. 段階 verdict（PR#911 §4 の8段階・G run 対象）

| 段階 | verdict | 根拠 |
|---|---|---|
| BIOS_BOOT | OBSERVED | 全 step で実行前進（nontable 51、budget 終了）。boot成功の主張ではない |
| SYSTEM_CARD_READY | UNK/UNOBS | 画面手段なし（M5 conjunction 不充足） |
| RUN_INPUT_ACCEPTED (a)発行/(b)反映/(c)guest読取り/(d)BIOS受理 | OBS/OBS/N/A/UNK | (a) schedule＋parser、(b) INPUT readback（(c) genuine guest block なし、(d) fused受理証拠なし→UNK） |
| CD_ACCESS_STARTED | NOTOBSERVED | PHASEゼロ・load activity なし（非発生の証明ではない） |
| IPL_PROGRESS | UNK | INFO/BODY/IPLJMP 記録なし（非TABLE移動からの推定を禁止） |
| GAME_CONTROL_TRANSFER | UNK | HANDOFF candidate なし（candidate≠移転確定。いずれにせよ） |
| GAME_TITLE_OBSERVED | UNK/UNOBS | M5 conjunction 未充足。G5_OBSERVED=false 維持 |
| GAME_STARTED | UNK/BLOCKED | S7未確定・ゲーム開始入力は保留 |

## 7. 媒体完全性・repo衛生

- lstat before==after（diff clean → UNCHANGED）。CUE/BIN 書込みなし。
  probe は read-only open。派生ログは `/tmp` 限定。
- 本正本コミット前の sanitization audit: 媒体タイトル・絶対パス・CUE名・
  ハッシュ・sector・音声・数値PC・バンク・レジスタ値の混入なし（§12）。
- repo 書込みは本正本ファイルのみ。他ファイル不変。

## 8. GUI 画面観測の結果（Agent I・Issue #915）

- 重複調査の結果、MCP screenshot-gate 実装は存在せず、新規 Issue **#915** を作成した
  （proposal・frontend-absent BLOCKED）。状態 OPEN。
- 実装は行わない（proposal のみ）。理由: desktop frontend バイナリ不在＋SDL3/CMake 不在の
  ホストであり、本トラック規則が BLOCKED を命ずる。speculative scaffolding を禁ずる。
- 将来の bounded 観測は synthetic fixture のみ・M5 規律（画面単独≠M5）・
  fused TABLE 観測の gate にしない。
- `test_mcp_checkpoint` 17件 PASS（fake-server synthetic のみ。real-core証拠ではない）。

## 9. 事実 vs 仮説（anti-fallacy）

- FACT（ran・lossless/exact）: G-RUN-01/02 の per-cycle 0/51・全ゼロ hist・valid+complete・
  INPUT 0行/4行・終了 budget・媒体不変。合成 H-913a 92/92・M-913 DONE 40/40（tee-captured）。
- HYPOTHESIS（未確定）: 入力→BIOS受理→CD→TABLE→移転→title の因果連鎖全体。
  同一run CD onset 対照（J/H/I）は参考対照であり、因果確定ではない（n=1/cell、平均化なし）。
- 却下した断定: INPUT readback⇒受理、TABLE 0⇒起動失敗、PHASE 0⇒経路死、
  nontable 数⇒spin/hang、別run合成⇒移転/到達、VDC整数⇒画面到達。

## 10. H1–H5 状態（Wave7時点）

| 仮説 | 内容 | Wave7 状態 |
|---|---|---|
| H1（最高） | 無入力 baseline は TABLE-silent。RUN が first nonzero の変数 | fused control＋pilot とも 0（index 0・1M-step）。RUN half に初 fused データが入ったが進展信号なし→仮説のまま |
| H2 | RUN が TABLE を誘発するなら低番号 IPL-adjacent slot が先行（順序仮説） | UNOBSERVED（zero events・順序なし） |
| H3 | CD_ACCESS_STARTED が first TABLE に先行する | UNOBSERVED（phase 0・load 0/0） |
| H4 | cold/warm 分岐は入力・CD進展後にのみ現れる | UNOBSERVED（silent 中は cold/warm 一致） |
| H5（最低） | 媒体差は制御移転開始後にのみ現れる | UNOBSERVED（slot・HANDOFF なし。媒体差 nil） |

いずれも ABI 昇格・順序変更の根拠にしない。

## 11. 未観測・観測不能（UNOBSERVED/UNOBSERVABLE）

- 未観測: index 0 以外の媒体、1M-step 超の深予算、warm RUN cell（fused）、
  screen/pixel/title、game-start 入力、RUN+TABLE 深窓。
- 観測不能（現行機構）: menu/ready 画面内容・timing、genuine RUN受理・処理、
  入力→CD/TABLE/title 因果の確定証明、記録window外 DETAIL 順序・分布、
  制御移転の確定、全区間TABLE沈黙の確定証明（旧世代分）、warm-reset frame の SCSI 帰属、
  hang/CD経路死/timing失敗の診断。
- J-extra（warm RUN-late 短予算・frame tracer系）の4 run は**参考対照のみ**
  （local labels は Wave5 ソート順 index と対応付けない。本書の fused 数値と合算しない）。
  同一run CD onset（press翌frame）は構造観測として記録するが、因果確定には使わない。
  re-press run は実施せず（single-press が inert でなかったため scope 外）。

## 12. Gates（不変）

- Reference JSR 0/81、genuine ABI VERIFIED 0/81、`release_eligible=false`、
  G5_OBSERVED=false、ALLOW/DENY 不変。観測≠検証≠release。
- 観測事実の主張・ABI契約の昇格を含まない。

## 13. 系統記録（#912・#914・#913・#915・#916・#635）

- **#912 R2**: Wave5 正本 PR。R2-1/R2-2 warm範囲・blocker記述の修正コミット
  `94ca661` を記録する（sole-writer 規則のもと適用）。
- **#914 R1**: Wave6 正本 PR。R1-1（640M FINAL 値＋30-cycle 閉成）・
  R1-3（tally qualifier 解消）・R1-5（warm範囲限定）を適用した修正
  `97b4092`＋`063bf25`＋`a351d24` を記録する。初版 `34f37a9` に残る
  数値PC・バンク値の公開履歴は **Owner 判断で force-push せず保存**する。
  以後の版は数値を再引用しない（本書も再引用しない）。
- **#913 / PR #917**: fused probe（`b8fb27e`）の synthetic 検証 PR。状態 OPEN。
  H-913a 92/92・M-913 DONE 40/40（tee-captured console＋30 INPUT JSON）・
  F pass-2 COMMENT-ONLY（MERGE_BLOCKERなし）。**マージ判断は owner 権限。本書は merge しない。**
- **#915**: GUI/MCP screenshot-gate survey（proposal・BLOCKED）。§8。
- **#916**: 並列運用停止規則（own-PID/PGID-only stop、broad pkill 禁止。
  Wave6 fratricide SIGTERM の follow-up）。本書の G run は遵守した（§2-4）。
- **#635**: 30-cycle 完了を記録する。Wave5 Gen3（13 runs×cold/warm＝26 cycles）＋
  Wave6 F/G FINAL（2 runs×cold/warm＝4 cycles）＝**15 runs×cold/warm＝30 RUN cycles**
  （drain 込み 60 records）。全完了 cycle (β) ZERO_OBSERVED。合算による主張は行わず、
  Gen1/Gen2 への遡及適用を禁ずる。旧 Gen2 terminal gap は UNKNOWN のまま保存。

## 14. 残存リスク

- n=1（G run は各条件1 invocation）。per-cycle 値の一致確認に留め、平均化しない。
- 早期 boot 深度のみ（1M-step・51 eligible転送）。深窓・他媒体は未観測。
- step-window guest可観測性は genuine BIOS 上未 mapping（synthetic のみ）。
- emulator 観測は hardware 証明ではない。title/gameplay 主張なし（M5 未充足）。

## 15. 推奨次手順

- 進展信号（nonzero TABLE: first slot/counts/同一run順序/repro）が出た場合のみ、
  同一 gate のもとで延長・他媒体へ拡張する。信号なし→拡張しない。
- HANDOFF watch line（J/I の progressed line）は supervisor 承認の follow-up 対象。
  短予算・有限RUNのまま。
- マージはしない。本書PRは supervisor が開く。

## 16. 証拠目録・再現条件

- 構造証拠（ローカル限定・非公開）: G 自ビルドバイナリ、合成 `-`/`5p,8r` ログ、
  genuine G-RUN-01/02 ログ、lstat before/after、H-913a/M-913 console＋INPUT JSON、
  E 独立ビルド・console、F pass-2 review。本文の引用は counts/slots/stages のみ。
- 再現条件: probe `b8fb27e` 自ビルド、argv（§4）、labels（halt 3件）、
  予算 1000000・cap 8・commercial、スケジュール `-`/`5p,8r`、index 0 CUE、cold/warm native。
- 公開検証: host 92/92（fused 32＋Gen3 60）・M-913 DONE 40/40（tee-captured）は
  synthetic 範囲の機構証拠。genuine 値は G-RUN-01/02 の per-cycle 記録に限定。
