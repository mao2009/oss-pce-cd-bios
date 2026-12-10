# Roadmap — evidence-graded milestones (no date promises)

**Current revision (2026-12-10):** DEV implementation count **24/81**, **57 stubs**; owner-approved DEV_CALLABLE **0**, reference ABI VERIFIED **0/81**, reference JSR permitted **0/81**; `release_eligible=false`, `G5_OBSERVED=false`. These are not compatible BIOS API counts and release remains blocked. See [status](status.md).
**Historical snapshots:** main `233bd189` (2026-12-01) was **22/81** DEV and **59 stubs**; main `5a8dc5a` (2026-11-06) was **14/81** and **67 stubs**; main `f90c16b` was 9 DEV and 72 stubs; main `2954e90` was 13 DEV and 68 stubs. [PR #524](https://github.com/mao2009/oss-pce-cd-bios/pull/524) is **merged**, not an outstanding Draft. Synthetic disc and ABI experiments do not prove System Card or retail compatibility.

Current DEV implementation count: 24/81; current stubs: 57/81; owner-approved DEV_CALLABLE: 0; reference ABI VERIFIED: 0/81; reference JSR permitted: 0/81.

## Current work streams (2026-12)

Priorities are the Owner's; this list records state, not a re-prioritization.

- **Multibank migration** ([#1020](https://github.com/mao2009/oss-pce-cd-bios/issues/1020), OPEN P0): the normal DEV image already builds the `dev-multibank` profile (`$3F` in bank1, `$45` in bank3). Further slot promotion remains gated; migration is incomplete.
- **CD_EXEC `$05`** ([#243](https://github.com/mao2009/oss-pce-cd-bios/issues/243), OPEN P0): ABI UNKNOWN/BLOCKED; no callable BIOS service yet.
- **EX_BGOFF `$2F`**: DEV implementation landed ([Issue #57](https://github.com/mao2009/oss-pce-cd-bios/issues/57)); project-own contract only, ABI UNVERIFIED, awaiting owner approval.
- **Blackbox observation** ([#1065](https://github.com/mao2009/oss-pce-cd-bios/issues/1065) parent, [#1068](https://github.com/mao2009/oss-pce-cd-bios/issues/1068) runner): opt-in probe controls and genuine API entry observations exist; a confirmed return and genuine ABI verification remain 0.
- **Retail boot**: not observed (`G5_OBSERVED=false`). The remaining path is a genuine service contract for the first blocking API, then firmware-mediated boot, then retail compatibility.

## M0 — Foundation and diagnostics

- [x] Reproducible original HuCARD fixture, pinned tools, host tests and real Geargrafx CI
- [x] Original 256 KiB System Card **development-only** ROM with 81 candidate entries: one callable `EX_GETVER` override and stub slots (historical [#174](https://github.com/mao2009/oss-pce-cd-bios/pull/174): 80 fail-closed nonreturning stubs as merged; current counts and dated snapshots are in [status](status.md))
- [x] Real-core System Card loader/reset, slot, RAM/MPR/stack/IRQ observations and isolated startup checkpoint with non-zero CD-state marker ([#127](https://github.com/mao2009/oss-pce-cd-bios/pull/127))
- [x] Real-core guest READ(6) on synthetic discs, 1–3 2048-byte sectors, full RAM/phase/negative checks
- [x] Isolated real-core Geargrafx trace harness, CD status classifier and host-only CD_BASE model (not BIOS services)
- [x] Research, provenance/OSS audit and candidate API ledger
- [x] CD_BASE ABI evidence ledger ([#128](https://github.com/mao2009/oss-pce-cd-bios/pull/128)): six Issue #11 items recorded; ABI remains UNKNOWN
- [ ] Verify historical/production ROM mapping/vectors and essential **caller ABI** against independent evidence (#1/#3)

## M1 — Callable development firmware services and ABI validation

- [x] Implement the first **development-only callable OSS** service: `EX_GETVER` at slot `$1E` (candidate entry `$E05A`), returning X=3, Y=0 and preserving A in the tested setup ([#174](https://github.com/mao2009/oss-pce-cd-bios/pull/174))
- [x] Observe DEV `EX_GETVER` caller → callee → RTS return and balanced SP in pinned real Geargrafx cold/warm runs; retain independent-rebuild ROM byte-identity checks and blocked release gate
- [x] Merge the **8th DEV-only API**: MA_DIV16U at $43 with independent model, real-core tests, flag-combination and mutation checks ([#480](https://github.com/mao2009/oss-pce-cd-bios/pull/480)); DEV-only and not approved/ABI VERIFIED
- [x] Merge the **9th DEV-only API**: MA_MUL16S at $4F ([#495](https://github.com/mao2009/oss-pce-cd-bios/pull/495), Issue #494); DEV-only and not approved/ABI VERIFIED
- [x] Merge the **DEV-only internal boot path** ([#502](https://github.com/mao2009/oss-pce-cd-bios/pull/502)) and its CI wiring ([#506](https://github.com/mao2009/oss-pce-cd-bios/pull/506)); synthetic CD → RAM → jump is not BIOS CD_BOOT
- [x] Record **synthetic caller-stack safety experiment** ([#481](https://github.com/mao2009/oss-pce-cd-bios/pull/481)); MPR1=$FF violates the stack contract and causes VDC side effects before the guard can refuse; production gate remains BLOCKED (#473/#459/#367)
- [x] Extend project-defined DEV code to 17 slots at that time (EX_RND, MA_SQRT, MA_SIN, MA_COS, EX_SETWRT, EX_JOYSNS included); still no independent reference ABI verification.
- [ ] Independently validate the **full reference-BIOS `EX_GETVER` ABI** (including relevant flags/interrupts/conditions, provenance and cross-emulator evidence); [Issue #40](https://github.com/mao2009/oss-pce-cd-bios/issues/40) remains open; `abi: UNVERIFIED`
- [ ] Implement actual System Card initialization instead of the development reset checkpoint (#4)
- [ ] Implement callable `CD_RESET`, `CD_BASE`, `CD_READ` only as contracts permit, with inputs/outputs, flags, RAM/MPR/stack/IRQ, errors and negative tests. Current bus/host models are **not** callable BIOS services
- [ ] Test those new callers end-to-end, independently cross-check significant behaviors and satisfy all provenance/compatibility gates before any firmware release

## G5 checkpoint — 2026-11-13 (experimental, synthetic)

- [x] Merge [PR #788](https://github.com/mao2009/oss-pce-cd-bios/pull/788): three project-owned experimental service fragments (`$02`, `$03`, `$33`) connected in one synthetic-disc BIOS image, including READ(6) 2,048-byte transfer; NOT genuine ABI services.
- [x] Merge [PR #790](https://github.com/mao2009/oss-pce-cd-bios/pull/790): matched A/B/C fake-return versus D experimental-real effects under one synthetic medium, with cold/warm, ROM/manifest/PHASE matching, payload SHA/length, SP/MPR1 checks and mutation negatives. The comparison calls `$02 -> $33 -> $03`, distinct from #788 standalone ordering.
- [ ] **G5 retail title screen observed**: still **NOT_OBSERVED**. Prioritize opt-in, read-only local commercial measurement and classify the actual first IPL/API blocker before selecting the next genuine implementation; no proprietary inputs in source, CI or reports.
- [ ] Validate genuine reference caller ABI and production stack/MPR/IRQ/return/error semantics; JSR allowed `0/81`, ABI VERIFIED `0/81`, DEV_CALLABLE `0`, release gated off.

See [dated G5 evidence and limits](g5-progress-2026-11-13.md) and the [2026-11-18 addendum](g5-evidence-2026-11-18.md) (merges #799/#801/#803/#805/#806, #789 closed, #802 commercial observations HISTORICALLY_OBSERVED). These experimental checks do not complete M2's **firmware-mediated original-disc boot** or M3 retail compatibility.

## M2 — Self-authored CD program boot

- [x] Diagnostic guest sector read (not a BIOS service)
- [x] Merged [#122](https://github.com/mao2009/oss-pce-cd-bios/pull/122): CD→RAM payload execution/return diagnostic (**not** disc boot)
- [x] Multi-sector **DEV-only synthetic IPL** loader and MPR2/3 measurements on the 8 KiB HuCARD+CUE path ([#681](https://github.com/mao2009/oss-pce-cd-bios/pull/681), merged 2026-11-06); 22 test cases cold/warm, not BIOS boot.
- [x] Exercise the same 22 synthetic loader cases through the separate 256 KiB DEV image and Geargrafx `LoadBiosFromBuffer` ([#683](https://github.com/mao2009/oss-pce-cd-bios/pull/683), merged 2026-11-06); **no commercial System Card compatibility claim**.
- [ ] Implement BIOS-mediated disc recognition, code load and execution handoff
- [ ] Boot one original CD program **through the firmware startup/service path**
- [ ] Cross-check key behavior in another independent emulator

## M3 — Retail compatibility

- [ ] Implement verified CD/IRQ/memory/graphics/input/audio caller-visible services as needed
- [ ] Plan and, after satisfying safety gates, instrument the PC Engine CD version of *Shin Megami Tensei* in Geargrafx to identify the first blocking API; **not tested/booted yet**
- [ ] Test named lawful local retail editions without distributing commercial inputs
- [ ] Verify separate audio/input/save/play scenarios and regressions
- [ ] Release only after source provenance, ABI and independent evidence gates are met

## M4 — Wider support

- [ ] Older CD-ROM² and regional behaviors; Arcade Card separately
- [ ] Optional FPGA-loading validation; share approved evidence methods with other projects

## Boundaries

ROM size, loader acceptance, diagnostic PC checkpoint, synthetic sector read,
RAM payload execution, DEV-only caller return, independently verified reference
BIOS ABI, homebrew disc boot, retail boot and playability are **different
milestones**. Geargrafx is not physical hardware proof. The guarded reference-ROM
90-function/270-scenario **plan** from [#170](https://github.com/mao2009/oss-pce-cd-bios/pull/170)
does not mean those tests have been run, and optional private reference firmware
is never a distributed or CI input. `make release` remains BLOCKED;
`release_eligible: false` until compatibility, provenance and independent
verification gates are satisfied. The 81-entry reference static profile ([#477](https://github.com/mao2009/oss-pce-cd-bios/pull/477)) and EX_GETVER observation schema ([#475](https://github.com/mao2009/oss-pce-cd-bios/pull/475)) are merged on main as evidence only, not reference ABI VERIFIED; historical headered ROM SHA identity remains unresolved in [#476](https://github.com/mao2009/oss-pce-cd-bios/issues/476).
