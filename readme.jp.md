<div align="right">

[English](README.md) | **日本語**

</div>

![oss-pce-cd-bios — retro PC Engine CD research illustration](assets/readme/hero.svg)

<div align="center">

# oss-pce-cd-bios

**PC Engine / TurboGrafx-CD 向けオープンソース System Card 互換BIOSを目指す研究・開発プロジェクト**

*Researching a clean-room, open-source System Card BIOS replacement. Not compatible firmware yet.*

[![CI](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/ci.yml/badge.svg)](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/ci.yml)
[![Core harness](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/core-harness.yml/badge.svg)](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/core-harness.yml)
[![DEV diagnostics](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/api-source.yml/badge.svg)](https://github.com/mao2009/oss-pce-cd-bios/actions/workflows/api-source.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-365b94.svg)](LICENSE)

![Experimental](https://img.shields.io/badge/status-EXPERIMENTAL-805ad5.svg)
![DEV services](https://img.shields.io/badge/DEV%20routines-29%2F81-17a2b8.svg)
![Reference ABI](https://img.shields.io/badge/verified%20ABI-0%2F81-e55364.svg)
![Release](https://img.shields.io/badge/release-BLOCKED-c0392b.svg)
![G5](https://img.shields.io/badge/G5__OBSERVED-false-6b7280.svg)
![Platform](https://img.shields.io/badge/target-HuC6280%20%7C%20Geargrafx-4254ad.svg)

**[現在地](#現在地-at-a-glance) · [実測結果](#商用cdの観測) · [使い方](#試してみる) · [ドキュメント](docs/README.md) · [ロードマップ](#ロードマップ)**

</div>

> [!NOTE]
> **英語版 [README.md](README.md) が正本（Canonical / SSOT）です。** この `readme.jp.md` は日本語訳で、内容に相違がある場合は英語版を正としてください。

> [!IMPORTANT]
> **これは市販CDを動かせる完成済み互換BIOSではありません。** 開発用診断ROM・実験用API・合成媒体および許可されたローカル商用媒体の観測結果を公開しています。ゲームのタイトル画面到達、真正System Card ABI互換、リリース適格性は**未達**です。

## 現在地 / At a glance

![Development capabilities and limits — dated evidence snapshot](assets/readme/overview.svg)

| できていること | まだできないこと |
| :-- | :-- |
| 再現可能なDEV ROMと固定版Geargrafxの検証 | 互換System Card BIOSとしての配布 |
| 開発用ルーチン **29 / 81**、残り **52スタブ** | 正式ABI検証 **0 / 81** |
| 合成CDでのPUBLIC IPLと実験的CDサービスの結合検証 | 市販タイトル画面到達（**G5_OBSERVED=false**） |
| 商用CDの最初の停止APIの特定（読取り専用） | 実験コードを真正APIと認定すること |

<sub>過去のmain `233bd189`（2026-12-01）時点: DEV実装数 22/81、スタブ 59/81。main `d00af136` スナップショット。このリビジョンは EX_SPRON ($30, Issue #58) と EX_SPROFF ($31, Issue #59) を実装しています。EX_BGOFF ($2F) と EX_DSPON ($32) は既に統合済みです。DEV実装数 29/81、スタブ 52/81。商用媒体の観測図は **2026-11-18 / `fa694281`** の証拠を維持し、現在の互換性を示すものではありません。CIバッジはGitHub Actionsの現在の結果です。過去の基点は `f90c16b`（2026-10-22）。</sub>

このリビジョンのDEV実装数: **29/81**、未実装スタブ: **52/81**、Owner承認済み **DEV_CALLABLE: 0**、真正 **ABI VERIFIED: 0/81**、参照 **JSR permitted: 0/81**。（過去のmain `233bd189` 時点: DEV実装数 22/81、スタブ 59/81。main `d00af136` スナップショット。）これらは別々の評価軸です。詳細は [実装状況](docs/status.md) を参照。

## 商用CDの観測

![Two sanitized commercial-CD execution paths converge on the unimplemented $4A API](assets/readme/boot-path.svg)

- **CUE[0]**: PUBLIC IPL → `$02` → `$33` → `$4A` **停止**
- **CUE[1]**: PUBLIC IPL → `$1E` → `$4A` **停止**

どちらもINFO/BODY読込みとIPLJMPに到達し、cold/warmで結果が一致。**共通ブロッカーは未実装の `$4A`（KEY_BIOS / EX_MEMOPEN候補）**です。 `$03` commercial FIRSTは今回の商用prefixでは呼び出されていません。**起動成功ではありません。**

[実測の詳細と制限](docs/g5-commercial-reobservation-2026-11-18.md) · [Issue #802](https://github.com/mao2009/oss-pce-cd-bios/issues/802) · [API #84](https://github.com/mao2009/oss-pce-cd-bios/issues/84)

仮RTSによる`$4A`以降の進行はSIMULATEDにすぎません。詳細は[G5証拠追補](docs/g5-evidence-2026-11-18.md)を参照。

## しくみ / Architecture

![Experimental boot flow and evidence boundaries](assets/readme/architecture.svg)

実験用ビルダーは **PUBLIC IPL → RAMへのロード → 実験API呼出し** を観測します。通常DEV ROM、実験用BIOS、将来の互換BIOSは**別のもの**です。いずれか一つでの成功は、他のものに対するABI認定にはなりません。

[設計](docs/architecture.md) · [DEVと実験用ROMの違い](docs/project-guide.jp.md) · [API台帳](docs/api-inventory.md)

## 試してみる

Linux / WSL向け。診断用ROMは**市販System Cardの代わりに使えません**。

```sh
make setup          # 固定版ツールチェーンの準備
make dev-rom        # 開発用256KiB診断ROM
make test           # ホストテスト
make test-real-core # Geargrafx実コア診断
make check          # 安全・構造チェック
```

詳しい環境・実験手順は [Building](docs/building.md)、[Testing](docs/testing.md)、[Geargrafx](docs/emulator-geargrafx.md) へ。商用媒体は**明示的opt-inかつローカル読取り専用**、公開CIには含まれません。

## ロードマップ

![Milestones from research infrastructure through genuine ABI verification to game compatibility](assets/readme/roadmap.svg)

**次のP0:** `$4A`の呼出し契約を裏付け、実際の機能を独立実装・検証して商用経路を再観測する。仮RTS通過を互換性の証明にしません。

[Roadmap](docs/roadmap.md) · [現在の評価・改善課題](docs/project-review-2026-11-18.md)

## ドキュメント / Explore

| 見たいこと | 入口 |
| :-- | :-- |
| **初めて読む / できること** | [プロジェクトガイド](docs/project-guide.jp.md) |
| **構成・ビルド・テスト** | [セットアップ](docs/building.md) · [アーキテクチャ](docs/architecture.md) |
| **APIの実装状況・ABI** | [現状](docs/status.md) · [81スロット台帳](docs/api-inventory.md) |
| **商用CD・G5検証証拠** | [11/18再観測](docs/g5-commercial-reobservation-2026-11-18.md) · [G5履歴](docs/g5-evidence-2026-11-18.md) |
| **互換性・安全性・ライセンス** | [互換性の判定基準](docs/compatibility.md) · [来歴](docs/provenance.md) |
| **すべての資料** | **[ドキュメント索引](docs/README.md)** |

## プロジェクトを支援する / Support

この研究が役に立つと思われた場合:

- **[GitHub Sponsors で支援する](https://github.com/sponsors/mao2009)** — 支援はAI利用料、開発環境、互換性調査、検証費用に充てられます。
- **リポジトリにスターを付ける** — スターはPC Engine CDの研究・開発を行う他の方々への発見につながります。

支援は特定機能の実装や完成時期を保証するものではありません。開発状況・互換性は上記の記述のとおりです。

---

オリジナルのコード・文書は [MIT](LICENSE)。他者のソフトウェア・媒体・商標は各権利者に帰属します。NEC / Hudson Soft / Konami等の公式プロジェクトではありません。


---

[English README（正本）](README.md) · [ドキュメント索引](docs/README.md)
