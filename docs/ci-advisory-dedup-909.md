# Advisory L3 execution-set ledger (Issue #909 follow-up)

> **Scope:** ledger + docs only. No `.github/workflows`, `tools/`,
> `Makefile`, test-body, Required-Check, or release-gate changes in this
> lane. No `./rom` access, enumeration, or re-check (prohibited).
> **Base:** origin/main `8647444`. **Branch:**
> `agent/rec-a12-909-advisory-dedup`. **Worktree:**
> an isolated local worktree (path omitted).
> The project is not yet a compatible System Card BIOS; nothing in this
> ledger implies otherwise.

## 1. What already shipped (merged, not re-argued here)

The advisory duplication cut itself merged via #910 (merge `c8ad540`,
on top of #909 commits `557a3c7` advisory skip + conditional fixture
prep, `f9f23bd` SHA-consistency, `3861a8b` subset analysis, tightened
back to canonical-only by #910 R1 hardening `2621eab`). This ledger
records the resulting execution-set basis; it does not widen the skip.

- Skip: a normal non-Draft PR auto event (`opened`/`synchronize`/
  `reopened`, draft false, no blocking/escalating labels) whose
  effective plan is the **normalized canonical full-8 advisory L3 set**
  on a SHA-consistent plan (fingerprint head == plan-job checkout SHA,
  fingerprint base == event base, merge-identity binding) with a clean
  basis (no malformed/unknown/sweep/orphan fallback) resolves to
  `should_execute = 0`. The execute job then skips at the job boundary
  (`if: needs.plan.outputs.should_execute != '0'`); any other value
  RUNS into the fail-closed first step, which FAILs loudly instead of a
  silent neutral SKIP.
- The skip claims **no verdict**: the reason cites the
  Required-superset-on-same-SHA basis and never GREEN/full/verified.
  Advisory output is never Required evidence.
- Fixture prep is conditional (`setup` unconditional after handoff
  validation; `build`/`dev-rom` only when a selected command consumes
  the smoke/bios-dev tree). Bare selector scripts normalize through
  their covering make target or fall back to full L3 (orphan).

Pointers (not duplicated here, to avoid rot): the skip predicate and
blocker names live in `tools/ci_staging_floor.py`
(`decide_skip`/`skip_blockers`/`CANONICAL_L3_ARGVS`); the prep table and
bare-script coverage live in `tools/ci_staging_prep.py`
(`prep_for`/`RECIPE_COVERAGE`); the shared argv contract lives in
`tools/ci_staging_commands.py`. Decision-table and wiring pins live in
`tests/host/test_ci_staging_dev.py` (203 tests at this base):
`SkipDecisionTests` C1-C16, `R1CanonicalSkipTests` (subsets and
extra-target sets RUN), `SkipBlockersTests` + R6 blocker diagnostics,
`R2MergeBindingTests`/`R6MergeBindingTests`/`R7MergeBindingTests`,
`R5StrictLabelsTests`/`R5ExecuteGateTests`/`R5MergeIdentityTests`,
`PrepStagingTests` P1-P8, `PrepDevTableTests` R4,
`PrepSetupExhaustiveTests` R6-2, `BareScriptRenderTests`,
`WorkflowSkipPrepWiringTests`, `ExecutorHandoffTests`,
`ValidateOnlyStrictTests`.

## 2. Execution-set ledger: advisory 8 vs Required workers

Required side (`.github/workflows/ci.yml`, unchanged): `scope` and
`provenance` gates first; then workers `host-tests` (`run-host`),
`integration-direct` (`run-direct`), `static-release` (`run-static`),
`real-core-shard-0..3` (`run-shard rc-0..rc-3`) via
`tools/ci_sharding.py`; aggregate `verify-full`; gates `verify` and
`guard-verify` keep their names. Every Required worker runs
`make setup` (pinned tools from source) and `make build` before its
evidence step. Required checks run UNCONDITIONALLY on every PR event.

Advisory canonical 8 (`FULL_L3_SEQUENCE` in
`tools/test_staging_select.py`):

| # | Advisory target | Required coverage (this base) | Basis strength |
|---|---|---|---|
| 1 | `build` | `make build` runs in every Required worker before its evidence step (`ci.yml`) | STRONG (verbatim step) |
| 2 | `test` | `host-tests` runs `run-host`: same host suite, same test IDs (ci.yml worker comment) | STRONG (structural, cited in workflow) |
| 3 | `test-real-core` | `real-core-shard-0..3` run `run-shard` over the same real-core matrix, distributed (ci.yml worker comment; manifest parity enforced by `ci_sharding` manifest checks) | STRONG (structural) |
| 4 | `check` | `static-release` runs `run-static` unit `static:check` = verbatim `["make", "check"]` (`STATIC_MAKE_TARGETS`) | STRONG (verbatim argv) |
| 5 | `verify-build-diff` | `make check` recipe includes `tools/verify_build_diff.py`; `static:release` runs `build.py --verify`; `verify-full` runs `build.py --verify` on the handoff ROM. Nuance: advisory runs the tool twice (plain + `--report`); Required runs it once inside `check` plus the `--verify` gate. Same tool, stricter gate context; the `--report` rendering itself is not re-run in Required. | PARTIAL (noted, same tool) |
| 6 | `rom-provenance` | `static:repro` runs `rom_provenance.py --reproduce smoke` + byte-compare + `--rom/--manifest`; `verify-full` re-runs `--rom/--manifest` on the handoff pair | STRONG (same tool + args) |
| 7 | `dev-integration` | No Required worker runs `make dev-integration` verbatim (`run-direct` covers the `make integration` smoke units; shards cover `tests/integration/test_*.py` modules; the `geargrafx_dev_*.py`/`geargrafx_api.py --rom bios-dev` invocations run only in the advisory domain at this base) | WEAK — rests on the merged #910 audit note, not re-proven in this lane; see §4 residual risks |
| 8 | `dev-release-gate-blocked` | No Required worker runs it verbatim; the refusal it asserts (`build_rom --release-gate` exits 3 `BLOCKED:`) is pinned at unit level inside the Required host suite (`test_725*`, `test_api_release_gate*` run via `run-host`), not as the make target | PARTIAL — assertion content covered as host unit tests; the target wrapper itself is advisory-only |

Rows 7-8 are recorded as-is: the skip basis for the canonical 8 as a
whole was reviewed and merged under #910 (see the `CANONICAL_L3_ARGVS`
audit comment in `tools/ci_staging_floor.py`). This ledger does not
re-prove them and does not extend the skip to any other set. Any future
proposal to skip a set containing rows 7-8 on a narrower basis, or to
skip non-canonical sets, must first promote rows 7-8 to STRONG with
command-level evidence; until then the canonical-only gate stays.

## 3. What this ledger does NOT claim (pending, needs real CI runs)

- **Wall time / runner-minutes savings: UNMEASURED in this lane.** No
  CI runs were launched from an isolated local worktree; no before/after numbers are
  claimed and no estimate is presented as a result. A future measurement
  needs same-SHA pairs (a skipped advisory run plus its Required run,
  with SHA/run ID/run attempt recorded per step, e.g. against the prior
  27-minute in-progress observation on run `46267741231` cited in #909 —
  context only, not a result). Runner queue/wait time is out of scope
  for the evidence files.
- **No equivalence proof beyond the table above.** Rows marked PARTIAL
  or WEAK are explicit residual risks, not acceptances.
- **No Required, guard, or release-gate change.** `verify` /
  `guard-verify` names, the ruleset (see #440, separate lane), the
  `make release` BLOCKED contract, and `tools/failclosed_gate.py` are
  untouched; `git status` in this lane shows only this new doc.

## 4. Residual risks and rollback

- The skip reason never claims a verdict; a skipped advisory run must
  not be read as GREEN, full, or a Required substitute (enforced by the
  reason text, pinned in `SkipDecisionTests`).
- Rows 7-8 (§2) ride on the merged #910 audit, not on command-level
  Required parity re-proven here.
- Rollback: this doc needs none. For the shipped behavior, rollback is
  advisory-safe at any time (force RUN by refusing the clean basis, or
  revert the floor change); the staging workflow is non-required, so a
  rollback or a floor regression can never block a merge — the Required
  workers run unconditionally either way.

## 5. Validation in this lane (docs-only)

- `python3 -m unittest tests.host.test_ci_staging_dev` — 203 tests,
  PASS at this base (re-ran locally on the same base; no code touched).
- `git diff --check` — clean (this lane adds one untracked doc; no
  tracked file modified).
- actionlint: not applicable (no workflow file touched).
- Full `make test` / `make test-real-core`: NOT RUN (toolchain build
  out of scope for a docs-only lane; Required CI covers the base).
