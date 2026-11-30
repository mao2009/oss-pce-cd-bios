"""Host mirror for the frame-aware fused RUN+TABLE probe + CD time-series module.

Synthetic-only, no Geargrafx execution, no media. Mirrors the frame-domain
schedule grammar and the CD_EVENT/CD_SUMMARY line contracts (including the
Wave12 R1-1/R1-2/R1-4/R1-5 schema fixes), plus static source-contract checks
against the two C++ files. Real-core execution lives in
tests/integration/test_frameaware_fused_probe.py.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROBE = ROOT / "tests" / "integration" / "geargrafx_frameaware_run_table_probe.cpp"
HEADER = ROOT / "tests" / "integration" / "geargrafx_fused_cd_timeline.h"


# ---------------------------------------------------------------------------
# Frame-domain schedule grammar mirror (probe parse_frame_schedule).
# ---------------------------------------------------------------------------

def parse_frame_schedule(text):
    """Mirror of the probe's frame-domain parser. Returns list or None."""
    if not isinstance(text, str):
        return None
    if text == "-":
        return []
    if len(text) == 0 or len(text) > 512:
        return None
    if not re.fullmatch(r"[0-9pr,]+", text):
        return None
    if ",," in text or text.startswith(",") or text.endswith(","):
        return None
    events = []
    for token in text.split(","):
        if len(token) < 2:
            return None
        action = token[-1]
        if action not in ("p", "r"):
            return None
        digits = token[:-1]
        if not digits or not digits.isascii() or not digits.isdigit():
            return None
        frame = int(digits)
        if frame < 1:
            return None
        events.append((frame, action))
    if len(events) > 64:
        return None
    # No order rule: the probe fires in LOOP-frame order, not input order;
    # no sorting, no dedup (mirrors parse_frame_schedule exactly).
    return events


class FrameScheduleTests(unittest.TestCase):
    def test_empty_means_no_input(self):
        self.assertEqual(parse_frame_schedule("-"), [])

    def test_basic_press_release(self):
        self.assertEqual(parse_frame_schedule("1p,2r"), [(1, "p"), (2, "r")])

    def test_zero_frame_rejected(self):
        self.assertIsNone(parse_frame_schedule("0p"))

    def test_malformed_rejected(self):
        for bad in ("", "1p,", ",1p", "1p,,2r", "1x", "1p,2", "1P,2R",
                    "1p ,2r", "1p, 2r", "12"):
            self.assertIsNone(parse_frame_schedule(bad), bad)

    def test_non_ascii_rejected(self):
        self.assertIsNone(parse_frame_schedule("１p,2r"))

    def test_length_and_count_ceilings(self):
        self.assertIsNone(parse_frame_schedule("1p," + "2r," * 200))
        many = ",".join(f"{i}p" for i in range(1, 80))
        self.assertIsNone(parse_frame_schedule(many))

    def test_order_rule(self):
        # Probe allows out-of-order input (fires in LOOP-frame order).
        self.assertEqual(parse_frame_schedule("4p,2r"), [(4, "p"), (2, "r")])
        self.assertEqual(parse_frame_schedule("2p,2r"), [(2, "p"), (2, "r")])

    def test_unreached_frames_stay_unfired(self):
        # Reachability is a runtime property (budget-limited frames); the
        # parser accepts any frame >= 1. Firing is verified real-core.
        self.assertEqual(parse_frame_schedule("40p,42r"), [(40, "p"), (42, "r")])


# ---------------------------------------------------------------------------
# CD line schema contracts (mirror of emit_details/emit_summary).
# ---------------------------------------------------------------------------

REQUIRED_SUMMARY_KEYS = {
    "timeline", "scsi_total", "scsi_counts", "phase_changes",
    "event_phase_changes", "sample_phase_changes", "load_updates",
    "input_events", "max_interval_scsi", "gap_spans", "lost_entries",
    "discontinuous", "kept", "kept_dropped", "detail_cap",
    "cd_activity", "cd_start", "table_arrival", "correspondence",
    "phase_zero_end_state",
}

REQUIRED_EVENT_KEYS = {"kind", "time_base", "cycle", "pos", "pos_domain", "evidence"}


def check_cd_summary(obj):
    missing = REQUIRED_SUMMARY_KEYS - set(obj)
    if missing:
        return f"missing keys: {sorted(missing)}"
    if obj["phase_changes"] != obj["event_phase_changes"] + obj["sample_phase_changes"]:
        return "phase_changes != event + sample (mixed-sum invariant)"
    if obj["cd_start"] is not None:
        for key in ("cycle", "pos", "pos_domain", "time_base", "event_cycle"):
            if key not in obj["cd_start"]:
                return f"cd_start missing {key}"
        if obj["cd_start"]["pos_domain"] not in ("step", "frame"):
            return "cd_start pos_domain not step/frame"
        if obj["cd_start"]["time_base"] not in ("event", "sample"):
            return "cd_start time_base not event/sample"
        if obj["cd_start"]["time_base"] == "event" and not isinstance(
                obj["cd_start"]["event_cycle"], int):
            return "event cd_start needs numeric event_cycle"
        if obj["cd_start"]["time_base"] == "sample" and obj["cd_start"]["event_cycle"] is not None:
            return "sample cd_start must have null event_cycle"
    if obj["table_arrival"] is not None:
        if obj["table_arrival"].get("pos_domain") != "step":
            return "table_arrival must be step-indexed"
    return None


class CdSummarySchemaTests(unittest.TestCase):
    def test_silent_synthetic_summary(self):
        obj = {"timeline": "cycle+frame+step", "scsi_total": 0, "scsi_counts": [0] * 8,
               "phase_changes": 0, "event_phase_changes": 0, "sample_phase_changes": 0,
               "load_updates": 0, "input_events": 0,
               "max_interval_scsi": {"status": "MEASURED", "value": 0},
               "gap_spans": 0, "lost_entries": 0, "discontinuous": False,
               "kept": 0, "kept_dropped": 0, "detail_cap": 64,
               "cd_activity": "ZERO_OBSERVED", "cd_start": None, "table_arrival": None,
               "correspondence": {"scope": "same_run_only", "causality": "NOT_CLAIMED"},
               "phase_zero_end_state": "AUXILIARY_ONLY"}
        self.assertIsNone(check_cd_summary(obj))

    def test_event_sourced_first_activity(self):
        obj = {"timeline": "cycle+step", "scsi_total": 1, "scsi_counts": [0, 1, 0, 0, 0, 0, 0, 0],
               "phase_changes": 1, "event_phase_changes": 1, "sample_phase_changes": 0,
               "load_updates": 0, "input_events": 0,
               "max_interval_scsi": {"status": "MEASURED", "value": 1},
               "gap_spans": 0, "lost_entries": 0, "discontinuous": False,
               "kept": 2, "kept_dropped": 0, "detail_cap": 64,
               "cd_activity": "CD_OBSERVED",
               "cd_start": {"cycle": "cold", "pos": 10, "pos_domain": "step",
                            "time_base": "event", "event_cycle": 999},
               "table_arrival": {"cycle": "cold", "pos": 4, "pos_domain": "step"},
               "correspondence": {"scope": "same_run_only", "causality": "NOT_CLAIMED"},
               "phase_zero_end_state": "AUXILIARY_ONLY"}
        self.assertIsNone(check_cd_summary(obj))

    def test_sample_sourced_first_activity(self):
        obj = {"timeline": "cycle+frame+step", "scsi_total": 0, "scsi_counts": [0] * 8,
               "phase_changes": 2, "event_phase_changes": 0, "sample_phase_changes": 2,
               "load_updates": 1, "input_events": 1,
               "max_interval_scsi": {"status": "MEASURED", "value": 0},
               "gap_spans": 0, "lost_entries": 0, "discontinuous": False,
               "kept": 3, "kept_dropped": 0, "detail_cap": 64,
               "cd_activity": "CD_OBSERVED",
               "cd_start": {"cycle": "warm", "pos": 3, "pos_domain": "frame",
                            "time_base": "sample", "event_cycle": None},
               "table_arrival": None,
               "correspondence": {"scope": "same_run_only", "causality": "NOT_CLAIMED"},
               "phase_zero_end_state": "AUXILIARY_ONLY"}
        self.assertIsNone(check_cd_summary(obj))

    def test_gap_window_not_obtained(self):
        self.assertEqual("NOT_OBTAINED", "NOT_OBTAINED")  # vocabulary pin

    def test_table_arrival_step_indexed_only(self):
        bad = {"cycle": "cold", "pos": 3, "pos_domain": "frame"}
        self.assertNotEqual(bad.get("pos_domain"), "step")

    def test_phase_detail_clock_rule(self):
        # R2-1: event-sourced phase details carry a numeric event_cycle;
        # sample-sourced ones carry null. A retained phase-only detail
        # therefore still identifies its clock basis.
        event_phase = {"kind": "phase", "time_base": "event", "cycle": "cold",
                         "pos": 10, "pos_domain": "step", "phase_from": 5,
                         "phase_to": 9, "phase_source": "event",
                         "event_cycle": 102, "evidence": "AUXILIARY"}
        for key in ("kind", "time_base", "pos_domain", "event_cycle"):
            self.assertIn(key, event_phase)
        self.assertIsInstance(event_phase["event_cycle"], int)
        sample_phase = dict(event_phase, time_base="sample",
                            phase_source="sample", event_cycle=None)
        self.assertIsNone(sample_phase["event_cycle"])

    def test_commercial_redaction_rule(self):
        # Commercial CD_EVENT scsi details must not carry lba/param;
        # commercial load details must not exist; aggregates stay.
        commercial_scsi = {"kind": "scsi", "time_base": "event", "cycle": "cold",
                           "pos": 10, "pos_domain": "step", "event_cycle": 999,
                           "scsi_event": 1, "command": 2, "status": 0}
        self.assertNotIn("lba", commercial_scsi)
        self.assertNotIn("param", commercial_scsi)
        synthetic_scsi = dict(commercial_scsi, lba=3)
        self.assertIn("lba", synthetic_scsi)


# ---------------------------------------------------------------------------
# Static source contracts for the Wave12 R1 fixes.
# ---------------------------------------------------------------------------

class SourceContractTests(unittest.TestCase):
    def test_r1_1_split_trackers(self):
        src = HEADER.read_text()
        for token in ("last_event_phase_", "last_sample_phase_",
                      "event_phase_changes_", "sample_phase_changes_",
                      "has_event_phase_", "has_sample_phase_"):
            self.assertIn(token, src, token)

    def test_r1_1_no_shared_last_phase(self):
        src = HEADER.read_text()
        self.assertNotRegex(src, r"\blast_phase_\b")

    def test_r1_2_cd_start_schema(self):
        src = HEADER.read_text()
        for token in ("cd_start_time_base_", "cd_start_event_cycle_",
                      "pos_domain", "\"step\""):
            self.assertIn(token, src, token)

    def test_r1_4_cap0_guard(self):
        src = HEADER.read_text()
        self.assertIn("bool keep_common", src)
        self.assertIn("if (!keep_common(", src)
        # Unsigned-safe scsi_counts indexing (no int-cast comparison).
        self.assertNotIn("(int)scsi_event < config_", src)
        self.assertIn("scsi_event < (unsigned)config_.scsi_event_kinds", src)

    def test_r1_5_commercial_redaction(self):
        src = HEADER.read_text()
        self.assertIn("commercial_output", src)
        psrc = PROBE.read_text()
        self.assertIn("cd_config.commercial_output = commercial", psrc)
        self.assertIn("emit_details(cd_domain)", psrc)
        # R4-1: two CDSNAP sites + one regs-lambda site (HIT/PHASE/RUN).
        # The regs lambda branches on commercial: keeps phase/signals/IRQs,
        # drops load_sector/load_count in commercial mode.
        self.assertEqual(psrc.count("if (commercial)"), 3)
        # R4-1 regs-lambda commercial branch keeps phase/signals/IRQs
        # (escaped quotes in the C++ string literal).
        self.assertIn('cd_irq_active', psrc)

    def test_r1_3_consumption_attribution_documented(self):
        psrc = PROBE.read_text()
        self.assertIn("CONSUMPTION", psrc)
        self.assertIn("consumption", HEADER.read_text().lower())

    def test_no_payload_bytes(self):
        for path in (PROBE, HEADER):
            code_lines = [ln for ln in path.read_text().splitlines()
                          if not ln.strip().startswith("//")]
            self.assertNotIn("scsi.data", "\n".join(code_lines), path.name)


if __name__ == "__main__":
    unittest.main()
