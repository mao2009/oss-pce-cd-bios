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
// - OSS_PCE_PROBE_MEM_DELTA = 0 | 1 (default 0): when 1 and a watch slot is
//   selected, snapshot the physical WRAM/backup-RAM/CD-ROM-RAM arrays and VDC
//   VRAM at each validated JSR entry (direct state pointers, no MMIO, no guest
//   writes) and at the correlated continuation candidate emit a MEMDELTA record: per-region changed-byte
//   count plus coalesced half-open changed-offset ranges (bounded, values are
//   NEVER emitted), and the candidate IDR/IRR/timer state. Physical array offsets
//   are structural facts, not guest content, so commercial output stays
//   value-free. A region is reported as changed=0 only when both captures are
//   available and match the expected region size; otherwise the region record
//   is marked "valid":false with a reason and no changed count (an unavailable
//   or resized capture is never zero-filled into a no-change result).
//   Default 0 preserves the historical output byte-for-byte.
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
#include "mem_delta.h"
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
    bool mem_delta = false;
    if (const char* delta_env = std::getenv("OSS_PCE_PROBE_MEM_DELTA")) {
        std::string value(delta_env);
        if (value == "0") mem_delta = false;
        else if (value == "1") mem_delta = true;
        else return 2;
    }
    // A memory delta is only meaningful for a watched, validated JSR frame.
    if (mem_delta && watch_slot < 0) return 2;
    // Opt-in single-address read observation (default off). The pinned core's
    // memory breakpoints report only the opcode address of the reading
    // instruction, never the data address; arming exactly one byte at a time
    // turns a hit into a membership answer for that byte ("was it read?").
    // stack_ret_lo/hi arm the low/high byte of the validated JSR return slot
    // (physical WRAM $0100 + (SP_after+1/+2)). Only hit counts are emitted.
    enum ReadAddrMode { READ_ADDR_NONE, READ_ADDR_STACK_RET_LO, READ_ADDR_STACK_RET_HI, READ_ADDR_STACK_RET_BOTH };
    ReadAddrMode read_addr_mode = READ_ADDR_NONE;
    if (const char* addr_env = std::getenv("OSS_PCE_PROBE_READ_ADDR")) {
        std::string value(addr_env);
        if (value == "none") read_addr_mode = READ_ADDR_NONE;
        else if (value == "stack_ret_lo") read_addr_mode = READ_ADDR_STACK_RET_LO;
        else if (value == "stack_ret_hi") read_addr_mode = READ_ADDR_STACK_RET_HI;
        else if (value == "stack_ret_both") read_addr_mode = READ_ADDR_STACK_RET_BOTH;
        else return 2;
    }
    if (read_addr_mode != READ_ADDR_NONE && watch_slot < 0) return 2;
    // In-run positive control: once the watched frame reaches its correlated
    // continuation, the same WRAM-read hook is armed at the continuation
    // opcode address. That address is fetched (read) by the next instruction,
    // so a fired hit proves the armed hook can actually fire in this exact
    // configuration. This is a hook-liveness control only: it does NOT prove
    // the hook fires for the stack-page TARGET address, so a zero target count
    // is never reported as "unread" (the target-address control is the
    // synthetic fixture test). RETURN validity is finalized only by POSCTL.
    struct ReadAddrFrame {
        unsigned seq;
        unsigned lo, hi;
        bool armed_lo, armed_hi;
        long hits;
        bool arm_failed, disarm_failed, ambiguous;
        bool stop_on_breakpoint, return_seen;
        unsigned pc_addr;
        bool pc_addr_valid, pc_armed, pc_done;
        long pc_hits;
        bool pc_arm_failed, pc_disarm_failed;
        bool posctl_emitted = false;
        bool cleanup_counted = false;
    };
    std::map<unsigned, ReadAddrFrame> read_addr_frames;
    // Per-frame entry snapshots, keyed by the APICALL sequence number that
    // ApiWatch stores in the frame. Entries are dropped with their frame.
    // A capture holds the bytes actually read and their size; an unavailable
    // capture (null pointer, nonpositive size) stays empty with size 0 and is
    // never zero-filled into a fake array.
    struct RegionCapture {
        unsigned size;
        std::vector<u8> bytes;
    };
    struct MemSnapshot {
        RegionCapture wram, bram, cdram, vram;
    };
    std::map<unsigned, MemSnapshot> snapshots;
    auto snap_region = [](u8* data, int size) {
        RegionCapture r = {0, {}};
        if (data == nullptr || size <= 0) return r;
        r.bytes.assign(data, data + size);
        r.size = (unsigned)size;
        return r;
    };
    // Expected byte size per region, read once from the core. A capture is
    // comparable only against these sizes, so a mapping/size change makes the
    // pair invalid instead of silently resizing the comparison.
    const unsigned expected_wram = memory->GetWorkingRAMSize() > 0 ? (unsigned)memory->GetWorkingRAMSize() : 0;
    const unsigned expected_bram = memory->GetBackupRAMSize() > 0 ? (unsigned)memory->GetBackupRAMSize() : 0;
    const unsigned expected_cdram = memory->GetCDROMRAMSize() > 0 ? (unsigned)memory->GetCDROMRAMSize() : 0;
    // VRAM is 16-bit words; snapshot the raw bytes so the same bounded
    // offset-range diff applies (byte offsets, little-endian words).
    const unsigned expected_vram = HUC6270_VRAM_SIZE * 2;
    auto snapshot_now = [&]() {
        MemSnapshot s;
        s.wram = snap_region(memory->GetWorkingRAM(), memory->GetWorkingRAMSize());
        s.bram = snap_region(memory->GetBackupRAM(), memory->GetBackupRAMSize());
        s.cdram = snap_region(memory->GetCDROMRAM(), memory->GetCDROMRAMSize());
        s.vram = snap_region(reinterpret_cast<u8*>(core.GetHuC6270_1()->GetVRAM()), HUC6270_VRAM_SIZE * 2);
        return s;
    };
    // I/O-side state at the call boundary (register values only, never memory
    // content): SCSI phase/signals/transfer and CD-ROM IRQ/BRAM/fader state.
    auto print_io = [&]() {
        std::printf(",\"scsi_phase\":%d,\"scsi_signals\":%u,\"load_sector\":%u,\"load_count\":%u,"
                    "\"cd_irq_active\":%u,\"cd_irq_enabled\":%u,\"bram_enabled\":%s,\"cd_reset\":%u,\"fader\":%u",
                    (int)*scsi->PHASE, (unsigned)*scsi->SIGNALS, (unsigned)*scsi->LOAD_SECTOR,
                    (unsigned)*scsi->LOAD_SECTOR_COUNT, (unsigned)*cdrom->ACTIVE_IRQS,
                    (unsigned)*cdrom->ENABLED_IRQS, *cdrom->BRAM_ENABLED ? "true" : "false",
                    (unsigned)*cdrom->RESET, (unsigned)*cdrom->FADER);
    };
    // Emit one bounded, value-free region delta. Only two available captures
    // that both match the expected region size are diffed; anything else is
    // marked invalid explicitly, so an unavailable or resized capture can
    // never be reported as a no-change result (changed=0).
    auto print_region = [](const char* name, const RegionCapture& before,
                           const RegionCapture& after, unsigned expected) {
        const MemDeltaValidity validity = MemDeltaCheckPair(
            before.bytes.data(), before.size, after.bytes.data(), after.size, expected);
        if (validity != MEM_DELTA_VALID) {
            std::printf(",\"%s\":{\"valid\":false,\"reason\":\"%s\",\"before_size\":%u,\"after_size\":%u}",
                        name, validity == MEM_DELTA_UNAVAILABLE ? "unavailable" : "size_mismatch",
                        before.size, after.size);
            return;
        }
        MemDeltaRange ranges[kMemDeltaMaxRanges];
        MemDeltaResult r = MemDeltaDiff(before.bytes.data(), after.bytes.data(), before.size,
                                        ranges, kMemDeltaMaxRanges);
        std::printf(",\"%s\":{\"valid\":true,\"size\":%u,\"changed\":%u,\"truncated\":%s,\"ranges\":[",
                    name, before.size, r.changed, r.truncated ? "true" : "false");
        for (unsigned i = 0; i < r.ranges; i++)
            std::printf("%s[%u,%u]", i ? "," : "", ranges[i].start, ranges[i].end);
        std::printf("]}");
    };
    std::vector<u8> frame(1024 * 512 * 4);
    std::vector<s16> audio(65536);
    GeargrafxCore::GG_Debug_Run debug = {};
    debug.step_debugger = true;
    // The core only checks memory breakpoints when the debugger caller enables
    // them; a hit also ends the step. Without this the armed hook could never
    // fire (the positive control proved that: 0 hits at a fetched address).
    debug.stop_on_breakpoint = (read_addr_mode != READ_ADDR_NONE);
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

    bool abort_observation = false;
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
        int read_addr_discarded = 0;      // frames dropped before their RETURN
        int read_addr_cleanup_failed = 0; // breakpoints that could not be removed
        // Fail closed on discarded or unterminated read-address frames: every
        // armed breakpoint is removed (result validated), and a frame that had
        // already emitted RETURN gets a paired POSCTL with validity false, so
        // the Python driver never pairs a RETURN with a missing or optimistic
        // control. Frames dropped before RETURN are counted in RUN instead.
        auto discard_read_frames = [&](const char* why) {
            for (auto& item : read_addr_frames) {
                ReadAddrFrame& f = item.second;
                bool removed = true;
                if (f.armed_lo) {
                    if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.lo)) f.armed_lo = false;
                    else { f.disarm_failed = true; removed = false; }
                }
                if (f.armed_hi) {
                    if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.hi)) f.armed_hi = false;
                    else { f.disarm_failed = true; removed = false; }
                }
                if (f.pc_armed) {
                    if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.pc_addr)) f.pc_armed = false;
                    else { f.pc_disarm_failed = true; removed = false; }
                }
                if (!removed) {
                    if (!f.cleanup_counted) { read_addr_cleanup_failed++; f.cleanup_counted = true; }
                    abort_observation = true;
                }
                if (!f.return_seen) { read_addr_discarded++; continue; }
                // A frame whose POSCTL was already emitted (e.g. positive-control
                // completion or no-control path that hit a removal failure) must
                // not be re-paired here; its leaked breakpoint was already counted.
                if (f.posctl_emitted) continue;
                std::printf("POSCTL {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"pc_addr\":%u,\"pc_hits\":%ld,\"target_hits\":%ld,\"pc_valid\":false,\"read_addr_valid\":false,\"stop_on_breakpoint\":%s,\"state\":\"%s\"}\n",
                            cycle, step, f.seq, f.pc_addr, f.pc_hits, f.hits,
                            f.stop_on_breakpoint ? "true" : "false", why);
            }
            read_addr_frames.clear();
        };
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
            // The $3000-$DFFF address range is WRAM only when from_pc is
            // actually mapped to the work-RAM bank. A banked ROM routine that
            // executes in a window overlapping that range (e.g. the $03
            // CD_READ engine at $C000-$DFFF via MPR6) is not a payload
            // caller; counting its return into BIOS as an APICALL would
            // fabricate a non-table entry with a mismatched stack.
            if (caller_scope == CALLER_WRAM_PAYLOAD
                && memory->GetMpr((from_pc >> 13) & 7) != 0xF8) return;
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
                    if (watch_slot >= 0) { watch.DiscardAll(); discard_read_frames("discarded"); } }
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
                    if (watch.Push(stacked_ret, from_sp, (unsigned)evt_seq, arrival_step)) {
                        if (mem_delta) snapshots[(unsigned)evt_seq] = snapshot_now();
                        if (read_addr_mode != READ_ADDR_NONE) {
                            ReadAddrFrame f = {};
                            f.seq = (unsigned)evt_seq;
                            f.lo = 0x100 + ((to_sp + 1) & 0xFF);
                            f.hi = 0x100 + ((to_sp + 2) & 0xFF);
                            f.stop_on_breakpoint = debug.stop_on_breakpoint;
                            // A hit cannot be attributed to one frame while
                            // another read-address frame is live (nested call):
                            // both are marked ambiguous (fail closed).
                            for (auto& live : read_addr_frames) live.second.ambiguous = true;
                            // Continuation opcode address (stacked_ret + 1).
                            // Only usable when its 8 KiB bank is WRAM.
                            const unsigned cont = stacked_ret + 1;
                            if (cont <= 0xFFFF && memory->GetMpr((cont >> 13) & 7) == 0xF8) {
                                f.pc_addr = cont & 0x1FFF;
                                f.pc_addr_valid = true;
                            }
                            const bool want_lo = read_addr_mode == READ_ADDR_STACK_RET_LO || read_addr_mode == READ_ADDR_STACK_RET_BOTH;
                            const bool want_hi = read_addr_mode == READ_ADDR_STACK_RET_HI || read_addr_mode == READ_ADDR_STACK_RET_BOTH;
                            if (want_lo)
                                f.armed_lo = processor->AddBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.lo, f.lo, false, true, false, false);
                            if (want_hi)
                                f.armed_hi = processor->AddBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.hi, f.hi, false, true, false, false);
                            if ((want_lo && !f.armed_lo) || (want_hi && !f.armed_hi)) {
                                f.arm_failed = true;
                                // Roll back what was armed; a failed rollback is
                                // itself a disarm failure (breakpoint may leak).
                                if (f.armed_lo) { if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.lo)) f.armed_lo = false; else f.disarm_failed = true; }
                                if (f.armed_hi) { if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.hi)) f.armed_hi = false; else f.disarm_failed = true; }
                            }
                            read_addr_frames[f.seq] = f;
                        }
                    } else {
                        watch.DiscardAll();
                        discard_read_frames("discarded");
                        snapshots.clear();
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
                if (mem_delta) {
                    std::printf(",\"timer\":%s,\"timer_counter\":%u,\"timer_reload\":%u,\"speed\":%d",
                                *cpu->TIMER ? "true" : "false", (unsigned)*cpu->TIMER_COUNTER,
                                (unsigned)*cpu->TIMER_RELOAD, (int)*cpu->SPEED);
                    print_io();
                }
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
            {
                // Stack correlation only: no instruction is read to prove an
                // executed RTS (Memory::Read is not side-effect free).
                std::string read_addr_suffix;
                std::string posctl_now;
                if (!read_addr_frames.empty() && processor->MemoryBreakpointHit()) {
                    if (read_addr_frames.size() == 1) {
                        ReadAddrFrame& f = read_addr_frames.begin()->second;
                        // Target and positive control are never armed together.
                        if (f.pc_armed) f.pc_hits++; else f.hits++;
                    } else {
                        for (auto& item : read_addr_frames) item.second.ambiguous = true;
                    }
                }
                // Positive control completed: one step after arming, the
                // continuation opcode fetch has happened. Disarm and report.
                // This is where RETURN validity is finalized, never at RETURN.
                for (auto it = read_addr_frames.begin(); it != read_addr_frames.end(); ) {
                    ReadAddrFrame& f = it->second;
                    if (!f.pc_armed || f.pc_done) { ++it; continue; }
                    bool removed = true;
                    if (f.pc_armed) {
                        if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.pc_addr)) f.pc_armed = false;
                        else { f.pc_disarm_failed = true; removed = false; }
                    }
                    f.pc_done = true;
                    f.posctl_emitted = true;
                    const bool structural = !f.arm_failed && !f.disarm_failed && !f.ambiguous && f.stop_on_breakpoint;
                    const bool pc_valid = !f.pc_arm_failed && !f.pc_disarm_failed && f.pc_hits > 0;
                    const bool final_valid = structural && pc_valid;
                    std::printf("POSCTL {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"pc_addr\":%u,\"pc_hits\":%ld,\"target_hits\":%ld,\"pc_valid\":%s,\"read_addr_valid\":%s,\"stop_on_breakpoint\":%s,\"state\":\"ok\"}\n",
                                cycle, step, f.seq, f.pc_addr, f.pc_hits, f.hits, pc_valid ? "true" : "false",
                                final_valid ? "true" : "false", f.stop_on_breakpoint ? "true" : "false");
                    if (!removed || f.armed_lo || f.armed_hi || f.pc_armed) {
                        if (!removed && !f.cleanup_counted) { read_addr_cleanup_failed++; f.cleanup_counted = true; abort_observation = true; }
                        // Keep the frame (and any still-armed breakpoint) tracked
                        // for cycle-end cleanup; do not carry it as erased.
                        ++it;
                    } else {
                        it = read_addr_frames.erase(it);
                    }
                }
                ApiWatchResult wr = watch.Observe(cpu->PC->GetValue(),
                                                  cpu->S->GetValue() & 0xFF, step,
                                                  memory->GetMpr(1) == 0xF8);
                if (wr.kind != ApiWatchResult::NONE && read_addr_mode != READ_ADDR_NONE) {
                    auto it = read_addr_frames.find(wr.seq);
                    if (it != read_addr_frames.end()) {
                        ReadAddrFrame& f = it->second;
                        bool target_removal_failed = false;
                        if (f.armed_lo) {
                            if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.lo)) f.armed_lo = false;
                            else { f.disarm_failed = true; target_removal_failed = true; }
                        }
                        if (f.armed_hi) {
                            if (processor->RemoveBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.hi)) f.armed_hi = false;
                            else { f.disarm_failed = true; target_removal_failed = true; }
                        }
                        f.return_seen = true;
                        // Structural validity only: the positive control has
                        // not completed yet, so this is never the final answer.
                        const bool structural = !f.arm_failed && !f.disarm_failed && !f.ambiguous && f.stop_on_breakpoint;
                        char suffix[224];
                        std::snprintf(suffix, sizeof(suffix), ",\"read_addr_mode\":\"%s\",\"read_addr_hits\":%ld,\"read_addr_structural_valid\":%s,\"read_addr_pc\":\"%s\",\"read_addr_stop_on_breakpoint\":%s",
                                      read_addr_mode == READ_ADDR_STACK_RET_LO ? "stack_ret_lo" :
                                      read_addr_mode == READ_ADDR_STACK_RET_HI ? "stack_ret_hi" : "stack_ret_both",
                                      f.hits, structural ? "true" : "false",
                                      f.pc_addr_valid ? "pending" : "unavailable",
                                      f.stop_on_breakpoint ? "true" : "false");
                        read_addr_suffix = suffix;
                        bool control = false;
                        if (!target_removal_failed && f.pc_addr_valid && !f.arm_failed && !f.disarm_failed && !f.ambiguous && f.stop_on_breakpoint) {
                            f.pc_armed = processor->AddBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_WRAM, f.pc_addr, f.pc_addr, false, true, false, false);
                            if (!f.pc_armed) f.pc_arm_failed = true;
                            else control = true;
                        }
                        if (!control) {
                            // No positive control is possible: emit a paired
                            // POSCTL now (never a silent or optimistic RETURN).
                            f.pc_done = true;
                            char line[256];
                            std::snprintf(line, sizeof(line), "POSCTL {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"pc_addr\":%u,\"pc_hits\":%ld,\"target_hits\":%ld,\"pc_valid\":false,\"read_addr_valid\":false,\"stop_on_breakpoint\":%s,\"state\":\"no_control\"}\n",
                                          cycle, step, f.seq, f.pc_addr, f.pc_hits, f.hits, f.stop_on_breakpoint ? "true" : "false");
                            posctl_now = line;
                            f.posctl_emitted = true;
                            if (target_removal_failed || f.armed_lo || f.armed_hi || f.pc_armed) {
                                if (target_removal_failed && !f.cleanup_counted) { read_addr_cleanup_failed++; f.cleanup_counted = true; }
                                if (target_removal_failed) abort_observation = true;
                                // Keep frame tracked for cycle-end cleanup.
                            } else {
                                read_addr_frames.erase(it);
                            }
                        }
                    }
                }
                if (mem_delta && wr.kind != ApiWatchResult::NONE) {
                    // The frame returned: diff the arrays against the entry
                    // snapshot. Only offsets and counts are emitted (never
                    // values); an absent frame has no snapshot and no record.
                    auto snap = snapshots.find(wr.seq);
                    if (snap != snapshots.end()) {
                        std::printf("MEMDELTA {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"ret_kind\":\"%s\",\"ret_pc\":%u,\"ret_delta\":%u,"
                                    "\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"sp\":%u,\"mpr\":[",
                                    cycle, step, wr.seq,
                                    wr.kind == ApiWatchResult::CORRELATED ? "correlated" : "anomaly",
                                    wr.ret_pc, wr.delta, cpu->A->GetValue(), cpu->X->GetValue(),
                                    cpu->Y->GetValue(), cpu->P->GetValue(), cpu->S->GetValue());
                        for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
                        std::printf("],\"idr\":%u,\"irr\":%u,\"timer\":%s,\"timer_counter\":%u,\"timer_reload\":%u,\"speed\":%d",
                                    (unsigned)*cpu->IDR, (unsigned)*cpu->IRR, *cpu->TIMER ? "true" : "false",
                                    (unsigned)*cpu->TIMER_COUNTER, (unsigned)*cpu->TIMER_RELOAD, (int)*cpu->SPEED);
                        print_io();
                        MemSnapshot now = snapshot_now();
                        print_region("wram", snap->second.wram, now.wram, expected_wram);
                        print_region("bram", snap->second.bram, now.bram, expected_bram);
                        print_region("cdram", snap->second.cdram, now.cdram, expected_cdram);
                        print_region("vram", snap->second.vram, now.vram, expected_vram);
                        std::printf("}\n");
                        snapshots.erase(snap);
                    }
                }
                if (mem_delta && watch.Depth() == 0) snapshots.clear();
                if (wr.kind != ApiWatchResult::NONE) {
                    std::printf("RETURN {\"cycle\":\"%s\",\"step\":%ld,\"seq\":%u,\"ret_pc\":%u,\"ret_delta\":%u,\"ret_kind\":\"%s\","
                                "\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"sp\":%u,\"mpr\":[",
                                cycle, step, wr.seq, wr.ret_pc, wr.delta,
                                wr.kind == ApiWatchResult::CORRELATED ? "correlated" : "anomaly",
                                cpu->A->GetValue(), cpu->X->GetValue(), cpu->Y->GetValue(),
                                cpu->P->GetValue(), cpu->S->GetValue());
                    for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
                    std::printf("]%s}\n", read_addr_suffix.c_str());
                    // Paired POSCTL for a RETURN whose control could not be armed
                    // (never printed before its RETURN).
                    if (!posctl_now.empty()) std::printf("%s", posctl_now.c_str());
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
        regs("RUN", reason.c_str(), step);
        if (run_down) core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
        watch.Finish();
        snapshots.clear();
        // Cycle cleanup: validate every remaining breakpoint removal and pair
        // any already-returned frame with a fail-closed POSCTL (unterminated).
        discard_read_frames("unterminated");
        std::printf(",\"reason\":\"%s\",\"halt_confirmed\":%s,\"halted_after_step\":%ld,\"halt_confirmation_steps\":%ld,\"halt_confirmation_required\":%ld,\"apicall_truncated\":%s,\"apicall_dropped\":%ld,"
                    "\"read_addr_discarded\":%d,\"read_addr_cleanup_failed\":%d,"
                    "\"apicall_total\":%ld,\"apicall_recorded\":%d,\"apicall_capacity\":%u,\"apicall_table_total\":%ld,\"apicall_nontable_total\":%ld,\"apicall_filtered\":%ld,\"watch_slot\":%d,\"watch_dropped\":%ld,\"watch_unmatched\":%ld,\"watch_matched\":%ld,\"watch_anomaly\":%ld,\"watch_resync\":%ld,\"apicall_coverage_scope\":\"%s\","
                    "\"apicall_valid_start\":%d,\"apicall_valid_end\":%d,\"apicall_coverage\":\"%s\","
                    "\"detector_valid_over_full_range\":%s,\"table_complete\":%s",
                    reason.c_str(), halt_confirmed ? "true" : "false", arrival, confirmed_steps, kHaltConfirmSteps, api_truncated ? "true" : "false", api_dropped,
                    read_addr_discarded, read_addr_cleanup_failed,
                    api_total, api_calls, max_apicalls, api_table_total, api_nontable_total,
                    api_filtered, watch_slot, watch.Dropped(), watch.Unmatched(), watch.Correlated(), watch.Anomaly(), watch.Resync(),
                    watch_slot >= 0 ? "watched-slot" : "all",
                    watch_slot >= 0 ? -1 : 0, watch_slot >= 0 ? -1 : api_calls,
                    watch_slot >= 0 ? "filtered" : (api_truncated ? "dropped-capacity" : "complete"),
                    observation_valid ? "true" : "false", observation_valid ? "true" : "false");
        // Fixed 81-slot TABLE histogram (bounded, structural ints only).
        std::printf(",\"apicall_table_hist\":[");
        for (int i = 0; i < 81; i++) std::printf("%s%ld", i ? "," : "", api_slot_hist[i]);
        std::printf("]");
        if (!commercial) { hex("result_hex", kResultOffset, 32); hex("buffer_hex", kBufferOffset, kBufferBytes); }
        std::printf("}\n");
    };
    run_once(false);
    if (abort_observation) return 2;
    core.ResetMedia(true);
    run_once(true);
    if (abort_observation) return 2;
    return 0;
}
