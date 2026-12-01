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

Post-cap TABLE coverage (R15-3): PostCapTableTests pins
cap-independent aggregation with fixtures whose TABLE events sit ONLY
after the detail cap (seeded_transfers_table_after_cap) or dispersed
before/after it (seeded_transfers_dispersed_table), asserting
hist/table_total/verdict/retained/dropped consistency on the real
detector; test_red_mutant_dropping_postcap_table_is_killed defines a
cap-then-aggregate mutant in-memory only (real aggregate run on the
retained prefix) and proves the new assertions turn RED on it
(post-cap TABLE lost) while GREEN on the real implementation.

Per-condition ZERO_OBSERVED breakdown (R15-4):
ZeroObservedConditionTests holds one test per contract condition --
valid, complete, gap_spans, lost_entries, discontinuous, histogram
length/type/elements, table_total type/range (incl. bool/float
strictness), histogram-sum vs table_total mismatch -- each asserting
the spec-correct UNOBSERVABLE/INCONSISTENT category AND the
UNOBSERVABLE-over-INCONSISTENT priority. Python bool/float-as-int
coercion is pinned as-is (no detector change): the contract states
gap_spans == 0 / lost_entries == 0 with no type strictness, so
False/0.0 pass those checks exactly as the spec expression reads,
while valid/complete/discontinuous identity and hist/total element
types stay strict.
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


K_LATE = 3
N_BEFORE = 20  # >= DETAIL_CAP: every TABLE event sits past the cap
K_DISPERSED = 3
N_DISPERSED = 20
CAP = synth.DETAIL_CAP


def table_indices(transfers):
    """Positions of TABLE transfers in a synthetic transfer list."""
    return [t for t, (_caller, entry, _delta) in enumerate(transfers)
            if synth.is_table(entry)]


def mutant_cap_then_aggregate(transfers, cap=CAP):
    """In-memory BUGGY mirror ONLY (never a committed file).

    Applies the detail cap BEFORE TABLE aggregation (aggregates the
    retained prefix only), so post-cap TABLE events never reach
    hist/table_total. Returns (hist, table_total, nontable_total,
    retained, dropped) with the same shapes as synth.aggregate.
    """
    trunc = list(transfers[:cap])
    hist, _jsr, _jmp, table_total, nontable_total, retained, _ = \
        synth.aggregate(trunc, cap)
    dropped = len(transfers) - cap
    return hist, table_total, nontable_total, list(retained), \
        (dropped if dropped > 0 else 0)


class PostCapTableTests(unittest.TestCase):
    """TABLE aggregation is cap-independent (aggregate-then-cap).

    seeded_transfers puts TABLE events first, so the pre-existing K=3
    case cannot catch a mutant that stops aggregating at the detail
    cap. These fixtures place TABLE events after (late) and across
    (dispersed) the cap and pin hist/table_total/verdict/retained/
    dropped consistency on the real detector.
    """

    def test_late_table_events_still_aggregated(self):
        transfers = synth.seeded_transfers_table_after_cap(K_LATE,
                                                           N_BEFORE)
        # Structural: every TABLE event sits at index >= cap.
        self.assertTrue(all(i >= CAP for i in table_indices(transfers)))
        self.assertEqual(len(table_indices(transfers)), K_LATE)
        hist, _jsr, _jmp, table_total, nontable_total, retained, dropped = \
            synth.aggregate(transfers, CAP)
        self.assertEqual(table_total, K_LATE)
        self.assertEqual(sum(hist), K_LATE)
        self.assertEqual(nontable_total, N_BEFORE)
        self.assertEqual(len(retained), CAP)
        self.assertEqual(dropped, K_LATE + N_BEFORE - CAP)
        self.assertEqual(len(retained) + dropped, K_LATE + N_BEFORE)
        for slot in synth.seeded_slots(synth.SEED, K_LATE):
            self.assertEqual(hist[slot], 1)
        self.assertEqual(
            synth.fused_zero_verdict(True, True, table_total, hist,
                                     0, 0, False),
            "TABLE_OBSERVED")

    def test_dispersed_table_events_still_aggregated(self):
        transfers = synth.seeded_transfers_dispersed_table(K_DISPERSED,
                                                          N_DISPERSED)
        idx = table_indices(transfers)
        self.assertEqual(len(idx), K_DISPERSED)
        # Structural: TABLE events on both sides of the cap.
        self.assertTrue(any(i < CAP for i in idx))
        self.assertTrue(any(i >= CAP for i in idx))
        hist, _jsr, _jmp, table_total, nontable_total, retained, dropped = \
            synth.aggregate(transfers, CAP)
        self.assertEqual(table_total, K_DISPERSED)
        self.assertEqual(sum(hist), K_DISPERSED)
        self.assertEqual(nontable_total, N_DISPERSED)
        self.assertEqual(len(retained), CAP)
        self.assertEqual(dropped, K_DISPERSED + N_DISPERSED - CAP)
        self.assertEqual(len(retained) + dropped,
                         K_DISPERSED + N_DISPERSED)
        for slot in synth.seeded_slots(synth.SEED, K_DISPERSED):
            self.assertEqual(hist[slot], 1)
        self.assertEqual(
            synth.fused_zero_verdict(True, True, table_total, hist,
                                     0, 0, False),
            "TABLE_OBSERVED")

    def test_fixture_rejects_bad_arguments(self):
        with self.assertRaises(ValueError):
            synth.seeded_transfers_table_after_cap(K_LATE, CAP - 1)
        with self.assertRaises(ValueError):
            synth.seeded_transfers_table_after_cap(synth.N_SLOTS + 1,
                                                   N_BEFORE)
        with self.assertRaises(ValueError):
            synth.seeded_transfers_dispersed_table(K_DISPERSED, -1)
        with self.assertRaises(ValueError):
            synth.seeded_transfers_dispersed_table(synth.N_SLOTS + 1,
                                                   N_DISPERSED)

    def test_red_mutant_dropping_postcap_table_is_killed(self):
        cases = (
            ("late",
             synth.seeded_transfers_table_after_cap(K_LATE, N_BEFORE),
             K_LATE),
            ("dispersed",
             synth.seeded_transfers_dispersed_table(K_DISPERSED,
                                                   N_DISPERSED),
             K_DISPERSED),
        )
        for label, transfers, k in cases:
            with self.subTest(fixture=label):
                hist, _, _, table_total, _, _, _ = \
                    synth.aggregate(transfers, CAP)
                green = synth.fused_zero_verdict(True, True, table_total,
                                                 hist, 0, 0, False)
                # GREEN: real detector observes the full post-cap total.
                self.assertEqual(table_total, k)
                self.assertEqual(sum(hist), k)
                self.assertEqual(green, "TABLE_OBSERVED")
                m_hist, m_total, _, _, _ = mutant_cap_then_aggregate(
                    transfers, CAP)
                red = synth.fused_zero_verdict(True, True, m_total,
                                               m_hist, 0, 0, False)
                # RED: mutant loses post-cap TABLE events -> killed.
                self.assertLess(m_total, k)
                self.assertNotEqual((m_total, red), (table_total, green))
                if label == "late":
                    # Total loss: mutant verdict collapses to zero.
                    self.assertEqual((m_total, red), (0, "ZERO_OBSERVED"))


class ZeroObservedConditionTests(unittest.TestCase):
    """One test per ZERO_OBSERVED condition of fused_zero_verdict.

    Contract (fused_table_synth.fused_zero_verdict docstring; sibling
    beta rule silence_beta_verdict in test_gen3_silence_regression.py;
    docs beta rule: ZERO_OBSERVED iff valid && complete-lossless &&
    table_total == 0, halt/reason/detail truncation never move the
    TABLE verdict): invalid/incomplete/lossy inputs are UNOBSERVABLE
    with precedence over all hist/total checks; shape or sum faults
    are INCONSISTENT (never zero); only the fully strict zero shape is
    ZERO_OBSERVED and only the fully strict nonzero shape is
    TABLE_OBSERVED. No detector change: bool/float-as-int coercion is
    pinned as-is (see test_bool_float_coercion_pinned_as_is).
    """

    def call(self, **over):
        args = {"valid": True, "complete": True, "table_total": 0,
                "hist81": [0] * synth.N_SLOTS, "gap_spans": 0,
                "lost_entries": 0, "discontinuous": False}
        args.update(over)
        return synth.fused_zero_verdict(args["valid"], args["complete"],
                                        args["table_total"], args["hist81"],
                                        args["gap_spans"],
                                        args["lost_entries"],
                                        args["discontinuous"])

    def test_positive_controls(self):
        self.assertEqual(self.call(), "ZERO_OBSERVED")
        one_hist = [0] * synth.N_SLOTS
        one_hist[synth.seeded_slots(synth.SEED, 1)[0]] = 3
        self.assertEqual(self.call(table_total=3, hist81=one_hist),
                         "TABLE_OBSERVED")

    def test_valid_must_be_true_identity(self):
        for bad in (False, None, 0, 1, "true"):
            with self.subTest(valid=bad):
                self.assertEqual(self.call(valid=bad), "UNOBSERVABLE")

    def test_complete_must_be_true_identity(self):
        for bad in (False, None, 0, 1):
            with self.subTest(complete=bad):
                self.assertEqual(self.call(complete=bad), "UNOBSERVABLE")

    def test_gap_spans_nonzero_is_unobservable(self):
        for bad in (1, 2, True, "0"):
            with self.subTest(gap_spans=bad):
                self.assertEqual(self.call(gap_spans=bad), "UNOBSERVABLE")

    def test_lost_entries_nonzero_is_unobservable(self):
        for bad in (1, 2, True, "0"):
            with self.subTest(lost_entries=bad):
                self.assertEqual(self.call(lost_entries=bad),
                                 "UNOBSERVABLE")

    def test_discontinuous_not_false_is_unobservable(self):
        for bad in (True, None, 0, 1):
            with self.subTest(discontinuous=bad):
                self.assertEqual(self.call(discontinuous=bad),
                                 "UNOBSERVABLE")

    def test_histogram_not_a_list_or_bad_length_is_inconsistent(self):
        for bad in (None, "0" * synth.N_SLOTS, tuple([0] * synth.N_SLOTS),
                    [], [0] * (synth.N_SLOTS - 1),
                    [0] * (synth.N_SLOTS + 1)):
            with self.subTest(hist81=type(bad).__name__):
                self.assertEqual(self.call(hist81=bad), "INCONSISTENT")

    def test_histogram_bad_elements_are_inconsistent(self):
        # Each bad element is isolated from the sum check: totals are
        # chosen so only the element-type check can fire first (bool
        # True sums to 1 with total 1; float 0.0 sums to 0 with total 0).
        one_true = [0] * synth.N_SLOTS
        one_true[0] = True
        self.assertEqual(self.call(table_total=1, hist81=one_true),
                         "INCONSISTENT")
        one_float = [0] * synth.N_SLOTS
        one_float[0] = 0.0
        self.assertEqual(self.call(hist81=one_float), "INCONSISTENT")
        for bad_value in (-1, "0", None):
            bad_hist = [0] * synth.N_SLOTS
            bad_hist[0] = bad_value
            with self.subTest(element=bad_value):
                self.assertEqual(self.call(hist81=bad_hist), "INCONSISTENT")

    def test_table_total_bad_type_or_range_is_inconsistent(self):
        # Float 3.0 == 3 numerically, but the type check fires first.
        three_hist = [0] * synth.N_SLOTS
        three_hist[synth.seeded_slots(synth.SEED, 1)[0]] = 3
        self.assertEqual(self.call(table_total=3.0, hist81=three_hist),
                         "INCONSISTENT")
        for bad in (True, False, 0.0, "0", "3", None, -1):
            with self.subTest(table_total=bad):
                self.assertEqual(self.call(table_total=bad), "INCONSISTENT")

    def test_sum_mismatch_is_inconsistent(self):
        three_hist = [0] * synth.N_SLOTS
        three_hist[synth.seeded_slots(synth.SEED, 1)[0]] = 3
        zero_hist = [0] * synth.N_SLOTS
        # Zero total with nonzero hist; nonzero total with zero hist;
        # nonzero total with a different nonzero hist sum.
        self.assertEqual(self.call(table_total=0, hist81=three_hist),
                         "INCONSISTENT")
        self.assertEqual(self.call(table_total=3, hist81=zero_hist),
                         "INCONSISTENT")
        self.assertEqual(self.call(table_total=2, hist81=three_hist),
                         "INCONSISTENT")

    def test_unobservable_has_priority_over_inconsistent(self):
        short_hist = [0] * (synth.N_SLOTS - 1)  # bad shape
        # Invalid/incomplete/lossy + bad shape/mismatch stays
        # UNOBSERVABLE (never INCONSISTENT): precedence holds per fault.
        self.assertEqual(self.call(valid=False, hist81=short_hist,
                                   table_total="x"), "UNOBSERVABLE")
        self.assertEqual(self.call(complete=False, hist81=short_hist,
                                   table_total="x"), "UNOBSERVABLE")
        self.assertEqual(self.call(gap_spans=1, hist81=short_hist,
                                   table_total="x"), "UNOBSERVABLE")
        self.assertEqual(self.call(lost_entries=1, hist81=short_hist,
                                   table_total="x"), "UNOBSERVABLE")
        three_hist = [0] * synth.N_SLOTS
        three_hist[synth.seeded_slots(synth.SEED, 1)[0]] = 3
        self.assertEqual(self.call(discontinuous=True, table_total=0,
                                   hist81=three_hist), "UNOBSERVABLE")

    def test_bool_float_coercion_pinned_as_is(self):
        # Pinned behavior, no detector change: the contract states
        # gap_spans == 0 / lost_entries == 0 with no type strictness, so
        # False/0.0 satisfy those checks exactly as the spec expression
        # reads. Strictness applies only where the contract states it
        # (valid/complete/discontinuous identity, hist/total types).
        self.assertEqual(self.call(gap_spans=False), "ZERO_OBSERVED")
        self.assertEqual(self.call(gap_spans=0.0), "ZERO_OBSERVED")
        self.assertEqual(self.call(lost_entries=False), "ZERO_OBSERVED")
        self.assertEqual(self.call(lost_entries=0.0), "ZERO_OBSERVED")
        self.assertEqual(self.call(valid=1), "UNOBSERVABLE")
        self.assertEqual(self.call(discontinuous=0), "UNOBSERVABLE")
        self.assertEqual(self.call(table_total=True), "INCONSISTENT")
        self.assertEqual(self.call(table_total=0.0), "INCONSISTENT")


if __name__ == "__main__":
    unittest.main()
