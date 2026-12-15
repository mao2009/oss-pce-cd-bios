# #1237 Re-pin readiness: candidate archive provenance and pin-switch inventory

Date: 2026-12-15
Status: **DOCUMENTATION ONLY.** This document does not change
`tools/dependencies.json`, Required CI, the verification environment, any ABI
verification state, any ALLOW/DENY decision or any release gate.

> Pin-switch note (later lane): the pin has since moved to `0a74ecf7…` on the
> round-9 re-pin branch. The candidate archive verified in section 1 is now the
> formal pin, and the four candidate patches are its formal patch set. The
> inventory and blocker list below are kept as written (they describe the state
> before the switch); the `b49ae82` measurements stay historical.

Scope: (1) independently verify the SHA-256 of the candidate Geargrafx archive
`0a74ecf7398a798f8b426818518ef0147fc6eced`, and (2) enumerate every location that
would have to change, or be consciously kept, if the formal pin moved from
`b49ae82a012eade566d72e9d61c9d95a5caa4da3` to that candidate. Aggregates into
PR #1242 / Issue #1237.

Evidence boundary: Geargrafx is one emulator implementation, not a hardware
specification. Every Geargrafx result here is emulator evidence, not proof of
physical PC Engine or System Card behaviour. No `./rom/` media, commercial disc,
System Card firmware, save or secret was used.

## 1. Candidate archive provenance

| Item | Value |
| --- | --- |
| Upstream project | <https://github.com/drhelius/Geargrafx> (GPL-3.0) |
| Target revision | `0a74ecf7398a798f8b426818518ef0147fc6eced` (`1.8.10-31-g0a74ecf`) |
| Official codeload URL | `https://codeload.github.com/drhelius/Geargrafx/tar.gz/0a74ecf7398a798f8b426818518ef0147fc6eced` |
| Previously recorded digest (not trusted) | `fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2` |
| **Independently computed SHA-256** | `fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2` |
| Result | **MATCH.** The recorded value is correct. |
| Local download | `/tmp/round9/geargrafx-0a74ecf.tar.gz` (6,442,198 bytes, 676 archive entries, not tracked) |
| Archive root | `Geargrafx-0a74ecf7398a798f8b426818518ef0147fc6eced/` |

Computation (every command time-bounded):

```sh
mkdir -p /tmp/round9
timeout 300 curl -fsSL -o /tmp/round9/geargrafx-0a74ecf.tar.gz \
  https://codeload.github.com/drhelius/Geargrafx/tar.gz/0a74ecf7398a798f8b426818518ef0147fc6eced
timeout 120 sha256sum /tmp/round9/geargrafx-0a74ecf.tar.gz
# optional strict check against the recorded value
echo "fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2  /tmp/round9/geargrafx-0a74ecf.tar.gz" | sha256sum -c -
```

The URL is the exact pattern `tools/setup.py` derives from a
`tools/dependencies.json` entry (`dep["url"]`); it is the canonical GitHub
archive endpoint for a commit, not a mirror or a release asset. `curl` exited 0
and the digest was computed over the downloaded bytes.

Mismatch investigation: none required. The independently computed digest equals
the recorded one, so there is no mismatch to explain. The recorded value is the
`source_archive_sha256` of `CANDIDATE_CORES` in `tools/core_provenance.py`;
`docs/core-provenance.md` describes the same table.

### License

- The candidate archive's `LICENSE` is GPL-3.0 and its SHA-256 is
  `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986` - byte-identical to
  the pinned archive's `LICENSE` and to the copy in
  `tests/integration/patches/LICENSE`.
- `tools/dependencies.json` records `GPL-3.0 (upstream LICENSE; bundled dependencies
  retain their licenses)`. That string stays accurate; the archive bundles third-party
  libraries under `platforms/shared/dependencies/` (`minivorbis`, `miniz`, `json`, `qon`,
  `libchdr`, `zstd`, `lzma`, `glad`, `imgui`, `stb`, `mINI`) whose own licenses must be
  reviewed again on re-pin.
- This repository is MIT. The Geargrafx source, its patches and any patched-core
  binary are GPL-3.0, not MIT. A re-pin does not change that boundary.

### Build prerequisites (as read from the candidate archive)

- **libretro core** (the path this repository builds with `make setup`): `gcc`/`g++`,
  `make`, and the bundled codec/compression dependencies. No SDL3, display or
  RetroArch frontend is needed to build the `.so`. Upstream README:
  `sudo apt install build-essential` then `cd platforms/libretro && make`.
- **Desktop / MCP**: SDL3 plus OpenGL and the X11/Wayland development packages;
  CMake is used to build SDL3. This is the documented `--desktop` path in
  `docs/emulator-geargrafx.md` and was not exercised in this lane.
- `tools/setup.py` fetches into an external `TOOLS_DIR`, passes
  `GIT_VERSION=<revision>`, verifies the archive SHA-256 before extraction, and omits
  archive symlinks. The candidate archive contains 2 symlinks (`.agents/skills/*` agent
  metadata), the same kind of entry `docs/building.md` already notes for the pin.

What this does **not** establish: that the candidate builds, that its MCP surface is
compatible, that the pin patches apply, or any hardware/System Card behaviour. Those
are separate questions; the known set-reset and SCSI/Arcade measurements are recorded
in `docs/research/1237-geargrafx-set-reset-values-verification.md` and
`docs/research/1237-scsi-arcade-measurement.md`.

## 2. Pin-switch inventory

Conventions used below:

- **FORMAL** - the value is part of a gate, contract or identity check; it must be
  changed and re-verified with the pin.
- **DERIVED** - no literal; the code reads `tools/dependencies.json` or a module
  constant, so it follows automatically, but its gate must be re-run.
- **DECISION** - a conscious keep/change decision is required; a mechanical replace
  would be wrong.
- **HISTORICAL** - a record of a past run or measurement. Keep it as written; do not
  rewrite old evidence as if it had run on the new core.

All counts are at commit `db81a155` (PR #1242 HEAD) before any edit.

### A. Dependency record

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| A1 | `tools/dependencies.json` `geargrafx.revision` | `b49ae82a012eade566d72e9d61c9d95a5caa4da3` | FORMAL | `0a74ecf7398a798f8b426818518ef0147fc6eced` |
| A2 | `tools/dependencies.json` `geargrafx.url` | `https://codeload.github.com/drhelius/Geargrafx/tar.gz/b49ae82...` | FORMAL | candidate codeload URL (§1) |
| A3 | `tools/dependencies.json` `geargrafx.sha256` | `a80a3eae...4217f68` | FORMAL | `fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2` |
| A4 | `tools/dependencies.json` `geargrafx.license` | `GPL-3.0 (upstream LICENSE; bundled dependencies retain their licenses)` | FORMAL | keep the string; re-review bundled dependency licenses |
| A5 | `docs/building.md` (archive symlinks note) | "Geargrafx agent metadata only at this pin" | DECISION | re-state for the candidate (2 `.agents/skills` symlinks) |
| A6 | `tools/environment.py`, `tools/setup.py` | no literal; `dependency_dir()` and `GIT_VERSION` read the dependency record | DERIVED | none (cache directory name changes automatically) |

### B. Patch selection and naming

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| B1 | `tests/integration/patches/geargrafx-b49ae82-{st,block,irq-entry,stack-access}-*.patch` | 4 pin patches | FORMAL | the four candidate ports become the formal set (or new patches are authored) |
| B2 | `tests/integration/patches/geargrafx-0a74ecf-*.patch` | 4 candidate verification ports | DECISION | keep as the pin set, rename, or retire as historical |
| B3 | `tests/integration/geargrafx_st_write_guard.py:45` | `PATCH = .../geargrafx-b49ae82-st-write-guard.patch` | FORMAL | point at the pin's patch |
| B4 | `tests/integration/geargrafx_irq_entry_guard.py:46` | `.../geargrafx-b49ae82-irq-entry-guard.patch` | FORMAL | same |
| B5 | `tests/integration/geargrafx_stack_access_guard.py:53` | `.../geargrafx-b49ae82-stack-access-guard.patch` | FORMAL | same |
| B6 | `tests/integration/geargrafx_block_write_guard.py:66` | `.../geargrafx-b49ae82-block-write-guard.patch` | FORMAL | same |
| B7 | `tests/host/test_stack_access_guard.py`, `test_stack_mpr_buffer.py`, `test_stack_methods.py`, `test_stack_irq_timing.py`, `test_stack_s5.py`, `test_stack_s6.py` | read the pin patch text | FORMAL | update paths and any asserted hunk text |
| B8 | `tests/integration/patches/README.md` | pin line, archive digest, patch table, candidate-port section | FORMAL | rewrite for the new pin; the candidate section becomes the pin section |
| B9 | `tools/verify_build_diff.py:55` `FORBIDDEN_MARKERS` | includes `"geargrafx-b49ae82"` | DECISION | add the new patch-name marker (or generalise); do not drop the old one silently |
| B10 | `Makefile:152,158` | comments naming `b49ae82` | HISTORICAL | optional wording only; no gate |
| B11 | `tests/integration/patches/LICENSE` | GPL-3.0, `3972dc97...` | FORMAL | keep; identical upstream license |

Patch application evidence (dry run, `patch -p1 --batch --forward -F0 --dry-run`
against the extracted candidate tree; no file was written):

| Patch | Applies to candidate | Result |
| --- | --- | --- |
| `geargrafx-0a74ecf-st-write-guard.patch` | yes | exit 0 |
| `geargrafx-0a74ecf-block-write-guard.patch` | yes | exit 0 |
| `geargrafx-0a74ecf-irq-entry-guard.patch` | yes | exit 0 |
| `geargrafx-0a74ecf-stack-access-guard.patch` | yes | exit 0 |
| `geargrafx-b49ae82-st-write-guard.patch` | yes, with offsets | exit 0 |
| `geargrafx-b49ae82-irq-entry-guard.patch` | yes, with offsets | exit 0 |
| `geargrafx-b49ae82-block-write-guard.patch` | **no** | exit 1, 6/12 hunks failed |
| `geargrafx-b49ae82-stack-access-guard.patch` | **no** | exit 1, failed hunk |

This reproduces §6 of `docs/research/1237-geargrafx-set-reset-values-verification.md`:
two pin patches do not apply to the candidate, and the candidate ports do.

### C. Harness revision identity

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| C1 | `tools/g5_progress_model.py:75` `PINNED_GEARGRAFX` | `b49ae82...` | FORMAL | new pin (single literal consumed by 6 integration files via `G.PINNED_CORE_REVISION`) |
| C2 | `tools/block_device_predeny.py:26` `PINNED_REVISION` | `b49ae82...` | FORMAL | new pin |
| C3 | `tools/h45_unified_judge.py:26` `PINNED` | `b49ae82...` | FORMAL | new pin (it also compares the other modules' constants) |
| C4 | `tools/h45_preblock_gate.py:21` `PINNED_CORE_REVISION` | `b49ae82...` | FORMAL | new pin |
| C5 | `tools/jsr_observation.py:15` `PINNED_CORE_REVISION` | `b49ae82...` | FORMAL | new pin |
| C6 | `tools/cd_base_slot02_observation.py:77` `PINNED_CORE_REVISION` | `b49ae82...` | FORMAL | new pin |
| C7 | `tools/h45_realcore_verify.py:31` `PINNED` | `b49ae82...` | FORMAL | new pin |
| C8 | Integration harnesses with their own literal: `geargrafx_st_write_guard.py:44`, `st_boundary.py:74`, `irq_entry_guard.py:45`, `stack_access_guard.py:52`, `block_write_guard.py:65`, `block_preblock.py:50`, `block_midrefusal.py:48` | `b49ae82...` | FORMAL | new pin, or import the shared constant |
| C9 | 6 integration files using `G.PINNED_CORE_REVISION` | inherited | DERIVED | none; re-run |
| C10 | 9 integration files using `core_provenance.require_reported_revision`/`select_core` (`geargrafx_smoke`, `ex_binbcd`, `ex_rnd`, `bcdbin_conditions`, `ma_div16s`, `ma_div16u`, `ma_mul16u`, `ma_mul8s`, `ma_mul8u`) | default selection = pin | DERIVED | none; they will require the new pin and must be re-run |
| C11 | `tools/contracts.py:382` `PINNED_CORE_REVISION` | reads `dependencies.json` | DERIVED | none; evidence ledgers re-checked |
| C12 | `tools/measurement_evidence.py:24` `PINNED_CORE_REVISION` | reads `dependencies.json` | DERIVED | none; the review marker (E4) must be updated first |
| C13 | `tests/integration/test_getver_observation_real_core.py:33` | reads `dependencies.json` | DERIVED | none |
| C14 | Host assertions with a literal prefix: `test_g5_harness.py:79,643`, `test_block_device_predeny.py:51`, `test_720_mutation_gaps.py:40`, `test_cd_base_slot02_observation.py:19,222` | `startswith("b49ae82a")` / exact literal | FORMAL | new pin |
| C15 | Host fixture literals: `test_api_path_compare.py:28`, `test_probe_to_path.py:14`, `test_evidence_correspondence.py:28`, `test_cdreset_ledger_adjudication.py:43,63`, `test_api_entry_observer.py:1715`, `test_mcp_screenshot_gate_proposal.py:62`, `test_717_peek_failclosed.py:12`, `test_722_five_xfer.py:10`, `test_cd_read_link_v1.py:240`, `test_mcp_checkpoint.py:38` | pin in sample evidence/comments | DECISION | update only where the fixture models current identity; historical comments stay |
| C16 | `tests/integration/test_844_crshadow_connection.py:610` | pin literal | FORMAL | new pin |

### D. Core provenance candidate/pin state machine

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| D1 | `tools/core_provenance.py:87` `CANDIDATE_CORES["0a74ecf..."]` | label `1.8.10-31`, archive `fba332ad...` | DECISION | once it is the pin, remove it (or the candidate table would name the pin as a candidate); `select_core` already returns PIN mode for the pin |
| D2 | `tools/core_provenance.py:77` `AUXILIARY_CORES["76f526f6..."]` | `1.8.10` | DECISION | keep as a known non-pin core or remove; it can never be formal |
| D3 | `docs/core-provenance.md` candidate table and scope table | names `0a74ecf7...` as candidate | FORMAL | rewrite; the pin row moves to `b49ae82...` only if it stays a comparand |
| D4 | `tests/host/test_core_provenance.py:348-349` | `CANDIDATE_REVISION = next(iter(cp.CANDIDATE_CORES))` | FORMAL | fails if the table is emptied; update with D1 |
| D5 | `tools/core_provenance.py` docstring/comments ("1.8.10 today", "candidate") | stale after a pin move | HISTORICAL | update wording, not logic |
| D6 | `satisfies_candidate_gate()` / `CANDIDATE` scope | never formal | FORMAL | keep; a re-pin must not let a candidate satisfy a formal gate |

### E. Spec and contract ledgers

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| E1 | `spec/api_contracts.json` `sources` (16 pin references across `gear:src/huc6280.cpp`, `huc6280_opcodes_inline.h`, `huc6280.h`, `memory.cpp`, `cdrom.cpp`, `geargrafx_core.cpp`, `LICENSE`, `platforms/libretro/Makefile`, ...) | revision + blob URL + per-file SHA-256 | FORMAL | re-fetch each file at the new pin, recompute every SHA-256, update revision and URL; a changed file is a changed source claim |
| E2 | `spec/rom-contract.json` `sources` (12 references) | same shape | FORMAL | same per-file re-verification |
| E3 | `spec/abi1_reference_review.json:117` `core_revision` | `b49ae82...` | FORMAL | new pin; the review is a static audit and must be re-read |
| E4 | `spec/measurement_points.review.json` `core_revision` (+ `registry_sha256`) | `b49ae82...` | FORMAL | new pin; `measurement_evidence.check_pin_review()` fails closed if the marker is not re-reviewed |
| E5 | `spec/write_path_inventory.json:5` `pinned_core_revision` | `b49ae82...` | FORMAL | new pin and re-check the in-core write paths |
| E6 | `spec/hardware_observations.json` (Geargrafx `src/cdrom.cpp` source) | `b49ae82...` | FORMAL | new pin + per-file digest if recorded |
| E7 | `spec/dev_implementations.json:1169` note | "real-core PASS on pinned Geargrafx b49ae82..." | HISTORICAL | keep as a dated observation; do not rewrite as if measured on the new core |
| E8 | `docs/oss-audit-systemcard.md:89,144-152` | pin + upstream file digests | FORMAL | re-audit the listed files at the new pin |

### F. CI sharding and evidence provenance

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| F1 | `tools/ci_staging_shadow.py:78-82` `PINS["geargrafx"]` | `b49ae82...` | FORMAL | new pin |
| F2 | `tools/test_staging_map.json:88` | "Geargrafx b49ae82a (debugger build)" description | HISTORICAL | wording only; no gate |
| F3 | `tools/ci_sharding.py:259-260,915-917` | reads `dependencies.json`; compares smoke evidence `geargrafx_revision` with the pin | DERIVED | none; the smoke evidence must be regenerated on the new pin |
| F4 | `tools/evidence_provenance.py:90-91,274` | policy `geargrafx_revision`/`geargrafx_sha256` from `dependencies.json` | DERIVED | none; a new attestation must be produced at the new pin |
| F5 | `.github/workflows/*.yml` source-cache keys | `hashFiles('tools/dependencies.json', ...)` and `geargrafx-*.tar.gz` globs | DERIVED | none; the key changes with the dependency record and the glob has no pin literal |
| F6 | `tools/artifact_guard_run_allowlist.json` | step names only ("Prepare pinned tools from source") | HISTORICAL | none |
| F7 | `provenance/allowlist.tsv` / denylist | no Geargrafx entry | DECISION | re-check if a patch or archive content is ever staged (it must not be) |

### G. Documentation pin references

| # | Location | Current value | Status | Minimal change |
| --- | --- | --- | --- | --- |
| G1 | `docs/emulator-geargrafx.md` | "Tested pin", source URLs, capability table, manual procedure | FORMAL | rewrite for the new pin; re-derive the capability table from candidate sources |
| G2 | `docs/geargrafx-contract-evidence.md:57-59` | official revision + archive digest | FORMAL | new pin + digest |
| G3 | `docs/1145-cd-transfer-contract.md:42` | pin + archive digest | FORMAL | new pin + digest |
| G4 | `docs/cd-exec-contract-ledger.md:41` | G1 provenance row | FORMAL | new pin + digest |
| G5 | `docs/evidence/dev-callable-1e.md:51` | E16 pin record | FORMAL | new pin + digest, or mark the old record historical |
| G6 | `docs/cdseek-device-observation.md` | pin-named `TOOLS_DIR` commands and `.verified-archive-sha256` checks (lines 95, 133, 165, 178, 260, 304, 333) | FORMAL | update the commands; the measured results at the old pin stay historical |
| G7 | `docs/system-card-rom.md`, `docs/api-stub-scaffold.md`, `docs/cd-reset-contract.md`, `docs/367-block-transfer-audit.md`, `docs/473-stack-safety-mechanism-comparison.md`, `docs/716-adt-wiring-halt-design.md`, `docs/723-coldwarm-observer.md` | source links/claims at the pin | DECISION | update current-state claims; keep measured statements attributed to the old pin |
| G8 | `docs/research/1237-geargrafx-set-reset-values-verification.md`, `docs/research/1237-scsi-arcade-measurement.md`, `docs/research/geargrafx-1810-ab-2026-12-14.md` | candidate/pin comparands and measurements | HISTORICAL | keep; update their status line if the pin moves |
| G9 | Remaining docs: 148 files contain `b49ae82` (283 occurrences; the full 40-hex SHA appears 114 times in 70 files) | mixed current/historical | DECISION | classify per file; do not bulk-replace |

Grep-replace hazard: several documents contain abbreviated or typo'd pin strings
(for example `docs/723-coldwarm-observer.md:55` has `b49ae82a012ede566...`, which is
missing a character). A mechanical replacement would either miss them or corrupt them;
each reference must be read.

### H. Rollback

The current rollback record (also in §8 of the set-reset document) is:

- revision `b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- codeload URL `https://codeload.github.com/drhelius/Geargrafx/tar.gz/b49ae82a012eade566d72e9d61c9d95a5caa4da3`
- sha256 `a80a3eae26a8efcd994350e84bbe73c975e406ced41f8f2404c88b00d4217f68`
- license `GPL-3.0 (upstream LICENSE; bundled dependencies retain their licenses)`

| # | Item | Rollback action |
| --- | --- | --- |
| H1 | `tools/dependencies.json` | restore the four fields above |
| H2 | External `TOOLS_DIR` | remove the candidate-named `geargrafx-<sha>[-debugger|-desktop]` trees, the cached `geargrafx-<sha>.tar.gz` and their `.verified-archive-sha256` / `.core-provenance.json` / `.source-integrity.json` stamps; the old pin-named trees remain valid |
| H3 | Patches and harness constants (B, C) | restore the pin patch names and `PINNED_*` literals |
| H4 | Spec ledgers (E) | restore the pin revision/URL/digests and the review markers |
| H5 | `core_provenance` tables (D) | restore the `CANDIDATE_CORES` entry and auxiliary table |
| H6 | Docs (G) | restore the pin references; historical records need no change |
| H7 | CI source cache (F5) | nothing to do; the key is derived from `dependencies.json`, so the old key becomes reachable again when the record is restored |

Because the re-pin would be ordinary commits on a branch, rollback is `git revert`
of those commits - not reset, amend, rebase or force-push - and never a change to
`main` or another worktree.

## 3. What this lane did not do

- No pin change, no patch re-selection, no harness-constant change, no spec edit.
- No build or real-core run at the candidate (the earlier #1237 documents record
  the builds that were done).
- No `./rom/`, commercial media, firmware, save or secret.

## 4. Remaining blockers for a safe re-pin

1. Two pin patches do not apply to the candidate (B); the candidate ports do, but
   selecting them is a revision-identity change that also touches B3-B8.
2. Every FORMAL harness constant and its recorded expectations need a candidate
   baseline (C, D).
3. `spec/api_contracts.json` and `spec/rom-contract.json` need per-file SHA-256
   re-verification at the new pin, not just a revision string swap (E1, E2).
4. The measurement review marker must be re-reviewed before `measurement_evidence`
   accepts the new pin (E4).
5. Required CI and the full integration shards must be re-run and the evidence
   regenerated; the old evidence is historical (F3, F4).

## 5. Reproduction (all time-bounded)

```sh
# archive provenance
timeout 300 curl -fsSL -o /tmp/round9/geargrafx-0a74ecf.tar.gz \
  https://codeload.github.com/drhelius/Geargrafx/tar.gz/0a74ecf7398a798f8b426818518ef0147fc6eced
timeout 120 sha256sum /tmp/round9/geargrafx-0a74ecf.tar.gz

# license identity
mkdir -p /tmp/round9/gg-src
timeout 120 tar -xzf /tmp/round9/geargrafx-0a74ecf.tar.gz -C /tmp/round9/gg-src --strip-components=1
timeout 60 sha256sum /tmp/round9/gg-src/LICENSE tests/integration/patches/LICENSE

# patch applicability (dry run only, no writes)
cd /tmp/round9/gg-src
for p in <repo>/tests/integration/patches/geargrafx-*.patch; do
  timeout 60 patch -p1 --batch --forward -F0 --dry-run -i "$p"; echo "$p exit=$?"
done

# inventory counts
grep -rl b49ae82 --exclude-dir=.git docs | wc -l
grep -rl b49ae82 --exclude-dir=.git tests | wc -l
```

## 6. Post-switch record (new pin)

This section is the **new-pin** record of the Issue #1237 re-pin. It is separate
from every `b49ae82` measurement above; none of those is re-labelled here.

Pin identity: `0a74ecf7398a798f8b426818518ef0147fc6eced` (`1.8.10-31-g0a74ecf`),
codeload URL `https://codeload.github.com/drhelius/Geargrafx/tar.gz/0a74ecf7398a798f8b426818518ef0147fc6eced`,
archive SHA-256 `fba332ad5cb37362d5936dd3100a774c0b839b672da06aa8e283d5c5250414d2`
(MATCH: recomputed over the downloaded archive; the same value is recorded in
`tools/dependencies.json`).

Per-file source digests re-verified **at this pin** against the digest-checked
archive (each value below was recomputed from the archive bytes):

| Contract | Entries checked | Result |
| --- | --- | --- |
| `spec/api_contracts.json` | `src/huc6280.cpp`, `src/huc6280_opcodes_inline.h`, `src/huc6280.h`, `src/memory.cpp`, `src/cdrom.cpp`, `src/geargrafx_core.cpp`, `LICENSE`, `platforms/libretro/Makefile` | 8/8 MATCH |
| `spec/rom-contract.json` | `src/media.cpp`, `src/memory.cpp`, `src/memory_inline.h`, `src/huc6280.cpp`, `src/defines.h`, `platforms/libretro/Makefile` | 6/6 MATCH |

Round-9 pin regression, as recorded by the pin-switch commit
`91d3f01fd8c59fbd07682aef32cacbe365b536c8`: `make check` PASS, `make test`
9694 tests OK, `make integration` PASS, `make dev-boot-internal-integration`
PASS, the patched `st-write-guard`, `block-write-guard` and
`stack-access-guard` suites PASS; `irq-entry-guard` is BLOCKED by design (no
libretro driver).

Review reference: PR #1242 / Issue #1237.

What this record does **not** establish, and how each site was treated:

| Site | Class | Treatment |
| --- | --- | --- |
| `spec/api_contracts.json`, `spec/rom-contract.json` source entries | Re-verified at the new pin | Updated to the new revision, URL and per-file digest (table above). |
| `tools/dependencies.json` | Current dependency setting | New revision, URL and digest; license text kept. |
| `docs/emulator-geargrafx.md` tested pin and source links | Current dependency setting | New pin and links; the source review is attributed to `b49ae82` and the candidate review to this pin. |
| `docs/proposal/mcp-screenshot-gate.md` pin reference | Current dependency setting | New pin (it cites `tools/dependencies.json`). |
| `docs/core-provenance.md` candidate table | Current state | `CANDIDATE_CORES` is empty because a pin is never also a candidate. |
| `docs/evidence/dev-callable-1e.md` E16 | Past evidence table | Restored to `b49ae82` and its archive digest, marked as the value at that time. |
| `docs/geargrafx-contract-evidence.md` measurement scope | Past measurement evidence | Restored to `b49ae82` and its digest; the measurements were not re-run at the new pin. |
| `docs/cd-exec-contract-ledger.md` G1 | Past investigation source | Restored to `b49ae82` (the archive the negative search ran on). |
| `spec/abi1_reference_review.json` `method.core_revision` | Past review record | Restored to `b49ae82`; the static audit was not re-read at the new pin. |
| `spec/measurement_points.review.json` | Past review record | `core_revision`/`reviewed_in_pr` restored (`b49ae82`/371); the current pin is carried by an explicit `pin_reuse` record, which is not a review and never makes an old-pin execution record acceptable. |
| `spec/hardware_observations.json` source revision | Past observation | Restored to `b49ae82`; `src/cdrom.cpp` register `$04` handling is unchanged between the pins (the only `cdrom.cpp` diff is save-state version handling), so the fact is reused with that rationale, not re-measured. |
| `spec/write_path_inventory.json` | Current contract + past row evidence | `pinned_core_revision` stays the pin; `row_evidence_revision` keeps `b49ae82` with status `NOT_REDERIVED_AFTER_REPIN`. The rows were not re-derived at the new pin and every row stays BLOCKED. |
