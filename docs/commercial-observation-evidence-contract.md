# Commercial-observation public-evidence contract and sanitizer refusal boundary (follow-up of #893)

Docs-only. No BIOS implementation, behavior, or gate change. Not a compatible
System Card BIOS. Geargrafx observations are not proof of physical hardware
behavior.

- Parent: #635 / #802. Source: PR #893 (`docs/g5-commercial-three-media-baseline.md`).
- This issue: #894. This branch: one issue = one branch = one PR. No merge
  without owner approval. Refs #894 (does not close it by merge alone).
- `./rom/` is never accessed by this change (no listing, no read, no stat).
  No proprietary bytes are published or quoted here (none were available).

## 1. Purpose and non-goals

This document fixes the publish/private boundary that #893 left as follow-up
work: the in-repo public JSON write was refused fail-closed by the existing
sanitizer, and that refusal was respected without bypass. This document:

- states what may be published versus what must stay private;
- pins the refusal boundary to the actual code and existing tests;
- states the no-bypass rule and the private-evidence preservation rule.

Non-goals (out of scope for this docs-only change): BIOS API implementation,
commercial re-observation, reference-BIOS execution, `#84` / `#39` / `#11`
contract investigation, any expansion of the publishable set, any guard or
workflow edit, any private-log migration. Any new publishable field needs an
owner decision first and stays private until then.

## 2. Normative references (code is authoritative)

- Policy: `docs/provenance.md` (permit/audit-record/guard layers),
  `CONTRIBUTING.md` (private-input and publish-only-sanitized-evidence rules),
  `AGENTS.md` (local-media rules, evidence categories, fingerprint rule).
- Sanitizer (authoritative): `tools/g5_progress_model.py::sanitize_for_public`
  with `PUBLIC_EVIDENCE_ALLOW_KEYS`, `_SAFE_EXACT_KEYS`,
  `_PRIVATE_KEY_SUBSTRINGS`, `_PRIVATE_VALUE_RES`, `_SHA64_TOKEN_RE`, and
  `_REVISION_VALUE_ALLOW_KEYS`; deep check via `_sanitize_recursive`.
- Enforcement points: `tools/g5_harness.py::finish` (post-commercial in-repo
  output must pass `sanitize_for_public`, otherwise return 3 and write
  nothing) and the commercial outside-repo path in
  `tests/integration/geargrafx_api_entry.py::validate_commercial_output` /
  `::save_commercial_evidence` (dedicated private parent, fail-closed).
- Design summaries (non-normative): `docs/g5-harness-design.md` § Evidence
  and pins, `docs/g5-commercial-three-media-baseline.md` §§ 3–4 and 7–9,
  `docs/abi-evidence-classification.md` § 2.3 note on publication.
- Tests (boundary proof): `tests/host/test_g5_harness.py` sanitizer cases,
  `tests/host/test_api_entry_observer.py` commercial-path cases,
  `tests/host/test_provenance_guard.py`, `tests/host/test_artifact_guard.py`.

Where this document and code disagree, code plus owner decision govern, and
this document must be corrected.

## 3. What may be published vs what must stay private

A fingerprint or hash is **NOT** permission to publish the input
(`AGENTS.md`; `tools/g5_progress_model.py::sanitize_for_public` docstring;
`docs/g5-harness-design.md`). Media hashes are refused even when offered as
fingerprints.

### 3.1 MAY be published (structural summary only)

- Observation-basis SHA: the repository commit the observation was measured
  against (for example the `2f319e1`-shaped baseline SHA cited in #893),
  kept distinct from the documenting PR HEAD. Full 40-hex HEAD appears only
  in the fixed public revision keys below.
- Fixed public revision keys only (per-field exemption, never a global
  bypass): `head`, `pinned_geargrafx` (+ `_short`), `pinned_cc65`
  (+ `_short`). These are the sole fields whose own value may legitimately
  hold pinned hex (`_REVISION_VALUE_ALLOW_KEYS`).
- Harness structure: variant, budget/steps, cold/warm runs and identity,
  API call counts, slot order (`$1E→$1D`-shaped sequences), last slot,
  verdict (`API_ENTRY_CONFIRMED`, `SIMULATED`, `SIMULATED_NEXT_API`),
  stop classification (`STUB_HALT_API_UNIMPLEMENTED`-shaped), evidence level
  (`OBSERVED` / `INFERRED` / `UNKNOWN` with the §4.4-style scope of #893),
  `G5_OBSERVED=false`-shaped outcome flags, anonymized media IDs (`A`/`B`/`C`)
  with slot order and verdict only.
- Safety block: `reference_bios_jsr=0`, `abi_verified=0`,
  `dev_callable=false`, `release_eligible=false`,
  `compatible_system_card_bios=false`, and the Geargrafx-is-not-proof flag.
- Structural markers `title` / `media` alone (for example
  `title_basis_stated`, `media="synthetic"` /
  `media="commercial-structural-only"`). Any longer key holding a private
  name (`title_name`, `game_title`, `media_hash`, `media_path`, …) is
  private (see §4).

### 3.2 MUST stay private (never in repo, issues, PRs, logs, or artifacts)

- Sector bytes, audio payload, firmware bytes, game assets, instruction
  dumps, raw traces / `trace_bytes`, RAM dumps / stack bytes / `stack_word`,
  VDC dumps, snapshots, image bytes, saves (`save_path`), `bin_path` /
  `file_path` extracts.
- Media identity and layout: CUE/BIN/ISO/CHD names and paths, `./rom/` and
  `/rom/` references, any absolute/POSIX path token, Windows drive-absolute
  (`X:\`, `X:/`) and UNC (`\\server\share`) tokens, any `*path*`, `*file*`,
  `*dir*`, `*cue*`, `*bin*`, `*iso*`, `*dump*`, `*save*`, `*trace*`,
  `*stack*`, `*ram*`, `*image*`, `*snapshot*`, `*vdc*` key at any depth.
- Media hashes and fingerprints: any `*hash*` / `*sha*` / `*md5*` key outside
  the structural allowlist, and any free-text 64-hex-digit token in any other
  field (case-insensitive, at any depth). Quoting a media SHA-256 as a
  fingerprint does not make it publishable; the sanitizer refuses it
  fail-closed and the refusal message never re-emits the value.
- Proprietary names: work titles, `title_name` / `game_title`, disc names,
  CUE sheet names, local private absolute paths, user-private saves.
- Register/SP/MPR/IRQ/VDC internals beyond the structural verdict: caller PC
  values, step counts, register contents, and resumption-instruction detail
  are `UNKNOWN` for public purposes unless a future owner-approved contract
  explicitly allows a named field. #893 §4.4 already treats them as excluded.

## 4. Sanitizer refusal boundary (as implemented)

- Key refusal (`_is_private_key`, case-insensitive substring at any depth):
  `cue`, `media_identity`, `rom_dir`, `dump`, `save`, `trace`,
  `trace_bytes`, `stack_b`, `stack_word`, `ram_dump`, `image_bytes`,
  `snapshot`, `bin_path`, `file_path`, `vdc_dump`, `vdc`, `path`, `file`,
  `hash`, `sha256`, `sha512`, `md5`, `cue_path`, `bin`, `iso`, `title_name`,
  `game_title`, `trace_dump`, `save_path`, plus `path`-family hits such as
  `rom_path` (via `path`/`_dir`); `rom` alone is not blocked so structural
  `rom_name` survives. Exact safe keys (`_SAFE_EXACT_KEYS`,
  `tools/g5_progress_model.py:1283`: `title`,
  `title_basis_stated`, `media`, `comparison_abc`, `confirmed`, `basis`,
  `source`, `target`, `cold_warm`, `confirmation_method`,
  `fake_rts_relation`, `rom_name`, `rom_sha256`, `payload_sha256`,
  `pinned_geargrafx`, `pinned_cc65`) bypass
  only the key-substring hit for that exact key; `title`/`media` alone are
  safe while any longer `*title*`/`*media*` key is private.
- Value refusal (`_check_private_value`, after quote/backslash stripping):
  media extensions (`.bin`/`.cue`/`.iso`/`.chd`), `./rom/` or `/rom/`
  markers, any absolute-path token (start-or-delimiter `/` plus path
  character; mid-word `cold/warm` and `and/or` still pass), drive/UNC
  tokens. Safe structured fields still undergo value checks.
- 64-hex refusal (`_SHA64_TOKEN_RE`): any standalone 64-hex token in a
  non-allowlisted field refuses, mixed/lower/upper case included. Short
  repo SHAs (7–8 chars), slot numbers (`$02`), and ordinary PCs do not hit
  it. Only the fixed public revision keys named in §3.1 are exempt, and only
  for their own field.
- Depth: `_sanitize_recursive` checks every key at every depth, including
  nested objects and list items (`key_path` with `parent.child` and
  `results[i]`); unknown-but-innocent keys still pass value checks, so
  fail-closed is on values, not on novelty. The input is never mutated; a
  sanitized copy is returned.
- Refusal consequence: `finish()` sanitizes **every** record unconditionally
  before writing public evidence; there is no status- or content-based
  exemption. The default no-flag marker (`status=NOT_RUN`,
  `reason="no --commercial flag"`) is clean and therefore passes, but
  extending it with any forbidden sibling field is refused like any other
  record. A `NOT_RUN` produced by a real attempt is checked too. On refusal it
  prints `BLOCKED: public evidence refused` and returns 3; no in-repo public
  file is created or updated on that path (an existing file is left
  byte-identical). Writes go to a same-directory temp file followed by
  `os.replace` only after successful validation, so a refusal or failed write
  never truncates the previous file. The commercial structural block reaches
  the outside-repo path only (`commercial_output`); the in-repo
  `evidence["commercial"]` join still goes through `sanitize_for_public`
  first.
- Fixed gap (this change): `finish()` previously skipped sanitization whenever
  the commercial status was `NOT_RUN` and the reason matched the default
  marker, so a record that kept that marker but added private sibling fields
  bypassed the check. Sanitization is now unconditional.
- Fixed gap (this change): a normal no-media selection failure used the
  legacy reason `NOT_RUN: no commercial CUE found in ./rom/`, which the value
  check refuses (§3.2) and which therefore discarded the whole public
  evidence file. The no-media outcome now records the fixed public-safe reason
  `no commercial media selected`; `BLOCKED` selection messages keep their
  structural code and remain fail-closed.
- Fixed gap (this change): the allow-schema listed `comparison_abc` as public,
  but `_is_private_key` refused it because the key contains the substring
  `iso`. A commercial run therefore always failed public sanitization at that
  key even with purely structural values. `comparison_abc` is now in
  `_SAFE_EXACT_KEYS` (value checks and nested key checks still apply), and
  `SanitizeTests.test_every_allowlisted_key_passes_key_check` pins the
  invariant that no `PUBLIC_EVIDENCE_ALLOW_KEYS` entry is refused by the
  private-substring check.
- Synthetic proof of the boundary lives in `tests/host/test_g5_harness.py`
  (positive structural pass; negative refusal for nested private keys,
  unknown/media-identifier fields, paths, media filenames, absolute paths,
  and free-text 64-hex in `detail`/`reason`/`note`/nested fields) and in
  `tests/host/test_api_entry_observer.py` (outside-repo write discipline).
  `tests/host/test_g5_harness.py::FinishPublicEvidenceWriteTests`
  proves the `finish()` boundary: an allowed structural record is written
  atomically; a forbidden payload (absolute path plus 64-hex hash key)
  returns 3 without creating the file; the `NOT_RUN`/`./rom/` reason returns
  3 without creating the file; extending the default marker with a forbidden
  sibling or nested field returns 3; a refusal leaves an existing file
  unchanged and no temp file behind; a no-media record with the fixed reason
  is written. `SanitizeTests`
  `test_comparison_abc_does_not_hide_nested_private_values` pins that the
  safe `comparison_abc` key is not a subtree exemption. #894 records the
  contract; it does not re-run commercial media.

## 5. No-bypass rule

Anonymization, paraphrase, manual retyping, screenshots, or an alternate
write path do not authorize publication. Specifically disallowed: stripping a
refused key but keeping its value in another free-text field (the 64-hex and
path value checks still refuse); hand-transcribing a private log into a
public file; writing commercial detail to a different in-repo path to avoid
`finish()`; quoting a hash as provenance. Needed public additions require an
owner decision and, if accepted, a RED→GREEN test change that keeps the
existing ALLOW/DENY shape, the provenance/artifact guards, and Required CI
green. Until then the field stays private.

## 6. Private-evidence preservation (local-only, non-tracked)

Commercial detail, when the opt-in read-only diagnostic runs locally, lives
only under the dedicated private parent (default
`/tmp/oss-pce-cd-bios-private/issue635-private`, `0700`, caller-owned), never in the repo:

- `validate_commercial_output`: absolute path required; must be a new file
  directly under the private parent; must be outside the repository, outside
  every registered worktree, and without any Git ancestor; parent must be a
  real directory (no symlink), owned, mode `0700`; target must not exist
  (no overwrite) and must not be a symlink.
- `save_commercial_evidence`: re-verifies via directory-fd
  (`O_DIRECTORY|O_NOFOLLOW`, `fstat` ownership/mode) and creates with
  `O_CREAT|O_EXCL|O_WRONLY|O_NOFOLLOW` mode `0600`; partial writes are left
  in place and reported as `ValueError`, never as success.
- Retention: private files are non-tracked, access-restricted, excluded from
  automatic publication/upload/attestation scope, and deleted only by
  explicit local action. Re-verification is by re-running the same
  observation SHA, pins, budget, and cold/warm procedure and comparing fresh
  structural summaries; stale private files are never copied into the repo
  to satisfy a gate.
- No real-media or existing-private-log move/registration happens under this
  issue. Any future migration is a separate explicit-approval item.

## 7. Validation for this docs-only change

- No `./rom/` access: this change adds one markdown file and touches no tool,
  fixture, workflow, or media path. Verify with `git status --short` (only
  the new doc) and `git diff --stat`.
- Docs checks: `make check` (contracts, trusted artifact-guard path,
  `c3_static_check`, build-diff audit) must pass.
- Host boundary tests (synthetic only, no media): at minimum
  `python3 -m unittest discover -s tests/host -p 'test_g5_harness.py'`,
  `test_api_entry_observer.py`, `test_provenance_guard.py`, and
  `test_artifact_guard.py`. Record the exact commands, summaries, and HEADs
  separately from any #893 observation SHA.
- Independent review and Required CI must pass; owner approval is required
  before merge.

## 8. Open questions and residual risks

- Whether any currently private structural-adjacent field (for example
  per-API timing or resumption detail) should ever become publishable is
  undecided; it stays private pending an owner decision with RED→GREEN proof.
- `docs/provenance.md` residual limits still apply: signature inspection is
  an alarm, not a contamination proof; paraphrase/translation/re-encoding
  evades hash gates; guard edits rely on human review; attestation
  file-name/digest publication is a separately owned scope.
- This contract does not certify BIOS compatibility, reference-ABI
  verification (still 0/81), or release eligibility (still `false`).
