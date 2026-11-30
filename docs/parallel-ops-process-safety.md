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

## Reference

- Issue #916 (Wave6 fratricide follow-up): rule proposal, acceptance list,
  and sanitized attempt-vs-final evidence pointers (`/tmp/wave6/`, local-only).
- Attempt history stays local (`/tmp/`); killed prefixes are not results.
