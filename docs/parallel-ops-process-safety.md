# Parallel-ops process safety (Issue #916)

Local opt-in parallel diagnostic drivers only. This rule governs ad-hoc
multi-agent / multi-run local probes that share one host (e.g. concurrent
long-budget tracer runs). It is a process-hygiene rule, not a release gate:
no ABI verification state changes, no gate relaxation.

## Stop rule (own-PID / own-PGID only)

1. **Record ownership at start.** Each driver records its own shell PID and
   PGID (`echo $$`, `ps -o pgid= -p $$`) before spawning work.
2. **Stop/kill ONLY own PID or own dedicated process group.**
   Prefer targeted `kill -- -<own-PGID>` (dedicated group) or `kill <own-PID>`.
3. **NEVER broad `pkill` / `killall` by binary-name pattern** on a shared
   host (e.g. `pkill -f <probe-name>`). A name pattern matches other agents'
   concurrent runs of the same probe binary and kills them (cross-agent
   fratricide; see #916 background).
4. **NEVER kill another agent's processes.** Orphan checks report remnants;
   they do not kill foreign PIDs.
5. **Timeouts reap own child/PGID only.** A timeout handler kills the child
   it spawned (stored PID) or its own dedicated PGID — never a name sweep.
6. **Child reaping.** Reap (wait on) own children so no zombies accumulate;
   a timeout that fires still reaps the child it stopped.
7. **Orphan check at driver end.** After the run, scoped read-only check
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
recorded PID/PGID, never by binary name.

## Reference

- Issue #916 (Wave6 fratricide follow-up): rule proposal, acceptance list,
  and sanitized attempt-vs-final evidence pointers (`/tmp/wave6/`, local-only).
- Attempt history stays local (`/tmp/`); killed prefixes are not results.
