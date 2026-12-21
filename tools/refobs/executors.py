"""One executor-marker classification for every call path (Issue #173/#1295).

An executor is never recognised by a guessable string or by duck typing: the
marker must be the exact package-private sentinel object. Anything else -- a
missing marker, a spoofed string, a foreign sentinel or an attribute that
raises -- is ``UNKNOWN`` and is refused. The runner, the envelope and the
process-isolation path all call :func:`classify_executor`, so they cannot
disagree about what counts as synthetic, genuine or native.
"""
from .contract import Refused

# Package-private sentinels: an executor cannot claim a kind by guessing a
# string. They are re-exported by ``runner`` for the existing call sites.
SYNTHETIC_EXECUTOR = object()
GENUINE_EXECUTOR = object()
# The native record-stream executor is a third, explicitly marked kind. It is
# not genuine System Card execution: it runs the guarded synthetic guest on the
# pinned core and is bounded by the native record stream.
NATIVE_EXECUTOR = object()
EXECUTOR_KIND_ATTR = "_refobs_executor_kind"

GENUINE = "GENUINE"
SYNTHETIC = "SYNTHETIC"
NATIVE = "NATIVE"
UNKNOWN = "UNKNOWN"


def classify_executor(executor):
    """Return ``GENUINE``, ``SYNTHETIC`` or ``UNKNOWN`` for ``executor``.

    Attribute access is untrusted: a raising property is an unknown executor,
    never an escaping exception.
    """
    try:
        kind = getattr(executor, EXECUTOR_KIND_ATTR, None)
    except Exception:
        return UNKNOWN
    if kind is GENUINE_EXECUTOR:
        return GENUINE
    if kind is SYNTHETIC_EXECUTOR:
        return SYNTHETIC
    if kind is NATIVE_EXECUTOR:
        return NATIVE
    return UNKNOWN


def require_known_executor(executor):
    """Classify ``executor`` and refuse ``UNKNOWN`` with a fixed code."""
    kind = classify_executor(executor)
    if kind == UNKNOWN:
        raise Refused("EXECUTOR_UNMARKED")
    return kind
