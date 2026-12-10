// Bounded watch state machine for the API-entry observer (Issue #1149 / PR #1148).
//
// Pure logic, no emulator dependency: the probe feeds it one validated JSR entry
// and one post-instruction CPU state per executed instruction. It exists so the
// RETURN correlation can be tested behaviorally (tests/integration/api_watch_selftest.cpp)
// instead of only by source-string inspection.
//
// Identity argument for a watch frame:
// - a frame is created only for a validated JSR (stack delta 2, MPR1=$F8 and the
//   stacked word equal to caller_pc+2 -- the caller check lives in the probe);
// - while the frame is live, SP can only be at or below the caller's SP: a JSR
//   pushes two bytes and RTS pops them;
// - therefore SP > frame.sp proves the frame's return address was consumed (or
//   the stack was reset), and SP == frame.sp with PC outside [R, R+3] proves the
//   return was consumed without being correlated. Both invalidate the frame
//   conservatively: they are counted as resync and never emitted as a RETURN;
// - an age bound limits exposure when neither condition is observable.
// A frame is reported as NORMAL only when the executed instruction is an RTS
// (opcode $60) and the resumption is at delta 1 (RTS adds one to the stacked
// address); deltas 0, 2 and 3 after an RTS are reported as ANOMALY, never
// normal. PC/SP agreement without an executed RTS is not return proof: the
// frame is discarded and counted as unknown. A return outside [R, R+3] is
// indistinguishable from an already-consumed return at this interface, so it
// is discarded as resync (UNKNOWN), never reported as normal.
//
// SP is 8-bit: only signed differences in (0, 128] are treated as "above the
// frame". A difference above 128 is ambiguous (wrap) and invalidates the frame
// conservatively. A live frame also requires MPR1 to stay mapped to work RAM;
// any change (even a later restore) discards every frame.
//
// When a frame is invalidated, the remaining frames are discarded too: losing
// one correlation is not independent structural proof for the outer frames.
#ifndef API_WATCH_H
#define API_WATCH_H

struct ApiWatchResult
{
    enum Kind { NONE, NORMAL, ANOMALY };
    Kind kind = NONE;
    unsigned seq = 0;
    unsigned ret_pc = 0;
    unsigned delta = 0;
};

class ApiWatch
{
public:
    static const int kMaxFrames = 8;

    explicit ApiWatch(long max_age = 10000000) : m_max_age(max_age) {}

    // A frame may be created only for a validated JSR entry: the stack delta of
    // a JSR, MPR1 mapped to work RAM, and the stacked word equal to the
    // caller's continuation (JSR pushes caller+2).
    static bool ValidJsrEntry(unsigned stack_delta, bool mpr1_ok,
                              unsigned stacked_ret, unsigned caller_pc)
    {
        return stack_delta == 2 && mpr1_ok && stacked_ret == caller_pc + 2;
    }

    // Register a validated JSR entry. False means the bounded depth is full;
    // the caller counts that as a dropped frame, never as a return.
    bool Push(unsigned return_address, unsigned caller_sp, unsigned seq, long step)
    {
        if (m_depth == kMaxFrames)
        {
            m_dropped++;
            return false;
        }
        Frame& f = m_frames[m_depth++];
        f.ret = return_address;
        f.sp = caller_sp;
        f.seq = seq;
        f.step = step;
        return true;
    }

    // Feed the post-instruction PC/SP plus the opcode of the instruction just
    // executed and the current MPR1 assumption. Returns the correlated return,
    // if any.
    ApiWatchResult Observe(unsigned pc, unsigned sp, long step, unsigned opcode, bool mpr1_ok)
    {
        ApiWatchResult result;
        if (m_depth == 0)
        {
            return result;
        }
        // The stack mapping assumption is gone: discard, and never revive,
        // even if MPR1 is restored later.
        if (!mpr1_ok)
        {
            DiscardAll();
            return result;
        }
        // 8-bit SP wrap across $00/$FF makes the numeric depth undecidable:
        // discard conservatively instead of guessing (never a NORMAL).
        if (m_have_prev && ((m_prev_sp == 0 && sp == 255) || (m_prev_sp == 255 && sp == 0)))
        {
            m_resync += m_depth;
            m_depth = 0;
            m_prev_sp = sp;
            return result;
        }
        m_prev_sp = sp;
        m_have_prev = true;
        // Invalidate from the top: dead frames are discarded before any match,
        // so a stale frame can never pair with a later unrelated return.
        bool resynced = false;
        while (m_depth > 0)
        {
            const Frame& f = m_frames[m_depth - 1];
            const int raw = (sp - f.sp) & 0xFF;
            const int diff = raw >= 128 ? raw - 256 : raw;  // signed 8-bit depth
            const bool sp_above = diff > 0;
            const bool too_deep = diff < -64;   // deeper than any bounded API: uncertain
            const bool consumed = diff == 0 && !(pc >= f.ret && pc <= f.ret + 3);
            const bool too_old = step - f.step > m_max_age;
            if (!(sp_above || too_deep || consumed || too_old))
            {
                break;
            }
            m_resync++;
            m_depth--;
            resynced = true;
        }
        if (resynced)
        {
            // One lost correlation taints the outer frames: no independent
            // structural proof exists, so they are discarded as resync too.
            m_resync += m_depth;
            m_depth = 0;
            return result;
        }
        const Frame& f = m_frames[m_depth - 1];
        if (sp == f.sp && pc >= f.ret && pc <= f.ret + 3)
        {
            if (opcode != 0x60)  // not an executed RTS: agreement is not proof
            {
                m_unknown++;
                DiscardAll();
                return result;
            }
            result.delta = pc - f.ret;
            result.kind = result.delta == 1 ? ApiWatchResult::NORMAL : ApiWatchResult::ANOMALY;
            result.seq = f.seq;
            result.ret_pc = pc;
            if (result.kind == ApiWatchResult::NORMAL)
            {
                m_matched++;
            }
            else
            {
                m_anomaly++;
            }
            m_depth--;
        }
        return result;
    }

    // Conservative poison: drop every live frame as resync. Used when a new
    // validated call cannot be tracked (bounded depth or record cap), so no
    // live frame can pair with a later unrelated return.
    void DiscardAll()
    {
        m_resync += m_depth;
        m_depth = 0;
    }

    // Cycle end: every residual frame is uncorrelated.
    void Finish()
    {
        m_unmatched += m_depth;
        m_depth = 0;
    }

    int Depth() const { return m_depth; }
    long Matched() const { return m_matched; }
    long Anomaly() const { return m_anomaly; }
    long Resync() const { return m_resync; }
    long Unknown() const { return m_unknown; }
    long Dropped() const { return m_dropped; }
    long Unmatched() const { return m_unmatched; }

private:
    struct Frame
    {
        unsigned ret;
        unsigned sp;
        unsigned seq;
        long step;
    };

    Frame m_frames[kMaxFrames] = {};
    int m_depth = 0;
    long m_max_age;
    long m_matched = 0;
    long m_anomaly = 0;
    long m_resync = 0;
    long m_unknown = 0;
    unsigned m_prev_sp = 0;
    bool m_have_prev = false;
    long m_dropped = 0;
    long m_unmatched = 0;
};

#endif
