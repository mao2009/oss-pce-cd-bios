# Parallel-ops process safety (Issue #916)

Local opt-in parallel diagnostic drivers only. This rule governs ad-hoc
multi-agent / multi-run local probes that share one host (e.g. concurrent
long-budget tracer runs). It is a process-hygiene rule, not a release gate:
no ABI verification state changes, no gate relaxation.

## Stop rule (own-PID / verified-dedicated-PGID only)

1. **Record ownership at start — shell PGID is not ownership.** Each driver
   records its own shell PID and the PIDs of children it spawns. Recording
   the shell PGID (`echo $$`, `ps -o pgid= -p $$`) does NOT establish an
   exclusively owned process group: a non-job-control shell can share its
   PGID with a supervisor or other agents, so the observed shell-own-PGID
   alone never licenses a group kill.
2. **Group kill ONLY after explicit creation + verification of an exclusive
   dedicated group; otherwise tracked owned-child-PID only.** A negative-
   PGID kill (`kill -- -<PGID>`) is allowed only for a dedicated group the
   driver itself explicitly created (e.g. launched under its own new
   session / dedicated group) AND verified as exclusive immediately before
   use: enumerate the group members and confirm every member is an owned
   PID the driver started. If no such verified exclusive group exists, stop
   only the tracked owned child PID(s). Never infer ownership from PGID or
   tag alone; a tag/name match alone is not ownership proof. Never stop a
   group that may contain foreign processes.
3. **NEVER broad `pkill` / `killall` by binary-name pattern** on a shared
   host (e.g. `pkill -f <probe-name>`). A name pattern matches other agents'
   concurrent runs of the same probe binary and kills them (cross-agent
   fratricide; see #916 background).
4. **NEVER kill another agent's processes.** Orphan checks report remnants;
   they do not kill foreign PIDs.
5. **Timeouts reap own child only (verified dedicated group is the sole group
   exception).** A timeout handler kills the child it spawned (stored PID,
   revalidated — see 5a) or its explicitly created + verified exclusive
   dedicated group — never a name sweep.
5a. **Revalidate identity before termination; beware PID reuse.** Before
   signalling, re-check that each target PID still maps to the expected
   owned process (re-read identity via `ps`); a bare numeric PID may have
   been recycled after the original child exited.
6. **Child reaping.** Reap (wait on) own children so no zombies accumulate;
   a timeout that fires still reaps the child it stopped.
7. **Orphan check at driver end (read-only by default).** After the run,
   scoped read-only check
   (e.g. `pgrep -af "<own-tag>"`, `ps`) for leftovers carrying this driver's
   own tag, plus a post-run re-check. Report remnants; do not kill foreign
   PIDs. Killed attempt prefixes (e.g. `rc=-15` SIGTERM truncations) are
   attempt history, kept distinct from final results — never results.

## Scope vs CI's normal cleanup

This rule does **not** ban safe stop handling in CI or supervised harnesses:
a job timing out and reaping **its own** child / process group, runner-level
cancellation of the job's own tree, and `timeout(1)`-style wrapping of an own
child are normal cleanup and remain allowed. The ban targets only
**name-pattern sweeps (`pkill`/`killall`) and cross-agent kills on a shared
host**. If a CI step must stop stray processes, it must scope by its own
recorded PID or its explicitly created + verified exclusive PGID, never by
binary name.

## Worktree / branch lifecycle (checklist discipline, no automation)

Lifecycle records are hygiene notes, not gates. Merge safety stays with
`tools/provenance_guard.py`, `tools/artifact_guard.py`,
`tools/rom_provenance.py` plus human approval; review state stays with the
GitHub PR. This section only defines what to record at creation, end,
post-merge, and hold so parallel agents do not disturb each other's trees.

Every worktree record carries one lifecycle STATE and one independent asset
CLASSIFICATION (two orthogonal axes — a TEMP scratch tree and an ONGOING
reference tree are never the same kind of record even in the same state).

- States: `ACTIVE` (in use) / `PAUSED` (suspended, owner retained) /
  `HANDOFF` (transfer offered, not yet accepted) / `MERGED_RETAINED`
  (merged, kept for reference — tree still exists, removal not yet done
  or not planned) / `RELEASED` (verified post-removal record ONLY — the
  worktree path AND the branch ref are both gone and this has been
  re-verified; see Contracts) / `PROTECTED` (do not remove; investigate
  or retain long-term). State count stays at exactly 6; no new states.
  Before removal the tree MUST stay in a held/protected state
  (`MERGED_RETAINED`, `PROTECTED`, or `PAUSED`, as applicable) — never
  pre-mark `RELEASED`. `RELEASED` never means "removal pending" and never
  authorizes anyone to remove anything.
- Classifications: `TEMP` (disposable scratch once RELEASED) / `ONGOING`
  (retain while the owning effort is live, e.g. trees cited by an open
  PR/review or issue evidence). Classification never implies deletability
  by itself.
- Contracts: unknown owner ⇒ `PROTECTED`; unknown disposal permission ⇒
  `PROTECTED`; overdue deadline ⇒ investigation trigger ONLY (never
  auto-release, auto-delete, or auto-GC); `HANDOFF` completion requires
  the named new owner's acceptance record; held-for-PR trees record
  `held_for: {pr_or_issue, review_link, release_condition}` and the PR ref
  alone never releases; `RELEASED` is valid ONLY as a verified post-removal
  record: `{who, when, exact manual command(s) run, post-removal verify
  output (fresh `git worktree list` + orphan/branch-ref check showing BOTH
  the path entry gone AND the branch ref gone)}`. A record missing any of
  these fields, or recorded before both halves are verified gone, is NOT
  `RELEASED`. Partial completion is explicitly NOT `RELEASED`: worktree
  path removed but branch ref retained, or branch deleted but worktree
  admin entry/path remaining, stays `MERGED_RETAINED` (or `PROTECTED` /
  `PAUSED` as applicable) with an explicit note of which half completed
  plus a resume pointer (remaining path or remaining branch name, HEAD,
  next manual command). Pre-deletion concepts (ownership release intent,
  `HANDOFF` offer/acceptance, disposal permission for ignored/build
  outputs at removal time) are deletion-PRE and never constitute
  `RELEASED`; post-deletion verified absence is deletion-POST and is the
  sole meaning of `RELEASED`. No state/classification combination grants
  delete permission by itself.
  Ownership or acceptance records are never delete permission (same rule
  as the destructive-command hook: registration ≠ authorization).

### Creation record (when `git worktree add` is run)

Record in the session/run note (not in a shared registry):

- `origin/main` HEAD observed before branching (`git rev-parse origin/main`).
- Owner session id (pi run dir name) and worktree path.
- Worktree ↔ branch ↔ Issue ↔ PR mapping (one line, e.g.
  `wt-904-A ↔ agent/904-A ↔ #904 ↔ PR draft/NNN`).
- Asset classification: `TEMP` (delete after merge) or `ONGOING`
  (retained baseline / toolchain / reference) — recorded independently of
  the lifecycle state.
- Others-ownership check: `git worktree list` + branch list reviewed; no
  name/branch collision with a live sibling (`wt-*`, `impl-*`, `rec-*`).

### End-of-work record (before leaving the tree)

- Final HEAD (`git rev-parse HEAD`), `git status` (clean or explicit
  uncommitted list — uncommitted work is never implied committed).
- State assigned: `ACTIVE` → `PAUSED` (self-resume pointer: branch, HEAD,
  next command) or `HANDOFF` (new owner session id + acceptance note) or
  held for PR.
- Release decision for `TEMP` trees: retain-until-PR-merged or release now
  (owner manual steps only, see below).
- Handoff note: what runs where next, which evidence links stay valid
  (per-HEAD citations per `docs/testing.md`; old-HEAD success is never
  presented as current-tree success).

### Merge-integration check (fail-closed procedure)

A MERGED verdict is never based on ancestor-check alone, on cherry alone,
or on PR-MERGED state alone, and never requires the branch tip to equal a
historical merge SHA / PR headRefOid (squash and rebase legitimately abandon
original SHAs; equality is corroboration only). Per-method evidence, with
branch-SHA and main-SHA recorded:

- True merge (`--no-ff`): `merge-base --is-ancestor` exit 0 AND
  `rev-list --count main..branch` == 0 AND `cherry main branch` empty.
- Squash-merge: ancestor exit 1 EXPECTED (tip abandoned — not a failure).
  `cherry` ALL `-` with zero `+` is necessary but NOT sufficient alone:
  multi-commit squashes are not guaranteed to yield ALL `-` (patch-id
  changes from conflict resolution / context shifts produce false `+`;
  trivial identical diffs can produce false `-`). Any residual `+`
  without an independent exact twin ⇒ unique work remains ⇒ NOT-MERGED.
  PR merged-state is corroboration only. Mixed `+`/`-` ⇒ NOT-MERGED.
  Cherry / patch-id output alone never authorizes deletion.
- Rebase-merge: same bar as true merge; a `+` despite claimed integration
  ⇒ NOT-MERGED (patch-id limits: conflict-resolution false-`+`,
  trivial-diff false-`-`; cherry is advisory only, never deletion-grade).
  Rewritten SHAs stay `PROTECTED` unless independent exact evidence meets
  the conservative bar (content re-verified at the current tip + owner
  disposal release). No general automated equivalence detection is
  attempted or required.
- Post-merge extras: `rev-list --count main..branch` > 0 FLAGS possible
  unique commits — it does not by itself prove unmerged content (it also
  fires for legitimately rewritten/duplicate tips). A positive count
  requires method-specific evidence before any verdict: true-merge shape
  (ancestor + empty cherry) ⇒ extras are real unique work ⇒ NOT
  deletion-eligible; squash/rebase shape ⇒ resolve per the squash/rebase
  rows first. Never auto-rule-out on count alone; never auto-clear on
  count 0 without the per-method bundle.
- Pre-execution re-verify (concurrent-reuse guard): immediately before any
  destructive action, re-run `rev-parse` of branch and main,
  `merge-base --is-ancestor`, and `git worktree list`; abort on any SHA
  change, newly attached worktree, or new OPEN PR on the head. Verdicts
  older than the action are advisory, not authorization.
- Fail-closed: ambiguous output, main-SHA mismatch, or missing data ⇒
  NOT-MERGED / NOT-SAFE. A local `main` checkout is subordinate: always
  pin a fresh `origin/main` SHA and use it as the reference. An
  ancestor-YES with count > 0 (or ancestor-NO with count 0) for the same
  pins is an inconsistent observation ⇒ stop and investigate, never
  auto-clear. Integration alone never authorizes deletion.
- Fresh `origin/main` per verdict: record the exact `origin/main` SHA the
  verdict was computed against (read via `git ls-remote`, no fetch
  required); a possibly stale local `main` must not be used as the
  reference. Main advancing invalidates old verdicts — re-run after any
  advance.

### Branch deletion is a separate operation (upstream-or-HEAD rule)

`git branch -d` checks containment in the branch's valid *upstream*
when a usable upstream is configured (valid upstream takes precedence),
and falls back to *HEAD* only when no usable upstream exists — it is NOT
a simple OR and does NOT prove main integration (verified on git 2.43.0:
a topic tracking a same-tip saved branch deletes with rc=0 plus `merged
to 'refs/remotes/...', but not yet merged to HEAD`). A `-d` `but not
yet merged to HEAD` / `not yet merged to ...` warning is post-action
output only, never pre-action proof; main-integration still requires the
independent merge-integration check (`merge-base --is-ancestor <tip>
<pinned-main-SHA>`) regardless of rc or warning text.

- Pushed ≠ main-integrated. A remote-tracking ref / tip-equals-upstream
  means commits are backed up elsewhere; main-integration requires
  `merge-base --is-ancestor <tip> <pinned-main-SHA>`. A same-tip backup
  ref makes deletion recoverable, never deletable-as-merged.
- Worktree removal and branch deletion are SEPARATE ops with SEPARATE
  revalidation: before EACH, re-resolve exact ref + current main SHA +
  the operation-specific attachment rule + full dependency scan +
  authority for that specific op. Never carry validation across ops.
  Operation-specific attachment rule: Gate A (`git worktree remove
  <path>`) REQUIRES the exact target worktree–branch attachment and
  forbids any OTHER attachment, other-session use, dependent branch,
  live process in the target, or missing exclusion for this op; Gate B
  (`git branch -d <branch>`) REQUIRES NO attached worktree to the target
  branch. Gate B rechecks deletion-grade integration for the pinned tip
  / current main (`merge-base --is-ancestor <tip> <pinned-main-SHA>`
  exit 0 AND `rev-list --count <pinned-main-SHA>..<branch>` == 0) without
  requiring worktree-only checks on the already-removed path.
- Stop on failure: any refusal, post-action `not yet merged to HEAD` /
  `not yet merged to ...` warning, unexpected SHA drift, or
  indeterminable state halts the sequence. Never escalate a `-d` refusal
  to `-D`. Warnings never substitute for the pre-action
  merge-integration check.
- Exclusive retirement/guard (see below) stays held through BOTH ops and
  the final verification read; release only after the end-state is
  confirmed.

### Pre-removal checklist (all must pass; fail-closed)

Ordinary `git worktree remove` (no `--force`) refuses tracked/staged/
untracked dirt but SILENTLY DELETES ignored files (verified on an isolated
synthetic repo, git 2.43.0: `build/`, `build/evidence.txt`,
`build/logs/` gone with exit 0 and no warning). It also succeeds under a
live process cwd (orphaning it) and removes the directory while an
unpushed branch ref survives. Never assume "removed = nothing lost".

- [ ] Tracked / staged / untracked / ignored distinguished explicitly
      (`git status --short --ignored` in the target); each class has its
      own disposition.
- [ ] Evidence preserved: `build/`, logs, or evidence artifacts that must
      survive are copied OUT of the worktree and verified first.
- [ ] Disposal permission obtained AT REMOVAL TIME for everything the
      remove will destroy, including ignored files; stale permission is
      invalid.
- [ ] Current HEAD + deletion-grade main integration per the
      merge-integration check above, verified against a pinned fresh
      `origin/main` SHA (read via `git ls-remote` at verdict time):
      `merge-base --is-ancestor <tip> <pinned-main-SHA>` exit 0 AND
      `rev-list --count <pinned-main-SHA>..<branch>` == 0 AND empty
      `cherry <pinned-main-SHA> <branch>` (true-merge shape), or the
      applicable squash/rebase row fully resolved with zero residual
      `+` and no ambiguity. Pushed-only state (tip equals upstream /
      remote-tracking ref), backup-ref existence, ownership-release
      intent, disposal permission, or generic approval NEVER prove main
      integration and NEVER satisfy this item. Intentional abandonment
      of unmerged assets is EXCLUDED from this routine — it requires a
      separate explicitly authorized non-routine procedure (not defined
      here). Never use `git branch -d` success, exit code, or absence
      of warning as pre-deletion safety proof for this item.
- [ ] No live process with cwd inside; no open PR / concurrent job depends
      on the path or branch.
- [ ] Concurrent-reuse prevention: path and branch retired or guarded so no
      parallel run reuses them mid-removal.
- [ ] Any unknown, ambiguous status, or unexpected result STOPS the
      procedure; never escalate to `--force` automatically.
- [ ] No `./rom/` content involved, copied, or inspected; proprietary
      inputs never enter logs or artifacts.
- [ ] No hook bypass: no `--no-...`, config override, or manual
      `.git/worktrees` surgery to dodge safeguards.

### Exclusion contract (fail-closed, manual — no new machinery)

A destructive op (worktree remove, branch delete) MUST NOT proceed unless
the actor has positively confirmed exclusivity over the FULL scope:
(a) exact worktree path, (b) exact branch ref, (c) admin/lifecycle record.
Absence of evidence of use is NOT exclusivity; any doubt aborts.
Coverage begins at final pre-check start and must hold continuously
through EACH destructive op AND post-verify completion — re-verify before
each op in a sequence. Same-supervisor serialization is NOT cross-session
exclusion. Abort without deleting on any post-check state change; never
stop other sessions or force-unlock to gain exclusion; explicit Owner
approval authorizes intent, never substitutes for the exclusion procedure.
Mechanical exclusion (locks, lock service, automation) is explicitly
out of scope here — follow-up only, no implementation in this change.

### Post-merge steps (owner session only, manual — hook denies automation)

1. Verify merge SHA on `main` (`git rev-parse main`, compare with PR merge
   commit) per the merge-integration check; confirm no extra commits
   landed after the reviewed HEAD.
2. Owner verifies release: only the owning session releases its own tree;
   never release another agent's tree (process rule § stop-rule applies
   by analogy — orphan reports do not license foreign cleanup).
3. Manual release (outside hook scope, owner terminal only), only after the
   pre-removal checklist passes. Gate A — `git worktree remove <path>`:
   verify the exact target worktree–branch attachment (the target's OWN
   branch attached is expected and allowed), absence of OTHER sessions'
   use, dependencies, and live processes, and exclusion for this op.
   Gate B — `git branch -d <branch>`: re-verify from scratch immediately before this op (never carry over any Gate A verdict, SHA, ref, or scan): (a) exact branch ref re-resolved (`git rev-parse --verify <branch>` / `git show-ref` — tip SHA recorded fresh); (b) pinned fresh `origin/main` SHA re-read at verdict time (`git ls-remote origin main`, recorded verbatim — the same "pinned fresh `origin/main` SHA" term used by the merge-integration check); (c) deletion-grade main integration re-proven against THAT pinned SHA — `merge-base --is-ancestor <tip> <pinned-main-SHA>` exit 0 AND `rev-list --count <pinned-main-SHA>..<branch>` == 0 AND empty `cherry <pinned-main-SHA> <branch>` (true-merge shape), or the applicable squash/rebase method row fully resolved with zero residual `+` and no ambiguity (same row definitions as the merge-integration check — pushed-only state, tip-equals-upstream, backup-ref existence, ownership-release intent, disposal permission, or generic approval NEVER satisfy this item); (d) the target branch has NO attached worktree now (`git worktree list` shows no entry for it); (e) dependency scan fresh for this op (no open PR / concurrent job depends on the branch; concurrent-reuse guard still held); (f) authority for this specific op (owning-session release; never another agent's tree). Then re-list to confirm. Worktree-only checks from Gate A / the pre-removal checklist (live-process cwd inside the path, tracked/staged/untracked/ignored dirt disposition, ignored-file disposal permission, evidence copy-out) apply to the worktree path and are NOT required for an already-removed path — once Gate A removal is verified (admin entry + path gone), their absence or inapplicability must NOT block Gate B; Gate B re-verifies only (a)–(f) above. Main advancing between Gate A and Gate B invalidates Gate A integration verdicts — re-run (b)+(c) after any advance. A refusal or a post-action
   `not yet merged to HEAD` warning means stop and investigate — the
   warning is post-action output only, never pre-action proof; `-d`
   success is not main-integration proof; never use `-D`. No global `git worktree prune`
   in this routine: `remove` already deletes that worktree's admin entry,
   and `prune` sweeps repo-wide metadata (no path argument, non-atomic dry-run; can hit other sessions' entries). Stale admin cleanup, if ever
   needed, is a separately Owner-approved maintenance action — never part
   of this checklist — and this document grants no permission to run it.
4. Record the outcome: if BOTH `git worktree remove <path>` AND
   `git branch -d <branch>` succeeded AND the post-removal re-list +
   orphan/branch-ref check confirms both gone, record `RELEASED` with
   (who/when/exact commands/verify output). Otherwise — anything still
   present, any refusal, any ambiguity — record `MERGED_RETAINED` (or
   `PROTECTED` where applicable) with reason + keep-until date + which
   half completed + resume pointer. `PROTECTED` trees (`toolchain/`,
   baselines, disputed evidence) are never removed without the naming
   owner's explicit note; the pre-removal disposal permission is recorded
   separately from any `RELEASED` record and never substitutes for it.

### Hold (missing metadata stays PROTECTED — no silent reclassification)

A held tree carries: reason, keep-list entry (`MERGED_RETAINED` or
`PROTECTED` + keep-until where known), and resume pointers (branch, HEAD,
next step). Default `resurvey-by` is 14 days after the hold (max 30 days
without supervisor note); expiry triggers re-survey (read-only) and
investigation only — it never auto-releases, auto-deletes, auto-GCs, or
grants disposal permission.

A hold missing owner, disposal permission, keep-until date, or deadline
stays `PROTECTED` (never reclassified to `TEMP` for missing records).
Missing metadata triggers investigation only: ping the last-known owner /
supervisor, check continued value and need, and record the attempt and
outcome in the session/run note. No release deadline is imposed by missing
metadata, and missing metadata grants no implied disposal permission.
Release still requires the owner path in Post-merge steps and the full
pre-removal checklist.

## Reference

- Issue #916 (Wave6 fratricide follow-up): rule proposal, acceptance list,
  and sanitized attempt-vs-final evidence pointers (`/tmp/wave6/`, local-only).
- Attempt history stays local (`/tmp/`); killed prefixes are not results.
