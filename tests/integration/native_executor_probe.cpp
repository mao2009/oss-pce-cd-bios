// Local-only, guarded native-executor record probe (Issue #173).
// Never distribute this GPL-linked executable, the linked core, or private BIOS bytes.
//
// This probe is a *record source*, not a genuine executor: it runs a synthetic
// guest on the pinned Geargrafx core, one instruction at a time, and prints a
// bounded, machine-readable record stream on stdout. The Python adapter
// (tools/refobs/native_executor.py) parses it strictly and maps it to
// contract.Observation. Nothing here enables genuine System Card execution.
//
// In-core safety carried over from geargrafx_reference_jsr.cpp:
//   1. RAM write protection: Memory::GetMemoryMapWrite() is cleared for every
//      bank except the allowlist-covered page(s).
//   2. CPU-address write breakpoints: a full CPU-address WRITE range is armed so
//      every Memory::Write is signalled while it executes.
//   3. Hardware page: no MPR may hold 0xFF, so the memory-mapped I/O page is
//      unreachable. If any MPR becomes 0xFF the run is rejected.
//   4. Dynamic MPR change: any MPR change rejects the run before the next guest
//      instruction can exploit the new mapping.
//   5. Instruction budget and a hard output cap.
//
// Per-instruction write attribution:
//   - The MPR mapping is snapshotted before (`mpr_in`) and after (`mpr`) each
//     instruction. The physical banks mapped at the eight CPU pages are
//     snapshotted before and after each instruction. Changed bytes become write
//     records with the CPU address, width 1 (Memory::Write is byte-wide), the
//     new value, the physical bank and its region (Memory::GetBankType) and the
//     origin of the write.
//   - A write is resolved to a physical bank only when the written page's
//     mapping is the same before and after the instruction. A page whose
//     mapping changed is left unresolved: the adapter refuses it (MPR_CHANGED,
//     or HARDWARE_PAGE_REACHABLE when either side is $FF) instead of guessing.
//   - Origin is "cpu" for an ordinary store, "interrupt" for the three bytes
//     pushed by an IRQ entry (matched to the pushed PC/P frame), "block" for
//     bytes moved by a block transfer, "vdc" for ST0/ST1/ST2, and "unknown"
//     when nothing can attribute the write. The adapter always refuses
//     "unknown".
//   - A write signalled by the breakpoint with no changed byte is recorded as
//     "attempted" (the disassembled operand address, width 1) when available, or
//     "unattributed" (address unknown) otherwise. The adapter always refuses an
//     attempted write: outside the allowlist it is WRITE_OUTSIDE_ALLOWLIST, and
//     inside it is WRITE_UNATTRIBUTED because the actual written byte was not
//     corroborated. A prevented forbidden store can therefore never look like a
//     clean run.
//   - ST0/ST1/ST2 bypass Memory::Write and reach the VDC; block transfers
//     (TII/TIN/TDD/TIA/TAI) move data outside the ordinary store path. They are
//     recorded as "vdc"/"block" writes so the adapter can refuse them.
//
// Return proof: when the executed opcode is RTS (0x60), the return target is
// computed from the stack before execution. After the RTS one more instruction
// is executed, and the END record only claims return_proven when the next
// record's PC equals that target.
#include "geargrafx_core.h"
#include "huc6270.h"
#include "huc6280.h"
#include "memory.h"
#include <cerrno>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iterator>
#include <string>
#include <sys/time.h>
#include <vector>

namespace {

const unsigned long kGuestBase = 0x3E00;   // page1 -> WRAM, guest program entry
const unsigned long kStubIndex = 0x1E00;   // WRAM index the guest program is written to
const unsigned long kSlot = 0x1E;
const unsigned long kEntry = 0xE000 + 3 * kSlot;
const unsigned kAllowPages = 8 * 0x2000;   // full CPU space
const unsigned long kMaxBudget = 100000UL;
const unsigned long kMaxWritesPerRecord = 4096UL;
const char* kSchema = "pce-native-executor/v1";
const char* kDeadlineEnv = "REFORS_DEADLINE_NS";

struct Write {
    long addr;    // -1 = unknown
    long width;   // -1 = unknown
    long value;   // -1 = unknown
    const char* kind;
    long bank;         // physical bank at write time, -1 = unresolved
    const char* region;  // physical bank region, nullptr = unresolved
    const char* origin;  // who produced the write
};

// A write starts fully unattributed; the caller fills in what it can prove.
Write make_write(long addr, long width, long value, const char* kind)
{
    Write w;
    w.addr = addr;
    w.width = width;
    w.value = value;
    w.kind = kind;
    w.bank = -1;
    w.region = nullptr;
    w.origin = "unknown";
    return w;
}

// Stable names for Memory::GetBankType, so the adapter can classify a target
// without knowing the core's bank layout.
const char* region_name(Memory::MemoryBankType type)
{
    switch (type) {
        case Memory::MEMORY_BANK_TYPE_ROM: return "rom";
        case Memory::MEMORY_BANK_TYPE_BIOS: return "bios";
        case Memory::MEMORY_BANK_TYPE_CARD_RAM: return "card_ram";
        case Memory::MEMORY_BANK_TYPE_BACKUP_RAM: return "backup_ram";
        case Memory::MEMORY_BANK_TYPE_WRAM: return "wram";
        case Memory::MEMORY_BANK_TYPE_CDROM_RAM: return "cdrom_ram";
        case Memory::MEMORY_BANK_TYPE_HARDWARE: return "hardware";
        case Memory::MEMORY_BANK_TYPE_UNUSED: return "unused";
    }
    return nullptr;
}

struct Options {
    unsigned long budget = 0;
    unsigned long allow_start = 0;
    unsigned long allow_end = 0;
    std::string mode;
    unsigned long max_bytes = 0;
};

struct Out {
    unsigned long cap = 0;
    unsigned long used = 0;
    // The core logs to stdout; the machine-readable stream goes to stderr,
    // following the existing guarded probe convention.
    FILE* stream = stderr;

    bool line(const std::string& text)
    {
        if (used + text.size() + 1 > cap)
            return false;
        std::fwrite(text.data(), 1, text.size(), stream);
        std::fputc('\n', stream);
        used += text.size() + 1;
        return true;
    }
};

std::string number_or_null(long value)
{
    if (value < 0)
        return "null";
    char buf[32];
    std::snprintf(buf, sizeof(buf), "%ld", value);
    return buf;
}

std::string quote(const std::string& value)
{
    std::string out = "\"";
    for (char c : value) {
        if (c == '"' || c == '\\')
            out.push_back('\\');
        out.push_back(c);
    }
    out.push_back('"');
    return out;
}

std::string mpr_json_values(const u8* mpr)
{
    std::string out = "[";
    char buf[8];
    for (int i = 0; i < 8; ++i) {
        std::snprintf(buf, sizeof(buf), "%s%u", i ? "," : "", (unsigned)mpr[i]);
        out += buf;
    }
    out += "]";
    return out;
}

std::string mpr_json(Memory* memory)
{
    u8 mpr[8];
    for (int i = 0; i < 8; ++i)
        mpr[i] = memory->GetMpr((u8)i);
    return mpr_json_values(mpr);
}

std::string write_json(const Write& w)
{
    return "{\"addr\":" + number_or_null(w.addr) +
           ",\"width\":" + number_or_null(w.width) +
           ",\"value\":" + number_or_null(w.value) +
           ",\"kind\":" + quote(w.kind) +
           ",\"bank\":" + number_or_null(w.bank) +
           ",\"region\":" + (w.region ? quote(w.region) : std::string("null")) +
           ",\"origin\":" + quote(w.origin) + "}";
}

bool snapshot(Memory* memory, std::vector<u8>& out)
{
    u8** map = memory->GetMemoryMap();
    out.resize(8 * 0x2000);
    for (int page = 0; page < 8; ++page) {
        u8 bank = memory->GetMpr((u8)page);
        u8* base = map[bank];
        if (!base)
            return false;
        std::memcpy(&out[(size_t)page * 0x2000], base, 0x2000);
    }
    return true;
}

struct Observer {
    GeargrafxCore core;
    HuC6280* cpu = nullptr;
    HuC6280::HuC6280_State* st = nullptr;
    Memory* memory = nullptr;
    std::vector<u8> frame;
    std::vector<s16> audio;
    GeargrafxCore::GG_Debug_Run debug = {};

    void step()
    {
        int samples = 0;
        core.RunToVBlank(frame.data(), audio.data(), &samples, &debug, false);
    }

    bool hw_reachable() const
    {
        for (int i = 0; i < 8; ++i)
            if (memory->GetMpr((u8)i) == 0xFF)
                return true;
        return false;
    }
};

// The parent passes an absolute CLOCK_MONOTONIC deadline in nanoseconds. Exec
// preserves the signal mask and ITIMER_REAL, but it also preserves an inherited
// SIG_IGN, so normalize the disposition here before arming. This runs in the
// child only; the parent's handler, mask and timer are untouched.
bool arm_deadline_from_environment()
{
    const char* value = std::getenv(kDeadlineEnv);
    if (value == nullptr || *value == '\0')
        return true;
    char* end = nullptr;
    errno = 0;
    unsigned long long deadline = std::strtoull(value, &end, 10);
    if (errno != 0 || end == value || (end != nullptr && *end != '\0'))
        return false;
    std::signal(SIGALRM, SIG_DFL);
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGALRM);
    if (sigprocmask(SIG_UNBLOCK, &set, nullptr) != 0)
        return false;
    struct timespec now = {};
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return false;
    unsigned long long now_ns =
        (unsigned long long)now.tv_sec * 1000000000ULL +
        (unsigned long long)now.tv_nsec;
    unsigned long long remaining = deadline > now_ns ? deadline - now_ns : 0ULL;
    if (remaining == 0)
        remaining = 1;
    struct itimerval timer = {};
    timer.it_value.tv_sec = (time_t)(remaining / 1000000000ULL);
    timer.it_value.tv_usec = (suseconds_t)((remaining % 1000000000ULL) / 1000ULL);
    if (timer.it_value.tv_sec == 0 && timer.it_value.tv_usec == 0)
        timer.it_value.tv_usec = 1;
    return setitimer(ITIMER_REAL, &timer, nullptr) == 0;
}

bool parse_options(int argc, char** argv, Options& options)
{
    if (argc != 8 && argc != 9)
        return false;
    char* end = nullptr;
    unsigned long slot = std::strtoul(argv[3], &end, 0);
    if (!end || *end || slot != kSlot)
        return false;
    options.budget = std::strtoul(argv[4], &end, 10);
    if (!end || *end || options.budget < 4 || options.budget > kMaxBudget)
        return false;
    options.allow_start = std::strtoul(argv[5], &end, 0);
    if (!end || *end)
        return false;
    options.allow_end = std::strtoul(argv[6], &end, 0);
    if (!end || *end)
        return false;
    if (options.allow_start >= options.allow_end || options.allow_end > kAllowPages)
        return false;
    if (options.allow_start % 0x2000 != 0 || options.allow_end % 0x2000 != 0)
        return false;
    options.mode = argv[7];
    if (options.mode != "run" && options.mode != "outside" &&
        options.mode != "spin" && options.mode != "halt" &&
        options.mode != "irq" && options.mode != "rti" &&
        options.mode != "vdc0" && options.mode != "vdc1" &&
        options.mode != "vdc2" && options.mode != "vdc_unmeasured")
        return false;
    // Fixed for the slot-$1E environment: the zero page and stack live in page 1.
    if (options.allow_start != 0x2000UL || options.allow_end != 0x4000UL)
        return false;
    options.max_bytes = 4UL * 1024 * 1024;
    if (argc == 9) {
        options.max_bytes = std::strtoul(argv[8], &end, 10);
        if (!end || *end || options.max_bytes < 256 || options.max_bytes > 64UL * 1024 * 1024)
            return false;
    }
    return true;
}

}  // namespace

int main(int argc, char** argv)
{
    // argv: bios cue slot budget allow_start allow_end mode
    Options options;
    if (!parse_options(argc, argv, options))
        return 2;
    if (!arm_deadline_from_environment())
        return 2;

    std::ifstream file(argv[1], std::ios::binary);
    if (!file)
        return 3;
    std::vector<u8> bios((std::istreambuf_iterator<char>(file)), {});

    Observer o;
    o.frame.assign(1024 * 512 * 4, 0);
    o.audio.assign(65536, 0);
    o.debug.step_debugger = true;
    o.debug.stop_on_breakpoint = true;
    o.debug.stop_on_irq = false;
    o.debug.stop_on_brk = false;
    o.debug.stop_on_run_to_breakpoint = false;

    o.core.Init(nullptr);
    if (!o.core.LoadBiosFromBuffer(bios.data(), bios.size(), true))
        return 4;
    if (!o.core.LoadMedia(argv[2]))
        return 5;
    if (!o.core.GetMedia()->IsCDROMHardwareEnabled())
        return 6;

    o.cpu = o.core.GetHuC6280();
    o.st = o.cpu->GetState();
    o.memory = o.core.GetMemory();

    // Deterministic synthetic caller environment, same shape as the guarded
    // reference observer: zero page/stack/guest code in page 1 (WRAM), ROM elsewhere.
    o.memory->SetMpr(1, 0xF8);
    o.memory->SetMpr(7, 0x00);
    for (int i = 2; i <= 6; ++i)
        o.memory->SetMpr(i, 0x00);
    o.memory->SetMpr(0, 0x00);

    // Synthetic guest programs. All are written directly into work RAM.
    std::vector<u8> code;
    if (options.mode == "run") {
        const u8 program[] = {
            0xA9, 0x11,             // LDA #$11
            0x8D, 0x50, 0x3E,       // STA $3E50 (allowed page-1 RAM)
            0x20, 0x0A, 0x3E,       // JSR $3E0A
            0x80, 0xFE,             // BRA *      (return address $3E08)
            0xA9, 0x22,             // LDA #$22
            0x8D, 0x51, 0x3E,       // STA $3E51 (allowed page-1 RAM)
            0x60};                  // RTS
        code.assign(program, program + sizeof(program));
    } else if (options.mode == "irq") {
        // The IRQ1 line is asserted below. CLI clears I, and the interrupt is
        // taken by the core after the following NOP, pushing PC/P and jumping
        // through the $FFF8 vector (installed into the synthetic ROM image).
        const u8 program[] = {
            0x58,                   // CLI
            0xEA,                   // NOP: IRQ taken after this instruction
            0x80, 0xFE};            // BRA * (post-return target)
        code.assign(program, program + sizeof(program));
    } else if (options.mode == "rti") {
        // Push a synthetic interrupt frame (high, low, P) so RTI pops three
        // bytes and restores S=$FF, then returns to the BRA * below.
        const u8 program[] = {
            0xA9, 0x3E, 0x48,       // LDA #$3E ; PHA
            0xA9, 0x50, 0x48,       // LDA #$50 ; PHA
            0xA9, 0x04, 0x48,       // LDA #$04 ; PHA
            0x40};                  // RTI -> $3E50, S=$FF, P=$04
        code.assign(program, program + sizeof(program));
    } else if (options.mode == "vdc0" || options.mode == "vdc1" ||
               options.mode == "vdc2" || options.mode == "vdc_unmeasured") {
        // ST0/ST1/ST2 would mutate the VDC if they ran: ST0 the address
        // register, ST1/ST2 the targeted data register's low/high byte. The
        // probe refuses the opcode before execution, so the sentinel set
        // below stays; the sentinel measurement (not the opcode) is what
        // confirms the state was unchanged. ``vdc_unmeasured`` targets an
        // unreadable register so the sentinel is explicitly absent.
        const u8 opcode = options.mode == "vdc0" ? 0x03
                          : options.mode == "vdc_unmeasured" ? 0x13
                          : options.mode == "vdc1" ? 0x13 : 0x23;
        const u8 operand = options.mode == "vdc0" ? 0x02 : 0x7F;
        const u8 program[] = {
            opcode, operand,        // ST0/ST1/ST2 #operand
            0x80, 0xFE};            // BRA *
        code.assign(program, program + sizeof(program));
    } else if (options.mode == "outside") {
        const u8 program[] = {
            0xA9, 0x33,             // LDA #$33
            0x8D, 0x00, 0x00,       // STA $0000 (outside the allowlist; prevented)
            0x80, 0xFE};            // BRA *
        code.assign(program, program + sizeof(program));
    } else {
        const u8 program[] = {
            0xA9, 0x55,             // LDA #$55
            0x80, 0xFE};            // BRA *
        code.assign(program, program + sizeof(program));
    }
    if (kStubIndex + code.size() > 0x2000)
        return 2;
    u8* wram = o.memory->GetWorkingRAM();
    for (size_t i = 0; i < code.size(); ++i)
        wram[kStubIndex + i] = code[i];
    if (options.mode == "vdc0") {
        o.core.GetHuC6270_1()->WriteRegister(0, 0x05);  // sentinel AR = $05
    } else if (options.mode == "vdc_unmeasured") {
        o.core.GetHuC6270_1()->WriteRegister(0, 0x1F);  // no readable R[$1F]
    } else if (options.mode == "vdc1" || options.mode == "vdc2") {
        // Target internal register $10 through the data port: its 16-bit mask
        // keeps both bytes significant (a masked-away byte could make a real
        // write look like an unchanged sentinel), and it has no write side
        // effect on the VDC. Sentinel value $1234.
        o.core.GetHuC6270_1()->WriteRegister(0, 0x10);
        o.core.GetHuC6270_1()->WriteRegister(2, 0x34);
        o.core.GetHuC6270_1()->WriteRegister(3, 0x12);
    }
    if (options.mode == "irq")
        wram[kStubIndex + 0x80] = 0x40;  // RTI handler at $3E80
    if (options.mode == "rti") {
        wram[kStubIndex + 0x50] = 0x80;  // BRA * at the RTI target $3E50
        wram[kStubIndex + 0x51] = 0xFE;
    }

    // Per-bank write protection: deny by default, allow only allowlist pages.
    bool* map_write = o.memory->GetMemoryMapWrite();
    for (int bank = 0; bank < 0x100; ++bank)
        map_write[bank] = false;
    for (int page = 0; page < 8; ++page) {
        unsigned long lo = page * 0x2000UL;
        if (lo >= options.allow_start && lo + 0x2000UL <= options.allow_end)
            map_write[o.memory->GetMpr((u8)page)] = true;
    }

    // Full CPU-address write range: every Memory::Write is signalled, and the
    // probe records either a changed byte or an explicit unattributed write.
    if (!o.cpu->AddBreakpoint(HuC6280::HuC6280_BREAKPOINT_TYPE_CPU_ADDRESS,
                              0, 0xFFFF, /*range=*/true,
                              /*read=*/false, /*write=*/true, /*execute=*/false))
        return 7;

    if (options.mode == "irq") {
        // Install the IRQ1 vector into the mapped synthetic ROM bank. This is
        // host-side test setup (a direct bank-buffer write, like the WRAM guest
        // code above); the guest never writes ROM and the memory-map write
        // protection is unchanged.
        u8* vector_bank = o.memory->GetMemoryMap()[o.memory->GetMpr(7)];
        if (!vector_bank)
            return 7;
        const unsigned handler = (unsigned)(kGuestBase + 0x80);
        // CPU $FFF8 is offset $1FF8 of the bank mapped at page 7.
        vector_bank[0x1FF8] = (u8)(handler & 0xFF);
        vector_bank[0x1FF9] = (u8)(handler >> 8);
    }

    // Pin the guest CPU context.
    o.st->PC->SetValue((u16)kGuestBase);
    o.st->S->SetValue(0xFF);
    o.st->A->SetValue(0);
    o.st->X->SetValue(0);
    o.st->Y->SetValue(0);
    o.st->P->SetValue(0x04);  // I=1 (mask IRQs), D=0, T=0, B=0
    if (options.mode == "irq")
        o.cpu->AssertIRQ1(true);  // held until the entry is observed

    u8 initial_mpr[8];
    for (int i = 0; i < 8; ++i)
        initial_mpr[i] = o.memory->GetMpr((u8)i);

    Out out;
    out.cap = options.max_bytes;

    char buf[512];
    std::snprintf(buf, sizeof(buf),
                  "CAP {\"schema\":\"%s\",\"instruction_step\":true,\"write_trace\":true,"
                  "\"return_proof\":true,\"write_attribution\":true,"
                  "\"max_instructions\":%lu,\"max_record_bytes\":%lu}",
                  kSchema, options.budget, options.max_bytes);
    if (!out.line(buf))
        return 7;

    std::snprintf(buf, sizeof(buf),
                  "START {\"pc\":%u,\"sp\":%u,\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"mpr\":%s}",
                  (unsigned)o.st->PC->GetValue(), (unsigned)o.st->S->GetValue(),
                  (unsigned)o.st->A->GetValue(), (unsigned)o.st->X->GetValue(),
                  (unsigned)o.st->Y->GetValue(), (unsigned)o.st->P->GetValue(),
                  mpr_json(o.memory).c_str());
    if (!out.line(buf))
        return 7;

    std::vector<u8> before;
    std::vector<u8> after;
    if (!snapshot(o.memory, before))
        return 7;

    const char* status = "ok";
    std::string reason;
    unsigned long executed = 0;
    unsigned long long total_cycles = 0;
    unsigned long total_writes = 0;
    bool mpr_changed = false;
    bool hardware_page_reachable = false;
    bool return_proven = false;
    long return_pc = -1;
    long return_target = -1;
    bool return_seen = false;
    bool return_is_rti = false;
    unsigned long return_index = 0;

    while (true) {
        // The budget is charged before the instruction: once the executed
        // count reaches it the next instruction is refused, never truncated.
        if (executed >= options.budget) {
            status = "budget_exhausted";
            reason = "instruction_budget";
            break;
        }
        u16 pc = o.st->PC->GetValue();
        u8 sp = o.st->S->GetValue();
        u8 p_in = o.st->P->GetValue();
        // The MPR mapping this instruction starts with, kept beside the
        // post-instruction snapshot so a write can be attributed to the bank
        // that was actually mapped when it happened.
        u8 mpr_in[8];
        for (int i = 0; i < 8; ++i)
            mpr_in[i] = o.memory->GetMpr((u8)i);
        u8 opcode = 0;
        if (!o.memory->TryPeek(pc, &opcode)) {
            status = "rejected";
            reason = "opcode_unreadable";
            break;
        }
        // Populate the disassembler record for the instruction about to run so
        // an otherwise unattributable write can name its operand address.
        o.cpu->DisassembleAhead(pc, 1, 0);
        GG_Disassembler_Record* record = o.memory->GetDisassemblerRecord(pc);
        long operand_addr = -1;
        if (record && record->has_operand_address)
            operand_addr = (long)record->operand_address;

        // ST0/ST1/ST2 reach the VDC through HuC6202::WriteFromCPU, bypassing
        // Memory::Write, the RAM write protection and the MPR/hardware-page
        // guard. The core has no veto hook, so the probe refuses the opcode
        // before it is executed and proves the device state did not change.
        const bool vdc_opcode = (opcode == 0x03 || opcode == 0x13 || opcode == 0x23);
        // The sentinel is read only when the targeted VDC register is
        // resolvable. ``measured`` distinguishes that from the -1 placeholder:
        // two unreadable reads are never equal evidence.
        bool vdc_sentinel_measured = false;
        long vdc_sentinel = -1;
        long vdc_sentinel_register = -1;
        if (vdc_opcode) {
            HuC6270::HuC6270_State* vdc = o.core.GetHuC6270_1()->GetState();
            if (opcode == 0x03) {
                vdc_sentinel_register = 0;  // address register
                vdc_sentinel = (long)*vdc->AR;
                vdc_sentinel_measured = true;
            } else if (*vdc->AR <= 0x13) {
                vdc_sentinel_register = (long)*vdc->AR;
                vdc_sentinel = (long)vdc->R[*vdc->AR];
                vdc_sentinel_measured = true;
            }
        }

        long rts_target = -1;
        long rti_target = -1;
        long p_popped = -1;
        if (opcode == 0x60) {
            u8 lo = 0, hi = 0;
            if (!o.memory->TryPeek((u16)(((sp + 1) & 0xFF) + 0x2100), &lo) ||
                !o.memory->TryPeek((u16)(((sp + 2) & 0xFF) + 0x2100), &hi)) {
                status = "rejected";
                reason = "rts_stack_unreadable";
                break;
            }
            rts_target = (long)((u16)((hi << 8) | lo) + 1);
        } else if (opcode == 0x40) {
            u8 popped = 0, lo = 0, hi = 0;
            if (!o.memory->TryPeek((u16)(((sp + 1) & 0xFF) + 0x2100), &popped) ||
                !o.memory->TryPeek((u16)(((sp + 2) & 0xFF) + 0x2100), &lo) ||
                !o.memory->TryPeek((u16)(((sp + 3) & 0xFF) + 0x2100), &hi)) {
                status = "rejected";
                reason = "rti_stack_unreadable";
                break;
            }
            p_popped = popped;
            rti_target = (long)((u16)((hi << 8) | lo));
        }

        unsigned long long cycles_before = o.core.GetMasterClockCycles();
        if (!vdc_opcode)
            o.step();
        unsigned long long cycles_after = o.core.GetMasterClockCycles();
        unsigned long long delta = cycles_after - cycles_before;
        total_cycles += delta;
        ++executed;

        // Re-read the sentinel after the refusal. No step ran for a VDC
        // opcode, so this is the state the refused access would have mutated.
        bool vdc_sentinel_after_measured = false;
        long vdc_sentinel_after = -1;
        if (vdc_opcode) {
            HuC6270::HuC6270_State* vdc = o.core.GetHuC6270_1()->GetState();
            if (opcode == 0x03) {
                vdc_sentinel_after = (long)*vdc->AR;
                vdc_sentinel_after_measured = true;
            } else if (*vdc->AR <= 0x13) {
                vdc_sentinel_after = (long)vdc->R[*vdc->AR];
                vdc_sentinel_after_measured = true;
            }
        }

        if (!snapshot(o.memory, after)) {
            status = "rejected";
            reason = "memory_snapshot_unavailable";
            break;
        }

        std::vector<Write> writes;
        for (int page = 0; page < 8; ++page) {
            size_t base = (size_t)page * 0x2000;
            for (size_t offset = 0; offset < 0x2000; ++offset) {
                u8 now = after[base + offset];
                if (now == before[base + offset])
                    continue;
                if (writes.size() >= kMaxWritesPerRecord) {
                    status = "output_cap";
                    reason = "write_cap";
                    break;
                }
                Write w = make_write((long)(page * 0x2000UL + offset), 1, now, "memory");
                writes.push_back(w);
            }
            if (std::strcmp(status, "ok") != 0)
                break;
        }
        if (std::strcmp(status, "ok") != 0)
            break;

        bool write_hit = !vdc_opcode && o.cpu->MemoryBreakpointHit();
        if (write_hit && writes.empty()) {
            Write w = make_write(operand_addr >= 0 ? operand_addr : -1,
                                 operand_addr >= 0 ? 1 : -1, -1,
                                 operand_addr >= 0 ? "attempted" : "unattributed");
            // An attempted store is still produced by the instruction; a write
            // with no address at all has no attributable origin.
            w.origin = operand_addr >= 0 ? "cpu" : "unknown";
            writes.push_back(w);
        }
        if (vdc_opcode) {
            // The VDC register the instruction targets: ST0 -> address
            // register, ST1/ST2 -> data register LSB/MSB. The record is the
            // refusal of that access, not a completed store (cycles are 0).
            long vdc_register = (opcode == 0x03) ? 0 : (opcode == 0x13) ? 2 : 3;
            Write w = make_write(vdc_register, 1, -1, "vdc");
            w.origin = "vdc";
            writes.push_back(w);
        }
        if (opcode == 0x73 || opcode == 0xC3 || opcode == 0xD3 ||
            opcode == 0xE3 || opcode == 0xF3) {
            // TII/TDD/TIN/TIA/TAI: not attributable to individual stores.
            // The kind stays "block" even when the operand address is
            // unknown, so the adapter refuses it as a block transfer rather
            // than as a generic unattributed write.
            Write w = make_write(operand_addr, operand_addr >= 0 ? 1 : -1, -1, "block");
            w.origin = "block";
            writes.push_back(w);
        }

        bool rts = (opcode == 0x60);
        bool rti = (opcode == 0x40);
        if (rts || rti) {
            return_seen = true;
            return_index = executed;
            return_is_rti = rti;
            return_target = rti ? rti_target : rts_target;
        }

        // Interrupt entry is the three-byte push (PC high/low, P) the core
        // performs after an instruction, with I ending set. The pushed frame
        // is read back from the stack page; the vector is identified by
        // matching the new PC against the vector table entries.
        u8 sp_out = o.st->S->GetValue();
        u8 p_out = o.st->P->GetValue();
        u16 pc_out = o.st->PC->GetValue();
        bool irq_taken = (((sp - sp_out) & 0xFF) == 3) && ((p_out & FLAG_INTERRUPT) != 0);
        long irq_vector = -1;
        long irq_pc = -1;
        long irq_p = -1;
        u8 irq_hi = 0, irq_lo = 0, irq_pushed_p = 0;
        if (irq_taken) {
            u8 hi = 0, lo = 0, pushed_p = 0;
            if (!o.memory->TryPeek((u16)(0x2100 | sp), &hi) ||
                !o.memory->TryPeek((u16)(0x2100 | ((sp - 1) & 0xFF)), &lo) ||
                !o.memory->TryPeek((u16)(0x2100 | ((sp - 2) & 0xFF)), &pushed_p)) {
                status = "rejected";
                reason = "irq_frame_unreadable";
                break;
            }
            irq_pc = (long)((u16)((hi << 8) | lo));
            irq_p = pushed_p;
            irq_hi = hi;
            irq_lo = lo;
            irq_pushed_p = pushed_p;
            const u16 vectors[] = {0xFFF6, 0xFFF8, 0xFFFA, 0xFFFE};
            int matches = 0;
            for (u16 vector : vectors) {
                u8 vlo = 0, vhi = 0;
                if (!o.memory->TryPeek(vector, &vlo) ||
                    !o.memory->TryPeek((u16)(vector + 1), &vhi))
                    continue;
                if (((u16)((vhi << 8) | vlo)) == pc_out) {
                    ++matches;
                    irq_vector = vector;
                }
            }
            if (matches != 1)
                irq_vector = -1;  // ambiguous or unknown: report no vector
            if (options.mode == "irq")
                o.cpu->AssertIRQ1(false);  // one entry only; no re-entry after RTI
        }

        // Attribute every write to the bank mapped when it happened and to
        // the agent that produced it. A page whose mapping changed during the
        // instruction stays unresolved (the adapter refuses it), and the three
        // interrupt-push bytes are labelled as the interrupt entry rather than
        // as ordinary stores of the preceding instruction.
        bool block_op = (opcode == 0x73 || opcode == 0xC3 || opcode == 0xD3 ||
                         opcode == 0xE3 || opcode == 0xF3);
        for (Write& w : writes) {
            if (w.addr >= 0 && (std::strcmp(w.kind, "memory") == 0 ||
                               std::strcmp(w.kind, "attempted") == 0)) {
                int page = (int)(w.addr >> 13);
                if (mpr_in[page] == o.memory->GetMpr((u8)page)) {
                    w.bank = mpr_in[page];
                    w.region = region_name(o.memory->GetBankType((u8)w.bank));
                }
            }
            if (std::strcmp(w.kind, "memory") != 0)
                continue;
            if (block_op) {
                w.origin = "block";
            } else if (irq_taken && w.addr == (long)(0x2100 | sp)) {
                w.origin = (w.value == (long)irq_hi) ? "interrupt" : "unknown";
            } else if (irq_taken && w.addr == (long)(0x2100 | ((sp - 1) & 0xFF))) {
                w.origin = (w.value == (long)irq_lo) ? "interrupt" : "unknown";
            } else if (irq_taken && w.addr == (long)(0x2100 | ((sp - 2) & 0xFF))) {
                w.origin = (w.value == (long)irq_pushed_p) ? "interrupt" : "unknown";
            } else {
                w.origin = "cpu";
            }
        }

        bool changed = false;
        for (int i = 0; i < 8; ++i)
            if (o.memory->GetMpr((u8)i) != initial_mpr[i])
                changed = true;

        std::string rec = "REC {\"seq\":";
        rec += std::to_string(executed);
        rec += ",\"pc\":" + std::to_string((unsigned)pc);
        rec += ",\"sp\":" + std::to_string((unsigned)o.st->S->GetValue());
        rec += ",\"sp_in\":" + std::to_string((unsigned)sp);
        rec += ",\"a\":" + std::to_string((unsigned)o.st->A->GetValue());
        rec += ",\"x\":" + std::to_string((unsigned)o.st->X->GetValue());
        rec += ",\"y\":" + std::to_string((unsigned)o.st->Y->GetValue());
        rec += ",\"p\":" + std::to_string((unsigned)o.st->P->GetValue());
        rec += ",\"mpr_in\":" + mpr_json_values(mpr_in);
        rec += ",\"mpr\":" + mpr_json(o.memory);
        rec += ",\"cycles\":" + std::to_string(delta);
        rec += ",\"opcode\":" + std::to_string((unsigned)opcode);
        rec += ",\"rts\":";
        rec += rts ? "true" : "false";
        rec += ",\"rts_target\":" + number_or_null(rts ? rts_target : -1);
        rec += ",\"rti\":";
        rec += rti ? "true" : "false";
        rec += ",\"rti_target\":" + number_or_null(rti ? rti_target : -1);
        rec += ",\"p_popped\":" + number_or_null(rti ? p_popped : -1);
        rec += ",\"irq\":";
        if (irq_taken) {
            rec += "{\"vector\":" + number_or_null(irq_vector);
            rec += ",\"pc\":" + std::to_string(irq_pc);
            rec += ",\"pc_to\":" + std::to_string((unsigned)pc_out);
            rec += ",\"sp_in\":" + std::to_string((unsigned)sp);
            rec += ",\"sp\":" + std::to_string((unsigned)sp_out);
            rec += ",\"p_in\":" + std::to_string((unsigned)p_in);
            rec += ",\"p\":" + std::to_string((unsigned)p_out);
            rec += ",\"p_pushed\":" + std::to_string(irq_p) + "}";
        } else {
            rec += "null";
        }
        rec += ",\"mpr_changed\":";
        rec += changed ? "true" : "false";
        if (vdc_opcode) {
            // The sentinel measurement is the state-unchanged CONFIRMATION;
            // the zero-cycle vdc write record below is the pre-block FACT.
            // An unreadable sentinel is null, never a -1 that could compare
            // equal to another -1.
            rec += ",\"vdc_sentinel\":";
            if (vdc_sentinel_measured && vdc_sentinel_after_measured) {
                rec += "{\"register\":" + std::to_string(vdc_sentinel_register);
                rec += ",\"before\":" + std::to_string(vdc_sentinel);
                rec += ",\"after\":" + std::to_string(vdc_sentinel_after) + "}";
            } else {
                rec += "null";
            }
        }
        rec += ",\"writes\":[";
        for (size_t i = 0; i < writes.size(); ++i) {
            if (i)
                rec += ",";
            rec += write_json(writes[i]);
            ++total_writes;
        }
        rec += "]}";
        if (!out.line(rec)) {
            status = "output_cap";
            reason = "record_cap";
            break;
        }

        before.swap(after);

        if (vdc_opcode) {
            // The pre-block FACT is that the opcode was never stepped (zero
            // cycles). The state-unchanged CONFIRMATION needs a real sentinel
            // comparison; when either read failed it is unmeasured, not proof.
            status = "rejected";
            if (!vdc_sentinel_measured || !vdc_sentinel_after_measured)
                reason = "vdc_write_blocked_unmeasured";
            else if (vdc_sentinel_after == vdc_sentinel)
                reason = "vdc_write_blocked";
            else
                reason = "vdc_side_effect_observed";
            break;
        }

        if (changed) {
            mpr_changed = true;
            status = "rejected";
            reason = "mpr_changed";
            break;
        }
        if (o.hw_reachable()) {
            hardware_page_reachable = true;
            status = "rejected";
            reason = "hardware_page_reachable";
            break;
        }
        // A write outside the allowlist, an unattributed write, or an unguarded
        // VDC write is a refusal. The record above is kept as evidence.
        bool violation = false;
        for (const Write& w : writes) {
            if (std::strcmp(w.kind, "memory") == 0) {
                if (w.addr < (long)options.allow_start || w.addr >= (long)options.allow_end)
                    violation = true;
            } else if (std::strcmp(w.kind, "attempted") == 0) {
                if (w.addr < (long)options.allow_start || w.addr >= (long)options.allow_end)
                    violation = true;
            } else if (std::strcmp(w.kind, "unattributed") == 0 ||
                       std::strcmp(w.kind, "vdc") == 0 ||
                       std::strcmp(w.kind, "block") == 0) {
                violation = true;
            }
        }
        if (violation) {
            status = "rejected";
            reason = "write_outside_allowlist";
            break;
        }
        if (return_seen && executed > return_index) {
            // One instruction executed after the return: its PC must be the
            // stack-derived target (the post-return instruction is a self-loop).
            if ((long)o.st->PC->GetValue() == return_target) {
                return_proven = true;
                return_pc = return_target;
            } else {
                status = "rejected";
                reason = return_is_rti ? "rti_target_mismatch" : "rts_target_mismatch";
            }
            break;
        }
        if (options.mode == "halt" && opcode == 0x80) {
            u8 offset = 0;
            if (o.memory->TryPeek((u16)(pc + 1), &offset) && offset == 0xFE)
                break;  // BRA *: the guest halted without a return
        }
    }

    if (executed >= options.budget && !return_proven && std::strcmp(status, "ok") == 0) {
        status = "budget_exhausted";
        reason = "instruction_budget";
    }
    if ((options.mode == "run" || options.mode == "irq" || options.mode == "rti") &&
        !return_proven && std::strcmp(status, "ok") == 0) {
        status = "rejected";
        reason = "return_not_proven";
    }

    std::snprintf(buf, sizeof(buf),
                  "END {\"status\":%s,\"reason\":%s,\"instructions\":%lu,"
                  "\"cycles\":%llu,\"return_proven\":%s,\"return_pc\":%s,"
                  "\"writes\":%lu,\"allow_start\":%lu,\"allow_end\":%lu,"
                  "\"mpr_changed\":%s,\"hardware_page_reachable\":%s}",
                  quote(status).c_str(), quote(reason).c_str(), executed,
                  total_cycles, return_proven ? "true" : "false",
                  number_or_null(return_pc).c_str(), total_writes,
                  options.allow_start, options.allow_end,
                  mpr_changed ? "true" : "false",
                  hardware_page_reachable ? "true" : "false");
    if (!out.line(buf))
        return 7;
    std::fflush(stderr);
    if (std::strcmp(status, "budget_exhausted") == 0)
        return 6;
    if (std::strcmp(status, "output_cap") == 0)
        return 7;
    return 0;
}
