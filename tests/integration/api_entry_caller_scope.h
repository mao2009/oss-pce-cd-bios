// Caller-scope classification for the API-entry observer (Issue #1068).
// Pure and dependency-free so the host suite can exercise the classification
// without the pinned core. Both scopes watch only arrivals into the BIOS
// region ($E000-$FFFF); they differ in which caller is eligible:
//
// - CALLER_WRAM_PAYLOAD (default, historical): the PUBLIC IPL load range
//   $3000-$DFFF, i.e. code executed from WRAM.
// - CALLER_BIOS_INTERNAL (opt-in 9th probe argument "internal"): genuine BIOS
//   code $E000-$FFFF *outside* the aligned TABLE window $E000-$E0F2. The scope
//   is EXCLUSIVE: a WRAM payload caller is NOT eligible, and the TABLE window
//   itself is never a caller, so table-internal recursion is not observed.
//   (A return from elsewhere in BIOS that lands in the TABLE window is still
//   a TABLE arrival; the caller predicate cannot distinguish it.)
#ifndef API_ENTRY_CALLER_SCOPE_H
#define API_ENTRY_CALLER_SCOPE_H

static const unsigned kTableBase = 0xE000;
static const unsigned kTableEnd = 0xE0F3;      // 81 slots * 3 bytes ($E000..$E0F2 inclusive)
static const unsigned kPayloadLo = 0x3000;
// PUBLIC IPL loads can reach $DFFF (MPR2..6 regions); watch the whole RAM
// load range up to the BIOS table at $E000.
static const unsigned kPayloadHi = 0xE000;     // exclusive

enum CallerScope { CALLER_WRAM_PAYLOAD = 0, CALLER_BIOS_INTERNAL = 1 };

inline bool caller_in_scope(unsigned from_pc, CallerScope scope) {
    if (scope == CALLER_BIOS_INTERNAL) {
        const bool in_table = from_pc >= kTableBase && from_pc < kTableEnd;
        return from_pc >= kTableBase && !in_table;
    }
    return from_pc >= kPayloadLo && from_pc < kPayloadHi;
}

#endif
