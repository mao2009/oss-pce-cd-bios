"""Wave3 W10 host-only Tier0 harness-negative tests (synthetic only).

Judges must reject forged PASS (mutated result_code/regs/RAM), timeout/empty-log
inputs are BLOCKED/NOT_RUN (never PASS), and hash-pin mismatches fail.

Covers:
  - tools/cd_read_error_verdict.py (Issue #189)
  - tools/cd_status.py (Issue #5 status classifier)
  - tools/toc_diagnostic.py (Issue #5 TOC diagnostic)
  - tests/integration/geargrafx_ad_trans_preserve.py judge + verify (Issue #301)

Host-only: no ROM, no emulator, no build, no media. Synthetic values only.
Passing here is NOT BIOS evidence and NOT a System Card compatibility claim.
"""
import copy
import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "host"))

import cd_read_error_verdict as erv  # noqa: E402
import cd_status as cds  # noqa: E402
from build_cdread import HALT_CONFIRM_STEPS  # noqa: E402
from make_cd_image import RAW_BYTES, audio_frame, build_image, raw_sector  # noqa: E402
from environment import DEPENDENCIES  # noqa: E402
import toc_diagnostic as toc  # noqa: E402

PRESERVE_DRIVER = ROOT / "tests" / "integration" / "geargrafx_ad_trans_preserve.py"


def load_preserve_driver():
    spec = importlib.util.spec_from_file_location("ad_trans_preserve_driver_w10", PRESERVE_DRIVER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------------------
# cd_read_error_verdict helpers
# ---------------------------------------------------------------------------

VALID = {"monitor_ok": True, "reached": True, "gate": "ALLOWED", "a": 0x00, "x": 0x01,
         "y": 0x02, "p": 0x24,
         "mpr": [0xF8, 0xFF, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05], "stack": 0xFD,
         "ram_outside_dest": 0}
C1 = erv.CASES["C1_OUT_OF_RANGE_LBA"]
C2 = erv.CASES["C2_COUNT_0"]
C3 = erv.CASES["C3_NO_MEDIA"]


def synthetic(case, **known):
    return {**case, "expected": {**case["expected"], **known}}


def without(mapping, key):
    return {k: v for k, v in mapping.items() if k != key}


class CdReadErrorForgedPassTests(unittest.TestCase):
    """Forged PASS must never verify: mutated regs/RAM yield FAIL/BLOCKED, never PASS."""

    def test_shipped_unknown_cases_never_pass_with_valid_obs(self):
        for name, case in erv.CASES.items():
            with self.subTest(case=name):
                self.assertNotEqual(erv.judge(case, VALID)[0], erv.PASS)

    def test_forged_result_code_a_mismatch_is_fail_not_pass(self):
        overall, items = erv.judge(synthetic(C1, a=0x01), VALID)
        self.assertEqual((overall, items["a"]), (erv.FAIL, erv.FAIL))

    def test_forged_regs_mpr_mismatch_is_fail_not_pass(self):
        forged = {**VALID, "mpr": [0x00] * 8}
        case = synthetic(C1, mpr=[0xF8, 0xFF, 0x00, 0x01, 0x02, 0x03, 0x04, 0x05])
        overall, items = erv.judge(case, forged)
        self.assertEqual(items["mpr"], erv.FAIL)
        self.assertEqual(overall, erv.FAIL)

    def test_forged_ram_outside_dest_mismatch_is_fail_not_pass(self):
        case = synthetic(C2, ram_outside_dest=0)
        self.assertEqual(erv.judge(case, {**VALID, "ram_outside_dest": 3})[0], erv.FAIL)

    def test_forged_stack_mismatch_is_fail_not_pass(self):
        case = synthetic(C2, stack=0xFD)
        self.assertEqual(erv.judge(case, {**VALID, "stack": 0x00})[0], erv.FAIL)

    def test_forged_p_mismatch_is_fail_not_pass(self):
        case = synthetic(C1, p=0x24)
        overall, items = erv.judge(case, {**VALID, "p": 0x25})
        self.assertEqual((overall, items["p"]), (erv.FAIL, erv.FAIL))

    def test_bool_is_not_int_forged_pass_rejected(self):
        # True == 1 in Python: a bool observation must not match an int expectation.
        self.assertEqual(erv.judge(synthetic(C2, a=1), {**VALID, "a": True})[0], erv.BLOCKED)
        self.assertEqual(erv.judge(synthetic(C2, a=True), VALID)[0], erv.BLOCKED)

    def test_forged_pass_hidden_by_monitor_failure_is_blocked(self):
        case = synthetic(C1, a=0x01)  # would be FAIL on its own
        self.assertEqual(erv.judge(case, {**VALID, "monitor_ok": False})[0], erv.BLOCKED)
        self.assertEqual(erv.judge(case, None)[0], erv.BLOCKED)


class CdReadErrorTimeoutEmptyBlockedTests(unittest.TestCase):
    """Timeout/empty-log inputs are BLOCKED, never PASS."""

    def test_timeout_monitor_false_is_blocked_not_pass(self):
        self.assertEqual(erv.judge(synthetic(C1), {**VALID, "monitor_ok": False})[0], erv.BLOCKED)

    def test_unreached_timeout_is_blocked_not_pass(self):
        self.assertEqual(erv.judge(synthetic(C1), {**VALID, "reached": False})[0], erv.BLOCKED)

    def test_gate_not_allowed_is_blocked_not_pass(self):
        self.assertEqual(erv.judge(synthetic(C2), {**VALID, "gate": "NONE"})[0], erv.BLOCKED)

    def test_empty_log_none_or_empty_obs_is_blocked_not_pass(self):
        for bad in (None, {}, [], "x"):
            with self.subTest(obs=repr(bad)):
                self.assertEqual(erv.judge(C1, bad)[0], erv.BLOCKED)
                self.assertNotEqual(erv.judge(C1, bad)[0], erv.PASS)

    def test_missing_known_expectation_observation_is_blocked(self):
        obs = without(VALID, "x")
        self.assertEqual(erv.judge(synthetic(C1, x=0x01), obs)[1]["x"], erv.BLOCKED)

    def test_non_executable_c3_is_blocked_not_pass_even_with_valid_obs(self):
        self.assertEqual(erv.judge(C3, VALID)[0], erv.BLOCKED)
        self.assertNotEqual(erv.judge(C3, VALID)[0], erv.PASS)


# ---------------------------------------------------------------------------
# cd_status helpers
# ---------------------------------------------------------------------------

def cs_run(cycle="cold", code=0, stage=9, transferred=2048, reason="cd_halt_ok",
           scsi=0, msg=0, **extra):
    block = bytes((code, stage)) + transferred.to_bytes(2, "little") + bytes((scsi, msg, 0, 0))
    row = {"cycle": cycle, "reason": reason, "result_hex": (block + bytes(26)).hex(),
           "halt_confirmed": True, "halt_confirmation_steps": HALT_CONFIRM_STEPS,
           "halt_confirmation_required": HALT_CONFIRM_STEPS, "halted_after_step": 0,
           "step": HALT_CONFIRM_STEPS}
    row.update(extra)
    return row


def cs_records(*runs, media=True):
    return {"CAP": [{"cdrom_media": media, "instruction_step": True, "cdrom_hardware": True}],
            "RUN": list(runs), "PHASE": [], "HIT": [], "BLOCK": []}


class CdStatusNegativeTests(unittest.TestCase):
    """Forged PASS rejected; timeout/empty-log never PASS."""

    def test_forged_success_halt_with_wrong_stage_is_fail(self):
        v = cds.classify_run(cs_run(stage=8), 1)
        self.assertEqual((v.outcome, v.category), (cds.FAIL, "PROTOCOL_MISMATCH"))

    def test_forged_success_with_transferred_mismatch_is_fail(self):
        v = cds.classify_run(cs_run(transferred=1024), 1)
        self.assertEqual((v.outcome, v.category), (cds.FAIL, "PROTOCOL_MISMATCH"))

    def test_timeout_budget_exhaustion_is_fail_never_pass(self):
        v = cds.classify_run(cs_run(reason="budget", halt_confirmed=False), 1)
        self.assertEqual(v.outcome, cds.FAIL)
        self.assertNotEqual(v.outcome, cds.PASS)

    def test_empty_log_no_run_is_not_run_never_pass(self):
        outcome, verdicts = cds.classify_records(cs_records(), 1)
        self.assertEqual(outcome, cds.NOT_RUN)
        self.assertNotEqual(outcome, cds.PASS)
        self.assertEqual(cds.classify_records({}, 1)[0], cds.NOT_RUN)

    def test_truncated_result_block_is_blocked_not_pass(self):
        v = cds.classify_run(cs_run(result_hex="00" * 4), 1)
        self.assertEqual(v.outcome, cds.BLOCKED)
        self.assertNotEqual(v.outcome, cds.PASS)
        row = cs_run()
        del row["result_hex"]
        self.assertEqual(cds.classify_run(row, 1).outcome, cds.BLOCKED)

    def test_no_media_is_blocked_not_pass(self):
        v = cds.classify_run(cs_run(), 1, media=False)
        self.assertEqual((v.outcome, v.category), (cds.BLOCKED, "NO_MEDIA"))
        outcome, _ = cds.classify_records(cs_records(cs_run("cold"), cs_run("warm"), media=False), 1)
        self.assertEqual(outcome, cds.BLOCKED)

    def test_wrong_expected_code_is_fail_not_pass(self):
        self.assertEqual(cds.classify_run(cs_run(code=2, reason="cd_halt_fail"), 1, expect=4).outcome, cds.FAIL)
        self.assertEqual(cds.classify_run(cs_run(code=0), 1, expect=2).outcome, cds.FAIL)

    def test_unknown_code_is_fail_hypothesis_not_pass(self):
        v = cds.classify_run(cs_run(code=0x42, reason="cd_halt_fail"), 1)
        self.assertEqual((v.outcome, v.category, v.evidence),
                         (cds.FAIL, "UNKNOWN_CODE", cds.HYPOTHESIS))
        self.assertNotEqual(v.outcome, cds.PASS)


# ---------------------------------------------------------------------------
# toc_diagnostic helpers
# ---------------------------------------------------------------------------

DATA_CUE = 'FILE "t.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n'


def write_case(directory: Path, cue_text: str, sectors: int, lbas=None) -> Path:
    lbas = list(range(sectors)) if lbas is None else lbas
    (directory / "t.bin").write_bytes(b"".join(raw_sector(lba) for lba in lbas))
    cue = directory / "t.cue"
    cue.write_text(cue_text, encoding="ascii")
    return cue


class TocNegativeTests(unittest.TestCase):
    """Forged BIN/CUE must raise TocError (FAIL closed), never diagnose PASS."""

    def assertRejected(self, cue_text, sectors=16, pattern=None, lbas=None):
        with tempfile.TemporaryDirectory() as tmp:
            cue = write_case(Path(tmp), cue_text, sectors, lbas=lbas)
            with self.assertRaises(toc.TocError) as ctx:
                toc.diagnose(cue)
        if pattern:
            self.assertIn(pattern, str(ctx.exception))

    def test_forged_msf_header_mismatch_rejected(self):
        lbas = [0, 1, 2, 5, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15]
        self.assertRejected(DATA_CUE, sectors=16, lbas=lbas, pattern="header MSF disagrees")

    def test_forged_mode_byte_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            frames = []
            for lba in range(8):
                frame = bytearray(raw_sector(lba))
                frame[15] = 0x02  # MODE2 header under MODE1 declaration
                frames.append(bytes(frame))
            (d / "t.bin").write_bytes(b"".join(frames))
            (d / "t.cue").write_text(DATA_CUE, encoding="ascii")
            with self.assertRaises(toc.TocError):
                toc.diagnose(d / "t.cue")

    def test_forged_missing_sync_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            frames = [bytearray(raw_sector(lba)) for lba in range(16)]
            frames[7][0:12] = bytes(12)
            (d / "t.bin").write_bytes(b"".join(bytes(f) for f in frames))
            (d / "t.cue").write_text(DATA_CUE, encoding="ascii")
            with self.assertRaises(toc.TocError):
                toc.diagnose(d / "t.cue")

    def test_empty_cue_no_tracks_rejected(self):
        self.assertRejected('FILE "t.bin" BINARY\n', pattern="no tracks")

    def test_missing_bin_rejected_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            cue = Path(tmp) / "t.cue"
            cue.write_text(DATA_CUE, encoding="ascii")
            with self.assertRaises(toc.TocError):
                toc.diagnose(cue)

    def test_bin_size_not_sector_multiple_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cue = Path(tmp) / "t.cue"
            cue.write_text(DATA_CUE, encoding="ascii")
            (Path(tmp) / "t.bin").write_bytes(b"\x00" * (RAW_BYTES + 1))
            with self.assertRaises(toc.TocError):
                toc.diagnose(cue)

    def test_cli_reports_fail_not_pass_on_empty_log(self):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            cue = write_case(Path(tmp), 'FILE "t.bin" BINARY\n', 16)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(toc.main([str(cue), "--json"]), 1)
            report = json.loads(out.getvalue())
            self.assertEqual(report["status"], "FAIL")
            self.assertNotEqual(report["status"], "PASS")


# ---------------------------------------------------------------------------
# ad_trans preserve judge + verify negatives (import driver, no core/cc65)
# ---------------------------------------------------------------------------

class AdTransPreserveNegativeTests(unittest.TestCase):
    """Forged PASS rejected; timeout/empty-log refused; hash-pin mismatch fails verify."""

    @classmethod
    def setUpClass(cls):
        cls.driver = load_preserve_driver()
        cls.base = cls.driver.contract_observation()

    def test_contract_observation_passes_sanity(self):
        self.assertEqual(self.driver.judge(self.base), "PASS_ADT_PRESERVE_SINGLE_CALL")

    def test_forged_result_code_rejected(self):
        forged = copy.deepcopy(self.base)
        block = bytearray.fromhex(forged["result_hex"])
        block[self.driver.RES_OFF + 0] = 6
        forged["result_hex"] = block.hex()
        with self.assertRaises(self.driver.CheckError) as ctx:
            self.driver.judge(forged)
        self.assertEqual(ctx.exception.check, "result_code")

    def test_forged_regs_mpr_swap_rejected(self):
        forged = copy.deepcopy(self.base)
        block = bytearray.fromhex(forged["result_hex"])
        a, b = self.driver.POST_OFF + 6 + 1, self.driver.POST_OFF + 6 + 2
        block[a], block[b] = block[b], block[a]
        forged["result_hex"] = block.hex()
        with self.assertRaises(self.driver.CheckError) as ctx:
            self.driver.judge(forged)
        self.assertEqual(ctx.exception.check, "regs_mpr")

    def test_forged_ram_sector_flip_rejected(self):
        forged = copy.deepcopy(self.base)
        ram = bytearray.fromhex(forged["ram_hex"])
        ram[self.driver.DEST + 5] ^= 0x01
        forged["ram_hex"] = ram.hex()
        with self.assertRaises(self.driver.CheckError) as ctx:
            self.driver.judge(forged)
        self.assertEqual(ctx.exception.check, "ram_sector")

    def test_forged_ram_tail_write_rejected(self):
        forged = copy.deepcopy(self.base)
        ram = bytearray.fromhex(forged["ram_hex"])
        ram[self.driver.DEST + self.driver.SECTOR] = 0x5A
        forged["ram_hex"] = ram.hex()
        with self.assertRaises(self.driver.CheckError) as ctx:
            self.driver.judge(forged)
        self.assertEqual(ctx.exception.check, "ram_tail_zero")

    def test_forged_reason_swap_is_timeout_refused_not_pass(self):
        forged = copy.deepcopy(self.base)
        forged["reason"] = "cd_halt_fail"
        forged["halt_confirmed"] = False
        with self.assertRaises(self.driver.CheckError) as ctx:
            self.driver.judge(forged)
        self.assertEqual(ctx.exception.check, "halt_ok")

    def test_timeout_steps_out_of_bound_rejected(self):
        for bad_steps in (0, -1, self.driver.MAX_STEPS + 1, "1000", None):
            with self.subTest(steps=repr(bad_steps)):
                forged = copy.deepcopy(self.base)
                forged["steps"] = bad_steps
                with self.assertRaises(self.driver.CheckError) as ctx:
                    self.driver.judge(forged)
                self.assertEqual(ctx.exception.check, "steps_bound")

    def test_empty_log_malformed_obs_rejected_never_pass(self):
        for bad in (None, {}, [], "obs", {"reason": "cd_halt_ok"}):
            with self.subTest(obs=repr(bad)[:40]):
                with self.assertRaises(self.driver.CheckError):
                    self.driver.judge(bad)

    # -- hash-pin mismatches fail verify() (host-only manifest, no core) --

    def _build_valid_tree(self, parent: Path):
        driver = self.driver
        out = parent / "out"
        (out / "raw").mkdir(parents=True)
        (out / "rom").mkdir(parents=True)
        (out / "probe").mkdir(parents=True)
        obs = driver.contract_observation()
        raw = (json.dumps(obs) + "\n").encode("utf-8")
        rom = b"HOST-ONLY-FAKE-ROM" + bytes(64)
        probe = b"HOST-ONLY-FAKE-PROBE" + bytes(64)
        (out / "raw" / "preserve.stdout").write_bytes(raw)
        (out / "rom" / "preserve.pce").write_bytes(rom)
        (out / "probe" / driver.PROBE_TARGET).write_bytes(probe)
        disc = build_image(out / "disc", sectors=16)

        def _sha(data: bytes) -> str:
            return hashlib.sha256(data).hexdigest()

        manifest = {
            "schema": driver.SCHEMA, "judge": driver.JUDGE_NAME, "release_eligible": False,
            "observation_kind": driver.EXPECTED_OBSERVATION_KIND, "disc": driver.EXPECTED_DISC,
            "slot_connection": driver.EXPECTED_SLOT_CONNECTION,
            "verdict": driver.judge(obs), "reason": obs["reason"], "steps": obs["steps"],
            "raw_file": "raw/preserve.stdout", "raw_sha256": _sha(raw),
            "rom_file": "rom/preserve.pce", "rom_sha256": _sha(rom),
            "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
            "geargrafx_source_sha256": DEPENDENCIES["geargrafx"]["sha256"],
            "probe_binary_sha256": _sha(probe),
            "probe_source_sha256": _sha((ROOT / "tests" / "integration" / driver.PROBE_SOURCE).read_bytes()),
            "guest_sources_sha256": {src: _sha((ROOT / src).read_bytes()) for src in driver.GUEST_SOURCES},
            "linker_cfg_sha256": _sha((ROOT / driver.LINKER_CFG).read_bytes()),
            "driver_sha256": _sha(PRESERVE_DRIVER.read_bytes()),
            "cc65": "host-only", "disc_recipe": driver.DISC_RECIPE,
            "disc_bin_sha256": disc["bin_sha256"], "max_steps": driver.MAX_STEPS,
        }
        (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return out

    def _rewrite(self, out: Path, mutate):
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        mutate(manifest)
        (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def test_hash_pin_guest_source_digest_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            out = self._build_valid_tree(Path(td))
            self.assertEqual(self.driver.verify(out), 0)  # sanity: valid pins pass
            first = self.driver.GUEST_SOURCES[0]

            def flip(m):
                m["guest_sources_sha256"] = dict(m["guest_sources_sha256"])
                m["guest_sources_sha256"][first] = "0" * 64
            self._rewrite(out, flip)
            with self.assertRaises(Exception):
                self.driver.verify(out)

    def test_hash_pin_geargrafx_revision_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            out = self._build_valid_tree(Path(td))
            self._rewrite(out, lambda m: m.update(geargrafx_revision="0" * 40))
            with self.assertRaises(Exception):
                self.driver.verify(out)

    def test_hash_pin_disc_bin_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as td:
            out = self._build_valid_tree(Path(td))
            self._rewrite(out, lambda m: m.update(disc_bin_sha256="0" * 64))
            with self.assertRaises(Exception):
                self.driver.verify(out)


if __name__ == "__main__":
    unittest.main()
