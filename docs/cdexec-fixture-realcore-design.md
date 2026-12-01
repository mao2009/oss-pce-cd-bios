# CD_EXEC 合成 fixture の実コア接続設計（Issue #240、設計のみ）

本書は `tests/host/cdexec_payload_fixture.py` の合成ペイロードを、既存の
実コア実験経路へ将来つなぐ場合の**接続設計**である。配線・実行は含まない。
命令列は自作のみとし、商用ゲーム・純正 BIOS のバイト・逆アセンブル・抽出値は
扱わない。`./rom/` は読まない。`release_eligible=false` のまま。

## 1. 対象 fixture（再掲・設計値）

- 自作 11 バイト（`LDA #$A5 / STA $3F00 / LDA #$5A / STA $3F01 / RTS`）。
  先頭配置 `PLACE_BASE`/`EXPECTED_ENTRY` = `$3000`、到達確認 marker `$3F00=$A5, $3F01=$5A`。
- 合成セクタ（2048 B）：magic `CDLP`、長さ・entry オフセット、以降 0 埋め。
  `EXPECTED_CODE_SHA256` / `EXPECTED_SECTOR_SHA256` は合成 fixture の設計値
  （純正由来ではない）。
- 負例：`NO_MEDIA` / `BAD_SECTOR_SIZE` / `BAD_MAGIC` / `BAD_LENGTH` /
  `BAD_ENTRY` / `BAD_DEST` / `BAD_SHA256`（host 検査済み）。
- 純正参照入力は `REFERENCE_CASE = {entry,mpr,stack: None}` = UNKNOWN で保持し、
  `decide_reference_jsr()` は常に `BLOCKED`（`REFERENCE_JSR_ALLOWED = 0`）。
  slot `$05` の純正 JSR は 0 回。`#173` の実行時遮断が証明されるまで許可しない。

## 2. 接続先（既存・別 Issue の所管）

| 構成要素 | 既存の実コア実験経路（Issues #14/#5） | #240 fixture との差分 |
| --- | --- | --- |
| セクタ生成 | `tools/build_cdload_exec.py` (`encode_sector`, header `PCEX`) | fixture は header `CDLP`（`build_sector`）。接続時はどちらかへ統一が必要 |
| ROM（stage 0） | `src/cd_load_exec_probe.s`（READ(6) で 1 セクタ取得→検証→`$3000` へ複写→jump） | fixture に stage 0 はない（#241 の範囲） |
| ペイロード | `src/cd_load_exec_payload.s`（marker + MPR1/SP 観測、`JMP (RETVEC)` で復帰） | fixture は marker のみ・`RTS` 終端。`JMP (RETVEC)` 契約を持たないため現行 harness では実行できない |
| 判定 | `tests/integration/geargrafx_cdload_exec.py`（cold/warm、RAM dump、marker/PC/MPR/SP 照合、負例は fail-closed） | fixture の負例は host 検査のみ。実コア負例は未接続 |

結論：#240 fixture は現行 harness のペイロード契約（`JMP (RETVEC)` 復帰・
`PCEX` header・MPR/SP 観測）を満たさないため、**本 PR では接続しない**。
接続は loader（#241）と handoff（#243）の実コア PASS を前提とする別 PR の範囲。

## 3. 将来の接続 PR が満たすべき条件

1. loader（#241：READ 済み 1 セクタの RAM ロード連結）が実コアで PASS。
2. handoff（#243：slot `$05` の最小ロード→制御移譲接続）の契約（MPR/SP/IRQ、
   成功時非復帰・失敗時復帰）が裁定済みで実コア正負例が PASS。
3. `#173` の実行時遮断が証明されるまで、純正参照入力の実コア実行は 0 回のまま。
   合成 payload のみを `build_exec_disc` 相当の合成 disc へ載せる。
4. 成功証拠：guest marker 到達（`$3F00`/`$3F01`）、cold/warm の RAM dump 全バイト一致、
   ROM と fixture の hash、core SHA・タイムアウトを記録。`release_eligible=false` 維持。

## 4. 状態台帳（本 PR 時点）

| 項目 | 状態 | 備考 |
| --- | --- | --- |
| 合成 marker 到達（host 構造検査） | PASS（host） | `load_payload` + `marker_present`、24 件 |
| ca65 独立照合 | PASS（host、ピン留め cc65） | `test_cdexec_payload_cc65_crosscheck.py`、4 件 |
| 合成 payload の実コア実行 | NOT_RUN | §2 の契約差分により未接続。harness の既存実験とは別物 |
| 純正参照入力の実行 | BLOCKED | `decide_reference_jsr` は常に BLOCKED。純正 JSR 0 回 |
| slot `$05` 配線 | NOT_STARTED | `src/`・Makefile に `E00F` なし（#239 台帳 F1） |
| 商用ゲーム互換・純正 callee 実測 | 対象外 | 本 Issue の対象外（完了条件に含まない） |

`UNKNOWN` / `NOT_RUN` / `BLOCKED` を `OBSERVED` / `VERIFIED` / `PASS` とは呼ばない。
本書の合成 fixture の完成を CD_EXEC ABI/ROM サービスの完成とすり替えない。

## 5. 検証

```sh
python3 -m unittest tests.host.test_cdexec_payload_fixture tests.host.test_cdexec_payload_cc65_crosscheck
python3 -m unittest tests.host.test_cdexec_contract_ledger
git diff --check
make check
```

実コア：#240 payload の実行は NOT_RUN（§2）。ピン留め Geargrafx 自体の動作は
既存の smoke（`tests/integration/geargrafx_smoke.py`）の結果を PR 本文に記録する。
