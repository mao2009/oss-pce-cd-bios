// Bounded, value-free memory delta for the API-entry observer (Issue #84).
//
// Pure logic, no emulator dependency: given two byte snapshots of the same
// physical array, report how many bytes changed and coalesce consecutive
// changed offsets into half-open [start, end) ranges. Values are never copied
// out, so a caller can publish which locations an API touched without
// publishing guest content (commercial-boundary safe).
//
// Bounded by construction: at most max_ranges ranges are written; the changed
// count is always exact over the full array, and truncated is set when further
// changed bytes existed beyond the written ranges. Callers must size the
// output array themselves.
//
// A diff is only evidence when both snapshots are real captures of the same
// region: MemDeltaCheckPair gates that before MemDeltaDiff is called. An
// unavailable capture (null, empty) is never treated as a zero-filled array, so
// "changed == 0" can never describe a missing snapshot.
#ifndef MEM_DELTA_H
#define MEM_DELTA_H

struct MemDeltaRange
{
    unsigned start;
    unsigned end;
};

struct MemDeltaResult
{
    unsigned changed;
    unsigned ranges;
    bool truncated;
};

// Validity of a before/after capture pair for one region of expected_size
// bytes. UNAVAILABLE: a side has no capture at all. SIZE_MISMATCH: a side was
// captured with a size other than expected_size (including a size change
// between the two captures). Only VALID pairs may be diffed and reported.
enum MemDeltaValidity
{
    MEM_DELTA_VALID = 0,
    MEM_DELTA_UNAVAILABLE,
    MEM_DELTA_SIZE_MISMATCH,
};

inline MemDeltaValidity MemDeltaCheckPair(const unsigned char* before, unsigned before_size,
                                          const unsigned char* after, unsigned after_size,
                                          unsigned expected_size)
{
    if (before == nullptr || after == nullptr || before_size == 0 || after_size == 0)
    {
        return MEM_DELTA_UNAVAILABLE;
    }
    if (expected_size == 0 || before_size != expected_size || after_size != expected_size)
    {
        return MEM_DELTA_SIZE_MISMATCH;
    }
    return MEM_DELTA_VALID;
}

static const unsigned kMemDeltaMaxRanges = 64;

inline MemDeltaResult MemDeltaDiff(const unsigned char* before, const unsigned char* after,
                                   unsigned size, MemDeltaRange* out, unsigned max_ranges)
{
    MemDeltaResult result = {0, 0, false};
    if (before == nullptr || after == nullptr || out == nullptr || size == 0)
    {
        return result;
    }
    unsigned i = 0;
    while (i < size)
    {
        if (before[i] == after[i])
        {
            i++;
            continue;
        }
        const unsigned start = i;
        while (i < size && before[i] != after[i])
        {
            i++;
            result.changed++;
        }
        if (result.ranges < max_ranges)
        {
            out[result.ranges].start = start;
            out[result.ranges].end = i;
            result.ranges++;
        }
        else
        {
            result.truncated = true;
        }
    }
    return result;
}

#endif
