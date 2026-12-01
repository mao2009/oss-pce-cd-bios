# Measurement-point binding note (Issue #364)

**State: research note only. No schema, gate, registry, or ledger change.**
`spec/measurement_points.json` pin and `spec/measurement_points.review.json`
are unchanged. All contracts stay `verification.status=NOT_RUN`.
No genuine `OBSERVED` claim is made. No `VERIFIED` status is representable.
**`release_eligible=false`. Reference JSR gate stays `BLOCKED` (DENY). Never `ALLOWED`.**
**No real core is run here. No `./rom/` access.**

This note records that `OBSERVED` evidence entries name the measurement point
they were taken at, and that `adjudicate_claim()` derives the kind from that
registry point instead of trusting the self-declared `observation_kind` alone.

## 1. Registry and verifier (as built)

- Registry: `spec/measurement_points.json` (`schema_version=1`, two points):
  `HW_BUS_READBACK_1804` (`HW_BUS_READBACK`, covers `hw_bus_reset`) and
  `CALLEE_EXECUTION_SLOT` (`CALLEE_EXECUTION`, covers the 11 callee fields).
  Pin: `REGISTRY_SHA256` in `tools/measurement_evidence.py:23`
  (full `b9634b90dead3dc1a7ea8c32b2a22e8951c7fd8a2f2bc08a2484eba105368819`;
  `b9634b90...368819` is truncated display only).
- Review gate: `check_pin_review()` requires the committed marker
  `spec/measurement_points.review.json` (`registry_sha256` (full as above),
  `core_revision=b49ae82a012eade566d72e9d61c9d95a5caa4da3`
  (`b49ae82a...a4da3` is truncated display only), `reviewed_in_pr=371`) to match both pins.
  `reviewed_in_pr` is a self-declared number, never a verified approval.
- Entry key: `measurement_point_id` is a temporary input extension (Issue #324
  option A, 2026-10-24). It is accepted and stripped by `_shape_entry()` for
  the `EVIDENCE_FIELDS` shape check, then enforced by
  `observation_point_for_entry()` in `adjudicate_claim()`.
  Adding it to `EVIDENCE_FIELDS` or `spec/api_contracts.json` needs a separate
  approval and is not done here.
- Verifier: `tools/measurement_evidence.py` `verify_record()` binds a record
  to its raw log by point id and log SHA-256, checks field coverage, kind
  equality, `EXECUTED_CALLEE 1` for callee points, and the pin/review gate.
  It returns `UNKNOWN` on success, never `OBSERVED`.

## 2. What the binding closes and what it does not

Closed (registry consistency):

- An evidence entry with an unknown or missing point id is refused.
- A point whose registry kind differs from the declared `observation_kind`
  (spoofed kind) is refused.
- A point that does not cover the claim field is refused, so an
  `HW_BUS_READBACK` ($1804 readback) entry declared as `CALLEE_EXECUTION`
  cannot support callee fields (`stack`, `returns`, `flags`, `irq`, and so on).

Not closed (authenticity):

- The point id is self-declared. Any caller who can read the registry can
  declare a valid point id for a wanted kind.
- Nothing here binds the point id to the evidence hash, log, or artifact
  (log binding exists only inside `verify_record()` for its own records), and
  nothing authenticates the principal that ran the callee.
- `resolve_evidence()` proves hash-and-pin consistency only, not who produced
  the bytes. Producer authentication is Issues #124 / #171.
- Hence `adjudicate_claim()` refuses every `OBSERVED` claim fail-closed
  (`not authenticated`), even when kind, field, point, marker, and hash all
  match. The checks above are necessary, never sufficient.

Do not read a matching point id, kind, or hash as proof of a real measurement.

## 3. Negative cases kept by host tests

Synthetic logs and fixtures only (no real core, ROM, or BIOS execution):

- `HW_BUS_READBACK_1804` presented for `stack` with declared
  `CALLEE_EXECUTION` is refused (`does not cover` / `does not match`).
- A callee log honestly hashed but bound to the `$1804` point is refused
  (`marker differs`).
- A forged caller-supplied registry or pinned revision is refused
  (`TypeError` for extra arguments; pin mismatch otherwise).
- `provenance=REAL_CORE` as a caller-supplied label stays `UNKNOWN`, never
  `OBSERVED`, through both `verify_record()` and `adjudicate_claim()`.

Covered in `tests/host/test_measurement_evidence.py` and the
`RegistryRuleTests` section of
`tests/host/test_evidence_correspondence.py`.

## 4. Ledger status preserved

- Contract ledger: 81 APIs, no `OBSERVED` claim, `verification=NOT_RUN`.
- Evidence trust stays `FORMAT_ONLY` plus registry-consistency checks.
  Authenticity stays delegated to #124 / #171.
- Statuses in use stay `UNKNOWN`, `HYPOTHESIS`, `BLOCKED` (plus ledger
  `BLOCKED_ABI` / `NOT_RUN`). No status is computed from another axis.
- Gate: `tools/reference_jsr_gate.py` never returns `ALLOWED`.

## 5. Known residual (not changed here)

`tools/measurement_evidence.py:24` loads `tools/dependencies.json` via `read_text()`
without an explicit encoding and errors on Windows (`cp932`). `main`-origin
pre-existing issue. `tests/host/test_contracts.py` already uses
`read_text(encoding='utf-8')` and is not the affected file. This note does not
change either file; the fix belongs to a separate change with its own review.
Linux CI (`utf-8`) is unaffected.

Out of scope: real-core execution, ROM execution, and BIOS ABI verification.

## 6. Closure conditions

Issue #364 stays open with `UNKNOWN` / `HYPOTHESIS` / `BLOCKED` and
`release_eligible=false` until: (a) every `OBSERVED` evidence entry names a
registered point whose kind and covered fields agree with the declared kind
and field (already enforced), (b) synthetic-only negative cases and the
81-API regression pass, and (c) point-id issuance and authenticity are bound
by #124 / #171 without widening this note into a compatibility claim. This
note satisfies (a)-(b) as a research record.
