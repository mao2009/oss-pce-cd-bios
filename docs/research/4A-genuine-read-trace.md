# $4A (KEY_BIOS / EX_MEMOPEN): genuine System Card read-trace observation

Status: observation record only. This document does not implement, verify, or
promote any API. It is not a compatibility claim and does not change any gate.

- Date (UTC): 2026-12-11
- Base: `origin/main` `218320f4b7c09442996b567a60df027de01c9736`
  (branch fork point; the managed worktree's main tip `fbc089d7` is not an
  ancestor of this branch)
- Pinned core: Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
  (`tools/dependencies.json` pin; debugger build linked locally)
- Inputs: a genuine System Card image and local commercial disc classes
  ("media A/B" by the harness's sorted CUE index), supplied privately and used
  **read-only**. No title, path, hash, sector content, audio, save, or BIOS byte
  appears here.
- Relation to prior work: extends
  `docs/research/4A-genuine-natural-path-observation.md` and the differential
  work in open PR #1188 (branch `research/4a-genuine-differential-contract`).
  No file changed by #1188 is modified here; the new probe and driver are
  separate files. #1188 is still unmerged.
- Safety invariants unchanged: reference BIOS JSR 0/81, genuine ABI VERIFIED
  0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false.

Evidence classes below: **OBSERVED** (measured in this run), **INFERRED** (a
reading of observed data that is not itself measured), **UNKNOWN** (not
observable with this method), **STATIC** (existing documented reasoning),
**NOT_REVALIDATED** (recorded evidence that cannot be re-checked under the
current checker).

Historical-evidence rule: the 18 calls in this document were acquired at the
revision named in section 2 with the probe/driver schema of that revision.
Their `read_valid`/`read_trace_valid` values are **that revision's own fields**,
not acceptance by the current checker. Acceptance under the current checker is
NOT_REVALIDATED unless the original raw output is available and passes it; the
raw output is not stored in this repository and no local media is available, so
no historical row is presented as currently accepted.

Correlation vocabulary is reused from the differential record: the observer
establishes a **correlated continuation candidate** (stacked return address, SP
and PC structurally consistent with a JSR/RTS pair); it does not prove that an
RTS instruction executed.

## 1. Method and what the read trace is

The genuine System Card image is loaded through the pinned core's
`LoadBiosFromBuffer(..., syscard=true)`; one local disc is mounted read-only;
the HuC6280 is single-stepped. TABLE entries are aligned `$E000-$E0F2`; slot
`$4A` is entry `$E0DE`. No BIOS patch, no injected JSR, no guest register/RAM
write, no RAM dump. RUN is pulsed through the core Input API.

`tests/integration/geargrafx_4a_read_trace_probe.cpp` is a derivative of the
merged API-entry observer. Between a validated JSR entry into slot `$4A` and the
end of its correlated continuation candidate it installs pinned-core READ
breakpoints on work RAM (8 KiB array), CD-ROM RAM (64 KiB) and backup RAM
(2 KiB), and records one hit per executed instruction. The breakpoints are
observation hooks in the emulator's memory-read path; they change no guest
register, RAM byte or instruction. A region selector
(`OSS_PCE_PROBE_READ_REGION=all|wram|cdram|bram|stack`) narrows the traced range
without changing anything else; `stack` is the work-RAM stack page only
(physical offsets `$0100-$01FF`).

**Important limitation of the pinned core's breakpoint interface (OBSERVED in
the API):** a read hit reports the address of the *instruction* that performed
the read (its stored opcode address), not the data address. So a record says
"this instruction read a byte from a traced region", not "it read offset N".
The data address is UNKNOWN with this method. Only the last read of an
instruction is visible (the core keeps one hit address per instruction), and
reads from the BIOS ROM cannot be separated from instruction fetch, so ROM is
not traced. The core also exposes neither the matched breakpoint type nor the
matched range, so a hit identifies no particular region when several are armed
at once.

**A hit count is not a read count.** One recorded hit means "this instruction
executed at least one read from an armed region", not "this instruction read
exactly once". An instruction that reads twice is recorded once (the last hit),
and an instruction that reads two different regions is recorded in at most one
of them. The number of actual read operations, and which regions a hit
instruction touched besides the reported one, are UNKNOWN.

### Validity conditions of the read trace

A read trace is evidence only when its observation machinery is proven to work.
The probe therefore (all OBSERVED in the probe's own output):

- checks every `AddBreakpoint` and `RemoveBreakpointRange` return; a refused
  arming or failed disarm makes the trace INVALID (it never reports "no reads"
  from a hook that failed to arm);
- emits the armed range set (for example `wram:0000-1fff`) and a
  `read_valid`/`read_trace_valid` flag for the READ trace. This flag is
  independent of `detector_valid_over_full_range`, which states the APICALL
  single-step validity;
- runs a natural-path positive control: the requested hooks are armed for a
  bounded window at cycle start (ceiling 8,000,000 steps, closed at the first
  hit), and the trace is invalid unless at least one read hit occurs. The boot
  and return stack accesses exercise the work-RAM read hook; CD-ROM RAM and
  backup RAM hooks are only proven armed unless a natural read of those regions
  occurs; a RETURN is never valid when this control failed, even if that call
  itself recorded a hit;
- bounds per-call entries (capacity 4096) and marks the trace invalid on any
  overflow, counting every dropped hit;
- marks the trace invalid if a hit cannot be attributed to the executed
  instruction, or if a trace window never closes. An unclosed window is emitted
  as `ret_kind="unterminated"` with its hits instead of being dropped, and is
  never valid evidence;
- marks an `anomaly` return (delta other than 1) invalid, never as a correlated
  return;
- gives every validated call frame its own window, so an inner RETURN cannot
  carry an outer frame's hits. Any nesting (a window opened while another is
  live) marks the trace invalid: instruction ownership in shared BIOS code is
  not provable at this interface;
- arms at the validated JSR entry (before the first `$4A` instruction) and
  removes the hooks before the final RETURN is emitted. The armed range set is
  saved BEFORE the removal, so the RETURN states what was armed during the
  call, and that RETURN's `read_valid` includes the breakpoint-removal result.
  A failed removal is invalid, never "no reads".

Driver: `tests/integration/geargrafx_4a_read_trace.py` reuses
`resolve_commercial_cue`, `snapshot_media`, `run_probe` and
`verify_media_unchanged` from `geargrafx_api_entry.py`, prints a per-call summary
that joins each RETURN to its APICALL by `seq` (caller PC, entry MPR, return PC,
hit-instruction count, validity), and exits non-zero unless: the watch slot is
`74` (the `$4A` entry; any other slot is rejected before the probe runs), both
cold and warm cycles are present, every cycle is `read_trace_valid` with the
positive control fired and zero `watch_dropped`/`watch_unmatched`/
`watch_anomaly`/`watch_resync` records, at least one `$4A` call and RETURN were
observed, APICALL and RETURN seqs correspond one-to-one per cycle, and every
RETURN is `read_valid` and `correlated`. Media identity is re-verified in a
`finally` block, so a compile failure, timeout or abnormal probe exit still
checks the media and never turns the original failure into success.

The verdict is also fail-closed over the record shape itself, so no record is
silently ignored: every RUN/APICALL/RETURN must carry a known cycle
(`cold`/`warm`), every APICALL/RETURN must belong to a RUN, RUN cycles must be
unique and both present, `seq` must be a present non-negative integer with
one-to-one `(cycle, seq)` correspondence, the watch/drop counters must be
present and exactly integer `0`, and the read totals and armed range set must
agree with the records and the `read_region` configuration (`read_recorded` =
`len(reads)`, `read_hit_instructions` = recorded + dropped, RUN sums equal the
RETURN sums, `read_calls` = RETURN count, `read_armed` = the selected ranges).
A malformed record is a failure, not an exception and not a pass. This verdict
logic is exercised only by synthetic host-model records in
`tests/host/test_4a_read_trace_validation.py`; it is not itself a genuine
measurement.

Commands (private media root shown as `<media-root>`; output paths local-only):

```
make dev-rom
OSS_PCE_ALLOW_ROM_DIR=1 OSS_PCE_PROBE_RUN_PULSE=periodic \
OSS_PCE_PROBE_WATCH_SLOT=74 [OSS_PCE_PROBE_READ_REGION=stack] \
python3 tests/integration/geargrafx_4a_read_trace.py \
  --rom-dir <media-root> --commercial-index <0|1> \
  --system-card <media-root>/<system-card-image> --labels <local-labels> \
  --output <private-output>.json --budget <steps> --max-apicalls 64
```

## 2. Conditions actually run

All runs: cold + warm in one probe process, `max_apicalls=64`, watch slot `74`,
`OSS_PCE_PROBE_RUN_PULSE=periodic`.

| # | Media class | Traced regions | Steps/cycle | $4A calls (cold+warm) | Distinct caller PCs | `read_trace_valid` (at acquisition) |
|---|---|---|---|---|---|---|
| R1 | A | all | 80,000,000 | 8 | `$301D $4012 $5439 $56DD` | true (both cycles) |
| R2 | A | all | 8,000,000 | 4 | `$301D $4012` | true (both cycles) |
| R3 | A | stack page only | 8,000,000 | 4 | `$301D $4012` | true (both cycles) |
| R4 | B | all | 80,000,000 | 2 | `$4879` | true (both cycles) |

**Acquisition revision and schema.** The 18 calls were recorded at revision
`96fc80aa` (the commit that added this table), on the probe/driver schema of
that revision. The current revision is `29cba1dc` plus the checker fix on this
branch, and the checker has since become stricter (per-frame read windows,
exact armed-range equality, required `apicall_recorded`, full record-shape
validation). **No historical row is re-measured or re-accepted:** the raw probe
output was not retained in the repository and no local media is available, so
acceptance under the current checker is **NOT_REVALIDATED** for every row.
Fields the acquisition schema did not emit (for example `read_nested` and the
final per-RETURN accounting) are **UNKNOWN** for these runs, never assumed
valid. The values in the table are the acquisition-time records.

**Configuration distinction.** R1, R2 and R4 arm all traced regions at once
(work RAM 8 KiB, CD-ROM RAM 64 KiB, backup RAM 2 KiB). The pinned core reports
neither the matched breakpoint type nor the data address, so a hit in those
runs proves only that *some* armed region was read; which region it was stays
UNKNOWN. R3 arms only the work-RAM stack page (physical `$0100-$01FF`), so a hit
there is attributable to the stack page and to nothing else. The observations
below are therefore not interchangeable between the two configurations.

Per cycle in every run, **as reported at acquisition** (`96fc80aa`;
not re-accepted): `watch_matched` equals the call count,
`watch_unmatched=0`, `watch_resync=0`, `watch_dropped=0`,
`detector_valid_over_full_range=true`, `table_complete=true`,
`read_trace_valid=true`, `read_positive_control=true`,
`read_arm_failed=false`, `read_disarm_failed=false`, `read_overflow=false`,
`read_attr_failed=false`, `read_calls_unterminated=0`, and every RETURN record
has `read_valid=true` and `ret_kind=correlated` with `ret_delta=1`.

The 18 calls below are historical evidence acquired at `96fc80aa`. The
earlier unvalidated run is superseded and is **not** used as evidence.

**Attribution, not re-acceptance:** the 18 calls are preserved as recorded.
Re-reading them against the current rules is an interpretation, not a run and
not an acceptance. What the current conditions cannot prove is marked
NOT_REVALIDATED or UNKNOWN below; no missing field is invented and no new
commercial run is required for this historical-only scope.

**Environment constraint:** re-observation was not possible here because no
local media (no `./rom/` inputs) is present in this worktree. The 18 calls are
re-read under the stricter conditions, not re-measured. Anything those
conditions cannot prove is recorded as UNKNOWN below; no missing evidence is
inferred or invented.

## 3. Per-run call table

Each row occurred in both the cold and the warm cycle (2 calls), so the 9 rows
are 18 calls. `entry MPR` is the APICALL `mpr` snapshot; `hit instructions` is
the number of instructions with a traced read hit in the RETURN record (not the
number of reads); `read opcode` is the core's reported opcode address of the
reading instruction.

| Run | Caller PC | Entry MPR | Return PC | Hit instructions | Read opcode | `read_valid` (acquisition) | Current-checker acceptance |
|---|---|---|---|---|---|---|---|
| R1 | `$301D` | `FF F8 80 81 82 83 84 00` | `$3020` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R1 | `$4012` | `FF F8 80 81 82 83 84 00` | `$4015` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R1 | `$5439` | `FF F8 82 6D 6E 6F 82 00` | `$543C` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R1 | `$56DD` | `FF F8 82 6D 6E 6F 82 00` | `$56E0` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R2 | `$301D` | `FF F8 80 81 82 83 84 00` | `$3020` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R2 | `$4012` | `FF F8 80 81 82 83 84 00` | `$4015` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R3 | `$301D` | `FF F8 80 81 82 83 84 00` | `$3020` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R3 | `$4012` | `FF F8 80 81 82 83 84 00` | `$4015` | 1 | `$FEBE` | true | NOT_REVALIDATED |
| R4 | `$4879` | `FF F8 80 81 82 83 84 00` | `$487C` | 1 | `$FEBE` | true | NOT_REVALIDATED |

The `read_valid` column is the probe's own field at acquisition; the last
column is the verdict under the current checker, which is NOT_REVALIDATED for
every row because the raw output is not available. The rows record one hit
instruction, not one read.

## 4. Observed read trace and the call-site claim

**OBSERVED** in all 18 calls (R1-R4, cold and warm, both MPR maps, both media,
as recorded at `96fc80aa`): exactly one instruction with a traced read hit per
call, at read opcode `$FEBE`, with the entry MPR map at the hit. This is a
hit-instruction count, not a read count: the number of reads performed by that
instruction, and the other regions it may have read, are UNKNOWN. The matched
region is also UNKNOWN in the all-regions runs (R1/R2/R4), because several
ranges are armed at once. The stack-page conclusion is limited to R3, the only
run where the stack page is the sole armed range: there the hit proves a
stack-page read. It does not extend to R1/R2/R4, and R3 says nothing about the
other regions (they were not armed). Whether these hit records still satisfy
the current checker is NOT_REVALIDATED.

Call-site statement (**corrected**): the union of caller PCs across the four
runs is **five** (`$301D`, `$4012`, `$5439`, `$56DD`, `$4879`), not four; R1
alone has four, R2/R3 have two, R4 has one. The earlier "four call sites" came
from R1 only. These calls are **not independent samples**: the same caller PCs
recur across cold and warm, every call enters the same BIOS entry, and every
call produces the same single read and the same return values. "Spanning"
describes the conditions (media, MPR maps, cycles), not statistical
independence.

- **OBSERVED (scoped)**: no instruction other than the one hit instruction was
  observed reading work RAM, CD-ROM RAM or backup RAM during the `$4A` call.
  This does **not** establish that the hit instruction read nothing else: the
  core reports only its last hit, so an additional read of another region in
  the same instruction is invisible. A stack-page hit therefore does not prove
  "no work-RAM read outside the stack page" for that instruction. The work-RAM
  read hook is positively exercised (the stack hit below); the CD-ROM RAM and
  backup RAM hooks are proven armed but were never positively exercised in this
  boot path, so for those regions even the no-hit statement is UNKNOWN as proof
  of absence, not OBSERVED-none. In the stack-only run (R3) the other regions
  were not armed at all, so they are UNKNOWN, not absent.
- **INFERRED**: the single read at `$FEBE` is the return instruction popping
  the stacked return address. It is the last instruction before the correlated
  continuation candidate, SP is restored there, and the read is in the stack
  page (R3). This is an inference, not an instruction-identity proof: no opcode
  is read or decoded.
- **INFERRED (contract-relevant)**: the constant return A=`$68`, X=`$83` is
  consistent with a value that does not depend on caller-visible work-RAM,
  CD-RAM or backup-RAM state. It does **not** prove independence: reads from
  BIOS ROM data, I/O ports, VDC/PSG registers and any value computed from
  registers/immediates are outside this trace.
- **UNKNOWN**: what memory the routine reads from the BIOS ROM (data tables),
  from I/O ports, or from any other device; the data address of any read; the
  meaning of A=`$68`/X=`$83`; success/failure/error conditions.

## 5. Contract fields

| Field | Status | Evidence |
|---|---|---|
| Traced-region read hook fires | OBSERVED (acquisition schema; current acceptance NOT_REVALIDATED) | positive control reported fired in every cycle; `$FEBE` hit |
| Instructions with a traced read hit | OBSERVED: one per call (acquisition schema) | R1-R4, 18 calls, two MPR maps |
| Matched region of a hit | UNKNOWN in R1/R2/R4 | several ranges armed; core reports no matched type |
| Other-region reads by that same instruction | UNKNOWN | core reports only the last hit per instruction |
| CD-ROM RAM read by `$4A` | UNKNOWN (no hit; hook never positively exercised) | R1, R2, R4 |
| Backup-RAM read by `$4A` | UNKNOWN (no hit; hook never positively exercised) | R1, R2, R4 |
| Stack page read | OBSERVED in R3 only (stack-only configuration); UNKNOWN in R1/R2/R4 | exactly one hit per call, at `$FEBE`, with the stack page armed alone |
| Per-RETURN validity and armed-range equality | NOT_REVALIDATED | acquisition schema predates exact armed-range equality and required `apicall_recorded`; raw output unavailable |
| Identity of the `$FEBE` instruction | INFERRED (return/stack pop) | stack-page range, last instruction before the candidate, SP restored |
| BIOS-ROM data reads | UNKNOWN | not separable from instruction fetch |
| I/O port reads | UNKNOWN | not traced |
| Read operation count | UNKNOWN | core records at most one hit per instruction |
| Data address of reads | UNKNOWN | core reports the opcode address |
| Matched region of a hit | UNKNOWN when several regions are armed | core exposes no matched type; R3 narrows to the stack |
| Return A/X | OBSERVED constant; meaning and dependency UNKNOWN | A=`$68`, X=`$83` in all calls |
| Success/failure conditions | UNKNOWN | every observed call returned; no error path was observed |

## 6. Unknowns and limits

- Reads only: no writes are re-examined here (prior work observed no net
  array changes); a read-then-restore write is still invisible.
- One read address per instruction: a multi-read instruction shows only its
  last hit, so the read count and the set of regions it touched are UNKNOWN.
- The instruction attribution is the core's `m_prev_opcode_address`; it is a
  structural address, not a decoded instruction.
- A read of an untraced region (ROM, I/O) is invisible; "none observed" is
  scoped to instructions that produced no hit in the armed regions, and says
  nothing about additional reads of the hit instruction.
- The positive control proves that the read-hook path fired, not that every
  armed region was exercised. Region-specific CD-ROM RAM and backup RAM runs
  are reported INVALID by the probe because their positive control never fires
  in this boot path; they are not used as evidence. Only the stack-only run
  (R3) attributes a hit to one region; all-regions runs do not.
- No local media is available in this worktree, so no re-observation was
  possible; the existing 18 calls are preserved as recorded at `96fc80aa`, not
  re-measured and not re-accepted (NOT_REVALIDATED under the current checker).
- Geargrafx observations are not proof of physical hardware behavior.
- Runs stop on the instruction budget (`reason=budget`,
  `halt_confirmed=false`), not at `$4A`.

## 7. Effect on gates

None. This is an observation record: reference JSR 0/81, genuine ABI VERIFIED
0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false. The
existing `$4A` implementation (`src/ex_memopen.s`, DEV_EXPERIMENTAL) is
unchanged and remains not genuine.

## 8. Re-observation under the current checker (2026-12-19)

Status: observation record update only. No gate change: reference JSR 0/81,
genuine ABI VERIFIED 0/81, DEV_CALLABLE false, `release_eligible=false`.

- Base: `origin/main` `6a542321e3578d0470bd4d8401697d17eed75890`.
- Inputs: the same Owner-provided genuine System Card image and commercial
  media A (sorted CUE index 0), read-only. No title, path, hash or sector
  content is recorded here.
- Method: `tests/integration/geargrafx_4a_read_trace.py`, pinned Geargrafx,
  periodic RUN pulse, 80,000,000 single-steps per cold/warm cycle,
  `max_apicalls=64`, all read regions.

### 8.1 Driver defect found and fixed

The shared probe wrapper (`geargrafx_api_entry.run_probe`) always returns every
record tag it knows, including empty lists for MEMDELTA/POSCTL/STWRITE/
APIRETURN/READADDR, while the read-trace driver accepted only the read-trace
tags. Every real run therefore ended in `FAIL unknown record tag ...` after a
valid trace. The driver now accepts those tags only as **empty** lists; a
non-empty list is a failure because the driver does not validate their
semantics. Host tests cover both directions. No probe, core or reference-BIOS
change was made.

### 8.2 Result (OBSERVED)

`PASS read trace valid with observed calls in both cycles`: 4 APICALL and 4
RETURN candidates per cycle, cold and warm structurally identical, every
candidate `ret_kind=correlated` (not a confirmed executed return), MPR1=`$F8`
unchanged, and exactly one traced read hit per call at opcode `$FEBE`.

| Call | Entry A/X/Y/P/SP | Return-candidate A/X/Y/P/SP |
| --- | --- | --- |
| 1 | `BD/FF/FF/81/255` | `68/83/FF/00/255` |
| 2 | `00/FF/FF/03/255` | `68/83/FF/00/255` |
| 3 | `00/15/FF/03/247` | `68/83/FF/00/247` |
| 4 | `FF/0F/FF/81/247` | `68/83/FF/00/247` |

Within this one run the return candidate is constant across four distinct
entry classes. That does not establish independence: the prior record
(`§3`) observed `Y=0` on a different call set, so dependence on entry state,
call site or budget is UNKNOWN. The meaning of `A=$68`/`X=$83` remains UNKNOWN.

### 8.3 Classification

- OBSERVED: four distinct entry classes; constant return candidate in this
  run; one read hit per call; cold/warm structural equality.
- NOT ESTABLISHED: executed return (correlation only), input/output
  contract, success/failure conditions, any promotion of the values to ABI.
- The `$FEBE` hit identity and data address remain as limited in §5/§6.
