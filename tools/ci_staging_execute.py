"""Staging executor for the dev fast-feedback workflow (Issue #895).

Runs exactly the command set the shadow selector planned (optionally in parallel with --jobs) (plan.json from
`test_staging_select.py --json`, possibly narrowed by the label floor in
ci_staging_floor.py). It never invents commands: every argv must come from
the plan, and the plan's own vocabulary (make targets, scripts, unittest
patterns) is the only thing executed. First failure stops the run
(fail-closed); results are printed as a summary and recorded as JSON.

Advisory only: this executor backs the non-Required dev workflow. A GREEN
dev run is never full-regression evidence and never satisfies a Required
check; L3 success here still requires the Required CI matrix.
"""
import argparse
import json
import os
import subprocess
import sys
import signal
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from test_staging_select import FULL_L3_SEQUENCE  # noqa: E402 (read-only vocabulary)
from ci_staging_commands import is_canonical_argv, is_l4_sweep, resolve_argv  # noqa: E402 (shared R2-2 contract)
from ci_staging_commands import _allowed_make_targets  # noqa: E402 (same vocabulary)
from ci_staging_prep import prep_for  # noqa: E402 (fixture prep shape)
from ci_staging_dag import waves as _dag_waves  # noqa: E402
from ci_staging_realcore import (TEST_REAL_CORE_TARGET,
                                 deferred_plan_summary,
                                 is_test_real_core_command)


def _valid_argv(argv):
    """Legacy name kept for callers; now the shared canonical check."""
    return is_canonical_argv(argv)


def _as_text(value):
    """Partial subprocess text as str; TimeoutExpired carries bytes
    even in text mode, and a non-text payload must never raise here."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _resolve_argv(command, *, allow_l4=False):
    """argv for one effective-plan entry, or None when unexecutable.

    Shared contract with ci_staging_floor._entry_executable (see
    ci_staging_commands): argv must be exactly one canonical selector
    rendering and match the entry's descriptor keys; raw {"make":
    target} entries resolve to ["make", target] when the target is
    known. Anything else is unexecutable (fail-closed, never guessed).
    The manual-only L4 sweep needs allow_l4=True (granted only for the
    single explicitly opted-in trailing sweep); by default it does not
    resolve, so it can never run without opt-in.
    """
    return resolve_argv(command, allow_l4=allow_l4)


EFFECTIVE_LEVELS = ("L0", "L1", "L2", "L3")


def _plan_commands(plan):
    """The effective command list: `commands` (floor output) preferred,
    legacy `selected` (raw selector output) otherwise."""
    if not isinstance(plan, dict):
        return None
    commands = plan.get("commands", plan.get("selected"))
    return commands if isinstance(commands, list) else None


def _covered_make_targets(commands):
    """Make targets the command list provably runs (no guessing).

    The manual-only L4 sweep never counts toward L0-L3 coverage: it is
    an additive extension, never a Required substitute."""
    covered = set()
    for command in commands:
        if not isinstance(command, dict):
            continue
        if is_l4_sweep(command):
            continue
        if (isinstance(command.get("make"), str)
                and len(command) == 1
                and command["make"] in _allowed_make_targets()):
            covered.add(command["make"])
        argv = command.get("argv")
        if (_valid_argv(argv) and len(argv) == 2
                and argv[0] == "make"):
            covered.add(argv[1])
    return covered


def validate_handoff(plan, plan_path="plan"):
    """Fail-closed handoff check: (level, commands), or raise ValueError.

    The executed level is the declared effective level (floor output
    `effective_level`, legacy selector output `level`); it must be known.
    The command list must be non-empty (an empty set must never report
    GREEN having run nothing), every entry must be executable without
    guessing, and a declared L3 must cover the canonical full-L3
    sequence (the floor appends at most the manual-only L4 sweep).

    L4 gate (shared contract, R3): the manual-only sweep runs only with
    explicit opt-in (``l4_opt_in is True`` -- strictly the boolean True,
    so malformed values such as ``"true"``/``1`` do not opt in), only
    as exactly one entry, only in trailing position, and only when the
    entry itself strictly resolves with the L4 gate open. Any sweep
    without opt-in, any duplicate, any non-trailing sweep, or any
    malformed sweep entry raises (never runs). A strict opt-in without
    its sweep also raises (never GREEN without running the sweep)."""
    if not isinstance(plan, dict):
        raise ValueError(f"plan {plan_path} is not a JSON object")
    level = plan.get("effective_level", plan.get("level"))
    if level not in EFFECTIVE_LEVELS:
        raise ValueError(f"plan {plan_path} declares unknown level "
                         f"{level!r} (fail-closed: not executable)")
    commands = _plan_commands(plan)
    if not isinstance(commands, list) or len(commands) == 0:
        raise ValueError(f"plan {plan_path} has no command list "
                         "(fail-closed: an empty set must never "
                         "report GREEN)")
    # Bad entries are NOT filtered here: the run loop below stops at the
    # first unexecutable entry with a recorded failure and nonzero exit
    # (explicit failure, never a silent drop). Filtering them would hide
    # the mismatch between the declared plan and what actually ran.
    # L4 gate first (before the L3 coverage check, so a sweep can never
    # satisfy or smuggle past coverage): sweeps need explicit opt-in.
    l4_opt_in = plan.get("l4_opt_in") is True
    sweep_positions = [index for index, entry in enumerate(commands)
                       if is_l4_sweep(entry)]
    if l4_opt_in and not sweep_positions:
        raise ValueError(f"plan {plan_path} opts into the manual-only "
                         "L4 sweep but holds no sweep entry "
                         "(fail-closed: opt-in requires exactly one "
                         "trailing sweep)")
    if sweep_positions:
        if l4_opt_in is not True:
            raise ValueError(f"plan {plan_path} holds the manual-only "
                             "L4 sweep without explicit opt-in "
                             "(fail-closed: never runs without "
                             "labeled: ci:L4)")
        if len(sweep_positions) != 1 or sweep_positions[0] != len(commands) - 1:
            raise ValueError(f"plan {plan_path} holds a duplicate or "
                             "non-trailing L4 sweep (fail-closed: "
                             "genuine opt-in allows exactly one "
                             "trailing sweep)")
        if resolve_argv(commands[-1], allow_l4=True) is None:
            raise ValueError(f"plan {plan_path} holds a malformed L4 "
                             "sweep entry (fail-closed: never guessed)")
    if level == "L3":
        want = {entry["make"] for entry in FULL_L3_SEQUENCE}
        missing = want - _covered_make_targets(commands)
        if missing:
            raise ValueError(f"plan {plan_path} declares L3 but misses "
                             f"{sorted(missing)} (fail-closed: declared "
                             "level must equal the command set)")
    return level, commands



def _deferred_realcore_indices(commands, plan_path, enabled):
    """Validate opt-in deferral and return the exact entries to defer.

    Coverage validation deliberately runs before this helper: the canonical
    FULL_L3 plan still contains test-real-core. Deferral changes execution
    only, never what an L3 handoff must declare. More than one monolithic
    entry is ambiguous and therefore refused rather than silently narrowed.
    """
    indices = [index for index, command in enumerate(commands)
               if is_test_real_core_command(command)]
    if not enabled:
        return []
    if not indices:
        raise ValueError(f"plan {plan_path} opts into --defer-realcore-to-split "
                         "but has no monolithic {'make': 'test-real-core'} "
                         "entry (fail-closed)")
    if len(indices) != 1:
        raise ValueError(f"plan {plan_path} opts into --defer-realcore-to-split "
                         "but has multiple monolithic test-real-core entries "
                         "(fail-closed)")
    return indices


def _deferred_record(index, argvs):
    """Unstarted skip record for a command owned by the split workflow."""
    return {"argv": argvs[index], "exit_code": None,
            "note": deferred_plan_summary(),
            "started_at": None,
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "duration_s": None}


def _execute_serial(plan_path, results_path, require_cc65, plan, level, selected,
                    l4_opt_in, argvs, env, deferred_indices=()):
    results_list = [None] * len(selected)
    deferred = set(deferred_indices)
    for index in deferred:
        results_list[index] = _deferred_record(index, argvs)
    code = 0
    n = len(selected)
    # Fill results in plan order; track started/finished.
    for index, command in enumerate(selected):
        if index in deferred:
            continue
        argv = argvs[index]
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        start = time.monotonic()
        if argv is None:
            finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            results_list[index] = {"argv": None, "exit_code": None,
                                 "note": "not an executable entry",
                                 "started_at": started_at,
                                 "finished_at": finished_at,
                                 "duration_s": round(time.monotonic()-start,3)}
            code = 1
            break
        try:
            print(f"+ {' '.join(argv)}", flush=True)
            proc = subprocess.run(argv, env=env, capture_output=True,
                                  text=True, timeout=3600)
            note = (proc.stdout + proc.stderr)[-500:]
            print(f"= exit {proc.returncode} ({' '.join(argv)})", flush=True)
            finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            results_list[index] = {"argv": argv, "exit_code": proc.returncode,
                                 "note": note, "started_at": started_at,
                                 "finished_at": finished_at,
                                 "duration_s": round(time.monotonic()-start,3)}
            if proc.returncode != 0:
                code = proc.returncode
                break
        except subprocess.TimeoutExpired as error:
            # TimeoutExpired is a SubprocessError and carries the partial
            # output captured before the kill; retain it (same contract as
            # the parallel path) instead of a generic start-failure note.
            finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            note = "timed out after 3600s"
            partial = (_as_text(error.stdout)
                       + _as_text(error.stderr))[-500:]
            if partial:
                note += f"; output: {partial}"
            results_list[index] = {"argv": argv, "exit_code": None,
                                 "note": note,
                                 "started_at": started_at,
                                 "finished_at": finished_at,
                                 "duration_s": round(time.monotonic()-start,3)}
            code = 1
            break
        except (OSError, subprocess.SubprocessError) as error:
            finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            results_list[index] = {"argv": argv, "exit_code": None,
                                 "note": f"could not start: {error}",
                                 "started_at": started_at,
                                 "finished_at": finished_at,
                                 "duration_s": round(time.monotonic()-start,3)}
            code = 1
            break
    results = {"level": level, "advisory_only": True,
               "commands": [r for r in results_list if r is not None]}
    with open(results_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return code


def execute(plan_path, results_path, require_cc65=True, jobs=1,
            defer_realcore_to_split=False):
    """Run every planned command in order. Returns 0 iff all succeed.

    With ``defer_realcore_to_split``, the monolithic test-real-core entry is
    validated as part of the plan but recorded as an unstarted
    ``deferred-to-split`` skip; the staging workflow's isolated split jobs own
    its execution. The deferred entry never affects this process's exit code.
    """
    with open(plan_path, encoding="utf-8") as fh:
        plan = json.load(fh)
    level, selected = validate_handoff(plan, plan_path)
    deferred_indices = _deferred_realcore_indices(
        selected, plan_path, defer_realcore_to_split)
    # Defense in depth: the run loop re-applies the same L4 gate, so a
    # sweep resolves only as the single opted-in trailing entry (the
    # handoff above already rejected every other sweep shape).
    l4_opt_in = plan.get("l4_opt_in") is True
    env = dict(os.environ)
    if require_cc65:
        env["OSS_PCE_REQUIRE_CC65"] = "1"

    allow_l4_for = {}
    for index, command in enumerate(selected):
        allow_l4_for[index] = (l4_opt_in and is_l4_sweep(command)
                               and index == len(selected) - 1)

    argvs = []
    for index, command in enumerate(selected):
        argvs.append(_resolve_argv(command, allow_l4=allow_l4_for[index]))

    if jobs <= 1:
        return _execute_serial(plan_path, results_path, require_cc65, plan,
                               level, selected, l4_opt_in, argvs, env,
                               deferred_indices)

    n = len(selected)
    results_list = [None] * n
    deferred = set(deferred_indices)
    for index in deferred:
        results_list[index] = _deferred_record(index, argvs)
    code = 0
    cancel_event = threading.Event()
    stopped = False
    stop_lock = threading.Lock()

    def _iso():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _publish_stop():
        """Idempotent fail-stop publication: stopped + cancel_event together."""
        nonlocal stopped
        with stop_lock:
            if not stopped:
                stopped = True
                cancel_event.set()

    def _admit():
        """Spawn permit: False iff a prior failure already stopped the run."""
        with stop_lock:
            return not stopped

    def _skip_record(argv, note):
        """Unstarted/stopped skip: never attempted, so never stamps started_at."""
        return {"argv": argv, "exit_code": None,
                "note": note,
                "started_at": None, "finished_at": _iso(),
                "duration_s": None}

    def _kill(proc):
        kill_failed = False
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            kill_failed = True
            try:
                proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        return kill_failed

    def _drain_after_kill(proc, timeout=10):
        """Kill the process group, then reap the direct child.

        Shared by the timeout / cancel / run_failed paths (R3-2): kill
        alone never proves reaping, and a second failing communicate()
        must still fall back to wait(). Returns (stdout, stderr,
        kill_failed, reap_failed). Cleanup errors never propagate; a
        failed reap is reported explicitly via reap_failed instead of
        masquerading as success."""
        stdout, stderr = "", ""
        try:
            kill_failed = _kill(proc)
        except Exception:
            kill_failed = True
        reap_failed = False
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except Exception:
            try:
                proc.wait(timeout=5)
            except Exception:
                reap_failed = True
        try:
            alive = (proc.poll() is None
                     if hasattr(proc, "poll")
                     else proc.returncode is None)
        except Exception:
            alive = True
        if alive:
            reap_failed = True
        return stdout, stderr, kill_failed, reap_failed

    def _run_one(index):
        proc_cell = [None]
        started_cell = [None]
        try:
            return _run_one_impl(index, _proc_cell=proc_cell,
                                 _started_cell=started_cell)
        except Exception as error:  # noqa: BLE001
            # F-001: post-spawn cleanup escape must not orphan the child
            # group and must not rewrite an admitted stamp to None.
            # R4-1: publish at recognition (before the possibly blocking
            # cleanup below) so no new admission happens while this
            # worker's cleanup is still in flight.
            try:
                _publish_stop()
            except Exception:
                pass
            proc = proc_cell[0]
            if proc is not None:
                try:
                    try:
                        alive = (proc.poll() is None
                                 if hasattr(proc, "poll")
                                 else proc.returncode is None)
                    except Exception:
                        alive = True
                    if alive:
                        try:
                            _kill(proc)
                        except Exception:
                            pass
                        try:
                            try:
                                proc.communicate(timeout=10)
                            except Exception:
                                try:
                                    proc.wait(timeout=5)
                                except Exception:
                                    pass
                        except Exception:
                            pass
                except Exception:
                    pass
            try:
                finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            except Exception:
                finished_at = "unknown"
            try:
                _publish_stop()
            except Exception:
                pass
            started_at = started_cell[0]
            if started_at is not None:
                return index, {"argv": argvs[index], "exit_code": None,
                               "note": f"attempted, cleanup exception: {error}",
                               "started_at": started_at, "finished_at": finished_at,
                               "duration_s": None}
            return index, {"argv": argvs[index], "exit_code": None,
                           "note": f"unhandled exception: {error}",
                           "started_at": None, "finished_at": finished_at,
                           "duration_s": None}

    def _run_one_impl(index, _proc_cell=None, _started_cell=None):
        argv = argvs[index]
        # Admission gate BEFORE stamping, printing, or spawning: a worker
        # that loses the race with fail-stop never attempts the command.
        if not _admit():
            return index, _skip_record(
                argv, "skipped: stopped after a prior failure")
        started_at = _iso()
        if _started_cell is not None:
            _started_cell[0] = started_at
        start = time.monotonic()
        if argv is None:
            finished_at = _iso()
            # Unexecutable entry: attempted (stamped) and terminally
            # failing, so publish stop before returning.
            _publish_stop()
            return index, {"argv": None, "exit_code": None,
                           "note": "not an executable entry",
                           "started_at": started_at,
                           "finished_at": finished_at,
                           "duration_s": round(time.monotonic() - start, 3)}
        print(f"+ {' '.join(argv)}", flush=True)
        # Second admission check immediately before spawn (R3-1): a
        # sibling may have published fail-stop while this worker was
        # suspended at stamping/printing. A loser here never calls
        # Popen, keeping its truthful (post-admission) stamp.
        if not _admit() or cancel_event.is_set():
            finished_at = _iso()
            _publish_stop()
            return index, {"argv": argv, "exit_code": None,
                           "note": "cancelled: stopped after a prior failure",
                           "started_at": started_at,
                           "finished_at": finished_at,
                           "duration_s": round(time.monotonic() - start, 3)}
        proc = None
        stdout = ""
        stderr = ""
        exit_code = None
        note = ""
        timed_out = False
        cancelled = False
        run_failed = False
        try:
            proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True,
                                    start_new_session=True)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            finished_at = _iso()
            _publish_stop()
            return index, {"argv": argv, "exit_code": None,
                           "note": f"could not start: {error}",
                           "started_at": started_at,
                           "finished_at": finished_at,
                           "duration_s": round(time.monotonic() - start, 3)}
        if _proc_cell is not None:
            _proc_cell[0] = proc
        if cancel_event.is_set():
            # Stop published during spawn: publish (idempotent) before
            # the kill + reap, with the truthful (post-admission) stamp;
            # never report success.
            try:
                _publish_stop()
            except Exception:
                pass
            _, _, kill_failed, reap_failed = _drain_after_kill(proc)
            finished_at = _iso()
            _publish_stop()
            suffix = (" (kill_failed)" if kill_failed else "")
            suffix += (" (reap_failed)" if reap_failed else "")
            return index, {"argv": argv, "exit_code": None,
                           "note": ("cancelled: stopped after a prior failure"
                                      + suffix),
                           "started_at": started_at,
                           "finished_at": finished_at,
                           "duration_s": round(time.monotonic() - start, 3)}
        deadline = start + 3600
        try:
            while True:
                if cancel_event.is_set():
                    cancelled = True
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
                try:
                    stdout, stderr = proc.communicate(timeout=1)
                    break
                except subprocess.TimeoutExpired as exc:
                    # communicate() is retryable after a timeout and
                    # its buffer is cumulative, so keep the latest
                    # partial text as a fallback by assignment (never
                    # concatenation: a successful retry returns the
                    # full output and would duplicate the prefix).
                    partial_out = _as_text(exc.stdout)
                    partial_err = _as_text(exc.stderr)
                    if partial_out:
                        stdout = partial_out
                    if partial_err:
                        stderr = partial_err
                    continue
        except Exception as error:  # noqa: BLE001
            # Preserve the original failure; cleanup below appends
            # kill/reap status without erasing this reason.
            note = f"could not run: {error}"
            run_failed = True
        if cancelled or timed_out or run_failed:
            # R4-1: publish fail-stop at recognition, BEFORE the
            # (possibly blocking) kill + reap cleanup, so the supervisor
            # cannot admit or top up new work while cleanup is still in
            # flight. Idempotent; the cancelled path's stop is already
            # set, the timeout/run_failed paths set it here first.
            try:
                _publish_stop()
            except Exception:
                pass
            # Centralized kill + reap for every abnormal path (R3-2):
            # kill success and reap success are tracked separately, a
            # second failing communicate() still falls back to wait(),
            # and an unreaped child is recorded explicitly.
            drained_out, drained_err, kill_failed, reap_failed = \
                _drain_after_kill(proc)
            # The drain is a final read of the same cumulative buffer:
            # prefer it, and fall back to the last TimeoutExpired
            # partial when the drain itself failed.
            if drained_out:
                stdout = drained_out
            if drained_err:
                stderr = drained_err
            kill_mark = "; kill_failed" if kill_failed else ""
            reap_mark = "; reap_failed" if reap_failed else ""
            if cancelled:
                note = ("cancelled: stopped after a prior failure"
                        + (" (kill_failed)" if kill_failed else "")
                        + (" (reap_failed)" if reap_failed else ""))
            elif timed_out:
                note = ("timed out after 3600s"
                        + (" (kill_failed)" if kill_failed else "")
                        + (" (reap_failed)" if reap_failed else ""))
            else:
                note = (note + kill_mark + reap_mark
                        if note else (kill_mark.lstrip("; ")
                                     + reap_mark))
            # Keep partial output visible in the failure record: it is
            # otherwise discarded exactly when the process was killed.
            output_tail = (stdout + stderr)[-500:]
            if output_tail:
                note += f"; output: {output_tail}"
        if note == "":
            note = (stdout + stderr)[-500:]
        if proc is not None:
            if timed_out or cancelled or run_failed:
                exit_code = None
            elif proc.returncode is not None:
                exit_code = proc.returncode
            else:
                try:
                    exit_code = proc.wait(timeout=10)
                except Exception:
                    exit_code = None
        if not cancelled and not timed_out and exit_code is not None:
            print(f"= exit {exit_code} ({' '.join(argv)})", flush=True)
        finished_at = _iso()
        if exit_code is None or exit_code != 0:
            # Every failing terminal path publishes stop before returning
            # (nonzero/None exit, timeout, cancel, run failure); the
            # supervisor keeps its own redundant check below.
            _publish_stop()
        return index, {"argv": argv, "exit_code": exit_code,
                       "note": note,
                       "started_at": started_at,
                       "finished_at": finished_at,
                       "duration_s": round(time.monotonic() - start, 3)}

    from collections import deque
    wave_list = _dag_waves(selected)
    for wi, wave in enumerate(wave_list):
        with stop_lock:
            if stopped:
                break
        # Run this wave with bounded concurrency, topping up lazily in
        # plan order: a pending entry is submitted only while no failure
        # has stopped the run, so a fail-stop never spawns losers.
        maxw = max(1, min(jobs, len(wave)))
        import concurrent.futures
        # Manual pool lifecycle (R3-1): the supervisor fail-stop is
        # published BEFORE the executor shutdown wait, never after it.
        # A `with` block would run shutdown(wait=True) before the
        # except body; here publish/cancel precede shutdown (finally).
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=maxw)
        pending = deque(idx for idx in wave if idx not in deferred)
        in_flight = set()
        submitted = {}
        supervisor_error = None
        try:
            with stop_lock:
                initial = 0 if stopped else min(maxw, len(pending))
            for _ in range(initial):
                idx0 = pending.popleft()
                try:
                    fut = pool.submit(_run_one, idx0)
                except Exception:
                    pending.appendleft(idx0)
                    raise
                in_flight.add(fut)
                submitted[fut] = idx0
            while in_flight:
                done, _not = concurrent.futures.wait(
                    in_flight,
                    return_when=concurrent.futures.FIRST_COMPLETED)
                for fut in done:
                    in_flight.discard(fut)
                    idx_hint = submitted.pop(fut, None)
                    if fut.cancelled():
                        # F-002: cancelled-not-started is a clean skip;
                        # leave the slot None for end-fill (None stamp).
                        continue
                    try:
                        idx, res = fut.result()
                    except concurrent.futures.CancelledError:
                        # F-002: explicit clean skip, never
                        # 'unhandled exception: CancelledError'.
                        continue
                    except Exception as error:
                        # R4-1: an unexpected collect failure is itself a
                        # terminal signal: publish stop and cancel
                        # outstanding futures instead of silently
                        # continuing admission/top-up. CancelledError stays
                        # the clean F-002 skip path above and never lands
                        # here as an abnormal failure.
                        try:
                            _publish_stop()
                        except Exception:
                            pass
                        for other in list(in_flight):
                            try:
                                other.cancel()
                            except Exception:
                                pass
                        if (idx_hint is not None
                                and results_list[idx_hint] is None):
                            results_list[idx_hint] = _skip_record(
                                argvs[idx_hint],
                                "unhandled supervisor collect "
                                f"exception: {error}")
                            if code == 0:
                                code = 1
                        continue
                    results_list[idx] = res
                    if code == 0 and res.get("exit_code") != 0:
                        fail_code = res.get("exit_code")
                        code = fail_code if fail_code is not None else 1
                        # Redundant supervisor-side publication (the
                        # worker already published); belt-and-braces
                        # cancel of not-yet-started futures.
                        _publish_stop()
                        for other in list(in_flight):
                            try:
                                other.cancel()
                            except Exception:
                                pass
                with stop_lock:
                    if stopped or not pending:
                        top_up = None
                    else:
                        top_up = pending.popleft()
                if top_up is not None:
                    try:
                        fut = pool.submit(_run_one, top_up)
                    except Exception:
                        pending.appendleft(top_up)
                        raise
                    in_flight.add(fut)
                    submitted[fut] = top_up
        except Exception as error:  # noqa: BLE001
            supervisor_error = error
            # Fail-stop FIRST (before the shutdown wait below): prompt
            # cancel, no further admission, running workers take their
            # kill + reap paths via cancel_event.
            try:
                _publish_stop()
            except Exception:
                pass
            for fut in list(in_flight):
                try:
                    fut.cancel()
                except Exception:
                    pass
        finally:
            try:
                pool.shutdown(wait=True)
            except Exception:
                pass
        if supervisor_error is not None:
            # Preserve completed and reaped worker results (including
            # admitted started_at) collected after the shutdown wait;
            # only truly unstarted slots become supervisor skips.
            for fut, idx_hint in list(submitted.items()):
                if results_list[idx_hint] is not None:
                    continue
                try:
                    if fut.cancelled():
                        continue
                except Exception:
                    pass
                try:
                    idx, res = fut.result(timeout=0)
                except concurrent.futures.CancelledError:
                    continue
                except Exception:
                    continue
                else:
                    results_list[idx] = res
            for idx in wave:
                if results_list[idx] is None:
                    results_list[idx] = _skip_record(
                        argvs[idx],
                        f"not executed: supervisor exception: "
                        f"{supervisor_error}")
            if code == 0:
                code = 1
            break
        # If failure occurred, cancel already set; ensure remaining in wave finish.
    # Mark unexecuted entries as failures.
    for index in range(n):
        if results_list[index] is None:
            results_list[index] = _skip_record(
                argvs[index], "not executed: stopped after first failure")
            if code == 0:
                code = 1

    results = {"level": level, "advisory_only": True,
               "commands": [r for r in results_list if r is not None]}
    with open(results_path, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, sort_keys=True)
        fh.write("\n")
    return code


def _is_deferred_result(command):
    """True only for the executor's own unstarted real-core deferral."""
    return (command.get("note") == deferred_plan_summary()
            and command.get("argv") == ["make", TEST_REAL_CORE_TARGET]
            and command.get("exit_code") is None
            and command.get("started_at") is None)


def render(results):
    """Human-readable execution report. Pure function."""
    lines = [f"staging execution (level {results.get('level')}, advisory)"]
    failed = [c for c in results.get("commands", [])
              if c.get("exit_code") != 0 and not _is_deferred_result(c)]
    for command in results.get("commands", []):
        lines.append(f"- exit {command.get('exit_code')}: "
                     f"{' '.join(command.get('argv') or [])}")
    if failed:
        lines.append(f"FAILED: {len(failed)} command(s) failed; "
                     "stopping at the first failure (fail-closed)")
    else:
        commands = results.get("commands", [])
        deferred = sum(_is_deferred_result(c) for c in commands)
        lines.append(f"GREEN: {len(commands) - deferred} "
                     "command(s) executed"
                     + (f"; {deferred} deferred-to-split" if deferred else "")
                     + "; advisory only, never Required evidence")
    return "\n".join(lines) + "\n"


def _parse_expect_flag(value, name):
    """Strict digit parse for an --expect-* flag (None = unchecked).

    The workflow feeds these from the plan-job outputs; only the exact
    digits "1"/"0" are meaningful (Issue #910, R6-1 case-invariant
    digit protocol). Anything else present (empty from a missing
    output, a word-protocol typo like "true", trailing space) raises
    -- a silent default here could run the wrong fixture set after
    validation claimed OK.
    """
    if value is None:
        return None
    if value == "1":
        return True
    if value == "0":
        return False
    raise ValueError(f"invalid --{name} value {value!r} "
                     "(fail-closed: expected '1' or '0')")


def validate_only(plan_path, expect_build=None, expect_dev_rom=None,
                  defer_realcore_to_split=False):
    """Handoff + prep-shape check with zero subprocess calls.

    Runs validate_handoff() (declared level, non-empty command list,
    L3 coverage, L4 gate), then STRICTLY resolves every entry through
    the shared executor resolver (resolve_argv + the L4 gate -- the
    same path execute() uses, never a second vocabulary), then
    prep_for() (every entry provisionally provisionable), then -- when
    the caller passes them -- compares the computed fixture needs
    against the plan-job --expect-build/--expect-dev-rom outputs. Any
    refusal (including a prep mismatch or an invalid expectation)
    raises BEFORE any fixture side effect: zero subprocess, zero prep
    either way. Returns (level, count). Raises OSError/ValueError on
    any refusal -- before any fixture build, so a bad handoff fails
    before setup, never after it. With ``defer_realcore_to_split`` the
    monolithic entry remains part of handoff/L3/prep validation and is only
    marked for execution deferral; this path still spawns nothing.
    """
    with open(plan_path, encoding="utf-8") as fh:
        plan = json.load(fh)
    level, commands = validate_handoff(plan, plan_path)
    _deferred_realcore_indices(
        commands, plan_path, defer_realcore_to_split)
    # Strict per-entry resolution BEFORE any prep: validate_handoff
    # accepts entries the run loop would refuse loudly (e.g. unknown
    # binaries), so re-check every entry here with the exact resolver
    # execute() applies -- including the L4 gate for the single
    # explicitly opted-in trailing sweep. Anything unresolvable
    # raises before prep_for runs (fail-closed, never guessed).
    l4_opt_in = plan.get("l4_opt_in") is True
    for index, entry in enumerate(commands):
        allow_l4 = (l4_opt_in and is_l4_sweep(entry)
                    and index == len(commands) - 1)
        if _resolve_argv(entry, allow_l4=allow_l4) is None:
            raise ValueError(
                f"plan {plan_path} entry {index} {entry!r} is not "
                "resolvable through the shared executor contract "
                "(fail-closed: never guessed, never prepped)")
    want_build = _parse_expect_flag(expect_build, "expect-build")
    want_dev_rom = _parse_expect_flag(expect_dev_rom, "expect-dev-rom")
    prep = prep_for(commands)
    if want_build is not None and prep["build"] != want_build:
        raise ValueError(
            f"plan {plan_path} prep mismatch: computed "
            f"build={prep['build']} but --expect-build={expect_build!r} "
            "(fail-closed: plan-job outputs disagree with the handoff)")
    if want_dev_rom is not None and prep["dev_rom"] != want_dev_rom:
        raise ValueError(
            f"plan {plan_path} prep mismatch: computed "
            f"dev-rom={prep['dev_rom']} but "
            f"--expect-dev-rom={expect_dev_rom!r} (fail-closed: "
            "plan-job outputs disagree with the handoff)")
    build_need = "yes" if prep["build"] else "no"
    dev_need = "yes" if prep["dev_rom"] else "no"
    print(f"handoff OK: level {level}, {len(commands)} command(s); "
          f"prep setup=yes, build={build_need}, dev-rom={dev_need}")
    return level, len(commands)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="selector plan JSON")
    parser.add_argument("--results-out", required=True)
    parser.add_argument("--summary-out", default=None)
    parser.add_argument("--no-require-cc65", action="store_true")
    parser.add_argument("--jobs", type=int, default=1,
                        choices=(1, 2, 4, 8, 16),
                        help="parallel job count (default 1 = serial)")
    parser.add_argument("--defer-realcore-to-split", action="store_true",
                        help="validate but do not execute the monolithic "
                             "test-real-core entry; isolated staging split "
                             "jobs own it (L3 workflow wiring only)")
    parser.add_argument("--validate-only", action="store_true",
                        help="check the handoff (and fixture prep shape) "
                             "without running anything: exit 0 iff the "
                             "plan would execute, nonzero otherwise, with "
                             "zero subprocess calls either way")
    parser.add_argument("--expect-build", default=None,
                        help="plan-job needs_build output ('1'/'0'): "
                             "the computed prep build need must match, "
                             "else exit 1 pre-prep")
    parser.add_argument("--expect-dev-rom", default=None,
                        help="plan-job needs_dev_rom output ('1'/'0'): "
                             "the computed prep dev-rom need must match, "
                             "else exit 1 pre-prep")
    args = parser.parse_args(argv)
    if args.validate_only:
        try:
            validate_only(args.plan, expect_build=args.expect_build,
                          expect_dev_rom=args.expect_dev_rom,
                          defer_realcore_to_split=args.defer_realcore_to_split)
        except (OSError, ValueError) as error:
            print(f"staging execute: invalid plan: {error}", file=sys.stderr)
            return 1
        return 0
    try:
        code = execute(args.plan, args.results_out,
                       require_cc65=not args.no_require_cc65,
                       jobs=args.jobs,
                       defer_realcore_to_split=args.defer_realcore_to_split)
    except (OSError, ValueError) as error:
        print(f"staging execute: invalid plan: {error}", file=sys.stderr)
        return 1
    try:
        with open(args.results_out, encoding="utf-8") as fh:
            results = json.load(fh)
    except (OSError, ValueError):
        results = {"level": "?", "commands": []}
    report = render(results)
    if args.summary_out is not None:
        try:
            with open(args.summary_out, "w", encoding="utf-8") as fh:
                fh.write(report)
        except OSError as error:
            print(f"staging execute: cannot write summary: {error}",
                  file=sys.stderr)
            return 1
    else:
        sys.stdout.write(report)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
