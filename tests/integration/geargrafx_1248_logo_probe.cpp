// #1248 normal-boot logo probe on the pinned Geargrafx core (test-only).
// Reuses the geargrafx_api_probe.cpp loader/stepping pattern: no-media HuCARD
// load, one RunToVBlank debugger step per instruction until the boot idle
// loop is reached, then free-run frames. Records PC/A/X/Y/P/SP/MPR at the
// logo checkpoints, dumps VRAM word ranges and the VCE color table via the
// core's public internal-state accessors (GetVRAM/GetColorTable), and hashes
// the framebuffer. Internal-state reads are labelled as such by the driver.
#include "geargrafx_core.h"
#include "huc6280.h"
#include "huc6270.h"
#include "huc6260.h"
#include "memory.h"
#include "media.h"
#include <fstream>
#include <iterator>
#include <vector>
#include <string>
#include <cstdio>
#include <cstdlib>
#include <cstdint>

static unsigned hexarg(const char* s) { return (unsigned)std::strtoul(s, nullptr, 16); }

int main(int argc, char** argv) {
    if (argc < 6) return 2;
    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    std::vector<u8> rom((std::istreambuf_iterator<char>(input)), {});
    const unsigned wrapper = hexarg(argv[2]);
    const unsigned idle = hexarg(argv[3]);
    const long max_steps = std::atol(argv[4]);
    const int frames = std::atoi(argv[5]);
    GeargrafxCore core;
    core.Init(nullptr);
    core.GetMedia()->SetCDROMType(GG_CDROM_STANDARD);
    if (!core.LoadHuCardFromBuffer(rom.data(), (int)rom.size(), "1248-logo-probe.pce")) return 3;
    if (!core.GetMedia()->IsCDROMHardwareEnabled() || core.GetMedia()->IsCDROM()) return 7;
    auto cpu = core.GetHuC6280()->GetState();
    auto memory = core.GetMemory();
    auto vdcstate = core.GetHuC6270_1()->GetState();
    std::vector<u8> frame(1024 * 512 * 4, 0);
    std::vector<s16> audio(65536);
    GeargrafxCore::GG_Debug_Run debug = {};
    debug.step_debugger = true;
    auto one = [&]() { int s = 0; core.RunToVBlank(frame.data(), audio.data(), &s, &debug, false); };
    auto row = [&](const char* name, long step) {
        std::printf("CKPT {\"name\":\"%s\",\"step\":%ld,\"pc\":%u,\"a\":%u,\"x\":%u,\"y\":%u,\"p\":%u,\"sp\":%u,\"mpr\":[",
                    name, step, cpu->PC->GetValue(), cpu->A->GetValue(), cpu->X->GetValue(),
                    cpu->Y->GetValue(), cpu->P->GetValue(), cpu->S->GetValue());
        for (int i = 0; i < 8; i++) std::printf("%s%u", i ? "," : "", memory->GetMpr(i));
        std::printf("],\"vdc_cr\":%u,\"vdc_r5_ar\":%u}\n", (unsigned)vdcstate->R[5], (unsigned)(u8)*vdcstate->AR);
    };
    unsigned first_pc = cpu->PC->GetValue();
    if (memory->Read(first_pc) != 0x78) return 5;
    row("reset", 0);
    bool seen_wrapper = false, seen_main = false, seen_mainret = false, reached_idle = false;
    long step = 0;
    for (; step < max_steps; step++) {
        unsigned pc = cpu->PC->GetValue();
        if (wrapper && pc == wrapper && !seen_wrapper) { row("at_wrapper", step); seen_wrapper = true; }
        if (wrapper && pc == 0xC000 && !seen_main) { row("at_main_C000", step); seen_main = true; }
        if (wrapper && pc == wrapper + 13 && !seen_mainret) { row("after_main_return", step); seen_mainret = true; }
        if (idle && pc == idle) { row("idle_loop", step); reached_idle = true; step++; break; }
        one();
    }
    // Free-run frames for a stable rendered image, then capture.
    debug.step_debugger = false;
    auto capture_frame = [&](const char* name) {
        uint64_t h = 1469598103934665603ULL;
        unsigned nonzero = 0;
        for (size_t i = 0; i < frame.size(); i++) {
            if (frame[i]) nonzero++;
            h ^= frame[i]; h *= 1099511628211ULL;
        }
        std::printf("FRAME {\"name\":\"%s\",\"fnv1a64\":\"%016llx\",\"nonzero_bytes\":%u,\"buffer_bytes\":%zu,\"width\":%d,\"height\":%d}\n",
                    name, (unsigned long long)h, nonzero, frame.size(),
                    core.GetHuC6260()->GetCurrentWidth(), core.GetHuC6260()->GetCurrentHeight());
    };
    // render=true: the other probes pass false (SetBuffer(NULL)); a frame
    // capture must ask the core to render into the supplied buffer.
    for (int i = 0; i < frames; i++) { std::fill(frame.begin(), frame.end(), 0); int s = 0; core.RunToVBlank(frame.data(), audio.data(), &s, &debug, true); }
    capture_frame("after_frames");
    if (argc > 6) { std::ofstream pf(argv[6], std::ios::binary); pf.write((const char*)frame.data(), frame.size()); }
    for (int i = 0; i < 3; i++) { std::fill(frame.begin(), frame.end(), 0); int s = 0; core.RunToVBlank(frame.data(), audio.data(), &s, &debug, true); }
    capture_frame("after_more_frames");
    // VRAM: BAT words 0..1023 and tile words $1000..$157F (1408 words).
    u16* vram = core.GetHuC6270_1()->GetVRAM();
    std::printf("VRAM {\"bat_words_hex\":\"");
    for (int i = 0; i < 1024; i++) std::printf("%04x", vram[i]);
    std::printf("\",\"tile_words_hex\":\"");
    for (int i = 0; i < 1408; i++) std::printf("%04x", vram[0x1000 + i]);
    std::printf("\"}\n");
    u16* pal = core.GetHuC6260()->GetColorTable();
    std::printf("PALETTE {\"words\":[");
    for (int i = 0; i < 16; i++) std::printf("%s%u", i ? "," : "", pal[i]);
    std::printf("]}\n");
    std::printf("DONE {\"reached_idle\":%s,\"steps\":%ld,\"seen_wrapper\":%s,\"seen_main\":%s,\"seen_mainret\":%s}\n",
                reached_idle ? "true" : "false", step, seen_wrapper ? "true" : "false",
                seen_main ? "true" : "false", seen_mainret ? "true" : "false");
    (void)one;
    return 0;
}
