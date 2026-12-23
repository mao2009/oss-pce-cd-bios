"""Process-isolation boundary for one host-model observation (Issue #173).

The in-process hard deadline (``hardstop.py``) is a last resort, not an
isolation boundary: a non-cooperating executor shares the parent's address
space and can install handlers, spawn threads or children, or corrupt state.
This module runs one executor callable in a separate child process that leads
its own session and process group, and keeps the deadline in the parent.

Design:

- **Parent deadline authority.** The parent starts a monotonic clock before the
  fork and never learns the deadline from the child. The child cannot extend,
  cancel or fake it; a late result is discarded because the deadline is checked
  before every wait.
- **Group teardown.** On deadline expiry the parent sends ``SIGKILL`` to the
  child's process group (never a broad pattern match) and to the child itself
  (covering the fork-to-``setsid`` window) *while the child is still
  unreaped*, so its PID -- and therefore the group id -- cannot have been
  reused. It then reaps the child and only *queries* ``killpg(pgid, 0)`` until
  ``ESRCH`` with a bounded wait. A surviving group is a fixed abort, never a
  second signal to a possibly unrelated group. The same ordering holds on
  every exceptional exit path.
- **Untrusted result.** The child's result crosses a pipe as versioned JSON and
  is validated field by field in the parent. A child cannot claim a return the
  parent cannot corroborate: an unproven claim is cleared and becomes a fixed
  abort.
- **BRAM protection.** The parent pins the original and disposable image with
  :class:`refobs.isolation.BramIsolation` before the fork, hands the child only
  the disposable working path, and re-verifies both after the child is reaped.
  A changed original or image wins over any executor-derived abort, and only
  changed-region lengths (from ``refobs.isolation.changed_region_lengths`` via
  ``IsolationReport``) are published, never bytes or offsets.
- **No fallback.** When the platform cannot fork, when this is not the main
  thread, or when process groups are unavailable, the run refuses with a fixed
  code. It never silently runs the executor in-process.
- **One executor classification.** The marker is classified exactly as in the
  runner: an unmarked (or spoofed) executor is refused and genuine execution
  stays disabled.
- **Minimal descriptor inheritance.** The child keeps only stdin/stdout/stderr
  and the one result-pipe write end it needs. Every other inherited descriptor
  is closed by ``/proc/self/fd`` enumeration -- the pinned BRAM descriptor
  included, because the working image crosses the boundary as a path, not as a
  descriptor -- and a sweep that cannot prove closure refuses instead of
  running the executor with an unknown inherited set.
- **Mediated child.** When the caller passes ``policy`` and ``permit``, the
  child enforces entry preflight, the ``MediatedMachine`` MMIO pre-block and
  the ``InstructionMeter`` under the budget. The parent re-validates the
  record: permit entry, every MMIO write against its own allowlist, the
  instruction count against the limit and the child's meter count, fixed
  abort codes only, and no return claim after an abort.

This is a host model. It runs no reference callee, touches no ``./rom`` input,
opens no network, and uses no emulator. It is not a sandbox against a hostile
child that deliberately escapes via ptrace or by writing outside its group; it
is an isolation boundary for a non-cooperating but ordinary executor.

``fork`` requires a single-threaded parent to be fully safe. The run refuses
off the main thread and refuses when any other non-daemon Python thread is
alive. By default a live daemon thread is accepted under the documented
background-I/O assumption and the kernel task table is not inspected, exactly
as before the strict conditions were added. With ``strict=True`` a live daemon
thread additionally requires the explicit :data:`DAEMON_REAPER_OWNERSHIP`
declaration -- a daemon that waits for children would break the PID
reservation the teardown relies on -- and on platforms that expose
``/proc/self/task`` the kernel task table is compared with
``threading.enumerate()``: a task with no Python thread was created outside the
interpreter, could reap our children and is refused. Strict mode is opt-in
because an unrelated thread in the host process does not make the default
boundary unsafe in the way that the non-daemon condition does. Threads created
outside Python on other platforms, and what a declared or undeclared thread may
do in the future, cannot be detected: the integration that wires this module
into a real executor must guarantee a single-reaper parent (or use a different
isolation design), and this module does not claim that guarantee.
"""
import errno
import json
import os
import select
import signal
import stat
import threading
import time
from dataclasses import dataclass, replace

from .contract import EntryState, Limits, Observation, Permit, Refused
from .executors import GENUINE, NATIVE, UNKNOWN, classify_executor
from .mediated import InstructionMeter, MediatedMachine
from .preflight import IRQ_MASK_BIT
from .sanitize import sanitize_code

__all__ = [
    "ChildContext",
    "DAEMON_REAPER_OWNERSHIP",
    "ProcessIsolation",
    "ProcessOutcome",
    "process_isolation_supported",
]

# Explicit caller declaration that every live daemon thread in this process is
# background I/O that never calls wait()/waitpid()/waitid(). The declaration is
# trusted, never verified: nothing in Python exposes what another thread will
# do with a child PID.
DAEMON_REAPER_OWNERSHIP = "daemon-threads-do-not-reap-children/v1"

# -- fixed abort codes ------------------------------------------------------
# Every code is a fixed token. Nothing derived from the child (paths, values,
# signal numbers, exit codes, exception text) is ever reported.
ABORT_UNAVAILABLE = "PROCESS_ISOLATION_UNAVAILABLE"
ABORT_SPAWN_FAILED = "PROCESS_SPAWN_FAILED"
ABORT_DEADLINE = "PROCESS_DEADLINE_EXCEEDED"
ABORT_SIGNALED = "PROCESS_SIGNALED"
ABORT_EXIT_STATUS = "PROCESS_EXIT_STATUS"
ABORT_RESULT_MISSING = "PROCESS_RESULT_MISSING"
ABORT_RESULT_MALFORMED = "PROCESS_RESULT_MALFORMED"
ABORT_GROUP_NOT_REAPED = "PROCESS_GROUP_NOT_REAPED"
ABORT_BRAM_MISSING = "BRAM_ISOLATION_MISSING"
ABORT_BRAM_MISMATCH = "BRAM_ISOLATION_MISMATCH"
ABORT_BRAM_REPLACED = "BRAM_IMAGE_REPLACED"
ABORT_FD_SWEEP = "PROCESS_FD_SWEEP_UNAVAILABLE"
ABORT_BRAM_CHECK_EXCEPTION = "BRAM_CHECK_EXCEPTION"
ABORT_BRAM_MALFORMED = "BRAM_CHECK_MALFORMED"
ABORT_BRAM_ORIGINAL_CHANGED = "BRAM_ORIGINAL_CHANGED"
ABORT_BRAM_CHANGED = "BRAM_CHANGED"
ABORT_ENTRY_MISMATCH = "OBSERVATION_ENTRY_MISMATCH"
ABORT_EXIT_MISMATCH = "OBSERVATION_EXIT_MISMATCH"
ABORT_IRQ_UNMASKED = "IRQ_UNMASKED_AFTER_RUN"
ABORT_MALFORMED = "OBSERVATION_MALFORMED"
ABORT_INSTRUCTION_LIMIT = "INSTRUCTION_LIMIT_EXCEEDED"
ABORT_INSTRUCTION_MISMATCH = "INSTRUCTION_CHARGE_MISMATCH"
ABORT_EXECUTOR_UNMARKED = "EXECUTOR_UNMARKED"
ABORT_GENUINE_DISABLED = "GENUINE_EXECUTION_DISABLED"
ABORT_EXCEPTION = "EXECUTOR_EXCEPTION"
ABORT_RETURN_WITHOUT_EXIT = "RETURN_WITHOUT_EXIT"
ABORT_PROVEN_WITHOUT_RETURN = "RETURN_PROVEN_WITHOUT_RETURN"
ABORT_PROVEN_WITHOUT_EXIT = "RETURN_PROVEN_WITHOUT_EXIT"

# -- child protocol ---------------------------------------------------------
# One versioned JSON record over a pipe. The header lets the parent reject a
# truncated or foreign payload before it parses anything.
_VERSION = 1
_HEADER = b"REFORS-PROCESS-1\n"
_MAX_RESULT_BYTES = 1 << 20
_MAX_COUNT = (1 << 63) - 1
_MAX_ENTRIES = 0x10000

# -- teardown bounds --------------------------------------------------------
# Bounded, monotonic-clock waits. The real clock is used here on purpose: the
# teardown must stay bounded even if a caller injects a clock for the deadline.
_GROUP_GONE_SECONDS = 2.0
_POLL_SECONDS = 0.01


def _declares_daemon_reaper_ownership(value):
    """True only for the exact declaration token, never a look-alike."""
    return type(value) is str and value == DAEMON_REAPER_OWNERSHIP


def _unseen_kernel_tasks():
    """Kernel tasks with no live Python thread, or ``None`` when not exposed.

    On Linux every thread is a task under ``/proc/self/task``. A task that
    ``threading.enumerate()`` does not account for was created outside the
    interpreter (a C library, another runtime); it could call ``wait()`` and
    reap our children, and its intent cannot be inspected. The count is a
    snapshot -- threads start and exit concurrently -- so a positive count is
    refused rather than explained away. A negative count means the two
    observations disagreed (a Python thread appeared between them); it is
    returned as is, never clamped to zero, so the caller refuses it too
    instead of reading an inconsistent snapshot as proof of absence.
    Platforms without ``/proc`` cannot answer (``None``): that stays the
    documented limitation, not a proof.
    """
    try:
        entries = os.listdir("/proc/self/task")
    except OSError:
        return None
    known = sum(1 for thread in threading.enumerate() if thread.is_alive())
    return len(entries) - known


def _no_competing_reaper_thread(daemon_reaper_ownership=None, *, strict=False):
    """True when no other live thread could reap our children.

    A non-daemon thread always refuses. By default (``strict=False``) a live
    daemon thread is accepted under the legacy background-I/O assumption and
    the kernel task table is not consulted. With ``strict=True`` a live daemon
    thread additionally requires :data:`DAEMON_REAPER_OWNERSHIP`, and kernel
    tasks with no Python thread are refused where the platform exposes them.
    The declaration is trusted, not verified: a daemon that waits for children
    would break the ownership contract and cannot be detected.
    """
    declared = _declares_daemon_reaper_ownership(daemon_reaper_ownership)
    for thread in threading.enumerate():
        if thread is threading.main_thread() or not thread.is_alive():
            continue
        if not thread.daemon:
            return False
        if strict and not declared:
            return False
    if not strict:
        return True
    unseen = _unseen_kernel_tasks()
    # Only an exact match is a pass: a positive count is an unrepresented
    # task and a negative one is an inconsistent snapshot.
    return unseen is None or unseen == 0


def process_isolation_supported(*, daemon_reaper_ownership=None, strict=False):
    """True when this platform/thread can fork into its own process group.

    Default enforcement is the pre-existing contract: main thread, and no
    other live non-daemon Python thread. Daemon threads keep the documented
    background-I/O assumption and the kernel task table is not inspected.

    ``strict=True`` opts into the stricter ownership conditions: a live daemon
    thread requires ``daemon_reaper_ownership`` to be
    :data:`DAEMON_REAPER_OWNERSHIP`, and kernel tasks with no live Python
    thread are refused where ``/proc/self/task`` is exposed. A non-daemon
    thread refuses in both modes.
    """
    if threading.current_thread() is not threading.main_thread():
        return False
    # Being on the main thread does not prove that no other Python thread
    # exists; a second thread could reap the child behind our back.
    if not _no_competing_reaper_thread(
            daemon_reaper_ownership, strict=strict):
        return False
    for name in ("fork", "setsid", "killpg", "waitpid", "waitid", "_exit",
                 "pipe", "closerange"):
        if not hasattr(os, name):
            return False
    for name in ("WNOWAIT", "WEXITED", "WSTOPPED", "P_PID"):
        if not hasattr(os, name):
            return False
    return hasattr(signal, "SIGKILL")


@dataclass(frozen=True)
class ChildContext:
    """What the child is explicitly given: the disposable working image only.

    The original save image path is never part of this context. Under ``fork``
    the child inherits a copy-on-write address space, so this is an interface
    boundary, not a secrecy boundary; the working path is the only image the
    executor is handed.

    ``pinned_identity`` is the ``(st_dev, st_ino)`` the guard pinned before the
    fork. The child re-checks the path against it immediately before calling
    the executor, so a replacement between ``begin()`` and execution is
    refused instead of being executed. A swap after that check (inside the
    executor's own open) is outside what a path-based host model can close.
    """

    working_path: str | None
    pinned_identity: tuple[int, int] | None = None


@dataclass(frozen=True)
class ProcessOutcome:
    """Fail-closed result of one isolated run.

    ``abort`` is a fixed code (or ``None``). ``returned``/``return_proven`` are
    false whenever ``abort`` is set. ``changed_region_lengths`` carries only
    lengths of changed BRAM regions. ``process_group`` is diagnostic
    bookkeeping for verification (never a report field), and ``group_gone``
    records that the group was confirmed absent after teardown.
    """

    abort: str | None
    observation: Observation | None
    returned: bool
    return_proven: bool
    changed_region_lengths: tuple[int, ...]
    process_group: int | None
    group_gone: bool

    def report(self):
        """Fixed keys and counts only: no paths, bytes, offsets or codes."""
        observation = self.observation
        instructions = 0
        mmio_writes = 0
        if observation is not None:
            if type(observation.instructions) is int and observation.instructions >= 0:
                instructions = observation.instructions
            try:
                mmio_writes = len(observation.mmio_writes)
            except Exception:
                mmio_writes = 0
        return {
            "abort": sanitize_code(self.abort),
            "returned": self.returned,
            "return_proven": self.return_proven,
            "exit_recorded": observation is not None and observation.exit is not None,
            "instructions": instructions,
            "mmio_writes": mmio_writes,
            "changed_region_lengths": list(self.changed_region_lengths),
        }


class _Malformed(Exception):
    """Internal marker: the child record is structurally invalid."""


def _same_file(left, right):
    """Identity of two paths: inode when both exist, real path otherwise."""
    try:
        return os.path.samefile(left, right)
    except OSError:
        return os.path.realpath(left) == os.path.realpath(right)


def _bound_working_path(isolation, working_path):
    """Return the one disposable image that is both verified and executed.

    The child may only be handed the image the isolation guard pins and
    verifies. A caller-supplied path is accepted only when it names the same
    file; a path without a guard is refused, and so is a guard that exposes no
    working path. This runs before any fork.

    The guard is duck-typed, so every attribute access, ``fspath`` and
    ``samefile`` call is treated as untrusted: any non-``Refused`` exception
    (a raising property, a NUL byte, a bad path type) becomes a fixed abort
    instead of escaping with the executor still runnable.
    """
    try:
        if isolation is None:
            if working_path is not None:
                raise Refused(ABORT_BRAM_MISSING)
            return None
        expected = getattr(isolation, "working_path", None)
        if expected is None:
            raise Refused(ABORT_BRAM_MISSING)
        expected = os.fspath(expected)
        if working_path is None:
            return expected
        given = os.fspath(working_path)
        if not _same_file(given, expected):
            raise Refused(ABORT_BRAM_MISMATCH)
        return expected
    except Refused:
        raise
    except Exception:
        raise Refused(ABORT_BRAM_MISSING) from None


def _empty_outcome(abort):
    return ProcessOutcome(
        abort=sanitize_code(abort),
        observation=None,
        returned=False,
        return_proven=False,
        changed_region_lengths=(),
        process_group=None,
        group_gone=True,
    )


# ---------------------------------------------------------------------------
# Parent-side validation of the untrusted child record
# ---------------------------------------------------------------------------

def _require_int(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise _Malformed
    return value


def _require_bool(value):
    if type(value) is not bool:
        raise _Malformed
    return value


def _optional_code(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Malformed
    # The child's own code is untrusted: only an allowlisted fixed token stays.
    return sanitize_code(value) or "ABORT"


def _decode_entry(raw):
    if not isinstance(raw, dict):
        raise _Malformed
    if set(raw) != {"slot", "entry", "a", "x", "y", "p", "sp", "mpr"}:
        raise _Malformed
    mpr = raw["mpr"]
    if not isinstance(mpr, list) or len(mpr) != 8:
        raise _Malformed
    try:
        return EntryState(
            slot=_require_int(raw["slot"], 0, 0xFFFF),
            entry=_require_int(raw["entry"], 0, 0xFFFF),
            a=_require_int(raw["a"], 0, 0xFF),
            x=_require_int(raw["x"], 0, 0xFF),
            y=_require_int(raw["y"], 0, 0xFF),
            p=_require_int(raw["p"], 0, 0xFF),
            sp=_require_int(raw["sp"], 0, 0xFFFF),
            mpr=tuple(_require_int(value, 0, 0xFF) for value in mpr),
        )
    except ValueError:
        raise _Malformed


def _decode_pairs(raw, *, widths):
    """Decode ``[[addr, value-or-width], ...]`` with strict types and bounds.

    Every address is a 16-bit bus address. For MMIO records the second field is
    the access width (1 or 2 bytes); for RAM/BRAM deltas it is one byte value
    (0..0xFF) at that address. At most ``_MAX_ENTRIES`` pairs are accepted, and
    the Observation mapping keeps the last value for a repeated address.
    """
    if not isinstance(raw, list) or len(raw) > _MAX_ENTRIES:
        raise _Malformed
    decoded = []
    for item in raw:
        if not isinstance(item, list) or len(item) != 2:
            raise _Malformed
        addr = _require_int(item[0], 0, 0xFFFF)
        if widths:
            second = _require_int(item[1], 1, 2)
        else:
            second = _require_int(item[1], 0, 0xFF)
        decoded.append((addr, second))
    return tuple(decoded)


def _decode_payload(payload, state, limits, policy=None, permit=None):
    """Validate one child record. Returns ``(observation, abort)``."""
    if not payload.startswith(_HEADER):
        return None, ABORT_RESULT_MALFORMED
    try:
        record = json.loads(payload[len(_HEADER):].decode("utf-8"))
    except Exception:
        return None, ABORT_RESULT_MALFORMED
    if not isinstance(record, dict) or record.get("v") != _VERSION:
        return None, ABORT_RESULT_MALFORMED
    kind = record.get("kind")
    if kind == "malformed":
        return None, ABORT_MALFORMED
    if kind == "exception":
        return None, ABORT_EXCEPTION
    if kind == "refused":
        try:
            code = _optional_code(record.get("code"))
        except _Malformed:
            return None, ABORT_RESULT_MALFORMED
        return None, code or "ABORT"
    if kind != "result":
        return None, ABORT_RESULT_MALFORMED
    return _decode_observation(record, state, limits, policy, permit)


def _decode_observation(record, state, limits, policy=None, permit=None):
    try:
        entry = _decode_entry(record.get("entry"))
        raw_exit = record.get("exit")
        exit_state = None if raw_exit is None else _decode_entry(raw_exit)
        instructions = _require_int(record.get("instructions"), 0, _MAX_COUNT)
        charged = None
        if policy is not None:
            # The child's meter count crosses the boundary too, so the parent
            # can check the self-report against it instead of trusting either.
            charged = _require_int(record.get("charged"), 0, _MAX_COUNT)
        mmio_writes = _decode_pairs(record.get("mmio_writes"), widths=True)
        ram_delta = _decode_pairs(record.get("ram_delta"), widths=False)
        bram_delta = _decode_pairs(record.get("bram_delta"), widths=False)
        returned = _require_bool(record.get("returned"))
        return_proven = _require_bool(record.get("return_proven"))
        abort = _optional_code(record.get("abort"))
    except _Malformed:
        return None, ABORT_MALFORMED
    observation = Observation(
        entry=entry,
        exit=exit_state,
        instructions=instructions,
        mmio_writes=mmio_writes,
        ram_delta=dict(ram_delta),
        bram_delta=dict(bram_delta),
        returned=returned,
        return_proven=return_proven,
        abort=abort,
    )
    # The entry is the state the parent submitted; a child may not rewrite it.
    if entry != state:
        return observation, ABORT_ENTRY_MISMATCH
    if permit is not None and (state.slot != permit.slot
                              or state.entry != permit.entry):
        return observation, ABORT_ENTRY_MISMATCH
    if exit_state is not None:
        if exit_state.slot != state.slot or exit_state.entry != state.entry:
            return observation, ABORT_EXIT_MISMATCH
        if not exit_state.p & IRQ_MASK_BIT:
            return observation, ABORT_IRQ_UNMASKED
    if instructions > limits.max_instructions:
        return observation, ABORT_INSTRUCTION_LIMIT
    if charged is not None:
        if charged != instructions:
            return observation, ABORT_INSTRUCTION_MISMATCH
        if charged > limits.max_instructions:
            return observation, ABORT_INSTRUCTION_LIMIT
        # Every reported MMIO write is re-checked against the parent's own
        # allowlist: a child cannot launder a forbidden address through its
        # record. A refusal is a fixed code; a malformed check is an abort.
        for addr, width in mmio_writes:
            try:
                policy.check_mmio_write(addr, width)
            except Refused as exc:
                return observation, exc.code
            except Exception:
                return observation, ABORT_MALFORMED
    return observation, None


def _classify_returns(observation, abort):
    """Fail-closed return classification, mirroring ``envelope``.

    A claimed RETURN or proven-RTS that lacks its exit record is not a valid
    claim: it becomes a fixed abort and every return claim is cleared.
    """
    returned = bool(observation.returned)
    return_proven = bool(observation.return_proven)
    if return_proven and not returned:
        abort = abort or ABORT_PROVEN_WITHOUT_RETURN
        return_proven = False
    if return_proven and observation.exit is None:
        abort = abort or ABORT_PROVEN_WITHOUT_EXIT
        return_proven = False
    if returned and observation.exit is None:
        abort = abort or ABORT_RETURN_WITHOUT_EXIT
        returned = False
    if abort is not None:
        returned = False
        return_proven = False
    return returned, return_proven, abort


# ---------------------------------------------------------------------------
# Child side
# ---------------------------------------------------------------------------

def _child_code(code):
    """Bound and sanitize what the child may send back as a reason code."""
    if not isinstance(code, str):
        return "REFUSED"
    return code[:80]


def _encode_entry(entry):
    if not isinstance(entry, EntryState):
        raise TypeError("entry")
    return {
        "slot": entry.slot,
        "entry": entry.entry,
        "a": entry.a,
        "x": entry.x,
        "y": entry.y,
        "p": entry.p,
        "sp": entry.sp,
        "mpr": list(entry.mpr),
    }


def _encode_result(result, charged=None):
    """Encode the executor result, or a fixed malformed record.

    The raw field values are preserved so the parent can type-check them; a
    value JSON cannot represent becomes a malformed record rather than a
    traceback. ``charged`` is the child meter's authoritative count; the parent
    cross-checks the reported instruction field against it.
    """
    if not isinstance(result, Observation):
        return {"v": _VERSION, "kind": "malformed"}
    try:
        record = {
            "v": _VERSION,
            "kind": "result",
            "entry": _encode_entry(result.entry),
            "exit": None if result.exit is None else _encode_entry(result.exit),
            "instructions": result.instructions,
            "mmio_writes": [list(pair) for pair in result.mmio_writes],
            "ram_delta": [[key, value] for key, value in result.ram_delta.items()],
            "bram_delta": [[key, value] for key, value in result.bram_delta.items()],
            "returned": result.returned,
            "return_proven": result.return_proven,
            "abort": result.abort,
        }
        if charged is not None:
            record["charged"] = charged
        return record
    except BaseException:
        return {"v": _VERSION, "kind": "malformed"}


def _write_record(fd, record):
    try:
        payload = _HEADER + json.dumps(record, allow_nan=False).encode("utf-8")
    except BaseException:
        # The fallback record is always representable: a child-side encoding
        # failure must still cross the boundary as a fixed malformed result.
        payload = _HEADER + json.dumps({"v": _VERSION, "kind": "malformed"}).encode("utf-8")
    if len(payload) > _MAX_RESULT_BYTES:
        payload = _HEADER + json.dumps({"v": _VERSION, "kind": "malformed"}).encode("utf-8")
    view = memoryview(payload)
    while view:
        try:
            written = os.write(fd, view)
        except OSError as exc:
            if exc.errno == errno.EINTR:
                continue
            return
        if written <= 0:
            return
        view = view[written:]


def _close_inherited_fds(keep):
    """Close every inherited descriptor but stdio and ``keep``.

    The working BRAM image is handed to the child as a path, so the parent's
    pinned BRAM descriptor is not needed here and is closed like any other
    inherited descriptor: the child keeps no capability it does not use.

    Returns ``True`` only when every descriptor is known closed. ``/proc``
    enumeration is the only portable way to see descriptors that sit above a
    lowered soft ``RLIMIT_NOFILE``, so when it is unavailable -- or a close
    fails for any reason other than ``EBADF`` -- the answer is ``False`` and
    the child refuses to run the executor (fail closed). A best-effort
    bounded-range fallback cannot guarantee that a high descriptor opened
    before the limit was lowered is closed, so it is not used.
    """
    protected = {0, 1, 2, keep}
    try:
        names = os.listdir("/proc/self/fd")
    except OSError:
        return False
    for name in names:
        try:
            fd = int(name)
        except ValueError:
            continue
        if fd in protected:
            continue
        try:
            os.close(fd)
        except OSError as exc:
            if exc.errno != errno.EBADF:
                return False
    return True


def _arm_parent_death_signal():
    """Best effort: have the kernel SIGKILL the child when the parent dies.

    ``prctl(PR_SET_PDEATHSIG)`` is Linux-only; on other POSIX systems this is
    a no-op and the limitation is documented. It is a backstop for a parent
    crash, not a substitute for the parent-owned deadline.
    """
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        PR_SET_PDEATHSIG = 1
        libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0)
    except Exception:
        return


def _child_main(write_fd, read_fd, executor, context, state, limits, parent_pid,
                policy=None, permit=None):
    """Child body. Never returns; ``os._exit`` skips the parent's atexit hooks."""
    try:
        # Best effort on Linux: die with the parent instead of outliving it.
        # The getppid re-check covers a parent that died before prctl ran.
        _arm_parent_death_signal()
        if os.getppid() != parent_pid:
            os._exit(0)
        try:
            os.setsid()
        except OSError:
            _write_record(write_fd, {"v": _VERSION, "kind": "exception"})
            return
        # The parent's read end is never needed here, even when stdio is closed
        # and it happens to occupy fd 0/1/2.
        try:
            os.close(read_fd)
        except OSError:
            pass
        if not _close_inherited_fds(write_fd):
            # Descriptors may have leaked into the observation: refuse rather
            # than run the executor with an unknown inherited set.
            _write_record(
                write_fd,
                {"v": _VERSION, "kind": "refused", "code": ABORT_FD_SWEEP},
            )
            return
        # Re-check the image the guard pinned before the fork. A rename or
        # symlink swap between ``begin()`` and execution is refused here,
        # before the executor can open the path. The swap window that remains
        # is inside the executor's own open (documented host-model limit).
        if context.pinned_identity is not None and context.working_path is not None:
            try:
                info = os.lstat(context.working_path)
            except OSError:
                _write_record(
                    write_fd, {"v": _VERSION, "kind": "refused",
                               "code": "BRAM_IMAGE_MISSING"})
                return
            if (not stat.S_ISREG(info.st_mode)
                    or (info.st_dev, info.st_ino) != context.pinned_identity):
                _write_record(
                    write_fd, {"v": _VERSION, "kind": "refused",
                               "code": "BRAM_IMAGE_REPLACED"})
                return
        try:
            charged = None
            if policy is None:
                result = executor(context, state, limits)
            else:
                # The child enforces exactly what the in-process envelope
                # enforces: entry preflight, the MMIO pre-block through the
                # mediated machine, and the in-flight meter under the budget.
                policy.check_entry(state)
                machine = MediatedMachine(policy=policy)
                meter = InstructionMeter(policy)
                result = meter.run(executor, machine, meter.charge, state, limits)
                charged = meter.charged
                if isinstance(result, Observation):
                    # The machine and the meter, not the executor's own
                    # report, are the authoritative record.
                    result = replace(
                        result,
                        instructions=charged,
                        mmio_writes=machine.mmio_writes,
                    )
        except Refused as exc:
            _write_record(
                write_fd,
                {"v": _VERSION, "kind": "refused", "code": _child_code(exc.code)},
            )
        except BaseException:
            _write_record(write_fd, {"v": _VERSION, "kind": "exception"})
        else:
            _write_record(write_fd, _encode_result(result, charged))
    except BaseException:  # pragma: no cover - a child must never raise into the parent
        pass
    finally:
        os._exit(0)


# ---------------------------------------------------------------------------
# Parent-side process management
# ---------------------------------------------------------------------------

def _read_payload(read_fd, deadline, clock):
    """Read the child record until EOF or the deadline.

    Returns ``(payload, expired, too_large)``. The deadline is checked before
    every wait, so a child that never closes the pipe cannot outlive it.
    """
    chunks = []
    total = 0
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            return b"".join(chunks), True, False
        try:
            ready, _, _ = select.select([read_fd], [], [], remaining)
        except InterruptedError:
            continue
        except OSError:
            return b"".join(chunks), clock() >= deadline, False
        if not ready:
            return b"".join(chunks), True, False
        try:
            chunk = os.read(read_fd, 65536)
        except InterruptedError:
            continue
        except OSError:
            return b"".join(chunks), clock() >= deadline, False
        if not chunk:
            # EOF after the deadline is not a timely result, even when the
            # child finished earlier: the parent's clock is the only authority.
            return b"".join(chunks), clock() >= deadline, False
        total += len(chunk)
        if total > _MAX_RESULT_BYTES:
            return b"".join(chunks), False, True
        chunks.append(chunk)


def _peek_child_exit(pid, deadline, clock):
    """Wait until ``pid`` exits *without* reaping it.

    Returns ``"exited"`` when the child is a zombie (``waitid`` with
    ``WNOWAIT``), ``"gone"`` when no such child exists any more, or
    ``"timeout"`` when the deadline passed or the state cannot be read. The
    PID of an exited-but-unreaped child stays reserved, so its process-group
    id cannot name an unrelated group: the caller may safely stop the group
    before the final reap.
    """
    while True:
        try:
            info = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return "gone"
        except InterruptedError:
            continue
        except OSError:
            # The child cannot have been reaped by this failed call, so the
            # caller's kill is still PID-safe; treat it as a deadline.
            return "timeout"
        if info is not None:
            # An exit observed after the deadline is not timely, exactly as
            # for a reaped wait: the parent's clock stays the authority.
            try:
                return "timeout" if clock() >= deadline else "exited"
            except Exception:
                return "timeout"
        try:
            remaining = deadline - clock()
        except Exception:
            return "timeout"
        if remaining <= 0:
            return "timeout"
        time.sleep(min(_POLL_SECONDS, remaining))


def _child_state(pid):
    """State of ``pid`` without reaping it.

    ``"exited"`` means a zombie exists (the PID is still reserved, so the
    process group is safe to signal), ``"running"`` means it is alive and
    unreaped, and ``"gone"`` means no such child exists. ``waitid`` with
    ``WNOWAIT`` is used precisely so this probe never destroys the reservation
    the teardown relies on.
    """
    while True:
        try:
            info = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return "gone"
        except InterruptedError:
            continue
        except OSError:
            # It cannot have been reaped by a failed probe: signalling is
            # still PID-safe.
            return "running"
        return "exited" if info is not None else "running"


def _reap_bounded(pid):
    """Reap ``pid`` after a kill, bounded by the real monotonic clock."""
    end = time.monotonic() + _GROUP_GONE_SECONDS
    while time.monotonic() < end:
        try:
            waited, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return None
        except InterruptedError:
            continue
        if waited == pid:
            return status
        time.sleep(_POLL_SECONDS)
    return None


def _group_exists(pgid):
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:  # pragma: no cover - our own group
        return True
    except OSError:
        return False
    return True


def _leader_state(pid):
    """One non-reaping probe of ``pid``.

    ``"done"``: stopped or exited (a zombie), so it cannot run and its PID is
    still reserved. ``"running"``: alive and unreaped. ``"lost"``: ``ECHILD``
    -- this process no longer owns the child, so the PID may already be
    reused and no signal may be sent. ``"unknown"``: the probe itself failed,
    which also proves nothing about ownership.
    """
    while True:
        try:
            info = os.waitid(
                os.P_PID, pid, os.WEXITED | os.WSTOPPED | os.WNOHANG | os.WNOWAIT
            )
        except ChildProcessError:
            return "lost"
        except InterruptedError:
            # A signal interrupted the probe; no state was observed yet.
            continue
        except OSError:
            return "unknown"
        return "running" if info is None else "done"


def _leader_frozen(pid):
    """Wait until the leader is stopped or exited, without reaping it.

    Returns ``"frozen"`` when the leader can no longer run -- stopped
    (``SIGSTOP`` cannot be caught) or a zombie -- so it cannot call ``setsid``
    or spawn a new group member between the group check and the group kill.
    ``"running"`` means the state could not be confirmed within the bound
    (a timeout, not an ownership answer). ``"lost"`` means ``waitid`` answered
    ``ECHILD`` (ownership gone) and ``"unknown"`` means the probe itself failed:
    the caller must send no further signal for either.
    """
    end = time.monotonic() + _GROUP_GONE_SECONDS
    while time.monotonic() < end:
        state = _leader_state(pid)
        if state == "done":
            return "frozen"
        if state in ("lost", "unknown"):
            # Ownership is not proven: the caller must not signal.
            return state
        time.sleep(_POLL_SECONDS)
    return "running"


def _stop_group_and_reap(pid):
    """Stop the leader's process group, then reap the leader.

    Order (all while ``pid`` is still unreaped, so the id is reserved):

    1. ``SIGSTOP`` the leader, unless a probe already finds it stopped or
       exited. Once confirmed stopped or exited, it cannot create its
       session/group or a member after this point -- this closes the
       fork-to-``setsid`` race where an early ``killpg`` sees ``ESRCH``
       and a later direct kill would leave a fresh group behind.
    2. Read ``getpgid(pid)``. Only when it is ``pid`` (the child leads its own
       group) is ``SIGKILL`` sent to the group. Otherwise the group does not
       exist (yet) and the direct kill is enough; the parent's own group is
       never signalled.
    3. ``SIGKILL`` the leader directly (covers a leader that never called
       ``setsid``).
    4. Reap the leader, after which the caller may only *query* the group.

    Returns ``(status, confirmed)``: the wait status (``None`` when it could
    not be reaped) and whether the leader was confirmed unable to run. An
    unconfirmed freeze is never reported as a safe cleanup: the caller keeps
    it fail-closed even if the group query happens to look empty.

    Every ``ESRCH`` (``ProcessLookupError``) is terminal. It confirms that the
    numeric id no longer names a process, so no signal may be sent after it --
    not to the leader and not to its group. When the group cannot be read at
    all, ownership is probed again before the direct kill, and a lost or
    unknown answer sends nothing.
    """
    # Ownership first, signal second: only a probe that proves the child is
    # still ours may be followed by any signal.
    first = _leader_state(pid)
    if first in ("lost", "unknown"):
        return None, False
    if first == "running":
        try:
            os.kill(pid, signal.SIGSTOP)
        except ProcessLookupError:
            # ESRCH: the PID is gone, send nothing else.
            return _reap_bounded(pid), False
        except PermissionError:
            # The id no longer belongs to us: send nothing else.
            return None, False
    # A leader that is already stopped or exited ("done") cannot run, so the
    # freeze confirms at once and no SIGSTOP is sent to it again. The probe is
    # still repeated before the group id is trusted, exactly as after a stop.
    frozen = _leader_frozen(pid)
    if frozen in ("lost", "unknown"):
        # The PID may already belong to an unrelated process, or ownership
        # could not be read: send nothing.
        return None, False
    confirmed = frozen == "frozen"
    try:
        group = os.getpgid(pid)
    except ProcessLookupError:
        # ESRCH: the PID disappeared after the probe; never signal it again.
        return _reap_bounded(pid), confirmed
    except OSError:
        # The group cannot be read. Re-prove ownership before the direct
        # kill with the same probe; lost or unknown sends nothing.
        if _leader_state(pid) in ("lost", "unknown"):
            return _reap_bounded(pid), confirmed
        group = None
    if group == pid:
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            # The group is gone and the leader belongs to it: no signal.
            return _reap_bounded(pid), confirmed
        except PermissionError:
            pass
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return _reap_bounded(pid), confirmed


def _wait_ownership_available():
    """True when this process is the exclusive reaper of its children.

    A process-wide ``SIGCHLD`` disposition that reaps automatically
    (``SIG_IGN`` or a handler that waits) would break the PID reservation the
    teardown relies on, so it refuses up front. A ``SIG_DFL`` disposition is
    verified with a short-lived probe child: if the probe is reaped behind our
    back (``ECHILD``, which also covers ``SA_NOCLDWAIT``), ownership is not
    exclusive. The probe never signals a PID it does not own.

    The check and the later signals are not atomic, but nothing else in this
    single-threaded parent can change the disposition or reap our children
    after the probe; that contract is what the guarantee rests on.
    """
    try:
        disposition = signal.getsignal(signal.SIGCHLD)
    except (AttributeError, ValueError, OSError):
        return False
    if disposition is signal.SIG_IGN or callable(disposition):
        return False
    try:
        pid = os.fork()
    except OSError:
        return False
    if pid == 0:  # pragma: no cover - probe child
        os._exit(0)
    end = time.monotonic() + _GROUP_GONE_SECONDS
    while time.monotonic() < end:
        state = _leader_state(pid)
        if state == "done":
            # The probe is a zombie: its PID is reserved, so reaping it is
            # enough and no signal is needed.
            return _reap_bounded(pid) is not None
        if state in ("lost", "unknown"):
            # Ownership is not proven: never signal. A bounded non-blocking
            # reap is harmless and may release an already-dead probe.
            _reap_bounded(pid)
            return False
        time.sleep(_POLL_SECONDS)
    # Timed out without establishing ownership. This probe exists precisely
    # to find out whether the process auto-reaps, so its own result may not be
    # assumed: the probe may have exited and been reaped behind our back while
    # we were descheduled, and the numeric PID may already be reused. Send no
    # signal; only a bounded, non-blocking reap is harmless (ECHILD when gone).
    _reap_bounded(pid)
    return False


def exclusive_wait_ownership():
    """True when this process can reserve and signal child PIDs exclusively.

    Public form of the ownership precondition used by
    :class:`ProcessIsolation` and by other bounded child launchers: no
    competing non-daemon thread, and no ``SIGCHLD`` disposition (a callable
    handler, ``SIG_IGN`` or ``SA_NOCLDWAIT``) that could reap a child behind our
    back. The auto-reap case is verified with a short-lived probe child, exactly
    as :func:`_wait_ownership_available` does; that probe never signals a PID it
    does not own.

    Daemon threads are accepted here as background I/O on the legacy
    assumption that they never wait for children; the native probe's spawn path
    relies on that. :class:`ProcessIsolation` with ``strict=True`` additionally
    requires the explicit :data:`DAEMON_REAPER_OWNERSHIP` declaration when a
    daemon thread is alive; its default keeps this legacy assumption. In both
    cases a daemon reaper, like threads created outside Python on platforms
    without ``/proc``, cannot be detected and stays an integration-time
    obligation.
    """
    return _no_competing_reaper_thread() and _wait_ownership_available()


def _close_quietly(fd):
    """Close ``fd`` best effort without letting a signal skip teardown."""
    try:
        os.close(fd)
    except OSError:
        return
    except BaseException:
        # A second interrupt during cleanup must not abort the teardown. The
        # descriptor is still ours (single-threaded parent), so one retry is
        # safe; if it fails again it stays open and the process exits.
        try:
            os.close(fd)
        except BaseException:
            return


def _teardown_after_fork(pid):
    """Stop what remains of a forked child's group, reap it and confirm it."""
    confirmed = True
    if _child_state(pid) != "gone":
        _status, confirmed = _stop_group_and_reap(pid)
    return _await_group_gone(pid) and confirmed


def _await_group_gone(pgid):
    """Confirm a group is absent; never signals it.

    This runs *after* the child was reaped, when its PID may have been reused:
    sending ``SIGKILL`` to the numeric group id could hit an unrelated process
    group. Only ``killpg(pgid, 0)`` (a query) is used, with a bounded wait.
    Returns ``True`` only when the group was confirmed absent. A group that
    survives is reported by the caller as a fixed abort, not killed.
    """
    end = time.monotonic() + _GROUP_GONE_SECONDS
    while True:
        if not _group_exists(pgid):
            return True
        if time.monotonic() >= end:
            return not _group_exists(pgid)
        time.sleep(_POLL_SECONDS)


class ProcessIsolation:
    """Runs exactly one executor callable behind a process boundary.

    ``clock`` is the monotonic deadline source; it must advance with real time.
    The executor is called in the child as ``executor(context, state, limits)``
    and must return an :class:`~refobs.contract.Observation`.

    ``daemon_reaper_ownership`` must be :data:`DAEMON_REAPER_OWNERSHIP` (or
    ``None``). It is only required when ``strict=True`` and a daemon thread is
    alive: the declaration is the caller's statement that no daemon thread
    reaps children. Without it a live daemon thread refuses the run with
    ``PROCESS_ISOLATION_UNAVAILABLE`` in strict mode. The default
    (``strict=False``) keeps the legacy background-I/O assumption and does not
    inspect the kernel task table.
    """

    def __init__(self, *, clock=time.monotonic, daemon_reaper_ownership=None,
                 strict=False):
        if not callable(clock):
            raise ValueError("clock must be callable")
        if (daemon_reaper_ownership is not None
                and not _declares_daemon_reaper_ownership(daemon_reaper_ownership)):
            raise ValueError(
                "daemon_reaper_ownership must be DAEMON_REAPER_OWNERSHIP or None"
            )
        if type(strict) is not bool:
            raise ValueError("strict must be a bool")
        self._clock = clock
        self._daemon_reaper_ownership = daemon_reaper_ownership
        self._strict = strict

    def run(self, *, executor, state, limits, isolation=None, working_path=None,
            policy=None, permit=None):
        """Attempt one isolated observation. Never falls back in-process.

        With ``policy`` and ``permit`` the child enforces entry preflight, the
        mediated MMIO pre-block and the instruction meter under the budget, and
        the parent validates the returned record against the permit, the
        parent's allowlist and the limit. Without them the callable is still
        classified by its executor marker, but no mediated enforcement is
        possible -- the low-level boundary is used by the process tests only.
        """
        if not callable(executor):
            raise ValueError("executor must be callable")
        if not isinstance(state, EntryState):
            raise ValueError("state must be an EntryState")
        if not isinstance(limits, Limits):
            raise ValueError("limits must be Limits")
        if working_path is not None and not isinstance(working_path, (str, os.PathLike)):
            raise ValueError("working_path must be a path or None")
        if (policy is None) != (permit is None):
            return _empty_outcome(ABORT_MALFORMED)
        if policy is not None:
            if not isinstance(permit, Permit):
                return _empty_outcome(ABORT_MALFORMED)
            for name in ("check_entry", "check_mmio_write", "charge"):
                if not callable(getattr(policy, name, None)):
                    return _empty_outcome(ABORT_MALFORMED)
        # One classification for every path: an unmarked executor is never
        # treated as synthetic, and genuine execution stays disabled.
        kind = classify_executor(executor)
        if kind == UNKNOWN:
            return _empty_outcome(ABORT_EXECUTOR_UNMARKED)
        if kind == GENUINE:
            return _empty_outcome(ABORT_GENUINE_DISABLED)
        if kind == NATIVE:
            # The native record-stream executor is its own bounded subprocess
            # with its own parent-side record validation; nesting it inside the
            # generic fork boundary would meter Python lines, not native
            # instructions, so the combination is refused.
            return _empty_outcome("NATIVE_PROCESS_ISOLATION_UNSUPPORTED")
        if not process_isolation_supported(
                daemon_reaper_ownership=self._daemon_reaper_ownership,
                strict=self._strict):
            return _empty_outcome(ABORT_UNAVAILABLE)
        if not _wait_ownership_available():
            # Without exclusive wait ownership the PID reservation that makes
            # group signalling safe cannot be guaranteed: refuse before the
            # executor gets a chance to run.
            return _empty_outcome(ABORT_UNAVAILABLE)

        try:
            context_path = _bound_working_path(isolation, working_path)
        except Refused as exc:
            return _empty_outcome(exc.code)

        # 1. Pin both BRAM digests before anything is spawned.
        begun = False
        verify_after = None
        pinned_identity = None
        if isolation is not None:
            try:
                begin = getattr(isolation, "begin", None)
                verify_after = getattr(isolation, "verify_after", None)
            except Exception:
                return _empty_outcome(ABORT_BRAM_MISSING)
            if not callable(begin) or not callable(verify_after):
                return _empty_outcome(ABORT_BRAM_MISSING)
            try:
                begin()
            except Refused as exc:
                return _empty_outcome(exc.code)
            except Exception:
                return _empty_outcome(ABORT_BRAM_CHECK_EXCEPTION)
            begun = True
            try:
                candidate = getattr(isolation, "pinned_identity", None)
                if candidate is not None:
                    if (not isinstance(candidate, tuple) or len(candidate) != 2
                            or any(type(value) is not int or value < 0
                                   for value in candidate)):
                        raise ValueError("pinned identity")
                    pinned_identity = candidate
            except Exception:
                # begin() already pinned the image: run the post-check once so
                # the descriptor is released and the original is re-verified.
                try:
                    verify_after()
                except Exception:
                    pass
                return _empty_outcome(ABORT_BRAM_MALFORMED)
        context = ChildContext(
            working_path=context_path, pinned_identity=pinned_identity
        )

        # 2. Run the child under the parent's own deadline. The BRAM re-check
        #    below always runs once isolation has begun, even on a late error.
        abort = None
        observation = None
        pgid = None
        group_gone = True
        changed = ()
        try:
            deadline = self._clock() + limits.max_seconds
            abort, observation, pgid, group_gone = self._spawn_and_collect(
                executor, context, state, limits, deadline, policy, permit
            )
        except Exception:
            abort = ABORT_EXCEPTION
        finally:
            # 3. Re-verify both images after the child is reaped. An
            #    independent integrity violation wins over any
            #    executor-derived abort. Every attribute access on the
            #    untrusted report stays inside this exception boundary.
            if begun:
                try:
                    report = verify_after()
                    lengths = getattr(report, "changed_region_lengths", ())
                    original_unchanged = getattr(report, "original_unchanged", None)
                    image_unchanged = getattr(report, "image_unchanged", None)
                    aborted_flag = getattr(report, "aborted", False)
                    normalized = ()
                    if isinstance(lengths, (tuple, list)):
                        normalized = tuple(
                            value for value in lengths
                            if type(value) is int and value >= 0
                        )
                except Refused as exc:
                    abort = exc.code
                except Exception:
                    abort = abort or ABORT_BRAM_CHECK_EXCEPTION
                else:
                    if (not isinstance(original_unchanged, bool)
                            or not isinstance(image_unchanged, bool)
                            or not isinstance(aborted_flag, bool)):
                        abort = ABORT_BRAM_MALFORMED
                    else:
                        # Lengths only: any other shape or value is dropped,
                        # never rendered.
                        changed = normalized
                        if not original_unchanged:
                            abort = ABORT_BRAM_ORIGINAL_CHANGED
                        elif not image_unchanged:
                            abort = ABORT_BRAM_CHANGED
                        elif aborted_flag:
                            abort = abort or ABORT_BRAM_CHANGED

        # 4. Corroborate the child's claims, then clear them on any abort.
        returned = False
        return_proven = False
        if observation is not None:
            if abort is None:
                abort = observation.abort
            returned, return_proven, abort = _classify_returns(observation, abort)
            observation = replace(
                observation,
                abort=abort,
                returned=returned,
                return_proven=return_proven,
            )

        return ProcessOutcome(
            abort=sanitize_code(abort),
            observation=observation,
            returned=returned,
            return_proven=return_proven,
            changed_region_lengths=changed,
            process_group=pgid,
            group_gone=group_gone,
        )

    def _spawn_and_collect(self, executor, context, state, limits, deadline,
                           policy=None, permit=None):
        """Fork, collect and tear down. Returns ``(abort, observation, pgid, gone)``."""
        try:
            read_fd, write_fd = os.pipe()
        except OSError:
            return ABORT_SPAWN_FAILED, None, None, True
        parent_pid = os.getpid()
        try:
            pid = os.fork()
        except OSError:
            os.close(read_fd)
            os.close(write_fd)
            return ABORT_SPAWN_FAILED, None, None, True
        if pid == 0:  # pragma: no cover - the child never returns
            _child_main(
                write_fd, read_fd, executor, context, state, limits, parent_pid,
                policy=policy, permit=permit,
            )
            os._exit(0)
        try:
            os.close(write_fd)
        except OSError:
            # The parent still holding the write end would keep the read side
            # from ever seeing EOF and the child would outlive the cleanup.
            # Fail closed: stop the child while it is still unreaped.
            _close_quietly(read_fd)
            return ABORT_SPAWN_FAILED, None, pid, _teardown_after_fork(pid)
        except BaseException:
            # A KeyboardInterrupt (or any other BaseException) during the
            # close must not skip the teardown of the just-forked child.
            _close_quietly(read_fd)
            _teardown_after_fork(pid)
            raise
        try:
            try:
                payload, expired, too_large = _read_payload(read_fd, deadline, self._clock)
            finally:
                os.close(read_fd)

            timed_out = False
            confirmed = True
            if expired or too_large:
                # Not reaped yet: the group id is still reserved.
                status, confirmed = _stop_group_and_reap(pid)
            else:
                child_state = _peek_child_exit(pid, deadline, self._clock)
                if child_state == "gone":
                    status = None
                else:
                    # "exited": the leader is a zombie and its PID is
                    # reserved; "timeout": it is still unreaped. The freeze
                    # plus group kill stops any same-group survivor before
                    # the final reap.
                    status, confirmed = _stop_group_and_reap(pid)
                    timed_out = child_state == "timeout"
        except BaseException:
            # Ctrl-C or any other BaseException must not abandon the child or
            # its same-group descendants: the parent owns the deadline and the
            # child owns none of its own.
            _teardown_after_fork(pid)
            raise
        group_gone = _await_group_gone(pid) and confirmed

        observation = None
        if timed_out or expired:
            abort = ABORT_DEADLINE
        elif not group_gone or status is None:
            abort = ABORT_GROUP_NOT_REAPED
        elif too_large:
            abort = ABORT_RESULT_MALFORMED
        elif os.WIFSIGNALED(status):
            abort = ABORT_SIGNALED
        elif not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
            abort = ABORT_EXIT_STATUS
        elif not payload:
            abort = ABORT_RESULT_MISSING
        else:
            observation, abort = _decode_payload(payload, state, limits, policy, permit)
        return abort, observation, pid, group_gone
