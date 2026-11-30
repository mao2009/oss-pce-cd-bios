// Shared TRACE_SCSI drain feed (Wave13 R2-3).
//
// The exact loop-top/terminal drain algorithm used by
// geargrafx_frameaware_run_table_probe.cpp, factored as a template so the
// pinned real-core producer and the deterministic fault-injection unit tests
// execute the SAME source (no forked copy):
//   - the probe instantiates it with the real TraceLogger;
//   - tests/integration/test_frameaware_drain_feed.py instantiates it with a
//     scripted FakeTrace exposing the identical GetTotalLogged/GetCapacity/
//     GetCount/GetEntry call sequence.
//
// CONSUMPTION-FRAME semantics: entries are attributed to the drain-site
// position, not to the exact event frame; the exact core clock travels per
// detail in event_cycle. Gap/discontinuity handling is fail-closed inside
// FusedCdTimeline (NOT_MEASURED + LOWER_BOUND, NOT_OBTAINED activity).
#ifndef OSS_PCE_CD_BIOS_TRACE_DRAIN_FEED_H
#define OSS_PCE_CD_BIOS_TRACE_DRAIN_FEED_H

#include "geargrafx_fused_cd_timeline.h"
#include "trace_logger.h"

struct TraceDrainCursor {
    unsigned long long observed;  // next TotalLogged index to consume
    unsigned capacity;            // capacity baseline for discontinuity check
};

template <typename TraceT>
inline void drain_trace_feed(TraceT* trace, TraceDrainCursor& cur,
                             FusedCdTimeline& tl,
                             const char* cycle, long pos) {
    unsigned long long total = trace->GetTotalLogged();
    unsigned capacity = trace->GetCapacity();
    unsigned count = trace->GetCount();
    if (total < cur.observed || capacity != cur.capacity) {
        tl.note_discontinuity();
        cur.observed = total;
        cur.capacity = capacity;
        return;
    }
    unsigned long long first = total > capacity ? total - capacity : 0;
    unsigned long long retained = total <= capacity ? total : capacity;
    if ((unsigned long long)count != retained) {
        tl.note_discontinuity();
        cur.observed = total;
        return;
    }
    if (cur.observed < first) {
        tl.note_core_gap((unsigned long)(first - cur.observed));
        cur.observed = first;
    }
    for (; cur.observed < total; ++cur.observed) {
        const GG_Trace_Entry& entry =
            trace->GetEntry((unsigned)(cur.observed - first));
        if (entry.type != TRACE_SCSI) continue;
        tl.note_scsi_event(cycle, pos,
                           (unsigned long long)entry.cycle,
                           (unsigned)entry.scsi.event,
                           (unsigned)entry.scsi.command,
                           (unsigned)entry.scsi.param,
                           (unsigned)entry.scsi.status,
                           (int)entry.scsi.phase);
    }
}

#endif
