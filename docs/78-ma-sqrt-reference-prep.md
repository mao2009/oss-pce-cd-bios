# Issue #78: MA_SQRT（$44）参照契約の準備メモ

- Issue: [#78](https://github.com/mao2009/oss-pce-cd-bios/issues/78)
- 基準 SHA: `ec496e9`（PR #519 DEV 実装マージ後の main）
- 状態: 準備のみ。参照 ABI は未検証（UNKNOWN）。参照 VERIFIED は 0/81 のまま。

## 1. 位置づけ（DEV 実装の事実と参照契約の事実を分ける）

| 区分 | 内容 | 根拠 |
|---|---|---|
| DEV 実装（全数は Python mirror のみ照合。実 ROM はサンプル検査のみ） | `src/overrides/slot_44.s` は 16bit 符号なし入力に対し `floor(sqrt(n))` を返す独自ルーチン。入力 0..65535 の全数について、`slot_44.s` と同じ手順を書いた Python mirror を `math.isqrt` と照合済み（`slot_44.s` 自体の全数実行ではない）。実 ROM の確認は `tests/integration/geargrafx_dev_sqrt.py` によるサンプル検査（全数ではない） | `tests/host/test_ma_sqrt_dev.py`、`tests/integration/geargrafx_dev_sqrt.py`（PR #519） |
| 参照契約（未確認） | System Card の MA_SQRT の引数形式、丸め、戻り値配置、副作用は本リポジトリで確定していない | `spec/api_contracts.json` の slot 68 は `HYPOTHESIS` / 全 contract 項目 `UNKNOWN` / `NOT_RUN` |

ホスト model が `isqrt` と一致しても証明するのは DEV 実装の正しさだけである。参照 ABI の仕様を証明するものではない。

## 2. 準備範囲と各項目の現状

| 項目 | DEV 実装の挙動（事実） | 参照契約（UNKNOWN） |
|---|---|---|
| 入力形式 | X:A の 16bit 符号なし整数（X が上位、A が下位） | 整数か固定小数点か未確認。固定小数点なら小数点位置も未確認 |
| 丸め | 切り捨て（`floor`）。`isqrt` と一致 | 参照側の丸め（切り捨て・四捨五入・最近接）は未確認 |
| 0 | 結果 0（テスト済み） | 参照側の 0 入力の扱いは未確認 |
| 1 | 結果 1（テスト済み） | 参照側の 1 入力の扱いは未確認 |
| 完全平方数 | 4, 16, 65025 などで正確な平方根を返す（明示テスト済み。全数検査は Python mirror 経由） | 参照側の完全平方数の扱いは未確認 |
| 最大入力 | 65535 で 255 を返す（テスト済み）。trial は 9bit 以内 | 参照側で受け付ける最大値、範囲外入力の挙動は未確認 |
| 出力配置 | A = 結果（0..255）、X = 0（ソース命令順序で確認。実行による確認ではない） | 参照側の結果配置（A のみ、X:A、メモリ格納の有無）は未確認 |
| 副作用 | Y と P を保存して戻す。A と X は結果で上書き。ZP `$F7-$FF` のみ使用。I、MPR、I/O は触らない。呼び出し側 SP の下限は構成で異なる（単一バンクの `slot_44.s` 直接呼び出しは `$06` 以上、bank5 dispatcher 経由は `$09` 以上。§8）。 | 参照側の clobber、preserved、stack、MPR、RAM、IRQ への影響は未確認 |

## 3. UNKNOWN（参照側で未確定の事項）

1. 入力が整数か固定小数点か（小数点位置を含む）。
2. 丸め規則。
3. 0 と 1 を含む特殊入力の戻り値。
4. 受け付ける入力範囲と、範囲外入力の挙動。
5. 出力の配置（A、X、メモリのどれか）。
6. clobber、preserved、stack、MPR、RAM、フラグ、IRQ の副作用。
7. エントリ `$E0CC` と slot 68 の対応（`HYPOTHESIS`。HUC の include 由来。HLE selector は実行可能な入口の証拠ではない）。

## 4. BLOCKED 条件

次のいずれかが満たされるまで、参照契約を確定させず、`api_contracts.json` の status も変更しない。

- 参照側の一次資料（System Card 関数表の該当節、または HUC の include 行）が、入力形式、丸め、出力配置を明示していない。
- 参照 BIOS の callee を実行する権限と手順が承認されていない。本 Issue ではこの実行を行わない。
- 参照側の結果と DEV 実装の結果が一致するかを確認する根拠がない。

## 5. テスト（RED から GREEN）

- RED: `tests/host/test_ma_sqrt_reference_prep.py` を先に追加し、本ドキュメント不在で `test_doc_scope_rows_exact_and_ordered` と `test_doc_reports_exhaustive_check_as_python_mirror` の失敗を確認した（後者は本文の Python mirror 表記の修正前に失敗）。
- GREEN: 本ドキュメント追加後、同テストが通ること。加えて次を確認する。
  - MA_SQRT の contract 項目が全て `UNKNOWN`、`verification.status` が `NOT_RUN`、`executed_callee` が `false` のまま。
  - DEV の境界値（0, 1, 完全平方数, 65535）が `isqrt` と一致。
  - 出力配置（A = 結果、X = 0、Y と P の復元）が `slot_44.s` の記述どおりであることを、ソース上の命令順序で確認（実行による確認ではない）。

## 6. 次の作業

1. 参照側の一次資料で、入力形式、丸め、出力配置を確認する（本 Issue の範囲外の調査として別途扱う）。
2. 確認できた項目だけを契約へ反映し、レビューと承認を経る。承認フィールドは本 PR では変更しない。

## 7. マージ推奨

ドラフト PR として提出する。準備は DEV 側の事実整理とガードテストに限られ、参照契約の確定を含まない。マージの判断は所有者が行う。

## 8. #1233: caller-SP 境界、IRQ/NMI、reject C（DEV 契約の整理）

本節は DEV 実装側の事実だけを扱う。参照 ABI は UNKNOWN のまま（§3）で、`release_eligible: false` も変えない。
対象は bank5 dispatcher 経由の呼び出し（`src/trampoline/multibank_dispatcher_44.s` = `src/trampoline/far_call.inc`、body `src/bank5/slot_44_bank5.s`）。normal DEV / experimental の両プロファイルで同じ dispatcher を使う。

### 8.1 caller-SP 境界

通常呼び出しのスタック消費は caller JSR 2 + dispatcher net 6 + body `php` 1 = 9 バイトで、通常時の最深 S = caller_SP - 9。
**前提: 呼び出し側 SP >= `$09`**（dispatcher entry S >= `$07` = body entry 最小 `$01` + 6）。`$08` 以下は #1233 の実行時ガードが `C=1` で拒否し、body を実行しない。

| caller SP | 通常最深 S | NMI entry（3 バイト）の書込み | caller SP より上を壊すか | 位置づけ |
|---|---|---|---|---|
| `$09` | `$00` | `$00`,`$FF`,`$FE` | 壊す（2 バイト） | 通常呼び出しの no-wrap 下限 / **no-interrupt 下限のみ** |
| `$0A` | `$01` | `$01`,`$00`,`$FF` | 壊す（1 バイト） | 不可 |
| `$0B` | `$02` | `$02`,`$01`,`$00` | 壊さない（ただし NMI entry 終了時 S=`$FF`） | **NMI entry-only 境界**。NMI handler 自身の push は上を壊すので「wrap-free」とは呼ばない |
| `$0C` | `$03` | `$03`,`$02`,`$01` | 壊さない（NMI entry 終了時 S=`$00`） | 通常 + NMI entry の **no-wrap 下限** |
| `$0D` 以上 | `$04` 以上 | さらに下 | 壊さない | NMI handler 自身の使用量は未確定 |

- NMI handler 自身の追加スタック使用量は **UNSETTLED**（未確定）。どの caller SP でも「NMI 全体が安全」とは言えない。
- 実機の NMI は UNKNOWN、pinned Geargrafx には NMI 実行経路が無い（測定不能）。詳細は §8.3。

### 8.2 IRQ の窓

| 区間 | I | IRQ | 備考 |
|---|---|---|---|
| caller の JSR と entry `php`（`sei` より前） | caller の I | I=0 なら取り得る | S >= caller_SP-3。3 バイトの IRQ entry は `$09` 以上なら caller SP より下。handler 自身の使用量は契約外。既存の性質 |
| `sei` から最終 `plp` まで | 1 | マスク | guard、MPR6 save/switch、body、MPR6 restore を含む |
| 最終 `plp` から `rts` まで | caller の I | I=0 なら取り得る | S = caller_SP-2（最終 `plp` 後は result X/A の 2 バイトが下に残る）。3 バイトの IRQ entry は caller SP より下（`$09` 以上）。既存の性質 |
| `rts` 後 | caller の I | caller の責任 | — |

- 検証済みの範囲は **T=0, I=1**（ゲストが SEI で入る）。T=1 entry と IRQ reentrancy は UNVERIFIED（#1024）。本節は #1024 全体を解決しない。
- #1233 のガードは `sei` の後ろで動き、PHX/PLX は差し引き 0 なので最深 S を変えない。IRQ の危険を新たに増やしも減らしもしていない。

### 8.3 NMI について区別する 4 つ

1. **pinned Geargrafx に NMI 実行経路が無い**: 実測不能。`NOT_APPLICABLE` は「経路が無い」の意味で、安全の証明ではない。
2. **実機の NMI は UNKNOWN**: 本リポジトリでは未測定（#473 受入 7）。
3. **`$34` の「NMI は無い」という設計前提**: `$34` 自身の DEV 前提（`docs/62-ex-dmamod-contract.md` の行 10）。他の API の仮定を `$44` の契約として流用しない。
4. **`$44` の正式な DEV 呼出し条件（オーナー承認済み）**: DEV 限定で「caller SP >= `$09`、T=0、I=1、呼び出し中 NMI 不在」。`$0B` は NMI entry-only 境界、`$0C` は通常 + NMI entry の combined no-wrap 下限、NMI handler 自身のスタック使用量は UNSETTLED。これは本物の ABI VERIFIED、DEV_CALLABLE、リリース承認のいずれでもない。実機 NMI は UNKNOWN のまま、T=1 entry と IRQ/NMI reentry は #1024 で追跡（未検証）。

### 8.4 reject の C

- `caller SP >= $09` は通常呼び出しの前提。reject 時は body を実行しない。
- `$04..$08` は安全に reject する（push の wrap は無く、caller SP より上に書かない）。`$00..$03` は契約外で、live stack の保護は保証しない（`$00..$02` は guard 以前に caller SP より上へ書き得る。`$03` は X=`$FF` が大きな SP と区別できないための保守的 reject）。戻り契約（RTS で S が caller_SP に戻る）だけを主張する。
- reject は `C=1`、A/X/Y と C 以外の P ビットは caller の値。
- **C は補助信号にすぎない**: 正常経路も caller P をそのまま復元するので、caller が `C=1` で入れば成功しても `C=1` が返る。`C=1` だけでは reject と成功を区別できない。
- 契約外の戻り値（reject、`caller SP < $09`）を sqrt の結果として使ってはならない。
- 新しいエラー・プロトコルは導入しない。正常経路の P 保存も変えない。

### 8.5 実コア観測の限界（MPR6 と P）

- **MPR6**: 実コア実行は call 後の最終 MPR6 値（caller の値に戻ったこと）を観測する。MPR6 を一度も切り替えなかった経路でも最終値は同じになるため、この観測だけでは「切り替えた」ことを証明しない。body window 中に MPR6 が body bank であること（no-switch ではないこと）は静的 verifier（`tests/host/test_1233_slot44_sp_guard_verifier.py`）と host model（`tests/host/test_44_sp_boundary.py`）が証明し、実コアは復元の観測を担当する。
- **P**: pinned Geargrafx core の PLP は部分実装で、P を fully には復元しない。よって call 後の P 値は証拠に留め、preservation-confirmed とはしない。P 保存は構造（entry `php` と最終 `plp` の対応、no-PLP mutant の拒否）で検証する。
