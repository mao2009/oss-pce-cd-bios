# Development workflow glossary (working conventions)

This note defines terms contributors already use in Issues and PRs. It is a
**non-policy clarification**: it adds no new required gate and changes no
existing rule. Normative requirements live in [CONTRIBUTING.md](../CONTRIBUTING.md),
the [provenance and reuse policy](provenance.md), and the
[evidence boundaries](testing.md).

## worktree

A separate working directory holding its own checked-out branch of this
repository (via `git worktree`). It is one convenient way to satisfy the
existing "use an isolated branch" practice in [CONTRIBUTING.md](../CONTRIBUTING.md):
each worktree keeps an unrelated change, build tree, or diagnostic run apart
from other work without disturbing the main checkout.

## 1-issue-1-PR

The existing "prefer narrow pull requests" practice restated: where practical,
scope each pull request to a single Issue so review, test evidence, and the
provenance disposition stay traceable. Splitting is a convention for
reviewability, not a merge requirement; a PR with broader scope is still judged
by the same build, test, and license/provenance checks.

## MERGE_READY

`MERGE_READY` is a single objective state meaning all of the following are
already in place: (1) acceptance criteria met; (2) no unresolved
`MERGE_BLOCKER`s; (3) required tests and Required CI green; (4) required
evidence complete per [testing](testing.md); (5) safety/quality gates kept
(pinned builds, applicable emulator gates, and checks); (6) human provenance
approval where applicable — for any direct or modified code inclusion, the
pin-specific, file-level license and provenance audit approved by a human
before merging per [provenance](provenance.md); (7) required `FOLLOW_UP`
formally transferred with a link to the receiving Issue; (8) HEAD-vs-`main`
integration fit confirmed; and (9) residual risks stated. `MERGE_READY` does
not imply Owner merge approval, is not `ABI VERIFIED`, is not `DEV_CALLABLE`,
and does not imply release eligibility; it introduces no new mandatory gate,
grants no approval by itself, and required items are never deferred to
`FOLLOW_UP`. A `MERGE_READY`-labelled PR must still pass the normal checks: pinned
builds, applicable emulator gates, evidence reporting per
[testing](testing.md), and — for any direct or modified code inclusion — the
pin-specific, file-level license and provenance audit **approved by a human**
before merging per [provenance](provenance.md). Unresolved license or
provenance questions still block merging regardless of the label.

## FOLLOW_UP

A working-convention label marking explicit remaining work recorded on an
Issue or PR (for example, deferred diagnostics or a follow-up contract to
write). It documents what was left undone so the next contributor can pick it
up. `FOLLOW_UP` must NOT defer required evidence, safety, acceptance, or
blocker items: missing mandatory evidence cannot be resolved by transfer.
Only non-required remainder may transfer, with a link to the receiving Issue.
It does not waive any check or approval.
