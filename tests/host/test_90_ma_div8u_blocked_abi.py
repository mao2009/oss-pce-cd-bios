"""Lane D: $50 MA_DIV8U / MA_CBASIS remains BLOCKED_ABI (Issue #90).

This file is the independent contract-verification base for the conflict:
it asserts the freeze stays in place and exercises only a HYPOTHESIS model
plus synthetic fixtures. It does NOT implement the slot, does NOT claim a
reference ABI, and does NOT run genuine media.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_rom
import ma_div8u_hypothesis_model as hyp
from build_rom import overrides

CONTRACTS = ROOT / "spec" / "api_contracts.json"
DEV = ROOT / "spec" / "dev_implementations.json"


def load_contract():
    data = json.loads(CONTRACTS.read_text(encoding="utf-8"))
    for e in data["apis"]:
        if e.get("slot") == 80:
            return e
    raise KeyError("slot 80 not found")


def load_dev():
    data = json.loads(DEV.read_text(encoding="utf-8"))
    for e in data["slots"]:
        if e.get("id") == 80:
            return e
    raise KeyError("dev slot 80 not found")


class Slot50StaysBlockedTests(unittest.TestCase):
    def test_override_file_exists_but_genuine_abi_stays_blocked(self):
        self.assertIn(0x50, overrides())
        self.assertTrue((ROOT / "src" / "overrides" / "slot_50.s").exists())

    def test_dev_state_not_ready_with_dev_implementation(self):
        dev = load_dev()
        self.assertEqual(dev["state"], "NOT_READY")
        self.assertEqual(dev["implementation"]["source"], "src/overrides/slot_50.s")
        self.assertEqual(dev["abi_contract"]["status"], "UNKNOWN")
        self.assertEqual(dev["approval"], {"approved_by": None, "review_ref": None})

    def test_contract_fields_all_unknown(self):
        c = load_contract()
        for field in ("arguments", "returns", "clobbered", "preserved", "stack",
                      "mpr", "ram", "flags", "irq", "errors", "synchronization"):
            self.assertEqual(c["contract"][field]["status"], "UNKNOWN", field)
            self.assertEqual(c["contract"][field]["value"], "UNKNOWN", field)

    def test_mapping_unproven(self):
        c = load_contract()
        self.assertEqual(c["mapping_status"], "HYPOTHESIS")
        self.assertEqual(c["mapping_sources"], [])
        self.assertEqual(c["candidate_name"], "MA_DIV8U / MA_CBASIS")

    def test_hypothesis_model_is_not_verified(self):
        self.assertFalse(hyp.REFERENCE_ABI_VERIFIED)
        self.assertEqual(hyp.ABI_STATUS, "HYPOTHESIS")
        self.assertFalse(hyp.MA_CBASIS_IN_SCOPE)

    def test_hypothesis_matches_independent_oracle_on_edges(self):
        for n, d in hyp.EDGE_PAIRS:
            got = hyp.hypothesis(n, d)
            # independent oracle
            if d == 0:
                want = (0xFF, n & 0xFF, 1, 0, 1, 0)
            else:
                q, r = divmod(n, d)
                want = (q, r, 0, 0, q >> 7, int(q == 0))
            self.assertEqual(got, want, (n, d))
            self.assertEqual(hyp.check_case(n, d, got), [], (n, d))

    def test_check_case_strict_validation(self):
        good = hyp.hypothesis(7, 3)
        # exact match returns no mismatches
        self.assertEqual(hyp.check_case(7, 3, good), [])
        self.assertEqual(hyp.check_case(7, 3, list(good)), [])
        # div-by-zero boundary
        div0 = hyp.hypothesis(5, 0)
        self.assertEqual(hyp.check_case(5, 0, div0), [])
        # per-field single mismatches
        for i in range(6):
            bad = list(good)
            bad[i] = good[i] ^ 1 if i < 2 else (1 - good[i])
            # keep in range for quotient/remainder
            if i in (0, 1):
                bad[i] = (good[i] + 1) & 0xFF
                if bad[i] == good[i]:
                    bad[i] = (good[i] + 2) & 0xFF
            self.assertEqual(len(hyp.check_case(7, 3, tuple(bad))), 1, i)
        # missing / extra / empty
        for obs in ((), (1,), (1, 2), (1, 2, 3), (1, 2, 3, 4),
                    (1, 2, 3, 4, 5), (1, 2, 3, 4, 5, 6, 7)):
            self.assertNotEqual(hyp.check_case(7, 3, obs), [], repr(obs))
        # None / malformed containers
        for obs in (None, {}, 42, "abc"):
            self.assertNotEqual(hyp.check_case(7, 3, obs), [], repr(obs))
        # string/float/bool elements
        for obs in ((True, 1, 0, 0, 0, 0), ("1", 1, 0, 0, 0, 0),
                    (1.0, 1, 0, 0, 0, 0), (1, False, 0, 0, 0, 0)):
            self.assertNotEqual(hyp.check_case(7, 3, obs), [], repr(obs))
        # byte out of range
        for obs in ((256, 1, 0, 0, 0, 0), (-1, 1, 0, 0, 0, 0),
                    (1, 256, 0, 0, 0, 0), (1, -1, 0, 0, 0, 0)):
            self.assertNotEqual(hyp.check_case(7, 3, obs), [], repr(obs))
        # bad flags
        for badflag in (2, -1, None, True, False):
            for idx in (2, 3, 4, 5):
                obs = list(good)
                obs[idx] = badflag
                self.assertNotEqual(hyp.check_case(7, 3, tuple(obs)), [], (idx, badflag))

    def test_fixture_is_hypothesis_only(self):
        fixture = json.loads((ROOT / "tests" / "fixtures" / "ma-div8u-edge-hypothesis.json").read_text())
        self.assertEqual(fixture["status"], "HYPOTHESIS")
        self.assertFalse(fixture["verified"])
        self.assertGreater(len(fixture["cases"]), 0)
        for case in fixture["cases"]:
            self.assertEqual(hyp.hypothesis(case["dividend"], case["divisor"]),
                             (case["quotient"], case["remainder"], case["C"],
                              case["V"], case["N"], case["Z"]))


if __name__ == "__main__":
    unittest.main()
