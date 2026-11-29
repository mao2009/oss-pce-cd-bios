"""Host tests for the TABLE-only entry observer (Issue: TABLE API dedicated observation).

Synthetic/model only: no Geargrafx execution, no commercial media, no
reference BIOS, no genuine disassembly. The real-core probe is
tests/integration/geargrafx_table_entry_probe.cpp; this file proves the
TABLE contract on a pure-Python mirror of its decision/aggregation logic
plus static passive/commercial guarantees on the C++ source.

TABLE decision (mirrors the probe, cap-independent):
  in_table = (0xE000 <= pc < 0xE0F3) and ((pc - 0xE000) % 3 == 0)
  slot = (pc - 0xE000) // 3  (0..80)
$E0F3+ is NOT table, misaligned PCs are NOT table, callers outside
$3000-$DFFF are NOT watched. The 81-slot aggregates are never truncated:
detailed APICALL lines are bounded (cap 1..64, default 8) while
table_counts[81] (+jsr/jmp/confirmed per-slot and table/nontable totals)
cover the full run. detector_valid_over_full_range=true + table_total==0
means ZERO_OBSERVED; detector_valid false means UNOBSERVABLE (never zero).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "tests" / "integration" / "geargrafx_table_entry_probe.cpp"

TABLE_BASE = 0xE000
TABLE_END = 0xE0F3  # exclusive: $E000..$E0F2 inclusive
N_SLOTS = 81
PAYLOAD_LO = 0x3000
PAYLOAD_HI = 0xE000  # exclusive


def entry_of(slot):
    return TABLE_BASE + slot * 3


def is_table(pc):
    return isinstance(pc, int) and not isinstance(pc, bool) and TABLE_BASE <= pc < TABLE_END and (pc - TABLE_BASE) % 3 == 0


def slot_of(pc):
    if not is_table(pc):
        raise ValueError(f"pc ${pc:04X} is not a TABLE entry" if isinstance(pc, int) else f"pc {pc!r} is not a TABLE entry")
    return (pc - TABLE_BASE) // 3


def is_watched_caller(prev_pc):
    return isinstance(prev_pc, int) and not isinstance(prev_pc, bool) and PAYLOAD_LO <= prev_pc < PAYLOAD_HI


def classify_transfer(in_table, sp_delta, entry_pc=None, stub_addr=None):
    """Nest/tail-call classifiability mirror: JSR/JMP/INTERRUPT/OTHER (+DIRECT outside table)."""
    if in_table:
        if sp_delta == 2:
            return "JSR"
        if sp_delta == 0:
            return "JMP"
        if sp_delta == 3:
            return "INTERRUPT"
        return "OTHER"
    if stub_addr is not None and entry_pc == stub_addr:
        return "DIRECT"
    if sp_delta == 3 or (type(entry_pc) is int and entry_pc >= 0xFFF0):
        return "IRQ"
    return "OTHER_DIRECT"


def jsr_confirmed(call):
    return (call.get("in_table") is True and call.get("sp_delta") == 2
            and call.get("stack_check") == "MATCH"
            and call.get("return_matches_caller") is True
            and isinstance(call.get("mpr"), list) and len(call["mpr"]) == 8
            and call["mpr"][1] == 0xF8)


def aggregate(events, cap=8):
    """Mirror of the probe: bounded detail + cap-independent TABLE aggregates.

    events: list of dicts {caller_pc, entry_pc, sp_delta, stack_check,
    return_matches_caller, mpr}. Only watched caller->BIOS transfers are
    counted (callers outside $3000-$DFFF or entries below $E000 are ignored,
    exactly like the probe's watch predicate).
    Returns (detail, summary) where summary always covers every watched event.
    """
    if not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= 64:
        raise ValueError("cap must be an int in 1..64")
    table_counts = [0] * N_SLOTS
    jsr_counts = [0] * N_SLOTS
    jmp_counts = [0] * N_SLOTS
    confirmed_counts = [0] * N_SLOTS
    table_total = 0
    nontable_total = 0
    detail = []
    dropped = 0
    for ev in events:
        caller, entry = ev["caller_pc"], ev["entry_pc"]
        if not is_watched_caller(caller):
            continue
        if not (isinstance(entry, int) and not isinstance(entry, bool) and entry >= TABLE_BASE):
            continue
        table = is_table(entry)
        slot = slot_of(entry) if table else 0
        delta = ev["sp_delta"]
        if table:
            table_counts[slot] += 1
            table_total += 1
            if delta == 2:
                jsr_counts[slot] += 1
            if delta == 0:
                jmp_counts[slot] += 1
            if jsr_confirmed({"in_table": True, "sp_delta": delta,
                              "stack_check": ev.get("stack_check"),
                              "return_matches_caller": ev.get("return_matches_caller"),
                              "mpr": ev.get("mpr")}):
                confirmed_counts[slot] += 1
        else:
            nontable_total += 1
        if len(detail) < cap:
            detail.append(dict(ev, in_table=table, slot=slot))
        else:
            dropped += 1
    summary = {"detector_valid_over_full_range": True, "table_complete": True,
               "table_total": table_total, "nontable_total": nontable_total,
               "table_counts": table_counts, "table_jsr_counts": jsr_counts,
               "table_jmp_counts": jmp_counts,
               "table_confirmed_counts": confirmed_counts,
               "apicall_truncated": dropped > 0, "apicall_dropped": dropped}
    return detail, summary


def table_observation_status(detector_valid, table_total):
    """Zero-observed vs unobservable: validity is explicit, never inferred."""
    if detector_valid is not True:
        return "UNOBSERVABLE"
    if table_total == 0:
        return "ZERO_OBSERVED"
    return "TABLE_OBSERVED"


def cold_warm_equal(cold_summary, warm_summary):
    return (cold_summary["table_counts"] == warm_summary["table_counts"]
            and cold_summary["table_total"] == warm_summary["table_total"]
            and cold_summary["nontable_total"] == warm_summary["nontable_total"])


def make_event(caller, slot=None, entry=None, delta=2, match=True, mpr1=0xF8):
    if entry is None:
        entry = entry_of(slot)
    table = is_table(entry)
    mpr = [255, mpr1, 128, 129, 130, 131, 132, 0]
    return {"caller_pc": caller, "entry_pc": entry, "sp_delta": delta,
            "in_table": table, "slot": slot_of(entry) if table else 0,
            "stack_check": "MATCH" if match else "MISMATCH",
            "return_matches_caller": match, "mpr": mpr,
            "caller_a": 0xAA, "caller_x": 0x11, "caller_y": 0x22, "caller_p": 0x24}


class TableDecisionTests(unittest.TestCase):
    def test_all_81_slots_aligned(self):
        for slot in range(81):
            pc = entry_of(slot)
            self.assertTrue(is_table(pc), f"slot {slot} pc ${pc:04X}")
            self.assertEqual(slot_of(pc), slot)

    def test_table_range_boundaries(self):
        self.assertTrue(is_table(0xE000))
        self.assertTrue(is_table(0xE0F0))  # slot 80 entry ($E0F0..$E0F2 is its JMP)
        self.assertFalse(is_table(0xE0F1))  # interior byte of slot-80 JMP, NOT an entry
        self.assertFalse(is_table(0xE0F2))  # interior byte of slot-80 JMP, NOT an entry
        self.assertFalse(is_table(0xE0F3))  # stub region, NOT table
        self.assertFalse(is_table(0xE100))
        self.assertFalse(is_table(0xFFFF))
        self.assertFalse(is_table(0xDFFF))

    def test_misaligned_is_not_table(self):
        for pc in (0xE001, 0xE002, 0xE004, 0xE0F1, 0xE0F0 + 1):
            self.assertFalse(is_table(pc), f"${pc:04X} must not be table")

    def test_non_int_entry_never_table(self):
        for bad in (None, "E000", True, False, 3.5, [0xE000]):
            self.assertFalse(is_table(bad), f"{bad!r} must not be table")

    def test_end_exclusive_false_positive_regression(self):
        # Slot 80 starts at $E0F0 (JMP occupies $E0F0..$E0F2); $E0F3 is outside.
        self.assertEqual(entry_of(80), 0xE0F0)
        self.assertFalse(is_table(entry_of(80) + 1))  # $E0F1 interior byte
        self.assertFalse(is_table(entry_of(80) + 2))  # $E0F2 interior byte
        self.assertFalse(is_table(entry_of(80) + 3))  # $E0F3 stub region

    def test_slot0_is_real_slot_not_placeholder(self):
        self.assertTrue(is_table(0xE000))
        self.assertEqual(slot_of(0xE000), 0)

    def test_caller_watch_range(self):
        self.assertTrue(is_watched_caller(0x3000))
        self.assertTrue(is_watched_caller(0xDFFF))
        self.assertFalse(is_watched_caller(0x2FFF))
        self.assertFalse(is_watched_caller(0xE000))  # BIOS, not payload
        self.assertFalse(is_watched_caller(0xF000))  # loader, not payload

    def test_slot_of_rejects_non_table_fail_closed(self):
        for bad in (0xE001, 0xE0F3, 0xDFFF, None):
            with self.subTest(pc=bad):
                with self.assertRaises(ValueError):
                    slot_of(bad)


class AggregationGuaranteeTests(unittest.TestCase):
    """TABLE events after the first 64 detailed records are still detected."""

    def test_late_table_event_detected_past_cap8(self):
        # 70 TABLE events, cap 8: detail keeps 8, aggregates keep all 70.
        events = [make_event(0x3000 + 2 * i, slot=i % 81) for i in range(70)]
        detail, summary = aggregate(events, cap=8)
        self.assertEqual(len(detail), 8)
        self.assertTrue(summary["apicall_truncated"])
        self.assertEqual(summary["apicall_dropped"], 62)
        self.assertTrue(summary["table_complete"])
        self.assertTrue(summary["detector_valid_over_full_range"])
        self.assertEqual(summary["table_total"], 70)
        self.assertEqual(sum(summary["table_counts"]), 70)
        # The 70th event (index 69, past the cap) is still counted in its slot.
        late_slot = 69 % 81
        self.assertGreaterEqual(summary["table_counts"][late_slot], 1)

    def test_all_81_slots_counted_past_cap64(self):
        # One JSR per slot (81 events), cap 64: detail drops 17, table keeps 81.
        events = [make_event(0x3000 + 2 * s, slot=s) for s in range(81)]
        detail, summary = aggregate(events, cap=64)
        self.assertEqual(len(detail), 64)
        self.assertEqual(summary["apicall_dropped"], 17)
        self.assertEqual(summary["table_total"], 81)
        self.assertEqual(summary["table_counts"], [1] * 81)
        self.assertEqual(summary["table_jsr_counts"], [1] * 81)
        self.assertEqual(summary["table_confirmed_counts"], [1] * 81)
        # Slots 64..80 (after the 64-record window) are individually valid.
        for s in range(64, 81):
            self.assertEqual(summary["table_counts"][s], 1, f"slot {s} lost past cap")

    def test_slot80_last_event_never_lost(self):
        events = [make_event(0x3000 + 2 * i, slot=0x35) for i in range(64)]
        events.append(make_event(0x3400, slot=80))  # 65th event, slot 80
        detail, summary = aggregate(events, cap=64)
        self.assertEqual(len(detail), 64)
        self.assertEqual(summary["apicall_dropped"], 1)
        self.assertEqual(summary["table_total"], 65)
        self.assertEqual(summary["table_counts"][80], 1)
        self.assertEqual(summary["table_counts"][0x35], 64)

    def test_nontable_counted_independently(self):
        events = ([make_event(0x3000 + 2 * i, slot=2) for i in range(5)]
                  + [make_event(0x3100, entry=0xE0F3, delta=0, match=False),  # stub: non-table
                     make_event(0x3110, entry=0xE245, delta=0, match=False)])  # stub: non-table
        detail, summary = aggregate(events, cap=8)
        self.assertEqual(summary["table_total"], 5)
        self.assertEqual(summary["nontable_total"], 2)
        self.assertEqual(sum(summary["table_counts"]), 5)

    def test_unwatched_callers_ignored(self):
        events = [make_event(0xF000, slot=2),  # loader region: not a payload caller
                  make_event(0x2000, slot=3)]  # below PUBLIC range
        detail, summary = aggregate(events, cap=8)
        self.assertEqual(summary["table_total"], 0)
        self.assertEqual(summary["nontable_total"], 0)
        self.assertEqual(len(detail), 0)

    def test_truncation_invariant(self):
        for ncalls, cap in ((7, 8), (8, 8), (9, 8), (65, 64), (81, 64)):
            events = [make_event(0x3000 + 2 * i, slot=0x35) for i in range(ncalls)]
            _, summary = aggregate(events, cap=cap)
            self.assertEqual(summary["apicall_truncated"], summary["apicall_dropped"] > 0)
            self.assertEqual(summary["table_total"], ncalls)  # aggregates unaffected by cap

    def test_zero_vs_nonzero_totals(self):
        _, empty = aggregate([], cap=8)
        self.assertEqual(empty["table_total"], 0)
        self.assertEqual(table_observation_status(True, empty["table_total"]), "ZERO_OBSERVED")
        _, one = aggregate([make_event(0x3000, slot=2)], cap=8)
        self.assertEqual(table_observation_status(True, one["table_total"]), "TABLE_OBSERVED")


class DetectorValidityTests(unittest.TestCase):
    def test_zero_observed_needs_valid_detector(self):
        self.assertEqual(table_observation_status(True, 0), "ZERO_OBSERVED")

    def test_invalid_detector_is_unobservable_never_zero(self):
        for bad_valid in (False, None, 0, 1, "true"):
            self.assertEqual(table_observation_status(bad_valid, 0), "UNOBSERVABLE")
            self.assertEqual(table_observation_status(bad_valid, 5), "UNOBSERVABLE")

    def test_probe_states_validity_explicitly(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("detector_valid_over_full_range", src)
        # RUN carries the same explicit flag (additive, default-true history preserved).
        self.assertGreater(src.count("detector_valid_over_full_range"), 1)
        self.assertIn("table_complete", src)


class NestTailClassificationTests(unittest.TestCase):
    def test_jsr_is_nest(self):
        self.assertEqual(classify_transfer(True, 2), "JSR")

    def test_jmp_is_tail(self):
        self.assertEqual(classify_transfer(True, 0), "JMP")

    def test_interrupt_delta(self):
        self.assertEqual(classify_transfer(True, 3), "INTERRUPT")

    def test_other_delta(self):
        self.assertEqual(classify_transfer(True, 7), "OTHER")

    def test_direct_needs_stub(self):
        self.assertEqual(classify_transfer(False, 0, entry_pc=0xE245, stub_addr=0xE245), "DIRECT")
        self.assertEqual(classify_transfer(False, 0, entry_pc=0x4000, stub_addr=0xE245), "OTHER_DIRECT")

    def test_jsr_confirmed_needs_match_and_mpr1(self):
        self.assertTrue(jsr_confirmed(make_event(0x3000, slot=2)))
        bad = make_event(0x3000, slot=2, match=False)
        self.assertFalse(jsr_confirmed(bad))
        bad_mpr = make_event(0x3000, slot=2, mpr1=0xFF)
        self.assertFalse(jsr_confirmed(bad_mpr))

    def test_per_slot_jsr_jmp_confirmed_split(self):
        events = ([make_event(0x3000, slot=5, delta=2),
                   make_event(0x3010, slot=5, delta=0, match=False),
                   make_event(0x3020, slot=5, delta=2, match=False)])
        _, summary = aggregate(events, cap=8)
        self.assertEqual(summary["table_counts"][5], 3)
        self.assertEqual(summary["table_jsr_counts"][5], 2)
        self.assertEqual(summary["table_jmp_counts"][5], 1)
        self.assertEqual(summary["table_confirmed_counts"][5], 1)


class ColdWarmCompareTests(unittest.TestCase):
    def test_identical_sequences_compare_equal(self):
        events = [make_event(0x3000 + 2 * i, slot=i % 5) for i in range(10)]
        _, cold = aggregate(events, cap=8)
        _, warm = aggregate(events, cap=8)
        self.assertTrue(cold_warm_equal(cold, warm))

    def test_slot_difference_detected(self):
        cold_events = [make_event(0x3000, slot=2)]
        warm_events = [make_event(0x3000, slot=3)]
        _, cold = aggregate(cold_events, cap=8)
        _, warm = aggregate(warm_events, cap=8)
        self.assertFalse(cold_warm_equal(cold, warm))

    def test_nontable_difference_detected(self):
        _, cold = aggregate([make_event(0x3000, slot=2)], cap=8)
        _, warm = aggregate([make_event(0x3000, slot=2),
                             make_event(0x3010, entry=0xE0F3, delta=0, match=False)], cap=8)
        self.assertFalse(cold_warm_equal(cold, warm))


class ProbeSourceGuaranteeTests(unittest.TestCase):
    def test_probe_exists(self):
        self.assertTrue(PROBE.is_file(), "TABLE probe source missing")

    def test_table_predicate_exact(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("kTableBase", src)
        self.assertIn("kTableEnd", src)
        # Arrival-attribution observer names its post-state to_pc (B1 drain
        # refactor); the predicate itself is unchanged.
        self.assertIn("(to_pc - kTableBase) % 3 == 0", src)
        self.assertIn("kNumSlots", src)
        self.assertIn("table_counts", src)
        self.assertIn("table_jsr_counts", src)
        self.assertIn("table_jmp_counts", src)
        self.assertIn("table_confirmed_counts", src)
        self.assertIn("nontable_total", src)
        self.assertIn("TABLE_SUMMARY", src)

    def test_81_slot_individual_counters(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("81", src)
        # Per-slot arrays are indexed by slot and emitted as 81-element lists.
        self.assertIn("kNumSlots", src)
        self.assertIn("table_counts[slot]++", src)

    def test_aggregation_before_cap_check(self):
        src = PROBE.read_text(encoding="utf-8")
        # Cap-independent aggregation must dominate the detail-cap branch:
        # the aggregate increment precedes the per-transfer detail-cap test.
        self.assertLess(src.index("table_counts[slot]++;"),
                        src.index("(unsigned)api_calls >= max_apicalls"))

    def test_no_guest_writes(self):
        src = PROBE.read_text(encoding="utf-8")
        for forbidden in ("Memory::Write", "SetValue", "->Write(", "PutValue", "SetMpr"):
            self.assertNotIn(forbidden, src, f"probe must not write guest state: {forbidden}")
        import re
        self.assertIsNone(re.search(r"wram\[[^\]]*\]\s*=(?!=)", src),
                          "probe must not write WRAM element")
        self.assertIn("GetWorkingRAM()", src)
        self.assertIn("GetMpr", src)

    def test_no_guest_bytes_in_table_or_apicall(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("APICALL", src)
        self.assertIn("TABLE_SUMMARY", src)
        apicall = src[src.index('std::printf("APICALL'):]
        apicall = apicall[:apicall.index("for (int i = 0; i < 8", 0)]
        for forbidden in ("buffer_hex", "result_hex", "buffer_head_hex", "hex(",
                          "stack_b0", "stack_b1", "stack_word"):
            self.assertNotIn(forbidden, apicall, f"APICALL must be byte-free: {forbidden}")
        table = src[src.index('std::printf("TABLE_SUMMARY'):]
        table = table[:table.index("regs(\"RUN\"")]
        for forbidden in ("buffer_hex", "result_hex", "buffer_head_hex", "hex(",
                          "stack_b0", "stack_b1", "stack_word"):
            self.assertNotIn(forbidden, table, f"TABLE_SUMMARY must be counts-only: {forbidden}")
        self.assertIn("table_counts", table)
        self.assertIn("nontable_total", table)

    def test_commercial_mode_gates_dumps(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn('"commercial"', src)
        self.assertIn("if (!commercial)", src)
        # Commercial RUN carries counts/booleans only; dumps are synthetic-only.
        self.assertIn('if (!commercial) { hex("result_hex"', src)

    def test_fail_closed_args(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("capval < 1 || capval > 64", src)
        self.assertIn("return 2;", src)
        self.assertIn("halt_confirmation_required", src)

    def test_permitted_fields_present(self):
        # Entry/return observation: regs/flags/SP/MPR + return booleans.
        src = PROBE.read_text(encoding="utf-8")
        for field in ("caller_a", "caller_x", "caller_y", "caller_p",
                      "sp_before", "sp_after", "sp_delta", "stack_check",
                      "return_matches_caller", "idr", "irr", '\\"mpr\\"'):
            self.assertIn(field, src, f"permitted observation field missing: {field}")


def simulate_watch(states, budget, drain):
    """Faithful mirror of the probe step loop (arrival attribution).

    states[k] = (pc, sp) after k executed instructions; states[0] is the
    cycle-entry state (prev init). The loop-top at step k aggregates the
    landed transition states[k-1] -> states[k] iff the caller is a logical
    WRAM payload address and the entry is in the BIOS region. With
    drain=True the exit drain additionally aggregates states[budget-1] ->
    states[budget] exactly once (arrival_step == budget is fresh: loop tops
    ran with strictly smaller steps).
    Returns the sorted list of aggregated arrival steps.
    """
    agged = []
    step = 0
    prev_pc, prev_sp = states[0]
    while step < budget:
        pc, sp = states[step]
        if step > 0 and is_watched_caller(prev_pc) and pc >= TABLE_BASE:
            agged.append(step)
        prev_pc, prev_sp = pc, sp
        step += 1
    if drain:
        pc, sp = states[step]
        if step > 0 and is_watched_caller(prev_pc) and pc >= TABLE_BASE:
            agged.append(step)
    return agged


def redcard_states(total_steps):
    """Deterministic fixture shape: single WRAM->TABLE transfer landing at
    step 20 (cold; warm lands at 21 with the same shape shifted by one), then
    a BIOS self-loop. Mirrors /tmp redcard evidence (HuCard, no CD timing)."""
    states = [(0xE010, 255)] * (total_steps + 1)
    states[19] = (0x3000, 255)   # pre-execution state of the JSR
    for k in range(20, total_steps + 1):
        states[k] = (0xE006 if k == 20 else 0x3003, 253 if k >= 20 else 255)
    return states


class LoopDrainTests(unittest.TestCase):
    """B1: the budget-final instruction's transition is aggregated exactly
    once with the drain, never without it, never twice."""

    def test_budget1_transfer_dropped_without_drain_counted_with_drain(self):
        # Literal budget=1 TABLE JSR analogue: the only executed instruction
        # is the payload->TABLE transfer; loop tops never see it land.
        states = [(0x3000, 255), (0xE006, 253)]
        self.assertEqual(simulate_watch(states, 1, drain=False), [])
        self.assertEqual(simulate_watch(states, 1, drain=True), [1])

    def test_redcard_cold_arrival20(self):
        states = redcard_states(26)
        self.assertEqual(simulate_watch(states, 19, drain=False), [])
        self.assertEqual(simulate_watch(states, 19, drain=True), [])
        self.assertEqual(simulate_watch(states, 20, drain=False), [])
        self.assertEqual(simulate_watch(states, 20, drain=True), [20])
        self.assertEqual(simulate_watch(states, 21, drain=False), [20])
        self.assertEqual(simulate_watch(states, 21, drain=True), [20])
        self.assertEqual(simulate_watch(states, 26, drain=False), [20])
        self.assertEqual(simulate_watch(states, 26, drain=True), [20])

    def test_drain_never_duplicates(self):
        # Arrival already aggregated at a loop top is never re-aggregated:
        # the drain arrival step is always fresh.
        for budget in (21, 22, 26, 64):
            with self.subTest(budget=budget):
                states = redcard_states(budget)
                self.assertEqual(simulate_watch(states, budget, drain=True), [20])

    def test_drain_halt_self_transition_is_noop(self):
        # Halt-confirm exit drains a halt->halt transition: ineligible, no-op.
        states = redcard_states(30)
        states[30] = states[29]  # pending transition is self-loop, not payload->BIOS
        self.assertEqual(simulate_watch(states, 30, drain=True), [20])

    def test_drain_ineligible_final_is_noop(self):
        states = [(0xE010, 255), (0xE011, 255)]  # BIOS->BIOS only
        self.assertEqual(simulate_watch(states, 1, drain=True), [])


class DrainSourceTests(unittest.TestCase):
    """B1 structural guarantees in the probe source."""

    def test_observe_transition_helper_present(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("observe_transition", src)
        self.assertIn("arrival_step <= 0", src)

    def test_loop_top_delegates_to_helper(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("observe_transition(step, prev_pc, pc, prev_sp, cur_sp);", src)

    def test_exit_drain_called_exactly_once(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertEqual(src.count("observe_transition(step, prev_pc, final_pc, prev_sp, final_sp);"), 1)
        # The drain sits after the step loop and before the RUN emission.
        self.assertLess(src.index("while (step < max_steps)"),
                        src.index("observe_transition(step, prev_pc, final_pc"))
        self.assertLess(src.index("observe_transition(step, prev_pc, final_pc"),
                        src.index('regs("RUN"'))

    def test_no_extra_guest_instruction(self):
        # Exactly two executed-step sites: the cold pre-stepping check and the
        # loop body. The drain is a pure state re-read (GetValue/GetState).
        src = PROBE.read_text(encoding="utf-8")
        self.assertEqual(src.count("one_instruction();"), 2)

    def test_aggregation_still_before_cap_check(self):
        # Refactor must preserve: cap-independent aggregation dominates detail.
        src = PROBE.read_text(encoding="utf-8")
        self.assertLess(src.index("table_counts[slot]++;"),
                        src.index("(unsigned)api_calls >= max_apicalls"))


class ValidityHonestyTests(unittest.TestCase):
    """B2: validity is honestly derived, defined, and ranged."""

    def test_cap_validity_follows_stepping(self):
        src = PROBE.read_text(encoding="utf-8")
        cap = src[src.index('std::printf("CAP'):src.index('if (!stepping) return 6;')]
        self.assertIn('detector_valid_over_full_range\\":%s', cap)
        self.assertIn('stepping ? "true" : "false"', cap)
        # Never an unconditional true on the CAP path.
        self.assertNotIn('detector_valid_over_full_range\\":true', cap)

    def test_no_hardcoded_true_validity_flag(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertNotIn('detector_valid_over_full_range\\":true', src)
        self.assertNotIn('table_complete\\":true', src)

    def test_run_and_summary_derive_validity(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn("observation_valid = stepping", src)
        self.assertGreater(src.count('observation_valid ? "true" : "false"'), 2)

    def test_detection_range_documented(self):
        src = PROBE.read_text(encoding="utf-8")
        for token in ("[$3000, $E000)", "$E000 + 3k", "NOT game-boot completion",
                      "UNOBSERVABLE, never zero", "MUST NOT be conflated"):
            self.assertIn(token, src, f"validity documentation token missing: {token}")

    def test_budget_stop_distinct_from_detail_truncation(self):
        src = PROBE.read_text(encoding="utf-8")
        self.assertIn('"budget"', src)
        self.assertIn("apicall_truncated", src)
        # RUN still carries both the stop reason and the trace flags.
        run = src[src.index('regs("RUN"'):src.index('return 0;')]
        self.assertIn('\\"reason\\"', run)
        self.assertIn('halt_confirmed', run)


def run_observation_status(detector_valid, table_complete, table_total):
    """Adjudicated (beta) executable form of the documented consumer rule:
    ZERO_OBSERVED iff detector_valid==True AND table_complete==True AND
    table_total==0; TABLE_OBSERVED iff the flags hold and table_total>0.
    Halt-confirmation, stop reason, and detail-cap truncation are deliberately
    NOT inputs: aggregation precedes the cap and is lossless over the executed
    range (drained final step included), so genuine budget-stopped, truncated
    runs still carry a complete TABLE verdict. Only detector-invalid runs are
    UNOBSERVABLE, never zero."""
    if detector_valid is not True or table_complete is not True:
        return "UNOBSERVABLE"
    return "ZERO_OBSERVED" if table_total == 0 else "TABLE_OBSERVED"


def detail_distributions_usable(truncated):
    """Separate guard for per-transfer DETAIL distributions (slot / SP-delta /
    order / entry regs beyond the recorded window): usable only with an
    untruncated detail window. Totals never need this guard."""
    return truncated is False


class RunVerdictTests(unittest.TestCase):
    """B2 beta: ZERO_OBSERVED needs only (valid, complete, total 0) -- halt,
    stop reason, and detail truncation do not move the TABLE verdict."""

    def test_zero_observed_on_flags_and_zero_total(self):
        self.assertEqual(run_observation_status(True, True, 0), "ZERO_OBSERVED")
        self.assertEqual(run_observation_status(True, True, 5), "TABLE_OBSERVED")

    def test_zero_observed_ignores_stop_and_truncation(self):
        # Genuine shape: budget-stopped, detail-truncated, never halted --
        # the TABLE totals are still lossless, so zero is still zero.
        # (halt/reason/truncation are not inputs to the beta rule at all.)
        self.assertEqual(run_observation_status(True, True, 0), "ZERO_OBSERVED")

    def test_truncated_totals_still_verdict(self):
        # Detail-cap truncation hides per-transfer detail, never TABLE counts.
        self.assertEqual(run_observation_status(True, True, 0), "ZERO_OBSERVED")
        self.assertEqual(run_observation_status(True, True, 7), "TABLE_OBSERVED")

    def test_budget_stop_totals_still_verdict(self):
        self.assertEqual(run_observation_status(True, True, 0), "ZERO_OBSERVED")
        self.assertEqual(run_observation_status(True, True, 3), "TABLE_OBSERVED")

    def test_invalid_detector_never_zero(self):
        for bad in (False, None, 0, 1, "true"):
            with self.subTest(detector=bad):
                self.assertEqual(run_observation_status(bad, True, 0), "UNOBSERVABLE")
                self.assertEqual(run_observation_status(bad, True, 9), "UNOBSERVABLE")

    def test_incomplete_table_never_zero(self):
        self.assertEqual(run_observation_status(True, False, 0), "UNOBSERVABLE")
        self.assertEqual(run_observation_status(True, False, 4), "UNOBSERVABLE")


class DetailDistributionGuardTests(unittest.TestCase):
    """What stays forbidden: detail DISTRIBUTIONS beyond the recorded window
    require an untruncated detail window, even though totals do not."""

    def test_distributions_usable_only_when_untruncated(self):
        self.assertTrue(detail_distributions_usable(False))
        self.assertFalse(detail_distributions_usable(True))

    def test_distributions_guard_independent_of_totals(self):
        # Totals verdict and detail usability are orthogonal axes.
        self.assertEqual(run_observation_status(True, True, 0), "ZERO_OBSERVED")
        self.assertFalse(detail_distributions_usable(True))


if __name__ == "__main__":
    unittest.main()
