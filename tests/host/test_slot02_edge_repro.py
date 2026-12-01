"""HOST-ONLY edge repro for the $02 CD_BASE proto (Lane F gap).

Happy-path coverage alone accepts the DATA path but never probes the
21-bit range boundary, so this file pins the two edges the happy path
misses: base HI <$20 accepted vs HI >=$20 refused, and
offset == base - INDEX01 on the DATA path.

EXPERIMENTAL DEV-ONLY contract CD_BASE_PROTO_V1 only. This test exercises
the pure-Python host mirror tools/cd_base_proto.py, which mirrors the
guest logic in src/cd_base_proto.s (24-bit range check HI < $20, 24-bit
compare base vs INDEX01, 24-bit subtract offset=base-INDEX01, state at
$2400-$2407). It is NOT the genuine System Card CD_BASE ABI and proves
no compatibility. Genuine (1)-(6) stay UNKNOWN/BLOCKED per
docs/cd-base-abi-ledger.md; any genuine-ABI question is BLOCKED, never
answered here.

Scope: host only. No ROM changes, no ./rom media, no emulator/Geargrafx,
no norange/mutant kill. Mutant/norange coverage is explicitly out of scope
for this repro.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import cd_base_proto as P


def _split24(value):
    return (value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF)


def _inputs_for_base(base):
    lo, mid, hi = _split24(base)
    # 8-byte $20F8-$20FF block: al=track 1, ah/bl/dh=0, bh=$80, cl/ch/dl=base.
    return [1, 0, 0, 0x80, lo, mid, hi, 0]


class Slot02RangeEdgeTests(unittest.TestCase):
    """HI boundary: HI < $20 accepted, HI >= $20 refused with $21."""

    def test_hi_max_accepted(self):
        # $1FFFFF is the last 21-bit LBA (HI=$1F); must be DATA, not RANGE.
        out = P.proto_v1_full(_inputs_for_base(0x1FFFFF), sel_track=1, index01=150)
        self.assertEqual(out["a"], 0)
        self.assertEqual(out["c"], 0)
        self.assertEqual(out["z"], 1)

    def test_hi_boundary_refused(self):
        # $200000 is the first LBA beyond READ(6); HI=$20 must refuse.
        out = P.proto_v1_full(_inputs_for_base(0x200000), sel_track=1, index01=150)
        self.assertEqual(out["a"], P.ERR_RANGE)
        self.assertEqual(out["a"], 0x21)
        self.assertEqual(out["c"], 1)
        self.assertEqual(out["z"], 0)

    def test_hi_above_boundary_refused(self):
        for base in (0x210000, 0x7FFFFF, 0xFFFFFF):
            with self.subTest(base=hex(base)):
                out = P.proto_v1_full(_inputs_for_base(base), sel_track=1, index01=150)
                self.assertEqual(out["a"], P.ERR_RANGE)
                self.assertEqual(out["c"], 1)
                self.assertEqual(out["z"], 0)

    def test_range_refuse_preserves_state(self):
        good = P.proto_v1_full(_inputs_for_base(150), sel_track=1, index01=150)
        before = dict(good["state"])
        # State is flat ints, so shallow dict() fully isolates the expected
        # snapshot from the callee input: an in-place RANGE-refuse clobber
        # of base/offset/gen corrupts only the callee copy, never `before`.
        bad = P.proto_v1_full(_inputs_for_base(0x200000), sel_track=1,
                              index01=150, state=dict(before))
        self.assertEqual(bad["a"], P.ERR_RANGE)
        self.assertEqual(
            (bad["state"]["base_hi"], bad["state"]["base_mid"], bad["state"]["base_lo"]),
            (before["base_hi"], before["base_mid"], before["base_lo"]))
        self.assertEqual(
            (bad["state"]["off_hi"], bad["state"]["off_mid"], bad["state"]["off_lo"]),
            (before["off_hi"], before["off_mid"], before["off_lo"]))
        self.assertEqual(bad["state"]["gen"], before["gen"])
        self.assertEqual(bad["state"]["last"], P.ERR_RANGE)

    def test_range_check_applies_even_when_base_would_be_data(self):
        # INDEX01=0 makes every in-range base DATA; HI>=$20 must still refuse.
        out = P.proto_v1_full(_inputs_for_base(0x200000), sel_track=1, index01=0)
        self.assertEqual(out["a"], P.ERR_RANGE)


class Slot02OffsetEdgeTests(unittest.TestCase):
    """DATA path: stored offset must equal base - INDEX01 (24-bit)."""

    def _check_offset(self, base, index01):
        out = P.proto_v1_full(_inputs_for_base(base), sel_track=1, index01=index01)
        self.assertEqual(out["a"], 0, f"base={base:#x} index01={index01:#x}")
        self.assertEqual(out["c"], 0)
        self.assertEqual(out["z"], 1)
        want = base - index01
        self.assertEqual(
            (out["state"]["off_hi"], out["state"]["off_mid"], out["state"]["off_lo"]),
            (_split24(want)[2], _split24(want)[1], _split24(want)[0]))
        self.assertEqual(
            (out["state"]["base_hi"], out["state"]["base_mid"], out["state"]["base_lo"]),
            (_split24(base)[2], _split24(base)[1], _split24(base)[0]))
        return out

    def test_offset_zero_when_base_equals_index01(self):
        self._check_offset(150, 150)

    def test_offset_small(self):
        self._check_offset(155, 150)

    def test_offset_multibyte_borrow(self):
        # LO borrow cascading into MID and HI across the shapes below.
        self._check_offset(0x2000, 0x1234)
        self._check_offset(0x10000, 0x00FF)
        self._check_offset(0x010000, 150)

    def test_offset_large_max(self):
        out = self._check_offset(0x1FFFFF, 150)
        want = 0x1FFFFF - 150
        self.assertEqual(out["state"]["off_hi"], (want >> 16) & 0xFF)
        self.assertEqual(out["state"]["off_mid"], (want >> 8) & 0xFF)
        self.assertEqual(out["state"]["off_lo"], want & 0xFF)


class Slot02ExperimentalContractTests(unittest.TestCase):
    """Pin the DEV-only disclaimer so this repro can never read as genuine."""

    def test_mirror_disclaims_genuine_abi(self):
        doc = (P.__doc__ or "")
        self.assertIn("NOT the genuine", doc)
        self.assertIn("release_eligible=False", doc)

    def test_error_code_is_experimental_not_genuine(self):
        self.assertEqual(P.ERR_RANGE, 0x21)
        self.assertEqual(P.MAX_READ6, 0x1FFFFF)


if __name__ == "__main__":
    unittest.main()
