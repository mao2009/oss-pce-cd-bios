# Wave 1 Public Spec Research - Partial Consolidation (2026-12-03)

> **Evidence boundary**: repo-evidence consolidation only. No ROM/BIOS disassembly, no commercial media, no genuine BIOS ROM callee execution. DEV-implementation real-core tests cited below are project-dev evidence only (NOT_READY, not genuine BIOS ABI evidence). Public web fetch incomplete for CD/MATH lanes (public web-fetch timeouts). All genuine ABI remains UNVERIFIED. This document does not promote `genuine_abi_verified`, reference JSR gate status, or release eligibility.


Status: **PARTIAL/GROUPED REPO-EVIDENCE CONSOLIDATION** (81 slots covered by grouped lane summaries; not a per-slot external-source completion claim). 6/8 lanes collected from lane reports; CD 0-15 and MATH 60-71,79,80 consolidated from repo evidence directly after retries timed out (public web fetch incomplete for those lanes). Per-slot evidence tags/explicit UNKNOWNs and contradiction tracking are managed in #1066/#1076; this PR does not claim #1066 acceptance as complete per-slot external review. See "CD/MATH detail (repo-evidence addendum)" below.
Evidence boundary: repo docs/specs + public-source citations recorded in repo; no ROM/BIOS disassembly, no commercial media, no genuine BIOS ROM callee execution. DEV real-core test citations (where present) are project-dev evidence only, not genuine BIOS ABI evidence. All genuine ABI remains UNVERIFIED.

## Lane results

### ADPCM 16-23 ($10-$17) - GROUPED REPO-EVIDENCE CONSOLIDATED (external fetch partial)
Source: lane report (session-local artifact, not archived in repo). External web-fetch chunk for $10-$13 (hex, decimal 16-19) timed out in later Wave 2 harvesting; repo-evidence fallback used for that subrange. Do not treat this lane as complete external-source review.
- Mapping/name: HYPOTHESIS (HuCC equate + Hugo HLE selector; Zeograd/Stum corroborate names). Entry candidates $E030-$E045.
- Contract: api_contracts all UNKNOWN; dev impl NOT_READY/null; BB_UNTESTED.
- Key public-spec leads (Zeograd, RE-derived, provenance PENDING): AD_RESET IN/OUT N/A; AD_TRANS has block/buffer/dh/len fields but HuCC vs Zeograd dh contradiction (C6); AD_READ/WRITE have buffer/addr type/size fields but AD_WRITE BL/BH text garbled and VDTIN note ambiguous; AD_PLAY has START/LENGTH/RATE/MODE with async playback; AD_CPLAY heading only (no details); AD_STOP IN/OUT N/A; AD_STAT returns A/X status bits.
- Contradictions/ambiguities: AD_TRANS dh meaning; AD_WRITE BL/BH encoding and VDTIN note; AD_CPLAY no public detail.
- Unknowns: all callee ABI/register/stack/MPR/RAM/flags/IRQ/error/sync/timing semantics; block basis; ADPCM RAM range/overflow; dependencies/order.

### BRAM 24-29 ($18-$1D) - COMPLETE
Source: lane report (session-local artifact, not archived in repo).
- Mapping/name: HYPOTHESIS (HuCC equate + Hugo selector). Entries $E048-$E057.
- Contract: api_contracts all UNKNOWN; dev impl NOT_READY/null; BB_UNTESTED. Rich repo research docs exist: `docs/contracts/bm-format.md`, `docs/305-bm-free-contract.md`, `docs/38-bm-delete-contract.md`, `docs/39-bm-files-contract.md`, `docs/observation-conditions-25-1c.md`.
- Caller-source facts (not callee ABI): BM_FREE no-arg macro, reads A status and _cx capacity, error forces _cx 0; BM_FORMAT wrapper checks bm_free then passes confirmation string pointer in _ax; BM_DELETE takes name<_ax> only, 12-byte name convention, 3-value comment (BM_OK/BM_NOT_FOUND/BM_NOT_FORMATTED) caller-expected only; BM_READ/BM_WRITE 4-arg caller wrappers; BM_FILES no HuCC wrapper found.
- Contradictions: HuCC BM_FORMAT comment/code mismatch; HuCC BIOS-call path vs HuC direct BRAM path B semantics differ; BM_READ caller comment internal inconsistency.
- Hazards: BM_FORMAT/BM_WRITE/BM_DELETE destructive; real BRAM/user saves must not be touched. All BLOCKED_ABI.
- Unknowns: all callee ABI fields; confirmation/format semantics; capacity unit; name matching; atomicity/power-loss; BRAM unlock/MMIO/MPR/IRQ side effects; error taxonomy.

### SYS/INPUT 30-34 ($1E-$22) - COMPLETE
Source: lane report (session-local artifact, not archived in repo).
- Mapping/name: HYPOTHESIS (HuCC+Hugo). Entries $E05A-$E066.
- DEV status: EX_GETVER has PROJECT_SPEC_ONLY impl (slot_1E.s), real-core tested, NOT_READY; EX_JOYSNS DEV_EXPERIMENTAL (slot_21.s, real $1000 I/O); EX_JOYREP PROJECT_SPEC_ONLY plain RTS (slot_22.s); EX_SETVEC/EX_GETFNT no impl.
- Genuine ABI: all UNKNOWN. EX_GETVER caller hypothesis A:X version, X==3 SuperCD check (HuCC), but exact encoding UNKNOWN. EX_SETVEC/EX_GETFNT/EX_JOYSNS/EX_JOYREP all behavioral fields UNKNOWN.
- Contradictions: EX_JOYREP name implies repeat control vs literature/plain RTS; EX_JOYSNS inventory mentions 5-port/trigger RAM but DEV reads pad 1 only.
- Unknowns: genuine inputs/outputs/flags/clobbers/stack/MPR/RAM/IRQ/errors/sync for all; EX_GETFNT font format/dest; EX_SETVEC vector format; EX_JOYSNS multi-pad/trigger/work-RAM; EX_JOYREP genuine behavior.

### VIDEO 35-51 ($23-$33) - COMPLETE
Source: lane report (session-local artifact, not archived in repo).
- Mapping/name: HYPOTHESIS. Minor name spelling differences: EX_VMODE/EX_VMOD, EX_HMODE/EX_HMOD. Entries $E069-$E099.
- DEV status: EX_SCRSIZ (35) PROJECT_SPEC_ONLY impl; EX_IRQOFF (45) PROJECT_SPEC_ONLY SEI-only; EX_BGON (46) PROJECT_SPEC_ONLY CR-shadow RMW. Others NOT_READY/null (some experimental fragments in docs only, e.g. EX_RCROFF D2, EX_DSPOFF fragment/G5 experimental).
- Genuine ABI: all UNKNOWN. Zeograd one-liners exist for some but are REFERENCE_ONLY/PENDING and sometimes conflict with DEV choices.
- Key contradictions: $20F3/$20F7 shadow address/register-update conflict across $2A-$33/$2C/$2D family; EX_IRQOFF genuine target (CPU I vs VDC CR bit 3 vs mirrors) unresolved vs DEV SEI-only; EX_DSPOFF Zeograd says "does not update VDC reg #5" vs DEV fragment writes CR.
- Hazards: IRQ/VDC/CR/shadow writes are high-risk without contract; ROM-layout ceiling blocked normal overrides for $2F-$33 historically.
- Unknowns: all genuine ABI fields; shadow/mirror semantics; timing; generation differences.

### DMA/RCR 52-59 ($34-$3B) - COMPLETE
Source: lane report (session-local artifact, not archived in repo).
- Mapping/name: HYPOTHESIS. Entries $E09C-$E0B1.
- DEV status: 56 EX_SETRCR, 57 EX_SETRED, 58 EX_SETWRT, 59 EX_SETDMA have PROJECT_SPEC_ONLY DEV impls (NOT_READY, no real_core_evidence, no approval). 52-55 NOT_READY/null.
- Genuine ABI: all UNKNOWN. EX_SPRDMA has Zeograd one-liner (DVSSR/$2214-2215) REFERENCE_ONLY; EX_SATCLR bare heading only. 63/64 contract docs: D1 functional BLOCKED, D2 preservation-only SIMULATED pathfinding only.
- DEV contracts (project-only): SETRCR latches RCR $06 from A/X; SETRED latches MARR $01; SETWRT latches MAWR $00; SETDMA latches DESR $11 only (dest-only subset). All reject X>=$80, MPR0=$FF window, SP lower bound, no VBlank/DMA start.
- Contradictions: DEV SETDMA is dest-only subset vs genuine DMA setup unknown; name/one-liner insufficient for SPRDMA/SATCLR.
- Unknowns: genuine ABI for all; DMA trigger/wait/completion; SATB target/range; $2214/$2215 ownership; generation differences.

### PSG/GRP/KEY/misc 72-78 ($48-$4E) - COMPLETE
Source: lane report (session-local artifact, not archived in repo).
- Mapping/name: HYPOTHESIS with major ambiguity. HuCC/Hugo/Zeograd/Stum partially agree on names but with conflicts. Slots 77-78 have no api_contracts name_observations/mapping_sources/sources.
- **Name/identity ambiguities (special evidence required):** $4A KEY_BIOS vs EX_MEMOPEN (generation-dependent bodies, Stum per-gen); $4B PSG_DRIVE vs PSG_DRIVER; $4C EX_COLORC vs EX_COLORCMD; $4D AD_STREAM_START and $4E AD_STREAM_POLL are Stum-unofficial names, absent from Zeograd/HuCC/Hugo, 1.0 N/A.
- Genuine ABI: all UNKNOWN. $4A has deep repo research (`docs/84-4a-contract.md`) but genuine behavior UNKNOWN; experimental preservation-only path is not ABI.
- Contradictions: $4A name/behavior generation split; $4D/$4E source-coverage gap.
- Unknowns: all behavioral fields; subfunction dispatch for PSG_BIOS/GRP_BIOS; $4A generation semantics; $4D/$4E official names/ABI/availability.

## CD 0-15 and MATH 60-71,79,80
See "CD/MATH detail (repo-evidence addendum)" below in this document (repo-evidence consolidation; retries timed out before producing artifacts).

## Cross-cutting Wave 1 findings
- Genuine ABI VERIFIED remains 0/81. All slots have `mapping_status: HYPOTHESIS` at best in `spec/api_contracts.json` (top-level confidence varies: e.g. SOURCE_SUPPORTED/UNKNOWN; contract-field confidence is separate).
- Most contract fields in `spec/api_contracts.json` are UNKNOWN; repo research docs add caller-source/HLE/secondary-public evidence but not callee ABI proof.
- Name/identity ambiguity requires special evidence for $4A,$4B,$4C,$4D,$4E and possibly others.
- DEV implementations (22 slots with impl objects; 59 null) are all `NOT_READY` in `spec/dev_implementations.json` (PROJECT_SPEC_ONLY/DEV_EXPERIMENTAL where present), not reference ABI.
- Reference JSR gate remains fail-closed/BLOCKED in current ledger scope (`spec/reference_jsr_gate.json` currently tracks slot 1 as BLOCKED/release_eligible=false; `tools/reference_jsr_gate.py` fail-closed, no ALLOWED path); natural observation path preferred.
## CD/MATH detail (repo-evidence addendum)

*Same evidence boundary as above; retries timed out before producing artifacts, so this section is direct repo-evidence consolidation.*

## CD 0-15 ($00-$0F)

### Cross-cutting
- Mapping: all HYPOTHESIS (HuCC equate + Hugo HLE selector; provenance PENDING). Hugo selector is not executable entry proof. Zeograd/Stum cited in docs as preliminary/unofficial.
- Implementation/verification: all NOT_STARTED / NOT_RUN, executed_callee=false. No genuine ABI VERIFIED.
- Name/identity conflicts: $0A HuCC CD_SUBQ vs Hugo CD_SUBA; $0C CD_CONTNTS vs Hugo CD_CONTENTS; $0D HuCC CD_SUBRD vs Zeograd CD_SUBRQ vs Stum CD_SUBRD (do not merge before evidence).
- Common hazards: CD/ADPCM/IRQ/MPR/BRAM side effects possible; no-disc/timeout/busy/data-track/audio-track boundaries; destructive or non-return paths possible for boot/exec.

| Slot | Name (candidate) | Entry | Contract confidence (repo) | Purpose hypothesis | Key known repo evidence | Contradictions/risks | Major unknowns |
|---:|---|---:|---|---|---|---|---|
| 00 | CD_BOOT | $E000 | contract fields UNKNOWN; mapping HYPOTHESIS | Boot screen/startup path | `docs/cd-boot-loader-spec.md`: DRAFT, many HYPOTHESIS/UNKNOWN; HuCC declares cd_boot; real IPL/header/entry/return semantics UNKNOWN. Dev synthetic IPL experiments exist but are DEV-only, not commercial contract proof. | Boot path may not return; sector/header assumptions unsafe. | Inputs/outputs/errors/stack/MPR/RAM/IRQ/timing; IPL format; boot failure behavior. |
| 01 | CD_RESET | $E003 | args/stack/mpr/ram/errors/sync HYPOTHESIS (caller-side/HLE separated); returns/clobbered/preserved/flags/irq UNKNOWN | Reset CD subsystem / wait readiness | `docs/cd-reset-contract.md`: caller-side HuCC no-arg; Hu-Go HLE marker $222D is HLE-only; hw bus-reset observation is BLOCKED as unverifiable evidence; synthetic judge exists; no ROM impl. | HLE marker vs BIOS behavior; hw observation not authentic callee evidence. | Callee return/flags/clobbers/preservation/IRQ/timing/error values; no-disc/busy completion. |
| 02 | CD_BASE | $E006 | all contract fields UNKNOWN | Set base for LBA/MSF/track addressing | `docs/cd-base-contract.md`: ABI UNKNOWN, no ROM impl; base unit absolute vs relative vs INDEX01 UNKNOWN; READ(6) LBA 21-bit measured separately. | Absolute vs INDEX01-relative indistinguishable on fixed fixtures. | Args/unit/range/errors/side effects/MPR/stack/IRQ/persistence across CD_RESET. |
| 03 | CD_READ | $E009 | many fields HYPOTHESIS in contract (caller-source derived), callee ABI unverified | Read CD sectors | `docs/cd-read-contract.md`: callee ABI not verified; transport claims have declared/LOCAL_ONLY/blocked evidence rules; T1-T4 require attested bundle for effective trust, currently BLOCKED; modes/count/base/bounds partly UNKNOWN/HYPOTHESIS. `docs/cd-read-diagnostic.md`, `tools/cd_read_contract.py`, Geargrafx probes exist. | Declared VERIFIED vs effective trust; mode 1/2/4/5 UNKNOWN; base absolute/relative UNKNOWN. | Callee ABI, invalid mode/count behavior, MPR/RAM/IRQ side effects, end-of-disc/error semantics on real BIOS. |
| 04 | CD_SEEK | $E00C | UNKNOWN | Seek to position | `docs/api-inventory.md` P0; name observations only. | Seek completion semantics unknown. | Input format (LBA/MSF/track), completion/async, errors, side effects. |
| 05 | CD_EXEC | $E00F | UNKNOWN | Load+execute from CD | `docs/cd-exec-contract-ledger.md`: callee unimplemented/unexecuted; no fixed-rev caller uses $E00F; SDK overlay uses cd_read+jmp $4000 (different path); success non-return HYPOTHESIS only; failure return UNKNOWN. Repo ROM not wired. | SDK overlay behavior != CD_EXEC callee; non-return hazards. | Args, load range, MPR/SP/IRQ/PC state, success/fail return behavior. |
| 06 | CD_PLAY | $E012 | UNKNOWN | CD-DA play | api-inventory P1; CDDA diagnostic exists for SCSI-layer observation, not BIOS ABI. | CD-DA vs BIOS API boundary. | Start/end/track mode args, state transitions, errors, async behavior. |
| 07 | CD_SEARCH | $E015 | UNKNOWN | Search/play position change | api-inventory P1. | Relationship to CD_PLAY/SEEK unclear. | Inputs, state transition, completion/error. |
| 08 | CD_PAUSE | $E018 | UNKNOWN | Pause CD-DA | api-inventory P1. | Pause/resume state semantics unknown. | Return/status, resumability conditions. |
| 09 | CD_STAT | $E01B | UNKNOWN | Drive status report | api-inventory P1. | Status encoding unknown. | Return registers/flags, no-disc/busy/error codes. |
| 0A | CD_SUBQ | $E01E | UNKNOWN | Sub-Q buffer/status | api-inventory P1. | Name Hugo CD_SUBA differs. | Buffer format, status values, timing. |
| 0B | CD_DINFO | $E021 | UNKNOWN | TOC/track/disc info | api-inventory P1. | BCD/buffer semantics unknown. | Input type, 4-byte buffer meaning, errors. |
| 0C | CD_CONTNTS | $E024 | UNKNOWN | Disc contents/track attributes | api-inventory P1. | Hugo name CD_CONTENTS differs. | Buffer format, track attribute encoding. |
| 0D | CD_SUBRQ/CD_SUBRD | $E027 | UNKNOWN | Subchannel read/request | api-inventory P1; Zeograd/Stum name conflict. | Name/function conflict must be resolved before testing. | Which operation, inputs, buffer, completion. |
| 0E | CD_PCMRD | $E02A | UNKNOWN | CD audio/PCM read or status | api-inventory P1. | May touch ADPCM/PCM hardware state. | Outputs, hardware status, side effects. |
| 0F | CD_FADE | $E02D | UNKNOWN | Fade CD-DA/ADPCM | api-inventory P1. | Affects audio timing/state. | Args, time/curve, target (CDDA/ADPCM/both), async completion. |

## MATH 60-71,79,80 ($3C-$47,$4F,$50)

### Cross-cutting
- Mapping: mostly HYPOTHESIS from HuCC equate + Hugo selector, provenance PENDING. $4F and $50 have weaker confidence (UNKNOWN) and naming gaps/conflicts.
- Contract: all callee ABI fields UNKNOWN in `spec/api_contracts.json`; verification NOT_RUN.
- DEV/project-own implementations/docs exist for some slots but are **not** reference BIOS ABI and many are stripped/not wired as release behavior; do not promote to genuine ABI.
- Conflicts: $42/$43 MA_DIV16S/MA_DIV16U HuCC vs Hugo selector name swap; $50 MA_DIV8U vs MA_CBASIS conflict (Zeograd vs Stum naming noted in repo).

| Slot | Name (candidate) | Entry | Contract confidence | Purpose hypothesis | Repo evidence | Contradictions/risks | Major unknowns |
|---:|---|---:|---|---|---|---|---|
| 3C | EX_BINBCD | $E0B4 | UNKNOWN | Binary to BCD | `docs/ex-binbcd-internal.md`: project-own internal routine, not System Card ABI; packed BCD contract for 0-99, C=1 for 100-255; real-core probe exists in history but not BIOS ABI. | Project-own contract may differ from genuine BIOS. | Genuine input width/range/format, outputs, flags, clobbers, RAM/MPR/IRQ. |
| 3D | EX_BCDBIN | $E0B7 | UNKNOWN | BCD to binary | `docs/ex-bcdbin.md`: project-own spec; packed BCD valid 0-99, invalid nibble C=1, X/Y preserved in project spec; real-core conditions tests exist. Not BIOS ABI. | Nibble validation/error behavior unknown on genuine BIOS. | Genuine ABI, invalid BCD handling, flags, clobbers. |
| 3E | EX_RND | $E0BA | UNKNOWN | Random number | api-inventory P2. No dedicated contract doc found in inspected set. | RNG state/location/period unknown. | Inputs/outputs, state RAM/zero-page, determinism/seed, clobbers. |
| 3F | MA_MUL8U | $E0BD | UNKNOWN | 8-bit unsigned multiply | api-inventory P2; dev impl history may exist, but contract fields UNKNOWN. | Result width/register placement unknown. | Inputs/outputs, 16-bit result placement, flags/clobbers. |
| 40 | MA_MUL8S | $E0C0 | UNKNOWN | 8-bit signed multiply | `docs/ma-mul8s.md`: DEV-only contract, NOT reference ABI; DEV uses X:A=signed16, Y=signed8, returns X:A 16-bit, preserves Y/P, clobbers A/X. | DEV contract may not match genuine. | Genuine operand placement/signing/result/flags. |
| 41 | MA_MUL16U | $E0C3 | UNKNOWN | 16-bit unsigned multiply | api-inventory P2. | 32-bit result placement unknown. | Inputs, 32-bit result layout, clobbers/flags/RAM. |
| 42 | MA_DIV16S | $E0C6 | UNKNOWN | 16-bit signed divide (candidate) | api-inventory P2. | **HuCC name MA_DIV16S vs Hugo selector MA_DIV16U (slot 66/67 swap)**. | Real operation/sign semantics, inputs/quotient/remainder, div0 behavior. |
| 43 | MA_DIV16U | $E0C9 | UNKNOWN | 16-bit unsigned divide (candidate) | api-inventory P2. | **HuCC/Hugo selector swap with slot 42**. | Real operation, inputs/outputs, div0 behavior, flags. |
| 44 | MA_SQRT | $E0CC | UNKNOWN | Square root | `docs/78-ma-sqrt-reference-prep.md`: reference ABI UNKNOWN; DEV impl returns floor(sqrt(n)) for 16-bit unsigned X:A -> A result,X=0, preserves Y/P in DEV-only routine. Python mirror full-range checked, real ROM sample only. | DEV integer sqrt may differ from genuine format/rounding. | Genuine input format (int/fixed), rounding, range/domain errors, outputs/clobbers. |
| 45 | MA_SIN | $E0CF | UNKNOWN | Sine | api-inventory P2; DEV-only sin/cos/atni family exists in docs/history. | Fixed-point format/angle units unknown. | Input angle format, output format, range, clobbers/flags. |
| 46 | MA_COS | $E0D2 | UNKNOWN | Cosine | api-inventory P2; DEV-only family history. | Same fixed-point/format uncertainty. | Input/output format, clobbers/flags. |
| 47 | MA_ATNI | $E0D5 | UNKNOWN | Arctangent (candidate) | `docs/81-ma-atni-contract.md`: DEV-only project routine, NOT reference ABI; Q15 input, 8-bit angle output in DEV; R3 stripped from ordinary DEV ROM wiring; genuine ABI UNKNOWN. | DEV routine removed from ordinary wiring; accuracy tradeoffs documented as DEV-only. | Genuine ABI, atan/atan2 form, units, quadrant/range, outputs. |
| 4F | MA_MUL16S | $E0ED | UNKNOWN (confidence UNKNOWN in contract) | 16-bit signed multiply | `docs/ma-mul16s.md`: DEV-only; no HuCC equate observation, only Hugo selector; DEV contract X:A * $20F8:$20F9 -> 32-bit at $20FC-$20FF, preserves Y/P, clobbers A/X. | Name/mapping weaker evidence; DEV-only contract. | Genuine operands/result placement, sign/overflow behavior, flags. |
| 50 | MA_DIV8U / MA_CBASIS | $E0F0 | UNKNOWN (confidence UNKNOWN in contract) | 8-bit divide or base conversion (unresolved) | api-inventory: Zeograd MA_CBASIS vs Stum MA_DIV8U conflict; Hugo selector MA_CBASIS only; no HuCC equate obs. | **Major name/function conflict; implementation must block until resolved.** | Actual function, args/outputs, error/domain behavior, generation differences. |

## Evidence gaps / next research actions
- Fill CD 0-15 and MATH 60-71,79,80 with public-source fetches (Zeograd/Stum/HuCC/Hugo/pcedev) where provenance allows; record exact URLs/locators and confidence.
- Resolve name conflicts before test design: $0A/$0C/$0D, $42/$43, $4A/$4B/$4C/$4D/$4E, $50.
- Separate BIOS ABI evidence from DEV-only/project-own routines (BINBCD/BCDBIN/SQRT/SIN/COS/ATNI/MUL/DIV dev contracts).
- Convert HYPOTHESIS to testable contract candidates only with explicit evidence tags; keep genuine ABI as UNKNOWN until measured on approved pure BIOS path.
