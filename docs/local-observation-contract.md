# ローカル限定観測の認可契約（Round 38）

## 目的

開発者がローカル環境で参照 API を観測するための、**ローカル限定・非認証**の認可経路を、既存の署名付き Owner 承認経路から分離して定義する。本経路は `tools/refobs/local_observation.py` に実装し、既存の `PermitLedger` / `ObservationApproval`、entry preflight、MMIO pre-block、BRAM 隔離、命令メータ、hard deadline、sanitizer をそのまま再利用する。

本経路は **ABI の証拠ではない**。ローカル観測の記録であり、`LOCAL_UNAUTHENTICATED` として明示的に非認証とラベルする。

## 基本原則

- **デフォルト拒否**: 認可レコードがなければ `LocalObservationAuthority` は構築できず、観測は実行されない。
- **フラグでは有効化できない**: 環境変数、CLI オプション、`enabled=True` のような真偽値では有効化できない。認可は構造化レコード（`LocalObservationRecord`）によってのみ与えられる。モジュールは `os.environ` / `os.getenv` を参照しない。
- **既存経路を変更しない**: 署名検証経路、`NonceStore`、`owner_keys.json`、trust anchor には触れない。`LocalObservationAuthority` は `SignedApprovalAuthority` とは別型であり、署名・nonce・暗号・trust anchor の主張を持たない。

## 認可レコードと束縛

`LocalObservationRecord` は次のみを持つ。

- `approval`: 既存の `ObservationApproval`（slot, entry, run_id, ROM sha256, BRAM image sha256, Limits, 期限, save-data 保護, 環境 id）
- `head_sha`: 観測対象の正確なソース HEAD（40 桁小文字 hex）
- `owner_approval_ref`: 所有者の別経路承認を指す不透明トークン（パス・秘密・メディア識別子を含めない）

`head_sha` はホストが与える pin であり、実行中のバイナリがその HEAD からビルドされたことを証明する attestation ではない。ホストが自己申告した値として扱う。

固定コード:

- `LOCAL_HEAD_SHA_INVALID` / `LOCAL_OWNER_REF_INVALID` / `LOCAL_APPROVAL_SCOPE_INVALID`

`LocalObservationAuthority` はホストが与える pin と照合する。

- `expected_head_sha` が不正: `LOCAL_HEAD_PIN_INVALID`
- `expected_environment_id` が不正: `LOCAL_ENVIRONMENT_PIN_INVALID`
- レコードの HEAD と不一致: `LOCAL_HEAD_MISMATCH`
- レコードの環境 id と不一致: `LOCAL_ENVIRONMENT_MISMATCH`

`verify(binding)` / `verify_for(binding, limits=..., save_data_protected=..., executor_id=...)` は `ExecutionBinding` の slot / entry / run_id / ROM / BRAM / 環境を承認値と照合し、`LOCAL_SLOT_MISMATCH`、`LOCAL_ENTRY_MISMATCH`、`LOCAL_RUN_MISMATCH`、`LOCAL_ROM_MISMATCH`、`LOCAL_BRAM_MISMATCH`、`LOCAL_ENVIRONMENT_MISMATCH` で拒否する。`verify_for` はさらに実効 Limits（`LOCAL_LIMITS_MISMATCH`）、実効 save-data 保護（`LOCAL_SAVE_DATA_MISMATCH`）、executor identity（`LOCAL_EXECUTOR_UNBOUND` / `LOCAL_EXECUTOR_MISMATCH`）を照合する。

## 一回限りと期限

- 1 承認 → 1 permit → 1 実行。成功した verify は認可を消費し、2 回目は `LOCAL_APPROVAL_ALREADY_USED` で拒否する。一回限りは `LocalObservationAuthority` インスタンス単位であり、permit 側は `PermitLedger` 単位でもう一度一回限りを確認する。プロセスをまたいで永続する nonce は持たない（暗号学的承認の作業とともに延期する）。
- `now() >= approval.not_after` は `LOCAL_APPROVAL_EXPIRED` で拒否する。`not_after` が非数値・非有限（NaN/Inf）の場合は比較前に `LOCAL_APPROVAL_NOT_AFTER_INVALID` で拒否する。期限切れは黙って受理されない。
- permit 側でも `PermitLedger.consume` が一回限り・期限・束縛を再確認する。

## 実行とラベル

`LocalObservationEnvelope` は基底の `ExecutionEnvelope` を変更せず、認可元と policy の承認オブジェクトの同一性のみを要求し、結果を `LocalObservationOutcome` として返す。

- `authenticity` は常に `LOCAL_UNAUTHENTICATED`。
- `head_sha` は pin された HEAD。
- これらは sanitized `report` の固定キー（`REPORT_KEYS`）には追加しない。

executor は既存の分類（`GENUINE` / `SYNTHETIC` / `NATIVE` / `UNKNOWN`）を再利用する。`LocalObservationEnvelope` は基底の分類をそのまま使い、自身では executor kind を制限しない。`SYNTHETIC` はホストモデル経路、`NATIVE` は guard 付き record-stream 経路として基底の native 分岐が独自の guard / process isolation の下で受け入れる。`GENUINE` は引き続き `GENUINE_EXECUTION_DISABLED` で拒否する。新しい executor marker は導入しない。

## 恒久 JSR ゲートとリリースゲート

`spec/reference_jsr_gate.json` の恒久ゲートおよびリリースゲートは変更しない。ローカル観測は API の `execution` 状態や `release_eligible` を変更せず、slot "74" を含む全 slot は `BLOCKED` のままである。

## 配線の現状と残る Owner 判断

`GenuineExecutor` の `__call__` は mediated / process-isolation 経路と同じ呼び出し形 `(machine, charge, state, limits)` を受け、任意の `permit=` / `deadline=` キーワードをそのままラップ対象へ転送する（未指定時は `None`）。ラップ対象の契約はこの形に固定され、`machine` には mediated なメモリ面（呼び出し元が持たない場合は `None`）、`charge` には実行時チャージフック、`state` には entry 状態、`limits` には実効 Limits が渡る。ホストテストはテストダブルの呼び出し可能オブジェクトを `InstructionMeter` と process-isolation 経路に通し、引数の配線と、呼び出し前に拒否が発火することを確認する。

これは配線のみである。`GENUINE` 種別の executor は `runner.ReferenceRunner`、`ExecutionEnvelope`、`ProcessIsolation` のいずれでも `GENUINE_EXECUTION_DISABLED` で無条件に拒否され、上記の呼び出し形が実際に呼ばれることはない。恒久 JSR ゲートとリリースゲートは解錠しない。

**Owner 判断として残るもの**: 本物の実行を有効化するかどうか、有効化する場合の信頼境界・承認条件・実行環境（Issue #173 の enablement 条件）、恒久 JSR ゲートの解錠、および実 ABI 証拠としての扱い。これらは配線作業ではなく、本経路のコードはどれも有効化しない。

## 本経路が証明しないこと

- 承認者・所有者の本人性（署名・attestation がない）
- 実行環境の真正性・第三者 attestation
- 参照 API の ABI、戻り値、レジスタ、メモリ内容の意味
- 商用ゲームや実 System Card の互換性
- API の `DEV_CALLABLE` 化、リリース適格性、恒久 JSR ゲートの解錠

暗号学的承認および第三者 attestation は本経路の対象外であり、将来の別作業として延期する。
