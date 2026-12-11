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
// output array themselves; null snapshots with size 0 are the empty array.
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
