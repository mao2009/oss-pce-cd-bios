# 全81 API開発優先順位表（暫定・公開情報のみ・Wave 4）

技術調査文書。互換BIOS本体の機能実装を含まない。真正BIOS・商用媒体の
新規観測事実を含まない。`release_eligible`、ABI検証状態の昇格根拠にしない。

## 1. 根拠と確信度の宣言

- 実装状態: `spec/dev_implementations.json`（81項目、全件`NOT_READY`、
  実装source有り18、無し63）＋`src/overrides/slot_*.s`18件と一致確認。
- ABI検証状態: 全81項目UNVERIFIED（真正ABI VERIFIED 0/81、reference JSR
  許可0/81から不変。本調査で昇格なし）。
- 観測欄は既存公開ベースライン
  （`docs/g5-commercial-three-media-baseline.md`、観測基準SHA `2f319e1`、
  匿名媒体A/B/C、G5_OBSERVED=false）および合成実測の公開記録のみ。
  本セッションの新規真正観測は0件（`./rom/`不在＋許可なし→BLOCKED）。
- 初回出現区間は公開ベースラインにP区間 mapping がないため全件unmapped。
  頻度は公開要約の呼出し順序のみ（定量頻度は非公開）。全行確信度low。
- 未観測（P4）は不要の証明ではない。利用条件不明として仕様調査対象に残す。

## 2. 優先順位規則（本表の適用）

- P0: 公開媒体の前進を直接阻害するAPI（停止の直接原因として観測）。
- P1-candidate: 複数媒体共通の起動必須候補、または媒体固有の最初の停止原因
  （契約根拠が揃うまでcandidate止まり。順序は領域ラベルで決めない）。
- P2-research: 合成実測のみで真正観測なし。タイトル以降の必要性はUNKNOWN。
- P3: （真正観測がないため本表では割当なし。将来のWave 2で判定）
- P4: 未観測または利用条件不明。仕様調査タスクとして維持。

## 3. 集計

- P0: 1（$02） / P1-candidate: 3（$1D,$1E,$4A） / P2-research: 4
  （$03,$21,$23,$33）/ P3: 0 / P4: 73
- IMPL(DEV-only, unverified): 18 / stub: 63
- 真正観測で複数媒体に出現: $1E（2/3）のみ。$02,$1D,$4Aは各1/3。
- 依存関係: 観測上の相関（例：$1E→$1D、$1E→$4A、$02→$33診断連鎖）は
  仕様上の必須依存と断定しない。直列化が必要かは契約調査の結果を待つ。

## 4. 全81項目表

| slot | 候補名 | 実装 | ABI検証 | 観測媒体数（公開のみ） | 初回区間 | 優先度 | 根拠 | 確信度 |
|---|---|---|---|---|---|---|---|---|
| $00 | CD_BOOT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $01 | CD_RESET | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $02 | CD_BASE | stub | UNVERIFIED | B(1/3)+diagnostic | P0? (unmapped) | P0 | direct blocker on published medium B; CD prototype reusable | low |
| $03 | CD_READ | stub | UNVERIFIED | ExpF real-service synthetic (DEV-only); no commercial observation | unmapped | P2-research | synthetic-only evidence; genuine observation absent | low |
| $04 | CD_SEEK | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $05 | CD_EXEC | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $06 | CD_PLAY | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $07 | CD_SEARCH | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $08 | CD_PAUSE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $09 | CD_STAT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0A | CD_SUBQ | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0B | CD_DINFO | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0C | CD_CONTNTS | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0D | CD_SUBRQ / CD_SUBRD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0E | CD_PCMRD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $0F | CD_FADE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $10 | AD_RESET | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $11 | AD_TRANS | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $12 | AD_READ | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $13 | AD_WRITE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $14 | AD_PLAY | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $15 | AD_CPLAY | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $16 | AD_STOP | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $17 | AD_STAT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $18 | BM_FORMAT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $19 | BM_FREE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $1A | BM_READ | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $1B | BM_WRITE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $1C | BM_DELETE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $1D | BM_FILES | stub | UNVERIFIED | A(1/3) | unmapped | P1-candidate | first halt on published A/C; contract evidence pending | low |
| $1E | EX_GETVER | IMPL | UNVERIFIED | A,C(2/3) | unmapped | P1-candidate | common entry on A/C but DEV returns project-defined value; genuine contract UNKNOWN | low |
| $1F | EX_SETVEC | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $20 | EX_GETFNT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $21 | EX_JOYSNS | IMPL | UNVERIFIED | PUBLIC IPL synthetic coexistence; no commercial observation | unmapped | P2-research | synthetic-only evidence; genuine observation absent | low |
| $22 | EX_JOYREP | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $23 | EX_SCRSIZ | IMPL | UNVERIFIED | PUBLIC IPL synthetic coexistence; no commercial observation | unmapped | P2-research | synthetic-only evidence; genuine observation absent | low |
| $24 | EX_DOTMOD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $25 | EX_SCRMOD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $26 | EX_IMODE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $27 | EX_VMODE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $28 | EX_HMODE | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $29 | EX_VSYNC | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $2A | EX_RCRON | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $2B | EX_RCROFF | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $2C | EX_IRQON | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $2D | EX_IRQOFF | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $2E | EX_BGON | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $2F | EX_BGOFF | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $30 | EX_SPRON | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $31 | EX_SPROFF | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $32 | EX_DSPON | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $33 | EX_DSPOFF | stub | UNVERIFIED | ExpF real-service + diagnostic-SIMULATED; no genuine observation | unmapped | P2-research | synthetic-only evidence; genuine observation absent | low |
| $34 | EX_DMAMOD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $35 | EX_SPRDMA | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $36 | EX_SATCLR | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $37 | EX_SPRPUT | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $38 | EX_SETRCR | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $39 | EX_SETRED | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $3A | EX_SETWRT | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $3B | EX_SETDMA | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $3C | EX_BINBCD | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $3D | EX_BCDBIN | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $3E | EX_RND | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $3F | MA_MUL8U | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $40 | MA_MUL8S | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $41 | MA_MUL16U | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $42 | MA_DIV16S | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $43 | MA_DIV16U | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $44 | MA_SQRT | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $45 | MA_SIN | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $46 | MA_COS | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $47 | MA_ATNI | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $48 | PSG_BIOS | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $49 | GRP_BIOS | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $4A | KEY_BIOS / EX_MEMOPEN | stub | UNVERIFIED | C(1/3)+diagnostic-SIMULATED | unmapped | P1-candidate | first halt on published A/C; contract evidence pending | low |
| $4B | PSG_DRIVE / PSG_DRIVER | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $4C | EX_COLORC / EX_COLORCMD | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $4D | AD_STREAM_START | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $4E | AD_STREAM_POLL | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |
| $4F | MA_MUL16S | IMPL | UNVERIFIED | none | - | P4 | implemented DEV-only; unverified; no published observation | low |
| $50 | MA_DIV8U / MA_CBASIS | stub | UNVERIFIED | none | - | P4 | unobserved; NOT evidence of unnecessity; spec-survey needed | low |

## 5. 未判定事項

- P3割当はWave 2（許可後のP3/P4/P5観測）まで未判定。
- $1Dと$4Aの順序は契約根拠の充足で決める（BURAM等の領域ラベルでは決めない）。
- $1EはDEV実装済みだが真正契約UNKNOWNのため、実装完了扱いしない。
- 本表は優先順位の提案であり、ABI検証状態・ALLOW/DENY・ゲートを変更しない。
