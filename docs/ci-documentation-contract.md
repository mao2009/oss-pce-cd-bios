# Documentation contract analysis (non-required)

Issue #1239. This page records the pinned `documentation-analyzer` revision,
what the tool actually enforces, the minimal contract choices in
[`documentation.contract.json`](../documentation.contract.json), and the current
diagnostic classification. The workflow
[`.github/workflows/documentation-contract.yml`](../.github/workflows/documentation-contract.yml)
is **non-required**: it is informational only and never gates a merge.
Promotion to Required CI needs Owner approval.

## Pinned analyzer

- Upstream: <https://github.com/mao2009/documentation-analyzer-rs> (MIT).
- Pinned full SHA: `05576acb7798c5bb6615ec6aeeb4db8ff6013e72`
  (upstream `main` at pin time; `Cargo.lock` present).
- Locked build: `git fetch` the pin, verify
  `git rev-parse HEAD` equals the pin, then
  `cargo build --locked --release --manifest-path analyzer-src/Cargo.toml`.
  The binary is `target/release/documentation-analyzer` (Rust 1.85+).
- Exit codes: `0` pass, `1` rule violations, `2` configuration/analysis error.
  The workflow delegates the exit-code decision to the reviewed helper
  `tools/doc_contract_ci.py` (see below), so an execution error is never
  reported as success.

## Implemented rules observed at the pin

Exercised against synthetic negative fixtures (separate fixture repository,
two-commit diffs with a trusted base contract):

- Structure/metadata: DOC002 (missing/duplicate section), DOC003 (empty
  section), DOC004 (filename), DOC006 (missing metadata), DOC007 (invalid
  metadata value), DOC008 (duplicate id), DOC009 (broken local link/anchor),
  DOC010 (unclassified document), DOC011 (banned placeholder), DOC012 (section
  order).
- Diff obligations: DOC101 (missing required document), DOC102 (missing
  required update / whitespace-only satisfying edit), DOC103 (accepted ADR body
  modified), DOC104 (invalid status transition), DOC105 (superseded ADR without
  successor), DOC106 (unknown successor), DOC107 (link to retired ADR), DOC108
  (classified document deleted).
- Trusted-contract/evasion: DOC201 (document type removed), DOC202 (contract
  relaxation), DOC203 (new exclude), DOC205 (new exception), DOC206 (protected
  path touched without trusted-contract verification, or protection removed).
- Freshness/scale: DOC302 (value assertion mismatch), DOC303 (orphan document),
  DOC401 (over-documentation size guard).

Declared but **not emitted** at this pin (do not design a contract around them):
DOC001 (required document list), DOC005 (placement), DOC204 (baseline file
protection). DOC301 is partial: only its link/anchor half is enforced, as DOC009.

The analyzer validates the contract itself (`validate-contract`), including
cross-references such as a `changeRequirements` entry naming an unknown document
type, and exits 2 on an inconsistent contract.

## Contract choices

The contract is intentionally minimal; it does not restate checks already
covered by `make check` and the project gates.

- `readme` (README.md) requires the stable navigation sections
  `At a glance`, `Architecture`, `Quick start`, `Explore the docs`.
  `readme-ja` covers `readme.jp.md` with no required sections because its
  headings are Japanese.
- `status` (docs/status.md) requires `Distinct status metrics (this revision)`,
  `Current blockers`, and `History`.
- `doc` (`docs/**/*.md`) is a catch-all with no required sections: it enables
  local link checking (DOC009) and DOC010 coverage for every document without
  imposing a foreign section shape. `bannedPlaceholders: []` disables the
  placeholder rule because long-lived ledgers intentionally quote `TODO`/`TBD`
  markers from upstream sources; a placeholder gate would be noise, not signal.
- No metadata rules: this repository's documents do not use YAML front matter,
  so `requiredMetadata`/`allowedStatuses` would have nothing to check.
- No ADR rules: this repository has no ADR directory or status lifecycle.
  ADR-shaped rules (DOC103-DOC107) are therefore unused here.
- `changeRequirements`: a modification of `spec/dev_implementations.json`
  requires `docs/status.md` to be added or modified (DOC101, or DOC102 when the
  doc edit is whitespace-only).
- `protected`: `documentation.contract.json` only. Any change to the contract
  is surfaced (DOC206) and, when a merge-base contract is supplied, relaxation
  is checked with DOC201/DOC202/DOC203/DOC205. The repository's other safety
  inputs (`spec/*.json`, workflows) are already covered by the existing
  fail-closed gates; duplicating them here would only add noise.
- `overDocumentation`: 256 KiB per document, 80 sections, at most 10 added
  documents, restricted to the declared document types. Current maximums are
  about 95 KiB and 54 headings, so this bounds future growth without flagging
  existing documents.
- `valueAssertions` (DOC302): the README counts
  `N of 81 project-defined DEV routines` and
  `Reference-BIOS ABI verification: N of 81` are compared with
  `spec/abi1_reference_review.json` (`/summary/dev_rom_implemented_apis`,
  `/summary/reference_abi_verified`). Both assertions were verified to match the
  current README text (a deliberately wrong source pointer produces DOC302).
  Counts that appear in dated historical snapshots are deliberately not asserted:
  one document mixes historical and live values, so a whole-document regex would
  false-positive. Inline-code claims are invisible to DOC302 by design; a
  `release_eligible=false` assertion was tried and dropped because every claim
  is inside backticks or code fences.
- No `freshness.orphanDocuments`: most of `docs/` is intentionally unlinked from
  an entry point; enabling it would report hundreds of non-defects.

## Current diagnostics on this tree

Command: `documentation-analyzer check --root . --contract documentation.contract.json --format json`
(single run over the `docs/` tree, 294 Markdown files, plus `README.md` and `readme.jp.md`). Runtime: **0.08-0.11 s**, about 14 MB RSS.
Exit code 1 (4 diagnostics):

| ID | Count | Classification |
| --- | --- | --- |
| DOC002 | 3 | False positive (tool section model): repeated subsection names under different parents in `docs/blackbox-investigation-execution-path.md`, `docs/blackbox-wave1-research.md`, `docs/research/ex-getfnt-font-candidates.md`. |
| DOC009 | 1 | Pre-existing real defect: `docs/cd-read-contract.md` links the anchor `abi-contracts.md#cd_read--slot-03-candidate-e009`, which does not exist in `docs/abi-contracts.md`. |

No new violation is introduced by this change. The DOC002 cases are a known
limit of the flat section model (same class as its container-heading behavior);
they are documented here rather than suppressed by contract exceptions.

## Exit-code handling

The workflow shell does not read the analyzer status itself: the repository
artifact guard refuses `$?` (it reads as a glob beside a variable) and array
expansions in `run:` text, and working around that with obfuscation would defeat
the guard. Instead, `tools/doc_contract_ci.py` runs the analyzer with
`subprocess`, keeps the real return code, and branches explicitly:

| Analyzer exit | Condition | Result |
| --- | --- | --- |
| `0` | no diagnostics | success |
| `1` | stdout is a JSON array | informational (non-blocking) |
| `1` | stdout missing, not JSON, or not an array | job failure |
| `2` | configuration/analysis error | job failure |
| other | abnormal termination | job failure |

Exit 1 is therefore informational only with a diagnostics array; a broken run
that leaves no array fails the job. The helper writes analyzer stdout to
`$RUNNER_TEMP/diagnostics.json`, passes stderr through, and appends the step
summary to `GITHUB_STEP_SUMMARY`.

Known limitation (Issue #1245): the pinned analyzer reports some execution
problems as exit 1 diagnostics rather than exit 2. `DOC102` covers git
failures and unreadable obligation content, so an unresolvable `--base` commit
is classified as informational here. Distinguishing those from real rule
violations needs an analyzer-side change and is tracked in #1245.

## Non-required CI behavior

- Triggers: `pull_request` and `workflow_dispatch` only.
- Non-required means it is not a protected-branch status check; the workflow
  is not listed in the merge requirements, so a red job never blocks a merge.
  It does not suppress failures: diagnostics (exit 1 with an array) are
  summarized as informational, while an execution error (exit 2 or any other
  code, or exit 1 without an array) fails the job.
- Base: `git merge-base` of the PR base branch and HEAD, with `fetch-depth: 0`.
- Trusted contract: `git show <base>:documentation.contract.json` is passed as
  `--trusted-contract`. When the base has no contract (this introducing PR),
  the workflow prints a warning and runs candidate-only; that bootstrap run
  reports DOC206 for `documentation.contract.json` itself because no trusted
  copy exists yet. Later PRs compare against the merge-base contract.
- Diagnostics are summarized in the job summary; exit 2 fails the job.

## Removal or disable

- Disable: delete `.github/workflows/documentation-contract.yml` (or remove its
  triggers). Nothing else depends on it, and no required check references it.
- Remove fully: also delete `documentation.contract.json` and this page. No
  product, ABI, safety gate, or release gate is affected.

## Follow-ups

- Fix the stale anchor in `docs/cd-read-contract.md` (separate change).
- DOC002 duplicate-section handling (and container-heading DOC003 behavior) is
  an upstream tool limitation; revisit after an upstream fix.
- Promotion to Required CI is out of scope and needs Owner approval.
