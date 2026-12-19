# 通常DEV起動: TOC選択からPUBLIC IPLローダーへの接続 (Issue #1279)

Status: **DEV ONLY / NOT compatible / NOT a BIOS ABI / NOT DEV_CALLABLE / release_eligible: false**.
ABI `UNVERIFIED`, `DEV_CALLABLE 0`, reference JSR gate `BLOCKED`, release gate `BLOCKED`.
合成媒体を pinned Geargrafx で検証し、さらにローカル商用媒体3件を読み取り専用で観測した
(商用の識別情報は本リポジトリに含めない。§5a)。

親: [#145](https://github.com/mao2009/oss-pce-cd-bios/issues/145)。
関連: [#291](https://github.com/mao2009/oss-pce-cd-bios/issues/291) /
[#635](https://github.com/mao2009/oss-pce-cd-bios/issues/635) /
[#670](https://github.com/mao2009/oss-pce-cd-bios/issues/670) /
[#744](https://github.com/mao2009/oss-pce-cd-bios/issues/744) /
[#1274](https://github.com/mao2009/oss-pce-cd-bios/issues/1274)。

## 1. 問い

通常DEV起動は、ロゴ表示と READ TOC によるデータトラック選択の後、
INDEX 01 を **診断用 PCEX ローダー** (`src/cd_load_exec_probe.s` の
`cd_entry_selected`) へ渡していた。PCEX ヘッダーを持たない商用媒体はここで
安全停止する。IPL 情報セクタは INDEX 01 + 1 にあり、PCEX とは別の形式である。

本変更は、LBA 0 が合成マジックを持たない媒体 (= 商用媒体を含む) について、
INDEX 01 を **既存 PUBLIC IPL ローダー**へ渡す。LBA 0 が合成マジックを持つ
診断媒体は従来どおり PCEX 経路 (`cd_entry`, LBA 5) を使う。

## 2. 変更

| | 変更前 | 変更後 |
| --- | --- | --- |
| 合成マジックあり (`$01`) | `cd_entry` (PCEX, LBA 5) | 変更なし |
| 合成マジックなし (`$02`) | TOC選択 -> `cd_entry_selected` (PCEX) | TOC選択 -> **PUBLIC IPLローダー** |
| 無媒体・READ失敗 (`$03`, `$8x`) | `dev_media_halt` | 変更なし |

```
logo
 -> cd_media_state (READ(6) LBA 0)
 -> $01: cd_entry            (診断用PCEX経路、回帰として維持)
 -> $02: cd_toc_select       (最初のDATAトラックのINDEX 01)
         -> 失敗: dev_media_halt
         -> 成功: A/X/Y = INDEX 01 -> ipl_set_sel -> ipl_runtime_entry
                  -> READ(6) INDEX 01+1 (情報セクタ)
                  -> validate_info (PUBLIC規則)
                  -> probe_last / copy_body / verify_body
                  -> MPR2..6設定 -> jmp IPLJMP
 -> $03/$8x: dev_media_halt
```

## 3. 再利用 (Lane B)

新しいIPLローダーを書き直さず、既存の PUBLIC ローダー
`tests/integration/ipl_loader_rom.s` を通常DEVイメージの bank 0 にリンクする。
同ファイルは従来から 8 KiB / 256 KiB の PUBLIC ローダー実験および G5 イメージで
使われている参照実装である。

追加したビルド条件 (すべて `tools/build_multibank_experimental.py` の
`dev-multibank` プロファイルのみ):

| define | 意味 |
| --- | --- |
| `IPL_PUBLIC` | PUBLIC 形式の検証規則 (MPR index 0..7 -> `$80+index`、IPLBLN 1..31、ロード終端 `$E000`) |
| `IPL_SEL_RUNTIME` | `IPL_SEL` 定数の代わりに、`ipl_set_sel` が A/X/Y を `isel` (3バイト) へ格納する |
| `IPL_NO_VECTORS` | VECT セグメントと `cd_halt_fail`/`cd_unexpected_interrupt` 名を抑止 (bank 0 の既存定義と衝突させない) |
| `IPL_BOOT_SEGMENT` | `.segment "BOOT"` へ配置 |
| `IPL_C4_MARKER_INVALIDATE` | 最終BODY転送後・IPLJMP前に `$2503` (CRシャドウ初期化マーカー) を無効化 (#844 の仕組みを再利用、Owner承認済み)。本変更が定義するのは dev-multibank のみ。G5の既定は off、スタンドアロンは未定義 |

ローダー源は `src_root` から読む。`map_required_multibank_input_keys()` が
dev-multibank の必須入力として登録し、`multibank_inputs()` が
`tests/integration/ipl_loader_rom.s` を追跡、`verify_multibank_manifest()` が
manifest の SHA-256 とディスク上の値を再照合する。閉じたキー集合には
この完全一致キーのみを明示的に追加している。

既定ビルド (テスト用スタンドアロンローダー) のバイト列は変えない。
`isel` の初期化・`ipl_set_sel` は `IPL_SEL_RUNTIME` のときだけ生成し、
既存の `IPL_SEL` 計算は `.else` 側にそのまま残す。既定イメージの SHA-256 pin
(`tests/host/test_696_default_image_hash.py`) は不変である。

## 4. メモリ契約

| 領域 | 内容 |
| --- | --- |
| bank 0 `$F000-$FE0E` | BOOT: boot/continuation/media/TOC/PCEX + PUBLICローダー |
| `$FF7A-$FFE0` | OVERRIDES_HI (不変) |
| `$FFF6-$FFFF` | VECTORS (不変) |
| `$E800-$EFFF` | 予約オーバーレイ (不変) |
| `$2100-$21FF` | スタック |
| `$2200-$29FF` | ローダー staging BUF |
| `$2F00-$2F7F` | ローダー結果ブロック RB |
| `$3000-$DFFF` | PUBLIC ロード範囲 (IPLSTA..IPLSTA+N*2048-1) |

PCEX 経路と IPL 経路は排他であり、両者のバッファを同時に使わない。
`MS_RES=$3F40`、`TOC_RES=$3F60`、ペイロードマーカー `$3F00-$3F12` は
ローダー BUF と重ならない。MPR1 は `$F8`、IPL ロード中は MPR2..6 を
ヘッダー値に切り替え、ローダー本体は MPR7 (bank 0) に留まる。

## 5. 検証 (Lane C, 合成媒体)

`make dev-ipl-connect-integration`
(`tests/integration/geargrafx_1279_ipl_connect.py`、pinned Geargrafx、cold+warm、11ケース):

- 正常系: AUDIOトラック + DATAトラック、INDEX 01 = 16、情報セクタ = 17、
  IPLBLK = 2、本文 = 18、IPLBLN = 1、IPLSTA = IPLJMP = `$3000`、MPR index `0..4`。
  READ(6) は LBA 0 -> 17 -> 18 (先読み) -> 18 (コピー)。RB は
  code 0 / stage 8 / copied 1 / nsec 1 / dst `$3000` / entry `$3000`。
  ペイロードが実行され、MPR2..6 は `$80..$84`、RAM の本文はディスクのバイトと一致。
- 負例 (いずれも制御移譲せず `ipl_halt_fail`):
  署名不正 (20)、IPLBLN 0 (22)、IPLSTA 範囲外 (23)、IPLJMP 範囲外 (24)、
  PUBLIC MPR index 8 (25)、本文が媒体終端外 (5)。
- 情報セクタ欠落 (20) と情報セクタ読取り中断 (4) は、READ(6) 要求列が
  媒体プローブ LBA 0 と情報セクタのみであること (BODY を読まない) を検査する。
- 本文読取り中断 (n=2、1セクタ転送後に中断) は copied=1 の部分転送を許容しつつ、
  制御移譲しないことを検査する。
- CRシャドウ: 最終BODYセクタが `$2502-$2504` に `(FF,A5,C6)` を残す媒体で、
  IPL移譲後に `$33` (EX_DSPOFF) を呼ぶ。マーカーは `$00` に無効化され、
  CR-family は拒否し、`$2502` は書き換えない。無効化しない旧ROMでは
  マーカー `$A5` のまま `$33` が受理され `$3F` を VDC CR へ書く (RED、旧HEADを使った
  ローカル一回限りの比較。自動テストには含めない)。

### 起動到達段階

| Stage | 合成IPL媒体 | 商用媒体3件 |
| --- | --- | --- |
| 0 BIOS起動 | PASS | PASS |
| 1 ロゴ表示 | PASS | PASS |
| 2 ロゴ処理終了 | PASS | PASS |
| 3 DATAトラック認識・選択 | PASS | PASS (READ TOC / INDEX 01) |
| 4 IPL読み込み・検証 | PASS (INFO+BODY+RDBACK) | PASS (INFO+BODY+RDBACK) |
| 5 IPLへの制御移譲 | PASS (合成ペイロード実行) | PASS (IPLJMP 実行) |
| 6 ゲーム初期化 | NOT_REACHED | BLOCKED (未実装BIOS API) |
| 7 ゲーム固有画面 | NOT_REACHED | NOT_REACHED |
| 8 タイトル画面 | NOT_REACHED | NOT_REACHED |
| 9 入力受付 | NOT_REACHED | NOT_REACHED |

### 5a. 商用媒体の観測 (サニタイズ済み)

Owner 承認のもと、ローカル商用媒体3件を読み取り専用で pinned Geargrafx 上で起動した。
ゲームタイトル・媒体パス・ハッシュ・LBA・セクタ内容は記録しない。

- 3件すべてで IPL 情報セクタの検証、本文 READ(6)、RAM 転送、読戻し和一致、
  MPR2..6 設定、IPLJMP への制御移譲に成功した (ローダー結果ブロック code 0 / stage 8)。
- 移譲後、ゲームコードが BIOS API を呼び出し、未実装スロットのトラップで安全停止した。
  最初の未実装スロットの分類は $02 (CD_BASE)、$4A (KEY_BIOS / EX_MEMOPEN)、
  $1D (BM_FILES) の3種で、媒体ごとに異なる。
- IRQ は無効、停止は `BRA *` の明示的トラップであり、暴走ではない。
- 画面はロゴのままで、ゲーム固有画面・タイトル画面には未到達。
- スクリーンショットは Owner 確認用のローカル成果物としてのみ保存し、公開しない。

API の実装は本Issueの範囲外であり、既存の API 関連Issueで扱う。

## 6. 既存PCEX経路の回帰

`make dev-boot-transition-integration` を新契約に合わせて更新した。
TOC選択後の PCEX 実行を期待していたケースは、現在は IPL 署名拒否
(`ipl_halt_fail`, code 20) を期待する。TOC が INDEX 01 を選ぶこと自体の検査は残す。
LBA 0 合成マジック経路 (PCEX) の正常系・負例は従来どおり。

## 7. #1274観測の訂正

[1274 observation](1274-normal-dev-boot-media-gate-observation.md) は当時の
リビジョンで「通常DEV起動にIPLローダー接続はない」と記録した。本変更でその記述は
現行HEADには当てはまらない (履歴としてのみ有効)。

## 8. 限界・未検証

- 実機ハードウェア、別エミュレーター、参照BIOSは未使用。
- 商用媒体の観測は Owner ローカル環境でのみ取得した (本リポジトリには媒体も証拠も置かない)。
  Stage 6 以降は未実装 BIOS API により停止し、本Issueの範囲外。
- PUBLIC形式のバイト14..31の意味、MPR規則の一般性は #635 の範囲で未確定のまま。
- エントリ時のレジスタ/IRQ契約は未確定。ローダーは `SP=$FF`、`X=Y=0`、`A=0` で移譲する。
  ランタイム入口は `sei` を実行し、呼び出し元が IRQ を有効化していても引き継がない。
- 合成テストの INDEX 01 は 16 のみで、24bit の上位バイト (INDEX 01 >= `$10000`)
  の繰り上がりは実コア未検証。**これは到達不能ではない**: 正規MSFの最大LBAは
  449849 (`$06DD39`) であり、`$10000` 以上は正規入力で到達可能。境界値の動的検証は
  [#145](https://github.com/mao2009/oss-pce-cd-bios/issues/145) のFOLLOW_UPとして管理する。
  本Issueの算術はコード検査のみ。
- INFO セクタ LBA (`INDEX 01 + 1`) の 21bit 範囲チェックはない。INDEX 01 が
  `$1FFFFF` の場合 `$200000` が LBA 0 として読まれる (TOC 由来では到達不能、防御的残存)。
- 既定スタンドアロンローダーとのバイト同一性は `tests/host/test_696_default_image_hash.py`
  で確認する。
- ゲーム初期化以降 (Stage 6-9) は本Issueの範囲外。
