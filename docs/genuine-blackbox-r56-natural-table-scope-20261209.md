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
| `bios_internal` (new optional 9th argument `internal`) | BIOS region `$E000+` **excluding** the TABLE window itself | genuine BIOS code calls into the TABLE |

Both scopes share the same receiver predicate: a landed transition whose
destination is `$E000+`. TABLE membership is `$E000-$E0F2` and 3-byte aligned;
counts are aggregated in fixed memory independently of the 64-record detail cap,
so the per-slot histogram is full-range for the executed steps.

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
| `bios_internal` | cold | 10,000,000 | **0** | 103,493 | true | true |
| `bios_internal` | warm | 10,000,000 | **0** | 103,494 | true | true |

Every one of the 81 slot counters is zero in all four cycles. Cold and warm are
identical in TABLE-entry count.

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

Counts: **MATCH 0, MISMATCH 0, INCONCLUSIVE 4 (each cold and warm),
BLOCKED 0 by the runner**. Deliberate targeted exercise of any of these slots
remains **BLOCKED** by the Track A targeted-call exclusion and the reference-JSR
gate; that is a permission boundary, not a run result.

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

## 7. Blocker statement

The existing runner permits natural execution, but natural execution does not
reach the four target slots. The only remaining way to enter a chosen slot is a
targeted call, which Track A prohibits and which this lane did not perform. A
bootable original homebrew disc (or a fused genuine probe) would be required to
reach game-facing BIOS APIs naturally; that path is not implemented in this
runner. No further observation of these four slots is possible in this lane
without a new, separately reviewed mechanism or Track B authorization.

## 8. Runner improvement in this lane

`geargrafx_api_entry_probe.cpp` accepts an optional 9th argument `internal`
(`... <mode> <max_apicalls> <vdc_flag> internal`). It widens the watched caller
to BIOS code outside the TABLE window. Default behavior for 6/7/8 arguments is
unchanged, the CAP line gains a `caller_scope` field, and
`tests/host/test_api_entry_observer.py` covers the opt-in scope.

## 9. Non-promotion

Reference JSR ALLOWED remains 0/81, genuine ABI VERIFIED remains 0/81,
`release_eligible=false`, `G5_OBSERVED=false`. Nothing here promotes a slot to
OBSERVED, DEV_CALLABLE, ABI VERIFIED, or compatible.
