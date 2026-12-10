// Behavioral self-test for the bounded watch state machine (Issue #1149 / PR #1148).
// Built and run by tests/host/test_api_entry_observer.py with g++.
// Prints one PASS/FAIL line per case and exits non-zero on any failure.
#include "api_watch.h"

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
    Expect("normal_push", w.Push(0x4935, 249, 7, 100));
    ApiWatchResult r = w.Observe(0x4936, 249, 101, 0x60, true);
    Expect("normal_kind", r.kind == ApiWatchResult::NORMAL);
    Expect("normal_delta", r.delta == 1);
    Expect("normal_seq", r.seq == 7);
    Expect("normal_depth", w.Depth() == 0);
    Expect("normal_count", w.Matched() == 1 && w.Anomaly() == 0);
}

// A return outside the documented RTS delta is correlated but never normal.
void TestAnomaly()
{
    ApiWatch w;
    w.Push(0x4935, 249, 8, 100);
    ApiWatchResult r = w.Observe(0x4938, 249, 101, 0x60, true);
    Expect("anomaly_kind", r.kind == ApiWatchResult::ANOMALY);
    Expect("anomaly_delta", r.delta == 3);
    Expect("anomaly_count", w.Anomaly() == 1 && w.Matched() == 0);
}

// SP above the frame proves the return address was consumed: resync, no RETURN.
void TestStaleByStackAbove()
{
    ApiWatch w;
    w.Push(0x4935, 249, 9, 100);
    ApiWatchResult r = w.Observe(0x6000, 251, 101, 0x60, true);
    Expect("stale_above_none", r.kind == ApiWatchResult::NONE);
    Expect("stale_above_resync", w.Resync() == 1 && w.Depth() == 0);
    // A later coincidental PC/SP match must not pair with the discarded frame.
    ApiWatchResult later = w.Observe(0x4936, 249, 102, 0x60, true);
    Expect("stale_above_no_late_pair", later.kind == ApiWatchResult::NONE && w.Matched() == 0);
}

// SP restored but PC outside the window: the return was consumed uncorrelated.
void TestStaleByConsumed()
{
    ApiWatch w;
    w.Push(0x4935, 249, 10, 100);
    ApiWatchResult r = w.Observe(0x6000, 249, 101, 0x60, true);
    Expect("consumed_none", r.kind == ApiWatchResult::NONE);
    Expect("consumed_resync", w.Resync() == 1 && w.Depth() == 0);
}

// Inside the call with SP below the frame: keep waiting, never resync.
void TestInsideCallKeepsFrame()
{
    ApiWatch w;
    w.Push(0x4935, 249, 11, 100);
    ApiWatchResult r = w.Observe(0xFA72, 245, 101, 0x60, true);
    Expect("inside_none", r.kind == ApiWatchResult::NONE);
    Expect("inside_kept", w.Depth() == 1 && w.Resync() == 0);
}

// Age bound: exposure is bounded when neither SP condition is observable.
void TestAgeBound()
{
    ApiWatch w(10);
    w.Push(0x4935, 249, 12, 100);
    ApiWatchResult r = w.Observe(0xFA72, 245, 111, 0x60, true);
    Expect("age_resync", r.kind == ApiWatchResult::NONE && w.Resync() == 1 && w.Depth() == 0);
}

// Nested calls are LIFO: the inner return pairs first, the outer return after.
void TestNested()
{
    ApiWatch w;
    w.Push(0x4935, 249, 20, 100);
    w.Push(0x4930, 248, 21, 101);
    ApiWatchResult inner = w.Observe(0x4931, 248, 102, 0x60, true);
    Expect("nested_inner", inner.kind == ApiWatchResult::NORMAL && inner.seq == 21);
    ApiWatchResult outer = w.Observe(0x4936, 249, 103, 0x60, true);
    Expect("nested_outer", outer.kind == ApiWatchResult::NORMAL && outer.seq == 20);
    Expect("nested_count", w.Matched() == 2);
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
    ApiWatchResult r = w.Observe(0x4931, 248, 102, 0x60, true);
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
        ApiWatchResult r = w.Observe(0x4935, 249, 101, 0x60, true);
        Expect("edge_delta0_anomaly", r.kind == ApiWatchResult::ANOMALY && r.delta == 0);
        Expect("edge_delta0_popped", w.Depth() == 0 && w.Anomaly() == 1);
    }
    {
        ApiWatch w;
        w.Push(0x4935, 249, 41, 100);
        ApiWatchResult r = w.Observe(0x4937, 249, 101, 0x60, true);
        Expect("edge_delta2_anomaly", r.kind == ApiWatchResult::ANOMALY && r.delta == 2);
    }
    {
        ApiWatch w;
        w.Push(0x4935, 249, 42, 100);
        ApiWatchResult r = w.Observe(0x4939, 249, 101, 0x60, true);
        Expect("edge_delta4_resync", r.kind == ApiWatchResult::NONE && w.Resync() == 1);
    }
}

// The age bound is exclusive: exactly max_age is still live.
void TestAgeBoundary()
{
    ApiWatch w(10);
    w.Push(0x4935, 249, 43, 100);
    ApiWatchResult r = w.Observe(0x4936, 249, 110, 0x60, true);
    Expect("age_equal_still_matched", r.kind == ApiWatchResult::NORMAL);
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
    ApiWatchResult r = w.Observe(0x4936, 249, 102, 0x60, true);
    Expect("resync_then_no_match", r.kind == ApiWatchResult::NONE);
    Expect("resync_then_counts", w.Resync() == 2 && w.Matched() == 0 && w.Depth() == 0);
}

// Explicit poison drops every frame as resync, never as a return.
void TestDiscardAll()
{
    ApiWatch w;
    w.Push(0x4935, 249, 60, 100);
    w.Push(0x4930, 247, 61, 101);
    w.DiscardAll();
    Expect("discard_all", w.Depth() == 0 && w.Resync() == 2 && w.Unmatched() == 0);
    ApiWatchResult r = w.Observe(0x4936, 249, 102, 0x60, true);
    Expect("discard_all_no_pair", r.kind == ApiWatchResult::NONE);
}

// PC/SP agreement without an executed RTS is not return proof.
void TestNonRtsNoNormal()
{
    ApiWatch w;
    w.Push(0x4935, 249, 70, 100);
    ApiWatchResult r = w.Observe(0x4936, 249, 101, 0x4C, true);  // JMP landed there
    Expect("nonrts_none", r.kind == ApiWatchResult::NONE);
    Expect("nonrts_unknown", w.Unknown() == 1 && w.Depth() == 0 && w.Matched() == 0);
    ApiWatchResult later = w.Observe(0x4936, 249, 102, 0x60, true);
    Expect("nonrts_no_late_pair", later.kind == ApiWatchResult::NONE);
}

// 8-bit SP wrap: a numeric comparison cannot decide depth, so invalidate.
void TestSpWrapAmbiguous()
{
    ApiWatch w;
    w.Push(0x4935, 5, 71, 100);
    ApiWatchResult below = w.Observe(0xFA72, 0, 101, 0x20, true);
    Expect("sp_wrap_below_kept", below.kind == ApiWatchResult::NONE && w.Depth() == 1);
    ApiWatchResult wrap = w.Observe(0xFA73, 255, 102, 0x20, true);  // 0 -> 255 push wrap
    Expect("sp_wrap_none", wrap.kind == ApiWatchResult::NONE);
    Expect("sp_wrap_resync", w.Resync() >= 1 && w.Depth() == 0 && w.Matched() == 0);
}

// Losing the MPR1 mapping discards frames, and a later restore does not revive.
void TestMpr1LossNoRevive()
{
    ApiWatch w;
    w.Push(0x4935, 249, 72, 100);
    ApiWatchResult r = w.Observe(0x4936, 249, 101, 0x60, false);
    Expect("mpr1_loss_none", r.kind == ApiWatchResult::NONE);
    Expect("mpr1_loss_resync", w.Resync() == 1 && w.Depth() == 0);
    ApiWatchResult later = w.Observe(0x4936, 249, 102, 0x60, true);
    Expect("mpr1_restore_no_revive", later.kind == ApiWatchResult::NONE && w.Matched() == 0);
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
    TestNonRtsNoNormal();
    TestSpWrapAmbiguous();
    TestMpr1LossNoRevive();
    std::printf("%s api_watch_selftest failures=%d\n", g_failures == 0 ? "OK" : "FAILED", g_failures);
    return g_failures == 0 ? 0 : 1;
}
