# 全81 API開発優先順位表（暫定・公開情報のみ・Wave 4再構築版）

技術調査文書。互換BIOS本体の機能実装を含まない。真正BIOS・商用媒体の
新規観測事実を含まない。`release_eligible`、ABI検証状態の昇格根拠にしない。
前版（B5指摘前）の証拠・variant混同を本版で修正する。

## 1. 証拠クラス（分離宣言）

- B: 通常PUBLIC baseline（§3）。A `$1E→$1D`停止、B `$02`停止、C `$1E→$4A`停止。
  いずれも `API_ENTRY_CONFIRMED`、cold/warm一致、G5_OBSERVED=false。
- D: 診断SIMULATED（§3のB/C variant）。5バイトfake RTSによるfabrication。
  進展・実装完了・真正ABIの証拠ではない。
- E: 実験的実処理2base（§9）。媒体Bのみ `$02→$33→$4A` へ進展（`$02`・`$33`
  はfabricationなしのproject実処理によるresumption。真正ABIではない）。
  媒体A/Cはbaselineと同一。`$03`は3媒体いずれでも呼ばれず。
  `$4A`は媒体B・Cの残存ブロッカーとして収束（2/3）。`$1E` DEV override復帰は
  A・C共通の基盤（project定義値。真正値ではない）。
- S: 合成テストのみ（ExpF `$02/$03/$33`、PUBLIC IPL `$21/$23`共存、
  2base合成ゲート27 tests、api-entry対照）。
- G: 純正BIOS受動観測。本調査では0件（`./rom/`不在＋許可なし→BLOCKED）。
- V: 真正ABI検証。全81項目0/81（本調査で不変・昇格なし）。

## 2. 既報との整合（§10確定事項の再掲）

- 実際に解消されたブロッカー：媒体Bの`$02`（実験的実処理により。真正解消ではない）。
- 「実装不存在」と「観測variantでの未配線」の区別：`$4A`にはpreservation-only
  実験body（`src/ex_memopen.s`、`cd_4a="experimental"` opt-in、合成検証済み）が
  既存だが、観測2base既定ではstubのまま未配線であり、その未配線によって停止した。
  停止原因（stub halt）と真正契約不明による実装・適用制約は区別する。
- IMPLはoverride source有無に限定する。実験bodyの存在・variant未配線と
  実装不存在を混同しない。
- 順序は領域ラベルではなく直接因果・根拠充足・安全性で決める：
  `$4A`契約調査（#84）→ `$1D`契約調査（#39）→ `$02`真正化（#11）。

## 3. 優先順位規則（variant別）

- P0: 観測variant横断の残存ブロッカー（直接因果が最も強いもの）。
- P1: 媒体固有の直接停止原因、または共通基盤の契約未確定項目。
- P1-infra: 共通基盤だがDEV値がproject定義であり真正置換が必要な項目。
- P2-research: 実験・合成のみで真正観測なし。タイトル以降の必要性はUNKNOWN。
- P3: 真正観測がないため本表では割当なし（Wave 2まで未判定）。
- P4: 未観測または利用条件不明。不要の証拠としない。

## 4. 集計

- P0: 1（$4A）/ P1: 2（$02, $1D）/ P1-infra: 1（$1E）/ P2-research: 4（$03,$21,$23,$33）/ P3: 0 / P4: 73
- IMPL(DEV-only, unverified): 18 / stub: 63
- `$4A`がB・Cの残存ブロッカーに収束（2/3）。`$1E`はA・C共通entry（2/3）だがDEV値。
- 依存関係：観測上の相関（`$1E→$1D`、`$1E→$4A`、`$02→$33`実験連鎖）は
  仕様上の必須依存と断定しない。直列化は契約調査の結果を待つ。

## 5. 全81項目表

| slot | 候補名 | 実装 | ABI検証 | 観測内訳（B/D/E/S公開のみ） | 純正観測 | 優先度 | 根拠 | 確信度 |
|---|---|---|---|---|---|---|---|---|
| $00 | CD_BOOT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $01 | CD_RESET | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $02 | CD_BASE | stub | UNVERIFIED | B:1/3 halt($02) | D:B $02→$33 SIM | E:B $02→$33→$4A experimental resumption | G:0/3 | P1 | $4A→$1D→$02順で$02真正化(#11) | low |
| $03 | CD_READ | stub | UNVERIFIED | E:configured FIRST but never called (3/3) | S:ExpF synthetic | G:0/3 | P2-research | COMMERCIAL_FIRST未発動の原因調査(#11関連) | low |
| $04 | CD_SEEK | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $05 | CD_EXEC | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $06 | CD_PLAY | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $07 | CD_SEARCH | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $08 | CD_PAUSE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $09 | CD_STAT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0A | CD_SUBQ | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0B | CD_DINFO | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0C | CD_CONTNTS | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0D | CD_SUBRQ / CD_SUBRD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0E | CD_PCMRD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $0F | CD_FADE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $10 | AD_RESET | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $11 | AD_TRANS | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $12 | AD_READ | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $13 | AD_WRITE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $14 | AD_PLAY | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $15 | AD_CPLAY | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $16 | AD_STOP | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $17 | AD_STAT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $18 | BM_FORMAT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $19 | BM_FREE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $1A | BM_READ | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $1B | BM_WRITE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $1C | BM_DELETE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $1D | BM_FILES | stub | UNVERIFIED | B:1/3 halt(A, first halt $1E→$1D) | E:A unchanged | G:0/3 | P1 | 媒体固有の直接停止原因(#39) | low |
| $1E | EX_GETVER | IMPL | UNVERIFIED | B:2/3 entry(A,C) | E:same, DEV override resumption (project-defined) | G:0/3 | P1-infra | 共通基盤だがDEV値は真正値でない; 真正は未観測 | low |
| $1F | EX_SETVEC | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $20 | EX_GETFNT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $21 | EX_JOYSNS | IMPL | UNVERIFIED | S:PUBLIC IPL synthetic coexistence | G:0/3 | P2-research | 真正観測なし | low |
| $22 | EX_JOYREP | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $23 | EX_SCRSIZ | IMPL | UNVERIFIED | S:PUBLIC IPL synthetic coexistence | G:0/3 | P2-research | 真正観測なし | low |
| $24 | EX_DOTMOD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $25 | EX_SCRMOD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $26 | EX_IMODE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $27 | EX_VMODE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $28 | EX_HMODE | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $29 | EX_VSYNC | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $2A | EX_RCRON | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $2B | EX_RCROFF | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $2C | EX_IRQON | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $2D | EX_IRQOFF | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $2E | EX_BGON | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $2F | EX_BGOFF | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $30 | EX_SPRON | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $31 | EX_SPROFF | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $32 | EX_DSPON | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $33 | EX_DSPOFF | stub | UNVERIFIED | D:B $02→$33 SIM | E:B $02→$33 experimental real-service resumption (NOT genuine) | G:0/3 | P2-research | 実験的復帰は真正ABIの証拠ではない; 真正は未観測 | low |
| $34 | EX_DMAMOD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $35 | EX_SPRDMA | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $36 | EX_SATCLR | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $37 | EX_SPRPUT | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $38 | EX_SETRCR | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $39 | EX_SETRED | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $3A | EX_SETWRT | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $3B | EX_SETDMA | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $3C | EX_BINBCD | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $3D | EX_BCDBIN | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $3E | EX_RND | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $3F | MA_MUL8U | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $40 | MA_MUL8S | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $41 | MA_MUL16U | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $42 | MA_DIV16S | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $43 | MA_DIV16U | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $44 | MA_SQRT | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $45 | MA_SIN | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $46 | MA_COS | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $47 | MA_ATNI | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $48 | PSG_BIOS | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $49 | GRP_BIOS | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $4A | KEY_BIOS / EX_MEMOPEN | stub | UNVERIFIED | B:1/3 halt(C) | E:2/3 residual blocker(B $02→$33→$4A, C $1E→$4A) | body: preservation-only experimental exists(opt-in, synthetic-verified) but unconnected in observed 2base default | G:0/3 | P0 | 2媒体の直接停止原因。既存body再利用＋商用適用条件検証を優先(#84) | low |
| $4B | PSG_DRIVE / PSG_DRIVER | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $4C | EX_COLORC / EX_COLORCMD | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $4D | AD_STREAM_START | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $4E | AD_STREAM_POLL | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |
| $4F | MA_MUL16S | IMPL | UNVERIFIED | none (DEV-only impl, unverified) | G:0/3 | P4 | 実装済みDEV-only; 真正未観測; 過剰主張の防止対象 | low |
| $50 | MA_DIV8U / MA_CBASIS | stub | UNVERIFIED | none | G:0/3 | P4 | 未観測。不要の証拠ではない。仕様調査対象 | low |

## 6. 未判定事項

- P3割当はWave 2（許可後のP3/P4/P5観測）まで未判定。
- `$03` COMMERCIAL_FIRSTが3媒体で一度も呼ばれなかった原因は未調査（#11関連）。
- 本表は優先順位の提案であり、ABI検証状態・ALLOW/DENY・ゲートを変更しない。
- 既存Issue対応：`$02`→#11、`$1D`→#39、`$4A`→#84（いずれもOPEN。重複起票なし）。
