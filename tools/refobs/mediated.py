"""Mediated memory/IO surface and in-flight instruction meter (Issue #173/#1289).

``MediatedMachine`` is the only memory surface an observation host may touch.
Work RAM is a private bytearray; everything outside the configured window is
MMIO and must first pass the runtime's ``check_mmio_write`` pre-block. A
permitted MMIO write is recorded as bookkeeping and nothing else: this module
owns no device state, so it can never perform a hardware side effect. Reads are
only possible from work RAM -- there is no device to read back.

``InstructionMeter`` bounds one callable with ``sys.settrace`` line events. Each
executed line charges one instruction against the supplied budget, so an
over-budget call is stopped in flight by the budget's own ``Refused``. The
previous trace function is always restored.

Neither class executes a reference callee: the machine mediates Python-level
memory access and the meter only counts the callable it is given.
"""
import sys

from .contract import Refused

ADDRESS_LIMIT = 0x10000
VALID_WIDTHS = (1, 2)


def _check_access(addr, width):
    """Validate one access and return its inclusive address span."""
    if type(addr) is not int or not 0 <= addr < ADDRESS_LIMIT:
        raise Refused("MEDIATED_ADDRESS_INVALID")
    if type(width) is not int or width not in VALID_WIDTHS:
        raise Refused("MEDIATED_WIDTH_INVALID")
    if addr + width > ADDRESS_LIMIT:
        raise Refused("MEDIATED_RANGE_INVALID")


def _check_value(value, width):
    if type(value) is not int or not 0 <= value < (1 << (8 * width)):
        raise Refused("MEDIATED_VALUE_INVALID")


class MediatedMachine:
    """Work-RAM bytearray plus a record-only MMIO window.

    ``ram_window`` is an inclusive-start, exclusive-end address pair. A span is
    RAM only when it lies completely inside the window; a span that reaches
    outside it is treated as MMIO for the whole span, so RAM is never partially
    written by an MMIO access.
    """

    def __init__(self, *, policy, ram_window=(0x2000, 0x4000)):
        if not callable(getattr(policy, "check_mmio_write", None)):
            raise ValueError("policy must provide check_mmio_write")
        if (
            not isinstance(ram_window, tuple)
            or len(ram_window) != 2
            or type(ram_window[0]) is not int
            or type(ram_window[1]) is not int
            or not 0 <= ram_window[0] < ram_window[1] <= ADDRESS_LIMIT
        ):
            raise ValueError("ram_window must be an ordered (start, end) pair")
        self._policy = policy
        self._start, self._end = ram_window
        self._ram = bytearray(self._end - self._start)
        self._ram_writes = []
        self._mmio_writes = []

    @property
    def ram_window(self):
        return (self._start, self._end)

    def _in_ram(self, addr, width):
        return self._start <= addr and addr + width <= self._end

    def read(self, addr, width=1):
        """Read work RAM only; MMIO has no readable device state."""
        _check_access(addr, width)
        if not self._in_ram(addr, width):
            raise Refused("MEDIATED_READ_MMIO")
        offset = addr - self._start
        return int.from_bytes(self._ram[offset:offset + width], "little")

    def write(self, addr, value, width=1):
        """Write work RAM, or record a policy-approved MMIO write."""
        _check_access(addr, width)
        _check_value(value, width)
        if self._in_ram(addr, width):
            offset = addr - self._start
            self._ram[offset:offset + width] = value.to_bytes(width, "little")
            self._ram_writes.append((addr, value, width))
            return
        self._policy.check_mmio_write(addr, width)
        self._mmio_writes.append((addr, width))

    @property
    def work_ram(self):
        """Immutable copy of work RAM; never MMIO contents."""
        return bytes(self._ram)

    @property
    def ram_writes(self):
        return tuple(self._ram_writes)

    @property
    def mmio_writes(self):
        return tuple(self._mmio_writes)


class InstructionMeter:
    """Charges one instruction per executed line of one scoped call.

    A budget refusal is sticky. Raising out of the trace function makes Python
    disable tracing, so an executor that catches the refusal could otherwise
    keep running untraced and report a normal success. ``run`` therefore
    re-raises the recorded refusal even when ``func`` returns normally.
    """

    def __init__(self, budget):
        if not callable(getattr(budget, "charge", None)):
            raise ValueError("budget must provide charge")
        self._budget = budget
        self._charged = 0
        self._failure = None

    @property
    def charged(self):
        return self._charged

    def charge(self, instructions=1):
        """Charge the budget; a refusal becomes the sticky failure.

        This is the hook handed to the executor, so a budget refusal reached
        through it is recorded exactly like one raised by the tracer.
        """
        try:
            self._budget.charge(instructions)
        except Refused as exc:
            # Keep the first refusal: it is the root cause, and later
            # refusals (if tracing is re-enabled) must not mask it.
            if self._failure is None:
                self._failure = exc.code
            raise

    def _tracer(self, frame, event, arg):
        if event == "line":
            self.charge(1)
            self._charged += 1
        return self._tracer

    def run(self, func, *args, **kwargs):
        """Run ``func`` under the meter, always restoring the previous trace.

        A budget refusal takes precedence over the result or any exception
        ``func`` produces, including a ``BaseException`` such as the hard-stop
        timeout.
        """
        if not callable(func):
            raise ValueError("func must be callable")
        previous = sys.gettrace()
        sys.settrace(self._tracer)
        try:
            try:
                return func(*args, **kwargs)
            finally:
                sys.settrace(None)
                if previous is not None:
                    sys.settrace(previous)
        finally:
            if self._failure is not None:
                raise Refused(self._failure)
