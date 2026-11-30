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

A working-convention label expressing the contributor's opinion only that a PR
"looks ready from my side." An established `MERGE_READY` additionally needs
all of the following already in place: acceptance criteria met, Required CI
green, no unresolved `MERGE_BLOCKER`s, required evidence complete per
[testing](testing.md), human provenance approval for code inclusion, main
integration-fit confirmed, and residual risks stated. It never implies Owner
merge approval, never implies genuine ABI verification, and never implies
release eligibility. It introduces no new gate and grants no approval by
itself. A `MERGE_READY`-labelled PR must still pass the normal checks: pinned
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
