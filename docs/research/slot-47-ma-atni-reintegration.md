# Slot $47 MA_ATNI: archive re-evaluation against current main

**Status: BLOCKED (capacity-owner decision + pinned-image re-baseline). No source change.**
Genuine reference ABI remains UNKNOWN; this ROM stays DEV only (`release_eligible: false`).

## Input

`archive/matni-dev-20261211` (tag, preserved HEAD `b7e64de4`, merge base
`00b497db`). The archive was not checked out or restored wholesale.

## What current main already contains

Two commits already took the non-conflicting parts of the archive into main:

- `7c7eb9c0` added `docs/81-ma-atni-contract.md`, the 62-byte LIMITED body,
  `tests/host/test_081_ma_atni_dev.py` and `tests/host/test_081b_ma_atni_staleN_red.py`.
- `73c41649` (R3 Lane C) removed the body from ordinary DEV ROM wiring and moved it to
  `tests/fixtures/slot_47.s`, keeping the contract doc and both host tests. That commit
  recorded a `BLOCKED_DEPENDENCY`: re-introducing ATNI needs a capacity-owner decision on
  `$E800` probe-overlay headroom, not a gate/test relaxation.

The archived `src/overrides/slot_47.s` is byte-identical to `tests/fixtures/slot_47.s`
apart from the two "EXPERIMENTAL FIXTURE" header comments added by the move. Both host
model tests already pass against the fixture on current main. There is therefore no
unmerged body, table or oracle left to port.

## Capacity measurement (base 3588f93c, pinned cc65; superseded)

Re-measured at `4c169997`: normal DEV `OVERRIDES $E215-$E7F8`, `$E800` headroom
**8 bytes**, so the 57-byte net body cost is blocked by 49 bytes. The numbers
below are the historical measurement at `3588f93c` and are kept only as
evidence of how the budget moved; see
[slot-47-multibank-capacity-blocked](slot-47-multibank-capacity-blocked.md)
for the current table.

- Before wiring (at `3588f93c`): `OVERRIDES $E21F-$E7AF`, `$E800` headroom ~80 bytes.
- With the 62-byte body wired: `OVERRIDES $E21A-$E7E8`, `$E800` headroom 23 bytes
  (the start moves down 5 bytes because one `LDX #$47; JMP api_unimplemented` fallback
  stub is replaced).
- `make dev-rom` succeeds and the capacity-floor rule (`ends["OVERRIDES"] < $E800`)
  is satisfied.

The body fits, but it consumes almost all remaining bank0 headroom. `AGENTS.md`
(multi-bank first) says capacity pressure should be resolved by bank placement, and
`docs/81-ma-atni-contract.md` already records that placement/budget ownership is an
owner decision. Bank placement (for example an extra bank in
`spec/multibank_map_dev.json`, as done for slots `$3F`/`$45`) is a layout decision not
made here.

## Re-wiring experiment (performed locally, not committed)

A local trial wired the fixture back as `src/overrides/slot_47.s`, added the
`0x47: "MA_ATNI"` name mapping, the DEV ledger entry (state `NOT_READY`, ABI
`UNKNOWN`, `real_core_evidence: []`), the C-3 static-contract entries and the
`25/81` implemented / `56` stub count sync. Results:

- `make dev-rom` succeeds with 23 bytes of `$E800` headroom.
- The focused ATNI model tests pass.
- Full `make host-test` does not pass: the DEV image change invalidates pinned
  hashes and linked-layout baselines in the `#696` default-image pin and the G5
  builder host tests (`$2B`, `$2C`, `$24`, `$25`, `$35`, `$36`, `$4A`, IPL-loader
  `$4A`/`$800`), plus the count-synced public docs. Re-baselining those pins is
  evidence work that must be justified by a byte-diff confinement, not a blind
  hash replacement.

## Real-core evidence

NOT_RUN / BLOCKED. `TOOLS_DIR` is unset in this environment, no
`tests/integration/geargrafx_dev_atni.py` exists (the contract doc lists one as
future work), and no ATNI override is wired in the committed tree. No real-core
result is claimed.

## Decision needed

1. Capacity ownership: accept the 62-byte bank0 consumption (23 bytes left), or
   place the body in a multibank slot.
2. If accepted, re-baseline the pinned DEV/G5/IPL images with bindiff
   confinement evidence in the same change.

Until then the archive's remaining content is already on main as an experimental
fixture, and re-wiring is deliberately left out.
