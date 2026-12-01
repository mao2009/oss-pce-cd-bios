# MCP screenshot-gate proposal (Issues #915, #932 follow-up, #103)

Status: PROPOSAL ONLY. No implementation, no live frontend run, no screen
bytes committed. Frontend-absent work is BLOCKED_ENV (see section 5).
Synthetic fixtures only; no `./rom/` contact of any kind.

This is a survey plus minimal test-scaffolding proposal for a bounded,
local-only MCP screen-observation mechanism for standalone Geargrafx:
`get_screenshot` gated by `controller_button`, launched as
`--headless --mcp-stdio --portable`. It is an independent follow-up of #6
(parent) and #103 (bounded MCP checkpoint pattern). It does NOT duplicate
#103's PC/MPR/RAM/trace checkpoint, #7's validation-gate epic, or any fused
TABLE observation work. Screenshots never gate TABLE/fused observation.

Relation to #924: #924 (`agent/wave11-mcp-screenshot-gate`, HEAD `3871523`,
owner-updated 2026-12-01 with R19-1..R19-4) remains the single
implementation PR for #915. HEAD-vs-live-target mapping: `3871523` is the
current implementation HEAD (scripts-only R19 diff over `a1b9ff1`, pending
scoped re-review / Required CI / live-currency statement); the live-verified
record is earlier (Wave17 BUILD_OK + L01-L25 pinned-frontend synthetic matrix
at/after `c4d2684`, Wave18/19 smoke reuse) and lives in #924's comments /
#932, not in this PR. This proposal doc is not an
implementation source and must not be ported wholesale into it. The
independently reusable residue in this PR is the `docs/proposal/` convention
(`README.md`) plus the scope/bounds test pin
(`tests/host/test_mcp_screenshot_gate_proposal.py`); any adoption variant
(as-is vs fold-in) and any acceptance-framing extraction are owner decisions,
not made here. This PR stays OPEN until the owner directs.

## 1. Pin and sources (no build attempted)

- Geargrafx pin: `b49ae82a012eade566d72e9d61c9d95a5caa4da3` per
  `tools/dependencies.json` (GPL-3.0 upstream; no emulator source copied
  into this repo). Desktop and libretro trees are separate
  (`scripts/setup-geargrafx.sh --desktop`).
- Upstream MCP surface (source-supported, schema names UNKNOWN until a live
  run at the pin): `MCP_README.md` documents the catalog; exact
  `get_screenshot` / `controller_button` `inputSchema` arg names, status /
  trace / screenshot JSON field names, image encoding/size bounds, and any
  `debug_pause` prerequisite are UNKNOWN and must be discovered at runtime
  via `tools/list`, never guessed.
- Reference doc: `docs/emulator-geargrafx.md` (`--headless --mcp-stdio
  --portable` procedure, slot rules, manual debug procedure).

## 2. Existing bounded pattern (#103, verified on main)

- `tools/mcp_checkpoint.py`: bounded MCP stdio checkpoint client for the
  standalone frontend. Private `--portable` profile copy, per-request
  deadlines, kill-and-verify on timeout, cold+warm reset with RAM cleared,
  `tools/list` schema discovery, `schema_mismatch` on unknown args.
  Exit 0 PASS / 1 FAIL-TIMEOUT / 3 BLOCKED (binary absent).
- Bounds (current, unchanged): `MAX_LINE 1 MiB`, `MAX_QUEUED_BYTES 4 MiB`,
  `MAX_REPLY_BYTES 4 MiB`. Oversize/overflow/timeout is explicit
  FAIL/TIMEOUT, never an unbounded buffer or hang.
- `REQUIRED` set today: `load_media`, `debug_pause`, `debug_reset`,
  `debug_continue`, `set_breakpoint`, `get_huc6280_status`, `read_memory`,
  `write_memory`, `set_trace_log`, `get_trace_log`. `get_screenshot` and
  `controller_button` are NOT included; screenshot wiring is new scope that
  reuses the same bounding discipline.
- `tests/host/test_mcp_checkpoint.py`: 17 synthetic-only tests against a
  fake POSIX-shebang MCP server. Nothing runs Geargrafx. PASS here is NOT
  real-core evidence.
- Slot discipline: max 2 concurrent real-core instances via
  `tools/geargrafx_slots.py` (operator-owned acquire/release, independent
  profile/workdir, loopback-only). Any future screenshot run must acquire a
  slot and must not touch another worker's slot.

## 3. Proposal contract (for a future implementation PR, not this one)

- Isolated probe only: private `--portable` profile copy, synthetic
  HuCARD/CUE only, explicit finite input sequence (bounded button presses),
  bounded timeout per request plus an overall deadline, M5 discipline
  (screenshot is auxiliary to PC/MPR/RAM/trace assertions, never a
  substitute; title is never claimed from pixels).
- Proposed lifecycle (not yet run): copy desktop binary to a private
  `--portable` dir, `--headless --mcp-stdio --portable`, `tools/list`
  discovery, `load_media` synthetic HuCARD/CUE, `debug_pause` /
  `debug_reset`, bounded `controller_button` presses, `get_screenshot`
  with byte-cap plus reply-cap, `close`, verify termination.
- Proposed negative checks: missing binary BLOCKED (exit 3 analog),
  timeout FAIL, invalid image FAIL, `schema_mismatch` on unknown args.
- Proposed evidence, if ever implemented: fake-server host tests, host
  regression, live pinned-frontend synthetic run (screenshot + press /
  release + reset + timeout + abnormal RPC + reap + slot acquire/release +
  profile isolation + non-interference), with termination verified.
- Screenshots stay local-only, validated in memory, never committed. No
  `read_memory` / disassembly / M5 / title logic is in scope.

## 4. Guardrails (Wave7 Track G P1, unchanged)

- Screen capture alone is NOT M5 evidence and never gates fused TABLE
  observation.
- Local-only screens: synthetic fixtures only. No commercial discs, no
  proprietary BIOS, no `./rom/` inputs. No disassembly or mutation of
  proprietary inputs.
- No proprietary bytes (screens, hashes, logs, excerpts) to repo/PR/issues.
  Sanitized outcomes only (PASS/FAIL/BLOCKED + reason + tool/schema names).
- No gate relaxation: missing binary/frontend = BLOCKED, timeout =
  FAIL/TIMEOUT, invalid image = FAIL. Never PASS on unavailable tools.
- No upstream patch claimed; standalone already documents the facilities.
  Document missing schema/args as `schema_mismatch`.

## 5. Blockers (this proposal task, 2026-11-30; not the current live record)

> Date scope: BLOCKED_ENV below describes only the frontend-absent proposal
> task dated 2026-11-30. It is not the current live record: live evidence, if
> any, lives in #924 (Wave17 BUILD_OK + L01-L25 matrix; Wave18/19
> re-verification/smoke reuse) and #932, at earlier live-verified targets
> (MCP behavior unchanged since `c4d2684`; scripts-only R19 diff at `3871523`
> pending owner live-currency statement). See that PR's comments for the
> HEAD-vs-live-verified-target mapping.

- BLOCKED_ENV (frontend-absent in this proposal task): desktop/MCP build and
  runtime were BLOCKED/NOT_RUN here. `pkg-config --exists sdl3` exited
  nonzero (no SDL3 development files); no desktop binary was produced or
  executed in this task. No live screenshot evidence was produced or claimed
  in this PR. Fake-server PASS must not substitute for a live
  pinned-frontend run. Current live record lives in #924 (Wave17 BUILD_OK +
  L01-L25 pinned-frontend synthetic matrix; Wave18/19 re-verification), not
  in this PR; see that PR's comments for the HEAD-vs-live-verified-target
  mapping.
- BLOCKED (genuine boot): not attempted. No CUE/media in task and no
  permission re-confirmation path; stop rule observed.
- UNKNOWN in this proposal task until a live run at the pin: exact
  `get_screenshot` / `controller_button` arg names, reply field names, image
  encoding/size bounds, and any headless-screenshot `debug_pause`
  prerequisite. Resolved values, if any, live in #924's live record and are
  deliberately not duplicated here.

## 6. Acceptance (proposal stage only)

- This proposal is recorded with the pin, the #103 REQUIRED/bounds
  baseline, the #915 new scope, and BLOCKED-without-binary semantics.
- Test scaffolding (`tests/host/test_mcp_screenshot_gate_proposal.py`)
  pins the scope boundary (REQUIRED excludes screenshot tools), the
  bounding-constant discipline, and the proposal-doc markers. It runs
  without Geargrafx, without SDL3, and without `./rom/`.
- A future implementation PR additionally needs: actual local run evidence
  (cold/warm, finite inputs, bounded timeouts, process-terminated
  verified), the negative checks from section 3, and an explicit statement
  that screenshots did not gate any TABLE/fused observation.

Parents/related: #6 (parent), #103 (checkpoint pattern), #7 (validation
gates; screenshot excerpts prohibited), #915 (this proposal), #932
(live-frontend + review follow-ups; current live evidence, if any, is recorded
under #924/#932, not in this PR).

FOLLOW_UP routing: append any follow-ups to the existing #915 / #932 threads;
do not open duplicate issues. PR title/body sync and any close/merge decision
are owner actions; this change touches files only.
