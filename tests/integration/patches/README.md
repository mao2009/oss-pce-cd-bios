# Verification-only patches for the pinned Geargrafx core

Upstream: https://github.com/drhelius/Geargrafx, pinned commit
`0a74ecf7398a798f8b426818518ef0147fc6eced` (archive sha256
`fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2`, see `tools/dependencies.json`).
The former pin `b49ae82a012eade566d72e9d61c9d95a5caa4da3` (archive sha256
`a80a3eae26a8efcd994350e84bbe73c975e406ced41f8f2404c88b00d4217f68`) is kept only as an
auxiliary/rollback comparand (Issue #1237 re-pin).

## What is here

| File | Purpose | Issue |
| --- | --- | --- |
| `geargrafx-0a74ecf-st-write-guard.patch` | Unified diff against `src/huc6280_opcodes.cpp` only. Adds a null-by-default guard hook that the ST0 ($03), ST1 ($13) and ST2 ($23) handlers call before `WriteFromCPU`. | #365 (parent #173) |
| `geargrafx-0a74ecf-block-write-guard.patch` | Diff against `src/huc6280_opcodes.cpp` and `src/huc6280_opcodes_inline.h`. Adds null-by-default hooks: a pre-write guard for the TII/TIN/TIA/TDD/TAI byte stores, and a pre-push guard for the TransferStart A/X/Y stack pushes (pushes only). | #367 (parent #173), #459 |

The same four hooks exist as `geargrafx-0a74ecf-irq-entry-guard.patch` and
`geargrafx-0a74ecf-stack-access-guard.patch`; together these four files are the formal patch set
of the current pin.

## Formal patch set (Geargrafx `0a74ecf`)

These four patches are the formal set for the pin above; the harnesses name them.
The `geargrafx-b49ae82-*` files are kept as auxiliary/rollback copies for the former pin
(they do not apply cleanly to `0a74ecf` for the block-write and stack-access guards).
Nothing here changes an ALLOW/DENY decision, a stack safety gate, an ABI state or a release
gate; the hooks are null by default and are for verification only.

| Formal patch | Harnesses that use it |
| --- | --- |
| `geargrafx-0a74ecf-st-write-guard.patch` | `geargrafx_st_write_guard.py` |
| `geargrafx-0a74ecf-block-write-guard.patch` | `geargrafx_block_write_guard.py`, `geargrafx_block_midrefusal.py` |
| `geargrafx-0a74ecf-irq-entry-guard.patch` | `geargrafx_irq_entry_guard.py` |
| `geargrafx-0a74ecf-stack-access-guard.patch` | `geargrafx_stack_access_guard.py`, `geargrafx_stack_methods.py`, `geargrafx_stack_s5.py`, `geargrafx_stack_s6.py` |

Each patch applies to the pinned tree with `patch -p1 --batch --forward -F0`
(no fuzz, no offsets) and preserves every hook, assertion and mutation the
earlier `b49ae82` patch defined:

- The `st-write-guard` and `irq-entry-guard` patches are the earlier diffs; only
  line offsets differ in the new tree.
- The `block-write-guard` patch re-anchors the five whole-instruction preflight
  hunks because `0a74ecf`'s `OPCodes_TransferStart` takes the opcode as an
  argument (`OPCodes_TransferStart(0xF3)` and so on). The `block_op` indices
  (0=TII, 1=TIN, 2=TIA, 3=TDD, 4=TAI), the peek-only preflight and the
  TransferStart push guard are unchanged; the latter is re-anchored after
  `m_transfer_opcode = opcode;`.
- The `stack-access-guard` patch re-anchors the `RunInstruction` hunk because
  `0a74ecf` reuses `m_transfer_opcode` instead of fetching when
  `m_transfer_state != 0`. The pre-instruction hook, refusal return, mutant 6/7
  placement, IRQ deferral and all stack-access guards are unchanged; the cycle
  resets are moved above the hook exactly as the pinned patch does.

The harnesses name these formal patch paths. The `b49ae82` copies are auxiliary only: a
harness may be pointed at them for historical comparison, but they are not the pin's set.

## License and distribution

- **This directory is GPL-3.0, not MIT.** The patches modify GPL-3.0 source
  files (`src/huc6280_opcodes.cpp`, and `src/huc6280_opcodes_inline.h` for the block-write-guard patch), so the patch and any build of the patched core are GPL-3.0. The full GPL-3.0 text is in
  `LICENSE` in this directory (copied verbatim from the upstream tree, sha256
  `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`). The repository root
  `LICENSE` (MIT) does not cover this directory or the patched core.
- Upstream copyright is kept intact: `src/huc6280_opcodes.cpp` begins with the upstream header
  `Copyright (C) 2024  Ignacio Sanchez` under GPL-3.0. The patch hunks start at line 20, so the
  header lines (1-19) are not changed by the patch.
- Distribution conditions: whoever distributes this patch, or a binary built from the patched
  core, must license it under GPL-3.0, keep the upstream notices, and provide the corresponding
  source (the upstream commit above plus this patch). The patch adds no other third-party code.
- `geargrafx_st_write_guard.cpp` and `geargrafx_st_write_guard.py` contain no copied upstream
  source. The probe `#include`s upstream headers from the fetched core at build time. Neither the
  probe nor the driver is distributed as a binary, and no object built from them is tracked.
- The patch is **not vendored** in the MIT sources. The repository keeps only this diff. The core
  is fetched by `scripts/setup-geargrafx.sh` (`tools/setup.py`) into `TOOLS_DIR`, which must lie
  outside the repository (`tools/environment.py` refuses otherwise).
- `tests/integration/geargrafx_st_write_guard.py` applies the diff to a staged copy in a temporary
  directory, compiles only the patched `huc6280_opcodes` object, and links it into a local probe.
  Probe executables, objects and the patched copy are never committed, uploaded or published.
- The hook is for verification only. It must not be carried into a release build.
- The block-write-guard patch's TransferStart hook (#459) is **not** a production safety
  mechanism. A refused push leaves three never-written stack slots, and the core's unconditional
  TransferEnd pops read them: with the stack page mapped to $FF those reads hit VDC registers
  ($2102 = data read buffer LSB, $2103 = MSB, $2104 = status register, which the read clears),
  so A/X/Y are overwritten with the values read and the VDC status register is cleared. This was
  measured on the real core; see `docs/367-block-transfer-audit.md`. The hook prevents the VDC
  **write** side effect only and does not stop the instruction.

## How this stays out of MIT artifacts

- Repository: only the diff and this `LICENSE` are tracked. No upstream source or built object
  is written into the tree (the core lives in `TOOLS_DIR`, and the probe in a temporary directory).
- Artifacts: `tools/artifact_guard.py` refuses object and executable suffixes and ELF/Mach-O/PE/ar
  signatures in every upload path. It is a binary tripwire only: it does **not** detect GPL source.
  The upload paths in `.github/workflows/*.yml` cover `build/debug` outputs (ROM, map, label,
  listing and JSON files) and two logs under `.intake/.artifact-stage/`. None names the fetched
  core, the probe executable or this directory, so the GPL-3.0 patch is not published from there.
- Provenance: `tools/provenance_guard.py` checks license markers only in code extensions
  (`.s .c .h .cpp .py .sh .yml` ...). The `.patch` and `LICENSE` files here are outside that set.
- Pages: `site/` is the only Pages source; it does not include `tests/integration/`.

## Applying by hand (for review)

```sh
# from a clean copy of the pinned tree, e.g. the tool cache source
patch -p1 --dry-run -i tests/integration/patches/geargrafx-0a74ecf-st-write-guard.patch
```

## Status

PASS on the pinned core under WSL was recorded at commit `8046ecf` (PR #430). That run used
earlier compile flags and working directory. Later commits `fc1d3fe` and `638baf0` changed both,
so **8046ecf does not cover the head driver**. The PASS for head `21e8b38` is pending (not run in
the authoring worktree, where WSL is refused). The cases recorded at 8046ecf were:

- Armed (refused inside the core before the side effect, 4 cases): `st0-armed`, `st1-armed`,
  `st2-armed`, `st0-after-tam-armed` (MPR0 changed to $FF by TAM first).
- Unguarded (patched build, null hook; the store lands, 4 cases): `st0-unguarded`,
  `st1-unguarded`, `st2-unguarded`, `st0-after-tam-unguarded`.
- Positive control: `pos-write-armed` (allowlisted RAM store lands).

This is a verification patch with a null-by-default hook. The unguarded runs use the same
patched build with the hook unset, not the stock object. Nothing here changes `BLOCKED_ABI`
or `release_eligible`.

No WSL run is recorded for `638baf0` or `21e8b38`. The head run and its EVIDENCE rows are
pending; this file will cite them only after they are run and committed.

The nine `EVIDENCE` rows (4 armed, 4 unguarded, 1 positive control) carry `"bios": "SYNTHETIC"`.
