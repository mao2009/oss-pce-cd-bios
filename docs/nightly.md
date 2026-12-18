# Change-aware Nightly fixture builds

The workflow [nightly.yml](../.github/workflows/nightly.yml) schedules daily at
`0 18 * * *` UTC (03:00 JST next day) and supports `workflow_dispatch`.
GitHub runs schedules from the default branch. This workflow is on `main`
and uses `main` as its only build target; scheduled runs may be delayed.

## Decision and trusted baseline

The plan job checks out main, obtains its exact HEAD, and looks for the newest
nonexpired `nightly-success-state` artifact using the paginated Actions API.
It verifies that the artifact's owning Nightly run completed **successfully**,
ran the expected workflow on main, and contains the current `hucard-bootstrap-v1`
state schema, complete source/ROM hashes and fixture status. The state's source
SHA must match the owning workflow's HEAD. Failed/cancelled/running runs never
count, even if a candidate
marker was uploaded before a later failure. A successful skip has no marker and
therefore cannot replace the last actual successful build baseline.

| Situation | Action |
| --- | --- |
| No compatible successful baseline / initial run | Build and test |
| Current main SHA equals successful built SHA | Skip build/test/upload |
| Main SHA differs, including documentation-only changes | Build and test |
| A newer run failed at a changed SHA | Ignore failed marker; retry because last successful built SHA differs |
| Expired/download-unavailable/legacy state | Conservatively build |
| History rewritten but SHA differs | Build; no ancestry assumptions |
| Actions API failure | Planning fails visibly; never silently mark unchanged |

Both scheduled and manual invocations follow this comparison; there is no force
input. The build job checks out the exact SHA selected by planning, preventing
main advancement during the run from changing the artifact source. It runs the
same pinned setup, build, host/Geargrafx tests, static checks and output checks as
CI. Permissions are read-only contents plus read-only Actions in planning.
Concurrency serializes Nightly runs without cancelling an in-progress build.

Artifact download failure, missing state files, corrupt JSON, incomplete records
or invalid schemas cause a search for the next older trustworthy baseline; if
none exists, rebuild. Metadata API errors are distinct from absent artifacts:
transient HTTP 429/5xx or timeout/reset errors retry up to three attempts with
1/2-second delays, then planning fails as **indeterminate**, emitting no skip.
Permanent API errors and invalid API responses fail explicitly as well.

## Artifacts and status

Successful builds upload `nightly-smoke-not-bios-<source SHA>` (14 days) with the
original **8192-byte headerless HuCARD fixture**, manifest, map/labels and real
Geargrafx evidence. `nightly-success-state` (90 days) records main SHA, schema and
ROM SHA-256; it is accepted only if the whole owning run concludes success.
The record step refuses mismatched source SHA or dirty tracked/untracked source.
No tag, release or complete BIOS claim is created. CD boot and APIs remain absent.

After retention expiry, unchanged main may rebuild to reestablish a baseline.
GitHub may delay scheduled execution. A daily planning job still runs on skipped
days; skipping avoids tool setup, compilation, tests and artifacts.

## Migration and validation

Historical note: a previous workflow used the `feat/100-api-stub-table`
fallback and ignored docs-only changes. Current main uses exact main SHA;
docs-only commits also cause rebuilds. The 81-slot DEV scaffold is already
on main, but Nightly's success criteria and artifacts are **HuCARD-only**.

`tests/host/test_nightly.py` covers first/changed/identical SHA, expired/absent/
unavailable/corrupt artifacts, incomplete and invalid states, other branches,
failed/current/running workflows, owning SHA validation, paginated success
selection, metadata outages/retry exhaustion and manual/scheduled equivalence. API fixtures
are planner unit tests, not evidence of a live scheduled run. `make check` validates
workflow syntax, schema and expressions using pinned actionlint. Inspect the
live Actions decision summary after merging for the first-build and unchanged-SHA
skip scenarios.

## BIOS DEV Nightly (separate, experimental)

[nightly-bios.yml](../.github/workflows/nightly-bios.yml) is a second,
independent daily workflow (03:00 JST, `workflow_dispatch` allowed, main
only). A dispatch from another branch or a tag is refused, and the run pins
the exact event SHA (`github.sha`) for plan, build and state instead of
re-reading a moving main. It shares no concurrency group, success-state
artifact, schema or workflow path with the HuCARD fixture Nightly above.

- **Targets.** The default DEV ROM (`dev-multibank`) is built, verified and
  published. The `multibank-experimental` image is built, verified and its
  SHA-256 is recorded in the state, but it is not published because no public
  upload contract approves it.
- **Verification.** For the exact selected SHA, the plan reads main's live
  ruleset required contexts and verifies the completed-success jobs of main
  push runs. Contexts produced only by pull-request workflows (for example the
  real-core harness) are recorded as not applicable to a main push; a context
  defined by a main push workflow must exist and succeed. Pending, failed,
  cancelled, missing, other-SHA or API-indeterminate results stop the run
  before publication. Then: pinned setup, source inventory, debug/release byte
  identity, `tools/rom_provenance.py --reproduce dev` plus a record check for
  the experimental manifest, `make check`, and the real release gate, which
  must still exit 3 with `BLOCKED:`. The state records ABI `UNVERIFIED`,
  `release_eligible=false`, the blocked reference-JSR/release gates, audit hashes of
  the safety ledgers, and the fact that no approved ROM pin names a DEV ROM.
- **Change detection.** The plan job reads only `nightly-bios-success-state`
  markers owned by a successful `nightly-bios.yml` run on main, and accepts a
  state only when its schema, profiles, publication split and safety fields
  are valid. It also requires the unexpired `nightly-bios-dev-<sha>` artifact
  to exist and belong to that same owning run. The same exact main SHA skips
  only under all of those conditions; expired, deleted or foreign-run ROM
  artifacts rebuild even at the same SHA. Malformed or unavailable API data
  never skips.
- **Artifacts.** `nightly-bios-dev-<sha>` (14 days) contains the published
  default DEV ROM, its manifest/map/labels, `README.txt`, `SHA256SUMS` and the
  state; `nightly-bios-success-state` (90 days) is the baseline marker. No tag
  or GitHub Release is created.

It does not rerun the host or real-core suites: the exact main SHA is already
covered by Required CI and `api-source.yml`, and this Nightly verifies only
build structure, provenance, static contracts and the release gate. Its
artifact is not behavioural, ABI or compatibility evidence.

Host fixtures cover the planner and state validation. The live cron, real
token permissions, retention expiry and concurrency behaviour can only be
confirmed in Actions after merge; a passing host test is not evidence of a
live scheduled run.
