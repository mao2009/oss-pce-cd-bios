"""Disposable BRAM copy isolation (Issue #173/#1016).

The observation runs against a disposable copy, never the original save image.
Both hashes are checked before the run; after the run the copy and the original
are re-checked. A changed copy fails closed and reports only the lengths of the
changed regions -- never offsets, bytes or the image itself.

The working image is *pinned* by an open descriptor (``O_NOFOLLOW``) before the
run: the pre-run digest, the bytes used for the post-run diff and the post-run
digest all come from that one inode, and the path is compared against it. A
rename, symlink swap or replacement of the path is therefore detected instead
of silently verifying a different file. The descriptor cannot follow the image
into an executor that opens the path itself; that remaining window is a
documented limitation of the host model.
"""
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from .contract import Refused


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_all(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def sha256_fd(fd):
    """Stream the pinned descriptor into a digest (no whole-file buffer)."""
    digest = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    while True:
        chunk = os.read(fd, 65536)
        if not chunk:
            return digest.hexdigest()
        digest.update(chunk)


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
        self._pinned_fd = None
        self._pinned_identity = None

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

    @property
    def pinned_identity(self):
        """``(st_dev, st_ino)`` of the pinned working image, or ``None``."""
        return self._pinned_identity

    @property
    def is_disposable_copy(self):
        """Whether the working image is a distinct path from the original."""
        return self._original.resolve() != self._working.resolve()

    def _require_disposable_copy(self):
        if not self.is_disposable_copy:
            raise Refused("BRAM_NOT_DISPOSABLE_COPY")

    def _check_original(self):
        if not self._original.is_file():
            raise Refused("BRAM_IMAGE_MISSING")
        original = self._digest(self._original)
        if original != self._expected_original:
            raise Refused("BRAM_ORIGINAL_MISMATCH")
        return original

    def _pin_working(self):
        """Open the working image once, without following a symlink.

        Returns ``(fd, identity)``. The descriptor is the anchor for every
        later digest/read, so a path swap cannot substitute another file.
        """
        flags = os.O_RDONLY
        flags |= getattr(os, "O_NOFOLLOW", 0)
        flags |= getattr(os, "O_CLOEXEC", 0)
        # O_NONBLOCK has no effect on a regular file, but keeps a FIFO or device
        # from blocking the open before fstat can refuse it.
        flags |= getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(self._working, flags)
        except OSError:
            raise Refused("BRAM_IMAGE_MISSING") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise Refused("BRAM_IMAGE_NOT_REGULAR")
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        return fd, (info.st_dev, info.st_ino)

    def _path_identity(self):
        """Identity of the path now, without following a symlink."""
        try:
            info = os.lstat(self._working)
        except OSError:
            raise Refused("BRAM_IMAGE_MISSING") from None
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise Refused("BRAM_IMAGE_NOT_REGULAR")
        return (info.st_dev, info.st_ino)

    def _check_image(self):
        if self._pinned_fd is not None:
            image = sha256_fd(self._pinned_fd)
            if self._path_identity() != self._pinned_identity:
                raise Refused("BRAM_IMAGE_REPLACED")
        else:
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
        fd, identity = self._pin_working()
        try:
            self._pinned_fd = fd
            self._pinned_identity = identity
            image = self._check_image()
            before = _read_all(fd)
        except BaseException:
            self._pinned_fd = None
            self._pinned_identity = None
            os.close(fd)
            raise
        self._before_image = before
        self._before_digest = image
        self._begun = True

    def verify_after(self):
        """Re-check both images after the run. Always re-checks the original."""
        if not self._begun:
            raise Refused("BRAM_ISOLATION_NOT_STARTED")
        try:
            original = self._digest(self._original)
            if self._pinned_fd is not None:
                image = sha256_fd(self._pinned_fd)
                if self._path_identity() != self._pinned_identity:
                    raise Refused("BRAM_IMAGE_REPLACED")
                replaced = False
            else:
                replaced = False
                image = self._digest(self._working)
            original_unchanged = original == self._expected_original
            image_unchanged = image == self._before_digest and not replaced
            lengths = ()
            if not image_unchanged:
                if replaced or self._pinned_fd is None:
                    after = self._working.read_bytes()
                else:
                    after = _read_all(self._pinned_fd)
                lengths = changed_region_lengths(self._before_image, after)
        finally:
            if self._pinned_fd is not None:
                try:
                    os.close(self._pinned_fd)
                except OSError:
                    pass
                self._pinned_fd = None
        return IsolationReport(
            image_unchanged=image_unchanged,
            original_unchanged=original_unchanged,
            changed_region_lengths=lengths,
            aborted=not image_unchanged or not original_unchanged,
        )
