"""Hard wall-clock deadline for one bounded observation (Issue #173/#1289).

The deadline is a last resort for a non-cooperating pure-Python callee: a
``SIGALRM`` handler raises ``TimeoutError`` from the running loop. It is not a
sandbox, not an executor, and makes no System Card ABI claim.

Only one deadline may be armed at a time, because a second ``setitimer`` would
silently overwrite the first. On exit this deadline cancels its own timer,
restores the previous ``SIGALRM`` handler and re-arms any timer that was
pending, discounting the time spent inside the block.
"""
import math
import signal
import threading
import time

from .contract import Refused

# One armed deadline per process; ``setitimer`` has a single real-time timer.
_ACTIVE = False

# A pending timer that came due during the block is re-armed just ahead of now
# so it still fires after the block instead of being silently dropped.
_MIN_RESTORE_SECONDS = 1e-6

# After the deadline fires, the timer is re-armed this short so a loop that
# swallows the raised exception is interrupted again instead of running forever.
_REARM_SECONDS = 0.01


class HardStopTimeout(BaseException):
    """Hard-deadline exception; deliberately not an ``Exception``.

    A non-cooperating callee commonly guards a loop with ``except Exception``.
    Deriving from ``BaseException`` keeps that guard from cancelling the
    deadline.
    """


def _valid_seconds(seconds):
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return False
    return math.isfinite(seconds) and seconds > 0


def _signals_available():
    if threading.current_thread() is not threading.main_thread():
        return False
    return (
        hasattr(signal, "SIGALRM")
        and hasattr(signal, "ITIMER_REAL")
        and callable(getattr(signal, "setitimer", None))
    )


class HardDeadline:
    """Context manager that interrupts its block after ``seconds``.

    Raises ``HardStopTimeout`` from the block when the deadline fires.
    ``expired`` is true only after this deadline's own handler fired, never
    merely because wall-clock time passed. ``exceeded`` is the trustworthy
    view for exit paths: it is true when ``expired`` or when the monotonic
    clock says the configured time has already elapsed, so a swallowed
    signal cannot hide an overrun.
    """

    def __init__(self, seconds, *, clock=time.monotonic):
        if not _valid_seconds(seconds):
            raise ValueError("seconds must be a finite positive number")
        if not callable(clock):
            raise ValueError("clock must be callable")
        self._seconds = seconds
        self._clock = clock
        self._expired = False
        self._active = False
        self._started = None
        self._stopped = None
        self._previous_handler = None
        self._previous_timer = (0.0, 0.0)

    @property
    def expired(self):
        return self._expired

    @property
    def elapsed(self):
        """Seconds from ``__enter__`` to ``__exit__``; 0 before it.

        The value is frozen when the block ends: work done after the deadline
        block (for example the post-run BRAM verification) is not charged to
        the executor's deadline.
        """
        if self._started is None:
            return 0.0
        end = self._stopped if self._stopped is not None else self._clock()
        return end - self._started

    @property
    def exceeded(self):
        """True if the handler fired or the clock passed the limit."""
        return self._expired or self.elapsed >= self._seconds

    def _handle(self, signum, frame):
        if not self._active:
            # A signal delivered late (or invoked manually) after exit must not
            # re-arm the timer or raise into unrelated code.
            return
        self._expired = True
        # Re-arm before raising: if the callee swallows this exception, the
        # short timer interrupts it again instead of leaving it unbounded.
        signal.setitimer(signal.ITIMER_REAL, _REARM_SECONDS)
        raise HardStopTimeout("hard deadline exceeded")

    def __enter__(self):
        global _ACTIVE
        if not _signals_available():
            raise Refused("HARD_STOP_UNAVAILABLE")
        if self._active or _ACTIVE:
            raise Refused("HARD_STOP_NESTED")
        self._expired = False
        self._previous_handler = signal.getsignal(signal.SIGALRM)
        self._previous_timer = signal.setitimer(signal.ITIMER_REAL, 0)
        self._stopped = None
        self._started = self._clock()
        _ACTIVE = True
        self._active = True
        try:
            signal.signal(signal.SIGALRM, self._handle)
            signal.setitimer(signal.ITIMER_REAL, self._seconds)
        except BaseException:
            self._teardown()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._active:
            self._teardown()
        return False

    def _teardown(self):
        global _ACTIVE
        # Disarm the handler before anything that can raise a signal or an
        # exception (the clock read, the timer cancel, the disposition
        # restore): a SIGALRM delivered in that window (or invoked
        # synchronously) must not re-arm the timer or raise into the teardown.
        self._active = False
        _ACTIVE = False
        if self._stopped is None:
            self._stopped = self._clock()
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, self._previous_handler)
        self._restore_previous_timer()

    def _restore_previous_timer(self):
        delay, interval = self._previous_timer
        if delay <= 0 and interval <= 0:
            return
        remaining = delay - (self._clock() - self._started)
        if remaining <= 0:
            remaining = interval if interval > 0 else _MIN_RESTORE_SECONDS
        signal.setitimer(signal.ITIMER_REAL, remaining, interval)
