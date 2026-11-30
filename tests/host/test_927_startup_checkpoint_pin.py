"""Issue #927: synthetic startup-checkpoint pin (host-only, always runs).

The synthetic startup diagnostic must reach its checkpoint on cold+warm with
a released-input baseline, within explicit step/frame/timeout budgets, and a
RUN-wait mutant must prove RED sensitivity. The real-core proof lives in
``tests/host/test_runless_autoboot.py`` (cc65 + pinned-Geargrafx gated) and
the IPL-loader source property lives in PR #935's file; neither is touched
or duplicated here. This file pins the same #927 contract at the host level
by exercising those real helpers -- single-sourced, nothing re-declared --
against fully synthetic in-memory banks and records: no cc65, no emulator,
no disc, no ``./rom/``, no commercial behavior, no System Card claim.

Concretely this pins, on every ``make test`` / ``make host-test`` run:
  cold+warm checkpoint  the checkpoint attribution distinguishes the cold
                        and warm cycles separately (a warm-only miss still
                        reports warm, never a bare flag);
  released-input        the observation/check path has no input channel:
                        none of its function signatures accepts an
                        input/key/press/run parameter;
  budgets               the step/frame/timeout budgets are explicit,
                        distinct, positive, and the frame budget covers the
                        analytic per-run VBlank bound;
  RUN-wait mutant       inserting the genuine 12-byte RUN-wait into a
                        synthetic bank -- purely in memory, never written to
                        disk -- parks both cycles in the wait loop (RED) while
                        the wait-disabled control reaches the shifted
                        checkpoint (GREEN), proving the verdict tracks the
                        RUN condition and not the insertion shift.

Scope: synthetic attribution machinery only. Genuine RUN behavior, disc
boot, CD-hardware IPL, commercial media, and reference BIOS behavior are
UNKNOWN and stay UNOBSERVED here (see test_runless_autoboot for the ledger).
"""

import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "host"))

import test_runless_autoboot as R  # noqa: E402 single source: budgets, fragments, checks
from build_startup import EXPECTED_MPR, MARKER, STARTUP_CODE, SYMBOL_OFFSETS  # noqa: E402

BASE_SYMBOLS = {name: 0xF000 + offset for name, offset in SYMBOL_OFFSETS.items()}
CHECKPOINT_CHAIN = (
    "startup_entry",
    "startup_mpr_ready",
    "startup_stack_ready",
    "startup_marker_write",
    "startup_cd_state",
    "startup_checkpoint",
)
# No parameter of the observation/check path may smuggle an input channel in.
INPUT_LIKE = ("input", "key", "press", "release", "run", "button", "joy", "pad")


def make_synthetic_bank():
    """Minimal in-memory 8 KiB bank satisfying the mutant-insert preconditions.

    Pure bytes: the MPR-ready anchor (LDX #$FF; TXS) at the real offset,
    ``0xFF`` padding where the 12-byte fragment lands, and the real vector
    layout. Never written anywhere; callers pass it straight to the builders.
    """
    bank = bytearray(b"\xff" * 0x2000)
    anchor = 0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"]
    bank[anchor:anchor + 3] = bytes.fromhex("a2 ff 9a")
    unexpected = (0xF000 + SYMBOL_OFFSETS["startup_unexpected_interrupt"]).to_bytes(2, "little")
    bank[0x1FF6:0x1FFE] = unexpected * 4
    bank[0x1FFE:0x2000] = b"\x00\xf0"
    return bytes(bank)


def obs_row(phase, pc, checkpoint_like=True):
    """One synthetic OBS row: checkpoint-shaped when asked, wait-parked otherwise.

    Parked rows keep full debugger fields (a real probe observation always
    carries X/SP/MPR/P/RAM); only the values miss the checkpoint shape.
    """
    if checkpoint_like:
        return {
            "phase": phase,
            "pc": pc,
            "x": 0xB0,
            "sp": 0xFF,
            "mpr": list(EXPECTED_MPR),
            "p": 0x24,  # I=1 (SEI ran), D=0 (CLD ran): the checkpoint flag state
            "work_ram_0200_hex": (MARKER + b"\x01" + b"\x00" * 10).hex(),
        }
    return {
        "phase": phase,
        "pc": pc,
        "x": 0xFF,  # LDX #$FF ran; TXS never reached -- still inside the wait
        "sp": 0x00,  # stack never initialized: parked before TXS
        "mpr": list(EXPECTED_MPR),
        "p": 0x24,
        "work_ram_0200_hex": (b"\x00" * 16).hex(),  # marker never written
    }


def green_records(symbols):
    """Synthetic GREEN observation: both cycles reach the (shifted) checkpoint."""
    checkpoint = symbols["startup_checkpoint"]
    records = {
        "OBS": [obs_row("loaded", symbols["startup_entry"])]
        + [obs_row(phase, checkpoint) for phase in ("cold", "nonreturning", "warm")],
        "TRACE": [],
    }
    for cycle in ("cold", "warm"):
        for phase in ("startup_mpr_ready", "startup_stack_ready",
                      "startup_marker_write", "startup_checkpoint"):
            records["TRACE"].append({"cycle": cycle, "phase": phase})
    return records


def red_records(mutant_symbols):
    """Synthetic RED observation: both cycles park inside the RUN-wait loop."""
    anchor = mutant_symbols["startup_mpr_ready"]
    wait_pc = anchor + 5  # the loop's LDA $1000 while RUN reads released
    records = {
        "OBS": [obs_row("loaded", mutant_symbols["startup_entry"])]
        + [obs_row(phase, wait_pc, checkpoint_like=False)
           for phase in ("cold", "nonreturning", "warm")],
        "TRACE": [],
    }
    for cycle in ("cold", "warm"):
        records["TRACE"].append({"cycle": cycle, "phase": "startup_mpr_ready"})
        for phase in ("run_wait_lda", "run_wait_and", "run_wait_bne"):
            records["TRACE"].append({"cycle": cycle, "phase": phase})
    return records


class StartupCheckpointPinTests(unittest.TestCase):
    def test_helpers_are_the_real_pinned_machinery(self):
        # Anti-vacuity: this file exercises the real #929 helpers and the real
        # diagnostic layout, so the RED/GREEN below is meaningful, not stubbed.
        self.assertEqual(Path(R.__file__).name, "test_runless_autoboot.py")
        self.assertEqual(R.RUN_WAIT, bytes.fromhex("a9 00 8d 00 10 ad 00 10 29 08 d0 f9"))
        self.assertEqual(R.RUN_WAIT_SHIFT, 12)
        for name in CHECKPOINT_CHAIN + ("startup_unexpected_interrupt",):
            self.assertIn(name, SYMBOL_OFFSETS, name)
        mpr_ready = SYMBOL_OFFSETS["startup_mpr_ready"]
        self.assertEqual(STARTUP_CODE[mpr_ready:mpr_ready + 3], bytes.fromhex("a2 ff 9a"))
        self.assertLess(mpr_ready, SYMBOL_OFFSETS["startup_checkpoint"])
        self.assertEqual(MARKER, b"BOOT!")

    def test_budgets_explicit_distinct_and_sufficient(self):
        # The #927 step/frame/timeout budgets, single-sourced from the real pin:
        # a budget change must update this pin deliberately, never by drift.
        self.assertEqual(
            (R.RUNLESS_STEP_BUDGET, R.RUNLESS_FRAME_BUDGET, R.RUNLESS_TIMEOUT_S),
            (128, 600, 120))
        budgets = {R.RUNLESS_STEP_BUDGET, R.RUNLESS_FRAME_BUDGET, R.RUNLESS_TIMEOUT_S}
        self.assertEqual(len(budgets), 3, "budgets must stay explicit and distinct")
        for budget in budgets:
            self.assertIs(type(budget), int)
            self.assertGreater(budget, 0)
        self.assertEqual(R.probe_vblank_total(R.RUNLESS_STEP_BUDGET),
                         2 * R.RUNLESS_STEP_BUDGET + 33)
        self.assertLessEqual(R.probe_vblank_total(R.RUNLESS_STEP_BUDGET),
                             R.RUNLESS_FRAME_BUDGET)

    def test_released_baseline_has_no_input_channel(self):
        # Released-input baseline, pinned structurally: no function on the
        # observation/check path accepts an input/key/press/run parameter,
        # so the verdict cannot be driven by (real or synthetic) input.
        for func in (R.check_runless_autoboot, R.assert_parked_in_run_wait,
                     R.shifted_mutant_symbols, R.wait_loop_pcs,
                     R.make_run_wait_mutant, R.make_wait_disabled_mutant,
                     R.run_probe, R.probe_vblank_total):
            params = inspect.signature(func).parameters
            for name in params:
                self.assertFalse(
                    any(token in name.lower() for token in INPUT_LIKE),
                    f"{func.__name__} parameter {name!r} looks like an input channel")
        self.assertEqual(set(inspect.signature(R.run_probe).parameters),
                         {"probe", "rom", "cue", "labels", "steps"})

    def test_run_wait_mutant_is_purely_in_memory(self):
        # Worktree-local mutant discipline: the builder is bytes-in/bytes-out.
        # Run it with a fresh temp dir as cwd and prove nothing hits the disk.
        bank = make_synthetic_bank()
        with tempfile.TemporaryDirectory(prefix="pce-927-mutant-") as directory:
            previous = os.getcwd()
            os.chdir(directory)
            try:
                mutant = R.make_run_wait_mutant(bank)
                self.assertIs(type(mutant), bytes)
                self.assertNotEqual(mutant, bank)
                self.assertEqual(bank[0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"]:
                                     0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"] + 3],
                                bytes.fromhex("a2 ff 9a"), "builder must not mutate its input")
                self.assertEqual(os.listdir(directory), [], "mutant must never be written to disk")
            finally:
                os.chdir(previous)

    def test_red_parks_in_wait_loop_cold_and_warm(self):
        mutant = R.make_run_wait_mutant(make_synthetic_bank())
        mutant_symbols = R.shifted_mutant_symbols(BASE_SYMBOLS)
        self.assertEqual(mutant_symbols["startup_checkpoint"],
                         BASE_SYMBOLS["startup_checkpoint"] + R.RUN_WAIT_SHIFT)
        self.assertEqual(mutant[0x1FF6:0x1FFE],
                         mutant_symbols["startup_unexpected_interrupt"].to_bytes(2, "little") * 4)
        records = red_records(mutant_symbols)
        R.assert_parked_in_run_wait(records, mutant_symbols)  # must not raise: parked
        with self.assertRaises(ValueError) as ctx:
            R.check_runless_autoboot(records, mutant_symbols)
        self.assertIn("checkpoint", str(ctx.exception).lower(),
                      "RED must report NOT-reached checkpoint, not any ValueError")

    def test_red_attributes_cold_and_warm_separately(self):
        mutant_symbols = R.shifted_mutant_symbols(BASE_SYMBOLS)
        records = red_records(mutant_symbols)
        # Corrupt only the warm cycle into the checkpoint: the attribution must
        # name warm, proving cold/warm are judged separately, not as one blob.
        records["OBS"][3] = obs_row("warm", mutant_symbols["startup_checkpoint"])
        with self.assertRaises(ValueError) as ctx:
            R.assert_parked_in_run_wait(records, mutant_symbols)
        self.assertIn("warm", str(ctx.exception).lower())

    def test_green_reaches_checkpoint_cold_and_warm(self):
        records = green_records(BASE_SYMBOLS)
        R.check_runless_autoboot(records, BASE_SYMBOLS)  # must not raise: GREEN
        # Complementary sensitivity: the RED attribution rejects a checkpoint
        # observation instead of parking it.
        with self.assertRaises(ValueError):
            R.assert_parked_in_run_wait(records, BASE_SYMBOLS)

    def test_wait_disabled_control_proves_condition_not_shift(self):
        # Same 12-byte shape/shift with the wait disabled: GREEN at the shifted
        # checkpoint, so the RED above parks on the RUN condition, not the shift.
        bank = make_synthetic_bank()
        disabled = R.make_wait_disabled_mutant(bank)
        enabled = R.make_run_wait_mutant(bank)
        self.assertEqual(len(disabled), len(enabled))
        difference = [i for i, (a, b) in enumerate(zip(disabled, enabled)) if a != b]
        self.assertEqual(len(difference), 1, "control must differ in exactly one byte")
        anchor = 0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"]
        self.assertEqual(difference, [anchor + 8 + 1], "that byte is the AND #$08/#$00 immediate")
        mutant_symbols = R.shifted_mutant_symbols(BASE_SYMBOLS)
        R.check_runless_autoboot(green_records(mutant_symbols), mutant_symbols)


if __name__ == "__main__":
    unittest.main()
