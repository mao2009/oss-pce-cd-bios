# Executed-core provenance (Issue #1224)

Real-core evidence must say **which core actually ran**, not only which revision the
repository requires. This document describes `tools/core_provenance.py` and the
build-time manifest it consumes.

## The two revisions

| Field | Meaning | Source |
| --- | --- | --- |
| `required_revision` | the revision this repository pins | `tools/dependencies.json` |
| `executed_revision` | the revision bound to the executable that ran | build-time manifest |

`geargrafx_revision` in evidence is the **required** pin. It has that single
meaning everywhere: it is never executed identity and is never reinterpreted as
such. A harness that runs a candidate core still records the pin there and puts
the executed selection in the additive `core_revision_identity` field.

A path or directory name never decides the revision. An isolated `TOOLS_DIR` can
make `geargrafx-<pin>/` point at another build; provenance is read from the
manifest and bound to the executable's SHA-256, not from the path.

## Build-time manifest

`tools/setup.py` writes `.core-provenance.json` next to the built dependency after
`make` succeeds. It first requires the tree's verified archive identity
(`.verified-archive-sha256` and `.source-integrity.json`) to equal the pinned
Geargrafx archive: a tree that is not the pinned source can never receive a
pin-declaring manifest. For the instruction-debugger build the manifest also lists
every object the generated probe links (`$(OBJECTS)` of the pinned Makefile), not
only the libretro `.so`. Harnesses can point at another manifest with
`GEARGRAFX_CORE_MANIFEST`; otherwise the manifest beside the identified artifact is
resolved automatically (exactly one candidate, or the result is refused as
ambiguous).

```json
{
  "schema": "pce-core-provenance-v1",
  "component": "geargrafx",
  "revision": "<40-hex revision>",
  "source_archive_sha256": "<64-hex verified source archive>",
  "artifacts": {
    "platforms/libretro/geargrafx_libretro.so": "<64-hex executable sha256>",
    "platforms/libretro/<object>.o": "<64-hex linked-object sha256>"
  },
  "source_integrity_sha256": "<optional 64-hex digest of .source-integrity.json>",
  "build": {"mode": "libretro"}
}
```

Validation is strict: unknown keys, duplicate JSON keys, uppercase or short
digests, absolute or `..` artifact paths, and an empty artifact map are refused.

## Trust boundary

- The manifest is **unsigned metadata**. It is trusted only in the sense that the
  build wrote it in the same directory as the artifact. Anyone who can write the
  manifest can lie, exactly as with any local file.
- What it does provide is an artifact-to-source mapping that can be checked
  against the bytes on disk: the executable SHA-256 must appear in `artifacts`,
  and its `revision`/`source_archive_sha256` are compared with the pin.
- Real-core harnesses execute a **generated probe**, which links the debugger
  objects instead of the libretro `.so`: `compile_probe` copies the canonical
  `$(OBJECTS)` into a private input snapshot, hashes that snapshot, links only the
  snapshot, re-verifies it after the link, and atomically writes a build record
  beside the probe (`pce-probe-build-v2`: probe SHA-256, source root, ordered
  object list and each object SHA-256). The record therefore describes the bytes
  actually handed to the linker, not whatever the live object path holds after the
  link returns. A failed or timed-out build removes the old record and probe, so an
  older record is never reused.
- `load_probe_build_record` is strict: UTF-8 JSON only, no duplicate keys or
  NaN/Infinity, bounded size/nesting, exactly the known keys, typed
  `source_root`/`objects`/`objects_order`, lowercase 64-hex digests, normalised
  in-root non-symlink object paths, and an exact ordered match with the canonical
  Makefile `$(OBJECTS)` (no subset, extra, duplicate or reordered input). Missing
  files, permissions, malformed input and Makefile timeouts are explicit
  `ValueError`s (BLOCKED/TIMEOUT), never FORMAL.
- Evidence for a probe must name the probe and bind every linked input to the
  manifest; the probe binary alone is never looked up as if it were the `.so`. A
  generated probe whose record cannot be loaded is REFUSED/UNKNOWN: it never
  falls back to normal-core identification through an explicit manifest,
  `GEARGRAFX_CORE_MANIFEST` or an adjacent manifest. A manifest for the normal
  core cannot identify a debugger probe, even if it registers the probe's own
  digest, and a substituted probe or object is refused.
- The libretro core's own version string is a **contradiction-only** runtime
  claim: it never establishes identity, and a claim that disagrees with the
  manifest (for example `1.8.10` against a pin-declaring manifest) is REFUSED.
  It is only used when it provably belongs to the artifact being identified;
  the harnesses currently record it as unavailable rather than loading a
  different (normal-core) artifact in-process to read its version.
- Discovery of a manifest by path is never identification: a manifest placed
  beside a tree it does not describe is refused because the linked-input hashes
  do not match.
- The libretro `retro_get_system_info` version string is a **runtime claim**
  compiled into the binary. It can contradict a manifest; it can never establish
  identity on its own.
- A missing, corrupt, substituted or mismatched manifest, unreadable artifact,
  unknown revision, or any contradiction yields `status: REFUSED` and
  `validation_scope: UNKNOWN`. No field is attributed.

## Scopes and gates

| Scope | Condition | Formal gate |
| --- | --- | --- |
| `FORMAL` | manifest revision **and** source archive equal the pin | may pass |
| `AUXILIARY` | known non-pin core (1.8.10 today), different source archive | **never** |
| `CANDIDATE` | the explicitly selected candidate core and its recorded archive | **never** |
| `UNKNOWN` | missing, unreadable, or contradictory | **never** |

`AUXILIARY_CORES` maps `76f526f6…` to `1.8.10`. This repository does not pin
1.8.10's source archive, so a 1.8.10 manifest can never be formal regardless of
what it declares. An auxiliary revision that claims the pinned source archive is
refused as conflated, and a pinned revision that claims another archive is refused
as a mismatch.

`satisfies_formal_gate()` / `require_formal()` reject anything that is not an
identified pinned core with the pinned source archive. Auxiliary and unknown
results cannot pass.

## Selectable core revisions (opt-in candidate)

By default the only accepted revision is the pin. `GEARGRAFX_CORE_REVISION` may
select a known candidate instead, for re-pin evaluation (Issue #1237):

| Value | Mode | Required revision |
| --- | --- | --- |
| unset / empty | `PIN` | the pin |
| the pin | `PIN` (explicit default) | the pin |
| a key of `CANDIDATE_CORES` | `CANDIDATE` | exactly that candidate |
| anything else | refused (`ManifestError`) | — |

`CANDIDATE_CORES` is currently empty: the only candidate (`0a74ecf7…`, 1.8.10-31)
became the pin in the Issue #1237 re-pin, and a pin is never also named a candidate.
The table and this selection mechanism are kept for a future candidate. Candidate mode is
strict in every direction: the pin, an auxiliary core,
an unknown revision, the pinned source archive (conflation), or an unrecorded
archive is refused. The selection is recorded additively in evidence as
`core_provenance.selected_revision`, `selection_mode` and `selection_selector`;
`geargrafx_revision` keeps its pin-only meaning. `CANDIDATE` scope
never satisfies a formal gate, and `tools/dependencies.json` is not changed by a
selection. `require_reported_revision()` applies the same rule to a core's
runtime version string in real-core harnesses.

## Pin-bound consumers

A pin-bound consumer must not accept the legacy pin field alone. It must require
both:

1. `geargrafx_revision` equals the expected pin, and
2. `core_revision_identity` is `PIN` mode with `selected_revision` equal to that
   pin.

`core_provenance.pin_identity_problem(identity, required)` returns why a recorded
identity is not formal pin identity, or `None` when it is. `CANDIDATE` mode is
always refused, even when the legacy field claims the pin. Auxiliary, unknown,
missing, malformed and self-contradictory identities are refused as well: PIN mode
with a candidate revision, a non-pin label, or a selector naming another revision.
Evidence without the identity field fails closed (it is never inferred from
`geargrafx_revision`). `tools/ci_sharding.py::_check_smoke_evidence` applies this
to the transferred smoke evidence, together with the ROM digest binding, so
candidate smoke evidence can never satisfy the formal pin gate.

## Evidence compatibility

`annotate_evidence(evidence, provenance)` returns a copy with one added key,
`core_provenance`; it never edits existing fields and refuses to overwrite an
existing provenance. `evidence_scope()` and `evidence_satisfies_formal_gate()`
treat evidence written before this field existed as `UNKNOWN` forever: old
evidence is never retroactively attributed to a core.

`evidence_satisfies_formal_gate()` also requires the evidence's own outcome
status to be `PASS`. The vocabulary is `PASS` (the only success), `FAIL`,
`BLOCKED`, `SKIP` and `NOT_RUN`; a missing status or `null` is not a success.
Provenance can therefore never turn failed or unexecuted evidence into a formal
success.

## Known follow-up (not fixed here)

Legacy gates still trust the historical `geargrafx_revision` field, which harnesses
fill with the *pin* rather than an executed identity. This is tracked separately;
it is not silently treated as solved by the additive `core_provenance` field.
Affected consumers include `tests/integration/geargrafx_harness.py` (evidence and
`attestation()`'s `emulator_commit`, which is the pin, not the executed core),
`tools/getver_observation.py`, `tools/ci_sharding.py`, `tools/cd_read_contract.py`,
`tools/evidence_provenance.py`, `tools/cdread_verdict.py`, `tools/compat_evidence.py`
and the many integration evidence writers that set
`geargrafx_revision = DEPENDENCIES["geargrafx"]["revision"]`. Until those gates
consume `core_provenance`, a `PASS` there means only "the configured pin matches".

## Limits

The manifest is not signed or attested, and the runtime version claim is not
authenticated. A formal scope means "the local manifest and executable agree with
the pin", not that the executable was produced by a trusted party. Producer
authentication remains Issue #124.
