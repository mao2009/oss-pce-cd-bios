"""Fault-injection tests for the shared TRACE drain feed (Wave13 R2-3).

Compiles a C++ driver against tests/integration/trace_drain_feed.h with a
scripted FakeTrace (same GetTotalLogged/GetCapacity/GetCount/GetEntry call
sequence as the real TraceLogger) and asserts on the PUBLIC CD_SUMMARY
output. The driver executes the SAME template source the real probe uses
(single source, no forked copy). Real-core monotonic/terminal/cold-warm
evidence comes from test_frameaware_fused_probe.py (dev-CD runs); this file
covers the deterministic fault paths (ring overwrite, rewind, capacity
change, count mismatch, post-gap recovery, LOWER_BOUND, NOT_OBTAINED,
output-ring vs core-loss separation). Synthetic-only, no core, no media.
"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

HEADER_DIR = Path(__file__).resolve().parent
ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "tools"))
from environment import dependency_dir  # noqa: E402

SRC_DIR = Path(str(dependency_dir("geargrafx")) + "-debugger") / "src"

DRIVER = r"""
#include <cstdio>
#include <vector>
#include "trace_logger.h"
#include "geargrafx_fused_cd_timeline.h"
#include "trace_drain_feed.h"

struct FakeTrace {
    std::vector<GG_Trace_Entry> log;
    unsigned long long total = 0;
    unsigned capacity = 64;
    bool count_override = false;
    unsigned count_value = 0;
    static GG_Trace_Entry scsi(unsigned long long cycle, unsigned ev, int phase) {
        GG_Trace_Entry e;
        e.type = TRACE_SCSI;
        e.cycle = cycle;
        e.scsi.event = (u8)ev;
        e.scsi.command = 8;
        e.scsi.phase = (u8)phase;
        e.scsi.status = 0;
        e.scsi.param = 0;
        e.scsi.size = 0;
        return e;
    }
    static GG_Trace_Entry cpu(unsigned long long cycle) {
        GG_Trace_Entry e;
        e.type = TRACE_CPU;
        e.cycle = cycle;
        return e;
    }
    void append(const GG_Trace_Entry& e) {
        log.push_back(e);
        ++total;
        while (log.size() > capacity) log.erase(log.begin());
    }
    unsigned long long GetTotalLogged() const { return total; }
    unsigned GetCapacity() const { return capacity; }
    unsigned GetCount() const {
        return count_override ? count_value : (unsigned)log.size();
    }
    const GG_Trace_Entry& GetEntry(unsigned i) const { return log.at(i); }
};

int main() {
    // F1 monotonic multi-batch.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F1", 0);
      for (int i = 0; i < 3; ++i) t.append(FakeTrace::scsi(200 + i, 2, 1));
      drain_trace_feed(&t, cur, tl, "F1", 1);
      t.append(FakeTrace::scsi(300, 1, 1));
      drain_trace_feed(&t, cur, tl, "F1", 2);
      tl.note_interval_end();
      tl.emit_summary("cycle+step", "F1"); }
    // F2 ring overwrite: capacity 4, 6 appended (2 overwritten before read).
    { FusedCdTimelineConfig c = FusedCdTimelineDefaultConfig();
      FusedCdTimeline tl(c); TraceDrainCursor cur{0, 4}; FakeTrace t;
      t.capacity = 4;
      for (int i = 0; i < 6; ++i) t.append(FakeTrace::scsi(100 + i, 1, i % 3));
      drain_trace_feed(&t, cur, tl, "F2", 0);
      tl.note_interval_end();
      tl.emit_summary("cycle+step", "F2"); }
    // F3 TotalLogged rewind -> discontinuity + resync, then exact consume.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F3", 0);
      t.total = 0; t.log.clear();  // counter reset: rewind
      drain_trace_feed(&t, cur, tl, "F3", 1);
      for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(500 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F3", 2);
      tl.emit_summary("cycle+step", "F3"); }
    // F4 capacity change -> discontinuity.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      t.append(FakeTrace::scsi(100, 1, 0));
      drain_trace_feed(&t, cur, tl, "F4", 0);
      t.capacity = 32;
      t.append(FakeTrace::scsi(101, 1, 0));
      drain_trace_feed(&t, cur, tl, "F4", 1);
      t.append(FakeTrace::scsi(102, 1, 0));
      drain_trace_feed(&t, cur, tl, "F4", 2);
      tl.emit_summary("cycle+step", "F4"); }
    // F5 count mismatch consumes nothing (fail-closed); new entries after
    // the resync are consumed exactly.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      for (int i = 0; i < 3; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
      t.count_override = true; t.count_value = 1;  // lies about retained
      drain_trace_feed(&t, cur, tl, "F5", 0);
      t.count_override = false;
      for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(200 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F5", 1);
      tl.emit_summary("cycle+step", "F5"); }
    // F6 mixed entry types: only SCSI counted; GetEntry starts at 0.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      t.append(FakeTrace::cpu(10));
      t.append(FakeTrace::scsi(11, 1, 0));
      t.append(FakeTrace::cpu(12));
      t.append(FakeTrace::scsi(13, 2, 1));
      drain_trace_feed(&t, cur, tl, "F6", 0);
      tl.emit_summary("cycle+step", "F6"); }
    // F7 cold/warm shared cursor, per-cycle module instances.
    { TraceDrainCursor cur{0, 64}; FakeTrace t;
      { FusedCdTimeline cold;
        for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
        drain_trace_feed(&t, cur, cold, "F7cold", 0);
        cold.emit_summary("cycle+step", "F7cold"); }
      { FusedCdTimeline warm;
        for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(200 + i, 1, 0));
        drain_trace_feed(&t, cur, warm, "F7warm", 0);
        warm.emit_summary("cycle+step", "F7warm"); } }
    // F8 terminal exact-once: second drain with no new entries consumes 0.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 64}; FakeTrace t;
      t.append(FakeTrace::scsi(100, 1, 0));
      drain_trace_feed(&t, cur, tl, "F8", 0);
      tl.emit_summary("cycle+step", "F8a");
      drain_trace_feed(&t, cur, tl, "F8", 1);
      tl.emit_summary("cycle+step", "F8b"); }
    // F9 post-gap recovery: later batches exact, gap count stable.
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 4}; FakeTrace t;
      t.capacity = 4;
      for (int i = 0; i < 6; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F9", 0);
      for (int i = 0; i < 2; ++i) t.append(FakeTrace::scsi(200 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F9", 1);
      tl.emit_summary("cycle+step", "F9"); }
    // F10 LOWER_BOUND: largest actually-read interval is 4 (post-gap batch).
    { FusedCdTimeline tl; TraceDrainCursor cur{0, 4}; FakeTrace t;
      t.capacity = 4;
      for (int i = 0; i < 3; ++i) t.append(FakeTrace::scsi(100 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F10", 0);
      tl.note_interval_end();
      for (int i = 0; i < 6; ++i) t.append(FakeTrace::scsi(200 + i, 1, 0));
      drain_trace_feed(&t, cur, tl, "F10", 1);
      tl.note_interval_end();
      t.append(FakeTrace::scsi(300, 1, 0));
      drain_trace_feed(&t, cur, tl, "F10", 2);
      tl.emit_summary("cycle+step", "F10"); }
    // F11 output-ring vs core-loss separation: detail cap 1, no core loss.
    { FusedCdTimelineConfig c = FusedCdTimelineDefaultConfig();
      c.detail_cap = 1;
      FusedCdTimeline tl(c); TraceDrainCursor cur{0, 64}; FakeTrace t;
      for (int i = 0; i < 5; ++i) t.append(FakeTrace::scsi(100 + i, 1, i));
      drain_trace_feed(&t, cur, tl, "F11", 0);
      tl.emit_summary("cycle+step", "F11"); }
    std::printf("DRIVER-DONE\n");
    return 0;
}
"""


def run_driver():
    tmp = Path(tempfile.mkdtemp(prefix="drain-feed-"))
    exe = tmp / "drain_feed"
    src = tmp / "drain_feed.cpp"
    src.write_text(DRIVER, encoding="ascii")
    core_deps = SRC_DIR.parent / "platforms"
    r = subprocess.run(["g++", "-std=c++11", "-O0", "-fno-rtti",
                        "-I" + str(HEADER_DIR), "-I" + str(SRC_DIR),
                        "-I" + str(core_deps / "shared/dependencies/miniz"),
                        "-I" + str(core_deps / "libretro"),
                        str(src), "-o", str(exe)],
                       capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not exe.is_file():
        raise ValueError(f"BLOCKED: drain driver build failed: {r.stderr[-2000:]}")
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise ValueError(f"drain driver crashed: {r.stdout[-2000:]}")
    summaries = {}
    for line in r.stdout.splitlines():
        if line.startswith("CD_SUMMARY "):
            obj = json.loads(line[len("CD_SUMMARY "):])
            summaries[obj["cycle"]] = obj
    return summaries


class DrainFeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summaries = run_driver()

    def s(self, tag):
        return self.summaries[tag]

    def test_monotonic_batches_exact(self):
        s = self.s("F1")
        self.assertEqual(s["scsi_total"], 6)
        self.assertEqual((s["gap_spans"], s["lost_entries"]), (0, 0))
        self.assertEqual(s["max_interval_scsi"]["status"], "MEASURED")
        self.assertFalse(s["discontinuous"])

    def test_ring_overwrite_gap(self):
        s = self.s("F2")
        # 6 logged, capacity 4: 2 overwritten before read, 4 consumed.
        self.assertEqual((s["gap_spans"], s["lost_entries"]), (1, 2))
        self.assertEqual(s["scsi_total"], 4)
        self.assertEqual(s["cd_activity"], "NOT_OBTAINED")
        self.assertEqual(s["max_interval_scsi"]["status"], "NOT_MEASURED")
        self.assertIn("scsi_interval_lower_bound", s)

    def test_rewind_discontinuity_resync(self):
        s = self.s("F3")
        self.assertTrue(s["discontinuous"])
        # 2 consumed, rewind resyncs, then 2 more consumed exactly.
        self.assertEqual(s["scsi_total"], 4)

    def test_capacity_change_discontinuity(self):
        s = self.s("F4")
        self.assertTrue(s["discontinuous"])
        # 1 consumed, capacity-change span skipped, 1 consumed after.
        self.assertEqual(s["scsi_total"], 2)

    def test_count_mismatch_consumes_nothing_then_recovers(self):
        s = self.s("F5")
        self.assertTrue(s["discontinuous"])
        # Pre-mismatch entries are never consumed (fail-closed); only the
        # 2 post-resync entries count.
        self.assertEqual(s["scsi_total"], 2)

    def test_mixed_entry_types(self):
        s = self.s("F6")
        self.assertEqual(s["scsi_total"], 2)
        self.assertEqual(list(s["scsi_counts"][:3]), [0, 1, 1])

    def test_cold_warm_cursor_continuity(self):
        cold, warm = self.s("F7cold"), self.s("F7warm")
        self.assertEqual((cold["scsi_total"], warm["scsi_total"]), (2, 2))
        self.assertEqual((cold["gap_spans"], warm["gap_spans"]), (0, 0))

    def test_terminal_exact_once(self):
        self.assertEqual(self.s("F8a")["scsi_total"], 1)
        self.assertEqual(self.s("F8b")["scsi_total"], 1)

    def test_post_gap_recovery(self):
        s = self.s("F9")
        self.assertEqual((s["gap_spans"], s["lost_entries"]), (1, 2))
        self.assertEqual(s["scsi_total"], 6)

    def test_lower_bound_value(self):
        s = self.s("F10")
        self.assertEqual(s["max_interval_scsi"]["status"], "NOT_MEASURED")
        # Largest actually-read interval is the post-gap batch of 4.
        self.assertEqual(s["scsi_interval_lower_bound"],
                         {"status": "LOWER_BOUND", "value": 4})

    def test_output_ring_vs_core_loss(self):
        s = self.s("F11")
        # Output-ring overflow only: kept/dropped move, no core loss.
        # SCSI events latch first activity, so the window is CD_OBSERVED.
        self.assertEqual((s["kept"], s["kept_dropped"]), (1, 8))
        self.assertEqual((s["gap_spans"], s["lost_entries"]), (0, 0))
        self.assertEqual(s["scsi_total"], 5)
        self.assertEqual(s["cd_activity"], "CD_OBSERVED")


if __name__ == "__main__":
    unittest.main()
