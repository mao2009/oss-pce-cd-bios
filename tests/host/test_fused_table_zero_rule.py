"""Fused TABLE ZERO_OBSERVED rule regression (Wave14 spec section 2a).

Synthetic/model only: no Geargrafx execution, no commercial media, no
reference BIOS, no genuine disassembly, no ./rom input. The oracle is the
synthetic generator itself (tests/fixtures/fused_table_synth.py, seeded
slots) plus the J-fixture/H-corresp gates cited by the spec; this file
pins the fused zero rule for the SHORT-window budgets the Wave9 G/H runs
used, without re-pinning any genuine per-cycle nontable totals.

Rule pinned per (cycle, budget) with budgets {short, 2xshort} x
cycles {cold, warm}, recorded separately, never summed:
  * zero case (K=0 table calls, N=20 nontable stub transfers, cap 8 ->
    8 retained + 12 dropped): detector_valid_over_full_range is True,
    table_complete is True, table_total == 0, gap_spans == 0,
    lost_entries == 0, discontinuous is False, retained + dropped ==
    nontable, reason == "budget", halt_confirmed is False, verdict ==
    ZERO_OBSERVED.
  * nonzero case (K=3 seeded table calls): table_total == 3 and verdict
    == TABLE_OBSERVED (never ZERO_OBSERVED).
  * unfired-schedule variant: schedule [(48,'p'),(56,'r')] with only
    steps 0..15 reached -> issued == 0, unissued == 2,
    schedule_complete is False, with the zero verdict intact (schedule
    tracking is independent of TABLE completeness).

Discipline (a test violating any of these FAILS the contract):
  * no cross-timeline frame->step comparison (StepRef never equals
    FrameRef, even for equal numerals);
  * no silence=>no-CD inference (cd_activity_of is UNKNOWN for zero AND
    nonzero records);
  * no ABI/RELEASE assertions (this file asserts no such field).

RED->GREEN: test_red_mutant_ignoring_total_is_killed defines the
detector-breaking mutant as an in-memory closure only (never committed
to a file): a verdict that reports ZERO_OBSERVED regardless of total.
The K=3 assertions kill it (mutant disagrees with the correct
TABLE_OBSERVED verdict), proving the nonzero case is load-bearing.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.fixtures import fused_table_synth as synth  # noqa: E402

NONTABLE = 20  # > DETAIL_CAP (8): 8 retained + 12 dropped detail lines
K_NONZERO = 3
UNFIRED_SCHEDULE = [(48, "p"), (56, "r")]
UNFIRED_REACHED = range(16)


class StepRef:
    def __init__(self, cycle, step):
        self.cycle = cycle
        self.step = step

    def __eq__(self, other):
        if isinstance(other, StepRef):
            return (self.cycle, self.step) == (other.cycle, other.step)
        return False

    def __hash__(self):
        return hash(("step", self.cycle, self.step))


class FrameRef:
    def __init__(self, frame):
        self.frame = frame

    def __eq__(self, other):
        if isinstance(other, FrameRef):
            return self.frame == other.frame
        return False

    def __hash__(self):
        return hash(("frame", self.frame))


def assert_zero_case(tc, rec, nontable=NONTABLE):
    tc.assertIs(rec["detector_valid_over_full_range"], True)
    tc.assertIs(rec["table_complete"], True)
    tc.assertEqual(rec["table_total"], 0)
    tc.assertEqual(rec["gap_spans"], 0)
    tc.assertEqual(rec["lost_entries"], 0)
    tc.assertIs(rec["discontinuous"], False)
    tc.assertEqual(rec["retained"] + rec["dropped"], nontable)
    tc.assertEqual(rec["nontable_total"], nontable)
    tc.assertEqual(rec["reason"], "budget")
    tc.assertIs(rec["halt_confirmed"], False)
    tc.assertEqual(rec["hist"], [0] * synth.N_SLOTS)
    tc.assertEqual(rec["verdict"], "ZERO_OBSERVED")


class FusedZeroRuleTests(unittest.TestCase):
    """Zero vs nonzero rule over budgets x cycles."""

    def test_zero_case_all_cycles_budgets(self):
        for budget in ("short", "2xshort"):
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = synth.run_fused_cycle(cycle, budget, k=0,
                                                nontable=NONTABLE)
                    assert_zero_case(self, rec)
                    # Truncation exercised: detail cap drops lines but the
                    # TABLE record stays valid+complete with total 0.
                    self.assertEqual((rec["retained"], rec["dropped"]), (8, 12))

    def test_cold_and_warm_are_separate_records(self):
        cold = synth.run_fused_cycle("cold", "short", k=0, nontable=NONTABLE)
        warm = synth.run_fused_cycle("warm", "short", k=0, nontable=NONTABLE)
        self.assertIsNot(cold, warm)
        self.assertNotEqual(cold["cycle"], warm["cycle"])
        assert_zero_case(self, cold)
        assert_zero_case(self, warm)

    def test_nonzero_case_total_k_and_not_zero_observed(self):
        for budget in ("short", "2xshort"):
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = synth.run_fused_cycle(cycle, budget, k=K_NONZERO,
                                                nontable=NONTABLE)
                    self.assertEqual(rec["table_total"], K_NONZERO)
                    self.assertEqual(sum(rec["hist"]), K_NONZERO)
                    self.assertEqual(rec["verdict"], "TABLE_OBSERVED")
                    self.assertNotEqual(rec["verdict"], "ZERO_OBSERVED")
                    # Seeded slots are distinct aligned entries.
                    slots = synth.seeded_slots(synth.SEED, K_NONZERO)
                    self.assertEqual(len(set(slots)), K_NONZERO)
                    for slot in slots:
                        self.assertEqual(rec["hist"][slot], 1)

    def test_seeded_slots_are_synthetic_not_genuine(self):
        # Oracle shape: pure seeded arithmetic, reproducible, no media.
        self.assertEqual(synth.seeded_slots(synth.SEED, K_NONZERO),
                         synth.seeded_slots(synth.SEED, K_NONZERO))
        for slot in synth.seeded_slots(synth.SEED, K_NONZERO):
            self.assertTrue(synth.is_table(synth.entry_of(slot)))


class UnfiredScheduleTests(unittest.TestCase):
    """Unreached schedule events: issued 0 / unissued 2 / incomplete,
    zero TABLE verdict intact."""

    def test_unfired_schedule_all_cycles_budgets(self):
        for budget in ("short", "2xshort"):
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = synth.run_fused_cycle(
                        cycle, budget, k=0, nontable=NONTABLE,
                        schedule=list(UNFIRED_SCHEDULE),
                        fired_steps=list(UNFIRED_REACHED))
                    self.assertEqual(rec["issued"], 0)
                    self.assertEqual(rec["unissued"], 2)
                    self.assertIs(rec["schedule_complete"], False)
                    assert_zero_case(self, rec)

    def test_fired_schedule_completes_without_moving_zero(self):
        rec = synth.run_fused_cycle(
            "cold", "short", k=0, nontable=NONTABLE,
            schedule=[(2, "p"), (9, "r")], fired_steps=list(range(16)))
        self.assertEqual((rec["issued"], rec["unissued"],
                          rec["schedule_complete"]), (2, 0, True))
        assert_zero_case(self, rec)

    def test_empty_schedule_completes(self):
        rec = synth.run_fused_cycle("warm", "2xshort", k=0,
                                    nontable=NONTABLE)
        self.assertEqual((rec["issued"], rec["unissued"],
                          rec["schedule_complete"]), (0, 0, True))
        assert_zero_case(self, rec)


class NoCrossTimelineTests(unittest.TestCase):
    """Step indices are never equated with frame indices."""

    def test_step_never_equals_frame(self):
        for n in (6, 40, 48, 56):
            with self.subTest(n=n):
                self.assertNotEqual(StepRef("cold", n), FrameRef(n))
                self.assertFalse(StepRef("cold", n) == FrameRef(n))

    def test_same_timeline_only_within_cycle_step(self):
        self.assertEqual(StepRef("cold", 13), StepRef("cold", 13))
        self.assertNotEqual(StepRef("cold", 13), StepRef("warm", 13))
        self.assertEqual(FrameRef(13), FrameRef(13))
        self.assertNotEqual(FrameRef(13), FrameRef(14))


class NoSilenceImpliesCdTests(unittest.TestCase):
    """TABLE (non-)observation never licenses a CD-activity claim."""

    def test_cd_activity_unknown_for_zero_record(self):
        for budget in ("short", "2xshort"):
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = synth.run_fused_cycle(cycle, budget, k=0,
                                                nontable=NONTABLE)
                    self.assertEqual(rec["verdict"], "ZERO_OBSERVED")
                    self.assertEqual(synth.cd_activity_of(rec), "UNKNOWN")

    def test_cd_activity_unknown_for_nonzero_record(self):
        rec = synth.run_fused_cycle("cold", "short", k=K_NONZERO,
                                    nontable=NONTABLE)
        self.assertEqual(rec["verdict"], "TABLE_OBSERVED")
        self.assertEqual(synth.cd_activity_of(rec), "UNKNOWN")


class RedGreenMutantTests(unittest.TestCase):
    """RED->GREEN: an in-memory total-ignoring mutant is killed by K=3."""

    def test_red_mutant_ignoring_total_is_killed(self):
        # In-memory closure ONLY (never a committed file): breaks the
        # detector by reporting ZERO_OBSERVED regardless of total.
        def mutant_verdict(valid, complete, table_total, hist81,
                           gap_spans, lost_entries, discontinuous):
            _ = (valid, complete, table_total, hist81,
                 gap_spans, lost_entries, discontinuous)
            return "ZERO_OBSERVED"

        for budget in ("short", "2xshort"):
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = synth.run_fused_cycle(cycle, budget,
                                                k=K_NONZERO,
                                                nontable=NONTABLE)
                    green = synth.fused_zero_verdict(
                        True, True, rec["table_total"], rec["hist"],
                        0, 0, False)
                    red = mutant_verdict(
                        True, True, rec["table_total"], rec["hist"],
                        0, 0, False)
                    # GREEN: correct detector reports the nonzero arrival.
                    self.assertEqual(green, "TABLE_OBSERVED")
                    self.assertEqual(rec["verdict"], green)
                    # RED: mutant masks it as zero -> killed (disagrees).
                    self.assertEqual(red, "ZERO_OBSERVED")
                    self.assertNotEqual(red, green)

    def test_mutant_passes_zero_but_detector_still_distinguishes(self):
        def mutant_verdict(valid, complete, table_total, hist81,
                           gap_spans, lost_entries, discontinuous):
            _ = (valid, complete, table_total, hist81,
                 gap_spans, lost_entries, discontinuous)
            return "ZERO_OBSERVED"

        zero_hist = [0] * synth.N_SLOTS
        self.assertEqual(
            synth.fused_zero_verdict(True, True, 0, zero_hist, 0, 0, False),
            mutant_verdict(True, True, 0, zero_hist, 0, 0, False))
        # The zero case alone cannot kill the mutant; K=3 is load-bearing.
        one_hist = [0] * synth.N_SLOTS
        one_hist[synth.seeded_slots(synth.SEED, 1)[0]] = 3
        self.assertEqual(sum(one_hist), 3)
        self.assertEqual(
            synth.fused_zero_verdict(True, True, 3, one_hist, 0, 0, False),
            "TABLE_OBSERVED")
        self.assertNotEqual(
            mutant_verdict(True, True, 3, one_hist, 0, 0, False),
            "TABLE_OBSERVED")


if __name__ == "__main__":
    unittest.main()
