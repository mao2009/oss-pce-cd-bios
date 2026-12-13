# $4A (KEY_BIOS / EX_MEMOPEN): genuine System Card differential contract observation

Status: observation record only. This document does not implement, verify, or
promote any API. It is not a compatibility claim and does not change any gate.

- Date (UTC): 2026-12-11
- Base: `origin/main` `fd1b0bca24469f9c18ddb26ce910563308997ec6`
- Pinned core: Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
  (`tools/dependencies.json` pin; debugger build linked locally)
- Inputs: a genuine System Card image and three local commercial disc classes
  ("media A/B/C" by the harness's sorted CUE index), supplied privately and
  used **read-only**. No title, path, hash, sector content, audio, save, or BIOS
  byte appears here.
- Relation to prior work: extends
  `docs/research/4A-genuine-natural-path-observation.md` (same natural path,
  new differential conditions and new side-effect fields). It does not
  re-litigate the earlier entry/continuation values.
- Safety invariants unchanged: reference BIOS JSR 0/81, genuine ABI VERIFIED
  0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false.

Evidence classes below: **OBSERVED** (measured in this run), **INFERRED** (a
reading of observed data that is not itself measured), **UNKNOWN** (not
observable with this method), **STATIC** (existing documented reasoning).

Correlation vocabulary used throughout: the observer establishes a
**correlated continuation candidate** -- a stacked return address, SP and PC
that are structurally consistent with a JSR/RTS pair. It does **not** establish
that an RTS instruction executed (§3.1). "Return" below always means that
candidate, never a proven instruction.

## 1. Method and probe extension

The genuine System Card image is loaded through the pinned core's
`LoadBiosFromBuffer(..., syscard=true)`; one local disc is mounted read-only;
the HuC6280 is single-stepped. TABLE entries are aligned `$E000-$E0F2` in
3-byte entries; slot `$4A` is entry `$E0DE`. No BIOS patch, no injected JSR, no
guest register/RAM write. RUN is pulsed through the core Input API because the
genuine System Card waits for it.

The existing observer (`tests/integration/geargrafx_api_entry_probe.cpp`) was
extended in a backward-compatible, opt-in way (default off preserves the
historical output byte-for-byte):

- `OSS_PCE_PROBE_MEM_DELTA=1` (requires a watch slot): at every entry that
  passes the structural JSR-shape validation it snapshots the physical WRAM (8 KiB), backup RAM (2 KiB), CD-ROM RAM
  (64 KiB) and VDC VRAM (64 KiB, 32K 16-bit words) through pinned-core state
  pointers, and at the correlated continuation candidate emits a `MEMDELTA`
  record with, per region, the exact changed-byte count and coalesced half-open
  changed-offset ranges (bounded to 64 ranges; values are never emitted). A
  region is reported as `changed=0` only when both captures are available and
  match the expected region size; an unavailable or resized capture is marked
  `"valid":false` with a reason and carries no changed count (it is never
  zero-filled into a no-change result). It also records the candidate
  `IDR`/`IRR`, timer state and SCSI/CD-ROM register state, and adds the same
  I/O fields to the entry `APICALL` record.
- The pure diff is `tests/integration/mem_delta.h`, covered by new cases in
  `tests/integration/api_watch_selftest.cpp` (host gate, g++ only).
- `tests/integration/geargrafx_api_entry.py` now parses the additive `MEMDELTA`
  tag (absent tag stays an empty list).

No MMIO read, no side-effectful status path: all snapshots are array/state
pointers. Memory **values** are never printed, so the commercial output stays
structural (offsets, counts, registers).

Commands (private media root shown as `<media-root>`; output paths local-only):

```
make dev-rom
# probe built by geargrafx_api.compile_probe(..., 'geargrafx_api_entry_probe.cpp', ...)
OSS_PCE_PROBE_RUN_PULSE=periodic OSS_PCE_PROBE_WATCH_SLOT=74 \
OSS_PCE_PROBE_MEM_DELTA=1 \
python3 <local-driver> <worktree> <cue-index> 80000000 64 <local-output>.json
```

`<local-driver>` calls `resolve_commercial_cue`, `snapshot_media`, `run_probe`
(commercial mode, `max_apicalls=64`, `vdc_snapshot=True`) and
`verify_media_unchanged` unchanged. Budget: 80,000,000 single-steps per
cold/warm cycle. A separate capacity condition used `max_apicalls=2` at
25,000,000 steps on media A.

## 2. Differential conditions actually run

| # | Condition | Distinct from | Result |
|---|---|---|---|
| D1 | Media A, cold vs warm, 80M/cycle | repeat of the same condition | same 4 call sites, same entry/continuation-candidate state, same counts |
| D2 | Media B, cold vs warm, 80M/cycle | different media class | 1 call site, same candidate state |
| D3 | Media C, cold vs warm, 80M/cycle | different media class | zero `$4A` entries; `detector_valid_over_full_range=true`, `table_complete=true` (budget-scoped zero) |
| D4 | Four distinct call sites in media A (`$301D`, `$4012`, `$5439`, `$56DD`) | same condition repeated | four different entry A/X/P/MPR/timer contexts, identical candidate state |
| D5 | Two different initial MPR maps (MPR2-6 `80`-`84` vs MPR2/6 `82`, MPR3-5 `6D`-`6F`) | same condition repeated | identical candidate state |
| D6 | APICALL capacity 64 vs 2 | record bound | capacity 2: 2 recorded, 2 dropped, `apicall_truncated=true`, slot-`$4A` aggregate still 4; bounded detail loss, no aggregate loss |
| D7 | Memory/IRQ/I-O side-effect snapshots | earlier observation had none | no changes reported for valid region pairs in all 10 calls |

Total `$4A` calls observed in the final 80M runs: **10** (media A 8, media B 2,
media C 0), all cold/warm pairs. All 10 produced a `RETURN` continuation
candidate with `ret_delta=1` (PC at caller+3 one step later), `watch_matched=10`,
`watch_unmatched=0`, `watch_anomaly=0`, `watch_resync=0`, `watch_dropped=0`.
`ret_delta=1` is a correlation property (PC minus the stacked word), not proof
that an RTS executed.

The `MEMDELTA` region records were re-confirmed with the validity-marking
observer on the same two media classes at the same budget: every region pair in
all 10 calls is `valid` with the expected sizes (8192 / 2048 / 65536 / 65536
bytes) and 0 changed bytes. A `changed=0` row therefore describes two real
captures of the same region, not a missing snapshot zero-filled into a match.

## 3. Contract table

Fields are per call; "all 10" means every observed call in D1/D2 unless noted.

| Field | Status | Observation |
|---|---|---|
| Entry | OBSERVED | TABLE slot `$4A`, entry PC `$E0DE`, entry observed from a WRAM caller with a 2-byte stack delta structurally consistent with a JSR; MPR1=`$F8`, MPR0=`$FF`, MPR7=`$00` at entry |
| Entry A/X/Y/P | OBSERVED, not a convention | A in {`$BD`,`$00`,`$FF`}, X in {`$FF`,`$15`,`$0F`,`$03`}, Y in {`$FF`,`$00`}, P in {`$81`,`$03`}; no fixed input value across the 10 calls |
| Continuation candidate | OBSERVED (structural correlation) | a candidate was recorded in all 10 calls: stacked word = caller+2, entry SP delta 2, SP restored to the caller's pre-call value, PC = caller+3 after the step (`ret_delta=1`); no anomaly/resync/unmatched. This does not prove an RTS executed (§3.1) |
| Instruction identity (JSR/RTS executed) | UNKNOWN | no opcode is read or decoded; the observer never inspects the executed instruction |
| Candidate A/X | OBSERVED | `$68`/`$83` in all 10 calls, although entry A/X differed (D4) |
| Candidate P | OBSERVED | `$00` in all 10 calls: C,Z,N,V,D,I all clear at the candidate; entry P had C set in every call |
| Candidate Y | OBSERVED equal to entry; INFERRED preserved | Y=`$FF` (media A) / `$00` (media B) at entry and at the candidate; no call with a mid-body Y change was observed, so preservation is not proven |
| MPR at boundary | OBSERVED preserved | candidate MPR equals entry MPR in all 10 calls (two different maps, D5); transient remapping inside the body is UNKNOWN |
| Stack | OBSERVED at boundaries | JSR push shape at entry (SP delta 2, MPR1=`$F8`, stacked word = caller+2) and SP restored to the caller's pre-call value at the candidate. The pop instruction itself is not proven; stack bytes are never emitted |
| Duration | OBSERVED | exactly 17 single-steps from entry to the correlated continuation candidate in all 10 calls (cold/warm, all call sites, both media). Instruction count up to a candidate, not a semantic claim and not proof of an executed RTS |
| WRAM effects | OBSERVED none in this scope | 8192-byte array unchanged (0 changed bytes) across all 10 calls |
| Backup-RAM effects | OBSERVED none in this scope | 2048-byte array unchanged across all 10 calls |
| CD-ROM RAM effects | OBSERVED none in this scope | 65536-byte array unchanged across all 10 calls |
| VDC VRAM effects | OBSERVED none in this scope | 65536-byte array (32K words) unchanged across all 10 calls |
| IRQ state | OBSERVED at boundaries | IDR=0, IRR=0 at entry and at the candidate in all 10 calls; no IRQ active during the boundary sample |
| Timer | OBSERVED at boundaries | entry timer disabled on the first two media-A calls and on media B, enabled with a running counter on the later media-A calls; counter/reload unchanged at the candidate (no tick within 17 steps); speed=1 |
| SCSI/CD-ROM I-O | OBSERVED at boundaries | phase, signals, load sector/count, active/enabled CD IRQs, BRAM enable, CD reset, fader all unchanged across every call |
| Reads | UNKNOWN | snapshots detect writes only; what the routine reads cannot be observed this way |
| Semantics of `$68`/`$83` | UNKNOWN | no source or differential evidence identifies them; they are not treated as fixed contract values |
| Success/failure/error conditions | UNKNOWN | every observed call produced the same candidate values; inputs cannot be varied without a direct JSR (DENY) |
| MPR/IRQ behavior inside the body | UNKNOWN | only boundary states are sampled |
| Timing | UNKNOWN | instruction count is observed; cycle-accurate timing is not |

### 3.1 What the return evidence is, and what it is not

Two different claims must not be conflated:

- **(a) Instruction-identity proof** -- the executed instruction at the
  continuation point was actually `RTS`, and the entry was actually a `JSR`.
  This observer does **not** establish (a): it reads no opcode, decodes no
  instruction, and never inspects the executed bytes. The reason is a
  documented constraint: reading instructions through `Memory::Read` is not
  side-effect free, so the probe deliberately avoids it.
- **(b) Structural stack/PC correlation** -- the evidence this observer does
  provide: at entry, a 2-byte stack delta, MPR1=`$F8` and a stacked word equal
  to caller+2 (the JSR push shape); after the step, SP restored to the
  caller's pre-call value and PC inside `[R, R+3]` with `ret_delta = PC - R = 1`. This is
  *consistent with* a JSR/RTS pair and rules out a mismatched or stale address
  within the bounded window, but a different control transfer that happened to
  adjust SP and land at R+1 would correlate identically.

So the 10-call result supports (b) only: "17 single-steps up to the correlated
continuation candidate", never "an RTS executed after 17 instructions".

## 4. Unknowns and limits

- No read observation, no in-body write observation (only net array deltas at
  the continuation boundary), no cycle timing.
- No instruction-identity proof: the return is a structural correlation (§3.1),
  and the memory/IRQ/I-O fields are boundary states at that candidate.
- A net-zero write sequence (write then restore) would be invisible to the
  snapshot diff. "No changed bytes" is therefore a statement about net
  persistent state, not about every bus access.
- I/O ports outside the captured state structs (e.g., a VDC register write
  that is later restored, PSG writes) are not observed.
- The constant candidate A/X cannot be separated from path-dependence without
  varying inputs at the same call site, which this method forbids.
- Media C's zero is budget-scoped only, not a claim that media C never calls
  `$4A`.
- Geargrafx observations are not proof of physical hardware behavior.
- Runs stopped on the instruction budget (`reason=budget`,
  `halt_confirmed=false`), not at `$4A`; no halt claim is made.

## 5. Effect on gates

None. This is an observation record: reference JSR 0/81, genuine ABI VERIFIED
0/81, DEV_CALLABLE false, `release_eligible=false`, G5_OBSERVED=false. The
existing `$4A` implementation (`src/ex_memopen.s`, DEV_EXPERIMENTAL) is
unchanged and remains not genuine.
