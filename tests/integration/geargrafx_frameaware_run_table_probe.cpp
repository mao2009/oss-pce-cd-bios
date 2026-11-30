// FRAME-AWARE FUSED RUN+TABLE observer (DEV-only synthetic + opt-in
// commercial measurement). Single probe, single run: finite RUN schedule
// (public controller API only, step- OR frame-indexed per argv domain) +
// Gen3 TABLE watch (cap-independent, exact-once drain) + SCSI PHASE
// structural events + per-frame CD snapshots, keyed on (cycle, step) in the
// step domain and (cycle, frame, step) in the frame domain. Issue #919.
// Base contract: PR #917 (step-indexed fused probe) -- the step-domain path
// below is behavior-identical to geargrafx_fused_run_table_probe.cpp by
// construction (same loop, same watch, same drain); the frame domain adds
// frame-boundary schedule application on top of the same stepped loop.
// Intended complement to the Wave4 gap: api/table probes have no input
// plane, the frame tracer has only a single press/release pair and no TABLE
// plane, and run_input_guest has a schedule but no TABLE plane.
//
// Schedule semantics, two domains selected by argv [domain] (default "step"
// so existing step schedules behave identically -- no regression):
//  - step domain: events fire at the top of the stepped-instruction loop
//    when the loop step counter equals the event step (executable range
//    0..max_steps-1; step == max_steps never fires and is rejected at parse;
//    step == 0 fires at the first loop top). INPUT lines carry (cycle, step)
//    exactly as the #917 probe. Step indices are NOT frames.
//  - frame domain: events are frame-indexed (1-based, run_input_guest
//    convention). A press event for frame F is applied at the loop top of
//    the first stepped instruction observed inside VDC frame F, so the guest
//    observes the pressed level while frame F executes. A release event for
//    frame G is applied at the loop top of the first instruction inside
//    frame G, so the last pressed frame is G-1 ("1p,2r" = a one-frame hold
//    of frame 1). INPUT lines carry (cycle, frame, step, master_clock) --
//    the correspondence record joining the frame plane to the step plane.
//    Both actions use GeargrafxCore::KeyPressed/KeyReleased
//    (GG_CONTROLLER_1 + GG_KEY_RUN, the same public API the frame tracer and
//    run_input_guest use), followed by an IsKeyPressed readback on the same
//    INPUT line. Arrival-before-input: the TABLE transition that landed at
//    step S is aggregated and (if detailed) emitted BEFORE the INPUT line of
//    step S, so output order matches arrival order and a same-step TABLE
//    APICALL must never be misread as caused by the later INPUT event (no
//    causality claim). Per-cycle schedule completion
//    (schedule_issued/unissued/complete on RUN) is tracked independently of
//    TABLE completeness (table_complete): unissued events from an early-halt
//    break -- or from schedule frames never reached within the step budget --
//    never invalidate acquired TABLE aggregates.
//
// Frame-boundary definition (this probe's core claim): step-primary with VDC
// frame accounting. The execution loop stays instruction-stepped
// (step_debugger = true, one RunToVBlank call per instruction), exactly as
// #917, so the TABLE watch keeps its exact-once, cap-independent guarantee.
// Each loop top samples the VDC vertical position (HuC6260_State::VPOS via
// the public GetHuC6260()->GetState() pointer; pure state read, never a
// guest write). Frame 1 is the VPOS span containing the cycle-entry state;
// every VPOS wrap (current < previous) opens the next frame and emits a
// FRAME {cycle, frame, step, master_clock} line carrying the exact step the
// new frame was first observed in. Budget stays in steps (frames observed is
// a measured outcome, never an input budget): a budget stop is
// reason:"budget" exactly as #917. Every INPUT/FRAME/CDSNAP line carries
// its step, so a consumer can replay the exact step window any frame spans.
//
// Off-by-one guard (tracer-convention translation, documented not glossed):
// the frame tracer applies press BEFORE RunToVBlank of the start frame but
// releases AFTER RunToVBlank of the last hold frame, attributing release to
// the hold frame (tracer f6 hold-2: press line f6, release line f7), while
// run_input_guest applies release BEFORE the next frame's RunToVBlank,
// attributing release to the following frame (equivalent hold as 6p,8r:
// press line f6, release line f8). Guest-visible hold is identical (pressed
// during f6,f7); only the release INPUT line lands one frame later here.
// This probe pins the run_input_guest convention (it generalizes to
// multi-event schedules; the tracer pair does not). Any comparison with
// tracer-convention frames (f6 late, f40 ready-proxy) MUST translate the
// release frame by +1 in this probe's convention.
//
// Cross-probe synthesis (this probe's INPUT/TABLE with another probe's
// frame-indexed INPUT/CD) is reference-only and never a same-run arrival
// proof. Derived-frame arrival claims additionally require the D1/D2/D4
// correspondence gate (same schedule here vs run_input_guest frame-primary
// must yield identical guest-visible press/release frame sets); until that
// gate passes, derived frames are scheduling indices, not alignment proof.
//
// CD time-series integration (Agent D module adopted, NOT duplicated):
// per-frame/per-step CDSNAP lines below reuse the fused-CD field vocabulary
// (scsi_phase/signals/load_sector/load_count/cd_irq_active/cd_irq_enabled,
// time_base:"sample", evidence:"AUXILIARY") from
// tests/integration/geargrafx_fused_cd_timeline.h (Agent D, 79e4647). The
// merge is a #include plus scalar feeds at existing sites -- no loop or
// watch redesign:
//  - note_scsi_event per consumed TRACE_SCSI entry (event-time, entry.cycle)
//    drained at every loop top BEFORE the TABLE watch (arrival order kept);
//  - note_snapshot per loop top + frame boundary + INPUT site + cycle end
//    (sample-time; load deltas and phase sightings observed during the run);
//  - note_input at each INPUT site on the same (cycle, pos) timeline;
//  - note_table_arrival at the probe core's own first in_table transition
//    (step-indexed in BOTH domains: arrival_step, never a derived frame);
//  - note_interval_end per VDC frame (frame domain) or once per cycle (step
//    domain: the whole cycle is one interval) for the per-interval SCSI max;
//  - gap/discontinuity accounting mirrors the frame tracer (TotalLogged
//    deltas vs capacity/retained count): overwritten-before-read spans call
//    note_core_gap (SCSI max demoted to NOT_MEASURED + LOWER_BOUND), counter
//    resets/capacity changes call note_discontinuity.
// cd_start therefore latches ONLY from during-run observations (trace events
// or load deltas between entry and later snapshots) -- never from end-state
// SCSI/load fields alone. TABLE+CD are attributable to the same run and the
// same (cycle, step[, frame]) timeline; correspondence stays NOT_CLAIMED.
//
// What this probe does NOT do (by design, to stay minimal): no per-frame
// SAMPLE/CD snapshots (frame-tracer domain), no HANDOFF candidates, no RAM
// observation, no pixel/framebuffer/VCE/audio means. Same-run CD coverage is
// the fused-CD time series (CD_EVENT details + CD_SUMMARY per cycle:
// event-time TRACE_SCSI feed plus sample-time snapshots, lossless aggregates,
// bounded kept listing) alongside the PHASE lines (<=64 sampled SCSI phase
// changes) and the RUN end-state SCSI fields. With schedule "-" (default)
// this probe is behavior-identical to geargrafx_table_entry_probe.cpp except
// for the added CAP keys, the silent released-baseline KeyReleased call, and
// the added CD time-series lines.
//
// TABLE-only API observer (DEV-only synthetic + opt-in commercial measurement).
// Single-steps the pinned Geargrafx core and records control transfers from
// the IPL payload (RAM $3000-$DFFF, the PUBLIC load range) into the BIOS
// region ($E000-$FFFF), with TABLE aggregation that is valid over the FULL
// range (all 81 slots) regardless of the bounded detailed APICALL buffer.
//
// TABLE decision (cap-independent, full-range valid):
//   in_table = (pc >= $E000 && pc < $E0F3 && (pc - $E000) % 3 == 0)
//   slot     = (pc - $E000) / 3   (0..80)
// $E0F3 and above are NOT table (stub/handler region). Misaligned entries
// ($E001, $E002, ...) are NOT table. This predicate never consults the
// detailed-record cap, so TABLE events after the first 64 detailed records
// are still counted.
//
// Aggregation (never truncated):
//   table_counts[81]           every TABLE event, per slot
//   table_jsr_counts[81]       subset with sp_delta == 2 (nest: JSR)
//   table_jmp_counts[81]       subset with sp_delta == 0 (tail: JMP)
//   table_confirmed_counts[81] subset JSR-confirmed (MATCH + MPR1==$F8)
//   table_total / nontable_total scalars (independent non-TABLE count)
// Emitted per cycle as TABLE_SUMMARY with:
//   detector_valid_over_full_range=observation_valid, table_complete=observation_valid
// (both true once the stepping check confirms single-step execution; the CAP
// carries false on stepping failure, when no cycle runs).
// Zero-observed vs unobservable: detector_valid true + table_total 0 means
// zero TABLE calls were observed; detector_valid false means the watch itself
// was not evaluable (a consumer MUST treat false as UNOBSERVABLE, never as
// zero).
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
// aggregation drained exactly once. It is derived from the stepping check (CAP
// is false on stepping failure, when no cycle runs); it is NOT game-boot
// completion. table_complete means those aggregates cover every executed
// eligible transition of THIS cycle only -- NOT game-boot completion.
// Detection range: logical caller PC in [$3000, $E000) x aligned TABLE entry
// PCs in [$E000, $E0F3) step 3; $E0F3+ and misaligned entries are non-table.
// Consumer rule (beta): ZERO_OBSERVED iff detector_valid_over_full_range==True
// AND table_complete==True AND table_total==0 (TABLE_OBSERVED iff the same
// flags hold and table_total>0). Rationale: aggregation precedes the detail
// cap and is lossless over the executed range -- every executed eligible
// transition is counted, including the drained budget-final one -- so a budget
// stop or a detail-cap truncation cannot hide a TABLE call from the totals.
// Requiring halt-confirmation instead would nullify all genuine evidence:
// genuine runs never halt by design and their detail windows always truncate
// at the cap. Only detector-invalid runs (either flag not True) are
// UNOBSERVABLE, never zero.
// What stays forbidden: presenting per-transfer DETAIL distributions (slot /
// SP-delta / order / entry regs) beyond the recorded [valid_start, valid_end)
// window; any halt-reaching claim from a budget stop; any game-boot completion
// claim from table_complete. Detail distributions additionally require an
// untruncated detail window (apicall_truncated false).
// Progress-not-stuck (genuine runs): nontable_total grows ~linearly (~34.3 per
// Mstep from 20M to 640M budgets) with a constant first-transfer step and
// cold/warm identity -- the watch keeps observing new eligible transitions as
// the budget grows, so a longer budget extending a zero is a stronger zero,
// not a stuck detector.
// Normal budget stop (reason "budget") and detail-record-cap truncation
// (apicall_truncated/dropped) are distinct and MUST NOT be conflated: reason
// describes why the run stopped, the truncated/dropped flags describe whether
// the persisted detail window is complete (the TABLE aggregates stay complete
// either way).
//
// Detailed APICALL records (bounded, cap 1..64 default 8) carry the same
// entry/return fields as the api_entry probe (caller/entry PC, slot,
// SP delta, caller A/X/Y/P, stack_check, return_matches_caller, IDR/IRR,
// MPR) for nest/tail-call classifiability of the first window; over-cap
// transfers are dropped from detail only (apicall_truncated/dropped) and
// remain counted in the TABLE aggregates. That is the TABLE detection
// guarantee after cap.
//
// Passive only: state is read via pinned-core state pointers only. The probe
// never writes guest RAM, never edits registers, never injects interrupts and
// never reads MMIO. Stack return validation is internal: only a boolean
// match plus MATCH/MISMATCH/UNKNOWN status is emitted, never stack bytes or
// the return address value.
//
// Output contract (commercial fail-closed at the C++ boundary):
// - APICALL / TABLE_SUMMARY / CAP / HIT / PHASE / RUN / INPUT / FRAME /
//   CDSNAP / CD_EVENT / CD_SUMMARY structural values only (addresses, slots,
//   counts, SP delta, entry regs, MPR, IDR/IRR, return booleans, schedule
//   actions + controller readback, frame/step/master-clock indices,
//   VDC/sample-time CD fields, SCSI opcode metadata + status + phase + entry
//   cycles, never payload bytes). LBA/param words and load sector/count VALUES
//   are medium-specific: they are emitted in SYNTHETIC mode only and redacted
//   in COMMERCIAL mode (aggregates still count every event; details keep
//   kind/time_base/pos/phase transitions). No guest RAM bytes in any
//   line in either mode.
// - RUN/HIT dumps (result_hex/buffer_hex/buffer_head_hex): SYNTHETIC mode
//   only. COMMERCIAL mode generates no RAM dumps at all (no hex() calls), so
//   nothing can leak via stdout/logs even before Python filtering.
// - No genuine disassembly, no proprietary bytes, no ./rom/ writes.
#include "geargrafx_core.h"
#include "memory.h"
#include "media.h"
#include "cdrom.h"
#include "scsi_controller.h"
#include "trace_logger.h"
// Agent D time-series module (Wave9 Track B, verbatim copy of 79e4647).
// F-owned integration: this probe feeds it through plain scalar arguments
// only (cycle, pos, counters, opcodes-as-metadata); the module never sees
// guest bytes, command payload bytes, or disassembly text.
#include "geargrafx_fused_cd_timeline.h"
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
static const unsigned kTableBase = 0xE000;
static const unsigned kTableEnd = 0xE0F3;      // 81 slots * 3 bytes ($E000..$E0F2 inclusive)
static const unsigned kNumSlots = 81;
static const unsigned kPayloadLo = 0x3000;
// PUBLIC IPLs can reach $DFFF (MPR2..6 regions); watch the whole RAM
// load range up to the BIOS table at $E000. Loader code itself lives at
// $F000+ (BIOS region), so it is never counted as a payload caller.
static const unsigned kPayloadHi = 0xE000;     // exclusive

struct InputEvent { long step; char action; };

static bool parse_schedule(const char* text, long max_steps, std::vector<InputEvent>* events) {
    // Strict ASCII-decimal grammar, fail-closed (rc 2 before any guest
    // execution): "-" (or null) means no events; otherwise a comma-separated
    // list of Np/Nr with N an ASCII-decimal step in the EXECUTABLE range
    // 0..max_steps-1 (the loop below runs step = 0..max_steps-1, so step ==
    // max_steps can never fire and is rejected; step == 0 fires at the first
    // loop top). Each step: 1+ ASCII digits '0'-'9' only (no sign, no
    // whitespace, no Unicode digits, no empty step), followed by exactly 'p'
    // (press) or 'r' (release, lowercase only). No leading/trailing/double
    // commas (each is an empty event -> reject). Ceilings: 512 chars total,
    // 64 events. Overflow fail-closed: any numeric prefix already >=
    // max_steps rejects (max_steps <= 2e9, so huge inputs fail fast without
    // wraparound); a hard 10-digit ceiling guards pathological length.
    // Duplicate/out-of-order contract (unchanged behavior, documented here):
    // events fire in LOOP-step order (the while(step<max_steps) order), not
    // input order -- "20p,10r" fires 10r at step 10 then 20p at step 20.
    // Same-step duplicates fire in INPUT order ("5p,5r" presses then
    // releases at step 5); no sorting, no dedup.
    if (text == nullptr || std::string(text) == "-") return true;
    std::string whole(text);
    if (whole.empty()) return false;
    if (whole.size() > 512) return false;
    const char* p = text;
    while (*p) {
        long long acc = 0;
        int ndigits = 0;
        while (*p >= '0' && *p <= '9') {
            acc = acc * 10 + (*p - '0');
            ndigits++;
            if (ndigits > 10) return false;
            if (acc >= (long long)max_steps) return false;
            p++;
        }
        if (ndigits == 0) return false;
        long step = (long)acc;
        if (*p != 'p' && *p != 'r') return false;
        char action = *p++;
        events->push_back({step, action});
        if (events->size() > 64) return false;
        if (!*p) return true;
        if (*p++ != ',') return false;
        if (!*p) return false;
    }
    return false;
}

struct FrameEvent { long frame; char action; };

static bool parse_frame_schedule(const char* text, std::vector<FrameEvent>* events) {
    // Strict ASCII-decimal grammar, fail-closed (rc 2 before any guest
    // execution): "-" (or null) means no events; otherwise a comma-separated
    // list of Np/Nr with N an ASCII-decimal FRAME number >= 1 (1-based,
    // run_input_guest convention: press for frame F applies at the first
    // stepped instruction observed inside VDC frame F; release for frame G
    // applies at the first instruction inside frame G, so the last pressed
    // frame is G-1). Each frame: 1+ ASCII digits '0'-'9' only (no sign, no
    // whitespace, no Unicode digits, no empty frame), followed by exactly 'p'
    // (press) or 'r' (release, lowercase only). No leading/trailing/double
    // commas (each is an empty event -> reject). Frame 0 is rejected (there
    // is no frame 0: frames start at 1). Ceilings: 512 chars total,
    // 64 events, 10 digits, value <= 2e9 (fail-closed above that, mirroring
    // the step parser's overflow guard). Unlike steps there is NO parse-time
    // reachability bound (frames reached depend on VDC progress within the
    // step budget, unknown before execution): schedule frames never reached
    // are NOT a parse error -- they stay unfired and surface as
    // schedule_unissued > 0 / schedule_complete false on RUN. Malformed text
    // (empty string, trailing comma, frame 0, bad action) fails closed rc 2.
    // Duplicate/out-of-order contract: events fire in LOOP-frame order, not
    // input order; same-frame duplicates fire in input order ("8p,8r"
    // presses then releases at the first step of frame 8: zero-width hold);
    // no sorting, no dedup.
    if (text == nullptr || std::string(text) == "-") return true;
    std::string whole(text);
    if (whole.empty()) return false;
    if (whole.size() > 512) return false;
    const char* p = text;
    while (*p) {
        long long acc = 0;
        int ndigits = 0;
        while (*p >= '0' && *p <= '9') {
            acc = acc * 10 + (*p - '0');
            ndigits++;
            if (ndigits > 10) return false;
            if (acc > 2000000000LL) return false;
            p++;
        }
        if (ndigits == 0) return false;
        if (acc < 1) return false;
        long frame = (long)acc;
        if (*p != 'p' && *p != 'r') return false;
        char action = *p++;
        events->push_back({frame, action});
        if (events->size() > 64) return false;
        if (!*p) return true;
        if (*p++ != ',') return false;
        if (!*p) return false;
    }
    return false;
}

int main(int argc, char** argv) {
    // argv: probe rom cue labels max_steps mode [max_apicalls] [schedule] [domain]
    // (synthetic|commercial). max_apicalls is an optional bounded DETAILED
    // APICALL capacity (default 8, allowed 1..64). schedule is an optional
    // finite RUN schedule (default "-", no input events). domain selects the
    // schedule index space (default "step"): "step" = step-indexed
    // (e.g. "0p,2r": at loop-step 0 KeyPressed, at loop-step 2 KeyReleased;
    // each 0..max_steps-1; behavior-identical to the #917 probe) and
    // "frame" = frame-indexed (e.g. "1p,2r": press at the first step of
    // VDC frame 1, release at the first step of frame 2 = one-frame hold of
    // frame 1; each >= 1; unreached frames stay unfired). Both use
    // GG_CONTROLLER_1 + GG_KEY_RUN via the public core API. The same
    // schedule runs in both the cold and the warm cycle. With schedule "-"
    // the TABLE/PHASE/RUN output matches geargrafx_table_entry_probe.cpp
    // for identical inputs (probe compat) in either domain; the step domain
    // additionally matches geargrafx_fused_run_table_probe.cpp line-for-line
    // except the CAP schedule_domain key (regression floor).
    if (argc < 6 || argc > 9) return 2;
    unsigned max_apicalls = 8;
    if (argc >= 7) {
        const char* caparg = argv[6];
        if (caparg == nullptr || *caparg == '\0') return 2;
        char* capend = nullptr;
        long capval = std::strtol(caparg, &capend, 10);
        if (capend == caparg || *capend != '\0' || capval < 1 || capval > 64) return 2;
        max_apicalls = (unsigned)capval;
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
    // Schedule domain (argv extension, fail-closed): "step" (default) keeps
    // the #917 step-indexed schedule; "frame" selects the frame-indexed
    // schedule applied at VDC frame boundaries. Anything else is rc 2.
    bool frame_domain = false;
    {
        const char* domainarg = (argc >= 9) ? argv[8] : "step";
        if (std::string(domainarg) == "step") frame_domain = false;
        else if (std::string(domainarg) == "frame") frame_domain = true;
        else return 2;
    }
    // Finite RUN schedule (domain-indexed; "-" = no input). Parsed once here
    // so a malformed schedule fails closed (rc 2) before any guest execution.
    // Only the selected domain's vector is populated; the other stays empty.
    std::vector<InputEvent> schedule;
    std::vector<FrameEvent> fschedule;
    {
        const char* schedarg = (argc >= 8) ? argv[7] : "-";
        if (!frame_domain) {
            if (!parse_schedule(schedarg, max_steps, &schedule)) return 2;
        } else {
            if (!parse_frame_schedule(schedarg, &fschedule)) return 2;
        }
    }
    const std::string schedule_text = (argc >= 8) ? argv[7] : "-";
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
        if (!core.LoadHuCardFromBuffer(rom.data(), (int)rom.size(), "table-entry-card.pce")) return 3;
        if (!core.GetMedia()->IsCDROMHardwareEnabled() || core.GetMedia()->IsCDROM()) return 7;
    }
    auto processor = core.GetHuC6280();
    auto cpu = processor->GetState();
    auto memory = core.GetMemory();
    auto scsi = core.GetScsiController()->GetState();
    auto cdrom = core.GetCDROM()->GetState();
    TraceLogger* trace = core.GetTraceLogger();
    // Fused-CD event-time feed: SCSI-only trace categories, frame-tracer
    // filter (commands + phase changes + responses; response bytes,
    // transfers and problem events excluded and therefore outside the
    // lossless claim). These calls touch only the core's trace buffer -- the
    // same observability API the frame tracer uses -- never guest state.
    // Reset() zeroes the counters so per-cycle accounting below starts from
    // a known baseline before the stepping-check instruction executes.
    trace->SetEnabledFlags(TRACE_FLAG_SCSI);
    trace->SetEventFilter(TRACE_SCSI, TRACE_SCSI_FILTER_COMMANDS | TRACE_SCSI_FILTER_PHASES | TRACE_SCSI_FILTER_RESPONSES);
    trace->Reset();
    // Shared trace-consumption cursor across cold+warm cycles (ResetMedia
    // does not touch the trace logger, so counters stay monotonic; any
    // unexpected reset/capacity change is a discontinuity, fail-closed).
    unsigned long long trace_observed = 0;
    unsigned trace_capacity = trace->GetCapacity();
    std::vector<u8> frame(1024 * 512 * 4);
    std::vector<s16> audio(65536);
    GeargrafxCore::GG_Debug_Run debug = {};
    debug.step_debugger = true;
    auto one_instruction = [&]() {
        int samples = 0;
        core.RunToVBlank(frame.data(), audio.data(), &samples, &debug, false);
    };
    unsigned first_pc = cpu->PC->GetValue();
    if (memory->Read(first_pc) != 0x78) return 5;
    one_instruction();
    bool stepping = cpu->PC->GetValue() == first_pc + 1;
    // B2: CAP validity follows stepping success -- detector_valid is true only
    // when single-step execution is confirmed; a stepping failure returns 6
    // below with detector false and runs no observation cycle.
    std::printf("CAP {\"instruction_step\":%s,\"bios_loaded\":%s,\"loader\":\"%s\",\"cdrom_hardware\":%s,\"cdrom_media\":%s,\"disc_given\":%s,\"drive_ready\":%s,\"table_slots\":81,\"table_base\":%u,\"table_end\":%u,\"detector_valid_over_full_range\":%s,\"input_plane\":true,\"schedule\":\"%s\",\"schedule_events\":%u,\"schedule_domain\":\"%s\",\"timeline\":\"%s\",\"table_probe_compat\":\"gen3-schedule-minus\",\"cd_timeline\":\"fused-cd-v1\",\"cd_detail_cap\":%u}\n",
                stepping ? "true" : "false", have_disc ? "true" : "false",
                have_disc ? "LoadBiosFromBuffer(syscard)+LoadMedia(cue)" : "SetCDROMType(STANDARD)+LoadHuCardFromBuffer",
                core.GetMedia()->IsCDROMHardwareEnabled() ? "true" : "false",
                core.GetMedia()->IsCDROM() ? "true" : "false", have_disc ? "true" : "false",
                core.GetCDROMMedia()->IsReady() ? "true" : "false",
                kTableBase, kTableEnd, stepping ? "true" : "false",
                schedule_text.c_str(), (unsigned)(schedule.size() + fschedule.size()),
                frame_domain ? "frame" : "step",
                frame_domain ? "cycle+frame+step" : "cycle+step",
                64u);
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
        // Released baseline via the public controller API only (the same call
        // run_input_guest makes before its frame loop). Silent: INPUT lines
        // mark scheduled events only. No guest RAM/register/MPR/IRQ/CD/SCSI
        // state is touched by the probe itself.
        core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
        // Fused-CD time series for THIS cycle (cold/warm split: a fresh
        // instance per cycle, so CD_SUMMARY gap/aggregate status never mixes
        // cycles; the shared trace-consumption cursor above stays monotonic
        // because ResetMedia does not touch the trace logger).
        FusedCdTimelineConfig cd_config = FusedCdTimelineDefaultConfig();
        cd_config.commercial_output = commercial;
        FusedCdTimeline cd_tl(cd_config);
        const char* cd_domain = frame_domain ? "cycle+frame+step" : "cycle+step";
        // Position on the module's declared timeline domain: step-indexed in
        // the step domain, frame-indexed in the frame domain (TABLE arrival
        // below always uses the step index, even in the frame domain).
        auto cd_pos = [&](long cur_step, long cur_frame) -> long {
            return frame_domain ? cur_frame : cur_step;
        };
        // Drain newly logged TRACE_SCSI entries into the module (event-time).
        // CONSUMPTION-FRAME semantics (R1-3): entries are attributed to the
        // frame/step where the drain observes them (loop-top/terminal sites),
        // not to the exact event frame. The exact core clock travels with
        // each detail in event_cycle for future clock-anchored attribution;
        // per-interval max_interval_scsi is therefore consumption-attributed
        // and MUST NOT be read as exact event-frame attribution. Lightweight
        // tracer-style accounting: overwritten-before-read spans demote the
        // SCSI max (note_core_gap), counter/capacity surprises are
        // fail-closed discontinuities (note_discontinuity). Command payload
        // bytes (entry.scsi.data) are never read or forwarded -- only the
        // opcode metadata, LBA/param word, status, phase and entry cycle.
        auto drain_trace = [&](long cur_step, long cur_frame) {
            unsigned long long total = trace->GetTotalLogged();
            unsigned capacity = trace->GetCapacity();
            unsigned count = trace->GetCount();
            if (total < trace_observed || capacity != trace_capacity) {
                cd_tl.note_discontinuity();
                trace_observed = total;
                trace_capacity = capacity;
                return;
            }
            unsigned long long first = total > capacity ? total - capacity : 0;
            unsigned long long retained = total <= capacity ? total : capacity;
            if ((unsigned long long)count != retained) {
                cd_tl.note_discontinuity();
                trace_observed = total;
                return;
            }
            if (trace_observed < first) {
                cd_tl.note_core_gap((unsigned long)(first - trace_observed));
                trace_observed = first;
            }
            long pos = cd_pos(cur_step, cur_frame);
            for (; trace_observed < total; ++trace_observed) {
                const GG_Trace_Entry& entry =
                    trace->GetEntry((unsigned)(trace_observed - first));
                if (entry.type != TRACE_SCSI) continue;
                cd_tl.note_scsi_event(cycle, pos,
                                        (unsigned long long)entry.cycle,
                                        (unsigned)entry.scsi.event,
                                        (unsigned)entry.scsi.command,
                                        (unsigned)entry.scsi.param,
                                        (unsigned)entry.scsi.status,
                                        (int)entry.scsi.phase);
            }
        };
        // First TABLE arrival on the same (cycle, step) timeline
        // (correspondence marker only, never a transfer claim; causality
        // NOT_CLAIMED by the module). Step-indexed in both domains.
        bool table_arrival_fed = false;
        std::set<std::string> seen;
        int last_phase = (int)*scsi->PHASE;
        int events = 0;
        long arrival = -1;
        long confirmed_steps = 0;
        unsigned halt_pc = 0;
        bool halt_confirmed = false;
        std::string reason = "budget";
        long step = 0;
        // Cycle entry boundary (explicit): cold starts from the pre-stepping
        // check state (SEI + PC advance, executed before run_once); warm re-reads
        // post-ResetMedia(true) state here. The B1 exit drain below pairs with
        // this entry read as the pre/post states of each executed instruction.
        unsigned prev_pc = cpu->PC->GetValue();
        unsigned prev_sp = cpu->S->GetValue() & 0xFF;
        int api_calls = 0;
        bool api_truncated = false;
        long api_dropped = 0;
        // TABLE aggregates: cap-independent, always complete over the full run.
        unsigned long table_counts[kNumSlots];
        unsigned long table_jsr_counts[kNumSlots];
        unsigned long table_jmp_counts[kNumSlots];
        unsigned long table_confirmed_counts[kNumSlots];
        for (unsigned i = 0; i < kNumSlots; i++)
            table_counts[i] = table_jsr_counts[i] = table_jmp_counts[i] = table_confirmed_counts[i] = 0;
        unsigned long table_total = 0;
        unsigned long nontable_total = 0;
        // Schedule issue tracking (R1-1): issued counts events actually fired
        // this cycle; unissued = domain-schedule size - issued (early-halt
        // break leaves later events unfired; frame domain adds unreached
        // schedule frames). schedule_complete states every
        // scheduled event fired this cycle. It is tracked INDEPENDENTLY of
        // table_complete: unissued events alone never invalidate the acquired
        // TABLE aggregates (table_complete stays observation_valid), but an
        // incomplete schedule must not be read as a completed RUN condition.
        long schedule_issued = 0;
        // Frame accounting (VDC VPOS wrap counting, per cycle): frame 1 is
        // the VPOS span containing the cycle-entry state; every wrap
        // (current < previous) opens the next frame. Pure state reads via
        // the public VDC state pointer -- never a guest write. Cold and warm
        // cycles each restart at frame 1 (master clock and VDC reset under
        // ResetMedia(true); prev_vpos is re-read at entry either way).
        auto vdc_vpos = core.GetHuC6260()->GetState()->VPOS;
        long frame = 1;
        long prev_vpos = (long)*vdc_vpos;
        // Edge-trigger: schedule events fire ONCE, at the first loop top
        // observed inside their frame -- not on every step the frame spans.
        // True at cycle entry (frame 1 opens at step 0) and on each rollover.
        bool frame_opened = true;
        if (frame_domain) {
            // Frame 1 opens at the cycle-entry state (step 0): emit its
            // boundary + CD snapshot explicitly so every frame in the run
            // has a (cycle, frame, step) correspondence record even when no
            // rollover was observed yet. The sample-time feed below is the
            // module's cycle-entry baseline (first snapshot only arms the
            // delta detector; it records nothing by itself).
            std::printf("FRAME {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"master_clock\":%llu}\n",
                        cycle, frame, step,
                        (unsigned long long)core.GetMasterClockCycles());
            // Medium-specific load sector/count are SYNTHETIC-mode diagnostics;
            // commercial mode redacts them (R1-5) while keeping phase/signals.
            if (commercial)
                std::printf("CDSNAP {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"time_base\":\"sample\",\"evidence\":\"AUXILIARY\","
                            "\"scsi_phase\":%d,\"scsi_signals\":%u,"
                            "\"cd_irq_active\":%u,\"cd_irq_enabled\":%u}\n",
                            cycle, frame, step,
                            (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS,
                            (unsigned)*cdrom->ACTIVE_IRQS, (unsigned)*cdrom->ENABLED_IRQS);
            else
                std::printf("CDSNAP {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"time_base\":\"sample\",\"evidence\":\"AUXILIARY\","
                            "\"scsi_phase\":%d,\"scsi_signals\":%u,\"load_sector\":%u,\"load_count\":%u,"
                            "\"cd_irq_active\":%u,\"cd_irq_enabled\":%u}\n",
                            cycle, frame, step,
                            (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS, (unsigned)*scsi->LOAD_SECTOR,
                            (unsigned)*scsi->LOAD_SECTOR_COUNT, (unsigned)*cdrom->ACTIVE_IRQS, (unsigned)*cdrom->ENABLED_IRQS);
        }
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
            if (!(from_pc >= kPayloadLo && from_pc < kPayloadHi)) return;
            if (!(to_pc >= kTableBase)) return;
            {
                unsigned slot = 0; bool in_table = false;
                if (to_pc >= kTableBase && to_pc < kTableEnd && (to_pc - kTableBase) % 3 == 0) {
                    in_table = true; slot = (to_pc - kTableBase) / 3;
                }
                unsigned sdelta = (from_sp + 256 - to_sp) & 0xFF;
                // Return validation internally (no stack bytes / addresses emitted).
                // Stack page is logical $2100 via MPR1; MPR1 must be WRAM bank $F8.
                const char* stack_check = "UNKNOWN";
                bool ret_match = false;
                if (memory->GetMpr(1) == 0xF8) {
                    const u8* wram = memory->GetWorkingRAM();
                    unsigned b0 = wram[0x100 + ((to_sp + 1) & 0xFF)] & 0xFF;
                    unsigned b1 = wram[0x100 + ((to_sp + 2) & 0xFF)] & 0xFF;
                    unsigned ret = b0 | (b1 << 8);
                    if (ret == (unsigned)(from_pc + 2)) { stack_check = "MATCH"; ret_match = true; }
                    else stack_check = "MISMATCH";
                }
                bool jsr_confirmed = (in_table && sdelta == 2 &&
                    std::strcmp(stack_check, "MATCH") == 0 && ret_match &&
                    memory->GetMpr(1) == 0xF8);
                // Cap-independent aggregation first: never truncated.
                if (in_table && slot < kNumSlots) {
                    table_counts[slot]++;
                    table_total++;
                    if (sdelta == 2) table_jsr_counts[slot]++;
                    if (sdelta == 0) table_jmp_counts[slot]++;
                    if (jsr_confirmed) table_confirmed_counts[slot]++;
                    // Same-run correspondence marker: first TABLE arrival on
                    // the fused-CD timeline, step-indexed in both domains.
                    if (!table_arrival_fed) {
                        table_arrival_fed = true;
                        cd_tl.note_table_arrival(cycle, arrival_step);
                    }
                } else {
                    nontable_total++;
                }
                // Bounded detailed records second: over-cap detail is dropped.
                if ((unsigned)api_calls >= max_apicalls) { api_truncated = true; api_dropped++; }
                else { api_calls++;
                const char* ret_json = stack_check[0] == 'M' && std::strcmp(stack_check, "MATCH") == 0 ? "true" :
                    std::strcmp(stack_check, "MISMATCH") == 0 ? "false" : "null";
                std::printf("APICALL {\"cycle\":\"%s\",\"step\":%ld,\"caller_pc\":%u,\"entry_pc\":%u,"
                            "\"in_table\":%s,\"slot\":%u,\"sp_before\":%u,\"sp_after\":%u,\"sp_delta\":%u,"
                            "\"caller_a\":%u,\"caller_x\":%u,\"caller_y\":%u,\"caller_p\":%u,"
                            "\"stack_check\":\"%s\",\"return_matches_caller\":%s,\"idr\":%u,\"irr\":%u,\"mpr\":[",
                            cycle, arrival_step, from_pc, to_pc, in_table ? "true" : "false", slot,
                            from_sp, to_sp, sdelta,
                            cpu->A->GetValue(), cpu->X->GetValue(), cpu->Y->GetValue(), cpu->P->GetValue(),
                            stack_check, ret_json, (unsigned)*cpu->IDR, (unsigned)*cpu->IRR);
                for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
                std::printf("]}\n"); }
            }
        };
        // Cycle-entry fused-CD baseline: the module's first snapshot only
        // arms the load/phase delta detector (records nothing); every later
        // loop-top snapshot then observes genuine during-run deltas. Drained
        // first so a stepping-check-instruction event (implausible, but
        // exact) is attributed at the entry position, not lost.
        drain_trace(step, frame);
        cd_tl.note_snapshot(cycle, cd_pos(step, frame), (int)*scsi->PHASE,
                             (unsigned)*scsi->LOAD_SECTOR,
                             (unsigned)*scsi->LOAD_SECTOR_COUNT);
        while (step < max_steps) {
            unsigned pc = cpu->PC->GetValue();
            unsigned cur_sp = cpu->S->GetValue() & 0xFF;
            // Fused-CD event-time drain FIRST (entries logged by previously
            // executed instructions), then the sample-time snapshot for this
            // loop top -- both on the same (cycle, pos) timeline, before the
            // TABLE watch so arrival-before-input order is kept end to end.
            // CONSUMPTION attribution (R1-3): an entry logged by the
            // instruction that crossed a VDC frame boundary is observed at
            // the NEXT loop top, i.e. possibly before this iteration detects
            // the rollover below; boundary events therefore attribute to the
            // prior frame's consumption interval. Totals stay lossless; only
            // per-frame max_interval_scsi attribution shifts. Exact
            // event-frame attribution would need a clock-anchored mapping
            // and is NOT claimed; event_cycle is preserved per detail.
            drain_trace(step, frame);
            cd_tl.note_snapshot(cycle, cd_pos(step, frame), (int)*scsi->PHASE,
                                 (unsigned)*scsi->LOAD_SECTOR,
                                 (unsigned)*scsi->LOAD_SECTOR_COUNT);
            // Arrival-before-input (R1-3): the TABLE watch below aggregates
            // the transition that already LANDED at this step (executed by
            // the previous iteration, or the cycle-entry state for step 0),
            // and it is emitted BEFORE the INPUT line of this same step.
            // Output order therefore matches arrival order: a same-step
            // TABLE APICALL must never be misread as caused by the later
            // INPUT event. Arrival attribution itself is unchanged (Gen3
            // observe_transition args/order preserved; exact-once drain
            // below untouched); INPUT still applies at the same (cycle,step).
            // TABLE watch: WRAM payload -> BIOS region, before executing entry.
            // The TABLE predicate is evaluated for EVERY transfer, independent
            // of the detailed-record cap, so late TABLE events are counted.
            // B1: aggregate the transition that landed here; the budget-final
            // (or halt-break pending) transition is drained exactly once after
            // the loop, so every executed instruction counts exactly once.
            observe_transition(step, prev_pc, pc, prev_sp, cur_sp);
            // Fused input plane: finite schedule applied through the pinned
            // core's public controller API. Step domain fires at VBlank-free
            // step boundaries exactly as the #917 probe (step indices are NOT
            // frames; byte-identical INPUT lines). Frame domain fires at VDC
            // frame boundaries: events whose frame equals the current derived
            // frame apply at this loop top (press: guest observes the level
            // while this frame executes; release for frame G: last pressed
            // frame G-1). Each event carries its controller readback on the
            // same INPUT line. Duplicate same-key events fire in input order;
            // out-of-order keys fire in loop order (see parser contracts).
            // Frame rollover is sampled AFTER the TABLE watch above
            // (arrival-before-input order preserved: TABLE, then FRAME, then
            // INPUT) and BEFORE the schedule application below, so an event
            // for the new frame fires at the first step observed inside it.
            // Step-primary invariant: boundary sampling never disturbs the
            // TABLE watch, the exact-once drain, or the step budget.
            if (frame_domain) {
                long cur_vpos = (long)*vdc_vpos;
                if (cur_vpos < prev_vpos) {
                    frame++;
                    frame_opened = true;
                    std::printf("FRAME {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"master_clock\":%llu}\n",
                                cycle, frame, step,
                                (unsigned long long)core.GetMasterClockCycles());
                    // Sample-time CD snapshot (D vocabulary; AUXILIARY: may
                    // miss transitions fully inside one frame). The matching
                    // sample-time feed closes this frame's SCSI interval, so
                    // max_interval_scsi is per-VDC-frame in the frame domain.
                    // Medium-specific load sector/count are SYNTHETIC-mode diagnostics;
                    // commercial mode redacts them (R1-5) while keeping phase/signals.
                    if (commercial)
                        std::printf("CDSNAP {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"time_base\":\"sample\",\"evidence\":\"AUXILIARY\","
                                    "\"scsi_phase\":%d,\"scsi_signals\":%u,"
                                    "\"cd_irq_active\":%u,\"cd_irq_enabled\":%u}\n",
                                    cycle, frame, step,
                                    (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS,
                                    (unsigned)*cdrom->ACTIVE_IRQS, (unsigned)*cdrom->ENABLED_IRQS);
                    else
                        std::printf("CDSNAP {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"time_base\":\"sample\",\"evidence\":\"AUXILIARY\","
                                    "\"scsi_phase\":%d,\"scsi_signals\":%u,\"load_sector\":%u,\"load_count\":%u,"
                                    "\"cd_irq_active\":%u,\"cd_irq_enabled\":%u}\n",
                                    cycle, frame, step,
                                    (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS, (unsigned)*scsi->LOAD_SECTOR,
                                    (unsigned)*scsi->LOAD_SECTOR_COUNT, (unsigned)*cdrom->ACTIVE_IRQS, (unsigned)*cdrom->ENABLED_IRQS);
                    cd_tl.note_snapshot(cycle, frame, (int)*scsi->PHASE,
                                         (unsigned)*scsi->LOAD_SECTOR,
                                         (unsigned)*scsi->LOAD_SECTOR_COUNT);
                    cd_tl.note_interval_end();
                }
                prev_vpos = cur_vpos;
                // Edge-triggered (see frame_opened): each event fires exactly
                // once per cycle, at the first step of its frame. Same-frame
                // duplicates keep input order (zero-width hold "8p,8r").
                if (frame_opened) {
                    frame_opened = false;
                for (const auto& ev : fschedule)
                    if (ev.frame == frame) {
                        if (ev.action == 'p') core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN);
                        else core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
                        schedule_issued++;
                        std::printf("INPUT {\"cycle\":\"%s\",\"frame\":%ld,\"step\":%ld,\"master_clock\":%llu,\"action\":\"%s\",\"run_pressed\":%s}\n",
                                    cycle, frame, step,
                                    (unsigned long long)core.GetMasterClockCycles(),
                                    ev.action == 'p' ? "press" : "release",
                                    core.GetInput()->IsKeyPressed(GG_CONTROLLER_1, GG_KEY_RUN) ? "true" : "false");
                        cd_tl.note_input(cycle, frame, ev.action == 'p');
                    }
                }
            } else {
                for (const auto& ev : schedule)
                    if (ev.step == step) {
                        if (ev.action == 'p') core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN);
                        else core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
                        schedule_issued++;
                        std::printf("INPUT {\"cycle\":\"%s\",\"step\":%ld,\"action\":\"%s\",\"run_pressed\":%s}\n",
                                    cycle, step, ev.action == 'p' ? "press" : "release",
                                    core.GetInput()->IsKeyPressed(GG_CONTROLLER_1, GG_KEY_RUN) ? "true" : "false");
                        cd_tl.note_input(cycle, step, ev.action == 'p');
                    }
            }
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
        // Cycle-end fused-CD closeout: drain entries the budget-final (or
        // halt-break pending) instruction logged, take the closing sample so
        // load progress on the final step is observed during the run (not
        // reconstructed from end-state later), then close the SCSI interval.
        // Step domain: the whole cycle is one interval; frame domain:
        // intervals already closed per VDC frame above, so this closes the
        // trailing partial frame.
        drain_trace(step, frame);
        cd_tl.note_snapshot(cycle, cd_pos(step, frame), (int)*scsi->PHASE,
                             (unsigned)*scsi->LOAD_SECTOR,
                             (unsigned)*scsi->LOAD_SECTOR_COUNT);
        cd_tl.note_interval_end();
        // Cap-independent TABLE summary: complete even when detail truncated.
        // detector_valid_over_full_range (when true) states the watch covered
        // the whole PUBLIC range x full TABLE range without cap dependence.
        // Consumer rule (beta): with both validity flags true, table_total==0
        // reads as ZERO_OBSERVED (table_total>0 as TABLE_OBSERVED) over the
        // executed range -- no halt-confirmation and no untruncated detail
        // window required, because aggregation precedes the cap and the drain
        // closes the final step. Detail DISTRIBUTIONS beyond the recorded
        // window stay forbidden (they additionally require apicall_truncated
        // false); halt-reaching and game-boot claims are never licensed here.
        // table_complete states these aggregates cover every executed eligible
        // transition of THIS cycle only -- it is NOT game-boot completion.
        std::printf("TABLE_SUMMARY {\"cycle\":\"%s\",\"detector_valid_over_full_range\":%s,\"table_complete\":%s,"
                    "\"table_total\":%lu,\"nontable_total\":%lu,\"table_counts\":[",
                    cycle, observation_valid ? "true" : "false", observation_valid ? "true" : "false",
                    table_total, nontable_total);
        for (unsigned i = 0; i < kNumSlots; i++) std::printf("%s%lu", i ? "," : "", table_counts[i]);
        std::printf("],\"table_jsr_counts\":[");
        for (unsigned i = 0; i < kNumSlots; i++) std::printf("%s%lu", i ? "," : "", table_jsr_counts[i]);
        std::printf("],\"table_jmp_counts\":[");
        for (unsigned i = 0; i < kNumSlots; i++) std::printf("%s%lu", i ? "," : "", table_jmp_counts[i]);
        std::printf("],\"table_confirmed_counts\":[");
        for (unsigned i = 0; i < kNumSlots; i++) std::printf("%s%lu", i ? "," : "", table_confirmed_counts[i]);
        std::printf("]}\n");
        regs("RUN", reason.c_str(), step);
        // Schedule completion (R1-1, per cycle, independent of TABLE):
        // schedule_complete is true iff every scheduled event fired this
        // cycle (issued == domain schedule size). Early-halt break -- or, in
        // the frame domain, schedule frames never reached within the step
        // budget -- leaves later events unfired (unissued > 0, complete
        // false) while the acquired TABLE aggregates stay complete
        // (table_complete unaffected).
        long schedule_total = (long)(schedule.size() + fschedule.size());
        long schedule_unissued = schedule_total - schedule_issued;
        bool schedule_complete = (schedule_unissued == 0);
        std::printf(",\"reason\":\"%s\",\"halt_confirmed\":%s,\"halted_after_step\":%ld,\"halt_confirmation_steps\":%ld,\"halt_confirmation_required\":%ld,\"apicall_truncated\":%s,\"apicall_dropped\":%ld,"
                    "\"detector_valid_over_full_range\":%s,\"table_complete\":%s,\"table_total\":%lu,\"nontable_total\":%lu,"
                    "\"schedule_events\":%u,\"schedule_issued\":%ld,\"schedule_unissued\":%ld,\"schedule_complete\":%s",
                    reason.c_str(), halt_confirmed ? "true" : "false", arrival, confirmed_steps, kHaltConfirmSteps, api_truncated ? "true" : "false", api_dropped,
                    observation_valid ? "true" : "false", observation_valid ? "true" : "false",
                    table_total, nontable_total,
                    (unsigned)(schedule.size() + fschedule.size()), schedule_issued, schedule_unissued,
                    schedule_complete ? "true" : "false");
        if (!commercial) { hex("result_hex", kResultOffset, 32); hex("buffer_hex", kBufferOffset, kBufferBytes); }
        std::printf("}\n");
        // Fused-CD time series for this cycle (structural only: counts,
        // phases, timeline positions -- no guest bytes, no payload bytes,
        // no disassembly. Medium-specific LBA/param/load values are redacted
        // in commercial mode (module commercial_output); aggregates still
        // count every event. Safe in commercial mode, so it is emitted
        // unconditionally like TABLE_SUMMARY). Same (cycle, pos)
        // timeline as the INPUT/TABLE lines above; correspondence scope is
        // same-run-only with causality NOT_CLAIMED.
        cd_tl.emit_details(cd_domain);
        cd_tl.emit_summary(cd_domain, cycle);
    };
    run_once(false);
    core.ResetMedia(true);
    run_once(true);
    return 0;
}
