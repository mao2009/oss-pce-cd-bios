"""OSS regression pin for the Wave5/Wave6 no-input Gen3 TABLE-silence canon.

Synthetic/model only: no Geargrafx execution, no commercial media, no
reference BIOS, no genuine disassembly. This file pins the no-input
Gen3 TABLE-silence canon (Wave5 Agent A re-observation, 20M/80M/160M/
320M x M0/M1/M2 plus 640M x M0, carried through the Wave6 remainder-
close: 640M M1/M2 FINAL per-cycle 0/21947/81x0/valid+complete) as
pure-Python mirror-logic regression tests with NO RUN-wait expectation
on the OSS side: the (beta) silence verdict is adjudicated from
per-cycle valid + complete-lossless(drain-inclusive) + table_total==0 +
hist[81]==0 alone, never from waiting for, receiving, or inferring RUN
input. Wave9 G/H SHORT-window runs (10M/1M/2M, no per-cycle nontable
totals published) are cited only as consistent SHORT-window zeros, not
re-pinned here (see test_wave9_short_window_out_of_scope).

Human review remains the oracle for mirror-only pins: the CANON_CELLS
transcription below is cross-checked against a second literal plus
inline canon-row quotes (a single-char typo in either copy breaks the
equality test), but no host test can prove the numbers match the
observation logs -- that match was verified by human review against
docs/genuine-blackbox-wave5-20261130.md:52-60 and wave6 :41-42,65-66,
183,267.

Additive scope (does NOT duplicate the two sibling probe files, which
must be read first and are left untouched):
  * tests/host/test_table_entry_probe.py owns the TABLE predicate,
    per-slot JSR/JMP/confirmed split, cold/warm equality helper, and the
    Gen3 arrival-attribution drain simulation (redcard arrival-20 shape,
    budget-1 literal, duplicate/halt/no-op edges) plus static C++
    guarantees. This file does NOT re-assert those shapes.
  * tests/host/test_fused_run_table_probe.py owns the fused schedule
    grammar mirror (512-char/64-event/strict-ASCII/executable-range),
    schedule completion tracking, and the fused C++ static contract
    (arrival-before-input, per-cycle input init, CAP keys). This file
    does NOT re-assert that grammar or those source tokens.

What this file owns (R1-R4, one budget/cell, no cross-run summing):
  R1 per-cycle beta-silence (cold AND warm recorded separately).
  R2 drain edge accounting identity with an explicit RED-vs-GREEN pair
      (mechanism analogue on a nontable terminal arrival, NOT a
      re-observation of a canon drain-less count; the historical
      drain-less class was Gen2 CONDITIONAL_ZERO, and the TABLE-shaped
      instance is the sibling redcard arrival-20).
  R3 three separated layers (core-trace lossless / SCSI MEASURED-exact
      conditional on (i) / ring window-limited).
  R4 INPUT honesty (same-(cycle,step) ordering only; readback-true
      never implies accept; step-indexed never equated with
      frame-indexed).
Vocabulary: OBSERVED only on conjunction; NOT_OBSERVED is windowed
non-detection, never a non-occurrence proof; zero within the measured
window never proves zero outside it; step/frame/cycle units are never
conflated.
"""
import inspect
import unittest

TABLE_BASE = 0xE000
TABLE_END = 0xE0F3  # exclusive
N_SLOTS = 81
PAYLOAD_LO = 0x3000
PAYLOAD_HI = 0xE000  # exclusive


def _is_table_entry(pc):
    return (isinstance(pc, int) and not isinstance(pc, bool)
            and TABLE_BASE <= pc < TABLE_END
            and (pc - TABLE_BASE) % 3 == 0)


def _is_watched_caller(prev_pc):
    return (isinstance(prev_pc, int) and not isinstance(prev_pc, bool)
            and PAYLOAD_LO <= prev_pc < PAYLOAD_HI)


# ---------------------------------------------------------------------------
# R1: per-cycle beta-silence mirror (no RUN-wait input anywhere).
# ---------------------------------------------------------------------------

# Canonical per-cycle nontable totals (Wave5 2.1 table + Wave6 4/FINAL:
# 20M/80M/160M/320M-M0..M2 and 640M-M0/M1/M2 FINAL identical 21947).
# Each entry is ONE budget/cell; cold and warm are SEPARATE cycles.
CANON_CELLS = (
    ("20M", 702),
    ("80M", 2758),
    ("160M", 5499),
    ("320M", 10982),
    ("640M", 21947),
)

# Second literal of the same mapping: any single-char typo in EITHER copy
# breaks test_canon_transcription_cross_check. Human review against the
# wave5/wave6 canon tables remains the oracle (see module docstring).
CANON_CELLS_XCHECK = {
    "20M": 702,
    "80M": 2758,
    "160M": 5499,
    "320M": 10982,
    "640M": 21947,
}

# Inline canon-row quotes: the nontable column (6th pipe field) is parsed
# and compared, so a mistranscribed digit breaks the row test too.
CANON_ROW_QUOTES = {
    "20M": "| 20M | M0/M1/M2 | table | about28s | 0 | 702 | valid+complete | budget |",
    "80M": "| 80M | M0/M1/M2 | table | about112s | 0 | 2758 | valid+complete | budget |",
    "160M": "| 160M | M0/M1/M2 | table | about223-226s | 0 | 5499 | valid+complete | budget |",
    "320M": "| 320M | M0/M1/M2 | table | about452-489s | 0 | 10982 | valid+complete | budget |",
    "640M": "| 640M | M0(+M1/M2 FINAL) | table | about894-919s | 0 | 21947 | valid+complete | budget |",
}


def canon_row_nontable(row):
    """Parse the nontable column (6th pipe field) of a canon-row quote."""
    return int(row.split("|")[6].strip())


def silence_beta_verdict(valid, complete_lossless, table_total, hist81):
    """Adjudicated (beta) silence verdict on one recorded cycle.

    ZERO_OBSERVED iff valid is True AND complete_lossless is True
    (drain-inclusive) AND table_total is a non-bool non-negative int
    AND hist81 is a list of exactly 81 non-bool non-negative ints AND
    sum(hist81) == table_total == 0. TABLE_OBSERVED iff the same strict
    shape holds with sum(hist81) == table_total > 0. Any shape or sum
    mismatch (bad length, bad total type/sign, bad hist element
    type/sign, sum != total) is INCONSISTENT (never zero). Anything
    invalid/incomplete is UNOBSERVABLE (never zero) with precedence
    over all hist/total checks. Deliberately takes NO schedule,
    RUN-wait, halt, stop-reason, or truncation input: those do not move
    the TABLE verdict (cf. sibling beta rule). NOTE: nontable_total is
    likewise not a verdict input, so this function alone cannot catch a
    canon typo -- see the CANON cross-check test, which can.
    """
    if valid is not True or complete_lossless is not True:
        return "UNOBSERVABLE"
    if not isinstance(hist81, list) or len(hist81) != N_SLOTS:
        return "INCONSISTENT"
    if isinstance(table_total, bool) or not isinstance(table_total, int):
        return "INCONSISTENT"
    if table_total < 0:
        return "INCONSISTENT"
    for v in hist81:
        if isinstance(v, bool) or not isinstance(v, int):
            return "INCONSISTENT"
        if v < 0:
            return "INCONSISTENT"
    if sum(hist81) != table_total:
        return "INCONSISTENT"
    if table_total == 0:
        return "ZERO_OBSERVED"
    return "TABLE_OBSERVED"


def make_silence_cycle(cycle, budget_label, nontable_total):
    """One recorded (cycle, budget) silence cell. No cross-run summing."""
    return {"cycle": cycle, "budget": budget_label,
            "valid": True, "complete_lossless": True,
            "table_total": 0, "hist": [0] * N_SLOTS,
            "nontable_total": nontable_total}


def adjudicate_with_sum_guard(valid, complete_lossless, table_total, hist81, is_summed):
    """Beta verdict with an executable no-summing guard.

    is_summed=True ( caller fed a cross-run/budget sum ) is REJECTED
    outright and never adjudicated; is_summed=False adjudicates the
    single cycle normally; any other flag value is INCONSISTENT.
    Input-sensitive: flipping is_summed flips the outcome, so a caller
    that silently sums (or a test that forgets the guard) fails.
    """
    if is_summed is True:
        return "REJECTED_SUM"
    if is_summed is not False:
        return "INCONSISTENT"
    return silence_beta_verdict(valid, complete_lossless, table_total, hist81)


# ---------------------------------------------------------------------------
# R2: drain-edge accounting (exact-once terminal drain).
# ---------------------------------------------------------------------------

def silence_arrivals(states, budget, use_drain):
    """Minimal arrival mirror scoped to the silence drain edge.

    states[k] = (pc, sp) after k executed instructions; states[0] is the
    cycle-entry state. Loop tops at step k aggregate the landed
    transition states[k-1] -> states[k] iff the caller is a watched
    payload address and the entry is at/above TABLE_BASE. With
    use_drain=True the exit drain additionally aggregates
    states[budget-1] -> states[budget] exactly once (fresh arrival step).
    Mechanism analogue (NOT a canon re-observation): fixtures here are
    otherwise-SILENT runs whose only terminal arrival is a nontable
    payload->BIOS step-boundary transfer, isolating the accounting
    identity recorded+dropped == table+nontable. The TABLE-shaped
    instance of the same edge is the sibling redcard arrival-20; the
    historical drain-less class was Gen2 CONDITIONAL_ZERO.
    """
    agged = []
    step = 0
    prev_pc, _ = states[0]
    while step < budget:
        pc, _ = states[step]
        if step > 0 and _is_watched_caller(prev_pc) and pc >= TABLE_BASE:
            agged.append(step)
        prev_pc, _ = states[step]
        step += 1
    if use_drain:
        pc, _ = states[step]
        if step > 0 and _is_watched_caller(prev_pc) and pc >= TABLE_BASE:
            agged.append(step)
    return agged


def silence_accounting_holds(recorded, dropped, table_total, nontable_total):
    """Exact-once accounting identity: recorded+dropped == table+nontable."""
    return (recorded + dropped) == (table_total + nontable_total)


def silent_run_with_terminal_nontable(budget):
    """Otherwise-silent run: one terminal payload->BIOS nontable arrival
    lands exactly on the budget-final step. Loop-top-only attribution
    drops it; the drain fix recovers it exactly once. The stub entry
    $E0F3 is >= TABLE_BASE but NOT a table entry (checked explicitly in
    test_table_predicate_distinguishes_fixture_entries)."""
    states = [(0x3000, 255)] * (budget + 1)
    # BIOS self-loop until the final step, then a nontable BIOS-region
    # entry (stub region, NOT a table entry) from a watched caller.
    for k in range(budget):
        states[k] = (0x3000, 255)
    states[budget] = (0xE0F3, 255)  # stub: >= TABLE_BASE, not a table entry
    states[budget - 1] = (0x3100, 255)  # watched caller for the terminal step
    return states


# ---------------------------------------------------------------------------
# R3: three separated layers (ii conditional on i).
# ---------------------------------------------------------------------------

def core_trace_is_lossless(trace):
    """Layer (i): core-trace lossless fields only."""
    return (trace.get("lost") == 0 and trace.get("gap_frames") == 0
            and trace.get("discontinuity_frames") == 0)


def scsi_is_measured_exact(scsi, core_ok):
    """Layer (ii): SCSI MEASURED-exact, conditional on gap-free core (i).

    Exactness is licensed ONLY within a gap-free window; a MEASURED max
    is exact for its window, never promoted beyond it.
    """
    return scsi.get("status") == "MEASURED" and core_ok is True


def ring_window_accounts(ring):
    """Layer (iii): retention ring is window-limited.

    pushed == retained + dropped always; capacity bounds retention.
    Overflow evicts the middle/oldest window; retained absence is never
    absence proof.
    """
    try:
        pushed = ring["pushed"]
        retained = ring["retained"]
        dropped = ring["dropped"]
        capacity = ring["capacity"]
    except (KeyError, TypeError):
        return False
    return (retained + dropped == pushed and retained <= capacity
            and dropped >= 0)


def table_complete_survives_truncation(dropped, table_complete):
    """Detail-cap truncation never moves the TABLE completeness flag.

    Returns the honored table_complete flag unchanged for any dropped
    count (dropped is deliberately ignored: Gen3 aggregation precedes
    the detail cap and stays lossless drain-inclusive). Input-sensitive
    on table_complete: feeding False yields False, feeding True yields
    True, feeding a non-bool yields INCONSISTENT -- so a test that
    confuses truncation with incompleteness fails.
    """
    if table_complete is True:
        return True
    if table_complete is False:
        return False
    return "INCONSISTENT"


# ---------------------------------------------------------------------------
# R4: INPUT honesty (same-(cycle,step) timeline only).
# ---------------------------------------------------------------------------

class StepRef:
    """Step-indexed position: (cycle, step) instruction timeline."""

    def __init__(self, cycle, step):
        self.cycle = cycle
        self.step = step

    def __eq__(self, other):
        if isinstance(other, StepRef):
            return (self.cycle, self.step) == (other.cycle, other.step)
        return False  # never equated with FrameRef or any other unit

    def __hash__(self):
        return hash(("step", self.cycle, self.step))


class FrameRef:
    """Frame-indexed position: harness RunToVBlank counter. NOT steps."""

    def __init__(self, frame):
        self.frame = frame

    def __eq__(self, other):
        if isinstance(other, FrameRef):
            return self.frame == other.frame
        return False  # never equated with StepRef

    def __hash__(self):
        return hash(("frame", self.frame))


def same_timeline(a, b):
    """Ordering may be asserted only within the same (cycle, step) line."""
    if not isinstance(a, StepRef) or not isinstance(b, StepRef):
        return False
    return a.cycle == b.cycle


def input_ordering_holds(events):
    """True iff every consecutive pair shares one (cycle, step) timeline
    and steps are non-decreasing. Cross-cycle ordering is never asserted
    (returns False) -- cold/warm index equivalence is never claimed."""
    if len(events) < 2:
        return True
    for (ca, sa), (cb, sb) in zip(events, events[1:]):
        if ca != cb:
            return False
        if sb < sa:
            return False
    return True


def accept_verdict(readback, accept_evidence):
    """INPUT accept adjudication: readback alone never decides.

    accept_evidence=None (no genuine link-(d) evidence, the actual
    state) yields UNKNOWN for either readback value; an explicit
    True/False evidence flag is honored as ACCEPTED/NOT_ACCEPTED.
    Input-sensitive on accept_evidence: flipping None->True flips the
    outcome, so a test claiming readback-true implies accept fails
    (it feeds None and must get UNKNOWN, never ACCEPTED).
    """
    if accept_evidence is None:
        return "UNKNOWN"
    if accept_evidence is True:
        return "ACCEPTED"
    if accept_evidence is False:
        return "NOT_ACCEPTED"
    return "INCONSISTENT"


def timeline_positions_equal(a, b):
    """Unit-honest equality: same-type/same-value only.

    StepRef==StepRef compares (cycle, step); FrameRef==FrameRef compares
    frame; cross-type (step-vs-frame) is always False even for equal
    numerals. Input-sensitive: same-type matches yield True while the
    cross-type analogue yields False, so equating step 13 with frame 13
    fails.
    """
    if isinstance(a, StepRef) and isinstance(b, StepRef):
        return (a.cycle, a.step) == (b.cycle, b.step)
    if isinstance(a, FrameRef) and isinstance(b, FrameRef):
        return a.frame == b.frame
    return False


def is_executable_step(step, max_steps):
    """Executable-range rule mirror (cf. sibling parse_schedule): a step
    fires iff 0 <= step < max_steps. Step == max_steps never fires."""
    if isinstance(step, bool) or not isinstance(step, int):
        return False
    if isinstance(max_steps, bool) or not isinstance(max_steps, int):
        return False
    return 0 <= step < max_steps


# ---------------------------------------------------------------------------
# Vocabulary discipline.
# ---------------------------------------------------------------------------

def conjunction_observed(conds):
    """OBSERVED only on conjunction. None (unobservable link) forces
    UNOBSERVABLE; any exercised-but-undetected False gives NOT_OBSERVED,
    which is windowed non-detection, never a non-occurrence proof."""
    if any(c is None for c in conds):
        return "UNOBSERVABLE"
    if all(c is True for c in conds):
        return "OBSERVED"
    return "NOT_OBSERVED"


def zero_extends_beyond_window(measured_zero, target_within_measured):
    """Window-scoped zero extension: True only for a within-window target.

    measured_zero=True plus target_within_measured=True yields True
    (same-window restatement); any outside-window target yields False,
    as does any non-True measured flag. Input-sensitive on both flags:
    claiming an outside window inherits the measured zero fails.
    """
    if measured_zero is not True:
        return False
    return target_within_measured is True


# ===========================================================================
# Tests
# ===========================================================================

class BetaSilencePerCycleTests(unittest.TestCase):
    """R1: cold AND warm recorded separately, one budget/cell, no summing."""

    def test_canon_cells_each_cycle_zero_observed(self):
        for budget, nontable in CANON_CELLS:
            for cycle in ("cold", "warm"):
                with self.subTest(budget=budget, cycle=cycle):
                    rec = make_silence_cycle(cycle, budget, nontable)
                    verdict = silence_beta_verdict(
                        rec["valid"], rec["complete_lossless"],
                        rec["table_total"], rec["hist"])
                    self.assertEqual(verdict, "ZERO_OBSERVED")
                    self.assertEqual(rec["hist"], [0] * N_SLOTS)
                    self.assertEqual(sum(rec["hist"]), 0)

    def test_canon_transcription_cross_check(self):
        # Oracle-less-mirror guard: the CANON_CELLS tuple must match the
        # independent second literal AND the parsed nontable column of
        # each inline canon-row quote. A single-char typo in any copy
        # breaks this test. Human review vs the wave5/wave6 tables is
        # still the oracle (see module docstring).
        self.assertEqual(dict(CANON_CELLS), CANON_CELLS_XCHECK)
        for budget, nontable in CANON_CELLS:
            with self.subTest(budget=budget):
                self.assertIn(budget, CANON_CELLS_XCHECK)
                self.assertEqual(CANON_CELLS_XCHECK[budget], nontable)
                self.assertEqual(canon_row_nontable(CANON_ROW_QUOTES[budget]), nontable)
        # Spot anchor: a mistranscribed digit must NOT match.
        self.assertNotEqual(canon_row_nontable(CANON_ROW_QUOTES["80M"]), 2759)

    def test_wave9_short_window_out_of_scope(self):
        # Wave9 G/H SHORT-window budgets (10M/1M/2M, no published
        # per-cycle nontable totals) are NOT pinned by CANON_CELLS.
        budgets = {b for b, _ in CANON_CELLS}
        for short in ("10M", "1M", "2M"):
            with self.subTest(budget=short):
                self.assertNotIn(short, budgets)
                self.assertNotIn(short, CANON_CELLS_XCHECK)
                self.assertNotIn(short, CANON_ROW_QUOTES)

    def test_cold_and_warm_are_separate_records(self):
        cold = make_silence_cycle("cold", "640M", 21947)
        warm = make_silence_cycle("warm", "640M", 21947)
        self.assertIsNot(cold, warm)
        self.assertNotEqual(cold["cycle"], warm["cycle"])
        self.assertEqual(
            silence_beta_verdict(True, True, cold["table_total"], cold["hist"]),
            "ZERO_OBSERVED")
        self.assertEqual(
            silence_beta_verdict(True, True, warm["table_total"], warm["hist"]),
            "ZERO_OBSERVED")

    def test_beta_needs_all_four_conjuncts(self):
        good_hist = [0] * N_SLOTS
        self.assertEqual(silence_beta_verdict(True, True, 0, good_hist), "ZERO_OBSERVED")
        # Each single-conjunct failure moves the verdict away from zero.
        self.assertEqual(silence_beta_verdict(False, True, 0, good_hist), "UNOBSERVABLE")
        self.assertEqual(silence_beta_verdict(True, False, 0, good_hist), "UNOBSERVABLE")
        # total=1 against an all-zero hist is a sum mismatch (sum 0 != 1),
        # NOT a consistent-nonzero observation: INCONSISTENT, never TABLE.
        self.assertEqual(silence_beta_verdict(True, True, 1, good_hist), "INCONSISTENT")
        # Consistent-nonzero shape (sum == total > 0) is TABLE_OBSERVED.
        one_hist = [0] * N_SLOTS
        one_hist[0] = 1
        self.assertEqual(silence_beta_verdict(True, True, 1, one_hist), "TABLE_OBSERVED")
        bad_hist = [0] * N_SLOTS
        bad_hist[3] = 1
        self.assertEqual(
            silence_beta_verdict(True, True, 0, bad_hist), "INCONSISTENT")

    def test_hist_length_must_be_81(self):
        self.assertEqual(silence_beta_verdict(True, True, 0, [0] * 80), "INCONSISTENT")
        self.assertEqual(silence_beta_verdict(True, True, 0, [0] * 82), "INCONSISTENT")

    def test_consistent_zero_vs_positive_vs_mismatch(self):
        # Consistent zero: total 0, hist all-zero -> ZERO_OBSERVED.
        self.assertEqual(
            silence_beta_verdict(True, True, 0, [0] * N_SLOTS), "ZERO_OBSERVED")
        # Consistent-nonzero: sum(hist) == total > 0 -> TABLE_OBSERVED.
        for total, hist in ((1, [1] + [0] * 80), (2, [1, 1] + [0] * 79)):
            with self.subTest(total=total):
                self.assertEqual(sum(hist), total)
                self.assertEqual(len(hist), N_SLOTS)
                self.assertEqual(
                    silence_beta_verdict(True, True, total, hist), "TABLE_OBSERVED")
        # Mismatches: sum(hist) != table_total -> INCONSISTENT (never zero,
        # never TABLE_OBSERVED).
        one_hist = [1] + [0] * 80
        mismatch_cases = (
            (1, [0] * N_SLOTS),   # total=1, sum=0
            (0, one_hist),        # total=0, sum=1
            (2, one_hist),        # total=2, sum=1
        )
        for total, hist in mismatch_cases:
            with self.subTest(total=total, histsum=sum(hist)):
                self.assertNotEqual(sum(hist), total)
                self.assertEqual(
                    silence_beta_verdict(True, True, total, list(hist)),
                    "INCONSISTENT")

    def test_table_total_type_strict(self):
        good_hist = [0] * N_SLOTS
        one_hist = [1] + [0] * 80
        # Non-bool non-negative int totals with matching hists adjudicate.
        self.assertEqual(silence_beta_verdict(True, True, 0, good_hist), "ZERO_OBSERVED")
        self.assertEqual(silence_beta_verdict(True, True, 1, one_hist), "TABLE_OBSERVED")
        # Bool totals are rejected even when numerically equal (False == 0,
        # True == 1): the type check precedes the value check.
        for bad_total, hist in ((-1, good_hist), (False, good_hist),
                                (True, one_hist), (0.0, good_hist),
                                (1.0, one_hist), ("0", good_hist),
                                ("1", one_hist), (None, good_hist)):
            with self.subTest(total=repr(bad_total)):
                self.assertEqual(
                    silence_beta_verdict(True, True, bad_total, list(hist)),
                    "INCONSISTENT")

    def test_hist_entry_type_strict(self):
        # Every hist element must be a non-bool non-negative int; a single
        # bad element forces INCONSISTENT even when total == 0.
        bad_hists = (
            ([-1] + [0] * 80, 0),
            ([True] + [0] * 80, 1),
            ([False] * N_SLOTS, 0),
            ([0.0] * N_SLOTS, 0),
            ([1.0] + [0] * 80, 1),
            (["0"] * N_SLOTS, 0),
            ([None] + [0] * 80, 0),
        )
        for hist, total in bad_hists:
            with self.subTest(hist0=repr(hist[0])):
                self.assertEqual(len(hist), N_SLOTS)
                self.assertEqual(
                    silence_beta_verdict(True, True, total, list(hist)),
                    "INCONSISTENT")

    def test_invalid_incomplete_precedence_over_mismatch(self):
        # invalid/incomplete adjudication keeps precedence: even a doubly
        # bad (mismatched/bad-typed) hist+total still yields UNOBSERVABLE.
        bad_hist = ["x"] * 80  # wrong length AND wrong element type
        for valid, complete in ((False, True), (True, False), (False, False),
                                (0, True), (True, 0), (None, True)):
            with self.subTest(valid=repr(valid), complete=repr(complete)):
                self.assertEqual(
                    silence_beta_verdict(valid, complete, "bad", bad_hist),
                    "UNOBSERVABLE")

    def test_no_cross_run_summing(self):
        cold = make_silence_cycle("cold", "320M", 10982)
        warm = make_silence_cycle("warm", "320M", 10982)
        # Summed nontable (21964) is bookkeeping only; feeding it with
        # is_summed=True is REJECTED, never adjudicated.
        self.assertEqual(
            adjudicate_with_sum_guard(True, True, 0, [0] * N_SLOTS, True),
            "REJECTED_SUM")
        self.assertEqual(
            adjudicate_with_sum_guard(True, True, 0, [0] * N_SLOTS, "yes"),
            "INCONSISTENT")
        summed = cold["nontable_total"] + warm["nontable_total"]
        self.assertEqual(summed, 21964)
        # Each cycle keeps its own verdict with is_summed=False.
        for rec in (cold, warm):
            with self.subTest(cycle=rec["cycle"]):
                self.assertEqual(
                    adjudicate_with_sum_guard(True, True, rec["table_total"],
                                              rec["hist"], False),
                    "ZERO_OBSERVED")

    def test_no_run_wait_expectation_on_oss_side(self):
        # The beta rule takes no schedule/RUN-wait input at all.
        sig = inspect.signature(silence_beta_verdict)
        for forbidden in ("schedule", "run_wait", "wait", "input", "run"):
            self.assertNotIn(forbidden, sig.parameters,
                             f"beta verdict must not take {forbidden!r}")
        # Silent baseline ("-" schedule: zero INPUT rows) still adjudicates.
        silent_input_rows = []
        self.assertEqual(silent_input_rows, [])
        self.assertEqual(
            silence_beta_verdict(True, True, 0, [0] * N_SLOTS), "ZERO_OBSERVED")

    def test_silence_never_licenses_run_wait_inference(self):
        # Observing ZERO_OBSERVED must not be read as "OSS waits for RUN":
        # the same-window restatement holds, the outside-window
        # extension does not.
        self.assertTrue(zero_extends_beyond_window(True, True))
        self.assertFalse(zero_extends_beyond_window(True, False))
        self.assertFalse(zero_extends_beyond_window(False, True))
        self.assertEqual(
            silence_beta_verdict(True, True, 0, [0] * N_SLOTS), "ZERO_OBSERVED")


class DrainExactOnceAccountingTests(unittest.TestCase):
    """R2: recorded+dropped == table+nontable, exact-once terminal drain.

    Mechanism analogue (NOT a canon re-observation): the loop-top-only
    path (use_drain=False) DROPS the budget-final nontable arrival (RED
    pinned); the drain fix (use_drain=True) recovers it exactly once
    (GREEN). The TABLE-shaped instance of the same edge is the sibling
    redcard arrival-20; the historical drain-less class was Gen2
    CONDITIONAL_ZERO. Both assertions pass on this mirror; together
    they pin the Gen3 drain edge for silent runs.
    """

    def test_table_predicate_distinguishes_fixture_entries(self):
        # Explicit use of _is_table_entry: the R2 fixture's mid-run
        # landing is a TABLE entry while the terminal stub is not.
        self.assertTrue(_is_table_entry(0xE006))
        self.assertFalse(_is_table_entry(0xE0F3))
        states = silent_run_with_terminal_nontable(8)
        self.assertFalse(_is_table_entry(states[8][0]))

    def test_red_loop_top_only_drops_terminal_arrival(self):
        # RED: without the terminal drain the silent run's final nontable
        # arrival never aggregates -- lossless accounting FAILS there.
        budget = 8
        states = silent_run_with_terminal_nontable(budget)
        agged = silence_arrivals(states, budget, use_drain=False)
        self.assertEqual(agged, [], "RED: loop-top-only drops the terminal step")
        # Accounting on the RED path: 0 recorded, 0 dropped-tracked, but
        # the genuine transfer (table 0 + nontable 1) exists -> identity
        # can only hold if the drop is counted; uncounted drop breaks it.
        self.assertFalse(silence_accounting_holds(
            recorded=0, dropped=0, table_total=0, nontable_total=1))

    def test_green_drain_recovers_terminal_arrival_exactly_once(self):
        # GREEN: with the drain the terminal arrival aggregates once.
        budget = 8
        states = silent_run_with_terminal_nontable(budget)
        agged = silence_arrivals(states, budget, use_drain=True)
        self.assertEqual(agged, [budget])
        self.assertEqual(len(agged), 1, "drain must fire exactly once, never twice")
        # Lossless identity holds on the GREEN path.
        self.assertTrue(silence_accounting_holds(
            recorded=1, dropped=0, table_total=0, nontable_total=1))

    def test_drain_never_duplicates_earlier_arrival(self):
        # A mid-run arrival plus a terminal arrival: each counted once.
        budget = 8
        states = [(0x3000, 255)] * (budget + 1)
        states[2] = (0xE006, 253)  # mid-run table-region landing (watched caller at 1)
        states[1] = (0x3100, 255)
        states[budget] = (0xE0F3, 255)
        states[budget - 1] = (0x3100, 255)
        self.assertTrue(_is_table_entry(states[2][0]))
        agged = silence_arrivals(states, budget, use_drain=True)
        self.assertEqual(sorted(agged), sorted(set(agged)), "no duplicate aggregation")
        self.assertIn(budget, agged)
        self.assertEqual(len([s for s in agged if s == budget]), 1)

    def test_ineligible_final_is_noop(self):
        states = [(0xE010, 255), (0xE011, 255)]  # BIOS->BIOS only
        self.assertEqual(silence_arrivals(states, 1, use_drain=True), [])
        self.assertTrue(silence_accounting_holds(
            recorded=0, dropped=0, table_total=0, nontable_total=0))

    def test_truncation_identity_with_cap(self):
        # Cap-only truncation: recorded(8)+dropped(62) == table(70)+nontable(0).
        self.assertTrue(silence_accounting_holds(8, 62, 70, 0))
        self.assertTrue(silence_accounting_holds(64, 17, 81, 0))
        self.assertFalse(silence_accounting_holds(8, 61, 70, 0))


class LayerSeparationTests(unittest.TestCase):
    """R3: three separated layers (ii conditional on i); dropped is
    cap-truncation, distinct from complete==False."""

    def test_core_trace_lossless_layer(self):
        good = {"lost": 0, "gap_frames": 0, "discontinuity_frames": 0}
        self.assertTrue(core_trace_is_lossless(good))
        for bad in ({"lost": 1, "gap_frames": 0, "discontinuity_frames": 0},
                    {"lost": 0, "gap_frames": 1, "discontinuity_frames": 0},
                    {"lost": 0, "gap_frames": 0, "discontinuity_frames": 2}):
            with self.subTest(bad=bad):
                self.assertFalse(core_trace_is_lossless(bad))

    def test_scsi_measured_exact_layer(self):
        core_ok = True
        self.assertTrue(scsi_is_measured_exact({"status": "MEASURED", "max": 0}, core_ok))
        self.assertTrue(scsi_is_measured_exact({"status": "MEASURED", "max": 24}, core_ok))
        # MEASURED-exact is conditional on a gap-free core window (layer i).
        self.assertFalse(scsi_is_measured_exact({"status": "MEASURED", "max": 0}, False))
        self.assertFalse(scsi_is_measured_exact({"status": "ESTIMATED", "max": 0}, True))
        # A single max value is never promoted beyond its window.
        self.assertFalse(zero_extends_beyond_window(True, False))

    def test_ring_window_limited_layer(self):
        intact = {"capacity": 256, "pushed": 65, "retained": 65, "dropped": 0}
        self.assertTrue(ring_window_accounts(intact))
        overflow = {"capacity": 256, "pushed": 314, "retained": 106, "dropped": 208}
        self.assertTrue(ring_window_accounts(overflow))
        # Retained-window absence is never absence proof (checked by
        # vocabulary tests); the ring only bounds its own window.
        broken = {"capacity": 256, "pushed": 65, "retained": 60, "dropped": 0}
        self.assertFalse(ring_window_accounts(broken))

    def test_layers_are_separated_not_independent_claims(self):
        # Ring overflow does NOT invalidate the other two layers: the
        # core trace stays lossless and the SCSI aggregate stays
        # MEASURED-exact (ii is conditional on i, iii bounds only its
        # own window) while the ring is window-limited.
        trace = {"lost": 0, "gap_frames": 0, "discontinuity_frames": 0}
        scsi = {"status": "MEASURED", "max": 24}
        ring = {"capacity": 256, "pushed": 1500, "retained": 256, "dropped": 1244}
        self.assertTrue(core_trace_is_lossless(trace))
        self.assertTrue(scsi_is_measured_exact(scsi, core_trace_is_lossless(trace)))
        self.assertTrue(ring_window_accounts(ring))

    def test_dropped_is_truncation_not_incompleteness(self):
        # Cap-truncation never flips the honored completeness flag:
        # True stays True for any dropped count, False stays False.
        self.assertTrue(table_complete_survives_truncation(62, True))
        self.assertTrue(table_complete_survives_truncation(0, True))
        self.assertFalse(table_complete_survives_truncation(62, False))
        self.assertFalse(table_complete_survives_truncation(1, False))
        self.assertEqual(table_complete_survives_truncation(5, None), "INCONSISTENT")
        # A genuinely truncated detail window still carries a lossless
        # TABLE verdict (sibling beta rule takes no truncation input).
        self.assertEqual(
            silence_beta_verdict(True, True, 0, [0] * N_SLOTS), "ZERO_OBSERVED")


class InputHonestyTests(unittest.TestCase):
    """R4: issuance->reflection ordering only within one (cycle,step)
    timeline; readback-true never implies accept; step != frame."""

    def test_ordering_only_within_same_cycle_step_timeline(self):
        a = StepRef("cold", 5)
        b = StepRef("cold", 8)
        c = StepRef("warm", 8)
        self.assertTrue(same_timeline(a, b))
        self.assertFalse(same_timeline(a, c))
        self.assertTrue(input_ordering_holds([("cold", 5), ("cold", 8)]))
        # Cross-cycle sequence is never asserted as ordered (returns False).
        self.assertFalse(input_ordering_holds([("cold", 8), ("warm", 1)]))
        # Within-cycle regression is never asserted as ordered.
        self.assertFalse(input_ordering_holds([("cold", 8), ("cold", 5)]))

    def test_readback_true_never_implies_accept(self):
        # RED negative case pinned GREEN: with no link-(d) evidence
        # (the actual genuine state) either readback yields UNKNOWN --
        # never ACCEPTED. The honored path (explicit evidence) shows
        # the function is input-sensitive, not a constant stub.
        self.assertEqual(accept_verdict(True, None), "UNKNOWN")
        self.assertEqual(accept_verdict(False, None), "UNKNOWN")
        self.assertNotEqual(accept_verdict(True, None), "ACCEPTED")
        self.assertEqual(accept_verdict(True, True), "ACCEPTED")
        self.assertEqual(accept_verdict(True, False), "NOT_ACCEPTED")
        self.assertEqual(accept_verdict(False, True), "ACCEPTED")
        # Issuance->reflection within the timeline is the ONLY licensed
        # INPUT claim; (c) guest-read and (d) BIOS-accept stay out.
        events = [("cold", 0)]
        self.assertTrue(input_ordering_holds(events))
        self.assertEqual(accept_verdict(True, None), "UNKNOWN")

    def test_step_indexed_never_equated_with_frame_indexed(self):
        step = StepRef("cold", 13)
        frame = FrameRef(13)
        # Same numeral, different units: never equal, never ordered.
        self.assertNotEqual(step, frame)
        self.assertFalse(timeline_positions_equal(step, frame))
        self.assertFalse(same_timeline(step, frame))
        # Same-type equality is honored (input-sensitive contrast).
        self.assertTrue(timeline_positions_equal(StepRef("cold", 13), StepRef("cold", 13)))
        self.assertTrue(timeline_positions_equal(FrameRef(13), FrameRef(13)))
        self.assertFalse(timeline_positions_equal(StepRef("cold", 13), StepRef("cold", 14)))
        self.assertFalse(timeline_positions_equal(StepRef("cold", 13), StepRef("warm", 13)))
        self.assertFalse(timeline_positions_equal(FrameRef(13), FrameRef(14)))

    def test_frame_numbers_never_reused_as_steps(self):
        # Executable-range anchor (cf. sibling parse_schedule rule
        # 0 <= step < max_steps): fused SHORT-window steps 6 and 40 are
        # executable as STEPS, but never equated with frame f6/f40.
        for n in (6, 40):
            with self.subTest(n=n):
                self.assertTrue(is_executable_step(n, 2000000))
                self.assertFalse(is_executable_step(2000000, 2000000))
                self.assertFalse(timeline_positions_equal(
                    StepRef("cold", n), FrameRef(n)))


class VocabularyDisciplineTests(unittest.TestCase):
    """OBSERVED only on conjunction; NOT_OBSERVED != non-occurrence."""

    def test_observed_only_on_conjunction(self):
        self.assertEqual(conjunction_observed([True, True, True]), "OBSERVED")
        self.assertEqual(conjunction_observed([True, True, False]), "NOT_OBSERVED")
        self.assertEqual(conjunction_observed([True]), "OBSERVED")
        self.assertEqual(conjunction_observed([False]), "NOT_OBSERVED")
        # One true link never suffices for a multi-link stage claim.
        self.assertNotEqual(conjunction_observed([True, False]), "OBSERVED")

    def test_not_observed_is_not_non_occurrence_proof(self):
        status = conjunction_observed([True, False])
        self.assertEqual(status, "NOT_OBSERVED")
        self.assertNotEqual(status, "PROVEN_ABSENT")
        # NOT_OBSERVED licenses no beyond-window absence claim.
        self.assertFalse(zero_extends_beyond_window(True, False))

    def test_unobservable_links_force_unobservable(self):
        self.assertEqual(conjunction_observed([True, None]), "UNOBSERVABLE")
        self.assertEqual(conjunction_observed([None, None]), "UNOBSERVABLE")

    def test_zero_within_window_proves_nothing_outside(self):
        # Same-window restatement holds; outside-window extension never does.
        self.assertTrue(zero_extends_beyond_window(True, True))
        self.assertFalse(zero_extends_beyond_window(True, False))
        self.assertFalse(zero_extends_beyond_window(False, True))
        self.assertFalse(zero_extends_beyond_window(False, False))
        # Per-cycle ZERO_OBSERVED is window-scoped by construction.
        self.assertEqual(
            silence_beta_verdict(True, True, 0, [0] * N_SLOTS), "ZERO_OBSERVED")

    def test_units_never_conflated(self):
        self.assertFalse(timeline_positions_equal(StepRef("cold", 0), FrameRef(0)))
        self.assertNotEqual(StepRef("cold", 20), 20)
        self.assertNotEqual(FrameRef(30), 30)
        # Cycle ids are strings, never step/frame numerals.
        self.assertNotEqual("cold", StepRef("cold", 0))
        self.assertNotEqual("warm", FrameRef(0))


if __name__ == "__main__":
    unittest.main()
