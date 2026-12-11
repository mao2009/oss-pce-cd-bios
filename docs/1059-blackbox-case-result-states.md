# Blackbox case result states (#1059)

> **Scope**: Per-case execution result model for blackbox evidence. This is not a
> BB verification state and does not change genuine ABI verification,
> Reference-JSR execution/release eligibility, `release_eligible`, or any
> ALLOW/DENY gate.
> **Evidence boundary**: Host-only schema/model work; no emulator, ROM, or media
> execution is claimed by this document.

## 1. Purpose

A blackbox *case* records one execution/observation attempt. Its result must not
be conflated with:

- the slot's `bb_verification_state` (`BB_UNTESTED`, `BB_CONTRACT_DEFINED`,
  `BB_BLOCKED_*`, ...), or
- genuine ABI verification, Reference-JSR ALLOW/release eligibility, or
  `release_eligible`.

The canonical model lives in `tools/blackbox_case_result.py` and is shared by
the contract generator and the common runner.

## 2. State model

| State | Meaning | Counts as PASS? | Promotion effect |
|---|---|---:|---|
| `PASS` | This case's declared expectation was observed with no forbidden side effect. | yes (case-level only) | none |
| `FAIL` | Observed behavior contradicts the declared expectation or a forbidden side effect/termination was observed. | no | none |
| `NOT_RUN` | Case selected/planned but not executed. | no | none |
| `NOT_APPLICABLE` | Case does not apply to the slot/contract/scope. | no | none |
| `BLOCKED_ABI` | Execution/judging is blocked by an unknown or unverified ABI/calling contract. | no | none |
| `BLOCKED_IMPLEMENTATION` | Missing implementation, dispatch, experiment image, or dependency prevents observation. | no | none |
| `BLOCKED_ENVIRONMENT` | Core/tooling/fixture/input environment is unavailable or invalid, including runner limits. | no | none |

Only the explicit string `PASS` is a pass. Missing, null, empty, lowercase,
unknown, or malformed values are validation errors and are never treated as
PASS (`is_pass()` returns false and `parse_state()` raises).

Every state has all promotion flags false (`genuine_abi_verified`,
`reference_jsr_execution`, `reference_jsr_release_eligible`, `release_eligible`,
`compatibility_claim`). A case-level PASS is not ABI verification.

## 3. Ledger acceptance

`spec/blackbox_contract_overlay.json` cases currently accept only:

`NOT_RUN`, `NOT_APPLICABLE`, `BLOCKED_ABI`, `BLOCKED_IMPLEMENTATION`,
`BLOCKED_ENVIRONMENT`.

`PASS` and `FAIL` are part of the model for runner evidence, but the ledger
rejects them until verified observation manifest binding is implemented
(`validate_ledger_state`). `spec/blackbox_contract_overlay.schema.json` defines
the full `caseResultState` enum and the narrower `caseVerdict` used by the
ledger. `spec/blackbox_contracts.json` publishes the model under
`state_model.case_result_model`, separate from `bb_verification_states`.

## 4. Runner evidence

The common runner (`tests/integration/test_blackbox_common_runner_1056.py`)
adds `result_state` at its existing per-case result hook. The legacy `status`
field and exit codes are unchanged.

| Runner status/code | Result state |
|---|---|
| `PASS` / `FAIL` / `NOT_RUN` / `NOT_APPLICABLE` | same |
| `BLOCKED` + `BLOCKED_ABI` | `BLOCKED_ABI` |
| `BLOCKED` + `BLOCKED_IMPLEMENTATION` or `BLOCKED_EXPERIMENTAL_IMAGE*` | `BLOCKED_IMPLEMENTATION` |
| `BLOCKED` + `BLOCKED_ENVIRONMENT` or `BLOCKED_RUN_LIMIT` | `BLOCKED_ENVIRONMENT` |
| generic `BLOCKED` (pinned core/toolchain/input capability) | `BLOCKED_ENVIRONMENT` |
| any other status | rejected, never PASS |

The runner's synthetic DEV entry observations remain case-level evidence only;
they do not assert System Card ABI behavior or compatibility.

## 5. Fail-closed rules

- A case object without `verdict` fails required-key validation.
- A non-string verdict is rejected.
- A verdict outside the model is rejected.
- `PASS`/`FAIL` in the ledger are rejected until manifest binding exists.
- A `BLOCKED_*` result is never PASS and never sets an ABI/JSR/release flag.
- Unknown runner statuses raise instead of defaulting to PASS.
- A non-string runner status is rejected with `CaseResultError`, not a bare
  `TypeError`.
- An explicit runner `result_state` that contradicts the legacy status/code
  classification is rejected (for example `FAIL` or `BLOCKED` cannot be
  relabeled `PASS`).
