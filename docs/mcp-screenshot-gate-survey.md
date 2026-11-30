# MCP screenshot-gate survey (Issue #915, proposal stage)

Status: SURVEY-ONLY. No implementation, no live validation, no merge requested.
This document formalizes the Wave7 Track G proposal boundary so a future
implementation PR has a pinned, reviewable contract. Screenshots never gate
TABLE/fused observation.

## 1. Existing assets (main, verified)

- `tools/mcp_checkpoint.py` (Issue #103 scope): bounded MCP stdio checkpoint
  client for standalone Geargrafx. Private `--portable` profile copy,
  per-request deadlines, kill-and-verify on timeout, cold+warm reset.
  `tools/list` schema discovery; args absent from `inputSchema` rejected as
  `schema_mismatch`. Exit codes 0 PASS / 1 FAIL-TIMEOUT / 3 BLOCKED
  (binary absent). Bounds: `MAX_LINE 1MiB`, `MAX_QUEUED_BYTES 4MiB`,
  `MAX_REPLY_BYTES 4MiB`; oversize/overflow/timeout is explicit FAIL/TIMEOUT,
  never an unbounded buffer or hang.
- REQUIRED tools today: `load_media, debug_pause, debug_reset,
  debug_continue, set_breakpoint, get_huc6280_status, read_memory,
  write_memory, set_trace_log, get_trace_log`. `get_screenshot` and
  `controller_button` are NOT included (#915 scope is new).
- `tests/host/test_mcp_checkpoint.py`: 17 synthetic-only tests against a fake
  POSIX-shebang MCP server. Nothing runs Geargrafx. PASS here is NOT
  real-core evidence.
- `tools/geargrafx_slots.py`: cooperative max-2 real-core slot allocator
  (`acquire`/`release`). NOT integrated with `mcp_checkpoint.py`; the operator
  must acquire/release manually.
- Reference doc: `docs/emulator-geargrafx.md` (pin `b49ae82`, desktop/MCP
  BLOCKED on the bootstrap host for missing SDL3/CMake, `--headless --mcp-stdio
  --portable` procedure, slot rules).

## 2. #915 gap

`get_screenshot` / `controller_button` inputSchema, field names, image
encoding/size bounds, and any `debug_pause` prerequisite are all UNKNOWN until
a run against the pinned desktop binary. No `get_screenshot` run exists in any
record. `read_memory`/`get_disassembly` arg shapes are likewise unresolved
(rpc_error on the live server) and stay out of scope.

## 3. Proposed implementation contract (for the future implementation PR)

- Isolated probe: private `--portable` profile copy, synthetic HuCARD/CUE
  only, finite button presses, per-request + overall deadlines, M5 discipline
  (screenshot is auxiliary evidence only; title is never claimed from pixels).
- Bounds: extend the existing `MAX_*` caps to screenshot replies; oversize is
  explicit FAIL.
- Negative checks: missing binary BLOCKED (exit 3, never PASS), timeout FAIL,
  invalid image FAIL, `schema_mismatch` FAIL.
- Cleanup: child reap, slot acquire/release, profile isolation, no other
  instance touched.
- Required evidence: fake-server host tests, host regression, live pinned
  frontend synthetic run (screenshot + press/release + reset + timeout +
  abnormal RPC + cleanup + non-interference + profile isolation).
- Screenshots stay local-only. No screen bytes are committed to the repo.
  Huge binaries are never added to the repo.

## 4. Current blockers (2026-11-30)

- Live/desktop validation BLOCKED in this environment: no SDL3, no CMake,
  no desktop binary. Existing record (`docs/emulator-geargrafx.md`, PR #567
  comment): desktop/MCP build+runtime BLOCKED/NOT_RUN; libretro smoke PASS is
  scope-limited and not MCP evidence.
- Genuine boot via MCP: NOT attempted (no CUE/media in task, permission
  re-confirmation unavailable). Stop rule observed.

## 5. Acceptance (proposed, not final)

Implementation PR records the pin, schema names, bounds, and
BLOCKED-without-binary semantics with evidence; screenshot never gates TABLE
or fused observation; M5 conjunction unmet by screens alone. GUI pure-title
arrival is NOT an acceptance precondition of the synthetic MCP implementation
PR.

## 6. Gates (unchanged)

Reference JSR 0/81, genuine ABI VERIFIED 0/81, `release_eligible=false`,
G5_OBSERVED=false, ALLOW/DENY intact. Observation, ABI verification,
compatibility, and release stay independent.
