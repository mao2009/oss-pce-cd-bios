"""Focused integration checks for the G5 harness (Agent C, parent #635).

Public and reproducible without private media:
- variant listing + evidence skeleton need no core/cc65/media;
- the synthetic A/B/C measurement runs only when the pinned cc65 tools,
  g++, the Geargrafx core sources, and the DEV ROM build inputs are all
  present; otherwise it SKIPs with the actual reason (never PASS).
- commercial media is never required: absence is reported as NOT_RUN.

Measurement/diagnosis is the deliverable; boot failure classification is
success. This test never claims compatibility and never touches private
./rom/ inputs.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))
import g5_progress_model as M  # noqa: E402


def _entry_target(bank0: bytes) -> int:
    """Address the $E099 (slot $33) table entry jumps to."""
    off = 3 * 0x33
    assert bank0[off] == 0x4C, "$E099 table entry is not a JMP"
    return bank0[off + 1] | (bank0[off + 2] << 8)


class G5HarnessStaticTests(unittest.TestCase):
    def test_list_variants(self):
        specs = {k: M.variant_spec(k) for k in ("A", "B", "C", "D")}
        self.assertEqual(specs["A"]["return_kind"], "NONE")
        self.assertEqual(specs["B"]["return_kind"], "FAKE_RTS")
        self.assertEqual(specs["C"]["return_kind"], "FAKE_RTS")
        self.assertEqual(specs["D"]["return_kind"], "REAL_SERVICE")

    def test_harness_module_imports(self):
        import g5_harness as H  # noqa: E402
        self.assertEqual(H.entry_of(0x02), 0xE006)
        self.assertEqual(H.entry_of(0x33), 0xE099)
        self.assertEqual(list(H.list_variants()), ["A", "B", "C", "D"])

    def test_evidence_skeleton_pins(self):
        e = M.evidence_skeleton(head="0" * 40, mode="debug")
        self.assertEqual(e["pinned_geargrafx"], M.PINNED_GEARGRAFX)
        self.assertEqual(e["pinned_cc65"], M.PINNED_CC65)
        self.assertIs(e["release_eligible"], False)


class G5SyntheticMeasurementTests(unittest.TestCase):
    """Pinned real-core A/B/C differential; SKIP with reason when unavailable."""

    def _skip_reason(self):
        import shutil
        try:
            import environment as env2  # noqa: E402 (tools/ is on sys.path)
            reason = env2.cc65_skip_reason()
        except Exception:
            reason = "environment unavailable"
        if reason is not None:
            return reason
        if not shutil.which("g++"):
            return "g++ unavailable"
        # Pinned core sources (debugger build inputs).
        try:
            from tools.environment import dependency_dir  # noqa: E402
            core = dependency_dir("geargrafx").with_name(
                dependency_dir("geargrafx").name + "-debugger")
            if not (core / "platforms" / "libretro").is_dir():
                return "pinned Geargrafx sources absent (run make setup)"
        except Exception as e:
            return f"core path unresolved ({type(e).__name__})"
        for mode in ("debug",):
            rom = ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
            if not rom.is_file():
                return f"DEV ROM absent ({rom.relative_to(ROOT)}; run make dev-rom)"
        return None

    def test_synthetic_abc_differential(self):
        reason = self._skip_reason()
        if reason:
            self.skipTest(f"SKIP real-core G5 synthetic (not attempted): {reason}")
        import subprocess
        completed = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "g5_harness.py"),
             "--mode", "debug", "--variants", "A", "B", "C"],
            capture_output=True, text=True, timeout=1500)
        self.assertEqual(
            completed.returncode, 0,
            f"g5 harness synthetic failed:\n{completed.stdout}\n{completed.stderr}")
        out = ROOT / "build" / "debug" / "g5-harness" / "g5-evidence.json"
        self.assertTrue(out.is_file())
        evidence = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(evidence["schema"], M.SCHEMA)
        self.assertEqual(evidence["pinned_geargrafx"], M.PINNED_GEARGRAFX)
        abc = evidence.get("comparison_abc", {})
        # Measured on the pinned core: A, B and C all reach 3 APIs
        # ($02->$33->$03). Since PR #1340 linked the real DEV $02 override,
        # the base loader (A) no longer halts at the $02 stub: $02 returns
        # (error path for this payload), $33 likewise, and $03 is an
        # implemented DEV slot returning error 9. B/C additionally fake
        # $02/$33 to RTS, which no longer changes count or sequence; both
        # halt cleanly after the three TABLE calls.
        self.assertEqual((abc.get("A") or {}).get("apis"), 3)
        self.assertEqual((abc.get("B") or {}).get("apis"), 3)
        self.assertEqual((abc.get("C") or {}).get("apis"), 3)
        # Both CD_RESET ($01) and CD_READ ($03) are implemented in this ROM.
        # Pin the exact observed slot order, not only the count: the SEQ23
        # chain must still be $02 -> $33 -> $03 and must never divert into
        # the newly implemented $01 (a count alone would not show that).
        synth = evidence["variants_synthetic"]
        self.assertEqual([slot for slot, _ in synth["A"]["sequence_cold"]], [2, 51, 3])
        for key in ("B", "C"):
            self.assertEqual([slot for slot, _ in synth[key]["sequence_cold"]], [2, 51, 3])
        # The count split no longer detects an ineffective C patch, so pin it
        # at the byte level: the $E099 entry must reach the real $33 body in B
        # and the fake RTS in C. A stub or a patch applied to a bystander
        # address fails here.
        harness_dir = out.parent
        roms = {
            key: (harness_dir / evidence["variants_synthetic"][key]["rom_name"]).read_bytes()
            for key in ("B", "C")
        }
        target = _entry_target(roms["B"])
        self.assertEqual(_entry_target(roms["C"]), target)
        self.assertEqual(roms["B"][target - 0xE000], 0x08)  # PHP: real $33 body
        self.assertEqual(roms["C"][target - 0xE000], 0x60)  # RTS: fake patch


if __name__ == "__main__":
    unittest.main()
