"""Native-execution BRAM handoff (Issue #1306, Round 40 Lane I).

The native record-stream executor refuses a write that reaches BRAM bank
``$F7`` because no disposable BRAM image is wired to it
(``NATIVE_BRAM_UNGUARDED``). This module supplies the missing handoff without
changing that executor: :class:`NativeBramGuard` wraps an already-begun
:class:`refobs.isolation.BramIsolation`, hands the native child only the
disposable working image, and re-checks both images afterwards.

Design:

- **The original is never handed out.** The handoff carries the working path,
  its pinned identity and the pinned image digest -- never the original path
  or a descriptor of it.
- **Protection is established before launch.** No guard, a guard whose
  ``begin()`` has not succeeded, equal paths, an unpinned digest or a missing
  pin refuses with a fixed code before anything can be launched.
- **Fail closed after the run.** The original is re-hashed independently of
  the wrapped report; a change is refused with a fixed code. The report is
  normalized and publishes only changed-region lengths, never offsets or
  bytes.
- **Every exit path finishes.** The context manager re-verifies on timeout,
  abnormal exit and exception as well as on success, and the original image is
  only ever read, never written back.

This is a host model: it runs no genuine System Card code, makes no ABI claim
and changes no safety gate.
"""
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .contract import Refused
from .isolation import BramIsolation, IsolationReport, sha256_file
from .permit import is_sha256

__all__ = [
    "NativeBramGuard",
    "NativeBramHandoff",
]

# Fixed refusal codes. They are safe to log: no path, hash, offset or byte
# value appears in them. The names match the isolation/process-boundary codes
# so the later native_executor hook can map them without a second vocabulary.
BRAM_ISOLATION_MISSING = "BRAM_ISOLATION_MISSING"
BRAM_ISOLATION_NOT_STARTED = "BRAM_ISOLATION_NOT_STARTED"
BRAM_ISOLATION_UNPINNED = "BRAM_ISOLATION_UNPINNED"
BRAM_NOT_DISPOSABLE_COPY = "BRAM_NOT_DISPOSABLE_COPY"
BRAM_ORIGINAL_MISMATCH = "BRAM_ORIGINAL_MISMATCH"
BRAM_ORIGINAL_CHANGED = "BRAM_ORIGINAL_CHANGED"
BRAM_IMAGE_MISSING = "BRAM_IMAGE_MISSING"
BRAM_IMAGE_REPLACED = "BRAM_IMAGE_REPLACED"
BRAM_CHECK_EXCEPTION = "BRAM_CHECK_EXCEPTION"
BRAM_CHECK_MALFORMED = "BRAM_CHECK_MALFORMED"


@dataclass(frozen=True)
class NativeBramHandoff:
    """The one image a native child may open: the disposable copy.

    ``identity`` is the pinned ``(st_dev, st_ino)`` so a child-side re-check can
    detect a path swap; ``sha256`` is the pinned image digest. The original
    image is deliberately absent from this descriptor.
    """

    path: Path
    identity: tuple
    sha256: str


class NativeBramGuard:
    """Hands a native child the disposable BRAM image and re-verifies it.

    The wrapped :class:`BramIsolation` must already have begun: this guard
    never begins, re-pins or reopens it. ``arm()`` binds the handoff, and
    ``finish()`` performs the one post-run re-verification (also on timeout,
    abnormal exit or exception).
    """

    def __init__(self, guard):
        self._guard = guard
        self._handoff = None
        self._original = None
        self._expected_original = None
        self._report = None
        self._failure = None
        self._finished = False

    # -- read-only views ---------------------------------------------------

    @property
    def handoff(self):
        """The child-visible image descriptor; refuses before ``arm()``."""
        if self._handoff is None or self._finished:
            raise Refused(BRAM_ISOLATION_NOT_STARTED)
        self._check_working_identity()
        return self._handoff

    @property
    def report(self):
        """The normalized post-run report, or ``None`` before ``finish()``."""
        return self._report

    # -- lifecycle ---------------------------------------------------------

    def arm(self):
        """Bind to an already-begun isolation and return the child handoff.

        Any failure releases the wrapped pinned descriptor once (best effort),
        so a refused arm cannot leave the image pinned open. The original is
        never modified by that release or by this guard.
        """
        if self._finished:
            raise Refused(BRAM_ISOLATION_NOT_STARTED)
        if self._handoff is not None:
            return self.handoff
        try:
            return self._arm()
        except BaseException:
            self._release()
            raise

    def _arm(self):
        guard = self._guard
        if guard is None or not isinstance(guard, BramIsolation):
            raise Refused(BRAM_ISOLATION_MISSING)
        if self._guard_value("begun") is not True:
            raise Refused(BRAM_ISOLATION_NOT_STARTED)
        expected_original = self._guard_value("expected_original_sha256")
        expected_image = self._guard_value("expected_image_sha256")
        if not is_sha256(expected_original) or not is_sha256(expected_image):
            raise Refused(BRAM_ISOLATION_UNPINNED)
        working = self._path("working_path")
        original = self._path("original_path")
        if (self._same_path(original, working)
                or self._guard_value("is_disposable_copy") is not True):
            raise Refused(BRAM_NOT_DISPOSABLE_COPY)
        identity = self._guard_value("pinned_identity")
        if (not isinstance(identity, tuple) or len(identity) != 2
                or any(type(value) is not int or value < 0 for value in identity)):
            raise Refused(BRAM_ISOLATION_UNPINNED)
        # Before-run original check, independent of the wrapped begin(): a
        # swap between begin() and arm() is refused here.
        try:
            current = sha256_file(original)
        except OSError:
            raise Refused(BRAM_ORIGINAL_MISMATCH) from None
        if current != expected_original:
            raise Refused(BRAM_ORIGINAL_MISMATCH)
        self._original = original
        self._expected_original = expected_original
        self._handoff = NativeBramHandoff(
            path=working, identity=identity, sha256=expected_image)
        try:
            self._check_working_identity()
        except BaseException:
            # The handoff must not stay published: _release() refuses to close
            # the pinned descriptor while it is set, so a refused arm would
            # leak it. Clearing it lets the arm() handler release once.
            self._handoff = None
            raise
        return self._handoff

    def finish(self):
        """Re-verify the wrapped isolation exactly once and return the report.

        It is idempotent, so a timeout, abnormal exit or exception path can
        call it in a ``finally``/``__exit__`` without leaving the pinned
        descriptor open or verifying twice. A changed original refuses with
        ``BRAM_ORIGINAL_CHANGED``; a changed copy is reported with
        ``aborted`` set and only changed-region lengths.
        """
        if self._finished:
            if self._failure is not None:
                raise self._failure
            return self._report
        if self._handoff is None:
            raise Refused(BRAM_ISOLATION_NOT_STARTED)
        self._finished = True
        try:
            raw = self._guard.verify_after()
        except Refused as exc:
            self._failure = exc
            raise
        except Exception:
            self._failure = Refused(BRAM_CHECK_EXCEPTION)
            raise self._failure from None
        try:
            report = self._normalize(raw)
        except Refused as exc:
            self._failure = exc
            raise
        self._report = report
        try:
            self._check_original(report)
        except Refused as exc:
            self._failure = exc
            raise
        return report

    def __enter__(self):
        self.arm()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.finish()
        except BaseException as failure:
            if exc is not None:
                # An integrity refusal wins over the run's own abort, but the
                # original exception stays attached as the cause.
                raise failure from exc
            raise
        return False

    # -- checks ------------------------------------------------------------

    def _guard_value(self, name):
        """Read one wrapped attribute, turning an untrusted raise into a code."""
        try:
            return getattr(self._guard, name)
        except Exception:
            raise Refused(BRAM_ISOLATION_MISSING) from None

    def _path(self, name):
        try:
            return Path(os.fspath(self._guard_value(name)))
        except (TypeError, ValueError):
            raise Refused(BRAM_ISOLATION_MISSING) from None

    @staticmethod
    def _same_path(left, right):
        try:
            return os.path.samefile(left, right)
        except OSError:
            try:
                return os.path.realpath(left) == os.path.realpath(right)
            except Exception:
                return True  # cannot tell: fail closed

    def _check_working_identity(self):
        handoff = self._handoff
        if handoff is None:
            raise Refused(BRAM_ISOLATION_NOT_STARTED)
        try:
            info = os.lstat(handoff.path)
        except (OSError, ValueError):
            raise Refused(BRAM_IMAGE_MISSING) from None
        if (not stat.S_ISREG(info.st_mode)
                or (info.st_dev, info.st_ino) != handoff.identity):
            raise Refused(BRAM_IMAGE_REPLACED)

    def _check_original(self, report):
        try:
            current = sha256_file(self._original)
        except (OSError, ValueError):
            current = None
        if not report.original_unchanged or current != self._expected_original:
            raise Refused(BRAM_ORIGINAL_CHANGED)

    @staticmethod
    def _normalize(raw):
        """Validate the wrapped report; keep lengths, drop everything else."""
        try:
            original = raw.original_unchanged
            image = raw.image_unchanged
            aborted = raw.aborted
            lengths = raw.changed_region_lengths
        except Exception:
            raise Refused(BRAM_CHECK_MALFORMED) from None
        if (not isinstance(original, bool) or not isinstance(image, bool)
                or not isinstance(aborted, bool)):
            raise Refused(BRAM_CHECK_MALFORMED)
        if not isinstance(lengths, (tuple, list)):
            raise Refused(BRAM_CHECK_MALFORMED)
        normalized = []
        for value in lengths:
            if type(value) is not int or value < 0:
                raise Refused(BRAM_CHECK_MALFORMED)
            normalized.append(value)
        return IsolationReport(
            image_unchanged=image,
            original_unchanged=original,
            changed_region_lengths=tuple(normalized),
            aborted=aborted or not image or not original,
        )

    def _release(self):
        """Close the wrapped pinned descriptor once after a refused arm."""
        if self._handoff is not None or self._finished:
            return
        try:
            verify = getattr(self._guard, "verify_after", None)
            if callable(verify):
                verify()
        except Exception:
            pass
