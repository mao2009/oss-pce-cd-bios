"""Sanitized observation reporting (Issue #173/#1016).

Only fixed keys and counts leave the runtime: no paths, hashes, media identity,
register values or raw memory bytes.
"""
import re

from .contract import Observation

REPORT_KEYS = (
    "abort",
    "returned",
    "return_proven",
    "exit_recorded",
    "instructions",
    "mmio_writes",
    "ram_delta_bytes",
    "bram_delta_bytes",
)
_ABORT_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}\Z")


def sanitize_code(code):
    """Return a fixed-shape code, or a generic one if the input is not one."""
    if code is None:
        return None
    if isinstance(code, str) and _ABORT_CODE.fullmatch(code):
        return code
    return "ABORT"


def sanitize(observation, *, abort=None):
    """Return the fixed-key report for ``observation`` (possibly None)."""
    code = sanitize_code(abort)
    if not isinstance(observation, Observation):
        return {
            "abort": code or "OBSERVATION_MISSING",
            "returned": False,
            "return_proven": False,
            "exit_recorded": False,
            "instructions": 0,
            "mmio_writes": 0,
            "ram_delta_bytes": 0,
            "bram_delta_bytes": 0,
        }
    report = {
        "abort": code,
        "returned": observation.returned is True,
        "return_proven": observation.return_proven is True,
        "exit_recorded": observation.exit is not None,
        "instructions": observation.instructions,
        "mmio_writes": len(observation.mmio_writes),
        "ram_delta_bytes": len(observation.ram_delta),
        "bram_delta_bytes": len(observation.bram_delta),
    }
    return {key: report[key] for key in REPORT_KEYS}
