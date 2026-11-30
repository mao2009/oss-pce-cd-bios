# MCP screenshot-gate survey (Issue #915; implementation landed, live run still BLOCKED)

Status: IMPLEMENTED with fake-server tests. `tools/mcp_screenshot.py` plus
`tests/host/test_mcp_screenshot.py` (63 synthetic tests) are merged on this
branch; the 17 `test_mcp_checkpoint` tests stay green (81/81 total). No live validation ran in
this environment (desktop/MCP build BLOCKED, §4). Screenshots never gate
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
  must acquire/release manually. `mcp_screenshot.py` DOES integrate it
  (optional `--slot-dir`; full slots surface as BLOCKED `slot_unavailable`).
- `tools/mcp_screenshot.py` (this branch, #915 implementation): bounded MCP
  stdio screenshot-gate client reusing `mcp_checkpoint.py`'s Client/Fail/bounds/
  schema/timeout/reap discipline. `get_screenshot` + `controller_button` with a
  finite press/release schedule over cold/warm reset cycles (load/pause/reset/
  continue lifecycle), runtime `tools/list` discovery, fail-closed
  `schema_mismatch`, explicit image transport caps (`MAX_IMAGE_LINE 8MiB`,
  `MAX_IMAGE_QUEUED/REPLY 16MiB`) plus a decoded-image cap (`MAX_IMAGE_BYTES
  4MiB`), per-request + overall deadlines, child reap with exit-code
  distinction (`process_exited` vs `child_exit_failure`), private `--portable`
  profile copy, cooperative slot acquire/release, local-only screenshots
  (validated in memory, discarded unless an absolute `--shot-dir` outside the
  repo is given). No `read_memory`/`get_disassembly`, no M5/title logic. Exit
  codes mirror the checkpoint client (0/1/3).
- `tests/host/test_mcp_screenshot.py`: 63 synthetic-only tests against a fake
  POSIX-shebang MCP server. Nothing runs Geargrafx. PASS here is NOT
  real-core evidence.
- Reference doc: `docs/emulator-geargrafx.md` (pin `b49ae82`, desktop/MCP
  BLOCKED on the bootstrap host for missing SDL3/CMake, `--headless --mcp-stdio
  --portable` procedure, slot rules).

## 2. #915 gap (corrected: a past verified run exists in the record)

Correction to the earlier revision's claim that "no `get_screenshot` run exists
in any record": merged PR #921 §13 (K pass-2) records a live pinned desktop
binary MCP stdio validation synthetic PASS covering connect, `tools/list`
(87 tools), load/pause/reset/status, `get_screenshot`, `controller_button`, and
trace (synthetic HuCARD only, `./rom/` untouched), and §9 records the genuine
GUI structural observation (L #1–#3) executed under that gate with a finite
RUN press, status reads plus screenshots only, and M5 unmet. The gap is
narrower than first written: past verified runs exist, but their exact
`get_screenshot`/`controller_button` inputSchema, field names, image
encoding/size bounds, and any `debug_pause` prerequisite are NOT pinned in a
machine-readable in-repo record, so this branch's client discovers them at
runtime via `tools/list` and fails closed (`schema_mismatch`) instead of
guessing. `read_memory`/`get_disassembly` arg shapes are likewise unresolved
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

## 4. Current blockers (2026-11-30; past run vs present env distinguished)

- Past verified runs (record, not re-run here): PR #921 §13 K pass-2 live
  synthetic PASS (`get_screenshot` + `controller_button` + trace) and §9 GUI
  structural observation. These stand as cited record; nothing in this branch
  replays or re-dates them.
- Present environment: desktop/MCP build+runtime BLOCKED (no SDL3, no CMake,
  no desktop binary; `scripts/setup-geargrafx.sh --desktop` fails at the
  documented SDL3 pkg-config precondition, exact cause in §7). The earlier
  revision's citations (`docs/emulator-geargrafx.md` pin `b49ae82`, PR #567
  comment: libretro smoke PASS is scope-limited, not MCP evidence) still hold.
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

## 7. Implementation record (this branch, 2026-11-30)

- `tools/mcp_screenshot.py` (new, +~230 lines): implements the §3 contract.
  `tools/mcp_checkpoint.py` gained only parameterized `Client` transport caps
  (defaults unchanged); no checkpoint behavior changed.
- Fake-server evidence (at merge; now 63/63 after the R2/R3 additions below): `tests/host/test_mcp_screenshot.py` 41/41 PASS
  (normal: initialize/tools-list/valid image incl. data-URL and int-list
  encodings/press/release/reset/cold+warm/finite schedule/graceful exit/local
  save/live-argv flags/rom-unreadable/unwritable-shot-dir; abnormal: missing
  binary BLOCKED, required-tool absent, schema
  mismatch, invalid button args, RPC error, malformed tools/call results,
  invalid/empty/unfielded image, oversize decoded image, oversize line, stdout
  flood, per-request + overall timeout, EOF vs nonzero-exit distinction,
  cleanup/reap, binary-copy failure, slot acquire/release/unavailable/release-
  failure-is-FAIL, profile isolation,
  foreign-process non-interference, finite-schedule cap). Existing
  `test_mcp_checkpoint` 17/17 still PASS (44/44 total).
- Live desktop build attempt: BLOCKED_ENV. `python3 tools/setup.py geargrafx
  --desktop` (the repo-documented `scripts/setup-geargrafx.sh --desktop`
  path) exits 1 with `setup: desktop/MCP requires SDL3 development files;
  see docs/emulator-geargrafx.md`. Root causes on this host: `pkg-config
  --exists sdl3` exits 1 (no SDL3 development files) and `command -v cmake`
  finds nothing (no CMake). The failure fires at the precondition check before
  any network fetch, source extraction, or install; user-space only, no sudo.
  No live screenshot evidence was produced or claimed.
- User-space dependency attempt (this branch, `scripts/fetch-desktop-deps-userspace.sh`):
  cmake 3.30.5 binary fetched user-space OK; SDL3 3.2.10 source fetched OK;
  SDL3 cmake configure fails closed: SDL requires X11 or Wayland development
  libraries (system packages needing administrator install; this container has
  neither). Exact log: `SDL could not find X11 or Wayland development
  libraries on your system` (macros.cmake:382). No download/install beyond
  $PREFIX was attempted; no sudo. Desktop live validation therefore stays
  BLOCKED_ENV with two stacked causes (SDL3 dev files; X11/Wayland system libs).
- R3 hardening (PR #924 R3 review, this branch, synthetic-only, all RED->GREEN):
  R3-1 PNG payload validation: mandatory IDAT, bounded zlib decompress of the
  concatenated IDAT stream (cap MAX_IMAGE_BYTES) with scanline validation
  (filter bytes 0..4); interlace==1 rejected and only IDAT/IEND allowed after
  the first IDAT (fail-closed choices documented in the `_is_valid_png`
  docstring and pinned by `no_idat`/`bad_idat_payload`/`short_idat`/
  `interlaced` RED modes + unit vectors + multi-IDAT positive). IHDR
  color-type/bit-depth/compression/filter fields checked against the PNG spec
  table; decompression-bomb pre-cap via expected scanline size.
  R3-2 mandatory slot allocator: `slot_dir=None` fails closed with BLOCKED
  `slot_required` and zero spawns; `main --slot-dir` defaults to the shared
  XDG-cache `DEFAULT_SLOT_DIR` (shared across worktrees, never a per-run
  tmpdir); pool-full is BLOCKED `slot_unavailable` with zero spawns (patched-
  `Client` assertion + CLI exit-3 test); multi-worktree sharing, no CLI/env
  bypass (`--no-slot`-family absent from `--help` and source, no `O_TRUNC` in
  source), and an explicitly test-only `_slots` code seam. Slot acquired
  before any spawn; quarantine/release semantics unchanged.
  R3-3 trusted-fixture provenance (name-based registry reusing repo
  generators: `tools/build.py` smoke 8192 B, `tools/build_rom.py` bios-dev
  256 KiB, `tools/build_dev_boot_internal.py` dev-boot 256 KiB): rejects
  broad roots (`/`, `$HOME`, repo, repo-internal) as `invalid_fixture_root`,
  unregistered names as `rom_not_trusted`, size mismatches as `rom_bad_size`,
  symlinks as `rom_not_allowlisted`, hardlinks as `rom_not_trusted`;
  single-fd `O_NOFOLLOW` read with `st_nlink==1`, and a post-auth
  `(dev, ino, size, mtime)` identity recheck immediately before `load_media`
  (`rom_changed_during_load`); protected names never opened (spy-verified);
  evidence carries `fixture_id` with no private absolute paths (hygiene test).
  All RED tests use tmpdir dummies + symlinks only; no `./rom/` access.
  R3-4 exclusive evidence writer: `_write_evidence_exclusive` pins the parent
  (`O_RDONLY|O_DIRECTORY|O_NOFOLLOW` + `dir_fd`), creates
  `O_CREAT|O_EXCL|O_NOFOLLOW` mode 0600, never truncates (`O_TRUNC` fully
  removed); preexisting file/symlink (incl. dangling)/hardlink preserved with
  `evidence_exists_no_overwrite`, hostile parent with
  `evidence_parent_rejected`, missing parent with `evidence_create_failed`,
  repo-internal with existing reasons. Partial own-file failures leave the
  file and report FAIL. Fake-server evidence:
  tests/host/test_mcp_screenshot.py 64/64 PASS (tmpdir dummies + symlinks
  only; no ./rom/ or genuine media touched) with
  tests/host/test_mcp_checkpoint.py 17/17 still PASS (81/81 total).
- PR #924 body correction (for the parent to apply): replace the claim "No
  `get_screenshot` run exists in any record" with "A past live pinned
  synthetic `get_screenshot`+`controller_button` PASS is recorded in merged
  PR #921 §13 (K pass-2) with GUI structure observation in §9; this
  environment is BLOCKED without a desktop binary, so no new live run is
  claimed here."

Reference JSR 0/81, genuine ABI VERIFIED 0/81, `release_eligible=false`,
G5_OBSERVED=false, ALLOW/DENY intact. Observation, ABI verification,
compatibility, and release stay independent.
