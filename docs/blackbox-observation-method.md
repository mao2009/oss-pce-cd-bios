# 純正BIOSブラックボックス受動観測方式（技術調査・Wave 1 Agent A / Wave 2）

技術調査文書。互換BIOS本体の機能実装を含まない。純正BIOSの逆アセンブル、
逆コンパイル、内部実装の抽出・転記・移植は行わない。商用媒体・純正BIOSの
バイナリ、ダンプ、固有データは公開成果物に含めない。

## 1. 方式の定義

受動観測とは、ゲーム自身による自然なBIOS API呼び出しを、エミュレータ外部
から記録する方式である。能動的検証（純正BIOSへの直接JSR、パッチ、RAM書込み、
割込み注入、MMIO読取り）は行わない。観測プローブは以下だけを記録する。

- BIOS API入口への制御移転（呼出側PC、入口PC、スロット番号、SP変化量、入口レジスタ）
- 呼出側への復帰の有無（復帰PC到達の真偽、復帰時レジスタの構造値）
- 停止分類（スタブ到達、未実装、予算超過、UNKNOWN）

プローブはゲストRAMへ書込まず、レジスタを書換えず、割込みを注入しない。
状態読取りは固定版コアの状態ポインタ経由のみである（`geargrafx_api_entry_probe.cpp`
の出力契約を参照。商用時はC++境界でRAMダンプを生成しない）。

## 2. 公開仕様に基づく入口・出口の特定

入口アドレスはリポジトリ自身のジャンプテーブル配置規則（`tools/build_rom.py`、
`FIRST_ENTRY`）ではなく、公開仕様で独立に確認された候補入口だけをeligibleと
する方針（`docs/abi-contracts.md`）に従う。出典未確認の候補入口は未解決リスク
として扱い、観測の根拠にしない。`spec/api_slots.json`の81スロットは候補集合
であり、真正ABI検証ではない。

## 3. 記録項目（区間P0〜P5共通）

各区間について可能な範囲で記録する：API識別子、呼び出し順序、呼び出し回数、
呼び出し前後のレジスタ、フラグ、API契約に関係するメモリ副作用の有無の分類、
CD関連操作の分類、割り込み関連イベント、未完了呼び出し、エラー経路、
フレーム数、観測終了理由。同一条件で原則3回以上実行し再現性を確認する。
入力操作、初期状態、エミュレータ設定、観測区間を固定する。RUN入力の有無・スケジュールも固定条件に含める：RUNを与えない純正BIOS実行ではTABLE呼出しが観測されず、0件はAPI未使用の証拠にならない（詳細は[genuine API observation R2](genuine-api-observation-r2.md) §3・§8）。

## 4. tail call・割り込み・ネスト・未完了呼び出しの識別

- tail call（JMPによるAPI入口移転）とJSR呼出しは区別する。合成対照により
  JSR/JMP/DIRECT/NOCALL/SPINの識別を検証済み（下記§6）。
- 復帰検証はスタック照合の真偽値＋状態（MATCH/MISMATCH/UNKNOWN）のみを出す。
  スタックバイト、復帰アドレス値を出さない。
- ネストは深さ（max_depth）のみ記録する。深さ>1を検出しても正常・異常の
  判定はしない（比較器のNESTは差分分類であり verdict ではない）。
- entryに対応するreturnがない呼び出しはINCOMPLETE_CALLとして分類し、
  成功扱いしない。timeoutはTIMEOUT、空ログはEMPTY、予算超過はBUDGETと
  分類し、いずれも成功扱いしない。

## 5. 誤検出・取りこぼし・観測による動作変化の検証

- 検出器の相互照合：C++側の1サイクルあたりAPI入口ヒット数
  （`apicalls_observed`、合成時のみ）とPython側の解析済みAPICALL数の
  照合により、出力欠落がゼロ件に見せかけられることを防ぐ。
- cold/warm両実行の一致確認（初期状態依存の排除）。
- 商用時はC++境界でダンプを生成しないため、Python側フィルタ以前に
  ログへ漏洩し得る経路がない（実装コメントが出力契約として固定）。
- 観測は状態読取りのみであり、ゲスト実行経路を変更しない設計である。
  ただし「観測が動作を変えない」ことの証明は、合成対照の一致と
  cold/warm再現性をもって確認する運用とし、主張の断定はしない。

## 6. 合成プログラムによる正確性検証（本調査で実行済み）

- host: `tests/host/test_api_entry_observer.py` 86/86 PASS、
  `tests/host/test_api_commercial_media.py` 77/77 PASS（合成tmp媒体のみ。
  `./rom/`へのアクセスなし）。
- 実コア合成: `make api-entry-integration`（固定版Geargrafx `b49ae82a`、
  cc65 `71746c8`）。JSR/JMP/DIRECT/NOCALL/SPINの識別、cold/warm一致が
  PASS（証跡は §8 の実行ログ参照）。
- 比較器の異常系は合成fixtureで検証（`tests/host/test_api_path_compare.py`
  32/32 PASS）。欠落・重複・順序不正・不完全呼出し・ネスト・割込み混入・
  timeout・空ログ・破損ログ・観測条件不一致・商用情報混入・観測不能の
  成功扱い拒否を網羅する。

## 7. 本調査の観測限界（Wave 2のBLOCKED範囲）

本セッションでは `./rom/` が存在せず、Ownerの明示許可も本セッションの
記録範囲にないため、純正BIOS＋商用媒体の実観測（Agent B/C/D、Wave 2の
P0〜P5取得）は **BLOCKED_PERMISSION / BLOCKED_ABSENT** とする。既存の公開
ベースライン（`docs/g5-commercial-three-media-baseline.md`、観測基準
SHA `2f319e1`、匿名媒体A/B/C、G5_OBSERVED=false）に新規観測事実を追加
しない。本方式文書は合成検証済みの手順として確定するが、許可後の実観測に
「そのまま適用可能」であることの検証は未了であり、許可後の最初の適用時に
手順の適合性を再確認する（条件付き）。

## 8. 実行証跡（ローカル実行記録）

- 基準SHA: `b6908f1`（origin/mainと一致、クリーン基点）
- host観測ガード: 上記§6の通り
- 実コアapi-entry統合: ローカル非追跡ログに記録（本リポジトリ外、公開しない）
- 比較器: `tools/api_path_compare.py`＋上記テスト

## 9. 観測→比較器の接続（Agent E・合成fixture検証済み）

- 変換: `tools/probe_to_path.py`（`events_from_probe`／`record_from_probe`）。
  probeの構造レコード（op/slot/regs/mpr/section）へseqを付番し、比較器自身の
  境界検証を通す。検証に通らない入力は変換せず拒否する（削って通さない）。
  `events_from_probe`はsectionラベルを保持して返すため、後段の区間横断検証を
  迂回しない。`timeout`はprobeのopとして受付けない。観測終了はterminal宣言で行う。
- 区間識別: P0〜P5はcondition `section`とイベント付帯sectionで識別する。
  観測途中で区間が変わった記録はTRUNCATEDの部分観測として扱い、COMPLETEに
  格上げしない（変換器に格上げ経路はない）。
- 終了条件: terminalは観測者が宣言する（COMPLETE/TIMEOUT/BUDGET/TRUNCATED/EMPTY）。
  entryのみ等の未完了ストリームへCOMPLETEを宣言した記録は比較器がCORRUPTで拒否する。
- 動作不変化: 観測プローブは状態読取りのみであり、ゲスト書込み・注入を行わない
  設計である。適合性は合成対照（JSR/JMP/DIRECT/NOCALL/SPIN識別、cold/warm一致）で
  確認する運用とし、断定はしない。
- 証拠分離: 公開可能な構造要約（slot・順序・verdict・証拠レベル）とローカル非公開
  ログを分離する。変換器の出力は構造値のみであり、入力に混入した非公開キーは
  CONTAMINATIONで拒否される（既存商用サニタイザの拒否を迂回する経路にはならない）。
- 検証: `tests/host/test_probe_to_path.py` 24/24（op拒否、bookkeeping混入拒否、
  汚染拒否、terminal格上げ拒否、区間横断の変換器経由拒否、端 to 端 MATCH）。
