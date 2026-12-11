// Behavioral self-test for the bounded watch state machine (Issue #1149 / PR #1148).
// Built and run by tests/host/test_api_entry_observer.py with g++.
// Prints one PASS/FAIL line per case and exits non-zero on any failure.
#include "api_watch.h"
#include "mem_delta.h"

#include <cstdio>

namespace
{
int g_failures = 0;

void Expect(const char* name, bool ok)
{
    std::printf("%s %s\n", ok ? "PASS" : "FAIL", name);
    if (!ok)
    {
        g_failures++;
    }
}

// A normal JSR/RTS round trip: the stacked word R, RTS resumes at R+1, SP restored.
void TestNormal()
{
    ApiWatch w;
    Expect("correlated_push", w.Push(0x4935, 249, 7, 100));
    ApiWatchResult r = w.Observe(0x4936, 249, 101, true);
    Expect("correlated_kind", r.kind == ApiWatchResult::CORRELATED);
    Expect("correlated_delta", r.delta == 1);
    Expect("correlated_seq", r.seq == 7);
    Expect("correlated_depth", w.Depth() == 0);
    Expect("correlated_count", w.Correlated() == 1 && w.Anomaly() == 0);
}

// A return outside the documented RTS delta is correlated but never normal.
void TestAnomaly()
{
    ApiWatch w;
    w.Push(0x4935, 249, 8, 100);
    ApiWatchResult r = w.Observe(0x4938, 249, 101, true);
    Expect("anomaly_kind", r.kind == ApiWatchResult::ANOMALY);
    Expect("anomaly_delta", r.delta == 3);
    Expect("anomaly_count", w.Anomaly() == 1 && w.Correlated() == 0);
}

// SP above the frame proves the return address was consumed: resync, no RETURN.
void TestStaleByStackAbove()
{
    ApiWatch w;
    w.Push(0x4935, 249, 9, 100);
    ApiWatchResult r = w.Observe(0x6000, 251, 101, true);
    Expect("stale_above_none", r.kind == ApiWatchResult::NONE);
    Expect("stale_above_resync", w.Resync() == 1 && w.Depth() == 0);
    // A later coincidental PC/SP match must not pair with the discarded frame.
    ApiWatchResult later = w.Observe(0x4936, 249, 102, true);
    Expect("stale_above_no_late_pair", later.kind == ApiWatchResult::NONE && w.Correlated() == 0);
}

// SP restored but PC outside the window: the return was consumed uncorrelated.
void TestStaleByConsumed()
{
    ApiWatch w;
    w.Push(0x4935, 249, 10, 100);
    ApiWatchResult r = w.Observe(0x6000, 249, 101, true);
    Expect("consumed_none", r.kind == ApiWatchResult::NONE);
    Expect("consumed_resync", w.Resync() == 1 && w.Depth() == 0);
}

// Inside the call with SP below the frame: keep waiting, never resync.
void TestInsideCallKeepsFrame()
{
    ApiWatch w;
    w.Push(0x4935, 249, 11, 100);
    ApiWatchResult r = w.Observe(0xFA72, 245, 101, true);
    Expect("inside_none", r.kind == ApiWatchResult::NONE);
    Expect("inside_kept", w.Depth() == 1 && w.Resync() == 0);
}

// Age bound: exposure is bounded when neither SP condition is observable.
void TestAgeBound()
{
    ApiWatch w(10);
    w.Push(0x4935, 249, 12, 100);
    ApiWatchResult r = w.Observe(0xFA72, 245, 111, true);
    Expect("age_resync", r.kind == ApiWatchResult::NONE && w.Resync() == 1 && w.Depth() == 0);
}

// Nested calls are LIFO: the inner return pairs first, the outer return after.
void TestNested()
{
    ApiWatch w;
    w.Push(0x4935, 249, 20, 100);
    w.Push(0x4930, 248, 21, 101);
    ApiWatchResult inner = w.Observe(0x4931, 248, 102, true);
    Expect("nested_inner", inner.kind == ApiWatchResult::CORRELATED && inner.seq == 21);
    ApiWatchResult outer = w.Observe(0x4936, 249, 103, true);
    Expect("nested_outer", outer.kind == ApiWatchResult::CORRELATED && outer.seq == 20);
    Expect("nested_count", w.Correlated() == 2);
}

// Bounded depth: overflow is dropped and counted, never matched.
void TestOverflow()
{
    ApiWatch w;
    bool all = true;
    for (int i = 0; i < ApiWatch::kMaxFrames; i++)
    {
        all = w.Push(0x4000 + i, 240 - i, (unsigned)i, 100 + i) && all;
    }
    Expect("overflow_filled", all && w.Depth() == ApiWatch::kMaxFrames);
    Expect("overflow_refused", !w.Push(0x5000, 230, 99, 200));
    Expect("overflow_counted", w.Dropped() == 1);
}

// Cycle end: residual frames become unmatched, and the next cycle starts empty.
void TestFinish()
{
    ApiWatch w;
    w.Push(0x4935, 249, 30, 100);
    w.Push(0x4930, 248, 31, 101);
    w.Finish();
    Expect("finish_unmatched", w.Unmatched() == 2);
    Expect("finish_empty", w.Depth() == 0);
    ApiWatchResult r = w.Observe(0x4931, 248, 102, true);
    Expect("finish_no_carry_over", r.kind == ApiWatchResult::NONE);
}

// Entry validation: only a JSR shape with MPR1 mapped and the caller's
// continuation on the stack may create a frame.
void TestValidJsrEntry()
{
    Expect("jsr_valid", ApiWatch::ValidJsrEntry(2, true, 0x4935, 0x4933));
    Expect("jsr_reject_jmp", !ApiWatch::ValidJsrEntry(0, true, 0x4935, 0x4933));
    Expect("jsr_reject_irq_shape", !ApiWatch::ValidJsrEntry(3, true, 0x4935, 0x4933));
    Expect("jsr_reject_mpr1", !ApiWatch::ValidJsrEntry(2, false, 0x4935, 0x4933));
    Expect("jsr_reject_ret", !ApiWatch::ValidJsrEntry(2, true, 0x4936, 0x4933));
}

// Window edges: delta 0 and 2 are anomalies, delta 4 is outside and resyncs.
void TestWindowEdges()
{
    {
        ApiWatch w;
        w.Push(0x4935, 249, 40, 100);
        ApiWatchResult r = w.Observe(0x4935, 249, 101, true);
        Expect("edge_delta0_anomaly", r.kind == ApiWatchResult::ANOMALY && r.delta == 0);
        Expect("edge_delta0_popped", w.Depth() == 0 && w.Anomaly() == 1);
    }
    {
        ApiWatch w;
        w.Push(0x4935, 249, 41, 100);
        ApiWatchResult r = w.Observe(0x4937, 249, 101, true);
        Expect("edge_delta2_anomaly", r.kind == ApiWatchResult::ANOMALY && r.delta == 2);
    }
    {
        ApiWatch w;
        w.Push(0x4935, 249, 42, 100);
        ApiWatchResult r = w.Observe(0x4939, 249, 101, true);
        Expect("edge_delta4_resync", r.kind == ApiWatchResult::NONE && w.Resync() == 1);
    }
}

// The age bound is exclusive: exactly max_age is still live.
void TestAgeBoundary()
{
    ApiWatch w(10);
    w.Push(0x4935, 249, 43, 100);
    ApiWatchResult r = w.Observe(0x4936, 249, 110, true);
    Expect("age_equal_still_correlated", r.kind == ApiWatchResult::CORRELATED);
}

// A stale top frame is discarded and the live frame beneath matches in the
// same observation (one instruction can both resync and correlate).
void TestResyncThenMatch()
{
    ApiWatch w;
    w.Push(0x4935, 249, 50, 100);
    w.Push(0x4930, 247, 51, 101);
    // Losing the inner frame's correlation taints the outer frame too: without
    // independent structural proof it must not become NORMAL.
    ApiWatchResult r = w.Observe(0x4936, 249, 102, true);
    Expect("resync_then_no_match", r.kind == ApiWatchResult::NONE);
    Expect("resync_then_counts", w.Resync() == 2 && w.Correlated() == 0 && w.Depth() == 0);
}

// Explicit poison drops every frame as resync, never as a return.
void TestDiscardAll()
{
    ApiWatch w;
    w.Push(0x4935, 249, 60, 100);
    w.Push(0x4930, 247, 61, 101);
    w.DiscardAll();
    Expect("discard_all", w.Depth() == 0 && w.Resync() == 2 && w.Unmatched() == 0);
    ApiWatchResult r = w.Observe(0x4936, 249, 102, true);
    Expect("discard_all_no_pair", r.kind == ApiWatchResult::NONE);
}

// 8-bit SP wrap: a numeric comparison cannot decide depth, so invalidate.
void TestSpWrapAmbiguous()
{
    ApiWatch w;
    w.Push(0x4935, 5, 71, 100);
    ApiWatchResult below = w.Observe(0xFA72, 0, 101, true);
    Expect("sp_wrap_below_kept", below.kind == ApiWatchResult::NONE && w.Depth() == 1);
    ApiWatchResult wrap = w.Observe(0xFA73, 255, 102, true);  // 0 -> 255 push wrap
    Expect("sp_wrap_none", wrap.kind == ApiWatchResult::NONE);
    Expect("sp_wrap_resync", w.Resync() >= 1 && w.Depth() == 0 && w.Correlated() == 0);
}

// Losing the MPR1 mapping discards frames, and a later restore does not revive.
void TestMpr1LossNoRevive()
{
    ApiWatch w;
    w.Push(0x4935, 249, 72, 100);
    ApiWatchResult r = w.Observe(0x4936, 249, 101, false);
    Expect("mpr1_loss_none", r.kind == ApiWatchResult::NONE);
    Expect("mpr1_loss_resync", w.Resync() == 1 && w.Depth() == 0);
    ApiWatchResult later = w.Observe(0x4936, 249, 102, true);
    Expect("mpr1_restore_no_revive", later.kind == ApiWatchResult::NONE && w.Correlated() == 0);
}

// Bounded, value-free diff: coalesced ranges, exact count, explicit truncation.
void TestMemDelta()
{
    const unsigned char before[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    const unsigned char after[8]  = {1, 9, 9, 4, 0, 6, 7, 8};
    MemDeltaRange ranges[4];
    MemDeltaResult r = MemDeltaDiff(before, after, 8, ranges, 4);
    Expect("mem_delta_changed", r.changed == 3 && r.ranges == 2 && !r.truncated);
    Expect("mem_delta_range0", ranges[0].start == 1 && ranges[0].end == 3);
    Expect("mem_delta_range1", ranges[1].start == 4 && ranges[1].end == 5);
    // The count stays exact when the range output is capped.
    MemDeltaRange one[1];
    MemDeltaResult capped = MemDeltaDiff(before, after, 8, one, 1);
    Expect("mem_delta_capped", capped.changed == 3 && capped.ranges == 1 && capped.truncated);
    // Identical snapshots and empty inputs yield no change.
    MemDeltaResult same = MemDeltaDiff(before, before, 8, ranges, 4);
    Expect("mem_delta_same", same.changed == 0 && same.ranges == 0 && !same.truncated);
    MemDeltaResult empty = MemDeltaDiff(nullptr, nullptr, 0, ranges, 4);
    Expect("mem_delta_empty", empty.changed == 0 && empty.ranges == 0);
}

// A before/after pair is evidence only when both captures exist and match the
// expected region size: an unavailable or resized capture is never no-change.
void TestMemDeltaPairValidity()
{
    const unsigned char zeros[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    const unsigned char one[8]   = {0, 1, 0, 0, 0, 0, 0, 0};
    // Unavailable capture (null or empty) on either side.
    Expect("mem_delta_pair_null_before",
           MemDeltaCheckPair(nullptr, 8, zeros, 8, 8) == MEM_DELTA_UNAVAILABLE);
    Expect("mem_delta_pair_null_after",
           MemDeltaCheckPair(zeros, 8, nullptr, 8, 8) == MEM_DELTA_UNAVAILABLE);
    Expect("mem_delta_pair_empty_both",
           MemDeltaCheckPair(nullptr, 0, nullptr, 0, 8) == MEM_DELTA_UNAVAILABLE);
    // An unavailable capture next to an all-zero array is NOT a no-change
    // observation (the old zero-fill made these indistinguishable).
    Expect("mem_delta_pair_unavailable_not_no_change",
           MemDeltaCheckPair(nullptr, 0, zeros, 8, 8) != MEM_DELTA_VALID);
    // Size mismatch against the expected region size, and a size change
    // between the entry and return captures.
    Expect("mem_delta_pair_size_mismatch",
           MemDeltaCheckPair(zeros, 8, one, 4, 8) == MEM_DELTA_SIZE_MISMATCH);
    Expect("mem_delta_pair_size_changed",
           MemDeltaCheckPair(zeros, 8, one, 16, 8) == MEM_DELTA_SIZE_MISMATCH);
    Expect("mem_delta_pair_expected_unknown",
           MemDeltaCheckPair(zeros, 8, zeros, 8, 0) == MEM_DELTA_SIZE_MISMATCH);
    // Valid pairs: no change and change are both real observations.
    Expect("mem_delta_pair_valid_no_change",
           MemDeltaCheckPair(zeros, 8, zeros, 8, 8) == MEM_DELTA_VALID);
    Expect("mem_delta_pair_valid_change",
           MemDeltaCheckPair(zeros, 8, one, 8, 8) == MEM_DELTA_VALID);
    MemDeltaRange ranges[4];
    MemDeltaResult same = MemDeltaDiff(zeros, zeros, 8, ranges, 4);
    Expect("mem_delta_pair_valid_no_change_count", same.changed == 0 && same.ranges == 0);
    MemDeltaResult diff = MemDeltaDiff(zeros, one, 8, ranges, 4);
    Expect("mem_delta_pair_valid_change_count", diff.changed == 1 && diff.ranges == 1);
}
}  // namespace

int main()
{
    TestNormal();
    TestAnomaly();
    TestStaleByStackAbove();
    TestStaleByConsumed();
    TestInsideCallKeepsFrame();
    TestAgeBound();
    TestNested();
    TestOverflow();
    TestFinish();
    TestValidJsrEntry();
    TestWindowEdges();
    TestAgeBoundary();
    TestResyncThenMatch();
    TestDiscardAll();
    TestSpWrapAmbiguous();
    TestMpr1LossNoRevive();
    TestMemDelta();
    TestMemDeltaPairValidity();
    std::printf("%s api_watch_selftest failures=%d\n", g_failures == 0 ? "OK" : "FAILED", g_failures);
    return g_failures == 0 ? 0 : 1;
}
