# Issue #1024 lane C: durable synthetic evidence (PR #1044)

**Status: evidence record only.** Synthetic-input real-core diagnostic for the
project-own slot-$3F contract (`multibank-experimental`). Not a System Card
BIOS result and not an implementation change to any BIOS.

What this does **not** claim:

- It does not confirm any genuine System Card ABI (stays `VERIFIED 0/81`).
  PoC success is **NOT ABI VERIFIED**.
- T=1 mid-stream entry and IRQ reentrancy inside the MPR6 window stay
  **UNVERIFIED** by design (characterisation only, never promoted).
- It does not establish compatibility with any System Card BIOS, commercial
  game, or hardware behaviour. Geargrafx output is not hardware evidence.
- `release_eligible=false` is unchanged. API entry `$E0BD` is unchanged.

## Evidence categories

| Category | Used here? | Notes |
|---|---|---|
| Host-model tests | Yes | `tests/host/test_1024_multibank_t1irq.py`, 17/17 GREEN (mocked rows + cc65-gated build checks) |
| Synthetic-disc real-core diagnostics | Yes | `evidence.json` in this folder: pinned Geargrafx, synthetic media only, 7 GREEN + 6 RED |
| Local commercial-disc observations | No | None used |
| Callable System Card BIOS API execution | No | None used |
| Original homebrew-disc boot | No | None used |
| Commercial-game compatibility | No | None used |

No `./rom/` access. No reference BIOS. No retail media.

## Inputs (all hashes in `evidence.json` binding + per-case `variant_sha256`)

- **Trusted ROM**: multibank-experimental debug image built from the bound
  commit/tree; SHA-256 `f9b1c96b...` (post-#1043 slot_44 diet; pre-diet
  `1d6a7e03...`; all 7 GREEN observations byte-identical across the diet).
- **Pinned Geargrafx**: revision `b49ae82a012eade566d72e9d61c9d95a5caa4da3`.
- **Pinned cc65**: revision `71746c829e77f74c2b601a7d16821170c2610df3`
  (`ca65`/`ld65` V2.19 - Git 71746c829).
- **Probe**: `tests/integration/geargrafx_api_probe.cpp` (source SHA in
  binding; compiled-probe binary SHA recorded with env note).
- **Runner**: `tests/integration/geargrafx_multibank_t1irq.py --all`
  (runner SHA in binding).
- **Fault variants**: per-case `variant_sha256` inside `evidence.json`
  (R-SAVE/R-RESTORE/R-REGX/R-BANK/R-ENTRY/R-STACK; R-SEI is a static host
  gate, functionally halts in the no-IRQ harness — which is why reentrancy
  stays UNVERIFIED).

## Validity vs HEAD

`evidence.json` was regenerated on PR HEAD `a876eea7` (tree `3678e11a...`,
merge of `origin/main` `e679530c` into `agent/mb-t1irq-C-20261202`) by
`tests/integration/geargrafx_multibank_t1irq.py --all`. Result: **GREEN 7 /
RED 6**, `failures=[]`, trusted ROM SHA-256 `f9b1c96b...` (unchanged from the
prior binding). The commit updating this folder is **docs/evidence only**
(no `src/`, `tools/`, or test-code change), so the bound code/run HEAD remains
`a876eea7`; keep the docs-only evidence-commit distinction clear.

`git diff e679530c..a876eea7 -- src/ tools/build_multibank_experimental.py`
is empty (tests-only delta relative to `origin/main` at binding). Source
hashes for host gate/build script/dispatcher changed relative to the prior
evidence commit because of merged PR work, but the rerun on this HEAD
produced identical GREEN/RED observations and identical trusted/variant
SHA-256 values.

## Independent review

`BLOCKED_INDEPENDENT_REVIEW` is **maintained**: two iceman attempts failed
with provider content_filter (no same-condition retry, no silent
substitution). Owner static reviews on the PR disclaim substitution. This
evidence commit does not clear that gate.

## Follow-ups (kept out of #1044 scope)

T=1 mid-stream, real IRQ source, MPR6-switch IRQ, return-path variants, MPR
init variants, stack lower bound, and cross-API fault injection belong to
#1024 follow-ups, not this lane.

## Files in this folder

Public data files are listed with SHA-256 values in `MANIFEST.sha256`.

| File | Role |
|---|---|
| `evidence.json` | Bound GREEN7/RED6 real-core evidence + commit/tree/ROM/probe/variant SHAs |
| `README.md` | This file |
| `MANIFEST.sha256` | SHA-256 manifest of this folder |
