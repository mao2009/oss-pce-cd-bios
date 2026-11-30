"""Runless auto-boot: the OSS/probe boot path reaches its stage with RUN released.

The harness never presses or releases RUN: the real-core probe used here
(tests/integration/geargrafx_api_probe.cpp) contains no KeyPressed/KeyReleased
calls, so the controller input stays at its power-on released baseline for the
whole run. The guest under test (src/startup_probe.s, the development-only
startup checkpoint) contains no controller reads at all, so its reset path
cannot wait for RUN.

Asserted auto-boot stage (synthetic only): after reset, on both cold and warm
cycles, the guest reaches ``startup_checkpoint`` with X=$B0, SP=$FF, the
expected MPR mapping, I=1/D=0, work-RAM marker ``BOOT!`` at $2200 and the
non-zero CD init state at $2205 -- all within the budgets below.

Budgets (explicit and distinct):
  RUNLESS_STEP_BUDGET  = 128 instructions per cold/warm cycle (probe count arg)
  RUNLESS_FRAME_BUDGET = 600 RunToVBlank calls per probe run (analytic bound:
                         1 loaded check + 128 cold + 32 nonreturning + 128 warm)
  RUNLESS_TIMEOUT_S    = 120 wall-clock seconds per probe subprocess

RED-proof: inserting a genuine RUN-wait (select button nibble via $1000, spin
while the RUN bit reads set = released) at the MPR-ready point must keep the
guest off the checkpoint within the same budgets, so the same stage check
fails. The mutant is built purely in-memory/in-temp-dir inside the RED test
(no src/ change, never committed) and the file is deleted before the test ends.

Genuine System Card RUN behavior (press-to-boot, disc boot, CD-hardware IPL,
commercial media, reference BIOS behavior) is UNKNOWN and stays UNOBSERVED:
see UNOBSERVED_STAGES and build_runless_report(). Those stages are never
claimed here.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from build_rom import build  # noqa: E402
from build_startup import (  # noqa: E402
    EXPECTED_MPR,
    MARKER,
    SYMBOL_OFFSETS,
    build_startup,
    verify_startup,
)
from environment import requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402

# Explicit, distinct budgets (steps: instructions/cycle; frames: VBlanks/run; timeout: seconds/run).
RUNLESS_STEP_BUDGET = 128
RUNLESS_FRAME_BUDGET = 600
RUNLESS_TIMEOUT_S = 120

# The only stage this file ever asserts (synthetic diagnostic checkpoint, not a BIOS boot).
OBSERVED_STAGE = "startup_checkpoint (X=$B0, SP=$FF, MPR pinned, RAM BOOT!, CD state 1)"

# Genuine behaviors that cannot be observed with synthetic inputs: never claimed, always UNOBSERVED.
UNOBSERVED_STAGES = (
    "genuine RUN-press boot requirement",
    "disc-present CD boot",
    "CD-hardware IPL",
    "commercial-media behavior",
    "reference System Card behavior",
)

# Genuine RUN-wait fragment: LDA #$00 / STA $1000 (button nibble) / loop: LDA $1000 /
# AND #$08 / BNE loop. RUN is active-low bit 3, so with RUN released the bit reads
# set and the loop spins; a RUN press (bit clear) would fall through.
RUN_WAIT = bytes.fromhex("a9 00 8d 00 10 ad 00 10 29 08 d0 f9")
RUN_WAIT_LOOP_TARGET = 5  # the BNE lands on the loop's LDA $1000 (byte 5 of the fragment)


def probe_vblank_total(steps):
    """Analytic RunToVBlank count for one api-probe run: 1 loaded check + steps + 32 + steps."""
    return 1 + steps + 32 + steps


def make_run_wait_mutant(payload):
    """Insert the RUN-wait fragment at the MPR-ready point (MPR0=$FF, so $1000 is controller I/O).

    Pure bytes-in/bytes-out on a built image: no src/ change. Length-preserving
    (padding bytes are dropped, vectors kept), so all symbol addresses are unchanged
    and the spin is attributable: with RUN released the guest never leaves the loop.
    """
    if bytes(payload[0x1000:0x1000 + len(payload)] or b"") == b"":
        raise ValueError("empty ROM image")
    anchor = 0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"]
    if bytes(payload[anchor:anchor + 3]) != bytes.fromhex("a2 ff 9a"):
        raise ValueError("MPR-ready anchor is not LDX #$FF; refusing to place the RUN-wait")
    loop_base = len(RUN_WAIT)
    landing = loop_base + (RUN_WAIT[-1] - 256 if RUN_WAIT[-1] & 0x80 else RUN_WAIT[-1])
    if landing != RUN_WAIT_LOOP_TARGET or RUN_WAIT[-2] != 0xD0:
        raise ValueError("RUN-wait fragment does not loop to its own LDA $1000")
    bank = bytearray(payload[0x0000:0x2000])
    if any(bank[0x1FF6:0x2000][i:i + 1] == b"" for i in range(10)):
        raise ValueError("bank vectors missing")
    vectors = bytes(bank[0x1FF6:0x2000])
    mutant = bank[:anchor] + RUN_WAIT + bank[anchor:0x1FF6 - len(RUN_WAIT)] + vectors
    if len(mutant) != 0x2000:
        raise ValueError("mutant bank size drifted")
    out = bytearray(payload)
    out[0x0000:0x2000] = mutant
    return bytes(out)


def check_runless_autoboot(records, symbols):
    """The stage the OSS/probe path must reach automatically (RUN released, never driven)."""
    if [row["phase"] for row in records["OBS"]] != ["loaded", "cold", "nonreturning", "warm"]:
        raise ValueError("missing real-core cold/warm observations")
    if records["OBS"][0]["pc"] != symbols["startup_entry"]:
        raise ValueError("guest did not load the reset vector")
    for row in records["OBS"][1:]:
        if (row["pc"], row["x"], row["sp"]) != (symbols["startup_checkpoint"], 0xB0, 0xFF):
            raise ValueError("guest did not auto-boot to the checkpoint (RUN-wait would park it here)")
        if row["mpr"] != EXPECTED_MPR:
            raise ValueError("auto-boot MPR mapping mismatch")
        if not row["p"] & 4 or row["p"] & 8:
            raise ValueError("auto-boot interrupt/decimal flags differ")
        window = bytes.fromhex(row["work_ram_0200_hex"])
        if window[:len(MARKER)] != MARKER:
            raise ValueError("auto-boot RAM marker mismatch")
        if window[5] != 1:
            raise ValueError("auto-boot CD init state byte differs (must be non-zero, unlike power-on RAM)")
    for cycle in ("cold", "warm"):
        seen = {row["phase"] for row in records["TRACE"] if row["cycle"] == cycle}
        for phase in ("startup_mpr_ready", "startup_stack_ready", "startup_marker_write",
                      "startup_checkpoint"):
            if phase not in seen:
                raise ValueError(f"guest never reached {phase} on {cycle} without RUN")
        if any(row["cycle"] == cycle and row["phase"] == "startup_unexpected_interrupt"
               for row in records["TRACE"]):
            raise ValueError("unexpected interrupt trap executed")


def build_runless_report(stage, observed_ok, budgets, unobserved=UNOBSERVED_STAGES):
    """Evidence report: the observed stage gets PASS/FAIL, everything else stays UNOBSERVED."""
    return {
        "scope": "synthetic runless auto-boot ONLY; no genuine BIOS, disc, or commercial media",
        "observed_stage": stage,
        "status": "PASS" if observed_ok else "FAIL",
        "budgets": dict(budgets),
        "input": "released baseline; harness never presses or releases RUN",
        "unobserved": {name: "UNOBSERVED" for name in unobserved},
    }


def run_probe(probe, rom, cue, labels, steps):
    """Run the api probe with this file's step/timeout budgets and parse its records."""
    completed = subprocess.run(
        [str(probe), str(rom), str(cue), str(steps), str(labels)],
        check=True, capture_output=True, text=True, timeout=RUNLESS_TIMEOUT_S)
    records = {}
    for prefix in ("OBS", "TRACE", "CAP", "BANK"):
        records[prefix] = [json.loads(line[len(prefix) + 1:]) for line in completed.stdout.splitlines()
                           if line.startswith(prefix + " ")]
    if len(records["CAP"]) != 1 or records["CAP"][0].get("instruction_step") is not True:
        raise ValueError("instruction-step debugger capability missing")
    if records["CAP"][0].get("cdrom_hardware") is not True or records["CAP"][0].get("cdrom_media") is not True:
        raise ValueError("System Card/CD path not used for the runless observation")
    return records


class RunlessStaticTests(unittest.TestCase):
    def test_autoboot_source_never_reads_run(self):
        text = (ROOT / "src" / "startup_probe.s").read_text(encoding="ascii")
        self.assertNotIn("$1000", text)
        for token in ("RUN", "KeyPressed", "KeyReleased", "JOY", "$1800"):
            self.assertNotIn(token, text)

    def test_harness_never_drives_run_baseline_is_released(self):
        text = (ROOT / "tests" / "integration" / "geargrafx_api_probe.cpp").read_text(encoding="ascii")
        for token in ("KeyPressed", "KeyReleased", "GG_KEY_RUN", "GG_CONTROLLER"):
            self.assertNotIn(token, text)

    def test_budgets_explicit_distinct_and_sufficient(self):
        self.assertEqual(len({RUNLESS_STEP_BUDGET, RUNLESS_FRAME_BUDGET, RUNLESS_TIMEOUT_S}), 3)
        for budget in (RUNLESS_STEP_BUDGET, RUNLESS_FRAME_BUDGET, RUNLESS_TIMEOUT_S):
            self.assertIs(type(budget), int)
            self.assertGreater(budget, 0)
        # Each debugger step costs exactly one RunToVBlank (one_instruction), plus the
        # probe's 1 loaded check and 32 nonreturning steps: the frame budget must cover that.
        self.assertEqual(probe_vblank_total(RUNLESS_STEP_BUDGET), 2 * RUNLESS_STEP_BUDGET + 33)
        self.assertLessEqual(probe_vblank_total(RUNLESS_STEP_BUDGET), RUNLESS_FRAME_BUDGET)

    def test_genuine_run_requirements_are_not_expectations(self):
        report = build_runless_report(OBSERVED_STAGE, True, {"steps": RUNLESS_STEP_BUDGET})
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(set(report["unobserved"]), set(UNOBSERVED_STAGES))
        for name, verdict in report["unobserved"].items():
            self.assertEqual(verdict, "UNOBSERVED", name)
        self.assertNotIn("genuine", report["observed_stage"].lower())

    def test_run_wait_fragment_loops_on_released_run(self):
        self.assertEqual(len(RUN_WAIT), 12)
        self.assertEqual(RUN_WAIT[:5], bytes.fromhex("a9 00 8d 00 10"))
        self.assertEqual(RUN_WAIT[5:10], bytes.fromhex("ad 00 10 29 08"))
        landing = len(RUN_WAIT) + (RUN_WAIT[-1] - 256)
        self.assertEqual((RUN_WAIT[-2], landing), (0xD0, RUN_WAIT_LOOP_TARGET))

    def test_mutant_builder_is_fail_closed(self):
        with self.assertRaises(ValueError):
            make_run_wait_mutant(b"")
        with self.assertRaises(ValueError):
            make_run_wait_mutant(bytes(262144))


@requires_cc65
class RunlessAutobootRealCoreTests(unittest.TestCase):
    STEP_BUDGET = RUNLESS_STEP_BUDGET

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="pce-runless-autoboot-")
        root = Path(cls.temp.name)
        try:
            cls.base_path = build(root / "base")
            cls.base = cls.base_path.read_bytes()
            cls.output = root / "startup"
            cls.rom_path = build_startup(cls.base_path, cls.output, "debug")
            cls.payload = cls.rom_path.read_bytes()
            verify_startup(cls.payload, cls.base)
            cls.symbols = {name: 0xF000 + offset for name, offset in SYMBOL_OFFSETS.items()}
            cls.labels = cls.output / "trace-labels.txt"
            (root / "disc.bin").write_bytes(bytes(2352 * 32))
            cls.cue = root / "disc.cue"
            cls.cue.write_text('FILE "disc.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe_dir = root / "probe"
            probe_dir.mkdir(parents=True, exist_ok=True)
            cls.probe = api.compile_probe(probe_dir)
        except Exception as error:
            if "BLOCKED" in str(error) or "missing" in str(error).lower():
                raise unittest.SkipTest(f"SKIP real-core runless auto-boot: {error}")
            raise

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_autoboot_reaches_checkpoint_with_run_released(self):
        records = run_probe(self.probe, self.rom_path, self.cue, self.labels, self.STEP_BUDGET)
        check_runless_autoboot(records, self.symbols)
        report = build_runless_report(OBSERVED_STAGE, True, {
            "steps_per_cycle": RUNLESS_STEP_BUDGET,
            "frame_budget": RUNLESS_FRAME_BUDGET,
            "timeout_s": RUNLESS_TIMEOUT_S,
        })
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(all(v == "UNOBSERVED" for v in report["unobserved"].values()))

    def test_run_wait_insertion_flips_red(self):
        mutant = make_run_wait_mutant(self.payload)
        self.assertNotEqual(mutant, self.payload)
        with self.assertRaises(ValueError):
            verify_startup(mutant, self.base)
        mutant_path = Path(self.temp.name) / "run-wait-mutant-not-bios.pce"
        try:
            mutant_path.write_bytes(mutant)
            records = run_probe(self.probe, mutant_path, self.cue, self.labels, self.STEP_BUDGET)
            with self.assertRaises(ValueError):
                check_runless_autoboot(records, self.symbols)
        finally:
            mutant_path.unlink(missing_ok=True)
        self.assertFalse(mutant_path.exists())

    def test_step_budget_too_small_is_not_a_verdict(self):
        records = run_probe(self.probe, self.rom_path, self.cue, self.labels, 4)
        with self.assertRaises(ValueError):
            check_runless_autoboot(records, self.symbols)


if __name__ == "__main__":
    unittest.main()
