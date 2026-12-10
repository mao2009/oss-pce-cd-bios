# Genuine-BIOS natural TABLE-entry scope (R56 Lane D, 2026-12-09)

> **Status**: bounded diagnostic observation. Not an ABI verification, not a
> compatibility claim, not release evidence. The project is **not yet a
> compatible System Card BIOS**. Geargrafx observations are emulator evidence,
> not proof of physical hardware behavior.

## 1. Question and target slots

Issue #1068 asks for external observations of `EX_VSYNC $29`, `CD_EXEC $05`,
`EX_DSPON $32` and `EX_BGON $2E` where natural execution permits them. This
record asks one narrower question first:

> In a genuine System Card boot with a synthetic non-bootable data disc, does
> control ever enter the aligned public TABLE window (`$E000-$E0F2`, slot
> `k = (pc - $E000) / 3`) from outside that window?

If no TABLE entry is reached, none of the four target slots can be attributed to
a natural call, and no MATCH/MISMATCH comparison is possible.

## 2. Safety and evidence boundary

- Genuine `syscard3.pce` used read-only as local runtime input under the
  owner permission recorded in #1068. No BIOS bytes, hash, fingerprint, label or
  private path appear here or in any committed artifact.
- Synthetic disc only: the project's own deterministic 32-sector MODE1/2352
  CUE/BIN generator. No commercial media was opened.
- Pinned Geargrafx `b49ae82a012eade566d72e9d61c9d95a5caa4da3`.
- No reference-JSR gate bypass: no authored guest/host call into any specific
  BIOS slot, no PC/register injection, no ROM patching, no `require_allowed`
  change. The run only single-steps genuine BIOS execution.
- No BIOS disassembly or instruction extraction. Slot numbers come from the
  public `$E000 + 3*slot` ABI convention, not from ROM contents.
- Probe output containing BIOS-space PCs remains local-only. Only counts,
  booleans, slot indices and budget values are recorded below.

## 3. Method

Instrument: `tests/integration/geargrafx_api_entry_probe.cpp` (Issue #635
API-entry observer), single-stepping the pinned core, reading state through
pinned-core state pointers, writing no guest state.

Two caller scopes were run in separate invocations:

| Scope | Watched caller | Meaning |
|---|---|---|
| `wram_payload` (default, historical) | logical `$3000-$DFFF` | code executed from WRAM (the genuine IPL loader runs there) calls into BIOS |
| `bios_internal` (new optional 9th argument `internal`) | BIOS region `$E000+` **excluding** the TABLE window itself, EXCLUSIVE (no WRAM payload caller) | genuine BIOS code calls into the TABLE |

Both scopes share the same receiver predicate: a landed transition whose
destination is `$E000+`. TABLE membership is `$E000-$E0F2` and 3-byte aligned;
counts are aggregated in fixed memory independently of the 64-record detail cap,
so the per-slot histogram is full-range for the executed steps. The CAP line
reports the active scope as `caller_scope` (`wram_payload` or
`bios_internal_excl_table`).

Cold is the first cycle from reset. "Warm" is the probe's existing second cycle
after `ResetMedia(true)`: a **CD-media reset**, not a CPU reset, so it is a warm
media cycle only. Each invocation stepped **10,000,000 instructions per cycle**
with `max_apicalls=64`; the run stopped by budget (`reason=budget`), not by a
halt. `detector_valid_over_full_range=true` and `table_complete=true` in every
cycle: single-step execution was confirmed and the aggregation drained exactly
once.

## 4. Results

| Scope | Cycle | Budget (steps) | TABLE entries (sum of 81-slot histogram) | Non-TABLE transitions | Detector valid | Table complete |
|---|---|---:|---:|---:|---|---|
| `wram_payload` | cold | 10,000,000 | **0** | 359 | true | true |
| `wram_payload` | warm | 10,000,000 | **0** | 359 | true | true |
| `bios_internal` (pre-fix union, see below) | cold | 10,000,000 | **0** | 103,493 | true | true |
| `bios_internal` (pre-fix union, see below) | warm | 10,000,000 | **0** | 103,494 | true | true |

Every one of the 81 slot counters is zero in all four cycles. Cold and warm are
identical in TABLE-entry count.

**Scope correction.** The two `bios_internal` rows were recorded at commit
`d3b3c779` with the then-implemented caller predicate `payload_caller ||
bios_caller` (a union), while the scope was already described as BIOS-internal
only. That union is a defect and has been fixed to the exclusive scope above.
The exclusive scope is a strict subset of the union, so its TABLE-entry count
is zero a fortiori (0 in the union implies 0 in any subset). The non-TABLE
counts (103,493 / 103,494) are union-scope numbers: they include WRAM payload
transitions (359 per cycle in the default scope) and MUST NOT be quoted as
exclusive-scope counts. No new real-core run was made for this correction; the
zero-entry result stands, the non-TABLE figures are attributed, not reused.

### 4.1 Instrument checks

- **TABLE entry vs return attribution**: the receiver predicate keys on the
destination only, so any arrival in the TABLE window (call, jump, return or
IRQ/RTI) counts as a TABLE arrival. In this run all TABLE counts are 0, so no
return was attributed. Residual risk for future runs: a return from BIOS code
into the TABLE window would be counted as an entry; the per-record
`stack_check` would show MISMATCH. Documented in the probe source.
- **Double counting**: B1 attribution is exactly once (loop-top arrival plus a
single exit drain with a freshness check on `arrival_step`). No transition is
aggregated twice.
- **Detail cap independence**: aggregation and the 81-slot histogram precede
the 64-record cap, so totals and the histogram cover the full executed range.
- **Detector validity**: `detector_valid_over_full_range` reflects the cold
single-step pre-check (SEI + PC advance). For the warm cycle it is a
post-`ResetMedia(true)` state re-read, not a fresh single-step confirmation;
this is a pre-existing limitation, unchanged here.
- **Cold/warm**: warm means a CD-media reset (`ResetMedia(true)`), not a CPU
reset. It says nothing about power-cycle behavior.
- **Units**: see section 5 (slot-cycle case, TABLE transition, normal return).

Corroborating boot-level check (separate probe, no slot information):
`genuine_boot_marker_probe` at 1/10/60/300 frames and at 300 frames with
RUN pressed at frame 60 for 10 frames reached a stable MPR configuration; the
probed WRAM marker did not match. That probe reports value match only and
confirms no payload execution, so it neither supports nor contradicts a slot
claim; it is recorded only to show the BIOS booted under both no-input and RUN
conditions.

## 5. Per-slot classification

Strict case classification for this record:

| Slot | API | Cold | Warm | Basis |
|---|---|---|---|---|
| `$29` | EX_VSYNC | INCONCLUSIVE | INCONCLUSIVE | 0 TABLE entries in 10M steps; slot never reached |
| `$05` | CD_EXEC | INCONCLUSIVE | INCONCLUSIVE | same |
| `$32` | EX_DSPON | INCONCLUSIVE | INCONCLUSIVE | same |
| `$2E` | EX_BGON | INCONCLUSIVE | INCONCLUSIVE | same |

Counts, with units stated: in **slot-cycle case** units (4 slots x 2 cycles =
8 cases) MATCH 0, MISMATCH 0, INCONCLUSIVE 8 (all four slots, each cold and
warm); BLOCKED 0 cases adjudicated by the runner. Separately, in **TABLE
transition** units, each of the four probe cycles recorded 0 aligned TABLE
entries. In **normal-return** units, 0 APICALL records were kept, hence 0
`stack_check` MATCH and 0 MISMATCH. The slot-case counts are not transition
counts and must not be summed with them. Deliberate targeted exercise of any
of these slots remains **BLOCKED** by the Track A targeted-call exclusion and
the reference-JSR gate; that is a permission boundary, not a run result.

INCONCLUSIVE, not MATCH/MISMATCH: no entry or return was observed, so there are
no callee outputs to compare. The zero is budget-bounded; it is **not** proof
that the slots never execute under other inputs, longer budgets, or bootable
media.

## 6. Newly confirmed contract (bounded)

Within the stated scope: under genuine System Card boot with a non-bootable
synthetic data disc, no aligned public TABLE entry is reached from a WRAM caller
or from a BIOS caller outside the TABLE window in 10,000,000 single-stepped
instructions per cycle, cold or warm-media. The genuine BIOS is executing
continuously (non-TABLE transitions grow), so this is not a halt.

## 7. Bounded conclusion (not a blocker statement)

Within this record's stated bounds -- genuine System Card boot, non-bootable
synthetic data disc, the two watched caller scopes, 10,000,000 single-stepped
instructions per cycle, cold and warm-media -- no aligned public TABLE entry
was reached, so none of the four target slots can be attributed to a natural
call in this run. The genuine BIOS is executing continuously (non-TABLE
transitions grow), so this is not a halt.

This is a **bounded zero, not proof of absence**. It does not establish that
natural execution never reaches the slots: longer budgets, bootable media,
callers outside the watched scopes (`$2000-$2FFF`, or the TABLE window itself,
which is deliberately never a caller), and interrupt-driven arrivals were not
observed. The runner does permit natural execution, but this run did not reach
the slots; a targeted call remains prohibited by Track A and was not performed.
Whether any further observation is possible in this lane without a new,
separately reviewed mechanism (or Track B authorization) is not decided here.
Reaching game-facing BIOS APIs naturally would require a bootable original
homebrew disc or a fused genuine probe, which this runner does not implement.

## 8. Runner improvement in this lane

`geargrafx_api_entry_probe.cpp` accepts an optional 9th argument `internal`
(`... <mode> <max_apicalls> <vdc_flag> internal`). It **replaces** the watched
caller with the EXCLUSIVE BIOS-internal scope: BIOS code `$E000-$FFFF` outside
the TABLE window, with no WRAM payload callers. The 6/7/8-argument
invocation is unchanged; the VDC flag at `argv[7]` is parsed and validated
whenever it is present (including in the 9-argument form, which previously
ignored it). The CAP line gains `caller_scope` (`wram_payload` /
`bios_internal_excl_table`), so CAP JSON is not byte-identical to the
pre-change output (the key is additive; consumers read named fields). `run_probe(..., internal_scope=True)` forwards it,
and `tests/host/test_api_entry_observer.py` covers the opt-in scope both in the
probe wiring and behaviorally (the pure classification is compiled and executed
with positive and negative cases, including payload callers excluded from the
internal scope).

## 9. Non-promotion

Reference JSR ALLOWED remains 0/81, genuine ABI VERIFIED remains 0/81,
`release_eligible=false`, `G5_OBSERVED=false`. Nothing here promotes a slot to
OBSERVED, DEV_CALLABLE, ABI VERIFIED, or compatible.
