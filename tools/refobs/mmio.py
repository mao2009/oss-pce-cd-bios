"""MMIO pre-block (Issue #173/#737).

``check_mmio_write`` runs before a write is performed or recorded as permitted.
It is a pre-execution refusal, not post-detection. The allowlist is empty by
default and the FORBIDDEN_MMIO set is the same set enforced by
``tools/block_device_predeny.py`` (0x1802, 0x1804, 0x1402, 0x1403; see also
``docs/173-safety-monitor-limits.md`` for the pinned-core monitoring limits).
"""
from .contract import Refused

FORBIDDEN_MMIO = frozenset({0x1802, 0x1804, 0x1402, 0x1403})
DEFAULT_ALLOWLIST = frozenset()
VALID_WIDTHS = (1, 2)


def _span(addr, width):
    if type(addr) is not int or not 0 <= addr <= 0xFFFF:
        raise Refused("MMIO_ADDRESS_INVALID")
    if type(width) is not int or width not in VALID_WIDTHS:
        raise Refused("MMIO_WIDTH_INVALID")
    if addr + width - 1 > 0xFFFF:
        raise Refused("MMIO_RANGE_INVALID")
    return range(addr, addr + width)


def check_mmio_write(addr, width, allowlist=DEFAULT_ALLOWLIST):
    """Refuse any MMIO write outside the (empty by default) allowlist."""
    if not isinstance(allowlist, (set, frozenset)):
        raise Refused("MMIO_ALLOWLIST_INVALID")
    span = _span(addr, width)
    if any(a in FORBIDDEN_MMIO for a in span):
        raise Refused("MMIO_FORBIDDEN")
    if not allowlist:
        raise Refused("MMIO_ALLOWLIST_EMPTY")
    if any(a not in allowlist for a in span):
        raise Refused("MMIO_NOT_ALLOWED")


class MmioGuard:
    """Records only writes that passed the pre-block check.

    The record is per-run: :meth:`reset` is called when a new permit is
    authorized so a stale write from an earlier run can never satisfy the
    genuine-run cross-check.
    """

    def __init__(self, allowlist=DEFAULT_ALLOWLIST):
        self._allowlist = allowlist
        self._writes = []

    @property
    def writes(self):
        return tuple(self._writes)

    def reset(self):
        """Forget recorded writes; the guard object (and allowlist) stays."""
        self._writes.clear()

    def before_write(self, addr, width):
        check_mmio_write(addr, width, self._allowlist)
        self._writes.append((addr, width))
