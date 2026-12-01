# Development environment

This page describes the host environment for building and testing this
repository. It is about the **build host only** (compilers, interpreters,
system libraries); firmware behavior is documented elsewhere. All checks here
are synthetic-only and need no `./rom/` media.

The machine-readable package list lives in
[`tools/system_deps.json`](../tools/system_deps.json) — that file is the
single source of truth. This document deliberately does **not** duplicate the
package list; run `bash scripts/doctor.sh --check` to see the live verdict for
this host.

## Supported host

| Host | Status |
| :-- | :-- |
| Linux x86_64 | Supported bootstrap host (`tools/setup.py` and both scripts refuse other OS/arch; `doctor.sh` exits 2) |
| Ubuntu 24.04 x86_64 | Verified here: GCC 13.3.0, Python 3.12.3, CMake 3.28.3 |
| Other Linux x86_64 distributions | Expected to work, **unverified** (report the `doctor.sh` output when trying one) |
| WSL2 (Linux x86_64 guest) | Expected to work, **unverified** here; use the Linux guest for every command below |
| macOS / Windows / non-x86_64 | Unsupported (`tools/setup.py` raises; `doctor.sh` exits 2) |

## Quick start

```sh
bash scripts/doctor.sh --check        # read-only verdict: exit 0 ok, 1 missing, 2 unsupported OS
bash scripts/setup-system-deps.sh --check     # read-only apt-package check (default mode)
bash scripts/setup-system-deps.sh --dry-run   # print the apt-get command, change nothing
```

When the doctor reports required gaps and you approve a system change
yourself, run:

```sh
bash scripts/setup-system-deps.sh --install   # ONLY mode that runs apt-get (needs root/sudo)
make setup                                    # pinned cc65/Geargrafx/actionlint into the external cache
make test                                     # host tests (no Geargrafx needed)
```

`scripts/doctor.sh --install` never installs anything: it re-states the gaps
and points at `setup-system-deps.sh --install`. The doctor never mutates the
system by design.

## Re-setup and cache

- The external tool cache defaults to `/tmp/oss-pce-cd-bios-tools-<uid>` and
  may be cleared by the OS. Set `TOOLS_DIR` to a writable absolute directory
  **outside this repository** for persistent storage and reuse the same value
  for every command (see [Building](building.md)).
- Re-running `make setup` is safe: it reuses verified downloads/sources,
  re-verifies the source inventory against the checksum-verified archives, and
  rebuilds incrementally. A leftover `<dependency>.extracting` path is never
  deleted automatically — inspect and remove it yourself.
- Re-running either script is idempotent: `--check` succeeds twice in a row
  without side effects, and `--install` does nothing once satisfied.

## Toolchain and CMake

- Required toolchain: C/C++ compiler, Make, `ar`, `curl`, `git`, Python
  3.10+. Exact apt package names: `tools/system_deps.json`.
- CMake: system CMake **>= 3.16 is preferred** (3.28.3 verified on
  Ubuntu 24.04). CMake is only needed for the SDL3 user-space build behind
  the optional desktop target. A user-space CMake fallback is only for hosts
  whose system CMake is absent. (An older-than-3.16 system CMake is
  out of scope: the script uses a present cmake as-is.)
- Historical note: a Wave16-era user-space record mentions CMake 3.31.6.
  That is a historical observation, not the requirement — the requirement
  stays “system CMake >= 3.16, verified 3.28.3”.

## SDL3, desktop, and GUI

- The desktop/MCP target needs SDL3 development files and OpenGL support.
  The canonical SDL3 pin (release-3.2.28) and the committed git-clone
  procedure live in [Geargrafx](emulator-geargrafx.md);
  `scripts/fetch-desktop-deps-userspace.sh` implements the user-space
  (no-sudo) tarball + headless-flags variant of that pin into an absolute
  `$PREFIX`. Nothing here clones a mutable “latest” SDL. The script reuses a
  prefix only when its `$PREFIX/.verified-sdl3` marker matches the requested
  `SDL_VERSION` (a mismatch fails closed unless `--allow-clobber` is passed),
  and its `DESKTOP-DEPS-READY` line always prints the pkg-config-verified
  actual version. Marker reads reject symlink/hardlink/non-regular files
  before any read (`--allow-clobber` never overrides; the owner must remove
  an unsafe marker), publishing uses an exclusive temp file plus atomic
  rename, the reuse and post-install checks share one verifier (unverifiable
  installs fail closed), ancestors are walked before `mkdir`, and a build
  run invalidates the stale marker first so a partial failure cannot be
  reused. Operational constraint: use a dedicated PREFIX per session with a
  single writer per PREFIX; never rebuild while a PREFIX is in use, do not
  share the default /tmp/pce-desktop across parallel sessions, and prefer
  independent PREFIXes.
- `doctor.sh` probes `pkg-config sdl3`/`gl` modules, a trivial `-lGL` link in
  an isolated tempdir, and an SDL3 compile probe when SDL3 is visible. All
  are INFO-only: a headless host without SDL3 still passes the doctor when
  the required toolchain is present.
- GUI feasibility is informational: a display is considered feasible only
  when `DISPLAY` or `WAYLAND_DISPLAY` is set. Headless hosts (CI, plain
  servers) are normal; the libretro core tests do not need a display.

## WSL notes

- Run everything inside the Linux guest (Ubuntu 24.04 guest verified
  pattern). Windows-side `make`/cc65 are not present, so cc65-dependent
  steps are NOT_RUN there.
- Keep `TOOLS_DIR` on the Linux filesystem (not `/mnt/c/...`) for working
  executable permissions and `fcntl` locks.
- GUI/MCP display from WSL needs a Windows-side X/Wayland bridge and is
  unverified here; `doctor.sh` reports headless until `DISPLAY` or
  `WAYLAND_DISPLAY` is set.

## Tests

- `python3 -m unittest tests.host.test_doctor_setup` — covers the env
  mechanism (idempotent re-check, missing/partial/complete environments,
  wrong versions, mocked unsupported OS, mocked permission/network failures,
  whitespace paths, different working directories, cache reuse, and
  cross-session non-interference). Mocked-PATH cases never touch the real
  system; the one clean-env case runs the real `doctor.sh --check` read-only
  and only asserts the exit code is 0/1/2.
- `python3 -m unittest tests.host.test_fetch_desktop_deps` — covers the
  desktop fetch script only (fail-fast PREFIX handling, mocked
  curl/tar/cmake/pkg-config, pin/marker truthfulness, no network, isolated
  `HOME`/`PREFIX`).
- `make test` — full host suite (needs `make setup` first for cc65).

## Sudo and safety constraints

- `setup-system-deps.sh --install` is the **only** command in this mechanism
  that runs `apt-get` (via `sudo` when not root). `--check` and `--dry-run`
  are strictly read-only; agents must not run `--install` themselves.
- `doctor.sh` never runs `apt-get`, `sudo`, or package installs in any mode,
  writes only to an isolated `mktemp` tempdir for compile probes, and never
  writes to `$HOME` or the repository.
- Neither script reads or requires `./rom/`; that directory holds private,
  non-redistributable reference inputs and stays out of CI, fixtures, and
  logs. Both scripts resolve the repository via their own script directory,
  so they work from any working directory and from paths containing spaces.
- Empty-required guard: if `tools/system_deps.json` lists zero `"required": true`
  entries, both scripts fail closed instead of reporting satisfied
  (`setup-system-deps.sh` exits 1 BLOCKED before any dpkg/apt; `doctor.sh`
  records MISSING and exits 1).
