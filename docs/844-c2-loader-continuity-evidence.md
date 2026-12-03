# #844 C2: loader->CR continuity harness evidence (synthetic real-core)

Status: **harness implemented; synthetic reproduction GREEN; no production fix.**
`release_eligible=false`. Genuine ABI stays BLOCKED. `G5_OBSERVED=false`.
JSR 0/81, VERIFIED 0/81 unchanged. `$1C` BLOCKED_ABI, display-4 BLOCKED.
256 KiB, `$E800`/`$FFF6` layout guards unchanged. No `./rom/` access. No
commercial bytes, titles, paths, hashes, sector contents, audio, saves, or
firmware bytes were used. The project is not yet a compatible System Card BIOS.

## Scope

Implements the C2 gap recorded in `docs/844-crshadow-connection-design.md` §6:
a single-ROM continuity harness on the PUBLIC loader execution path. This is a
test-only harness and evidence record. It is **not** a production mitigation.

## Harness

- Payload (TEST-ONLY): `tests/integration/ipl_payload_844_c2.s`
  - Records IPLJMP residue at `$2502-$2504` (observed).
  - Programs VDC CR/RCR from payload parameters (echoed in C2RPT; NOT VDC readback).
  - Calls `$2B` via real table entry `JSR $E081`.
  - Records post-call A/P/X/Y/SP, shadow, marker, done (observed). VDC data-port
    reads are recorded but NOT treated as CR readback (Geargrafx VRAM-only read buffer).
  - Preserves standard PRES layout for `geargrafx_ipl_loader.judge()`.
- Integration test (real-core): `tests/integration/test_844_c2_loader_continuity.py`
  - Builds G5 2base PUBLIC ROM with `cd_2b=experimental`.
  - Crafts last body sector triple at BUF offset `$0302-$0304`.
  - PUBLIC loader stages sector data (fill `$5A` + READ(6) transfer, last-sector-wins).
  - Asserts residue observed at IPLJMP matches crafted sector triple.
  - Distinguishes sync-normal vs false-ok vs reject. Cold/warm identical.

## Real-core results (pinned)

- Toolchain: cc65 `71746c829e77f74c2b601a7d16821170c2610df3`, Geargrafx
  `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- Command: `TOOLS_DIR=/home/loach/.cache/oss-pce-cd-bios-tools python3 -m unittest tests.integration.test_844_c2_loader_continuity -v`
- Result: 4 tests, OK (16.4s, local run 2026-12-03)

| Case | Loader-staged triple | VDC CR param (echo, not readback) | Observed result | Class |
|---|---:|---:|---|---|
| C4a desync false-ok | `(FF,A5,C6)` | lo=00 hi=0B | C=0, shadow=FB, marker=A5, A/X/Y preserved; cold==warm | SYNTHETIC_REPRODUCED |
| C3 sync normal | `(04,A5,C6)` | lo=04 hi=0B | C=0, shadow=00, marker=A5; cold==warm | SYNTHETIC_REPRODUCED |
| C2 reject marker mismatch | `(5A,5A,5A)` | lo=00 hi=0B | C=1, shadow=5A, marker=5A unchanged; cold==warm | SYNTHETIC_REPRODUCED |
| Sync vs false-ok discrimination | both $A5, C=0 | 04 vs 00 | shadow 00 vs FB | SYNTHETIC_REPRODUCED |

Evidence classification: **SYNTHETIC_REPRODUCED** = observed on synthetic real-core
(residue, C, shadow, marker, regs, cold/warm). **SOURCE_CONFIRMED** = derived from
`src/ex_cr_family.s` body semantics (same-value publish to `$2502` and VDC CR low;
reject path no VDC write), not MMIO-observed in this harness. VDC data-port reads
are not CR readback on Geargrafx (VRAM-only read buffer).

## Limits

- VDC CR MMIO readback is not used as evidence (Geargrafx read buffer is
  VRAM-only). Shadow publication is the observable proxy; `$2B` body publishes
  same value to `$2502` and VDC CR low (`src/ex_cr_family.s`).
- No commercial disc/media was used. Commercial occurrence remains UNOBSERVED.
- This reproduces the hazard through loader execution path; it does not fix it.
- Production C4 mitigation remains Owner-judgment-gated (see
  `docs/844-c4-loader-marker-invalidation.md`).

## Relation to 844 items

- C2 harness: implemented (this doc).
- C1 scope clarification: in-flight in `/tmp/copepod-844-c1-docs`
  (`agent/844-c1-docs-20261203`, uncommitted local edits to
  `docs/53-ex-rcroff-contract.md` and `docs/g5-cr-shadow-initialization-contract.md`).
  Not modified by this change.
- C4 loader marker invalidation: concretized, no production change.
