# 通常DEV起動: ゲストREAD TOCによるデータトラック選択 (Issue #145)

Status: **DEV ONLY / NOT compatible / NOT a BIOS ABI / NOT CD_DINFO / release_eligible: false**.
ABI `UNVERIFIED`, `DEV_CALLABLE 0`, reference JSR gate `BLOCKED`, release gate `BLOCKED`.
本変更は通常DEVマルチバンクイメージの起動経路だけを対象とする。G5実験イメージの経路は変更しない。

親: [#145](https://github.com/mao2009/oss-pce-cd-bios/issues/145)。
関連: [#236](https://github.com/mao2009/oss-pce-cd-bios/issues/236) /
[#237](https://github.com/mao2009/oss-pce-cd-bios/issues/237) /
[#238](https://github.com/mao2009/oss-pce-cd-bios/issues/238) /
[#291](https://github.com/mao2009/oss-pce-cd-bios/issues/291) /
[#635](https://github.com/mao2009/oss-pce-cd-bios/issues/635) /
[#802](https://github.com/mao2009/oss-pce-cd-bios/issues/802) /
[#1274](https://github.com/mao2009/oss-pce-cd-bios/issues/1274) /
次段階: [#1279](https://github.com/mao2009/oss-pce-cd-bios/issues/1279)。

## 1. 問い

ロゴ表示後の通常DEV起動は、商用媒体をどこで止めていたか。前回の観測
（[1274 observation](1274-normal-dev-boot-media-gate-observation.md)）では、LBA 0 の
18バイトが本プロジェクトの合成ディスク magic `OSSPCE-CD-TEST-V1` と一致するかで
媒体を判定し、一致しなければ `dev_media_halt` に停止していた。CD のデータ領域は
LBA 0 ではなくデータトラックの `INDEX 01` から始まるため、これは媒体の内容では
なく「LBA 0 が起動セクタである」という仮定の失敗だった。

## 2. 変更

| | 変更前 | 変更後 |
| --- | --- | --- |
| LBA 0 の読取り | READ(6) LBA 0 | 変更なし（媒体有無の観測点として維持） |
| 合成 magic 一致 (`$01`) | `cd_entry`（PCEX を LBA 5 から） | 変更なし（合成媒体の回帰経路） |
| LBA 0 は読めるが magic なし (`$02`) | `dev_media_halt` | **READ TOC で最初の DATA トラックを選び、その `INDEX 01` を既存ローダーへ渡す** |
| 無媒体・バス/タイムアウト (`$03`, `$8x`) | `dev_media_halt` | 変更なし |

手順:

```
logo
 -> cd_media_state (READ(6) LBA 0)
 -> $01: cd_entry (既存の合成診断経路)
 -> $02: cd_toc_select (READ TOC)
         -> 失敗: dev_media_halt
         -> 成功: cd_set_read_lba(INDEX 01) -> cd_entry_selected (既存ローダー)
 -> $03 / $8x: dev_media_halt
```

ゲート削除や無条件成功ではない。TOC が DATA トラックを返さない場合、MSF が不正な場合、
21bit 範囲外の場合、転送が失敗した場合は従来どおり停止し、ペイロードを読まない。

> **訂正（後続リビジョン）:** 本節の `$02` 経路は当時のもので、現在は
> [#1279](1279-ipl-loader-connection.md) により INDEX 01 が PUBLIC IPL ローダーへ渡る。
> TOC 選択そのものの契約（選択トラック・INDEX 01・結果ブロック）は変わらない。

## 3. READ TOC の根拠（参照BIOSではない）

固定版 Geargrafx `0a74ecf...` のソース（デバイス層の実装）を根拠にする。

| 項目 | 内容 | 根拠 |
| --- | --- | --- |
| コマンド | `$DE`、CDB 長 10 | `src/scsi_controller.h` `SCSI_CMD_READ_TOC = 0xDE`、`CommandLength()` |
| CDB[1] | モード（0: トラック数、1: ディスク長、2: トラック情報） | `CommandReadTOC()` |
| CDB[2] | トラック番号（BCD） | 同上（`BcdToDec`） |
| モード0応答 | 4バイト: `[0]=$01`、`[1]=トラック数(BCD)` | 同上 |
| モード2応答 | 4バイト: `[0..2]=開始MSF(BCD, 絶対=LBA+150)`、`[3]=種別` | 同上 |
| 種別 | bit 2 セット = DATA、クリア = AUDIO | 同上 |
| `INDEX 01` | `CdRomImage::GetFirstSectorOfTrack()` は `Track::start_lba`（CUE の `INDEX 01` 絶対位置） | `src/cdrom_image.cpp`、`src/cdrom_cuebin_image.cpp` |

これは**エミュレータのモデル**であり、実機ドライブの測定ではない。実機の応答は `UNKNOWN` のままで、
本変更はそれを確認したとは主張しない。応答の4バイト以外は読まず、想定外はすべて拒否する。

## 4. 契約と結果ブロック

`cd_toc_select`（`src/cd_toc_select.s`、BOOT セグメント）:

- 入力前提: `MPR0=$FF`（CD I/O）、`MPR1=$F8`（作業RAM/スタック）、`I=1`。`MPR2..7` は触らない。
- 出力: 成功時 `C=0`、`A/X/Y` = `INDEX 01` LBA の下/中/上バイト（`cd_set_read_lba` の入力形）。
  失敗時 `C=1`、`A` = エラー状態。
- 結果ブロック `TOC_RES = $3F60`（16バイト）:

| 位置 | 内容 |
| --- | --- |
| +0 | 状態（0 成功、`$91`..`$9B` エラー） |
| +1 | 段階（最後に完了した手順） |
| +2 | トラック数（ドライブの BCD のまま） |
| +3 | 選択トラック（BCD） |
| +4..+6 | 選択 `INDEX 01` LBA（下・中・上） |
| +7 | 選択トラックの種別バイト（bit 2 = DATA） |
| +8 | 最後に読んだ `$1800` |
| +9 | SCSI status |
| +10 | SCSI message |

- エラー状態: `$91` selection timeout、`$92` command phase timeout、`$93` command byte ACK lost、
  `$94` data-in timeout / status before data、`$95` data byte ACK lost、
  `$96` status/message/bus-free timeout、`$97` SCSI status/message 非ゼロ、
  `$98` トラック数 0、`$99` BCD トラック数が不正、`$9A` DATA トラックなし、
  `$9B` MSF が不正または LBA が 21bit 範囲外。
- `TOC_RES` は `$2300`（ローダー結果）、`$2800`（ステージング）、`$3000`（実行領域）、
  `$3F00-$3F12`（マーカー/メールボックス）、`$3F40`（`cd_media_state` 結果）と重ならない。

## 5. 起動到達段階

段階の定義は Owner 指示の Stage 0..9 に従う。

| Stage | 商用媒体（変更前） | 商用媒体（変更後） | 状態の意味 |
| --- | --- | --- | --- |
| 0 BIOS起動 | PASS | PASS | |
| 1 ロゴ表示 | PASS | PASS | |
| 2 ロゴ処理終了 | PASS | PASS | |
| 3 正規媒体認識 | FAIL（LBA 0 で `MEDIA_UNRECOGNISED`） | **PASS（DATA トラックの `INDEX 01` を選択）** | データトラックの存在と位置の選択。IPL の有効性ではない |
| 4 IPL読み込み・検証 | NOT_REACHED | **FAIL（診断用 PCEX ヘッダ不一致）** | 真の IPL 情報セクタ検証は未接続。次のブロッカー |
| 5 IPLへの制御移譲 | NOT_REACHED | NOT_REACHED | |
| 6 ゲーム初期化 | NOT_REACHED | NOT_REACHED | |
| 7 ゲーム固有画面 | NOT_REACHED | NOT_REACHED | |
| 8 タイトル画面 | NOT_REACHED | NOT_REACHED | |
| 9 入力・ゲーム開始 | NOT_REACHED | NOT_REACHED | |

Stage 3 は「データトラックが存在する」ことだけを意味し、有効な IPL とは判定しない。
Stage 4 の PCEX 不一致は、選択した `INDEX 01` が本プロジェクトの診断用 PCEX ではない、という
安全な拒否である。データトラックの存在を IPL の成功に読み替えない。

## 6. 検証

### 実コア（固定版 Geargrafx、合成媒体のみ）

`tests/integration/geargrafx_1274_boot_transition.py` を拡張した。cold/warm の両方を実行する。

- 既存の合成マジック経路（LBA 0 magic -> LBA 5 PCEX）は変更なしで成功する。
- LBA 0 に magic がないが、DATA トラックの `INDEX 01 = 0` に PCEX がある媒体: TOC 経由で実行成功。
- AUDIO トラック 1 + DATA トラック 2、`INDEX 01 = 16`: LBA 0 の AUDIO を読み飛ばし、16 を読み実行成功。
- `INDEX 00 = 16`、`INDEX 01 = 241`（pregap 225）: 241 を選択して実行成功（`INDEX 00` を使わない）。
- 同レイアウトで PCEX を `INDEX 00` にだけ置く: `INDEX 01` を読むためヘッダ不一致で拒否。
- DATA トラックはあるが PCEX がない: 拒否。
- AUDIO のみの媒体: DATA トラックなし（`$9A`）で停止し、ローダーの READ(6) を発行しない。
- LBA 0 magic を1バイトだけ変えた媒体: TOC 経由になるが `INDEX 01` に PCEX がなく拒否。
- 既存の負例（セクタ数不一致、無媒体、途中中断、転送改竄、PCEX 各フィールド不正、
  マーカー不正）は維持する。
- `INDEX 01 = 4500`（ドライブ MSF `01:02:00`）の正例と、同じレイアウトで PCEX を
  `INDEX 00` にだけ置く負例を追加した。分が非ゼロの場合の変換と選択を実コアで確認する。
- `tests/integration/geargrafx_145_toc_msf.py`: `msf_to_lba`、`bcd_inc_track`、`bcd_to_bin`
  の単体を固定版 Geargrafx 上で cold/warm 実行する。期待値は実装から導出せず、
  `(m*60+s)*75+f-150` の固定表（`00:02:00 -> 0`、`00:59:74 -> 4349`、`01:00:00 -> 4350`、
  `01:02:00 -> 4500`、`02:00:00 -> 8850`、`99:59:74 -> 449849`）と、
  不正 BCD `$1A`・秒 60・フレーム 75・150 フレーム未満の拒否を含む。
  21bit 範囲の拒否は正規 BCD MSF では到達しない（最大 449849）ため、
  静的な検査のみで、動的実測とは主張しない。
- `tests/integration/geargrafx_api.py`: ロゴ直後・ローダー進入前のチェックポイントで
  MPR6/SP/MPR1 の復元を判定し、ゼロ埋めデータ媒体のローダー経路（TOC 成功、
  `INDEX 01` 読取り、不正 PCEX の拒否、ペイロード未実行、`cd_halt_fail`）を
  別チェックポイントとして判定する。ローダーが MPR6 を変えた後の状態で
  ロゴの契約を判定しない。
- 判定器は cold/warm のラベル順、`TOC_RES` の状態・選択トラック・`INDEX 01` LBA・種別、
  READ(6) の要求列（LBA 0 の媒体確認の後、`INDEX 01`）、実行コード、マーカーを検査する。

### 商用媒体（ローカル、非公開）

Owner 許可の範囲で、ローカルの商用媒体 2 件を読み取り専用で使用した。媒体名・パス・ハッシュ・
LBA・セクタ内容は記録しない。

| 項目 | 結果（2件） |
| --- | --- |
| LBA 0 の読取り | 成功、合成 magic なし（`$02`） |
| READ TOC | 成功。最初の DATA トラックはトラック 2、`INDEX 01` は非ゼロ |
| 選択後の読取り | `INDEX 01` の 1 セクタ読取りは成功 |
| 停止 | `cd_halt_fail`（診断用 PCEX ヘッダ不一致） |
| 到達段階 | Stage 3 PASS、Stage 4 FAIL |

同じ2件について、ホスト側の構造検査で、公開されている情報セクタ署名が `INDEX 01 + 1` の
オフセット 32 に存在することを確認した（内容・値は非公開）。これは #744 の位置契約を支持するが、
ローダーへの接続と本文読込みは未実測である。

商用媒体を公開 CI の必須入力にはしない。この表は再現可能な公開証拠ではなく、ローカル観測の要約である。

## 7. 主張しないこと

- `CD_DINFO`（slot `$0B`）の ABI 実装、caller/callee 契約、4バイト出力の意味。
- IPL 情報セクタの正当性、IPL 本文の読込み、IPL への制御移譲。
- System Card 互換性、BIOS ABI、CD_BOOT/CD_READ の VERIFIED、DEV_CALLABLE、`release_eligible`。
- 実機ドライブの READ TOC 応答、第2エミュレータ、実ハードウェア。
- タイトル画面到達。

既知の制約: 最初のトラックが AUDIO の媒体で、実機ドライブが AUDIO セクタへの READ(6) に
CHECK CONDITION を返す場合、LBA 0 の媒体確認が `$8x` を返して停止し、READ TOC へ進まない。
固定版 Geargrafx では AUDIO セクタの READ(6) は成功するため本経路に到達する。
実機の応答は `UNKNOWN` であり、この制約は実機で未検証である。

## 8. 安全ゲート

変更なし: ROM 256 KiB、既存バンク配置、`$E800-$EFFF` 予約領域、正式ROM pin 18件、
ALLOW/DENY、Artifact Guard、通常DEV/G5分離、genuine ABI 検証基準、Reference JSR gate `BLOCKED`、
`DEV_CALLABLE` 承認契約、`release_eligible=false`、release gate `BLOCKED`。

## 9. 次の作業

[#1279](https://github.com/mao2009/oss-pce-cd-bios/issues/1279): `INDEX 01 + 1` の情報セクタを読み、
既存 PUBLIC IPL 検証を再利用し、既存 PUBLIC ローダーへ接続する。バンク配置、MPR、IRQ、スタック、
`$E800-$EFFF` の契約を確認する。
