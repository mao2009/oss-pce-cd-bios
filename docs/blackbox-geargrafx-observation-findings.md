# Geargrafx blackbox observation findings (R23-R37, confirmed subset)

> **Status**: Living evidence summary for confirmed/limited blackbox observations.
> Blackbox testing continues (Issue #1068 remains open). This document records only
> findings that are supported by cited R23-R37 evidence; it does not claim complete
> BIOS compatibility, genuine ABI verification, or physical hardware behavior.
> Geargrafx observations are emulator evidence only.

## Scope and safety

- Observation basis: pure System Card BIOS / project-own DEV ROM blackbox runs on
  pinned Geargrafx source `b49ae82a012eade566d72e9d61c9d95a5caa4da3` (local cached
  build). Runs used synthetic fixtures unless explicitly noted as owner-approved
  local commercial control observations (private media; no bytes/names/hashes/paths
  published).
- No BIOS disassembly/decompilation/internal instruction extraction. No ROM/media
  bytes, commercial field values, absolute private paths, or raw dumps are recorded.
- Safety gates unchanged: reference JSR ALLOWED 0/81, genuine ABI VERIFIED 0/81,
  `release_eligible=false`. No PC-force/JSR-force/gate bypass.
- Measurement heads are recorded per run batch (R23-R37 reports on Issue #1068).
  R32 DEV verification used latest-main detached worktree at `3c561773...`; pure-BIOS
  observations used the recorded R32 measurement head.

## 1. Confirmed emulator/trace contracts (Geargrafx pinned build)

### 1.1 READ(6) request/count semantics (pinned Geargrafx)
- READ(6) CDB byte 4 is the sector-count field; `0` is treated as 256 (SCSI
  convention) by the pinned implementation. Source-level confirmation at pinned
  Geargrafx `src/scsi_controller.cpp`: `ScsiController::CommandRead()` reads
  `m_command_buffer[4]` into `count`, normalizes `0` to 256, then sets
  `m_load_sector = lba` and `m_load_sector_count = count`.
- `ScsiController::LoadSector()` (`src/scsi_controller.cpp`) reads the current
  sector via `CdRomMedia::ReadSector()` into the controller data buffer, then
  increments `m_load_sector` (masked to 21 bits) and decrements
  `m_load_sector_count`; loading stops when the count reaches 0. The
  `src/cdrom_media.cpp` path only forwards `ReadSector(lba, buffer)` to the image.
- Interpretation (confirmed for this pinned source/observation): `count=2` means
  **2セクタ要求** (2 sectors requested and loaded into the controller buffer),
  with **3状態スナップショット** (`2 -> 1 -> 0`) of `m_load_sector_count` after
  successive load/decrement steps. Use wording **"2セクタ要求 / 3状態スナップショット
  (2->1->0)"**. Do not write "3-sector transfer" or "3 sectors read" without the
  snapshot qualifier.
- Scope of this evidence: **コントローラ側観測** (controller-side sector loading
  and count). Guest-side data-in transfer is a separate byte-by-byte REQ/ACK path
  (`ScsiController::UpdateDataInPhase()`); **ゲスト側受信完了は当該証拠のみでは
  未確認** (guest reception/completion is not established by load-count events
  alone).

### 1.2 CUE/BIN/PREGAP/LBA mapping (pinned Geargrafx)
Provenance: R24/R26 source inspection on pinned Geargrafx (R24 lane A raw note was
not available in the inspected temp location; R32 G marked it UNREVIEWED). Treat
function-name details below as source-inspection notes tied to pinned rev
`b49ae82a012eade566d72e9d61c9d95a5caa4da3`.

- PREGAP is logical placement (not file bytes) for CUEBIN; INDEX00 consumes file
  bytes. `track.start_lba = index1_lba + total_pregap_length + start_sector`
  (`CdRomCueBinImage::ParseCueFile`, source inspection).
- `MsfToLba` is frame conversion without the 150-frame subtraction in the free
  inline `MsfToLba` implementation (`src/cdrom_common.h`) used by CUE parsing
  (source inspection); track/PREGAP values are the parsed MSF frame positions as
  represented by that implementation.
- MODE1/2352 read returns 2048 user-data bytes after the 16-byte sync/header;
  MODE1/2048 reads 2048 bytes directly. CUEBIN read path does not validate EDC/ECC,
  sector header bytes, or mode byte during data read
  (`CdRomCueBinImage::ReadSector`, source inspection).
- TOC and subcode Q are synthesized for CUEBIN; lead-out is derived from file size
  (no minimum-leadout enforcement) (source inspection).

### 1.3 Frame-tracer observation contract (tooling)
- `overflow=true` may indicate **output-ring saturation only** (fixed 256-event
  output ring). It can coexist with core-trace accounting showing no
  gap/discontinuity/loss (`trace_events_dropped=0`, `gap_frames=0`,
  `discontinuity_frames=0`, `frames_accounted==frames`, `max_frame_scsi_events`
  MEASURED). (R30 C / R32 A evidence.)
- Safe under output-ring overflow (when fields are present): core-trace accounting,
  `ram_deltas` (independent from output ring), presence of retained events, MEASURED
  max counters.
- **Unsafe under output-ring overflow**: absence claims based only on retained event
  list (e.g. "2nd READ not observed", "no MPR change event"). Use "not observed in
  retained events (output ring overflow)" unless corroborated by independent
  evidence (`ram_deltas` for RAM-side effects, or overflow-free capture).
- Mitigation: `--no-observe-ram` reduces event volume; raise event ring only when a
  concrete validation need requires it.

## 2. Corrected interpretations

### 2.1 EDC/ECC and initial READ (R29 -> R30 correction)
- R29 reported a correlation where a public-generator default (zero EDC/ECC) case
  showed no initial READ in retained events, while an EDC-fixed case did.
- R30 controlled pair (same layout/BIOS/settings; only EDC/ECC bytes differed)
  showed **identical initial READ(6) presence and the same 2セクタ要求 /
  3状態スナップショット (2->1->0) progression** for both variants. A no-observe-ram
  rerun (overflow=false) also showed initial READ present for the zero-EDC case.
- Conclusion (scoped): **causation not supported**. The R29 H5 absence was an
  observation artifact/confound (output-ring overflow hiding retained CD events).
  Do **not** claim "EDC/ECC required for initial READ". This does not prove EDC/ECC
  never matters for other hardware/conditions.

### 2.2 R23-R26 wording audit (R32 G, evidence hygiene)
- R24 contained mixed "3 sectors transferred/read" wording; normalize to the
  2セクタ要求/3状態スナップショット form.
- R25/R26 sampled traces showed output-ring overflow with core-trace dropped frames
  0; definitive "no 2nd READ/no MPR change" absence claims must be qualified as
  retained-event absences unless corroborated.
- R23 raw per-case traces and some R25/R26 narrative summaries were unavailable in
  inspected locations: marked UNREVIEWED where raw evidence was missing.

## 3. Pure BIOS external observations (limited)

- Observed (emulator, pinned Geargrafx; R23-R24 evidence, see Issue #1068): BIOS
  boot, CD read activity after RUN input, initial READ(6), and 2セクタ要求 /
  3状態スナップショット progression. R24 also observed RAM staging copy of loaded
  sector bytes to a fixed WRAM window (project observation tooling; marker/execution
  not observed).
- R32 A (new, 300f, no-observe-ram, same synthetic disc/settings except input):
  no-RUN window showed no retained CD events; RUN@60 hold10 showed READ-related CD
  events with 2->1->0 load_count progression. **No region-transition events were
  observed in the retained output**; both runs experienced output-ring overflow, so
  this is not an absence claim outside the retained events. One MPR snapshot was
  retained per run; a retained-snapshot count does not establish absence of MPR
  changes. Core-trace accounting had no gap/loss. This is an input-conditioned
  observation, not a boot-completion claim.
- Commercial-disc control observations (owner-approved local private media, bounded
  runs; see Issue #1068 R23-R31 reports): showed bounded boot/read-activity
  progression in cited control runs. R31 Obs3 (90f, no-observe-ram) showed the same
  sanitized structural shape as a synthetic case in that window (not evidence of
  identical internal behavior). These are not payload-execution proof, not
  compatibility PASS, and not publishable as private media evidence.
- Not achieved/claimed: synthetic IPL natural boot acceptance/execution on genuine
  BIOS, genuine API entry/return observation (0 confirmed contracts in this R32-era report; newer opt-in `RUN_PULSE`/`WATCH_SLOT` entry observations are in [genuine API observation R2](genuine-api-observation-r2.md) §8, where a return is still only a stack-correlation candidate), genuine ABI verification.

## 4. DEV functional blackbox verification (project-own contract)

All DEV results below are **project-own DEV contract** evidence only. They are not
System Card genuine ABI verification and not physical hardware proof.

| Area | Contract | Evidence (R30-R32, Geargrafx real-core/integration unless noted) | Scope note |
|---|---|---|---|
| EX_BINBCD $3C / EX_BCDBIN $3D | project-own DEV | Host tests + real-core sample; BCDBIN 256 cold+warm harness; BINBCD full 256 sweep (R30 E baseline rerun) | Existing baseline rerun; emulator evidence only. |
| EX_RND $3E | project-own DEV | Real-core 3 phases x 256 calls matched host model; mutation negative rejected (R31 C) | Project-own LFSR only; System Card ABI UNCONFIRMED. |
| EX_SETWRT $3A | project-own DEV | Real-core 9 valid/rejected MAWR cases; 7 mutants rejected (R32 C recovery) | Contract-scope only. |
| EX_MEMOPEN $4A | project-own DEV | Host build/wiring tests + integration 56 tests (preservation/wiring/mutant-oracle) (R32 C recovery) | Includes preservation/wiring/oracle checks; not full genuine ABI behavior proof. |
| EX_SCRMOD $25 | project-own DEV | Host scaffold/build tests + integration 61 tests (B1 preservation scaffold + VDC/work-RAM/SP/chain) (R32 C recovery) | Includes scaffold/preservation checks; not full genuine ABI behavior proof. |
| EX_SETRCR $38 / EX_SETDMA $3B | project-own DEV | Real-core functional contract 16 cases (R36, PR #1113 merged): normal/boundary/reject, A/X/Y/SP/MPR preservation, VDC target writes + AR side effect observed per call boundary, repeated calls | RCR upper bits not observable (core stores 10 bits); mid-call state unobservable; no ABI claim. |
| EX_DOTMOD $24 / EX_SATCLR $36 / EX_SPRDMA $35 | project-own DEV | Host build/wiring/contract tests executed in R32 C recovery batch (part of 83 host tests); D=1/V=1 entry preservation + load-bearing mutant for $35 merged via #1117 (`fd7c2e7d`); same for $24/$36 in PR #1121 (merged) | **Host-only in R32**; real-core integration exists but was not run in R32 recovery. No CLV mutant exists for $35/$24/$36 in merged evidence; V=1 is asserted but not mutation-proven. |
| EX_DMAMOD $34 (multibank) | project-own DEV | test_multibank_ex_dmamod_carry 3 PASS (R32 E, real-core, latest main) | Multibank experimental profile on latest main. |
| MA_MUL8U $3F (multibank) | project-own DEV | geargrafx_multibank_3f basic 10 cases PASS (R32 E, real-core) | `--all` witness mode mismatch was repaired in R35-R36 without relaxing the MPR validator (PR #1115 merged); basic/RED/fault/witness paths pass. |
| CD media-state observation path | project-own DEV observation path (not BIOS API) | geargrafx_cd_media_state PASS (5 records) (R32 B) | No CD_STAT $E01B call; synthetic disc only. |
| CD stat-observation path | project-own DEV observation path (not BIOS API) | geargrafx_cd_stat_observation PASS (12 records) (R32 B) | No CD_STAT $E01B call; synthetic disc only. |
| CDLOAD_EXEC payload path | project-own DEV payload path | geargrafx_cdload_exec PASS (14 scenarios, cold+warm) (R32 D); R36 adds strict argument parsing + 4 boundary/error conditions, 18 scenarios total (PR #1116 merged) | RAM copy/execute/return/result-block checks; not genuine BIOS boot. |

## 5. Open items / non-claims

- Genuine IPL acceptance predicate for System Card BIOS: BLOCKED_SPEC (partial) by
  public-spec/OSS investigation; no official public spec confirmed.
- Genuine API entry/return observation: 0 confirmed contracts in this R32-era report. The newer permanent probe observed entries for `$02`, `$1D` and `$4A` with opt-in `RUN_PULSE`/`WATCH_SLOT`; a confirmed return remains 0 because RETURN is a stack-correlation candidate ([R2 §8 and R4.3](genuine-api-observation-r2.md)). Genuine ABI VERIFIED remains 0/81.
- Pure-vs-DEV matched-condition comparisons: 0 completed (candidates classified
  BLOCKED_CONTRACT/INCONCLUSIVE where applicable).
- R23 raw per-case traces and some R25/R26 narrative summaries: UNREVIEWED where
  unavailable.
- Multibank `--all` witness mode mismatch (R32 E): repaired in R35-R36 (PR #1115
  merged) without relaxing `_BODY_MPR_ALLOW`; not a release claim.

## 6. R35-R36 verification additions

R35 work started at main `1bfaa9f1`; R36 continues from `fd7c2e7d` (main after #1117).
This is not a merged-status tracker: each item states its status explicitly.

All items are emulator (pinned Geargrafx `b49ae82a`) or host evidence on
synthetic/project-own inputs. None is genuine System Card ABI verification, physical
hardware proof, or commercial-game compatibility. "Independently reproduced" means
a separate agent re-ran it in a fresh worktree and matched the reported counts.

### Merged
- **G5 EX_SPRDMA $35 D=1/V=1 preservation** (PR #1117, merged as `fd7c2e7d`): two
  real-core calls with P=`$4E`/`$4F`, exact A/X/Y/MPR/SP canary and cold/warm checks;
  balanced `B1+CLD+RTS` mutant goes RED only on the D=1 class.

### PRs recorded in R36 (all merged by R38)
- **EX_SETRCR $38 / EX_SETDMA $3B** (PR #1113): real-core functional contract with
  per-call VDC target-register and AR observation via call-prefix runs (16 cases,
  22 prefix runs, 6 forged-intermediate mutants rejected); host 24+24 OK;
  regressions `ex_setwrt` 9 and `bcd` 21 PASS. Guarantee is limited to call
  boundaries (mid-call state is unobservable); T=1 is not exercised.
  `real_core_evidence` remains empty; only a gate is recorded.
- **CD-ROM RAM 64 KiB** (PR #1114): original synthetic probe covers every byte of
  banks `$80-$87` (8 x 8 KiB) with the address-discriminating pair
  `A = lo ^ hi ^ bank`, `B = (lo + 2*hi + bank) mod 256` (injective over all 65536
  16-bit addresses). Result: 65536/65536 per pattern, cold+warm, per-bank 8192,
  MPR3 page 256/256. Same-bank address discrimination is exhaustive; alias and
  bank-independence checks are sampled; this is NOT exhaustive memory-fault
  detection. `$88` is observation-only (sampled offsets, writes not retained).
  No CD-DMA write coverage.
- **Multibank witness** (PR #1115): the witness marker is bound to the linked
  `witness_bank1_marker` symbol (not the first `A9 5A` occurrence), and the witness
  observes **both** linked bytes (opcode `A9` + operand `5A`) through MPR6. The
  observed pair must match only bank1 across every supplied bank image at the
  linked offset, so a supplied bank holding `00 5A` is rejected; the executed ROM
  is cross-checked against the linked bank images. Fail-closed negatives cover
  missing/ambiguous/wrong-bank/duplicate/mismatch/short inputs. `--all`:
  `GREEN: 10 cases, witness=2 red=2 faults=4`; `_BODY_MPR_ALLOW` unchanged. Claim is
  limited to the supplied linked bank images, not general bank identity.
- **CD load-exec boundaries** (PR #1116): strict `eject-after-data=N` parser
  (7 invalid forms rejected with exit 2), one-sector disc boundary PASS, READ(6)
  count=2 expected `INVALID_REQUEST`, partial read after 512 DATA_IN bytes expected
  `DATA_TIMEOUT` with buffer prefix = sector and tail = sentinel, mutated staging
  byte rejected. 18/18 scenarios, `cdread` 29/29, host 19/19.
- **G5 EX_DOTMOD $24 / EX_SATCLR $36 D=1/V=1 preservation** (PR #1121): two
  real-core calls with P=`$4E`/`$4F`, exact A/X/Y/P/MPR/SP and cold/warm checks;
  balanced `+CLD` mutant RED only on the D=1 entry and GREEN on the D=0 vector.
  V=1 is asserted but not mutation-proven (no CLV mutant).

### Blocked
- **Pure-BIOS observation**: BLOCKED_PERMISSION in R35 and R36 (documented input
  presence, but no explicit Owner permission for the run); 0 runs, no private input
  accessed.

### Source-reference corrections (section 1.2)

The pinned-source cross-check found that the function names in section 1.2 did not
exist. Corrected to `CdRomCueBinImage::ParseCueFile` (track layout),
free inline `MsfToLba` (`src/cdrom_common.h`), and
`CdRomCueBinImage::ReadSector` (MODE1/2352 header skip and absence of EDC/ECC
validation). The substantive claims were unchanged.

## Evidence index (Issue/PR comments)

Primary evidence is recorded as sanitized comments on Issue #1068 (R23-R37 reports
and independent reviews). This document is a scoped summary; unresolved claims must
be traced back to the cited report/review before reuse.
