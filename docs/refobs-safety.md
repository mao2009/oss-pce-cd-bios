# Reference-observation safety runtime (Lane D, Issues #173/#1016)

This is the safety runtime around `tools/refobs/contract.py`. It is bookkeeping
and fail-closed control code, not ABI evidence. No path here makes an API
`DEV_CALLABLE`, marks a gate `ALLOWED`, or makes anything release-eligible.
`spec/api_contracts.json` stays the claim authority, and the genuine-ABI count
stays 0/81.

## Modules

- `permit.py` -- one-shot permits bound to slot, entry, run id, ROM sha256,
  disposable-BRAM sha256, limits and expiry. `issue()` validates every binding
  and `consume()` marks a permit used exactly once. A permit has no `ALLOWED`
  state.
- `preflight.py` -- requires MPR1 = `$F8`, SP in the work-RAM stack window
  (`$2000-$3FFF`) above `$2100`, the IRQ mask bit set, and entry state matching
  the permit's slot/entry. `EntryState.sp` is the effective 16-bit stack address
  normalized by the host.
- `mmio.py` -- `check_mmio_write()` runs before any write is performed or
  recorded. The allowlist is empty by default; `$1802`, `$1804`, `$1402`,
  `$1403` are always refused (same set as `tools/block_device_predeny.py`,
  Issue #737; monitoring limits in `docs/173-safety-monitor-limits.md`).
- `isolation.py` -- the observation uses a disposable copy, never the original
  save path. The copy and original sha256 are checked before and after the run.
  A change fails closed (`aborted`) and reports only changed-region lengths.
- `budget.py` -- monotonic-clock call, instruction and wall-clock caps.
  `charge()` refuses on overflow.
- `runner.py` -- orders authorize, one-time consume, entry preflight, executor,
  post-checks, finish and sanitize. `returned` is a RETURN correlation;
  `return_proven` is only ever the executor's identification of an executed
  RTS (or equivalent), never inferred from correlation.
- `sanitize.py` -- fixed report keys and counts only: no paths, hashes, raw
  memory bytes, register values or media identity.

## Limits and current state

`spec/reference_observation_permits.json` is a ledger, not a permission. It
records slots `$02`, `$1D` and `$4A` as `BLOCKED`, `NOT_ISSUED`,
`release_eligible: false`, with zero issued permits and zero JSRs. The default
project state has no approved executor, so the runtime refuses rather than
executes. Tests use fake executors and synthetic data only; a test double is
never ABI evidence.

Default ceilings: one call, 1,000,000 instructions, 300 seconds per permit.
