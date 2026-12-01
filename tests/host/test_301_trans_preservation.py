"""Host tests for the Issue #301 pre-step preservation diagnostic (synthetic only, no core).

These tests check the judge and the mutation table on contract-built observations (no cc65,
no Geargrafx, no media), plus the pre-step scope guards: an internal JSR to the project-owned
routine, no slot-$11 connection, synthetic disc only, release_eligible=false, no genuine-ABI claim.
Passing these tests is NOT evidence of BIOS behaviour and NOT a System Card compatibility claim.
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
DRIVER = ROOT / "tests" / "integration" / "geargrafx_ad_trans_preserve.py"
BOOT = ROOT / "src" / "adt_dma_preserve_boot.s"
sys.path.insert(0, str(ROOT / "tools"))
from make_cd_image import build_image  # noqa: E402
from environment import DEPENDENCIES  # noqa: E402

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

    def test_post_p_only_pins_i_and_d(self):
        # POST-P scope note (N/Z after LDA): the judge pins P.I set and P.D clear plus SP/MPR
        # balance, never full P equality. N/Z capture is observed-only; pinning N/Z is FOLLOW_UP.
        import copy as _copy
        for bit, name in ((0x80, "N"), (0x02, "Z")):
            forged = _copy.deepcopy(self.base)
            block = bytearray.fromhex(forged["result_hex"])
            block[self.driver.POST_OFF + 3] ^= bit
            forged["result_hex"] = block.hex()
            self.assertEqual(self.driver.judge(forged), "PASS_ADT_PRESERVE_SINGLE_CALL",
                             f"judge must keep {name} observed-only (I/D/C scope unchanged)")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_valid_tree(parent: Path):
    """Build a host-only artifact tree whose manifest satisfies verify() with no core/cc65 run."""
    driver = load_driver()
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
        "driver_sha256": _sha(DRIVER.read_bytes()),
        "cc65": "host-only", "disc_recipe": driver.DISC_RECIPE,
        "disc_bin_sha256": disc["bin_sha256"], "max_steps": driver.MAX_STEPS,
    }
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return driver, out


def _rewrite(out: Path, mutate):
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    mutate(manifest)
    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class PreserveVerifyTests(unittest.TestCase):
    """Host-only verify() negatives for review finding R1-2 (no core run; each tampers one pin)."""

    def test_verify_accepts_valid_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            self.assertEqual(driver.verify(out), 0)

    def test_verify_rejects_empty_guest_sources(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            _rewrite(out, lambda m: m.update(guest_sources_sha256={}))
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_missing_source(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            def drop(m):
                kept = driver.GUEST_SOURCES[0]
                m["guest_sources_sha256"] = {kept: m["guest_sources_sha256"][kept]}
            _rewrite(out, drop)
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_extra_source(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            def add(m):
                m["guest_sources_sha256"] = dict(m["guest_sources_sha256"])
                m["guest_sources_sha256"]["src/extra_evil.s"] = "0" * 64
            _rewrite(out, add)
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_wrong_type_guest_sources(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            for bad in ([driver.GUEST_SOURCES[0]], "deadbeef", None, 42):
                _rewrite(out, lambda m, b=bad: m.update(guest_sources_sha256=b))
                with self.assertRaises(Exception, msg=f"wrong-type {bad!r} must fail"):
                    driver.verify(out)

    def test_verify_rejects_tampered_source_digest(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            def flip(m):
                m["guest_sources_sha256"] = dict(m["guest_sources_sha256"])
                m["guest_sources_sha256"][driver.GUEST_SOURCES[0]] = "0" * 64
            _rewrite(out, flip)
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_tampered_core_revision(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            _rewrite(out, lambda m: m.update(geargrafx_revision="0" * 40))
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_tampered_core_source_sha(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            _rewrite(out, lambda m: m.update(geargrafx_source_sha256="0" * 64))
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_tampered_disc(self):
        variants = (
            lambda m: m.update(disc="COMMERCIAL"),
            lambda m: m.update(disc_recipe="tampered recipe"),
            lambda m: m.update(disc_bin_sha256="0" * 64),
        )
        for i, mutate in enumerate(variants):
            with tempfile.TemporaryDirectory() as td:
                driver, out = _build_valid_tree(Path(td))
                _rewrite(out, mutate)
                with self.assertRaises(Exception, msg=f"disc tamper variant {i} must fail"):
                    driver.verify(out)

    def test_verify_rejects_tampered_observation_kind(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            _rewrite(out, lambda m: m.update(observation_kind="SOMETHING_ELSE"))
            with self.assertRaises(Exception):
                driver.verify(out)

    def test_verify_rejects_tampered_release_eligible(self):
        with tempfile.TemporaryDirectory() as td:
            driver, out = _build_valid_tree(Path(td))
            for bad in (True, 0, "false", None):
                _rewrite(out, lambda m, b=bad: m.update(release_eligible=b))
                with self.assertRaises(Exception, msg=f"release_eligible={bad!r} must fail"):
                    driver.verify(out)


if __name__ == "__main__":
    unittest.main()
