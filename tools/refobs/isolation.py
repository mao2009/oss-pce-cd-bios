"""Disposable BRAM copy isolation (Issue #173/#1016).

The observation runs against a disposable copy, never the original save image.
Both hashes are checked before the run; after the run the copy and the original
are re-checked. A changed copy fails closed and reports only the lengths of the
changed regions -- never offsets, bytes or the image itself.
"""
import hashlib
from dataclasses import dataclass
from pathlib import Path

from .contract import Refused


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def changed_region_lengths(before, after):
    """Lengths of consecutive differing runs; no offsets or bytes are returned."""
    lengths = []
    run = 0
    for left, right in zip(before, after):
        if left != right:
            run += 1
        elif run:
            lengths.append(run)
            run = 0
    if run:
        lengths.append(run)
    if len(before) != len(after):
        lengths.append(abs(len(before) - len(after)))
    return tuple(lengths)


@dataclass(frozen=True)
class IsolationReport:
    """Sanitized post-run isolation result. Region lengths only."""

    image_unchanged: bool
    original_unchanged: bool
    changed_region_lengths: tuple[int, ...]
    aborted: bool


class BramIsolation:
    """Guards one disposable BRAM image for the duration of one run."""

    def __init__(self, original_path, working_path, *, expected_original_sha256,
                 expected_image_sha256, digest=sha256_file):
        self._original = Path(original_path)
        self._working = Path(working_path)
        self._expected_original = expected_original_sha256
        self._expected_image = expected_image_sha256
        self._digest = digest
        self._before_image = None
        self._before_digest = None
        self._begun = False

    @property
    def expected_original_sha256(self):
        return self._expected_original

    @property
    def expected_image_sha256(self):
        return self._expected_image

    @property
    def working_path(self):
        """The disposable image this guard pins and verifies."""
        return self._working

    @property
    def original_path(self):
        """The original save image, never handed to an executor."""
        return self._original

    @property
    def begun(self):
        return self._begun

    def _require_disposable_copy(self):
        if self._original.resolve() == self._working.resolve():
            raise Refused("BRAM_NOT_DISPOSABLE_COPY")

    def _check_original(self):
        if not self._original.is_file():
            raise Refused("BRAM_IMAGE_MISSING")
        original = self._digest(self._original)
        if original != self._expected_original:
            raise Refused("BRAM_ORIGINAL_MISMATCH")
        return original

    def _check_image(self):
        if not self._working.is_file():
            raise Refused("BRAM_IMAGE_MISSING")
        image = self._digest(self._working)
        if image != self._expected_image:
            raise Refused("BRAM_IMAGE_MISMATCH")
        return image

    def begin(self):
        """Verify the copy and the original before any execution."""
        self._require_disposable_copy()
        self._check_original()
        image = self._check_image()
        self._before_image = self._working.read_bytes()
        self._before_digest = image
        self._begun = True

    def verify_after(self):
        """Re-check both images after the run. Always re-checks the original."""
        if not self._begun:
            raise Refused("BRAM_ISOLATION_NOT_STARTED")
        original = self._digest(self._original)
        image = self._digest(self._working)
        original_unchanged = original == self._expected_original
        image_unchanged = image == self._before_digest
        lengths = ()
        if not image_unchanged:
            lengths = changed_region_lengths(self._before_image, self._working.read_bytes())
        return IsolationReport(
            image_unchanged=image_unchanged,
            original_unchanged=original_unchanged,
            changed_region_lengths=lengths,
            aborted=not image_unchanged or not original_unchanged,
        )
