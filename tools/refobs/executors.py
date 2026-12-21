"""One executor-marker classification for every call path (Issue #173/#1295).

An executor is never recognised by a guessable string or by duck typing: the
marker must be the exact package-private sentinel object. Anything else -- a
missing marker, a spoofed string, a foreign sentinel or an attribute that
raises -- is ``UNKNOWN`` and is refused. The runner, the envelope and the
process-isolation path all call :func:`classify_executor`, so they cannot
disagree about what counts as synthetic, genuine or native.
"""
import re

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
EXECUTOR_ID_ATTR = "_refobs_executor_id"

GENUINE = "GENUINE"
SYNTHETIC = "SYNTHETIC"
NATIVE = "NATIVE"
UNKNOWN = "UNKNOWN"

_EXECUTOR_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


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


def executor_identity(executor):
    """Return the executor's declared identity token, or ``None``.

    The identity is an opaque, strictly shaped token (for example
    ``host-model:synthetic`` or ``native-probe:geargrafx``). It names the
    executor implementation and its execution class; an Owner approval can bind
    it so one approval cannot be used with a different executor. Like the
    environment id it is *asserted* by the executor, not attested. Attribute
    access is untrusted: a raising or malformed value is ``None``.
    """
    try:
        value = getattr(executor, EXECUTOR_ID_ATTR, None)
    except Exception:
        return None
    if not isinstance(value, str) or _EXECUTOR_ID.fullmatch(value) is None:
        return None
    return value


def require_known_executor(executor):
    """Classify ``executor`` and refuse ``UNKNOWN`` with a fixed code."""
    kind = classify_executor(executor)
    if kind == UNKNOWN:
        raise Refused("EXECUTOR_UNMARKED")
    return kind
