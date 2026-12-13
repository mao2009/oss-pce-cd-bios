// Verification-only API-entry observer for Issue #635 (DEV-only measurement).
// Single-steps the pinned Geargrafx core and records the first control transfers
// from the IPL payload (RAM $3000-$DFFF, the PUBLIC load range) into the BIOS
// region ($E000-$FFFF).
// It never writes guest RAM, never edits registers, never injects interrupts and
// never reads MMIO: state is read via pinned-core state pointers only. Stack
// return validation is done internally: the APICALL record emits only a boolean
// match (return_matches_caller) plus a status (MATCH/MISMATCH/UNKNOWN). The
// opt-in RETURN record additionally reports the observed return PC and delta;
// stack bytes are never emitted.
// Optional non-invasive VDC snapshot (vdc=1, default 0): at each APICALL entry
// the probe also records VDC AR/CR(R05)/RCR(R06)/SR via
// HuC6270::GetState() pointers only. This performs no MMIO status reads
// (unlike the destructive status path, which clears SR and deasserts IRQ1),
// no guest writes, no
// register edits, no IRQ inject, no extra steps and no event-time change.
// Commercial output stays structural (integer fields only, no RAM dumps).
//
// Opt-in observation controls (environment only, default off; unset means the
// historical behavior is unchanged):
// - OSS_PCE_PROBE_RUN_PULSE = none | once | periodic: press RUN on controller 1 for
//   100k steps (once at step 100k; periodic every 1M) and release it 100k
//   steps later, through the core Input API. A genuine System Card BIOS waits
//   for RUN before it starts the disc; without the pulse it never reaches the
//   game API path. The key is injected into the emulated input port only; no
//   guest RAM, CPU register or interrupt is written.
// - OSS_PCE_PROBE_WATCH_SLOT = 0..80: record APICALL entries for one TABLE slot
//   only (the full-range aggregates and the 81-slot histogram are unaffected)
//   and emit a RETURN record with the post-return A/X/Y/P/SP/MPR. Only JSR
//   entries (stack delta 2) are watched; the stacked word R is the address the
//   caller's JSR pushed, and RTS resumes at R+1. RETURN is emitted when SP is
//   restored and PC is within [R, R+3]; ret_kind is "correlated" only for delta 1
//   and "anomaly" otherwise, so a modified return address is visible, never
//   assumed. Under the filter the persisted seq window is not contiguous:
//   apicall_valid_start/end are -1 and apicall_coverage is "filtered"; the
//   accounting invariant is apicall_total == recorded + dropped + filtered.
// Unknown values are refused (exit 2); nothing is guessed.
//
// Event-loss contract (Issue #635 follow-up: cap-64 cause/scope + bounded fix).
// Cause/scope (confirmed): max_apicalls (argv[6], 1..64, default 8) bounds how
// many WRAM->BIOS transfers are *recorded* per cold/warm cycle. The probe keeps
// only the first-N transfers as APICALL records; over-cap transfers are dropped
// and counted (RUN apicall_dropped, apicall_truncated true iff dropped>0). The
// record rate is therefore at most 64 APICALL records per cycle by design, and
// the cap is per-cycle (counters reset in run_once for cold, then warm).
// Bounded fix (this file): the record cap is kept (no unbounded buffering),
// but every transfer is still *aggregated* in fixed memory so no event is
// silently lost:
// - Per-cycle totals: apicall_total (all transfers), apicall_table_total /
//   apicall_nontable_total (independent TABLE/non-TABLE counters), and a fixed
//   81-entry per-slot TABLE histogram (apicall_table_hist). Fixed memory
//   (~81 longs + a few counters, reset per cycle); no per-event allocation.
// - Windowed sequence numbers: each APICALL record carries seq (global 0-based
//   ordinal of the transfer within its cycle) and record_index (0-based index
//   among recorded records; equals seq under first-N retention).
// - Explicit valid-range record: RUN apicall_valid_start/apicall_valid_end
//   (half-open [start,end) over seq space) + apicall_recorded + apicall_capacity
//   describe exactly which seq window was persisted.
// - Distinct drop vs stop reasons: RUN reason/halt_confirmed still describe why
//   the *run* stopped (halt name/budget); RUN apicall_coverage describes the
//   *trace* ("complete" vs "dropped-capacity") so a halted run with a
//   truncated trace is never mistaken for full coverage. Legacy
//   apicall_truncated/apicall_dropped are preserved unchanged (additive schema).
//   Invariants: truncated == (dropped>0) == (total>recorded);
//   valid_end-valid_start == recorded; table+nontable == total;
//   sum(hist) == table_total.
// - No silent truncation: any dropped>0 forces truncated=true and
//   coverage="dropped-capacity".
// Full per-event persistence beyond the cap (e.g. size-capped streaming JSONL
// to a caller-specified outside-repo file with checkpoint/rotation) is
// deliberately NOT added here: it would widen the commercial output boundary
// (new path validation surface) for no additional safety. The aggregation
// above guarantees full-range TABLE-event counts + drop detection, which is the
// required minimum.
//
// B1 exact-once budget-final drain (this file): the loop-top watch aggregates
// the transition that LANDED at the current step, so the budget-final (or
// halt-break pending) instruction's transition was never aggregated. The fix
// drains the pending transition exactly once at cycle exit from pre/post
// execution states (arrival_step == step is fresh: loop tops ran with smaller
// steps), with no extra guest instruction executed, no duplicate, and
// halt->halt self-transitions filtered to a no-op by the same predicate.
// Cold and warm cycles each drain before ResetMedia(true) separates them; the
// cold cycle starts from the pre-stepping check state (SEI + PC advance) and
// the warm cycle re-reads post-reset state explicitly at run_once entry.
//
// B2 validity (this file, adjudicated rule beta): detector_valid_over_full_range
// states the observation-establishment conditions -- single-step execution
// confirmed (cold SEI + PC-advance check; warm post-reset re-read), the watch
// predicate evaluable over the full logical caller range ($3000-$DFFF) x
// aligned TABLE entries ($E000 + 3k, k = 0..80), and cap-independent
// aggregation drained exactly once. table_complete means those aggregates cover
// every executed eligible transition of THIS cycle only -- NOT game-boot completion.
// Detection range: logical caller PC in [$3000, $E000) x aligned
// TABLE entry PCs in [$E000, $E0F3) step 3; $E0F3+ and misaligned entries are
// non-table. Consumer rule (beta), same as the table probe: ZERO_OBSERVED iff
// detector_valid_over_full_range==True AND table_complete==True AND
// apicall_table_total==0 (TABLE_OBSERVED iff the flags hold and the total is
// nonzero) -- regardless of halt-confirmation, stop reason, or detail-cap
// truncation, because aggregation precedes the cap and is lossless over the
// executed range. Only detector-invalid runs are UNOBSERVABLE, never zero.
// What stays forbidden: per-transfer DETAIL distributions beyond the recorded
// [valid_start, valid_end) window (they additionally require an untruncated
// window: apicall_coverage "complete"); halt-reaching claims from a budget
// stop; game-boot completion claims. Progress-not-stuck support is cited in
// the table probe header (linear nontable growth, constant first-transfer
// step, cold/warm identity). Normal budget stop (reason "budget") and
// detail-record-cap truncation (apicall_coverage "dropped-capacity") are
// distinct fields and MUST NOT be conflated: reason describes why the run
// stopped, coverage describes whether the persisted APICALL window is
// complete.
//
// Read trace (this derivative probe, Issue #84 follow-up): while a watched
// $4A call is live (validated JSR entry .. correlated continuation candidate)
// the probe installs pinned-core READ breakpoints on work RAM, CD-ROM RAM and
// backup RAM and records the last read address of each executed instruction
// with the MPR snapshot at the hit. The pinned core reports the address of
// the INSTRUCTION that performed the read (its breakpoint-hit address is the
// opcode address), not the data address, so a record identifies which
// instruction read a traced region, not which offset it read.
// Breakpoints are observation hooks only:
// they change no guest register, RAM byte or instruction. Addresses are the
// pinned core's physical offsets (WRAM/BRAM offset in the 8 KiB/2 KiB array,
// CD-ROM RAM physical address); no memory value is read or emitted. Reads
// from the BIOS ROM cannot be separated from instruction fetch and are not
// traced; only one read address per instruction is visible (the core keeps
// the last hit). The trace is emitted as an additive "reads" array inside the
// RETURN record, so the existing Python parser (geargrafx_api_entry.py) keeps
// working unchanged.
//
// Read-trace validity (R-1, this file): a read trace is evidence only when its
// observation machinery is proven to work, so every AddBreakpoint and
// RemoveBreakpointRange return is checked. Any refused arming, failed disarm,
// per-call entry-capacity overflow, or hit that cannot be attributed to the
// executed instruction makes the trace INVALID (never "no reads"). Each RETURN
// carries read_valid plus the armed range set; each RUN carries read_trace_valid
// for the whole cycle. read_trace_valid is independent of
// detector_valid_over_full_range (which is the APICALL single-step validity).
// A natural-path positive control arms exactly the requested hooks for a bounded
// window at cycle start and requires at least one read hit before the trace may
// be called valid. Because the core exposes neither the matched breakpoint type
// nor the data address, one hit proves that the read-hook path fired, not that
// every armed region was exercised: WRAM/stack firing is proven by the boot and
// return stack accesses, while CD-ROM RAM and backup RAM hooks are only proven
// armed unless a natural read of those regions occurs. Region-specific runs
// whose positive control never fires are reported INVALID, not "zero reads".
// Window boundaries: hooks are armed at the validated JSR entry (before the
// first $4A instruction) and removed after the correlated/anomaly return
// instruction has been recorded; a window that never closes is emitted as
// ret_kind "unterminated" with its reads, counted, and marked invalid. A nested
// push never clears an outer window's reads.
// Output contract (commercial fail-closed at the C++ boundary):
// - APICALL: structural values only (addresses, slot, SP delta, entry regs,
//   MPR, IDR/IRR, return booleans, seq/record_index/capacity ints, optional VDC
//   ints). No guest RAM bytes in either mode.
// - RUN/HIT dumps (result_hex/buffer_hex/buffer_head_hex): SYNTHETIC mode only.
//   COMMERCIAL mode generates no RAM dumps at all (no hex() calls), so nothing
//   can leak via stdout/logs even before Python filtering.
#include "geargrafx_core.h"
#include "huc6270.h"
#include "huc6280.h"
#include "memory.h"
#include "media.h"
#include "cdrom.h"
#include "scsi_controller.h"
#include "api_watch.h"
#include "api_entry_caller_scope.h"
#include <fstream>
#include <iterator>
#include <vector>
#include <map>
#include <set>
#include <string>
#include <cstring>
#include <cstdio>
#include <cstdlib>

static const unsigned kResultOffset = 0x300;   // CPU $2300 in WRAM array
static const unsigned kBufferOffset = 0x800;   // CPU $2800
static const unsigned kBufferBytes = 6144;
static const long kHaltConfirmSteps = 64;
// Read-trace bounds (see the read-trace contract in the header).
static const long kReadPositiveControlSteps = 8000000;  // natural-path hook check ceiling
static const size_t kReadCapacity = 4096;               // per-call read entries retained
// Caller ranges live in api_entry_caller_scope.h (shared with the host test):
// kPayloadLo/kPayloadHi for the default WRAM payload scope, kTableBase/
// kTableEnd for the TABLE window. Loader code itself lives at $F000+ (BIOS
// region), so it is never counted as a payload caller.

int main(int argc, char** argv) {
    // argv: probe rom cue labels max_steps mode [max_apicalls] [vdc_snapshot] [internal]
    // (synthetic|commercial). max_apicalls is an optional bounded APICALL
    // capacity (default 8, allowed 1..64). It only widens how many
    // payload->BIOS transfers are recorded; the watch location, halt logic,
    // commercial output gating, and every other default are unchanged.
    // Unbounded capture stays prohibited: over-capacity transfers are dropped
    // and counted (apicall_dropped), never buffered. Independent of the cap,
    // fixed-memory aggregate counters (total, table/non-table, 81-slot hist)
    // account for the full range every cycle.
    // vdc_snapshot is an optional non-invasive VDC observation flag (default 0,
    // allowed 0..1). When 1, each APICALL record additionally carries
    // vdc_ar/vdc_cr/vdc_rcr/vdc_sr read via GetState() pointers only (no MMIO,
    // no SR-clear side effect, no extra steps). Default 0 preserves the
    // historical 6/7-argument behavior byte-for-byte. internal is an optional
    // 9th argument (see api_entry_caller_scope.h): it *replaces* the WRAM
    // payload caller with the EXCLUSIVE BIOS-internal scope, and is never an
    // authored call into a specific slot.
    if (argc != 6 && argc != 7 && argc != 8 && argc != 9) return 2;
    unsigned max_apicalls = 8;
    bool vdc_snapshot = false;
    bool internal_caller = false;
    if (argc >= 7) {
        const char* caparg = argv[6];
        if (caparg == nullptr || *caparg == '\0') return 2;
        char* capend = nullptr;
        long capval = std::strtol(caparg, &capend, 10);
        if (capend == caparg || *capend != '\0' || capval < 1 || capval > 64) return 2;
        max_apicalls = (unsigned)capval;
    }
    // argc >= 8 (not == 8): with the 9th "internal" argument present, argv[7]
    // is still the VDC flag and must be parsed/validated, never ignored.
    if (argc >= 8) {
        const char* vdcarg = argv[7];
        if (vdcarg == nullptr || *vdcarg == '\0') return 2;
        char* vdcend = nullptr;
        long vdcval = std::strtol(vdcarg, &vdcend, 10);
        if (vdcend == vdcarg || *vdcend != '\0' || (vdcval != 0 && vdcval != 1)) return 2;
        vdc_snapshot = (vdcval == 1);
    }
    if (argc == 9) {
        const char* scope = argv[8];
        if (scope == nullptr || std::strcmp(scope, "internal") != 0) return 2;
        internal_caller = true;
    }
    std::string mode = argv[5];
    bool commercial = false;
    if (mode == "synthetic") commercial = false;
    else if (mode == "commercial") commercial = true;
    else return 2;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    std::vector<u8> rom((std::istreambuf_iterator<char>(input)), {});
    std::string disc = argv[2];
    bool have_disc = disc != "-";
    long max_steps = std::atol(argv[4]);
    // Bounded budget ceiling: 2e9 steps keeps every invocation finite while
    // permitting extended genuine-BIOS observation (320M/640M/1280M). The
    // caller timeout remains the operative bound; emulation cost is linear.
    if (max_steps < 1 || max_steps > 2000000000L) return 2;
    std::map<std::string, unsigned> labels;
    {
        std::ifstream file(argv[3]);
        if (!file) return 2;
        std::string name; unsigned address;
        while (file >> name >> std::hex >> address) labels[name] = address;
    }
    std::vector<std::string> halts = {"cd_halt_ok", "cd_halt_fail", "cd_unexpected_interrupt"};
    if (labels.count("api_unimplemented")) halts.push_back("api_unimplemented");
    for (const auto& needed : halts)
        if (!labels.count(needed)) return 2;

    GeargrafxCore core;
    core.Init(nullptr);
    if (have_disc) {
        if (!core.LoadBiosFromBuffer(rom.data(), rom.size(), true)) return 3;
        if (!core.LoadMedia(disc.c_str())) return 4;
    } else {
        core.GetMedia()->SetCDROMType(GG_CDROM_STANDARD);
        if (!core.LoadHuCardFromBuffer(rom.data(), (int)rom.size(), "api-entry-card.pce")) return 3;
        if (!core.GetMedia()->IsCDROMHardwareEnabled() || core.GetMedia()->IsCDROM()) return 7;
    }
    auto processor = core.GetHuC6280();
    auto cpu = processor->GetState();
    auto memory = core.GetMemory();
    auto scsi = core.GetScsiController()->GetState();
    auto cdrom = core.GetCDROM()->GetState();
    // Opt-in observation controls (environment; default off).
    int run_pulse = 0;
    if (const char* pulse_env = std::getenv("OSS_PCE_PROBE_RUN_PULSE")) {
        std::string value(pulse_env);
        if (value == "none") run_pulse = 0;
        else if (value == "once") run_pulse = 1;
        else if (value == "periodic") run_pulse = 2;
        else return 2;
    }
    int watch_slot = -1;
    if (const char* watch_env = std::getenv("OSS_PCE_PROBE_WATCH_SLOT")) {
        char* end = nullptr;
        long value = std::strtol(watch_env, &end, 10);
        if (end == watch_env || *end != '\0' || value < 0 || value > 80) return 2;
        watch_slot = (int)value;
    }
    // Opt-in region selector for the read trace (default: all traced regions).
    std::string read_region = "all";
    if (const char* region_env = std::getenv("OSS_PCE_PROBE_READ_REGION")) {
        std::string value(region_env);
        if (value != "all" && value != "wram" && value != "cdram" && value != "bram" && value != "stack")
            return 2;
        read_region = value;
    }
    std::vector<u8> frame(1024 * 512 * 4);
    std::vector<s16> audio(65536);
    GeargrafxCore::GG_Debug_Run debug = {};
    debug.step_debugger = true;
    // Breakpoint hooks are only checked when the core enables them; this is an
    // observation switch, not a guest state change.
    debug.stop_on_breakpoint = true;
    auto one_instruction = [&]() {
        int samples = 0;
        core.RunToVBlank(frame.data(), audio.data(), &samples, &debug, false);
    };
    unsigned first_pc = cpu->PC->GetValue();
    if (memory->Read(first_pc) != 0x78) return 5;
    one_instruction();
    bool stepping = cpu->PC->GetValue() == first_pc + 1;
    // B2: CAP validity follows stepping success -- detector_valid is true
    // only when single-step execution is confirmed; a stepping failure
    // returns 6 below with detector false and runs no observation cycle.
    std::printf("CAP {\"instruction_step\":%s,\"bios_loaded\":%s,\"caller_scope\":\"%s\",\"loader\":\"%s\",\"cdrom_hardware\":%s,\"cdrom_media\":%s,\"disc_given\":%s,\"drive_ready\":%s,\"detector_valid_over_full_range\":%s}\n",
                stepping ? "true" : "false", have_disc ? "true" : "false",
                internal_caller ? "bios_internal_excl_table" : "wram_payload",
                have_disc ? "LoadBiosFromBuffer(syscard)+LoadMedia(cue)" : "SetCDROMType(STANDARD)+LoadHuCardFromBuffer",
                core.GetMedia()->IsCDROMHardwareEnabled() ? "true" : "false",
                core.GetMedia()->IsCDROM() ? "true" : "false", have_disc ? "true" : "false",
                core.GetCDROMMedia()->IsReady() ? "true" : "false",
                stepping ? "true" : "false");
    if (!stepping) return 6;

    const char* cycle = "cold";
    auto regs = [&](const char* tag, const char* name, long step) {
        std::printf("%s {\"name\":\"%s\",\"cycle\":\"%s\",\"step\":%ld,\"pc\":%u,\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"sp\":%u,\"mpr\":[",
                    tag, name, cycle, step, cpu->PC->GetValue(), cpu->A->GetValue(), cpu->X->GetValue(),
                    cpu->Y->GetValue(), cpu->P->GetValue(), cpu->S->GetValue());
        for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
        std::printf("],\"scsi_phase\":%d,\"scsi_signals\":%u,\"load_sector\":%u,\"load_count\":%u,\"cd_irq_active\":%u,\"cd_irq_enabled\":%u",
                    (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS, (unsigned)*scsi->LOAD_SECTOR,
                    (unsigned)*scsi->LOAD_SECTOR_COUNT, (unsigned)*cdrom->ACTIVE_IRQS, (unsigned)*cdrom->ENABLED_IRQS);
    };
    auto hex = [&](const char* key, unsigned offset, unsigned length) {
        std::printf(",\"%s\":\"", key);
        for (unsigned i = 0; i < length; i++) std::printf("%02x", memory->GetWorkingRAM()[offset + i]);
        std::printf("\"");
    };

    auto run_once = [&](bool warm) {
        cycle = warm ? "warm" : "cold";
        std::set<std::string> seen;
        int last_phase = (int)*scsi->PHASE;
        int events = 0;
        long arrival = -1;
        long confirmed_steps = 0;
        unsigned halt_pc = 0;
        bool halt_confirmed = false;
        std::string reason = "budget";
        long step = 0;
        bool run_down = false;
        // Cycle entry boundary (explicit): cold starts from the pre-stepping
        // check state (SEI + PC advance, executed before run_once); warm re-reads
        // post-ResetMedia(true) state here. The B1 exit drain below pairs with
        // this entry read as the pre/post states of each executed instruction.
        unsigned prev_pc = cpu->PC->GetValue();
        unsigned prev_sp = cpu->S->GetValue() & 0xFF;
        int api_calls = 0;            // recorded APICALL records this cycle (<= max_apicalls)
        bool api_truncated = false;     // legacy: true iff api_dropped > 0
        long api_dropped = 0;           // legacy: over-cap transfers dropped (never buffered)
        // Bounded full-range aggregation (fixed memory, independent of the cap):
        long api_filtered = 0;          // ALL transfers outside the opt-in watch slot (TABLE and non-TABLE)
        // Bounded, validated watch correlation (see api_watch.h for the
        // identity argument: validated JSR entry, monotonic SP, age bound).
        ApiWatch watch;
        // Read-trace state (Issue #84 follow-up, R-1). Breakpoints exist only
        // while a validated $4A JSR window is live, plus one bounded
        // natural-path positive-control window at cycle start. Every arming and
        // disarming return is checked; any failure makes the trace INVALID
        // instead of silently reporting "no reads". A hit proves that at least
        // one armed read hook fired; the pinned core exposes no matched-type or
        // data address, so it never proves which region or offset was read.
        // One window per live validated TABLE call frame, in stack order, so a
        // read is attributed to the innermost live frame instead of being merged
        // into whichever RETURN happens to arrive first. Any nesting marks the
        // trace invalid: instruction ownership inside shared BIOS code cannot be
        // proven at this interface, so nested evidence is fail-closed.
        struct ReadWindow {
            unsigned seq = 0;
            std::vector<std::string> entries;
            long total = 0;      // instructions with a read hit in this window
            long dropped = 0;    // hits over kReadCapacity in this window
            bool nested = false;
        };
        std::vector<ReadWindow> read_windows;
        bool read_nested = false;             // a window opened while another was live
        struct ReadRange { const char* region; int type; u32 lo; u32 hi; bool wanted; bool armed; };
        ReadRange read_ranges[4] = {
            {"wram", HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, 0, 0x1FFF,
             read_region == "all" || read_region == "wram", false},
            {"stack", HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, 0x100, 0x1FF,
             read_region == "stack", false},
            {"cdram", HuC6280::HuC6280_BREAKPOINT_TYPE_CDROM_RAM, 0, 0xFFFF,
             read_region == "all" || read_region == "cdram", false},
            {"bram", HuC6280::HuC6280_BREAKPOINT_TYPE_BACKUP_RAM, 0, 0x07FF,
             read_region == "all" || read_region == "bram", false},
        };
        bool read_armed = false;              // any tracked range currently installed
        std::string read_armed_seen;         // every range armed at least once this cycle
        bool read_arm_failed = false;         // an AddBreakpoint refused: fail closed
        bool read_disarm_failed = false;      // a tracked range could not be removed
        bool read_overflow = false;           // per-call entry capacity exceeded
        bool read_attr_failed = false;        // hit without address, or opcode/PC mismatch
        bool read_positive_control_done = false;
        bool read_positive_control = false;   // at least one natural read hit in the window
        long read_positive_control_hits = 0;
        long read_total_hits = 0;             // all hit instructions this cycle
        long read_dropped = 0;               // hits over kReadCapacity (never buffered)
        long read_calls = 0;                 // trace windows opened
        long read_calls_with_reads = 0;
        long read_calls_without_reads = 0;
        long read_calls_unterminated = 0;    // windows not closed by a watch result
        auto read_range_text = [&](const ReadRange& r) {
            char text[32];
            std::snprintf(text, sizeof(text), "%s:%04x-%04x", r.region, (unsigned)r.lo, (unsigned)r.hi);
            return std::string(text);
        };
        auto read_trace_off = [&]() {
            for (int i = 0; i < 4; i++) {
                ReadRange& r = read_ranges[i];
                if (!r.armed) continue;
                if (!processor->RemoveBreakpointRange(r.type, r.lo, r.hi))
                    read_disarm_failed = true;
                r.armed = false;
            }
            read_armed = false;
        };
        auto read_trace_on = [&]() {
            if (read_armed) return;
            read_armed = true;
            for (int i = 0; i < 4; i++) {
                ReadRange& r = read_ranges[i];
                if (!r.wanted) continue;
                if (processor->AddBreakpoint(r.type, r.lo, r.hi, true, true, false, false))
                    r.armed = true;
                else
                    read_arm_failed = true;
            }
            if (read_arm_failed) read_trace_off();  // no partial arming
            for (int i = 0; i < 4; i++) {
                if (!read_ranges[i].armed) continue;
                const std::string text = read_range_text(read_ranges[i]);
                if (read_armed_seen.find(text) == std::string::npos)
                    read_armed_seen += (read_armed_seen.empty() ? "" : ",") + text;
            }
        };
        auto read_positive_control_pass = [&]() {
            return read_positive_control_done ? read_positive_control
                                              : read_positive_control_hits > 0;
        };
        auto read_armed_text = [&]() {
            std::string text;
            for (int i = 0; i < 4; i++)
                if (read_ranges[i].armed)
                    text += (text.empty() ? "" : ",") + read_range_text(read_ranges[i]);
            return text;
        };
        // One RETURN record per trace window. read_valid covers the READ trace
        // only (arming, disarming, attribution, capacity, positive control);
        // it is deliberately independent of detector_valid_over_full_range,
        // which states the APICALL single-step validity. armed_text is the
        // range set that was armed DURING the call, snapshotted before the
        // hooks are removed; disarm_ok is this removal's own result, so the
        // RETURN validity carries it even if a later removal fails.
        auto emit_read_window = [&](const ReadWindow& w, const char* kind, unsigned ret_pc, unsigned ret_delta,
                                    const std::string& armed_text, bool disarm_ok) {
            const bool call_positive = !w.entries.empty();
            if (call_positive) read_calls_with_reads++; else read_calls_without_reads++;
            if (std::strcmp(kind, "unterminated") == 0) read_calls_unterminated++;
            // Fail closed: only a correlated window can be valid, the natural-path
            // positive control must have passed, and a nested window (or any
            // nesting in this cycle) is never attributed to a single call.
            const bool call_valid = std::strcmp(kind, "correlated") == 0 && !read_nested
                && !read_arm_failed && disarm_ok && !read_disarm_failed && !read_overflow
                && !read_attr_failed && read_positive_control_pass();
            std::printf("RETURN {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"ret_pc\":%u,\"ret_delta\":%u,\"ret_kind\":\"%s\","
                        "\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"sp\":%u,\"mpr\":[",
                        cycle, step, w.seq, ret_pc, ret_delta, kind,
                        cpu->A->GetValue(), cpu->X->GetValue(), cpu->Y->GetValue(),
                        cpu->P->GetValue(), cpu->S->GetValue());
            for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
            std::printf("],\"reads\":[");
            for (size_t r = 0; r < w.entries.size(); r++)
                std::printf("%s%s", r ? "," : "", w.entries[r].c_str());
            std::printf("],\"read_valid\":%s,\"read_positive_control\":%s,\"read_nested\":%s,\"read_armed\":[\"%s\"],"
                        "\"read_hit_instructions\":%ld,\"read_recorded\":%zu,\"read_dropped\":%ld}\n",
                        call_valid ? "true" : "false", read_positive_control_pass() ? "true" : "false",
                        read_nested ? "true" : "false",
                        armed_text.c_str(), w.total, w.entries.size(), w.dropped);
        };
        // Natural-path positive control: arm exactly the requested hooks for a
        // bounded window at cycle start and count any read hit. It executes no
        // extra instruction and changes no guest state; a zero count means the
        // hook path was never exercised, so the trace is not valid evidence.
        read_trace_on();
        long api_total = 0;             // ALL WRAM->BIOS transfers observed this cycle
        long api_table_total = 0;       // in-table subset
        long api_nontable_total = 0;    // non-table subset
        long api_slot_hist[81] = {};    // per-slot TABLE counts, slot = (pc-$E000)/3
        auto halt_name = [&](unsigned pc) -> const char* {
            for (const auto& name : halts)
                if (pc == labels[name]) return name.c_str();
            return nullptr;
        };
        // B1 exact-once observer + B2 establishment flag (see file header).
        // observation_valid states that single-step execution was confirmed
        // before this cycle (cold SEI + PC-advance pre-check; warm post-reset
        // re-read at run_once entry, see prev_pc init above), so the full-range
        // watch here is evaluable.
        const bool observation_valid = stepping;
        // Aggregate one landed transition (arrival attribution): the transfer
        // from from_pc (pre-execution state) to to_pc (post-execution state)
        // counts iff the caller is a logical WRAM payload address and the entry
        // is in the BIOS region; TABLE membership/alignment is decided inside,
        // independent of the detail-record cap. arrival_step is the receiver
        // step index; only arrival_step > 0 carries a real predecessor
        // (cycle step 0 has none yet).
        auto observe_transition = [&](long arrival_step, unsigned from_pc, unsigned to_pc,
                                      unsigned from_sp, unsigned to_sp) {
            if (arrival_step <= 0) return;
            // EXCLUSIVE caller scope: internal mode watches BIOS code outside the
            // TABLE window only (never a WRAM payload caller), so a payload
            // transition can never be attributed to a BIOS caller. The TABLE
            // window is not a caller, so table-internal recursion is not seen.
            // Limitation: a return from elsewhere in BIOS that lands in the
            // TABLE window is still counted as a TABLE arrival (the caller
            // predicate cannot distinguish it); the recorded stack_check
            // would show MISMATCH for such a record. The bounded evidence had
            // 0 TABLE entries, so no return was attributed there.
            const CallerScope caller_scope =
                internal_caller ? CALLER_BIOS_INTERNAL : CALLER_WRAM_PAYLOAD;
            if (!caller_in_scope(from_pc, caller_scope)) return;
            if (!(to_pc >= kTableBase)) return;
            {
                // Aggregate first: covers the full range even when recording drops.
                bool in_table_evt = (to_pc >= kTableBase && to_pc < kTableEnd && (to_pc - kTableBase) % 3 == 0);
                unsigned evt_slot = in_table_evt ? (to_pc - kTableBase) / 3 : 0;
                long evt_seq = api_total;
                api_total++;
                if (in_table_evt) { api_table_total++; api_slot_hist[evt_slot]++; }
                else { api_nontable_total++; }
                const bool wanted = watch_slot < 0 || (in_table_evt && (int)evt_slot == watch_slot);
                if (!wanted) { api_filtered++; }
                else if ((unsigned)api_calls >= max_apicalls) { api_truncated = true; api_dropped++;
                    // A wanted call could not be tracked: poison every live frame
                    // so none can pair with a later unrelated return.
                    if (watch_slot >= 0) watch.DiscardAll(); }
                else { int record_index = api_calls; api_calls++;
                unsigned slot = evt_slot; bool in_table = in_table_evt;
                unsigned sdelta = (from_sp + 256 - to_sp) & 0xFF;
                // Only a JSR entry (stack delta 2) has a meaningful stacked
                // return address; on a JMP or a payload<->BIOS return the
                // stack word is arbitrary content and must never be watched.
                // Return validation internally (no stack bytes / addresses emitted).
                // Stack page is logical $2100 via MPR1; MPR1 must be WRAM bank $F8.
                const char* stack_check = "UNKNOWN";
                bool ret_match = false;
                unsigned stacked_ret = 0;
                if (memory->GetMpr(1) == 0xF8) {
                    const u8* wram = memory->GetWorkingRAM();
                    unsigned b0 = wram[0x100 + ((to_sp + 1) & 0xFF)] & 0xFF;
                    unsigned b1 = wram[0x100 + ((to_sp + 2) & 0xFF)] & 0xFF;
                    unsigned ret = b0 | (b1 << 8);
                    stacked_ret = ret;
                    if (ret == (unsigned)(from_pc + 2)) { stack_check = "MATCH"; ret_match = true; }
                    else stack_check = "MISMATCH";
                }
                // A watch frame is created only for a validated JSR entry:
                // stack delta 2, MPR1=$F8 and the stacked word equal to the
                // caller's continuation. Ambiguous transitions are never
                // treated as returns.
                if (watch_slot >= 0 && ApiWatch::ValidJsrEntry(sdelta, memory->GetMpr(1) == 0xF8,
                                                               stacked_ret, from_pc)) {
                    if (!watch.Push(stacked_ret, from_sp, (unsigned)evt_seq, arrival_step))
                        watch.DiscardAll();
                    else {
                        // Each validated frame gets its own window: reads go to
                        // the innermost live frame, so an inner RETURN never
                        // carries the outer frame's reads (and vice versa).
                        ReadWindow window;
                        window.seq = (unsigned)evt_seq;
                        window.nested = !read_windows.empty();
                        if (window.nested) read_nested = true;
                        read_windows.push_back(window);
                        read_calls++;
                        read_trace_on();
                    }
                }
                const char* ret_json = stack_check[0] == 'M' && std::strcmp(stack_check, "MATCH") == 0 ? "true" :
                    std::strcmp(stack_check, "MISMATCH") == 0 ? "false" : "null";
                std::printf("APICALL {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%ld,\"record_index\":%d,\"capacity\":%u,"
                            "\"caller_pc\":%u,\"entry_pc\":%u,"
                            "\"in_table\":%s,\"slot\":%u,\"sp_before\":%u,\"sp_after\":%u,\"sp_delta\":%u,"
                            "\"caller_a\":%u,\"caller_x\":%u,\"caller_y\":%u,\"caller_p\":%u,"
                            "\"stack_check\":\"%s\",\"return_matches_caller\":%s,\"idr\":%u,\"irr\":%u,\"mpr\":[",
                            cycle, arrival_step, evt_seq, record_index, max_apicalls,
                            from_pc, to_pc, in_table ? "true" : "false", slot,
                            from_sp, to_sp, sdelta,
                            cpu->A->GetValue(), cpu->X->GetValue(), cpu->Y->GetValue(), cpu->P->GetValue(),
                            stack_check, ret_json, (unsigned)*cpu->IDR, (unsigned)*cpu->IRR);
                for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
                std::printf("]");
                if (vdc_snapshot) {
                    // Non-invasive read only: GetState() pointers, never MMIO.
                    // The destructive status path would clear SR; this path never does.
                    auto vs = core.GetHuC6270_1()->GetState();
                    unsigned vdc_ar = (unsigned)*vs->AR;
                    unsigned vdc_cr = (unsigned)vs->R[5];
                    unsigned vdc_rcr = (unsigned)vs->R[6];
                    unsigned vdc_sr = (unsigned)*vs->SR;
                    std::printf(",\"vdc_ar\":%u,\"vdc_cr\":%u,\"vdc_rcr\":%u,\"vdc_sr\":%u",
                                vdc_ar, vdc_cr, vdc_rcr, vdc_sr);
                }
                std::printf("}\n"); }
            }
        };
        while (step < max_steps) {
            if (run_pulse == 1) {
                if (step == 100000) { core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN); run_down = true; }
                if (step == 200000) { core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN); run_down = false; }
            } else if (run_pulse == 2) {
                if (step % 1000000 == 100000) { core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN); run_down = true; }
                if (step % 1000000 == 200000) { core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN); run_down = false; }
            }
            unsigned pc = cpu->PC->GetValue();
            unsigned cur_sp = cpu->S->GetValue() & 0xFF;
            // API-entry watch: WRAM payload -> BIOS region, before executing entry.
            // B1: aggregate the transition that landed here; the budget-final
            // (or halt-break pending) transition is drained exactly once after
            // the loop, so every executed instruction counts exactly once.
            observe_transition(step, prev_pc, pc, prev_sp, cur_sp);
            for (const auto& item : labels)
                if (pc == item.second && !seen.count(item.first)) {
                    seen.insert(item.first);
                    regs("HIT", item.first.c_str(), step);
                    if (!commercial) hex("buffer_head_hex", kBufferOffset, 32);
                    std::printf("}\n");
                }
            if (halt_name(pc)) {
                if (pc != halt_pc) { halt_pc = pc; arrival = step; confirmed_steps = 0; }
            } else {
                halt_pc = 0; arrival = -1; confirmed_steps = 0;
            }
            prev_pc = pc; prev_sp = cur_sp;
            one_instruction();
            step++;
            if (!read_positive_control_done && processor->MemoryBreakpointHit())
                read_positive_control_hits++;
            if (!read_positive_control_done && read_positive_control_hits > 0) {
                // The requested hooks fired on a natural read: the control passes
                // and the window closes (a live call keeps its own window).
                read_positive_control_done = true;
                read_positive_control = true;
                if (read_windows.empty()) read_trace_off();
            } else if (!read_positive_control_done && step >= kReadPositiveControlSteps) {
                read_positive_control_done = true;
                read_positive_control = false;
                if (read_windows.empty()) read_trace_off();  // a live call keeps its window
            }
            if (!read_windows.empty()) {
                u16 hit_address = 0;
                if (processor->MemoryBreakpointHit()) {
                    // Attribute the hit to the innermost live frame only.
                    ReadWindow& window = read_windows.back();
                    read_total_hits++;
                    window.total++;
                    if (!processor->GetBreakpointHitAddress(&hit_address)) {
                        read_attr_failed = true;
                    } else {
                        // The core reports the opcode address of the reading
                        // instruction; it must be the instruction just executed.
                        if (hit_address != (u16)prev_pc) read_attr_failed = true;
                        if (window.entries.size() >= kReadCapacity) {
                            read_overflow = true;
                            read_dropped++;
                            window.dropped++;
                        } else {
                            std::string entry = "{\"step\":" + std::to_string(step)
                                + ",\"pc\":" + std::to_string(prev_pc)
                                + ",\"opcode_pc\":" + std::to_string(hit_address) + ",\"mpr\":[";
                            for (int i = 0; i < 8; i++)
                                entry += (i ? "," : "") + std::to_string(memory->GetMpr(i));
                            entry += "]}";
                            window.entries.push_back(entry);
                        }
                    }
                }
            }
            {
                // Stack correlation only: no instruction is read to prove an
                // executed RTS (Memory::Read is not side-effect free).
                ApiWatchResult wr = watch.Observe(cpu->PC->GetValue(),
                                                  cpu->S->GetValue() & 0xFF, step,
                                                  memory->GetMpr(1) == 0xF8);
                if (wr.kind != ApiWatchResult::NONE && !read_windows.empty()) {
                    ReadWindow window = std::move(read_windows.back());
                    read_windows.pop_back();
                    // Snapshot the armed ranges BEFORE removing the hooks (the
                    // RETURN must state what was armed during the call), then
                    // remove and carry this removal's result into read_valid.
                    const std::string armed_text = read_armed_text();
                    bool disarm_ok = true;
                    if (watch.Depth() == 0) {
                        read_trace_off();
                        disarm_ok = !read_disarm_failed;
                    }
                    emit_read_window(window,
                                      wr.kind == ApiWatchResult::CORRELATED ? "correlated" : "anomaly",
                                      wr.ret_pc, wr.delta, armed_text, disarm_ok);
                }
                if (!read_windows.empty() && watch.Depth() == 0) {
                    // The watch discarded the frames without a return candidate:
                    // close every window here and still emit its reads, marked
                    // unterminated, so no observation is silently dropped. The
                    // armed range is saved before the hooks are removed.
                    const std::string armed_text = read_armed_text();
                    read_trace_off();
                    const bool disarm_ok = !read_disarm_failed;
                    while (!read_windows.empty()) {
                        ReadWindow window = std::move(read_windows.back());
                        read_windows.pop_back();
                        emit_read_window(window, "unterminated", 0, 0, armed_text, disarm_ok);
                    }
                }
            }
            if (halt_pc && cpu->PC->GetValue() == halt_pc) {
                confirmed_steps++;
                if (confirmed_steps >= kHaltConfirmSteps) {
                    halt_confirmed = true;
                    reason = halt_name(halt_pc);
                    break;
                }
            } else if (halt_pc) {
                halt_pc = 0; arrival = -1; confirmed_steps = 0;
            }
            if ((int)*scsi->PHASE != last_phase && events < 64) {
                last_phase = (int)*scsi->PHASE;
                events++;
                regs("PHASE", "scsi_phase_change", step);
                std::printf("}\n");
            }
        }
        // B1 drain (exactly once, no extra guest step): the last executed
        // instruction's transition never reaches a loop top on budget exit (or
        // halt-break exit). arrival_step == step is fresh -- loop tops ran with
        // strictly smaller steps -- so this cannot double-count; the predicate
        // inside observe_transition reduces halt->halt self-transitions to a
        // no-op. Pure state re-read: no one_instruction() call, no guest
        // register/RAM writes. Cold drains before ResetMedia(true); warm
        // re-reads post-reset state at run_once entry, so each cycle drains
        // exactly its own pending step.
        {
            unsigned final_pc = cpu->PC->GetValue();
            unsigned final_sp = cpu->S->GetValue() & 0xFF;
            observe_transition(step, prev_pc, final_pc, prev_sp, final_sp);
        }
        if (!read_windows.empty()) {
            const std::string armed_text = read_armed_text();
            read_trace_off();
            const bool disarm_ok = !read_disarm_failed;
            while (!read_windows.empty()) {
                ReadWindow window = std::move(read_windows.back());
                read_windows.pop_back();
                emit_read_window(window, "unterminated", 0, 0, armed_text, disarm_ok);
            }
        }
        if (!read_positive_control_done) {
            // Budget ended before the positive-control window completed.
            read_positive_control_done = true;
            read_positive_control = read_positive_control_hits > 0;
        }
        if (read_armed) read_trace_off();  // no hook may survive the cycle
        // READ-trace validity over the whole cycle (independent of
        // detector_valid_over_full_range, which is the APICALL single-step
        // validity): every arming/disarming succeeded, no hit was lost to the
        // entry cap, every hit was attributable to the executed instruction,
        // the natural-path positive control fired, and no window stayed open.
        const bool read_trace_valid = !read_arm_failed && !read_disarm_failed && !read_overflow
            && !read_attr_failed && !read_nested && read_positive_control && read_positive_control_done
            && read_calls_unterminated == 0;
        regs("RUN", reason.c_str(), step);
        if (run_down) core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
        watch.Finish();
        std::printf(",\"reason\":\"%s\",\"halt_confirmed\":%s,\"halted_after_step\":%ld,\"halt_confirmation_steps\":%ld,\"halt_confirmation_required\":%ld,\"apicall_truncated\":%s,\"apicall_dropped\":%ld,"
                    "\"apicall_total\":%ld,\"apicall_recorded\":%d,\"apicall_capacity\":%u,\"apicall_table_total\":%ld,\"apicall_nontable_total\":%ld,\"apicall_filtered\":%ld,\"watch_slot\":%d,\"watch_dropped\":%ld,\"watch_unmatched\":%ld,\"watch_matched\":%ld,\"watch_anomaly\":%ld,\"watch_resync\":%ld,\"apicall_coverage_scope\":\"%s\","
                    "\"apicall_valid_start\":%d,\"apicall_valid_end\":%d,\"apicall_coverage\":\"%s\","
                    "\"detector_valid_over_full_range\":%s,\"table_complete\":%s",
                    reason.c_str(), halt_confirmed ? "true" : "false", arrival, confirmed_steps, kHaltConfirmSteps, api_truncated ? "true" : "false", api_dropped,
                    api_total, api_calls, max_apicalls, api_table_total, api_nontable_total,
                    api_filtered, watch_slot, watch.Dropped(), watch.Unmatched(), watch.Correlated(), watch.Anomaly(), watch.Resync(),
                    watch_slot >= 0 ? "watched-slot" : "all",
                    watch_slot >= 0 ? -1 : 0, watch_slot >= 0 ? -1 : api_calls,
                    watch_slot >= 0 ? "filtered" : (api_truncated ? "dropped-capacity" : "complete"),
                    observation_valid ? "true" : "false", observation_valid ? "true" : "false");
        std::printf(",\"read_trace_valid\":%s,\"read_region\":\"%s\",\"read_armed\":[\"%s\"],"
                    "\"read_positive_control\":%s,\"read_positive_control_done\":%s,\"read_positive_control_steps\":%ld,"
                    "\"read_hit_instructions\":%ld,\"read_dropped\":%ld,\"read_capacity\":%zu,\"read_calls\":%ld,"
                    "\"read_calls_with_reads\":%ld,\"read_calls_without_reads\":%ld,\"read_calls_unterminated\":%ld,"
                    "\"read_nested\":%s,"
                    "\"read_arm_failed\":%s,\"read_disarm_failed\":%s,\"read_overflow\":%s,\"read_attr_failed\":%s",
                    read_trace_valid ? "true" : "false", read_region.c_str(), read_armed_seen.c_str(),
                    read_positive_control ? "true" : "false", read_positive_control_done ? "true" : "false",
                    kReadPositiveControlSteps, read_total_hits, read_dropped, kReadCapacity, read_calls,
                    read_calls_with_reads, read_calls_without_reads, read_calls_unterminated,
                    read_nested ? "true" : "false",
                    read_arm_failed ? "true" : "false", read_disarm_failed ? "true" : "false",
                    read_overflow ? "true" : "false", read_attr_failed ? "true" : "false");
        // Fixed 81-slot TABLE histogram (bounded, structural ints only).
        std::printf(",\"apicall_table_hist\":[");
        for (int i = 0; i < 81; i++) std::printf("%s%ld", i ? "," : "", api_slot_hist[i]);
        std::printf("]");
        if (!commercial) { hex("result_hex", kResultOffset, 32); hex("buffer_hex", kBufferOffset, kBufferBytes); }
        std::printf("}\n");
    };
    run_once(false);
    core.ResetMedia(true);
    run_once(true);
    return 0;
}
