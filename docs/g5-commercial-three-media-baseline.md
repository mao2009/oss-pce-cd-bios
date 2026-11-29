# 商用3媒体ブート到達ベースライン（G5、匿名媒体A/B/C）

技術調査・記録のみ。BIOS APIの新規実装を含まない。互換System Card BIOSではない。
Geargrafx観測は実機動作の証明ではない。

## 1. 目的

- 先行並列調査で取得した3媒体ベースラインを永続的な比較基準として保存する
- 追加の実処理variant観測（後節）とは独立した節として保持し、上書きしない
- 観測事実と推測を分離し、再現可能な次期タスクの入口とする
- 親Issue #635・#802および各API Issueへの記録材料とする

## 2. 基準・条件（全媒体共通）

- 観測基準SHA: `2f319e1`（`origin/main`、PR #886 merge）。本ドキュメントを保存するPRのHEADとは区別する
- Geargrafx・cc65: リポジトリ指定の固定版（`tools/dependencies.json`のpin）。`setup.py all`検証済み
- BIOS variant: A=通常PUBLIC loader、B=`$02`診断復帰、C=`$02+$33`診断復帰（B/Cの復帰は後述の通り診断専用SIMULATED）
- 構築条件: `debug`、PUBLIC loader形式、商用SELは既存opt-in経路のstat-only導出＋使用前後media unchanged検証
- 実行予算: 既定20,000,000 steps。cold/warm両実行
- CUE選択: 既存安全index機構（複数CUE時はindex必須）。媒体-index対応はローカル限定管理
- 並列条件: 3 worktree（同一SHAのdetached）＋独立build出力＋独立private log。実際の最大並列度3
- 計測時間: 約7分（ベースライン取得時の壁時間。ツールチェーン構築を含む。商用3件の並列実測のみでは約2分）。§9の実処理観測は別途並列実施し、時刻詳細はprivate logに限定する
- 合成検証: host G5モデル試験103/103 PASS、合成real-core A/B/C差分PASS（A=1/`$02`、B=2/`$33`、C=3/`$03`）

## 3. 到達ベースライン（取得済み・不変節）

媒体は匿名ID（A=新規媒体、B/C=既存媒体）。作品名・CUE名・パス・ハッシュ・生ログを含まない。
slot番号・呼出し順・verdict・停止分類のみが公開可能な構造要約である。

| 媒体 | Variant A（PUBLIC baseline） | Variant B（`$02`診断復帰） | Variant C（`$02+$33`診断復帰） | cold/warm |
|---|---|---|---|---|
| A | 2 calls、`$1E→$1D`、最終`$1D`、`API_ENTRY_CONFIRMED` | 2 calls、同順序、`SIMULATED_NEXT_API` | 2 calls、同順序、`SIMULATED_NEXT_API` | 一致 |
| B | 1 call、`$02`、`API_ENTRY_CONFIRMED` | 2 calls、`$02→$33`、`SIMULATED_NEXT_API` | 3 calls、`$02→$33→$4A`、`SIMULATED_NEXT_API` | 一致 |
| C | 2 calls、`$1E→$4A`、最終`$4A`、`API_ENTRY_CONFIRMED` | 2 calls、同順序、`SIMULATED` | 2 calls、同順序、`SIMULATED` | 一致 |

- 停止分類（全件）: `STUB_HALT_API_UNIMPLEMENTED`、証拠OBSERVED。予算超過ではない
- G5_OBSERVED: false（3/3）。タイトル到達なし
- 商用観測の保存形態: `OBSERVED_STRUCTURAL_ONLY`（private領域のみ。in-repo公開証拠JSONは既存サニタイザがfail-closedで拒否＝設計通り）

## 4. 先行報告の問題修正（本節で確定）

### 4.1 診断専用fake RTSと実処理の区別

- 通常BIOSの実処理: DEV override（例：`$1E`はX=3/Y=0/A保持のRTSを返すproject定義実装。真正BIOS値ではない）および実験的実処理body（例：ExpF `$02/$03/$33`）のみ
- 診断専用fake RTS: B/C variantの5バイトパッチ（`ldx #slot; jmp stub`→即時RTS+NOP）。post-return挙動はfabricationにCONDITIONAL。`SIMULATED_NEXT_API`は互換性・実装完了・真正ABI検証の証拠ではない
- 実験的実処理による復帰: `REAL_SERVICE_RETURN`は5ゲート（到達・復帰位置・SP・MPR・順序）の実測でのみ成立。宣言・予算消費・stub haltだけでは成立しない
- 真正ABIに基づく復帰: 0/81（本調査で不変）
- 安全不変条件の「仮RTSなし」は通常成果物（出荷・DEV ROM）の主張であり、診断ハーネスB/Cの計測対照としてのfabrication存在と矛盾しない。両者は適用範囲が異なる

### 4.2 baselineと実処理到達の分離

- 上表A/B/Cはbaseline＋診断対照である。最新実験的実処理variant（ExpF `$02/$03/$33`、ExpG full等）による到達地点は別節（後続観測）として記録し、本節を上書きしない

### 4.3 `$1D`の優先順位の再評価

- BURAM領域であることだけを根拠にタイトル寄与が低いと判断しない
- `$1D`は媒体Aの直接の最初の停止原因である（因果は強い）
- 優先度は次で再評価する：直接因果（Aで高。観測事実として維持）／公開契約の根拠充足（Issue #39。BM_FILES・列挙機能は候補であり、真正UNKNOWNのまま）／安全性（非破壊性・副作用はUNKNOWNであり、`$1C`より低リスクと断定しない。合成oracleによる非破壊性検証は今後の契約調査の課題）／合成oracle可能性／複数媒体寄与（1/3）／実装コスト・依存
- 暫定順位：`$02`（P0 CD・proto再利用可）を先頭に、`$1D`と`$4A`は媒体固有の次候補として契約調査を並列継続（両者の順序は領域ラベルではなく根拠充足で決める）

### 4.4 証拠の厳密化

- OBSERVED: API呼出し順（slot・JSR/JMP・stub halt）、cold/warm一致、ROM 256KiB、host・合成試験合否、CUE検証OK、並列度・時刻
- INFERRED: IPLJMP到達（API呼出しの存在からの推論。loader転送自体の独立tracer証拠は公開出力になし）、`$1E`復帰（fakeなしvariantで2呼出し目が観測されたことからの推論。復帰命令実行の直接tracerは公開出力になし）
- UNKNOWN: レジスタ・SP・MPR・IRQ・VDC内部状態（サニタイズ済み要約に含まれない）、タイトル因果、世代差の有無、per-API necessity
- 予算超過を無限ループと断定しない。API入口到達をAPI正常動作とみなさない

## 5. 合成検証結果

- host: `tests.host.test_g5_harness` 103/103 PASS（variant仕様・verdict・manifest・sanitize・差分）
- real-core合成: A apis=1/`$02`→`API_ENTRY_CONFIRMED`、B apis=2/`$33`→`SIMULATED`、C apis=3/`$03`→`SIMULATED`（期待差分と一致）
- 合成検証PASSを条件に商用観測へ進んだ（Wave 0ゲート遵守）

## 6. 過去の観測との比較

- 媒体B：baseline `$02`停止は既報のExpF到達（`$02→$33→$4A→…`）と整合（baselineは最初で止まり、実験配線で進む）。後退なし
- 媒体C：baseline 2 calls（`$1E→$4A`）は既報の配線あり多call記録より短いが、baseline/stub条件の差であり矛盾ではない
- 媒体A：新規ベースライン（比較対象なし）
- いずれも`$1C`（`BLOCKED_ABI`）に到達せず

## 7. 安全不変条件（本観測の範囲）

- Reference BIOS JSR 0/81、Genuine ABI VERIFIED 0/81、`release_eligible=false`、DEV_CALLABLE判定不変
- ROM 256KiB（生成物 `262144` bytes確認）、既存保護境界・ALLOW/DENY・Required CI不変
- `./rom/`読取り専用・stat-only SEL・使用前後unchanged検証。CUE/BINの変更・複製・登録なし
- 商用内容・ハッシュ・生ログ・命令列・ダンプ・作品名・絶対パスを公開物に含めない
- 参照BIOS実行なし。診断専用B/C variantではfake RTSを使用したことを明示し（結果はSIMULATED／SIMULATED_NEXT_APIとして扱う）、通常PUBLIC baselineおよび2base実処理経路では仮RTS・偽成功・無条件スキップによる突破を行っていない。診断による進展を実装完了・真正ABI・互換性向上の証拠としない。安全ゲート緩和なし
- 作業worktreeは無変更（`git status` clean）。他セッションのworktree・PRに干渉なし

## 8. 未解決事項・次の対応方針

- 実処理variant観測（後節）：ExpF/ExpG等の検証済み組合せのみで3媒体を再観測し、本節とは別に記録する
- `$02`（Issue #11）、`$1D`（Issue #39）、`$4A`（Issue #84）の契約調査を重複なく継続。新規実装は別タスク
- サニタイザ拒否項目（公開証拠JSONの書込み拒否）は迂回せず、公開安全性の確立は独立後続Issueとして管理する
- 本節の値は確定ベースラインとし、追加観測の成否にかかわらず保持する

## 9. 最新実処理variant観測（2base既定・追加節、本節§3を上書きしない）

- 目的：baselineのstub停止が実処理で解消するかを確認する。診断fake RTS（§4.1）とは別物である
- 選択：`tools/build_ipl_loader_g5_2base.py`既定組合せ（PUBLIC／`$02` 2-base／`$03` commercial FIRST／`$33` EX_DSPOFF、`$4A` stub）。2026-11-18の商用再観測と同一手順・同規律。ExpG fullは商用観測が独立文書でBLOCKEDのため対象外。`$4A/$25/$24/$36` opt-inは商用媒体への適用条件・組合せが未確認のため不使用（合成検証の不存在を意味しない。既定組合せ自体は§9合成ゲートで検証済み）
- 合成ゲート：`tests.integration.test_g5_2base` 27 tests OK（3 worktreeで各々PASS）を確認してから商用観測へ進んだ
- 商用手順：媒体ごとに商用SELをstat-only導出→2base既定ROM構築（256KiB、manifest redacted）→直接観測プローブで商用実行。3媒体を同時起動（実際の最大並列度3）。予算・cold/warmは§2と同一
- 結果（サニタイズ済み構造のみ。caller PC・レジスタ・step・SP値は公開しない）：

| 媒体 | 2base到達順序（cold/warm一致） | 復帰の内訳 | 残存ブロッカー | verdict |
|---|---|---|---|---|
| A | `$1E→$1D`（2 calls、baselineと同一） | `$1E`はDEV override復帰（project定義。真正ABIではない）。`$02/$33/$03`は呼ばれず | `$1D` stub halt | `API_ENTRY_CONFIRMED` |
| B | `$02→$33→$4A`（3 calls、baselineの`$02`停止から進展） | `$02`・`$33`は実験的実処理による復帰（probe resumption MATCH。fabricationなし。真正ABIではない）。`$03`は呼ばれず | `$4A` stub halt | `API_ENTRY_CONFIRMED` |
| C | `$1E→$4A`（2 calls、baselineと同一） | `$1E`はDEV override復帰。`$03`は呼ばれず | `$4A` stub halt | `API_ENTRY_CONFIRMED` |

- タイトル到達：なし（G5_OBSERVED=false 3/3）。`$03` commercial FIRSTはいずれの媒体でも呼ばれなかった（CD_READ商用成功の主張なし）
- 証拠レベル：呼出し順・resumption MATCH・cold/warm一致・verdictはOBSERVED。復帰命令実行の直接tracer・レジスタ詳細は公開出力に含めずUNKNOWN扱い。`REAL_SERVICE_RETURN`の5ゲート完全証明は本直接観測の主張範囲外とし、復帰は「fabricationなしのproject実処理によるresumption（OBSERVED）。真正ABIの証拠ではない」と記録する
- 過去との整合：媒体B/Cの到達は2026-11-18の2base再観測（`$02→$33→$4A`／`$1E→$4A`、いずれも`$4A`停止、`$03`不呼出し）と一致。最新mainでの後退なし

## 10. 横断比較表（Wave 4確定）

| 媒体ID | 旧baseline（既報・再計測せず参照） | 最新baseline（§3） | 最新実処理variant（§9） | 残存ブロッカー | 証拠レベル | G5_OBSERVED |
|---|---|---|---|---|---|---|
| A（新規） | なし（新規ベースライン） | `$1E→$1D`停止 | `$1E→$1D`停止（変化なし） | `$1D` | OBSERVED（順序・停止・cold/warm） | false |
| B | `$02`停止（baseline系既報） | `$02`停止 | `$02→$33→$4A`停止（`$02`解消＝実験的。真正ではない） | `$4A` | OBSERVED | false |
| C | `$1E→$4A`停止（既報） | `$1E→$4A`停止 | `$1E→$4A`停止（変化なし） | `$4A` | OBSERVED | false |

- 実際に解消されたブロッカー：媒体Bの`$02`（実験的実処理により。真正ABI解消ではない）
- 実処理による進展：媒体Bのみ（`$02`→`$33`復帰→`$4A`到達）。媒体A/Cはbaselineと同一
- 診断シミュレーションによる進展：本タスクでは主張しない（§3のB/C variantは対照であり進展ではない）
- 観測variantでの停止：`$1D`・`$4A`ともにstub halt（観測事実）。真正契約はいずれもUNKNOWN。「実装不存在」と「観測variantでの未配線」を混同しない：`$4A`にはpreservation-only実験bodyが既存する（2base `cd_4a="experimental"` opt-in、`src/ex_memopen.s`、`docs/84-4a-contract.md` §D、Issue #84。合成検証済み）が、今回の既定2baseではstubのまま未配線であり、その未配線によって停止した。実際の停止原因（stub halt）と真正契約不明による実装・適用制約は区別する
- 複数媒体に共通：`$4A`が媒体B・Cの残存ブロッカーとして収束（2/3）。`$1E` DEV override復帰はA・Cに共通する基盤
- 媒体固有：Aの`$1D`
- 次に調査・実装すべきAPI：`$4A`契約調査（Issue #84。2媒体の直接停止原因。既存preservation-only実験bodyの再利用と商用適用条件の検証を優先）→ `$1D`契約調査（Issue #39。媒体Aの直接停止原因）→ `$02`真正化は実験基盤あり（Issue #11）。順序は領域ラベルではなく直接因果・根拠充足・安全性で決める（§4.3）
- 並列化可能な次期タスク：`$4A`契約調査／`$1D`契約調査／`$02`真正化検討（各々独立Issueで継続。新規実装は別タスク）
- 既存Issue確認：`$02`→#11、`$1D`→#39、`$4A`→#84（いずれもOPEN。重複起票なし）
