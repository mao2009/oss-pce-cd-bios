# OBSERVED-contract correspondence note (Issue #225)

**State: research note only. No schema, gate, or ledger change.**
All 81 contracts stay `verification.status=NOT_RUN` with
`executed_callee=False`. No genuine `OBSERVED` claim exists in the ledger.
No `VERIFIED` status is representable (`CLAIM_STATUSES` has no such value).
**`release_eligible=false`. Reference JSR gate stays `BLOCKED` (DENY). Never `ALLOWED`.**
**No real core is run here. No `./rom/` access.**

This note records the correspondence rule that an `OBSERVED` claim must
declare an `observation_kind` covering its contract field, and that the kind
is a declaration, not a measurement. Authenticity is out of scope
(Issues #124 / #171). Until producer authentication exists, every
structurally valid `OBSERVED` claim is still refused.

## 1. Minimal machine-readable mapping

`tools/contracts.py` `OBSERVATION_KIND_FIELDS` (single enforcement point in
`adjudicate_claim()`, used by `validate_contracts()`):

- `HW_BUS_READBACK` covers `HARDWARE_OBSERVATION_FIELDS` (`hw_bus_reset` only).
  It never covers callee ABI fields (`arguments`, `returns`, `clobbered`,
  `preserved`, `stack`, `mpr`, `ram`, `flags`, `irq`, `errors`,
  `synchronization`).
- `CALLEE_EXECUTION` covers `CALLEE_BEHAVIOR_FIELDS` (the 11 callee fields
  above). It additionally requires `executed_callee=True`.
- `tools/evidence_correspondence.py` `adjudicate_observation()` is a
  compatibility alias. It delegates once to `contracts.adjudicate_claim()`.
  There is no second validation pass.

A non-`OBSERVED` claim must not declare `observation_kind`. An `OBSERVED`
claim without a covering kind is refused. A hardware readback declared as
callee behavior (or vice versa) is refused. An unknown field name is refused.

## 2. What the rule does not prove

- `EVIDENCE_TRUST_LEVEL=FORMAT_ONLY`: `validate_evidence()` checks shape
  only. It does not resolve `evidence_hash` to a stored artifact and does not
  authenticate the producer. A well-formed hash is not proof that a run happened.
- The kind is self-declared. The rule rejects a kind that does not cover the
  field, but it does not verify where the evidence came from.
- Measurement-point binding (Issue #364) is registry consistency only: the
  declared kind must equal the kind of a registry point covering the field,
  and the registry pin must carry its review marker. The point id itself is
  still self-declared until #124 binds it to a log or artifact.
- `executed_callee=True` alone never promotes a claim. Real-core provenance
  (`REALCORE` marker plus a `resolve_evidence()`-accepted hash set) is
  necessary, never sufficient. Producer authentication (#124) is missing, so
  `adjudicate_claim()` refuses every `OBSERVED` claim fail-closed.

Do not read an accepted shape, a matching kind, or a matching hash as
compatibility or as `VERIFIED`.

## 3. Negative cases kept by host tests

Pure-function synthetic cases only (no emulator, ROM, or BIOS execution):

- `HW_BUS_READBACK` reused for any callee field (`stack`, `returns`, `flags`,
  `irq`) is refused (`does not support field`).
- `CALLEE_EXECUTION` reused for `hw_bus_reset` is refused.
- A callee field with `CALLEE_EXECUTION` but `executed_callee=False` is refused.
- `OBSERVED` without `observation_kind`, with an unknown kind, or with a kind
  on a non-`OBSERVED` claim is refused.
- `hw_bus_reset` has no ledger storage: `spec/api_contracts.json` stores only
  callee fields. Hardware observations live in
  `spec/hardware_observations.json` and never promote callee claims.

Covered in `tests/host/test_evidence_correspondence.py`
(`PositiveCorrespondenceTests`, `NegativeCorrespondenceTests`,
`FormalPathTests`, `RegistryRuleTests`, `LedgerRegressionTests`).

## 4. Ledger status preserved

- Contract ledger: 81 APIs, no `OBSERVED` claim, `verification=NOT_RUN`
  everywhere. `validate_contracts` still forces `HYPOTHESIS`/`PENDING`/
  `NOT_STARTED`/`NOT_RUN` and rejects `VERIFIED`.
- Hardware ledger (`spec/hardware_observations.json`): low-level facts only;
  never callee ABI; never `release_eligible`; never a callee promotion path.
- Statuses in use stay `UNKNOWN`, `HYPOTHESIS`, `BLOCKED` (plus ledger
  `BLOCKED_ABI` / `NOT_RUN`). No status is computed from another axis.
- Gate: `tools/reference_jsr_gate.py` never returns `ALLOWED`. The only
  reachable terminal states here are `BLOCKED` (DENY) and
  `MATERIALS_COMPLETE` (still DENY, never execution permission).

## 5. Out of scope (separate Issues)

- Execution-evidence authenticity and hash-to-artifact binding (#124, #171).
- Measurement-point id issuance and log binding beyond the registry pin
  (#364; log binding lives in `tools/measurement_evidence.py`
  `verify_record()`, which returns `UNKNOWN`, never `OBSERVED`).
- Real-core runs, ROM runs, and BIOS ABI verification.

## 6. Closure conditions

Issue #225 stays open with `UNKNOWN` / `HYPOTHESIS` / `BLOCKED` and
`release_eligible=false` until: (a) the mapping above is the enforced formal
path (already true via `adjudicate_claim()`), (b) synthetic-only positive and
negative cases plus the 81-API regression pass in CI, and (c) authenticity
remains explicitly delegated to #124 / #171 without widening this note into a
compatibility claim. This note satisfies (a)-(c) as a research record; it does
not promote any claim.
