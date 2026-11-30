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

States: `ACTIVE`, `PAUSED`, `HANDOFF`, `MERGED_RETAINED`, `RELEASED`,
`PROTECTED`. There is intentionally no `REVIEW_PENDING` / `MERGE_READY`
(PR state owns that) and no separate cleanup-eligible state (removal is a
manual owner act — `git worktree remove` is always denied through the
destructive-command hook, owner record or not).

### Creation record (when `git worktree add` is run)

Record in the session/run note (not in a shared registry):

- `origin/main` HEAD observed before branching (`git rev-parse origin/main`).
- Owner session id (pi run dir name) and worktree path.
- Worktree ↔ branch ↔ Issue ↔ PR mapping (one line, e.g.
  `wt-904-A ↔ agent/904-A ↔ #904 ↔ PR draft/NNN`).
- `temp-vs-ongoing` flag: `TEMP` (delete after merge) or `ONGOING`
  (retained baseline / toolchain / reference).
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

### Post-merge steps (owner session only, manual — hook denies automation)

1. Verify merge SHA on `main` (`git rev-parse main`, compare with PR merge
   commit); confirm no extra commits landed after the reviewed HEAD.
2. Owner verifies release: only the owning session releases its own tree;
   never release another agent's tree (process rule § stop-rule applies
   by analogy — orphan reports do not license foreign cleanup).
3. Manual release (outside hook scope, owner terminal only):
   `git worktree remove <path>` (refused by the hook by design, so run it
   in an owner-approved shell, never via the agent Bash tool),
   `git branch -d <branch>`, `git worktree prune --dry-run` review, then
   `git worktree prune`, re-list to confirm.
4. Record `RELEASED` (who/when/commands) or `MERGED_RETAINED` with reason +
   keep-until date. `PROTECTED` trees (`toolchain/`, baselines, disputed
   evidence) are never released without the naming owner's explicit note.

### Hold (no indefinite unknowns)

A held tree carries: reason, keep-list entry (`MERGED_RETAINED` or
`PROTECTED` + keep-until), and resume pointers (branch, HEAD, next step).
A hold without a keep-until date and a named owner is treated as `TEMP`
and must be resolved or released by the owner within the next round.

## Reference

- Issue #916 (Wave6 fratricide follow-up): rule proposal, acceptance list,
  and sanitized attempt-vs-final evidence pointers (`/tmp/wave6/`, local-only).
- Attempt history stays local (`/tmp/`); killed prefixes are not results.
