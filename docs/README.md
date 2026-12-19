# Documentation hub

[← English README](../README.md) · [日本語README](../readme.jp.md) · [Project guide](project-guide.md) · [Implementation status](status.md)

> **Research / diagnostics only.** A PASS applies only to its stated evidence scope. DEV routine count, genuine System Card ABI parity, retail boot, and release eligibility are separate axes.

## Start here

| Document | Purpose |
| --- | --- |
| [Project guide](project-guide.md) · [日本語版](project-guide.jp.md) | Goals, capabilities, and distinctions between DEV, experimental, and compatible firmware |
| [Status](status.md) | Snapshot: main `d00af136` (2026-12-10). Historical main `233bd189` (2026-12-01): 22/81, 59 stubs. This revision: 30/81 DEV, 51 stubs; ABI VERIFIED 0/81 |
| [Roadmap](roadmap.md) | Evidence-based milestones and remaining blockers |
| [Project review (2026-11-18)](project-review-2026-11-18.md) | Strengths, gaps, and recommended next actions |
| [Compatibility](compatibility.md) | Requirements for demonstrating actual game compatibility |

this revision: DEV implementation count 30/81, 51 stubs.

## Build, run, and architecture

| Topic | Documents |
| --- | --- |
| Reproducible builds | [Building](building.md) · [Toolchain](toolchain.md) |
| Firmware architecture | [Architecture](architecture.md) · [System Card ROM](system-card-rom.md) |
| Emulator and test harness | [Geargrafx](emulator-geargrafx.md) · [Testing](testing.md) |
| Test staging and CI | [Staging map v0](test-staging-map-v0-850.md) · [Staging survey](test-staging-survey-850.md) · [Perf baseline](test-staging-perf-baseline-850.md) · [Wrapper design](test-staging-wrapper-design-852.md) · [CI staging shadow](ci-staging-shadow-895.md) · [CI optimization](ci-optimization-part1-895.md) · [Nightly](nightly.md) |
| G5 harness and unified link | [Harness design](g5-harness-design.md) · [Harness baseline](g5-harness-baseline.md) · [Unified BIOS](unified-bios-g5.md) · [Unified link](unified-link-g5.md) |
| IPL experiments | [PUBLIC IPL](g5-commercial-ipl-path-800.md) · [DEV IPL](dev-ipl-boot.md) |
| Visual design and localization | [README visual maintenance](readme-visuals.md) |

## APIs and ABI

| Topic | Documents |
| --- | --- |
| Candidate services | [81-slot API inventory](api-inventory.md) |
| Normative docs | [Specification inventory](specification.md) · [ABI evidence classification](abi-evidence-classification.md) · [API stub scaffold](api-stub-scaffold.md) |
| Verification policy | [ABI contracts](abi-contracts.md) · [Verification tiers](abi-verification-tiers.md) |
| CD experiments | [CD index](cd-index.md) · [CD_BASE](cd-base-contract.md) · [CD_READ](cd-read-contract.md) · [Commercial FIRST](cd-read-commercial-first-mode.md) |
| Development implementation examples | [EX_DSPOFF](ex-dspoff-real-cpu-g5.md) · [EX_GETVER](abi2-getver-observation.md) |

## Observations and evidence

| Topic | Documents |
| --- | --- |
| **2026-11-18 local commercial observations** | [G5 FIRST-mode re-observation](g5-commercial-reobservation-2026-11-18.md) |
| Normal DEV boot long-run (#1274 follow-up) | [Media gate and title-screen reach](1274-normal-dev-boot-media-gate-observation.md) |
| Normal DEV boot data-track selection (#145) | [Guest READ TOC and INDEX 01 selection](145-guest-toc-data-track.md) |
| Normal DEV boot IPL connection (#1279) | [TOC INDEX 01 to the PUBLIC IPL loader](1279-ipl-loader-connection.md) |
| Earlier experiments | [G5 addendum](g5-evidence-2026-11-18.md) · [2026-11-13 snapshot](g5-progress-2026-11-13.md) |
| Evidence conventions | [Verdict schema](verdict-schema.md) · [Compatibility evidence](compat-evidence-schema.md) |
| Core, IRQ, and stack | [Geargrafx contract evidence](geargrafx-contract-evidence.md) · [MPR/stack](497-mpr1-stack-contract.md) |
| Blackbox wave reports | [Blackbox index](blackbox-index.md) · [Case result states (#1059)](1059-blackbox-case-result-states.md) · [Wave 1–2](genuine-blackbox-wave1-2-20261129.md) · [Wave 3](genuine-blackbox-wave3-20261129.md) · [Wave 5](genuine-blackbox-wave5-20261130.md) · [Wave 6](genuine-blackbox-wave6-20261130.md) · [Wave 7](genuine-blackbox-wave7-20261130.md) · [Wave 9](genuine-blackbox-wave9-20261130.md) · [Wave 10](genuine-blackbox-wave10-20261130.md) |
| CD ledgers and observations | [CD index](cd-index.md) · [CD_BASE ABI ledger](cd-base-abi-ledger.md) · [CD_SEEK ABI ledger](cd-seek-abi-ledger.md) · [CD_EXEC ledger](cd-exec-contract-ledger.md) · [CD_STAT observation](cd-stat-device-observation.md) · [CD-DA core](cdda-core-observation.md) |
| Reuse and OSS | [Reuse inventory](reuse-inventory.md) · [OSS candidate ledger](oss-candidate-ledger.md) · [OSS audit](oss-audit-systemcard.md) · [Reuse audit r3](oss-reuse-audit-r3.md) · [Reuse audit r4](oss-reuse-audit-r4.md) · [CD OSS survey](cd-oss-survey.md) · [CD reuse decision](cd-reuse-decision-309.md) |

## Safety and provenance

| Topic | Documents |
| --- | --- |
| Licensing and independent implementation | [Provenance](provenance.md) · [OSS audit](oss-audit-systemcard.md) |
| Release controls | [Fail-closed invariants](725-failclosed-invariants.md) · [P10 verification](725-p10-release-gate-verification.md) |
| Agent command safety | [Destructive command guard](claude-destructive-guard.md) |
| Advanced / archival material | `docs/contracts/` · `docs/design/` · `docs/evidence/` · `docs/research/` |

### Documentation and translation policy

- **English `README.md` is canonical.** `readme.jp.md` is its Japanese translation. Keep both updated in the same PR when status, badges, images, limitations, or links change.
- The image assets under `assets/readme/` are shared between languages; do not generate a second set of conflicting factual infographics.
- Dated 2026-11-06 and 2026-11-13 reports are **historical snapshots**, not evidence from the latest build.
- Do not publish commercial media identifiers, contents, hashes, raw traces, or proprietary disassembly.
- When implementation/evidence changes, update [Status](status.md), both READMEs, and [visuals](readme-visuals.md) together.
