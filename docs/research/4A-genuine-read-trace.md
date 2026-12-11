# $4A (KEY_BIOS / EX_MEMOPEN): genuine System Card read-trace observation

Status: observation record only. This document does not implement, verify, or
promote any API. It is not a compatibility claim and does not change any gate.

- Date (UTC): 2026-12-11
- Base: `origin/main` `218320f4b7c09442996b567a60df027de01c9736`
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
observable with this method), **STATIC** (existing documented reasoning).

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
not traced.

Driver: `tests/integration/geargrafx_4a_read_trace.py` reuses
`resolve_commercial_cue`, `snapshot_media`, `run_probe` and
`verify_media_unchanged` from `geargrafx_api_entry.py` unchanged.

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

| # | Condition | Steps/cycle | $4A calls (cold+warm) | Distinct from |
|---|---|---|---|---|
| R1 | Media A, all traced regions | 80,000,000 | 8 | baseline |
| R2 | Media A, all traced regions | 8,000,000 | 4 | shorter budget (subset of R1's call sites) |
| R3 | Media A, stack page only | 8,000,000 | 4 | traced range narrowed to `$0100-$01FF` |
| R4 | Media B, all traced regions | 80,000,000 | 2 | different media class |

All runs: cold + warm in one probe process, `max_apicalls=64`,
`watch_matched` equals the call count, `watch_unmatched=0`,
`watch_resync=0`, `watch_dropped=0`, `detector_valid_over_full_range=true`,
`table_complete=true`. Every call produced a correlated continuation
candidate with `ret_delta=1`.

## 3. Observed read trace

**OBSERVED** in all 18 calls (R1-R4, cold and warm, both MPR maps, both media):

| Field | Observation |
|---|---|
| Work-RAM reads outside the stack page | none |
| CD-ROM RAM reads | none |
| Backup-RAM reads | none |
| Traced reads per call | exactly 1 |
| Instruction attributed to that read | `$FEBE`, identical in every call |
| Region of that read | the work-RAM stack page (R3: it still hits with the range narrowed to `$0100-$01FF`) |
| MPR at the hit | entry map of the call (`FF F8 80 81 82 83 84 00` early; `FF F8 82 6D 6E 6F 82 00` later), i.e. MPR1=`$F8` |

Return values in these calls remain A=`$68`, X=`$83`, P=`$00` (Y=`$FF` media A,
`$00` media B), matching the prior differential record. The two different MPR
maps (R1) and the two media (R4) produce the same single traced read.

## 4. Interpretation

- **OBSERVED**: during the entire `$4A` call the routine reads no work RAM
  outside its own stack page, no CD-ROM RAM and no backup RAM. If it consulted
  a work-RAM variable, a zero-page cell, a CD-RAM descriptor or backup-RAM
  state, that read would have produced an additional hit at a different
  instruction address. It did not, in 18 calls spanning two media, two MPR
  maps, four call sites, cold and warm.
- **INFERRED**: the single read at `$FEBE` is the return instruction popping
  the stacked return address. It is the last instruction before the
  correlated continuation candidate, SP is restored there, and the read is in
  the stack page. This is an inference, not an instruction-identity proof: no
  opcode is read or decoded.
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
| Work-RAM state read by `$4A` | OBSERVED none outside the stack page | R1-R4, 18 calls, two MPR maps |
| CD-ROM RAM read by `$4A` | OBSERVED none | R1, R2, R4 |
| Backup-RAM read by `$4A` | OBSERVED none | R1, R2, R4 |
| Stack page read | OBSERVED | exactly one per call, at `$FEBE` |
| Identity of the `$FEBE` instruction | INFERRED (return/stack pop) | stack-page range, last instruction before the candidate, SP restored |
| BIOS-ROM data reads | UNKNOWN | not separable from instruction fetch |
| I/O port reads | UNKNOWN | not traced |
| Data address of reads | UNKNOWN | core reports the opcode address |
| Return A/X | OBSERVED constant; dependency UNKNOWN | A=`$68`, X=`$83` in all calls |
| Success/failure conditions | UNKNOWN | every observed call returned |

## 6. Unknowns and limits

- Reads only: no writes are re-examined here (prior work observed no net
  array changes); a read-then-restore write is still invisible.
- One read address per instruction: a multi-read instruction shows only its
  last hit.
- The instruction attribution is the core's `m_prev_opcode_address`; it is a
  structural address, not a decoded instruction.
- A read of an untraced region (ROM, I/O) is invisible; "none observed" is
  scoped to work RAM (outside the stack page), CD-ROM RAM and backup RAM.
- Geargrafx observations are not proof of physical hardware behavior.
- Runs stop on the instruction budget (`reason=budget`,
  `halt_confirmed=false`), not at `$4A`.

## 7. Effect on gates

None. This is an observation record: reference JSR 0/81, genuine ABI VERIFIED
0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false. The
existing `$4A` implementation (`src/ex_memopen.s`, DEV_EXPERIMENTAL) is
unchanged and remains not genuine.
