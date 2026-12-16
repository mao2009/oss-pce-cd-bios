# ROM pin generation history

`spec/rom_pins.json` is the **sole approval authority** for a ROM pin. The
append-only sidecar `spec/rom_pin_history.json` records how an approved pin
identity came to exist: the checkout it was built from, the conditions, the
Owner approval target, the main syncs, the merged head, and the integration
commit. It is evidence and navigation only. No history record can approve,
reject, or change a pin, and `tools/rom_pins.py` never reads this file.

The history was introduced by #1261 without backfilling existing pins: every
pin id starts with an empty list. `generation.origin_commit` in the manifest is
the opaque *initial manifest lineage* value and is never rewritten from this
file.

## Concepts are recorded separately, never inferred

| Concept | Field | Rule |
|---|---|---|
| Initial manifest lineage | `initial_manifest_lineage` | Read-only mirror of `generation.origin_commit`: the initial lineage, **not** the build source. Opaque token that may be a short SHA; never resolved, expanded, or compared with `build_source_commit`. |
| Current build source | `build_source_commit` | Full 40-hex `git rev-parse HEAD` of the checkout actually built, including dirty state. Not the approval head and not the merge commit. |
| Generation conditions | `generation_conditions` | `config`, `procedure`, `pinned_cc65`, `cc65_revision`, `working_tree_dirty`. Reuses the manifest's `config`/`procedure`/`pinned_cc65` meanings instead of redefining them. |
| Pin registration commit | `pin_registration_commit` | Commit that first wrote this approved `sha256` for this id into the manifest (`git log -S<sha>` / blame). Distinct from measurement source and integration. |
| Owner approval target HEAD | `owner_approval.target_head` | Full 40-hex HEAD the Owner actually matched. `null` when only a short SHA was stated; a short SHA is never expanded. |
| Owner approval comment | `owner_approval.comment_url` | Stable URL/ID of the ruling comment or review. `null` when the reference text does not identify one; never inferred from a nearby comment. |
| Main-sync commits | `main_sync_commits` | Ordered `origin/main` commits merged into the branch during validation. `[]` means none; `null` means the history is ambiguous. |
| Actual merge target HEAD | `actual_merge_target_head` | PR head SHA actually merged (GitHub `headRefOid`), not the base tip. May differ from the approval target. |
| Integration commit | `integration_commit` | Commit created on `main` by the merge (`mergeCommit.oid`, or the squash/rebase equivalent). |

`owner_approval` also carries `approved_sha256` (must equal the record's
`pin_sha256`) and `ruling_date` (`YYYY-MM-DD`). Equality between any two fields
is allowed only when independently measured; it is never assumed from a field
name. `owner_approval.comment_url` is format-checked only (https scheme and
host): this sidecar is not an approval authority and does not authenticate the
reference.

## Schema

```json
{
  "schema": "pce-rom-pin-history-v1",
  "description": "optional free text",
  "roms": {
    "<pin id>": [
      {
        "pin_sha256": "<64 hex>",
        "initial_manifest_lineage": "62726951",
        "build_source_commit": "<40 hex> | null",
        "generation_conditions": {
          "config": {},
          "procedure": "...",
          "pinned_cc65": "<40 hex> | null",
          "cc65_revision": "... | null",
          "working_tree_dirty": false
        },
        "pin_registration_commit": "<40 hex> | null",
        "owner_approval": {
          "target_head": "<40 hex> | null",
          "comment_url": "https://... | null",
          "approved_sha256": "<64 hex>",
          "ruling_date": "YYYY-MM-DD | null"
        },
        "main_sync_commits": ["<40 hex>"],
        "actual_merge_target_head": "<40 hex> | null",
        "integration_commit": "<40 hex> | null",
        "unknown_reasons": {"<field path>": "why it cannot be established"}
      }
    ]
  }
}
```

`generation_conditions` itself may be `null`. All commit fields except
`initial_manifest_lineage` are full 40-hex values; a short SHA is recorded as
`null` with a reason. `initial_manifest_lineage` is an opaque token and may
legitimately be a short SHA.

## Operational rules

* **Append only.** A record is a *finalized* description of one approved pin
  identity (`pin_sha256`). Add it after the generation is integrated and never
  edit or remove it, even after a later generation supersedes it.
  `pin_sha256` is unique within a pin id's list.
* **One identity, one record.** Re-approving or regenerating the same hash is
  the same pin identity, so it does not add a second record. Multiple
  generations of the same hash are not needed: record the event in the
  manifest's approval reference or the PR, not here. A different hash is a new
  generation and gets a new appended record.
* **No null without a reason.** Every `null` concept needs an
  `unknown_reasons` entry keyed by its field path (for example
  `owner_approval.comment_url`). A reason on a field that has a value is
  rejected as a contradiction. Never guess to avoid a reason.
* **Exact coverage.** The set of pin ids in the history equals the set in the
  manifest. A new manifest pin starts as an empty list; an id is never removed.
* **Manifest wins.** If the latest record and the manifest disagree, the record
  is reported as inconsistent for review and the manifest value stays
  untouched. A superseded older record is normal past history, not a
  disagreement; an empty list (approval exists, generation not recorded yet) is
  not a disagreement either.
* **No authority.** The history has no approval field that the pin tools accept.
  A record alone can never pass `check` or authorize `update`.

### Recording a generation

1. While the generation is in progress, keep its measurements, Owner approval
   references, main syncs and merge target in the PR body/comments and the
   linked Issue. Do not add a partial record to `spec/rom_pin_history.json`.
2. After integration, append exactly one complete record with the measured
   values. Anything that cannot be established stays `null` with an
   `unknown_reasons` entry; it is never backfilled later by assumption.
3. Never edit an existing record. If a finalized record turns out to be wrong
   or incomplete, report it in the PR/Issue for review; the file is evidence
   only and is not rewritten.
4. Run `python3 tools/rom_pin_history.py`.
5. Run `python3 tools/rom_pins.py check` to confirm pin behavior is unchanged.

## Referencing this in PR bodies

State the pin id, the record's `pin_sha256`, and which concepts are known
versus `null` (with reasons), for example:

> Pin history: `g5-expg-full` @ `<sha256>` — build source `<40-hex>`, Owner
> approval target `<40-hex>` (comment `<url>`), main syncs `[...]`, merge
> target `<40-hex>`, integration `<40-hex>`. Unknown: `integration_commit`
> (PR not merged yet).

Do not claim that a history record approves a pin, and do not report the
approval target HEAD as the merge target HEAD unless both were measured
separately.

## Validation

```
python3 tools/rom_pin_history.py [--history PATH] [--manifest PATH]
```

Exit status is 0 for a structurally valid history (manifest inconsistencies are
printed as warnings) and 1 for an invalid one. The command is read-only.

The validator checks **one snapshot**: schema and field shapes, `null` with a
reason, unique `pin_sha256` within a pin id's list, and exact pin-id coverage
when a manifest is supplied. Append-only across revisions (that earlier records
are unchanged and new ones are only appended) is an **operational rule**
enforced by review; the stateless validator performs no Git-history analysis.
Against the manifest it reports only the latest record's `pin_sha256` and any
`initial_manifest_lineage` mismatch, never a superseded generation.
