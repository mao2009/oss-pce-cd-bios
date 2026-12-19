"""Per-run call, instruction and wall-clock caps (Issue #173).

The clock is monotonic by default. ``charge`` refuses as soon as a cap would be
exceeded; it never truncates a run into a partial success.
"""
import time

from .contract import Limits, Refused


class Budget:
    """Hard caps for exactly one bounded call attempt."""

    def __init__(self, limits, *, clock=time.monotonic):
        if not isinstance(limits, Limits):
            raise ValueError("limits must be Limits")
        if not callable(clock):
            raise ValueError("clock must be callable")
        self._limits = limits
        self._clock = clock
        self._start = None
        self._calls = 0
        self._instructions = 0

    @property
    def calls(self):
        return self._calls

    @property
    def instructions(self):
        return self._instructions

    def start(self):
        if self._start is not None:
            raise Refused("BUDGET_ALREADY_STARTED")
        self._start = self._clock()

    def elapsed(self):
        if self._start is None:
            return 0.0
        return self._clock() - self._start

    def check_time(self):
        if self._start is None:
            raise Refused("BUDGET_NOT_STARTED")
        if self.elapsed() > self._limits.max_seconds:
            raise Refused("BUDGET_TIME")

    def charge_call(self):
        self.check_time()
        if self._calls + 1 > self._limits.max_calls:
            raise Refused("BUDGET_CALLS")
        self._calls += 1

    def charge(self, instructions=1):
        if type(instructions) is not int or instructions < 0:
            raise Refused("BUDGET_INSTRUCTIONS_INVALID")
        self.check_time()
        if self._instructions + instructions > self._limits.max_instructions:
            raise Refused("BUDGET_INSTRUCTIONS")
        self._instructions += instructions
