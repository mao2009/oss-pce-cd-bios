// FUSED RUN+TABLE observer (DEV-only synthetic + opt-in commercial measurement).
// Single probe, single run, single timeline: step-indexed finite RUN schedule
// (public controller API only) + Gen3 TABLE watch (cap-independent, exact-once
// drain) + SCSI PHASE structural events, all keyed on the same (cycle, step)
// timeline. Intended complement to the Wave4 gap: api/table probes have no
// input plane, the frame tracer has only a single press/release pair and no
// TABLE plane, and run_input_guest has a schedule but no TABLE plane.
//
// Schedule semantics (deliberately step-indexed, NOT frame-indexed): events
// are applied at the top of the stepped-instruction loop when the loop step
// counter equals the event step (executable range 0..max_steps-1; the loop
// is while(step < max_steps) from step 0, so step == max_steps never fires
// and is rejected at parse, as is any step >= max_steps; step == 0 fires at
// the first loop top), via GeargrafxCore::KeyPressed/KeyReleased
// (GG_CONTROLLER_1 + GG_KEY_RUN, the same public API the frame tracer and
// run_input_guest use), followed by an IsKeyPressed readback on the same
// INPUT line. Arrival-before-input: the TABLE transition that landed at step
// S is aggregated and (if detailed) emitted BEFORE the INPUT line of step S,
// so output order matches arrival order and a same-step TABLE APICALL must
// never be misread as caused by the later INPUT event (no causality claim).
// Per-cycle schedule completion (schedule_issued/unissued/complete on RUN)
// is tracked independently of TABLE completeness (table_complete): unissued
// events from an early-halt break never invalidate acquired TABLE aggregates.
// A frame-indexed schedule mapping (VBlank boundaries observed
// while stepping) is explicitly NOT claimed here -- that mapping is residual
// D1/D2/D4 work (stepped-vs-free VBlank/IRQ accounting). Do NOT reinterpret
// step indices as frames. Cross-probe synthesis (this probe's step-indexed
// INPUT/TABLE with another probe's frame-indexed INPUT/CD) is reference-only
// and never a same-run arrival proof.
//
// What this probe does NOT do (by design, to stay minimal): no per-frame
// SAMPLE/CD snapshots (frame-tracer domain), no HANDOFF candidates, no RAM
// observation, no pixel/framebuffer/VCE/audio means. Same-run CD coverage is
// the PHASE lines (<=64, SCSI phase changes) plus the RUN end-state SCSI
// fields -- identical to the Gen3 table probe. With schedule "-" (default)
// this probe is behavior-identical to geargrafx_table_entry_probe.cpp except
// for the added CAP keys and the silent released-baseline KeyReleased call.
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
// - APICALL / TABLE_SUMMARY / CAP / HIT / PHASE / RUN / INPUT structural
//   values only (addresses, slots, counts, SP delta, entry regs, MPR, IDR/IRR,
//   return booleans, schedule actions + controller readback). No guest RAM
//   bytes in any line in either mode.
// - RUN/HIT dumps (result_hex/buffer_hex/buffer_head_hex): SYNTHETIC mode
//   only. COMMERCIAL mode generates no RAM dumps at all (no hex() calls), so
//   nothing can leak via stdout/logs even before Python filtering.
// - No genuine disassembly, no proprietary bytes, no ./rom/ writes.
#include "geargrafx_core.h"
#include "memory.h"
#include "media.h"
#include "cdrom.h"
#include "scsi_controller.h"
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

int main(int argc, char** argv) {
    // argv: probe rom cue labels max_steps mode [max_apicalls] [schedule]
    // (synthetic|commercial). max_apicalls is an optional bounded DETAILED
    // APICALL capacity (default 8, allowed 1..64). schedule is an optional
    // finite step-indexed RUN schedule (default "-", no input events), e.g.
    // "0p,2r": at loop-step 0 KeyPressed, at loop-step 2 KeyReleased
    // (GG_CONTROLLER_1 + GG_KEY_RUN via the public core API). At most 64
    // events, each 0..max_steps-1 (executable range; step == max_steps never
    // fires and is rejected). The same schedule runs in both the cold and
    // the warm cycle. With schedule "-" the TABLE/PHASE/RUN output matches
    // geargrafx_table_entry_probe.cpp for identical inputs (probe compat).
    if (argc != 6 && argc != 7 && argc != 8) return 2;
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
    // Finite RUN schedule (step-indexed; "-" = no input). Parsed once here so
    // a malformed schedule fails closed (rc 2) before any guest execution.
    std::vector<InputEvent> schedule;
    {
        const char* schedarg = (argc >= 8) ? argv[7] : "-";
        if (!parse_schedule(schedarg, max_steps, &schedule)) return 2;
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
    std::printf("CAP {\"instruction_step\":%s,\"bios_loaded\":%s,\"loader\":\"%s\",\"cdrom_hardware\":%s,\"cdrom_media\":%s,\"disc_given\":%s,\"drive_ready\":%s,\"table_slots\":81,\"table_base\":%u,\"table_end\":%u,\"detector_valid_over_full_range\":%s,\"input_plane\":true,\"schedule\":\"%s\",\"schedule_events\":%u,\"timeline\":\"cycle+step\",\"table_probe_compat\":\"gen3-schedule-minus\"}\n",
                stepping ? "true" : "false", have_disc ? "true" : "false",
                have_disc ? "LoadBiosFromBuffer(syscard)+LoadMedia(cue)" : "SetCDROMType(STANDARD)+LoadHuCardFromBuffer",
                core.GetMedia()->IsCDROMHardwareEnabled() ? "true" : "false",
                core.GetMedia()->IsCDROM() ? "true" : "false", have_disc ? "true" : "false",
                core.GetCDROMMedia()->IsReady() ? "true" : "false",
                kTableBase, kTableEnd, stepping ? "true" : "false",
                schedule_text.c_str(), (unsigned)schedule.size());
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
        // this cycle; unissued = schedule.size() - issued (early-halt break
        // leaves later-step events unfired). schedule_complete states every
        // scheduled event fired this cycle. It is tracked INDEPENDENTLY of
        // table_complete: unissued events alone never invalidate the acquired
        // TABLE aggregates (table_complete stays observation_valid), but an
        // incomplete schedule must not be read as a completed RUN condition.
        long schedule_issued = 0;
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
        while (step < max_steps) {
            unsigned pc = cpu->PC->GetValue();
            unsigned cur_sp = cpu->S->GetValue() & 0xFF;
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
            // Fused input plane: finite step-indexed schedule applied through
            // the pinned core's public controller API at VBlank-free step
            // boundaries (the loop is instruction-stepped, so there are no
            // frame boundaries here; step indices are NOT frames). Each event
            // carries its controller readback on the same INPUT line, keyed on
            // the same (cycle, step) timeline as TABLE/PHASE/RUN lines.
            // Duplicate same-step events fire in input order; out-of-order
            // steps fire in loop-step order (see parse_schedule contract).
            for (const auto& ev : schedule)
                if (ev.step == step) {
                    if (ev.action == 'p') core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN);
                    else core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
                    schedule_issued++;
                    std::printf("INPUT {\"cycle\":\"%s\",\"step\":%ld,\"action\":\"%s\",\"run_pressed\":%s}\n",
                                cycle, step, ev.action == 'p' ? "press" : "release",
                                core.GetInput()->IsKeyPressed(GG_CONTROLLER_1, GG_KEY_RUN) ? "true" : "false");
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
        // cycle (issued == schedule.size()). Early-halt break leaves later
        // events unfired (unissued > 0, complete false) while the acquired
        // TABLE aggregates stay complete (table_complete unaffected).
        long schedule_unissued = (long)schedule.size() - schedule_issued;
        bool schedule_complete = (schedule_unissued == 0);
        std::printf(",\"reason\":\"%s\",\"halt_confirmed\":%s,\"halted_after_step\":%ld,\"halt_confirmation_steps\":%ld,\"halt_confirmation_required\":%ld,\"apicall_truncated\":%s,\"apicall_dropped\":%ld,"
                    "\"detector_valid_over_full_range\":%s,\"table_complete\":%s,\"table_total\":%lu,\"nontable_total\":%lu,"
                    "\"schedule_events\":%u,\"schedule_issued\":%ld,\"schedule_unissued\":%ld,\"schedule_complete\":%s",
                    reason.c_str(), halt_confirmed ? "true" : "false", arrival, confirmed_steps, kHaltConfirmSteps, api_truncated ? "true" : "false", api_dropped,
                    observation_valid ? "true" : "false", observation_valid ? "true" : "false",
                    table_total, nontable_total,
                    (unsigned)schedule.size(), schedule_issued, schedule_unissued,
                    schedule_complete ? "true" : "false");
        if (!commercial) { hex("result_hex", kResultOffset, 32); hex("buffer_hex", kBufferOffset, kBufferBytes); }
        std::printf("}\n");
    };
    run_once(false);
    core.ResetMedia(true);
    run_once(true);
    return 0;
}
