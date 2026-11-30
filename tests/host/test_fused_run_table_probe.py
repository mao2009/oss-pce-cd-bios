"""Host tests for the fused RUN-schedule + TABLE observer (Issue #913).

Synthetic/model only: no Geargrafx execution, no commercial media, no
reference BIOS, no genuine disassembly. The real-core probe is
tests/integration/geargrafx_fused_run_table_probe.cpp (copied verbatim from
the Wave5 Agent E artifact); this file proves the fused contract on a
pure-Python mirror of its TABLE decision/aggregation and finite RUN-schedule
parsing, plus static passive/commercial guarantees on the C++ source.

Fused contract (additive over the Gen3 TABLE probe):
  * Gen3 TABLE decision/aggregation verbatim (cap-independent, exact-once
    terminal drain), per (cycle, step) timeline, cold/warm separation.
  * Finite step-indexed RUN schedule (default "-"): events applied at the top
    of the stepped-instruction loop via the public controller API
    (KeyPressed/KeyReleased + IsKeyPressed readback on the same INPUT line).
    Step indices are NOT frames; no frame-indexed mapping is claimed and no
    same-run causality proof is licensed by this probe alone.
  * Malformed schedules fail closed (rc 2) before any guest execution.
  * Commercial mode emits structural values only (no RAM dumps, no hex).
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "tests" / "integration" / "geargrafx_fused_run_table_probe.cpp"
GEN3 = ROOT / "tests" / "integration" / "geargrafx_table_entry_probe.cpp"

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


def parse_schedule(text, max_steps):
    """Faithful mirror of the probe's parse_schedule (step-indexed, fail-closed).

    Returns a list of (step, action) or None when the C++ returns false
    (caller exits rc 2 before any guest execution). Mirrors the C++
    exactly, including: "-" (or None) means no events; the empty string
    fails closed (rc 2); the 512-char and 64-event ceilings; steps bound to
    the EXECUTABLE range 0..max_steps-1 (step == max_steps never fires and
    is rejected; step == 0 fires at the first loop top); actions limited to
    lowercase 'p'/'r'; ASCII-decimal digits only (no sign, no whitespace,
    no Unicode digits, no empty step); no leading/trailing/double commas;
    overflow fail-closed (any numeric prefix >= max_steps rejects, plus a
    10-digit ceiling). Duplicate/out-of-order contract: events fire in
    loop-step order, not input order; same-step duplicates fire in input
    order (no sorting, no dedup).
    """
    if text is None or text == "-":
        return []
    if text == "":
        return None
    if len(text) > 512:
        return None
    events = []
    parts = text.split(",")
    # The C++ rejects a trailing comma (after consuming the separator it
    # lands on NUL and returns false), so an empty part -- trailing,
    # leading, or interior -- fails closed below.
    for part in parts:
        if len(part) == 0:
            return None
        if len(part) < 2 or part[-1] not in ("p", "r"):
            return None
        digits = part[:-1]
        if len(digits) == 0:
            return None
        # Strict ASCII decimal: reject sign/whitespace/Unicode digits.
        # str.isdigit() would accept Unicode digits; check '0'-'9' instead.
        for ch in digits:
            if not ("0" <= ch <= "9"):
                return None
        if len(digits) > 10:
            return None
        step = int(digits)
        # Executable range 0..max_steps-1 (C++ rejects any prefix >= max_steps).
        if step < 0 or step >= max_steps:
            return None
        events.append((step, part[-1]))
        if len(events) > 64:
            return None
    return events


def schedule_completion(events, fired_steps):
    """Mirror of the probe's per-cycle issue tracking (R1-1).

    events: parsed schedule list; fired_steps: steps the loop actually
    reached (0..run_steps-1, or fewer on early-halt break). Returns
    (issued, unissued, complete) with complete true iff every event fired.
    TABLE completeness is independent: unissued events never invalidate
    acquired TABLE aggregates.
    """
    fired = set(fired_steps)
    # Same-step duplicates each count (input order preserved in the probe).
    issued = sum(1 for (step, _) in events if step in fired)
    unissued = len(events) - issued
    return issued, unissued, (unissued == 0)


class FusedTableDecisionTests(unittest.TestCase):
    """Gen3 TABLE decision verbatim: the fused probe reuses it unchanged."""

    def test_all_81_slots_aligned(self):
        for slot in range(81):
            pc = entry_of(slot)
            self.assertTrue(is_table(pc), f"slot {slot} pc ${pc:04X}")
            self.assertEqual(slot_of(pc), slot)

    def test_table_range_boundaries(self):
        self.assertTrue(is_table(0xE000))
        self.assertTrue(is_table(0xE0F0))
        self.assertFalse(is_table(0xE0F1))
        self.assertFalse(is_table(0xE0F2))
        self.assertFalse(is_table(0xE0F3))
        self.assertFalse(is_table(0xDFFF))

    def test_misaligned_is_not_table(self):
        for pc in (0xE001, 0xE002, 0xE004, 0xE0F1):
            self.assertFalse(is_table(pc), f"${pc:04X} must not be table")

    def test_caller_watch_range(self):
        self.assertTrue(is_watched_caller(0x3000))
        self.assertTrue(is_watched_caller(0xDFFF))
        self.assertFalse(is_watched_caller(0x2FFF))
        self.assertFalse(is_watched_caller(0xE000))
        self.assertFalse(is_watched_caller(0xF000))


class FusedAggregationTests(unittest.TestCase):
    """Cap-independent aggregation + exact-once drain, mirrored from Gen3."""

    def aggregate(self, transfers, cap=8):
        counts = [0] * N_SLOTS
        jsr = [0] * N_SLOTS
        jmp = [0] * N_SLOTS
        table_total = 0
        nontotal = 0
        detail = []
        dropped = 0
        for caller, entry, delta in transfers:
            if not is_watched_caller(caller):
                continue
            if not (isinstance(entry, int) and entry >= TABLE_BASE):
                continue
            if is_table(entry):
                slot = slot_of(entry)
                counts[slot] += 1
                table_total += 1
                if delta == 2:
                    jsr[slot] += 1
                if delta == 0:
                    jmp[slot] += 1
            else:
                nontotal += 1
            if len(detail) < cap:
                detail.append((caller, entry, delta))
            else:
                dropped += 1
        return detail, (counts, jsr, jmp, table_total, nontotal, dropped)

    def test_late_table_event_detected_past_cap(self):
        transfers = [(0x3000 + 2 * i, entry_of(i % 81), 2) for i in range(70)]
        detail, (counts, _, _, total, _, dropped) = self.aggregate(transfers, cap=8)
        self.assertEqual(len(detail), 8)
        self.assertEqual(dropped, 62)
        self.assertEqual(total, 70)
        self.assertEqual(sum(counts), 70)

    def test_drain_exact_once_never_twice(self):
        # Arrival-attribution shape: landed transitions aggregate at loop tops;
        # the budget-final transition drains exactly once (fresh arrival step).
        def simulate(states, budget, drain):
            agged = []
            step = 0
            prev_pc, _ = states[0]
            while step < budget:
                pc, _ = states[step]
                if step > 0 and is_watched_caller(prev_pc) and pc >= TABLE_BASE:
                    agged.append(step)
                prev_pc, _ = pc, states[step][1]
                step += 1
            if drain:
                pc, _ = states[step]
                if step > 0 and is_watched_caller(prev_pc) and pc >= TABLE_BASE:
                    agged.append(step)
            return agged

        states = [(0x3000, 255), (0xE006, 253)]
        self.assertEqual(simulate(states, 1, drain=False), [])
        self.assertEqual(simulate(states, 1, drain=True), [1])


class ScheduleParseTests(unittest.TestCase):
    """Finite step-indexed schedule: parsed once, malformed fails closed."""

    def test_default_minus_means_no_events(self):
        self.assertEqual(parse_schedule("-", 1000), [])
        self.assertEqual(parse_schedule(None, 1000), [])

    def test_basic_press_release(self):
        self.assertEqual(parse_schedule("0p,2r", 1000), [(0, "p"), (2, "r")])

    def test_single_event(self):
        self.assertEqual(parse_schedule("0p", 1000), [(0, "p")])
        self.assertEqual(parse_schedule("1p", 1000), [(1, "p")])

    def test_empty_string_rejected(self):
        # C++ ground truth: while(*p) exits immediately on "" and returns
        # false (rc 2 before any guest execution; real-core F-06 0-byte log).
        self.assertIsNone(parse_schedule("", 1000))

    def test_trailing_comma_rejected(self):
        # C++ ground truth: after consuming the separator the parser lands
        # on NUL and returns false (rc 2; real-core F-06 0-byte log).
        self.assertIsNone(parse_schedule("1p,", 1000))
        self.assertIsNone(parse_schedule("0p,2r,", 1000))

    def test_leading_and_double_comma_rejected(self):
        self.assertIsNone(parse_schedule(",0p", 1000))
        self.assertIsNone(parse_schedule("0p,,2r", 1000))
        self.assertIsNone(parse_schedule(",", 1000))

    def test_step_zero_accepted_executable(self):
        # Step 0 fires at the first loop top (while(step<max_steps) from 0).
        self.assertEqual(parse_schedule("0p", 10), [(0, "p")])
        self.assertEqual(parse_schedule("0p,0r", 10), [(0, "p"), (0, "r")])

    def test_step_over_max_rejected(self):
        self.assertIsNone(parse_schedule("1001p", 1000))
        # R1-1: step == max_steps never fires (loop is step < max_steps),
        # so the valid range equals the executable range 0..max_steps-1.
        self.assertIsNone(parse_schedule("10p", 10))
        self.assertIsNone(parse_schedule("1000p", 1000))
        self.assertIsNone(parse_schedule("1p", 1))

    def test_bad_action_rejected(self):
        for bad in ("10x", "10", "p", "10p,20x", "10P"):
            with self.subTest(text=bad):
                self.assertIsNone(parse_schedule(bad, 1000))

    def test_non_numeric_rejected(self):
        self.assertIsNone(parse_schedule("absp", 1000))

    def test_sign_whitespace_rejected(self):
        # R1-2: strict ASCII decimal -- strtol leniency (sign/leading space)
        # is rejected by both C++ and mirror.
        for bad in ("+1p", "-1p", " 1p", "1p ", "1 p", "\t0p", "0p\n",
                    " 0p,2r", "0p, 2r"):
            with self.subTest(text=bad):
                self.assertIsNone(parse_schedule(bad, 1000))

    def test_unicode_digits_rejected(self):
        # R1-2: Python isdigit() accepts Unicode digits; the strict mirror
        # (and C++) accepts ASCII '0'-'9' only.
        self.assertIsNone(parse_schedule("\u0661p", 1000))
        self.assertIsNone(parse_schedule("\u00b2p", 1000))
        self.assertIsNone(parse_schedule("\uff11p", 1000))

    def test_overflow_fail_closed(self):
        # R1-2: huge numerals fail closed (C++ rejects any prefix >= max).
        self.assertIsNone(parse_schedule("99999999999999999999p", 1000))
        self.assertIsNone(parse_schedule("12345678901p", 1000))
        self.assertIsNone(parse_schedule("1000000000000p", 2000000000))

    def test_duplicate_and_out_of_order_contract(self):
        # R1-2: no sorting, no dedup -- duplicates preserved in input order,
        # out-of-order steps preserved as written (probe fires in loop order).
        self.assertEqual(parse_schedule("5p,5r", 10), [(5, "p"), (5, "r")])
        self.assertEqual(parse_schedule("8p,2r", 10), [(8, "p"), (2, "r")])

    def test_over_64_events_rejected(self):
        text = ",".join(f"{i}p" for i in range(65))
        self.assertIsNone(parse_schedule(text, 1000))
        ok = ",".join(f"{i}p" for i in range(64))
        self.assertEqual(len(parse_schedule(ok, 1000)), 64)

    def test_over_512_chars_rejected(self):
        self.assertIsNone(parse_schedule("1p," * 200, 1000000))

    def test_boundary_last_executable_step_accepted(self):
        # Last executable step (max_steps-1) fires; max_steps itself rejects.
        self.assertEqual(parse_schedule("999p", 1000), [(999, "p")])
        self.assertEqual(parse_schedule("9p", 10), [(9, "p")])
        self.assertEqual(parse_schedule("0p", 1), [(0, "p")])


class ScheduleCompletionTests(unittest.TestCase):
    """R1-1: issued-vs-unissued + schedule completion per cycle."""

    def test_full_run_complete(self):
        from tests.host.test_fused_run_table_probe import schedule_completion
        issued, unissued, complete = schedule_completion([(0, "p"), (9, "r")], range(10))
        self.assertEqual((issued, unissued, complete), (2, 0, True))

    def test_early_halt_unissued(self):
        from tests.host.test_fused_run_table_probe import schedule_completion
        # Halt break at step 5 leaves the step-9 event unfired: TABLE stays
        # complete but the RUN schedule does not count as completed.
        issued, unissued, complete = schedule_completion([(0, "p"), (9, "r")], range(5))
        self.assertEqual((issued, unissued, complete), (1, 1, False))

    def test_empty_schedule_complete(self):
        from tests.host.test_fused_run_table_probe import schedule_completion
        self.assertEqual(schedule_completion([], range(10)), (0, 0, True))


class FusedSourceContractTests(unittest.TestCase):
    """Static contract on the fused C++ source (Issue #913 requirements)."""

    @classmethod
    def setUpClass(cls):
        cls.src = PROBE.read_text(encoding="utf-8")

    def test_probe_file_present_alongside_gen3(self):
        self.assertTrue(PROBE.is_file())
        self.assertTrue(GEN3.is_file())

    def test_gen3_table_blocks_verbatim(self):
        # TABLE predicate, per-slot counters, and totals identical to Gen3.
        gen3 = GEN3.read_text(encoding="utf-8")
        for token in ("(to_pc - kTableBase) % 3 == 0",
                      "table_counts[slot]++;",
                      "table_total++;",
                      "nontable_total++;",
                      "observe_transition(step, prev_pc, pc, prev_sp, cur_sp);",
                      "observe_transition(step, prev_pc, final_pc, prev_sp, final_sp);"):
            with self.subTest(token=token):
                self.assertIn(token, self.src)
                self.assertIn(token, gen3)

    def test_exact_once_drain_structure(self):
        self.assertEqual(self.src.count("observe_transition(step, prev_pc, final_pc, prev_sp, final_sp);"), 1)
        self.assertEqual(self.src.count("one_instruction();"), 2)
        self.assertLess(self.src.index("while (step < max_steps)"),
                        self.src.index("observe_transition(step, prev_pc, final_pc"))
        self.assertLess(self.src.index("observe_transition(step, prev_pc, final_pc"),
                        self.src.index('regs("RUN"'))
        self.assertLess(self.src.index("table_counts[slot]++;"),
                        self.src.index("(unsigned)api_calls >= max_apicalls"))

    def test_schedule_argv_finite_fail_closed(self):
        self.assertIn("if (argc != 6 && argc != 7 && argc != 8) return 2;", self.src)
        self.assertIn("acc >= (long long)max_steps", self.src)
        self.assertIn("events->size() > 64", self.src)
        self.assertIn("size() > 512", self.src)
        self.assertIn('if (!parse_schedule(schedarg, max_steps, &schedule)) return 2;', self.src)
        self.assertIn('const char* schedarg = (argc >= 8) ? argv[7] : "-";', self.src)

    def test_public_api_only_for_input(self):
        self.assertIn("core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN)", self.src)
        self.assertIn("core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN)", self.src)
        self.assertIn("IsKeyPressed(GG_CONTROLLER_1, GG_KEY_RUN)", self.src)
        # No other guest-writing calls: passive state reads only.
        for forbidden in ("SetValue", "->Write(", ".Write(", "SetMPR", "SetPC",
                          "SetMa", "fopen", "getenv", "system("):
            self.assertNotIn(forbidden, self.src, f"probe must not contain {forbidden}")

    def test_input_lines_on_same_timeline(self):
        self.assertIn('std::printf("INPUT', self.src)
        self.assertIn('\\"cycle\\":\\"%s\\",\\"step\\":%ld', self.src)
        self.assertIn('\\"action\\":', self.src)
        self.assertIn('\\"run_pressed\\":', self.src)
        # INPUT lines are structural: no hex dumps on the INPUT path.
        start = self.src.index('std::printf("INPUT')
        end = self.src.index(";", start)
        block = self.src[start:end]
        self.assertNotIn("%02x", block)
        self.assertNotIn('hex("', block)

    def test_per_cycle_input_init(self):
        # Released baseline re-applied inside run_once (both cycles), silent.
        self.assertEqual(self.src.count("core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);"), 2)

    def test_arrival_before_input_order(self):
        # R1-3: same-step TABLE aggregation must precede the INPUT line so
        # output order matches arrival order (landed transition before input).
        obs = self.src.index("observe_transition(step, prev_pc, pc, prev_sp, cur_sp);")
        inp = self.src.index('std::printf("INPUT')
        self.assertLess(obs, inp)
        self.assertIn("Arrival-before-input", self.src)

    def test_schedule_completion_tracked_independently(self):
        # R1-1: per-cycle issued/unissued + schedule_complete on RUN,
        # independent of table_complete (TABLE_SUMMARY carries no schedule).
        self.assertIn("schedule_issued", self.src)
        self.assertIn("schedule_unissued", self.src)
        self.assertIn("schedule_complete", self.src)
        table = self.src[self.src.index('std::printf("TABLE_SUMMARY'):]
        table = table[:table.index('regs("RUN"')]
        self.assertNotIn("schedule_issued", table)
        self.assertNotIn("schedule_complete", table)

    def test_cold_warm_separation(self):
        self.assertIn("run_once(false);", self.src)
        self.assertIn("core.ResetMedia(true);", self.src)
        self.assertIn("run_once(true);", self.src)
        self.assertLess(self.src.index("run_once(false);"),
                        self.src.index("core.ResetMedia(true);"))
        self.assertLess(self.src.index("core.ResetMedia(true);"),
                        self.src.index("run_once(true);"))

    def test_cap_carries_fused_keys(self):
        for key in ('\\"input_plane\\":true', '\\"schedule\\":',
                    '\\"schedule_events\\":', '\\"timeline\\":\\"cycle+step\\"',
                    '\\"table_probe_compat\\":\\"gen3-schedule-minus\\"'):
            self.assertIn(key, self.src, f"CAP key missing: {key}")

    def test_gen3_compat_claim(self):
        self.assertIn("gen3-schedule-minus", self.src)

    def test_commercial_structural_output_only(self):
        self.assertIn('"commercial"', self.src)
        self.assertIn('if (!commercial) { hex("result_hex"', self.src)
        table = self.src[self.src.index('std::printf("TABLE_SUMMARY'):]
        table = table[:table.index('regs("RUN"')]
        for forbidden in ("buffer_hex", "result_hex", "buffer_head_hex", "hex("):
            self.assertNotIn(forbidden, table, f"TABLE_SUMMARY must be counts-only: {forbidden}")

    def test_step_indexed_honesty_no_frame_mapping(self):
        self.assertIn("NOT frame-indexed", self.src)
        self.assertIn("step indices are NOT frames", self.src)

    def test_no_same_run_causality_claim(self):
        self.assertIn("never a same-run arrival proof", self.src)
        self.assertIn("reference-only", self.src)

    def test_gates_and_allow_deny_untouched(self):
        # The probe adds no ALLOW/DENY vocabulary and touches no gate logic.
        for token in ("ALLOWED", "DENIED", "ALLOW", "release_gate", "abi_verified"):
            self.assertNotIn(token, self.src, f"gate vocabulary must not appear: {token}")


if __name__ == "__main__":
    unittest.main()
