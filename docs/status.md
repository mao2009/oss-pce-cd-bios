# Implementation status — current notes and dated historical snapshots

## Current ledger snapshot (`d00af136`) — historical main `233bd189`; this revision

- The normal DEV ledger at historical main `233bd189` (2026-12-01) has **22/81** implemented slots and **59 stubs**; Snapshot: main `d00af136` (2026-12-10). Owner-approved DEV_CALLABLE remains **0**, reference ABI VERIFIED **0/81**, reference JSR permitted **0/81**, and `release_eligible=false`.
- Merged DEV overrides: [#1009](https://github.com/mao2009/oss-pce-cd-bios/pull/1009) EX_IRQOFF ($2D), [#1013](https://github.com/mao2009/oss-pce-cd-bios/pull/1013) EX_SETDMA ($3B), [#1015](https://github.com/mao2009/oss-pce-cd-bios/pull/1015) EX_SETRED ($39), and [#1014](https://github.com/mao2009/oss-pce-cd-bios/pull/1014) EX_SETRCR ($38). [#1017](https://github.com/mao2009/oss-pce-cd-bios/pull/1017) adds a synthetic-only $4A observation gate; it grants no genuine execution permission and adds no DEV implementation slot. `G5_OBSERVED=false` remains unchanged.
- Counts are derived from `spec/dev_implementations.json` at the named main revision, not from experimental variants or commercial compatibility results. No new ROM or commercial-media execution is claimed here.
- **This revision:** adds AD_RESET ($10, Issue #25) as a project-defined DEV-only ADPCM reset-to-idle service (the reference AD_RESET ABI stays UNKNOWN; `src/overrides/slot_10.s`, contract in `docs/10-ad-reset-contract.md`), adds EX_SPRON ($30, Issue #58) and EX_SPROFF ($31, Issue #59), and links EX_DSPOFF ($33) in `OVERRIDES_HI`, on top of EX_BGOFF ($2F), EX_DSPON ($32), EX_ATNI ($47, synced from main #1204) and main `233bd189`; PR-candidate DEV ledger is **36/81** implementations and **45 stubs** (the ledger total, not a sum of the APIs named here; owner-approved DEV_CALLABLE 0, reference ABI VERIFIED 0/81, reference JSR permitted 0/81, `release_eligible=false`).
- **EX_DSPOFF ($33) reconciliation (#1193):** $33 links as a normal DEV override in the fixed `OVERRIDES_HI` tail (`$FF7A`, 41 bytes) and the `$E099` table entry resolves to it. It was already counted in the ledger (`spec/dev_implementations.json` lists `src/overrides/slot_33.s`), so #1193 changed no count; after the #1204 sync the ledger is **36/81 implementations and 45 stubs**; no slot is double-counted and no promotion is implied. Real-core execution of that linked body passes on the pinned Geargrafx core (8 runs, 6 mutants rejected); the G5 `$33`-exclusion capacity check (41 B freed, `$E099` -> `$FA10` BOOT dispatch kept) is recorded in `docs/ex-dspoff-real-cpu-g5.md` and is applied after the #1218 main sync (`fdbbb1e2`).
- **$50 MA_DIV8U / MA_CBASIS has a DEV-only WRAM implementation:** `src/overrides/slot_50.s` (78 B, lower `OVERRIDES`; bank0 headroom below `$E800` goes 213 B -> 140 B) implements the Owner-ruled WRAM method `AL/BL -> CL/DL` at `$F8:20F8-$20FE`. The A/X fixture `tests/fixtures/div8u/slot_50.s` remains a separate, unlinked project fixture, not this contract. The `$50` ledger entry stays `NOT_READY` with ABI `UNKNOWN`, no approval and no real-core evidence; `DEV_CALLABLE` remains 0. Genuine ABI and `MA_CBASIS` remain unresolved (#90, #1020, #1216).

## 2026-11-18 historical commercial FIRST-mode observation (fa694281)

- PR #812 was merged (G5 synthetic integrated chain: project experimental `$02` 2-base, `$03` commercial FIRST and `$33` EX_DSPOFF). At commit fa694281 the normal DEV ledger held **18/81** with **63 stubs** (all NOT_READY); genuine ABI VERIFIED **0/81**, owner-approved DEV_CALLABLE **0**, reference JSR permitted **0/81**, `release_eligible=false`, `G5_OBSERVED=false`. For latest figures see the Current ledger snapshot section above.
- Owner-permitted, private read-only commercial CD observations on [Issue #802](https://github.com/mao2009/oss-pce-cd-bios/issues/802#issuecomment-6977401984): CUE[0] `$02 → $33 → $4A` and CUE[1] `$1E → $4A`. Both hit the unimplemented `$4A` stub; cold/warm agreed; game title screen not observed. The commercial prefixes **did not invoke `$03`**; its FIRST mode remains synthetic-only evidence in this scenario.
- `G5_OBSERVED=false` and genuine `$4A` ABI UNKNOWN/BLOCKED. For the concise overview, see [project guide](project-guide.md), [G5 commercial re-observation](g5-commercial-reobservation-2026-11-18.md) and [visual README](../README.md).
- Earlier dates below remain historical version-scoped evidence; they are not new measurements on this documentation change.


## 2026-11-18 addendum — main `5b893616` (audit snapshot `04922be2`)

- Merged since 2026-11-13: [#799](https://github.com/mao2009/oss-pce-cd-bios/pull/799) (G5 DEV profile), [#801](https://github.com/mao2009/oss-pce-cd-bios/pull/801) (PUBLIC IPL loader, Issue #800 closed), [#803](https://github.com/mao2009/oss-pce-cd-bios/pull/803) (`$4A` SIMULATED diagnostic, Issue #793 CLOSED; genuine `$4A` ABI remains UNKNOWN/BLOCKED), [#805](https://github.com/mao2009/oss-pce-cd-bios/pull/805) (CD_BASE 2-base, preservation Issue #804 CLOSED), [#806](https://github.com/mao2009/oss-pce-cd-bios/pull/806) (CD_READ commercial FIRST mode, required CI GREEN including `verify-full`; parent #12 stays open). The FIRST-mode `$03` wiring is main-integrated as an experiment and must not be confused with genuine ABI.
- Closed by Owner: [#789](https://github.com/mao2009/oss-pce-cd-bios/issues/789) (matched-selection; PR #790 content verified in main), #783 and #777 (2026-11-18; scope superseded by the #788/#790/#801/#806 chain).
- Open: #802 (next commercial step, including FIRST-mode runs), #634 (this doc-sync parent).
- Correction: the 2026-11-18 audit's commercial NOT_RUN statement is superseded by Owner-permitted observations recorded on [Issue #802](https://github.com/mao2009/oss-pce-cd-bios/issues/802): standard G5 image runs reached IPLJMP with API orders `$02 -> $33 -> $4A` and `$1E -> $4A`, halting at the unimplemented `$4A` stub (HISTORICALLY_OBSERVED); the #803 SIMULATED diagnostic advanced conditionally to `$23 -> $25` and `$02`/`$21` -> `$1C` stops (SIMULATED_NEXT_API). Genuine `$4A` ABI stays UNKNOWN/BLOCKED; G5_OBSERVED=false. No commercial media was re-read for this documentation change.
- Ledger reading (historical main `233bd189`, 2026-12-01: 22/81; main `d00af136`. The two figures are different axes, not a contradiction. See the [2026-11-18 evidence addendum](g5-evidence-2026-11-18.md) for the variant ledger and the full evidence taxonomy.

## 2026-11-13 G5 update — merged on main `faad5170`

- **[#788](https://github.com/mao2009/oss-pce-cd-bios/pull/788) merged:** `$02 CD_BASE` project prototype + `$03 CD_READ` experimental link + `$33 EX_DSPOFF` project implementation execute in **one synthetic-only experimental BIOS**. Its service-chain evidence includes cold/warm Geargrafx return and READ(6) copying 2,048 bytes. It is not the genuine System Card ABI.
- **[#790](https://github.com/mao2009/oss-pce-cd-bios/pull/790) merged:** A/B/C/D matched synthetic-CD differential: A halts at `$02`, B uses fake RTS and halts at `$33`, C uses two fake RTS patches and halts at `$03`, while D performs three *experimental* service effects then halts cleanly. D's state/shadow/LINK_RES, LBA 268 sector transfer (2,048 bytes), both RTS-mutation negatives and cold/warm comparisons are covered by the PR's evidence. The comparison payload orders calls `$02 -> $33 -> $03`; #788's standalone triple-link experiment uses a different ordering.
- **Checks:** On PR #790 head `38e00a53`, all four GitHub Actions workflows succeeded. The author reported 5,468 host tests OK and nine focused pinned real-core integration tests passing; **this documentation change has not rerun those diagnostics**. CodeRabbit's earlier actionable threads were resolved; its final command returned “Review finished” with no additional inline findings.
- **Scope:** Commercial input in the #790 comparison was **NOT_RUN** (no opt-in, `./rom` was not inspected). Retail title screen **not observed**; no retail compatibility, true ABI verification or release eligibility follows. Ordinary `spec/dev_implementations.json` on historical main `233bd189` has 22/81 DEV implementations + 59 stubs. Snapshot: main `d00af136` (2026-12-10). This revision has 36/81 DEV implementations + 45 stubs. Approved DEV_CALLABLE **0**, reference ABI VERIFIED **0/81**, reference JSR permitted **0/81**, `release_eligible=false`.
See [the detailed dated G5 comparison](g5-progress-2026-11-13.md) and [experimental triple-link contract](unified-link-g5.md). The following 2026-11-06 paragraphs are a **historical snapshot**; they do not describe the later experimental G5 chain.


This is an **evidence-scoped, dated** snapshot of [main at 5a8dc5a](https://github.com/mao2009/oss-pce-cd-bios/commit/5a8dc5a0c0f67781ea3c6a45b88d133939a7f46b), not a promise of real-time compatibility. Recheck the [current source](https://github.com/mao2009/oss-pce-cd-bios) and [Actions](https://github.com/mao2009/oss-pce-cd-bios/actions) after this date.

**Verdict:** development-only diagnostic firmware; no release-eligible System Card BIOS, reference-ABI-verified APIs, independently established commercial-CD boot or game playability.

Historical main `5a8dc5a` (2026-11-06) has 14/81 DEV implementations and 67 stubs. Historical main `233bd189` (2026-12-01) has 22/81 DEV implementations and 59 stubs; Snapshot: main `d00af136` (2026-12-10). This revision implements EX_SPRON ($30, Issue #58) and EX_SPROFF ($31, Issue #59); EX_BGOFF ($2F, Issue #57) and EX_DSPON ($32, Issue #60) were previously merged, giving 36/81 DEV implementations and 45 stubs.
Current revision DEV implementation count: 36/81; current stubs: 45/81; owner-approved DEV_CALLABLE: 0; reference ABI VERIFIED: 0/81; reference JSR permitted: 0/81. (Historical main `233bd189`: 22/81 DEV, 59 stubs; main `d00af136`.)

## Distinct status metrics (this revision)

Derived from `spec/dev_implementations.json`, `src/overrides/slot_*.s` and `spec/reference_jsr_gate.json` in this revision (this revision). Historical main `233bd189`: 22/81 DEV implementations and 59 stubs; main `d00af136`.

| Metric | Status | What it proves |
| --- | ---: | --- |
| DEV implementation count | **36/81** | Project-defined diagnostic routines, **not** verified commercial ABI |
| Nonreturning stubs | **45/81** | Remaining candidate entries do not provide callable services |
| Owner-approved DEV_CALLABLE | **0** | No implementation has owner approval for general callable use |
| Reference ABI VERIFIED | **0/81** | No independently verified reference-BIOS ABI contract |
| Reference JSR permitted | **0/81** | Gate is closed; synthetic evidence does not grant permission |
| Commercial BIOS-mediated boots | **0 demonstrated** | No retail-title compatibility established |
| Firmware release | **`release_eligible: false`** | Release gates intentionally refuse publication |

The 35 installed development routines in this revision are `CD_RESET` ($01), `CD_BASE` ($02), `CD_READ` ($03), `AD_RESET` ($10), `BM_FILES` ($1D), `EX_GETVER` ($1E), `EX_JOYSNS` ($21), `EX_JOYREP` ($22), `EX_SCRSIZ` ($23), `EX_IRQOFF` ($2D), `EX_BGON` ($2E), `EX_BGOFF` ($2F), `EX_SPRON` ($30), `EX_SPROFF` ($31), `EX_DSPON` ($32), `EX_DSPOFF` ($33), `EX_DMAMOD` ($34), `EX_SETRCR` ($38), `EX_SETRED` ($39), `EX_SETWRT` ($3A), `EX_SETDMA` ($3B), `EX_BINBCD` ($3C), `EX_BCDBIN` ($3D), `EX_RND` ($3E), `MA_MUL8U` ($3F), `MA_MUL8S` ($40), `MA_MUL16U` ($41), `MA_DIV16S` ($42), `MA_DIV16U` ($43), `MA_SQRT` ($44), `MA_SIN` ($45), `MA_COS` ($46), `MA_ATNI` ($47), `MA_MUL16S` ($4F) and `MA_DIV8U` / `MA_CBASIS` ($50). Historical main `233bd189` has 22/81 DEV implementations (without EX_DSPON or EX_BGOFF); Snapshot: main `d00af136` (2026-12-10). Every routine has **DEV-only** evidence and no promotion to reference ABI VERIFIED.
## Boot and media paths

| Target | Verified scope | Not established |
| --- | --- | --- |
| `make build` / `make test-real-core` | Original 8 KiB HuCARD smoke and real-core fixture | Firmware BIOS boot |
| `make dev-rom` / `make dev-test` | 256 KiB DEV loader/reset and development API contract checks | Production API or ABI parity |
| `make dev-cdread-integration` | Synthetic guest SCSI READ(6) to RAM | Callable `CD_READ` |
| `make dev-cdload-exec-integration` / `make dev-boot-internal-integration` | Synthetic payload copy, execution and return | BIOS-mediated `CD_BOOT` / `CD_EXEC` |
| `make dev-ipl-boot-integration` | Single-sector PCEX, synthetic media | Commercial IPL format |
| `make ipl-loader-integration` | Multi-sector IPL, 8 KiB HuCARD+CUE path (#681) | System Card BIOS-loader path |
| `make dev-bios-ipl-loader-integration` | Multi-sector IPL, **separate 256 KiB DEV image**, Geargrafx `LoadBiosFromBuffer` (#683) | System Card-compatible boot/ABI |

The two multi-sector paths are **not** a replacement for the existing single-sector PCEX experiment and do not convert the ordinary `make dev-rom` output into a complete production BIOS.

## Changes reflected through 2026-11-06

- [PR #524](https://github.com/mao2009/oss-pce-cd-bios/pull/524) merged EX_SETWRT on 2026-10-28; historical main `5a8dc5a` (2026-11-06) has 14 DEV implementations and 67 stubs. PR #748 added EX_JOYREP ($22, Issue #44). Historical main `233bd189` (2026-12-01) includes EX_IRQOFF ($2D, Issue #55), EX_SETDMA ($3B, Issue #69), EX_SETRED ($39, Issue #67) and EX_SETRCR ($38, Issue #66): 22/81 DEV implementations and 59 stubs. Snapshot: main `d00af136` (2026-12-10). This revision implements EX_SPRON ($30, Issue #58) and EX_SPROFF ($31, Issue #59). EX_BGOFF ($2F, Issue #57) and EX_DSPON ($32, Issue #60) were previously merged: 36/81 DEV implementations and 45 stubs. EX_DSPOFF ($33) is also a normal DEV override now (OVERRIDES_HI `$FF7A`, 41 B, #1193) in addition to the G5 CR-family experimental copy; it was already included in the ledger count; after the #1204 sync the count is 36/81 DEV implementations and 45 stubs.
- [PR #610](https://github.com/mao2009/oss-pce-cd-bios/pull/610) and [PR #614](https://github.com/mao2009/oss-pce-cd-bios/pull/614) added pinned ST/MPR and 51-case multi-byte block-transfer safety diagnostics. These do not establish a safe production calling convention.
- [PR #620](https://github.com/mao2009/oss-pce-cd-bios/pull/620) added frame-tracer measurement accounting. Capacity reported by the core differs from measured loss; missing/discontinuous entries must not be reported as exact per-frame maxima. See [frame-tracer measurements](frame-tracer-measurements.md).
- [PR #621](https://github.com/mao2009/oss-pce-cd-bios/pull/621) and [PR #590](https://github.com/mao2009/oss-pce-cd-bios/pull/590) improved the destructive-command guard and trusted-main CI separation. Neither constitutes an OS sandbox; [limitations](claude-destructive-guard.md) remain.
- [PR #681](https://github.com/mao2009/oss-pce-cd-bios/pull/681) merged 2026-11-06. Its evidence reports 22 synthetic loader cases, cold/warm, on **8 KiB HuCARD+CUE** plus MPR2/3 measurement.
- [PR #683](https://github.com/mao2009/oss-pce-cd-bios/pull/683) merged 2026-11-06. Its evidence reports the same 22 synthetic cases, cold/warm, on a **256 KiB DEV** image via the Geargrafx BIOS-buffer loader. CAP validation rejects a silent HuCARD fallback.

Those results are the **merged PRs' reported tests**, not tests rerun by editing this document.

## Current blockers

1. None of the reference-BIOS candidate API contracts has independently verified ABI behavior. No public DEV tests authorize proprietary reference JSR execution.
2. Production stack/MPR, IRQ, block-transfer and CD error/return contracts require additional independently reviewed, negative evidence; isolated safety observations are not a secure runtime guard.
3. The multi-sector DEV loader uses a **project-specific 16-bit additive checksum** (not a commercial IPL standard). The builder still embeds a 16-bit INDEX01 SEL; since #744 the guest computes body LBA in 24 bits and rejects over-range access. This is a project-specific diagnostic contract, not commercial IPL acceptance; the readback fault is modeled using a mutant ROM rather than a real bus failure.
4. No firmware-mediated retail boot, cross-emulator parity, save/playability test or physical hardware compatibility has been established. Neither private BIOS ROMs nor commercial CD data are public CI inputs.
5. `make release` / release gates continue to fail closed until proper provenance, production services, review and independent evidence are available.

See [roadmap](roadmap.md), [building](building.md), [testing](testing.md), [compatibility](compatibility.md), [81-slot API inventory](api-inventory.md) and [DEV IPL boot](dev-ipl-boot.md). Public numeric assertions are also checked against the source ledger by `tests/host/test_public_docs_current.py`; the test does not query live GitHub PR status.

## History

- 2026-10-22: main `f90c16b` had 9/81 DEV implementations and 72 stubs (historical).
- 2026-10-28: main `2954e90` had 13/81 DEV implementations and 68 stubs before #524 (historical).
