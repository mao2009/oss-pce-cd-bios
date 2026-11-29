"""Host tests for tools/probe_to_path.py (synthetic fixtures only)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import api_path_compare as C  # noqa: E402
import probe_to_path as P  # noqa: E402


def cond(**over):
    c = {"bios_variant": "DEV", "scenario": "SYN-A", "core_pin": "b49ae82a",
         "budget_steps": 1000, "initial_state": "cold", "inputs": "none",
         "section": "P2", "method_version": "v2"}
    c.update(over)
    return c


class ProbeMapTest(unittest.TestCase):
    def test_entry_return_mapped(self):
        records = [{"op": "entry", "slot": 2}, {"op": "return", "slot": 2}]
        events = P.events_from_probe(records)
        self.assertEqual([(e["seq"], e["slot"], e["kind"]) for e in events],
                         [(0, 2, "entry"), (1, 2, "return")])

    def test_regs_mpr_section_pass_through(self):
        records = [{"op": "entry", "slot": 2, "regs": {"a": 1},
                    "mpr": [0] * 8, "section": "P2"}]
        rec = P.record_from_probe(records, cond(), "TRUNCATED")
        valid = C.validate_record(rec)
        self.assertEqual(valid["completion"]["state"], "INCOMPLETE")

    def test_timeout_op_refused_as_kind(self):
        # The probe never emits "timeout" as an op; a timeout is a terminal
        # declaration, not an event. Injecting it is corrupt.
        with self.assertRaises(C.Refusal):
            P.events_from_probe([{"op": "timeout", "slot": 2}])

    def test_unknown_op_refused(self):
        with self.assertRaises(C.Refusal):
            P.events_from_probe([{"op": "jump", "slot": 2}])

    def test_op_list_refused_not_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            P.events_from_probe([{"op": [], "slot": 2}])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_op_dict_refused_not_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            P.events_from_probe([{"op": {}, "slot": 2}])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_record_terminal_list_refused_not_typeerror(self):
        with self.assertRaises(C.Refusal) as ctx:
            P.record_from_probe([], cond(), [])
        self.assertEqual(ctx.exception.verdict, "CORRUPT")

    def test_probe_bookkeeping_dropped(self):
        with self.assertRaises(C.Refusal):
            P.events_from_probe([{"op": "entry", "slot": 2, "cycle": 99}])

    def test_contamination_refused(self):
        with self.assertRaises(C.Refusal) as ctx:
            P.events_from_probe([{"op": "entry", "slot": 2, "title": "X"}])
        self.assertEqual(ctx.exception.verdict, "CONTAMINATION")

    def test_terminal_not_upgraded(self):
        records = [{"op": "entry", "slot": 2}]
        with self.assertRaises(C.Refusal):
            P.record_from_probe(records, cond(), "COMPLETE")

    def test_bad_condition_refused(self):
        with self.assertRaises(C.Refusal):
            P.record_from_probe([], {"bios_variant": "DEV"}, "EMPTY")

    def test_empty_record(self):
        rec = P.record_from_probe([], cond(), "EMPTY")
        self.assertEqual(rec["terminal"], "EMPTY")

    def test_end_to_end_compare(self):
        base = P.record_from_probe([{"op": "entry", "slot": 2}, {"op": "return", "slot": 2}],
                                   cond(), "COMPLETE")
        obs = P.record_from_probe([{"op": "entry", "slot": 2}, {"op": "return", "slot": 2}],
                                  cond(), "COMPLETE")
        self.assertEqual(C.compare(base, obs)["verdict"], "MATCH")


class R2ProbeRegressionTest(unittest.TestCase):
    """R2-1 TIMEOUT expression via terminal, R2-2 section-crossing refusal."""

    def test_nonempty_timeout_expresses_and_validates(self):
        rec = P.record_from_probe([{"op": "entry", "slot": 2}], cond(), "TIMEOUT")
        self.assertEqual(rec["terminal"], "TIMEOUT")
        self.assertEqual(rec["events"][-1]["kind"], "timeout")
        valid = C.validate_record(rec)
        self.assertEqual(valid["completion"]["timeout"], True)

    def test_empty_timeout_expresses_and_validates(self):
        rec = P.record_from_probe([], cond(), "TIMEOUT")
        self.assertEqual(rec["terminal"], "TIMEOUT")
        self.assertEqual(len(rec["events"]), 1)
        self.assertEqual(rec["events"][0]["kind"], "timeout")
        valid = C.validate_record(rec)
        self.assertEqual(valid["completion"]["state"], "TIMEOUT")

    def test_timeout_pair_never_match_or_stable(self):
        base = P.record_from_probe([{"op": "entry", "slot": 2}, {"op": "return", "slot": 2}],
                                   cond(), "TIMEOUT")
        obs = P.record_from_probe([{"op": "entry", "slot": 2}, {"op": "return", "slot": 2}],
                                  cond(), "TIMEOUT")
        self.assertEqual(C.compare(base, obs)["verdict"], "TIMEOUT")
        self.assertNotEqual(C.reproducibility([base, obs])["verdict"], "STABLE")
        self.assertEqual(C.aggregate({"P2": base})["section_states"]["P2"]["state"], "TIMEOUT")

    def test_section_crossing_complete_refused(self):
        probe = [{"op": "entry", "slot": 2, "section": "P2"},
                 {"op": "return", "slot": 2, "section": "P3"}]
        with self.assertRaises(C.Refusal):
            P.record_from_probe(probe, cond(section="P2"), "COMPLETE")

    def test_section_crossing_truncated_stays_partial(self):
        probe = [{"op": "entry", "slot": 2, "section": "P2"},
                 {"op": "return", "slot": 2, "section": "P3"}]
        rec = P.record_from_probe(probe, cond(section="P2"), "TRUNCATED")
        self.assertEqual(C.validate_record(rec)["terminal"], "TRUNCATED")


class R3ConverterRegressionTest(unittest.TestCase):
    """R3-1: events_from_probe must retain section labels so the
    section-crossing COMPLETE refusal cannot be bypassed through the
    public converter path."""

    def crossing_events(self):
        return P.events_from_probe([
            {"op": "entry", "slot": 2, "section": "P2"},
            {"op": "return", "slot": 2, "section": "P3"},
        ])

    def test_events_from_probe_retains_section(self):
        events = self.crossing_events()
        self.assertEqual([e.get("section") for e in events], ["P2", "P3"])

    def test_events_path_crossing_complete_refused(self):
        record = {"condition": cond(section="P2"),
                  "events": self.crossing_events(), "terminal": "COMPLETE"}
        with self.assertRaises(C.Refusal):
            C.validate_record(record)

    def test_events_path_crossing_never_match_or_stable(self):
        record = {"condition": cond(section="P2"),
                  "events": self.crossing_events(), "terminal": "COMPLETE"}
        with self.assertRaises(C.Refusal):
            C.compare(record, dict(record))
        with self.assertRaises(C.Refusal):
            C.reproducibility([record, dict(record)])
        with self.assertRaises(C.Refusal):
            C.aggregate({"P2": dict(record)})

    def test_events_path_consistent_complete_still_match(self):
        events = P.events_from_probe([
            {"op": "entry", "slot": 2, "section": "P2"},
            {"op": "return", "slot": 2, "section": "P2"},
        ])
        record = {"condition": cond(section="P2"),
                  "events": events, "terminal": "COMPLETE"}
        self.assertEqual(C.compare(record, dict(record))["verdict"], "MATCH")
        self.assertEqual(
            C.reproducibility([record, dict(record)])["verdict"], "STABLE")

    def test_events_path_crossing_truncated_stays_partial(self):
        record = {"condition": cond(section="P2"),
                  "events": self.crossing_events(), "terminal": "TRUNCATED"}
        res = C.compare(record, dict(record))
        self.assertEqual(res["verdict"], "PARTIAL")

    def test_events_path_sectionless_unchanged(self):
        events = P.events_from_probe([
            {"op": "entry", "slot": 2}, {"op": "return", "slot": 2}])
        self.assertTrue(all("section" not in e for e in events))
        record = {"condition": cond(section="P2"),
                  "events": events, "terminal": "COMPLETE"}
        self.assertEqual(C.compare(record, dict(record))["verdict"], "MATCH")


if __name__ == "__main__":
    unittest.main()
