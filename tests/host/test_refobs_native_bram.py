"""Host-only tests for the native BRAM handoff (Issue #1306, Round 40 Lane I).

Synthetic BRAM files in a temporary directory only: no real save data, no
``./rom`` media, no emulator and no genuine execution. A "native child" is
represented by writes to the handed-off working image; the guard, not a
process, is the subject.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from refobs import isolation  # noqa: E402
from refobs import native_bram  # noqa: E402
from refobs.contract import Refused  # noqa: E402

IMAGE = b"0123456789"


class NativeBramGuardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.original = self.tmp / "save.bram"
        self.working = self.tmp / "run.bram"
        self.original.write_bytes(IMAGE)
        self.working.write_bytes(IMAGE)
        self.digest = isolation.sha256_file(self.working)

    def guard(self, **overrides):
        values = dict(
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        values.update(overrides)
        return isolation.BramIsolation(self.original, self.working, **values)

    def begun(self, **overrides):
        wrapped = self.guard(**overrides)
        wrapped.begin()
        return wrapped

    def armed(self, **overrides):
        wrapped = native_bram.NativeBramGuard(self.begun(**overrides))
        return wrapped, wrapped.arm()

    # -- the handoff -------------------------------------------------------

    def test_handoff_is_the_disposable_copy_only(self):
        _wrapped, handoff = self.armed()
        self.assertEqual(handoff.path, self.working)
        self.assertNotEqual(handoff.path, self.original)
        self.assertFalse(os.path.samefile(handoff.path, self.original))
        self.assertEqual(handoff.sha256, self.digest)
        self.assertEqual(set(vars(handoff)), {"path", "identity", "sha256"})
        self.assertNotIn(str(self.original), repr(handoff))

    def test_handoff_before_arm_is_refused(self):
        wrapped = native_bram.NativeBramGuard(self.begun())
        with self.assertRaises(Refused) as caught:
            wrapped.handoff
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_NOT_STARTED)

    def test_handoff_is_refused_after_finish(self):
        wrapped, _handoff = self.armed()
        wrapped.finish()
        with self.assertRaises(Refused) as caught:
            wrapped.handoff
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_NOT_STARTED)

    # -- read/write isolation ----------------------------------------------

    def test_native_side_write_is_visible_only_in_the_working_copy(self):
        before = os.stat(self.original)
        wrapped, handoff = self.armed()
        Path(handoff.path).write_bytes(b"012345678X")
        report = wrapped.finish()
        self.assertTrue(report.aborted)
        self.assertFalse(report.image_unchanged)
        self.assertTrue(report.original_unchanged)
        self.assertEqual(report.changed_region_lengths, (1,))
        self.assertEqual(self.working.read_bytes(), b"012345678X")
        self.assertEqual(self.original.read_bytes(), IMAGE)
        # Never written back: same inode, same content, same mtime.
        after = os.stat(self.original)
        self.assertEqual(
            (before.st_dev, before.st_ino, before.st_mtime_ns),
            (after.st_dev, after.st_ino, after.st_mtime_ns),
        )
        self.assertNotIn(str(self.working), repr(report))
        self.assertNotIn("012345678X", repr(report))

    def test_clean_run_reports_no_change(self):
        wrapped, _handoff = self.armed()
        report = wrapped.finish()
        self.assertFalse(report.aborted)
        self.assertTrue(report.image_unchanged)
        self.assertTrue(report.original_unchanged)
        self.assertEqual(report.changed_region_lengths, ())

    def test_two_changed_regions_report_two_lengths(self):
        wrapped, handoff = self.armed()
        Path(handoff.path).write_bytes(b"X12345678Y")
        report = wrapped.finish()
        self.assertEqual(report.changed_region_lengths, (1, 1))

    # -- timeout / abnormal exit / exception -------------------------------

    def test_timeout_path_finishes_and_keeps_the_original_intact(self):
        wrapped = native_bram.NativeBramGuard(self.begun())
        with self.assertRaises(TimeoutError):
            with wrapped:
                self.working.write_bytes(b"X123456789")
                raise TimeoutError("native child timed out")
        self.assertEqual(self.original.read_bytes(), IMAGE)
        self.assertTrue(wrapped.report.original_unchanged)
        self.assertFalse(wrapped.report.image_unchanged)
        self.assertEqual(wrapped.report.changed_region_lengths, (1,))

    def test_abnormal_exit_path_finishes(self):
        wrapped = native_bram.NativeBramGuard(self.begun())
        with self.assertRaises(SystemExit):
            with wrapped:
                raise SystemExit(3)
        self.assertIsNotNone(wrapped.report)
        self.assertFalse(wrapped.report.aborted)

    def test_exception_path_still_verifies_exactly_once(self):
        guard = self.begun()
        wrapped = native_bram.NativeBramGuard(guard)
        with mock.patch.object(guard, "verify_after",
                               wraps=guard.verify_after) as verify:
            with self.assertRaises(RuntimeError):
                with wrapped:
                    raise RuntimeError("native child failed")
        verify.assert_called_once()

    def test_changed_original_on_timeout_path_is_still_refused(self):
        wrapped = native_bram.NativeBramGuard(self.begun())
        with self.assertRaises(Refused) as caught:
            with wrapped:
                self.original.write_bytes(b"XXXXXXXXXX")
                raise TimeoutError("native child timed out")
        self.assertEqual(caught.exception.code, native_bram.BRAM_ORIGINAL_CHANGED)
        self.assertIsInstance(caught.exception.__cause__, TimeoutError)

    # -- fail closed after the run -----------------------------------------

    def test_changed_original_is_refused(self):
        wrapped, _handoff = self.armed()
        self.original.write_bytes(b"XXXXXXXXXX")
        with self.assertRaises(Refused) as caught:
            wrapped.finish()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ORIGINAL_CHANGED)
        self.assertIsNotNone(wrapped.report)
        self.assertFalse(wrapped.report.original_unchanged)

    def test_changed_original_behind_a_lying_report_is_still_refused(self):
        guard = self.begun()
        wrapped = native_bram.NativeBramGuard(guard)
        wrapped.arm()
        self.original.write_bytes(b"XXXXXXXXXX")
        lying = isolation.IsolationReport(
            image_unchanged=True, original_unchanged=True,
            changed_region_lengths=(), aborted=False)
        with mock.patch.object(guard, "verify_after", return_value=lying):
            with self.assertRaises(Refused) as caught:
                wrapped.finish()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ORIGINAL_CHANGED)

    def test_verify_exception_is_a_fixed_code(self):
        guard = self.begun()
        wrapped = native_bram.NativeBramGuard(guard)
        wrapped.arm()
        with mock.patch.object(guard, "verify_after",
                               side_effect=RuntimeError("untrusted report")):
            with self.assertRaises(Refused) as caught:
                wrapped.finish()
        self.assertEqual(caught.exception.code, native_bram.BRAM_CHECK_EXCEPTION)

    def test_malformed_report_is_refused(self):
        guard = self.begun()
        wrapped = native_bram.NativeBramGuard(guard)
        wrapped.arm()

        class Malformed:
            original_unchanged = "yes"
            image_unchanged = True
            changed_region_lengths = ()
            aborted = False

        with mock.patch.object(guard, "verify_after", return_value=Malformed()):
            with self.assertRaises(Refused) as caught:
                wrapped.finish()
        self.assertEqual(caught.exception.code, native_bram.BRAM_CHECK_MALFORMED)

    def test_finish_is_idempotent_and_verifies_once(self):
        guard = self.begun()
        wrapped = native_bram.NativeBramGuard(guard)
        wrapped.arm()
        with mock.patch.object(guard, "verify_after",
                               wraps=guard.verify_after) as verify:
            first = wrapped.finish()
            second = wrapped.finish()
        verify.assert_called_once()
        self.assertEqual(first, second)

    def test_finish_before_arm_is_refused(self):
        wrapped = native_bram.NativeBramGuard(self.begun())
        with self.assertRaises(Refused) as caught:
            wrapped.finish()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_NOT_STARTED)

    # -- refusal before launch ---------------------------------------------

    def test_no_guard_is_refused(self):
        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(None).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_MISSING)

    def test_duck_typed_guard_is_refused(self):
        class DuckGuard:
            begun = True
            expected_original_sha256 = self.digest

        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(DuckGuard()).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_MISSING)

    def test_not_begun_guard_is_refused(self):
        wrapped = native_bram.NativeBramGuard(self.guard())
        with self.assertRaises(Refused) as caught:
            wrapped.arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_NOT_STARTED)

    def test_same_path_is_refused(self):
        class SamePathAllowed(isolation.BramIsolation):
            def _require_disposable_copy(self):
                return None

        guard = SamePathAllowed(
            self.original,
            self.original,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        guard.begin()
        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(guard).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_NOT_DISPOSABLE_COPY)

    def test_unpinned_digest_is_refused(self):
        class Unpinned(isolation.BramIsolation):
            @property
            def expected_original_sha256(self):
                return "not-a-digest"

        guard = Unpinned(
            self.original,
            self.working,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        guard.begin()
        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(guard).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ISOLATION_UNPINNED)

    def test_changed_original_before_arm_is_refused(self):
        guard = self.begun()
        self.original.write_bytes(b"XXXXXXXXXX")
        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(guard).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_ORIGINAL_MISMATCH)

    def test_path_swap_before_handoff_is_refused(self):
        wrapped, _handoff = self.armed()
        replacement = self.tmp / "replacement.bram"
        replacement.write_bytes(IMAGE)
        os.replace(replacement, self.working)
        with self.assertRaises(Refused) as caught:
            wrapped.handoff
        self.assertEqual(caught.exception.code, native_bram.BRAM_IMAGE_REPLACED)

    def test_refused_arm_releases_the_pinned_descriptor(self):
        # A failure after the handoff is built must still release the wrapped
        # pinned descriptor: the arm() contract says so, and a leaked fd would
        # keep the image pinned open after the refusal.
        guard = self.begun()
        replacement = self.tmp / "replacement.bram"
        replacement.write_bytes(IMAGE)
        os.replace(replacement, self.working)  # same bytes, different inode
        with self.assertRaises(Refused) as caught:
            native_bram.NativeBramGuard(guard).arm()
        self.assertEqual(caught.exception.code, native_bram.BRAM_IMAGE_REPLACED)
        self.assertIsNone(guard._pinned_fd)

    # -- the isolation.py accessor -----------------------------------------

    def test_is_disposable_copy_accessor_does_not_weaken_the_pin(self):
        self.assertTrue(self.guard().is_disposable_copy)
        same = isolation.BramIsolation(
            self.original,
            self.original,
            expected_original_sha256=self.digest,
            expected_image_sha256=self.digest,
        )
        self.assertFalse(same.is_disposable_copy)
        with self.assertRaises(Refused) as caught:
            same.begin()
        self.assertEqual(caught.exception.code, "BRAM_NOT_DISPOSABLE_COPY")


if __name__ == "__main__":
    unittest.main()
