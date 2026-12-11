# 81スロット暫定静的台帳の再生成検証（Issue #476）

**状態: 再生成検証のみ実装。正本 ROM の同一性は未確認（オーナー判断待ち）。**
本書は互換性を主張しない。参照 ABI の `VERIFIED` は 0/81、参照 JSR ゲートは 81/81 `BLOCKED`、
オーナー承認済み `DEV_CALLABLE` は 0、`release_eligible` は `false` のまま。これらの状態は本書と
付随するテストでは変更しない。証拠軸の分離は [ABI 証拠の3軸分離](abi-evidence-classification.md) を参照。

## 1. 正本 ROM 同一性のブロッカー（未解決）

Issue #476 の解除条件のうち、次は**オーナーが決める事項**であり、エージェントは決定しない。

1. 参照 ROM の正本（SHA-256 と、ヘッダの有無）をオーナーが確定する。
2. その正本を、ヘッダの有無を含めて `rom/` に配置し、SHA-256 が記録と一致することを確認する。
3. 固定版 cc65 `da65` で 81 スロット分の静的監査を実行する。
4. 台帳（ROM バイト・逆アセンブル全文・派生コードを含まない投影のみ）と、ツールの版および
   ROM の SHA-256 を記録する。

現時点では 1 が未確定である。したがって 2〜4 は実行できず、参照 ROM 由来の 81 スロット投影は
公開も保存もしていない。CRC32 の一致や過去の投影との一致は正本の証明ではない。
`tools/reproduce_static_triage.py` の `--expect-sha256` は、呼び出し側が渡した値を比較するだけで、
正本の同一性を証明しない（一致しても「正本」とは表示しない）。

## 2. 実装した再生成検証（ホスト）

`tests/host/test_abi3_81_slot_regeneration.py` が、合成の 81 エントリ画像（参照 ROM ではない）に対して
次を検証する。秘密の ROM は不要で、CI でも実行できる。

- **決定性:** 同一入力から 2 回生成した投影が JSON として一致する。
- **感度:** 1 スロットの callee のバイトを変えると投影が変わる（決定性の検査が意味を持つこと）。
- **分割:** 81 スロットが、既存の ABI-1 の 7 スロット（`spec/abi1_reference_review.json` の
  `scope.priority_api_ids`）と、残り 74 スロットに、重複なく分かれる。
- **公開境界:** 投影は同一性の値（ハッシュ、チェックサム等）と実行許可を持たない。
  `provenance.trust` は `LOCAL_ONLY_NOT_VERIFIED`、`execution_permission` は
  `NOT_PRODUCED_BY_THIS_TOOL`、`scope` は `STATIC_PROFILE_ONLY`。
- **入口テーブル:** 81 エントリ、3 バイト間隔、全エントリが `JMP`、ターゲットが 81 個で相異なる。

実行:

```
python3 -m unittest discover -s tests/host -p 'test_abi3_81_slot_regeneration.py' -v
```

この検査が示すのは**再生成の性質**だけである。参照 ROM に対する実行、ROM の同一性、参照 callee の
実行、ABI の検証、互換性のいずれも示さない。

## 3. 正本確定後のローカル再生成

正本の SHA-256 とヘッダの有無がオーナーから提示された後、ローカルで:

```
python3 tools/reproduce_static_triage.py --rom <local image> \
    --expect-sha256 <owner-confirmed SHA-256> --baseline <local baseline outside the repository>
```

終了コードは 0（既存フィールドがローカル baseline と一致）、1（不一致）、2（BLOCKED）、
3（UNBASELINED: 新しい指標が未検証）。0 は「正本の証明」ではなく「同じ入力からの再現一致」である。
投影はリポジトリにコミットしない（Issue #324 のオーナー裁定 A）。

## 4. 公開しない情報

参照画像の識別値、ROM バイト列、逆アセンブル全文、派生コード、スロット別の解析結果は公開しない。
ツールとテストは、値を出さずに分類（`PASS` / `FAIL` / `BLOCKED` / `UNBASELINED`）だけを表示する。
