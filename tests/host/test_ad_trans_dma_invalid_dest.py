"""Issue #299: invalid-ADPCM-destination negative in the #406 probe path (host-only, synthetic).

Exercises the judge/mutation helpers of tests/integration/geargrafx_ad_trans_dma.py with
synthetic observations: no core, no ROM, no disc. The invalid-dest guest refusal (code 13 at
stage 6, ADPCM RAM byte-identical to pre-run zeros) is pinned here; the real-core proof is the
driver run on the pinned Geargrafx core. Passing these tests is NOT evidence of any BIOS or
System Card ABI; release_eligible stays false in the driver manifest.
"""
import copy
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests" / "integration"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import geargrafx_ad_trans_dma as drv  # noqa: E402
from make_cd_image import sector_payload  # noqa: E402


def _result(*, res, stage, scsi=(0, 0), flag, dma_shadow=0):
    block = bytearray(32)
    block[0] = res
    block[1] = stage
    block[4], block[5] = scsi
    block[7] = flag
    block[8] = dma_shadow
    return block.hex()


def _obs(*, reason, halt, result_hex, ram, pre, post, write_address, dma):
    return {
        "reason": reason, "halt_confirmed": halt, "steps": 1234, "pc": 0xF000,
        "ram_pre_nonzero": pre, "ram_post_nonzero": post,
        "adpcm": {"control": 3, "dma": dma, "status": 0, "playing": 0,
                  "address": 0, "write_address": write_address,
                  "read_address": 0, "length": 0},
        "result_hex": result_hex, "ram_hex": ram.hex(),
    }


def synthetic_base():
    """One synthetic observation per driver case, each satisfying its judge branch."""
    sector = sector_payload(drv.LBA)
    pos_ram = bytearray(drv.RAM_SIZE)
    pos_ram[drv.DEST:drv.DEST + drv.SECTOR] = sector
    zeros = bytearray(drv.RAM_SIZE)
    return {
        "pos-dma-sector": _obs(
            reason="cd_halt_ok", halt=True,
            result_hex=_result(res=0, stage=drv.RES_STAGE_DONE, flag=1),
            ram=pos_ram, pre=0, post=sum(1 for b in pos_ram if b),
            write_address=drv.DEST + drv.SECTOR, dma=0),
        "neg-dma-not-armed": _obs(
            reason="cd_halt_fail", halt=True,
            result_hex=_result(res=drv.ERR_DMA_NOT_DRAINED, stage=drv.STAGE_DATA_WAIT, flag=0),
            ram=zeros, pre=0, post=0,
            write_address=drv.DEST, dma=0),
        "neg-invalid-dest": _obs(
            reason="cd_halt_fail", halt=True,
            result_hex=_result(res=drv.ERR_INVALID_DEST, stage=drv.STAGE_PROGRAM, flag=1),
            ram=zeros, pre=0, post=0,
            write_address=0, dma=0),
    }


class InvalidDestJudgeTest(unittest.TestCase):
    def test_case_table_has_the_new_negative(self):
        self.assertIn(("neg-invalid-dest", "neg-invalid-dest.pce"), drv.CASES)
        self.assertEqual(drv.DEST_INVALID + drv.SECTOR > drv.RAM_SIZE, True)

    def test_positive_judge_unmodified(self):
        base = synthetic_base()
        self.assertEqual(drv.judge("pos-dma-sector", copy.deepcopy(base["pos-dma-sector"])),
                         "PASS_ADPCM_DMA_SECTOR_TO_RAM")
        self.assertEqual(drv.judge("neg-dma-not-armed", copy.deepcopy(base["neg-dma-not-armed"])),
                         "NEG_DMA_NOT_ARMED_NO_TRANSFER")

    def test_invalid_dest_requires_error_verdict(self):
        base = synthetic_base()
        self.assertEqual(drv.judge("neg-invalid-dest", copy.deepcopy(base["neg-invalid-dest"])),
                         "NEG_INVALID_DEST_NO_TRANSFER")

    def test_invalid_dest_forged_ok_is_refused_not_passed(self):
        obs = synthetic_base()["neg-invalid-dest"]
        forged = copy.deepcopy(obs)
        block = bytearray.fromhex(forged["result_hex"])
        block[0] = 0  # forge RES to OK: must not become a pass
        forged["result_hex"] = block.hex()
        with self.assertRaises(drv.CheckError) as ctx:
            drv.judge("neg-invalid-dest", forged)
        self.assertEqual(ctx.exception.check, "neg-invalid-dest.result_res")

    def test_invalid_dest_ram_must_be_byte_identical_to_zeros(self):
        obs = synthetic_base()["neg-invalid-dest"]
        for offset in (0x0000, drv.DEST_INVALID, drv.DEST_INVALID + 7, drv.RAM_SIZE - 1):
            with self.subTest(offset=hex(offset)):
                forged = copy.deepcopy(obs)
                ram = bytearray.fromhex(forged["ram_hex"])
                ram[offset] ^= 0x01
                forged["ram_hex"] = ram.hex()
                forged["ram_post_nonzero"] = 1
                with self.assertRaises(drv.CheckError) as ctx:
                    drv.judge("neg-invalid-dest", forged)
                self.assertEqual(ctx.exception.check, "neg-invalid-dest.ram_zero")

    def test_invalid_dest_write_latch_must_not_move(self):
        forged = copy.deepcopy(synthetic_base()["neg-invalid-dest"])
        forged["adpcm"]["write_address"] = drv.DEST_INVALID
        with self.assertRaises(drv.CheckError) as ctx:
            drv.judge("neg-invalid-dest", forged)
        self.assertEqual(ctx.exception.check, "neg-invalid-dest.adpcm_write_address")

    def test_invalid_dest_stage_forgery_refused(self):
        forged = copy.deepcopy(synthetic_base()["neg-invalid-dest"])
        block = bytearray.fromhex(forged["result_hex"])
        block[1] = drv.RES_STAGE_DONE
        forged["result_hex"] = block.hex()
        with self.assertRaises(drv.CheckError) as ctx:
            drv.judge("neg-invalid-dest", forged)
        self.assertEqual(ctx.exception.check, "neg-invalid-dest.result_stage")

    def test_full_mutation_suite_refused_by_declared_checks(self):
        table = drv.mutation_test(synthetic_base())
        self.assertEqual(len(table), 15)
        new_checks = {name: check for name, check in table.items() if name.startswith("neg-invalid-dest-")}
        self.assertEqual(new_checks, {
            "neg-invalid-dest-result-hex-res-forged-ok": "neg-invalid-dest.result_res",
            "neg-invalid-dest-result-hex-stage-forged": "neg-invalid-dest.result_stage",
            "neg-invalid-dest-ram-wrap-faked": "neg-invalid-dest.ram_zero",
        })

    def test_dest_patch_helper_touches_only_two_bytes(self):
        symbols = {"cd_dest_lo": drv.BANK_BASE + 100, "cd_dest_hi": drv.BANK_BASE + 101}
        rom = b"\xA5" * drv.IMAGE_BYTES
        patched = drv.with_dest(rom, symbols, drv.DEST_INVALID)
        self.assertEqual(drv.read_dest(patched, symbols), drv.DEST_INVALID)
        diffs = [i for i, (a, b) in enumerate(zip(rom, patched)) if a != b]
        self.assertEqual(diffs, [100, 101])
        self.assertEqual(drv.read_dest(drv.with_dest(rom, symbols, drv.DEST), symbols), drv.DEST)

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValueError):
            drv.judge("no-such-case", synthetic_base()["pos-dma-sector"])


if __name__ == "__main__":
    unittest.main()
