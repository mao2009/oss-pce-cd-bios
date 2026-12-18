# DEV専用 CD起動の最小初期化: リセット停止の分析と設計（Issue #551 / #1274）

**状態: DEV専用・非互換。** 純正 BIOS の実行は行わず、reference JSR gate は CLOSED のまま。
CD ABI は未検証（UNVERIFIED）のまま。Issue #1274 で通常 DEV ROM の起動経路を
ロゴ表示後の CD 媒体判定と既存ローダー入口まで接続した。本書は System Card 互換性を主張しない。

## 1. 既定 DEV ROM のリセットと停止ループ

Issue #1274 以前の既定 `make dev-rom`（tools/build_rom.py）は `src/boot.s` の
`reset_not_implemented` から `@loop: bra @loop` へ入り、そこで意図的に停止していた。
現在の通常 DEV ビルド（`BOOT_CD_CONTINUE`）は、ロゴ表示後に
`src/boot_cd_continue.s` へ進み、CD 媒体を判定して既存ローダー入口 `cd_entry` か
安全な停止位置 `dev_media_halt` に到達する。停止ループは他のビルド
（G5、実験プロファイル、ロゴなしの合成ルート）にそのまま残る。

| 位置 | 内容 |
|---|---|
| `src/boot.s:23` | ラベル `reset_not_implemented`（BOOT セグメント先頭、リンク後 `$F000`） |
| `src/boot.s:24` | `sei`（I=1、IRQ マスク） |
| `src/boot.s:25` | `ldx #$FF`（X=$FF は「リセット」の識別子。API 呼び出しと区別する） |
| `src/boot.s:26-32` | Issue #1248: `txs`（SP=$FF）、`lda #$F8; tam #$02`（MPR1=$F8）、`jsr logo_display_call`（`LOGO_DATA_PRESENT=0` では省略） |
| `src/boot.s:33-36` | Issue #1274: `BOOT_CD_CONTINUE` のとき `jmp boot_cd_continue`（このビルドでは戻らない） |
| `src/boot.s:37-38` | `@loop: bra @loop`（**停止ループ**。「成功を報告しない」と明記） |
| `src/boot.s:47-52` | VECTORS: IRQ2/BRK, IRQ1/VDC, Timer, NMI, Reset の全てが同じラベルを指す（Reset は `$FFFE`） |

ビルド検査はリセット先の形を構造で確認する: `tools/build_rom.py` の `verify_bank` が
`SEI, LDX #$FF` で始まり、任意の Issue #1248 ロゴ列（TXS, LDA #$F8, TAM #$02, JSR logo）と
任意の Issue #1274 継続列（JMP `$F000-$FFF5`）の後、`BRA self` で終わることを要求する。
既定 ROM はバイト同一再構築（`verify_dev_rom`）で最終的なバイト列を固定する。

### 停止時点の CPU・メモリ状態（既定 ROM）

| 項目 | 状態 | 根拠 |
|---|---|---|
| CPU 初期化 | SEI とロゴ呼び出し契約。`TXS` で SP=$FF に固定する（Issue #1248）。継続ユニットが `CLD`、MPR0=$FF、MPR1=$F8、SP=$FF を再設定してから媒体判定に入る（Issue #1274） | `src/boot.s:24-36`, `src/boot_cd_continue.s` |
| IRQ マスク | I=1（SEI）。全 IRQ ベクタが停止ループへ向く。`cd_entry` も SEI を再実行する | `src/boot.s:24`, `47-52` |
| MPR | MPR1=$F8 のみ設定する（ロゴ呼び出し契約）。リセット時の MPR7=0 のみ仕様で固定（`spec/rom-contract.json` の `reset_mapping`）。MPR0, MPR2..6 は UNKNOWN（MPR6 はラッパーが保存・復元する） | `src/boot.s:2-3` のコメント |
| 作業 RAM / スタック | ロゴ呼び出しのスタック（SP=$FF から最大 `$0E` バイト）、媒体判定の作業領域（`$2800` と `$3F40`）、`cd_entry` の結果ブロック（`$2300`）、転送先（`$2800`/`$3000`） | `src/boot.s`, `src/boot_cd_continue.s`, `src/cd_media_state.s`, `src/cd_load_exec_probe.s` |
| VDC | ロゴ表示ルーチンが初期化する。後続の媒体判定・ローダーは VDC を初期化しない（IRQ1/VDC は停止先のみ） | `src/boot.s`, `src/boot_cd_continue.s` |
| 結果の観測 | 成功時は `cd_halt_ok`、失敗時は PC の停止位置と `MS_RES`（媒体判定）または `$2300`（ローダー）。X=$FF はリセット識別子 | `src/boot.s:25`, `src/boot_cd_continue.s` |

## 2. 既存の DEV 専用起動コードの要約

| ファイル | 役割 | 初期化の内容 |
|---|---|---|
| `src/reset_entry.s`（#143） | 最小 reset、SEI/CLD、MPR0=$FF、MPR1=$F8、TXS=$FF。opt-in `CD_MEDIA_STATE` で `cd_media_state` を 1 回呼ぶ | `reset_entry:` 9-18 行。`reset_ready` は BRA 自己ループ（24 行） |
| `src/dev_boot_internal.s`（#501） | DEV 専用の CD 起動経路。`dev_boot_reset`（SEI 1 バイト、リセット先）→ `dev_boot_entry` | `dev_boot_entry:` 27 行。`cld`(28)、MPR0=$FF(29-30)、MPR1=$F8(31-32)、`ldx #$FF; txs`(33-34)、`jsr cd_media_state`(35)、`cmp #$01; bne dev_media_halt`(36-37)、`jmp cd_entry`(38)。`dev_media_halt: bra` 自己ループ（41-42 行） |
| `src/boot_cd_continue.s`（#1274） | 通常 DEV のロゴ後継続。CLD/MPR0=$FF/MPR1=$F8/SP=$FF → `jsr cd_media_state` → `$01` のみ `jmp cd_entry`、他は `dev_media_halt` で停止 | `boot_cd_continue:`、`dev_media_halt:` は BRA 自己ループ |
| `src/cd_media_state.s`（#144/#501） | READ(6) LBA 0 による媒体判定。`cd_media_state:` 47 行、`ms_done: rts` 234 行 | 結果は `MS_RES`（既定 `$2300`、DEV 経路は `-D MS_RES=$3F40`）。戻り値 A=X=状態 |
| `src/cd_load_exec_probe.s`（#14/#5） | `cd_entry`（46 行）。CSH、MPR0..MPR7 を全て再設定、SP=$FF、READ(6) LBA 5 を `$2800` へ、`$3000` へコピーして実行 | `.ifdef DEV_BOOT_INTERNAL` でリセットベクタを `dev_boot_reset` にする（449-455 行） |
| `src/startup_probe.s`（#4） | 診断用の完全なマッピング（MPR2..7 を 1,2,31,3,4,0）。CD は読まない | 参照用。CD 起動の前提ではない |
| `tools/build_dev_boot_internal.py` | `dev_boot_internal` ROM を組み立てる。`REQUIRED` のラベル、リセット先の SEI、`dev_boot_entry == reset+1` を検査 | `MS_RES = 0x3F40`（24 行） |

### 再利用できる部品と前提条件

| 部品 | 再利用できる内容 | 前提条件 |
|---|---|---|
| `dev_boot_entry` の 7 命令（`dev_boot_internal.s:28-34`） | CLD、MPR0=$FF（CD I/O `$1800`）、MPR1=$F8（作業 RAM、スタックページ `$2100..$21FF`）、SP=$FF | リセット先が SEI 1 バイトで、直後がこの labelled 位置であること（`build_dev_boot_internal.py:83`） |
| `cd_media_state` | READ(6) LBA 0、`$01` が MEDIA_SIGNATURE_OK、他は失敗状態 | MPR0/MPR1 のみ使用。MPR2..7 は不要。I フラグは変更しない（ポーリングのみ）。JSR 用の有効な SP。結果ブロックを DEV 経路の `$3F40` に置く |
| `dev_media_halt` | 媒体判定が `$01` 以外のとき、READ(6) LBA 5 を発行せず停止する | 判定の観測は PC と `MS_RES` で行う |
| `cd_entry`（`cd_load_exec_probe.s`） | MPR2..7、CSH、SP、結果ブロック `$2300` のクリア、LBA 5 の転送と実行 | `jmp` で入る。自分で MPR を全て設定するため、呼び出し前の MPR2..7 は不要 |
| `tools/build_dev_boot_internal.py` のリンク検査 | ラベル存在、リセット先バイト、API 表と未使用バンクの同一性 | `make dev-rom` の成果物（`verify_dev_rom` が要求） |

### 既存経路で足りない点

1. `dev_media_halt` は裸の自己ループで、停止理由を区別する値を残さない。判定値は `MS_RES`（`$3F40`）と A=X にしか無い。
2. `dev_boot_entry` は `csh` を設定しない。CD 転送は `cd_entry` の CSH 設定後に行うため、媒体判定は既定の速度のまま動く（Geargrafx 統合試験で検証済み）。
3. `reset_entry.s`（#143）の経路は `$2300` を使い、`cd_entry` と同じ結果ブロックを共有する。DEV の CD 起動では `dev_boot_internal` の `MS_RES=$3F40` を使うこと。

## 3. 実装: 通常 DEV 起動の継続（Issue #1274）

Issue #1274 は、通常 DEV ROM のロゴ表示後に `src/boot_cd_continue.s` を置き、
既存の `cd_media_state` と `cd_load_exec_probe.s` の `cd_entry` を再利用する。
新しいローダーや新しい READ(6) 実装は追加していない。

- `tools/build_multibank_experimental.py` の `run_profile` は `dev-multibank` のときだけ
  `BOOT_CD_CONTINUE` を定義し、`boot_cd_continue.o`、`cd_media_state.o`（`MS_RES=$3F40`）、
  `cd_load_exec_probe.o`（`BOOT_CD_CONTINUE`、VECTORS を出さない）を bank0 にリンクする。
- G5 ビルダーと実験プロファイルはこの経路を通らず、`src/boot.s` の停止ループを維持する。
- 実験用ローダーを通常 DEV ROM へ無条件に取り込むことはしない。媒体判定が `$01` を返した場合だけ
  `cd_entry` に制御を渡す。

### 初期化の順序（`src/boot_cd_continue.s`）

```
dev_boot_reset:  sei                 ; リセット先（1 バイト）。I=1 で IRQ をマスク
dev_boot_entry:  cld
                 lda #$FF : tam #$01 ; MPR0 = IO（$1800 CD-ROM2）
                 lda #$F8 : tam #$02 ; MPR1 = 作業 RAM（$2000-$3FFF、スタックは $2100-$21FF）
                 ldx #$FF : txs      ; SP = $FF
                 jsr cd_media_state  ; A=X=状態、結果は MS_RES（$3F40）
                 cmp #$01 : bne dev_media_halt   ; $01 以外は READ(6) LBA 5 を発行しない
                 jmp cd_entry        ; 転送と実行（MPR2..7 は cd_entry が設定）
dev_media_halt:  bra dev_media_halt  ; 失敗の停止位置（PC で判定、A=X=状態）
```

### 既存 `boot_cd_continue` のコード

```
boot_cd_continue: cld
                  lda #$FF : tam #$01 ; MPR0 = IO（$1800 CD-ROM2）
                  lda #$F8 : tam #$02 ; MPR1 = 作業 RAM
                  ldx #$FF : txs      ; SP = $FF
                  jsr cd_media_state  ; A=X=状態、結果は MS_RES（$3F40）
                  cmp #$01 : bne dev_media_halt
                  jmp cd_entry        ; 既存ローダー入口
dev_media_halt:   bra dev_media_halt
```

### 失敗時の診断状態

- 停止位置は `dev_media_halt` の 1 点だけであり、判定は PC と `MS_RES+0`（状態）で行う。
- 状態値は `$01`（成功）、`$02`（媒体不明）、`$03`（データなし）、`$81..$8A`（バス・タイムアウト・ステータス）。
- 媒体判定の結果ブロック `$3F40..$3F46` は `cd_load_exec` の結果（`$2300..$231F`）と重ならない（`tests/host/test_dev_reset_init_static.py` で検査）。
- 停止時に X と A は状態値を保持する。ただし host は X を観測できないため、判定の根拠は `MS_RES` である。

**本設計で追加しないもの**: 新しい停止コード、新しい結果ブロック、MPR2..7 の独自割当、VDC 初期化、IRQ 処理、API 応答。
どれも純正側の契約（UNKNOWN）に依存するため、DEV 経路の最小初期化には含めない。

## 4. テスト

- `tests/host/test_dev_reset_init_static.py`（cc65 不要）:
  - 既定 ROM の停止ループ（`src/boot.s`）と、ビルド検査のリセット形（`tools/build_rom.py`）を固定する。
  - `dev_boot_entry` と `boot_cd_continue` の初期化 7 命令が媒体判定より前にあること、媒体判定の分岐順（`jsr` → `cmp #$01` → `bne dev_media_halt` → `jmp cd_entry`）を固定する。
  - 改変された入力（判定順の入れ替え、MPR1 書き込みの欠落）が拒否されることを、テスト内で確認する。
  - `MS_RES`（`$3F40..$3F46`）が他の結果ブロックと重ならないことを検査する。
  - 本書が `src/boot.s` の停止ループの行番号を引用していることを検査する。
- `tests/integration/geargrafx_1274_boot_transition.py`（固定 Geargrafx、合成 CD のみ）:
  通常 DEV ROM を `LoadBiosFromBuffer` + 合成 CUE で起動し、ロゴ → 媒体判定 → `cd_entry` →
  ペイロード実行 → `cd_halt_ok` を cold/warm で確認する。無媒体、不正媒体、転送破損、
  不正セクタ数が安全に拒否されることも同じ判定で確認する。
- 実行: `python3 -m unittest tests.host.test_dev_reset_init_static -v`、
  `make dev-rom`、`make test`、`TOOLS_DIR=... python3 tests/integration/geargrafx_1274_boot_transition.py`。
- RED の記録: Issue #1274 の実装前は、通常 DEV ROM がロゴ後に停止ループへ入るため
  起動遷移テストの `cd_halt_ok` 到達が失敗する（RED）。実装後に GREEN となる。

## 5. 非目標

- 純正 BIOS の起動順序、System Card のメモリ配置、割り込み ABI、VDC 初期化は UNKNOWN のまま。
- CD_READ（`$03`）、CD_BOOT、API 応答の実装はしない。
- `dev_boot_internal`（#501）のバイト列と `cd_entry` の契約は変更しない。
- 既定 DEV ROM の API 表・`$E800` 境界・バンク配置契約は変更しない（#1274 は BOOT セグメント内の追加のみ）。
- reference JSR gate は CLOSED のまま。
- 実機、第二エミュレータでの検証は行っていない。
