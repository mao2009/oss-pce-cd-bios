import unittest

from tools.refobs.bram_harness import (
    SyntheticBramIsolation,
    IsolationViolation,
)
from tools.refobs.slots.slot_1d import bram_profiles


class TestSyntheticBramIsolation(unittest.TestCase):
    def setUp(self):
        self.img = bram_profiles()[0].image
        self.h = SyntheticBramIsolation(self.img, allowed_start=4, allowed_end=16)

    def test_real_save_not_accessed(self):
        # only bytes accepted
        with self.assertRaises(ValueError):
            SyntheticBramIsolation("/tmp/secret.sav")  # type: ignore

    def test_initial_reproducible(self):
        h2 = SyntheticBramIsolation(self.img, allowed_start=4, allowed_end=16)
        self.assertEqual(self.h.buffer, h2.buffer)
        self.assertEqual(self.h.initial, h2.initial)

    def test_allowed_read_write(self):
        self.h.write(4, b"\x01\x02")
        self.assertEqual(self.h.read(4, 2), b"\x01\x02")
        self.assertFalse(self.h.verify_unchanged())

    def test_out_of_range_read_rejected(self):
        with self.assertRaises(IsolationViolation):
            self.h.read(0, 1)
        with self.assertRaises(IsolationViolation):
            self.h.read(16, 1)
        with self.assertRaises(IsolationViolation):
            self.h.read(4, 20)

    def test_out_of_range_write_rejected(self):
        with self.assertRaises(IsolationViolation):
            self.h.write(0, b"\x01")
        with self.assertRaises(IsolationViolation):
            self.h.write(15, b"\x01\x02")

    def test_reset_restores_initial(self):
        self.h.write(4, b"\xff" * 4)
        self.h.reset()
        self.assertTrue(self.h.verify_unchanged())
        self.assertEqual(self.h.report().writes, 0)

    def test_abnormal_termination_restores(self):
        try:
            with self.h:
                self.h.write(4, b"\xff" * 4)
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        self.assertTrue(self.h.aborted)
        self.assertTrue(self.h.verify_unchanged())

    def test_abnormal_termination_preserves_log_and_violations(self):
        try:
            with self.h:
                self.h.read(4, 1)
                try:
                    self.h.read(0, 1)
                except IsolationViolation:
                    pass
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        self.assertTrue(self.h.aborted)
        self.assertTrue(self.h.verify_unchanged())
        r = self.h.report()
        self.assertEqual(r.reads, 1)
        self.assertEqual(r.violations, 1)

    def test_normal_context_no_abort(self):
        with self.h:
            self.h.read(4, 1)
        self.assertFalse(self.h.aborted)
        self.assertTrue(self.h.verify_unchanged())

    def test_report_counts(self):
        self.h.read(4, 2)
        self.h.write(4, b"\x01")
        try:
            self.h.read(0, 1)
        except IsolationViolation:
            pass
        r = self.h.report()
        self.assertEqual(r.reads, 1)
        self.assertEqual(r.writes, 1)
        self.assertEqual(r.violations, 1)

    def test_cold_warm_identical(self):
        h = SyntheticBramIsolation(self.img)
        snap_cold = h.buffer
        h.write(0, b"\xaa")
        h.reset()
        self.assertEqual(h.buffer, snap_cold)


if __name__ == "__main__":
    unittest.main()
