"""Host-only guards for the issue 300 synthetic recovery diagnostic."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/integration"))
import geargrafx_ad_trans_recovery as recovery  # noqa: E402


class RecoveryDiagnosticTests(unittest.TestCase):
    def test_transform_requires_exact_source(self):
        source = (ROOT / "src/adt_dma_routine.s").read_text()
        good = recovery.variant(source, False)
        mutant = recovery.variant(source, True)
        self.assertIn("cmp #16\n    beq :+", good)
        self.assertNotEqual(good, mutant)
        with self.assertRaises(ValueError):
            recovery.variant(source.replace("; SCSI bus reset pulse", "; changed"), False)

    def test_mutant_judge_rejects_forged_recovery(self):
        base = recovery.base
        obs = base.contract_observation()
        block = bytearray.fromhex(obs["result_hex"])
        block[8:16] = bytes((11, 7, 0, 0, 0, 1, 0, 0))
        block[16:24] = bytes((1, 0, 0, 0, 0, 1, 0, 1))
        obs["result_hex"] = block.hex()
        ram = bytearray.fromhex(obs["ram_hex"])
        ram[base.DEST_C:base.DEST_C + base.SECTOR] = bytes(base.SECTOR)
        obs["ram_hex"] = ram.hex()
        recovery.judge_mutant(obs)
        for offset in (8, 14, 16, 22):
            forged = copy.deepcopy(obs)
            data = bytearray.fromhex(forged["result_hex"])
            data[offset] ^= 1
            forged["result_hex"] = data.hex()
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                recovery.judge_mutant(forged)


if __name__ == "__main__":
    unittest.main()
