"""Header-only unit tests for FusedCdTimeline (Wave12 R1-1/R1-2/R1-4/R1-5).

Compiles a small C++ scenario emitter against tests/integration/
geargrafx_fused_cd_timeline.h with g++ and asserts on the PUBLIC
CD_SUMMARY/CD_EVENT output lines (scenario id carried in the cycle field).
Synthetic-only, no Geargrafx core, no media. Covers the interleaved
event/sample RED cases, cap0 null-safety, ring overflow accounting,
gap/discontinuity fail-closed, commercial redaction, and the
time_base/pos_domain schema.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

HEADER = Path(__file__).with_name("geargrafx_fused_cd_timeline.h")

DRIVER = r"""
#include <cstdio>
#include "geargrafx_fused_cd_timeline.h"
int main() {
    // S1 event-only: baseline arm + one event transition.
    { FusedCdTimeline tl;
      tl.note_scsi_event("S1", 0, 100, 1, 2, 3, 4, 0);
      tl.note_scsi_event("S1", 1, 101, 1, 2, 3, 4, 5);
      tl.emit_summary("cycle+step", "S1"); }
    // S2 sample-only.
    { FusedCdTimeline tl;
      tl.note_snapshot("S2", 0, 0, 10, 20);
      tl.note_snapshot("S2", 1, 7, 10, 20);
      tl.emit_summary("cycle+step", "S2"); }
    // S3 R1-1 RED case: sample baseline 5, same-phase event (no change),
    // then event 5->9 must count exactly once on the event side.
    { FusedCdTimeline tl;
      tl.note_snapshot("S3", 0, 5, 10, 20);
      tl.note_scsi_event("S3", 1, 101, 1, 2, 3, 4, 5);
      tl.note_scsi_event("S3", 2, 102, 1, 2, 3, 4, 9);
      tl.emit_details("cycle+step");
      tl.emit_summary("cycle+step", "S3"); }
    // S4 reverse interleave: event baseline then same-phase samples invent nothing.
    { FusedCdTimeline tl;
      tl.note_scsi_event("S4", 0, 100, 1, 2, 3, 4, 5);
      tl.note_snapshot("S4", 1, 5, 10, 20);
      tl.note_snapshot("S4", 2, 5, 10, 20);
      tl.emit_summary("cycle+step", "S4"); }
    // S5 interleaved differing phases: event x1 (1->4), sample x1 (0->8).
    // First feeds on each domain only arm their baselines.
    { FusedCdTimeline tl;
      tl.note_snapshot("S5", 0, 0, 10, 20);
      tl.note_scsi_event("S5", 1, 101, 1, 2, 3, 4, 1);
      tl.note_snapshot("S5", 2, 8, 10, 20);
      tl.note_scsi_event("S5", 3, 102, 1, 2, 3, 4, 4);
      tl.emit_details("cycle+step");
      tl.emit_summary("cycle+step", "S5"); }
    // S6 sample-sourced first activity (load delta).
    { FusedCdTimeline tl;
      tl.note_snapshot("S6", 0, 0, 10, 20);
      tl.note_snapshot("S6", 3, 0, 11, 20);
      tl.emit_summary("cycle+frame+step", "S6"); }
    // S7 event-sourced first activity; later sample must not override.
    { FusedCdTimeline tl;
      tl.note_scsi_event("S7", 7, 4242, 1, 2, 3, 4, 0);
      tl.note_snapshot("S7", 9, 0, 11, 20);
      tl.emit_details("cycle+step");
      tl.emit_summary("cycle+step", "S7"); }
    // S8 cap0: feeds must not crash; aggregates exact; kept 0.
    { FusedCdTimelineConfig c = FusedCdTimelineDefaultConfig();
      c.detail_cap = 0;
      FusedCdTimeline tl(c);
      tl.note_scsi_event("S8", 0, 100, 1, 2, 3, 4, 0);
      tl.note_scsi_event("S8", 1, 101, 1, 2, 3, 4, 5);
      tl.note_snapshot("S8", 2, 5, 10, 20);
      tl.note_snapshot("S8", 3, 6, 11, 20);
      tl.note_input("S8", 4, true);
      tl.emit_summary("cycle+step", "S8"); }
    // S9 cap1 ring overwrite over 5 scsi events (4 phase transitions).
    // 9 keep attempts total: 5 scsi + 4 phase; kept 1, dropped 8.
    { FusedCdTimelineConfig c = FusedCdTimelineDefaultConfig();
      c.detail_cap = 1;
      FusedCdTimeline tl(c);
      for (int i = 0; i < 5; ++i) tl.note_scsi_event("S9", i, 100 + i, 1, 2, 3, 4, i);
      tl.emit_summary("cycle+step", "S9"); }
    // S10 gap span: NOT_OBTAINED window, lost counted.
    { FusedCdTimeline tl;
      tl.note_scsi_event("S10", 0, 100, 1, 2, 3, 4, 0);
      tl.note_core_gap(3);
      tl.emit_summary("cycle+step", "S10"); }
    // S11 discontinuity.
    { FusedCdTimeline tl;
      tl.note_discontinuity();
      tl.emit_summary("cycle+step", "S11"); }
    // S12 out-of-range scsi kind: total counts, no OOB.
    { FusedCdTimeline tl;
      tl.note_scsi_event("S12", 0, 100, 99, 2, 3, 4, 0);
      tl.emit_summary("cycle+step", "S12"); }
    // S13 commercial: aggregates exact, load details skipped.
    { FusedCdTimelineConfig c = FusedCdTimelineDefaultConfig();
      c.commercial_output = true;
      FusedCdTimeline tl(c);
      tl.note_scsi_event("S13", 0, 100, 1, 2, 3, 4, 0);
      tl.note_snapshot("S13", 1, 0, 10, 20);
      tl.note_snapshot("S13", 2, 1, 11, 20);
      tl.emit_details("cycle+step");
      tl.emit_summary("cycle+step", "S13"); }
    std::printf("DRIVER-DONE\n");
    return 0;
}
"""


def run_driver():
    tmp = Path(tempfile.mkdtemp(prefix="fused-cd-unit-"))
    exe = tmp / "cd_unit"
    src = tmp / "cd_unit.cpp"
    src.write_text(DRIVER, encoding="ascii")
    r = subprocess.run(["g++", "-std=c++11", "-O0", "-fno-rtti",
                        "-I" + str(HEADER.parent), str(src), "-o", str(exe)],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not exe.is_file():
        raise ValueError(f"BLOCKED: unit build failed: {r.stderr[-2000:]}")
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise ValueError(f"unit driver crashed (cap0 null deref?): {r.stdout[-2000:]}")
    summaries, events = {}, []
    for line in r.stdout.splitlines():
        if line.startswith("CD_SUMMARY "):
            obj = json.loads(line[len("CD_SUMMARY "):])
            summaries[obj["cycle"]] = obj
        elif line.startswith("CD_EVENT "):
            events.append(json.loads(line[len("CD_EVENT "):]))
    return summaries, events


class CdTimelineUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summaries, cls.events = run_driver()

    def s(self, tag):
        return self.summaries[tag]

    def test_event_only_split(self):
        s = self.s("S1")
        self.assertEqual((s["event_phase_changes"], s["sample_phase_changes"],
                          s["phase_changes"]), (1, 0, 1))

    def test_sample_only_split(self):
        s = self.s("S2")
        self.assertEqual((s["event_phase_changes"], s["sample_phase_changes"],
                          s["phase_changes"]), (0, 1, 1))

    def test_interleave_red_case(self):
        s = self.s("S3")
        self.assertEqual((s["event_phase_changes"], s["sample_phase_changes"]), (1, 0))

    def test_interleave_no_invent(self):
        s = self.s("S4")
        self.assertEqual((s["event_phase_changes"], s["sample_phase_changes"],
                          s["phase_changes"]), (0, 0, 0))

    def test_interleave_both_sides(self):
        s = self.s("S5")
        self.assertEqual((s["event_phase_changes"], s["sample_phase_changes"],
                          s["phase_changes"]), (1, 1, 2))

    def test_sample_first_activity_schema(self):
        s = self.s("S6")
        self.assertEqual(s["cd_activity"], "CD_OBSERVED")
        start = s["cd_start"]
        self.assertEqual((start["pos"], start["pos_domain"], start["time_base"],
                          start["event_cycle"]), (3, "frame", "sample", None))

    def test_event_first_activity_schema(self):
        s = self.s("S7")
        start = s["cd_start"]
        self.assertEqual((start["pos"], start["pos_domain"], start["time_base"],
                          start["event_cycle"]), (7, "step", "event", 4242))

    def test_cap0_null_safety(self):
        s = self.s("S8")
        self.assertEqual((s["scsi_total"], s["event_phase_changes"],
                          s["sample_phase_changes"], s["load_updates"]), (2, 1, 1, 1))
        self.assertEqual(s["kept"], 0)
        self.assertGreater(s["kept_dropped"], 0)
        self.assertTrue(s["gap_spans"] == 0 and not s["discontinuous"])

    def test_cap1_ring_accounting(self):
        s = self.s("S9")
        self.assertEqual((s["scsi_total"], s["kept"], s["kept_dropped"]), (5, 1, 8))

    def test_gap_not_obtained(self):
        s = self.s("S10")
        self.assertEqual(s["cd_activity"], "NOT_OBTAINED")
        self.assertEqual(s["lost_entries"], 3)

    def test_discontinuity(self):
        s = self.s("S11")
        self.assertEqual(s["cd_activity"], "NOT_OBTAINED")
        self.assertTrue(s["discontinuous"])

    def test_oor_kind_safe(self):
        s = self.s("S12")
        self.assertEqual(s["scsi_total"], 1)

    def test_commercial_aggregates(self):
        s = self.s("S13")
        self.assertEqual((s["scsi_total"], s["load_updates"],
                          s["sample_phase_changes"]), (1, 1, 1))
        kinds = [e["kind"] for e in self.events if e["cycle"] == "S13"]
        self.assertNotIn("load", kinds)
        self.assertIn("scsi", kinds)

    def test_phase_detail_clocks(self):
        # R2-1: S3's retained event phase detail carries clock 102; S5
        # retains one event phase (numeric clock) and one sample phase
        # (null clock). A retained phase-only detail identifies its basis.
        s3 = [e for e in self.events if e["cycle"] == "S3" and e["kind"] == "phase"]
        self.assertEqual(len(s3), 1)
        self.assertEqual((s3[0]["phase_source"], s3[0]["event_cycle"]), ("event", 102))
        s5 = [e for e in self.events if e["cycle"] == "S5" and e["kind"] == "phase"]
        by_source = {e["phase_source"]: e["event_cycle"] for e in s5}
        self.assertEqual(by_source, {"event": 102, "sample": None})

    def test_event_details_carry_pos_domain(self):
        s7events = self.events  # S3 + S7 + S13 scsi/phase details emitted
        for e in s7events:
            self.assertIn(e["pos_domain"], ("step", "frame"))


if __name__ == "__main__":
    unittest.main()
