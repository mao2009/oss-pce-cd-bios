"""Host tests for the Issue #301 pre-step preservation diagnostic (synthetic only, no core).

These tests check the judge and the mutation table on contract-built observations (no cc65,
no Geargrafx, no media), plus the pre-step scope guards: an internal JSR to the project-owned
routine, no slot-$11 connection, synthetic disc only, release_eligible=false, no genuine-ABI claim.
Passing these tests is NOT evidence of BIOS behaviour and NOT a System Card compatibility claim.
"""
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DRIVER = ROOT / "tests" / "integration" / "geargrafx_ad_trans_preserve.py"
BOOT = ROOT / "src" / "adt_dma_preserve_boot.s"

REQUIRED_FORGERIES = {
    "result-code-flip": "result_code",
    "reg-restore-swap": "regs_mpr",
    "ram-tail-write": "ram_tail_zero",
    "reason-code-swap": "halt_ok",
}


def load_driver():
    spec = importlib.util.spec_from_file_location("ad_trans_preserve_driver", DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class PreserveJudgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.driver = load_driver()
        cls.base = cls.driver.contract_observation()

    def test_contract_observation_passes(self):
        self.assertEqual(self.driver.judge(self.base), "PASS_ADT_PRESERVE_SINGLE_CALL")

    def test_required_forgeries_present_and_rejected(self):
        table = dict((name, check) for name, _, check in self.driver.MUTATIONS)
        for name, check in REQUIRED_FORGERIES.items():
            self.assertIn(name, table, f"required forgery {name} missing from MUTATIONS")
            self.assertEqual(table[name], check, f"{name} must map to {check}")
        refused = self.driver.mutation_test(self.base)
        for name, check in REQUIRED_FORGERIES.items():
            self.assertEqual(refused[name], check, f"{name} was not refused by {check}")

    def test_all_forgeries_distinct_and_refused(self):
        table = self.driver.mutation_test(self.base)
        self.assertGreaterEqual(len(table), 4)
        checks = [check for _, _, check in self.driver.MUTATIONS]
        self.assertEqual(len(set(checks)), len(checks), "mutation check ids must be distinct")

    def test_internal_jsr_only_scope(self):
        text = BOOT.read_text(encoding="utf-8")
        self.assertIn("jsr adt_dma_sector", text, "the boot must call the routine with an internal JSR")
        code = "\n".join(line.split(";", 1)[0] for line in text.splitlines())
        self.assertNotIn("$E033", code, "entry address must not appear in pre-step guest code")
        self.assertNotIn("#$11", code, "slot-number immediate must not appear in pre-step guest code")
        self.assertNotIn("jmp", code, "no indirect jump-table hop belongs in the pre-step guest code")

    def test_synthetic_and_unreleased_markers(self):
        driver_text = DRIVER.read_text(encoding="utf-8")
        self.assertIn('"release_eligible": False', driver_text)
        self.assertIn("SYNTHETIC", driver_text)
        self.assertIn("release_eligible=false", BOOT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
