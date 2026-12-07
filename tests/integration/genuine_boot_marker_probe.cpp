/*
 * Minimal read-only probe for genuine-BIOS boot observation (Issue #1068).
 * Boots a CUE with pinned Geargrafx, optionally presses RUN, then reports:
 *  - MPR[0..7]
 *  - one WRAM marker byte (logical $2000-$3FFF window => WRAM offset)
 *  - first bytes at WRAM offsets 0x800/$1000 (boot-sector placement check)
 *
 * Does NOT dump full RAM, does NOT print ROM identifiers, does NOT perform JSR.
 * Synthetic media / authorized local ROM only; caller keeps outputs private.
 *
 * Usage:
 *   genuine_boot_marker_probe <bios.pce> <disc.cue> <frames> <run_start> <run_hold> <marker_addr_hex> <marker_value_hex>
 */
#include "geargrafx_core.h"
#include "memory.h"
#include "input.h"
#include "huc6280.h"
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <fstream>
#include <iterator>
#include <vector>

int main(int argc, char** argv) {
    if (argc != 8) {
        std::fprintf(stderr, "usage: bios cue frames run_start run_hold marker_addr marker_value\n");
        return 2;
    }
    long frames = std::strtol(argv[3], nullptr, 10);
    long run_start = std::strtol(argv[4], nullptr, 10);
    long run_hold = std::strtol(argv[5], nullptr, 10);
    long marker_addr = std::strtol(argv[6], nullptr, 0);
    long marker_value = std::strtol(argv[7], nullptr, 0);
    if (frames < 1 || frames > 20000 || run_start < 0 || run_hold < 0) return 2;

    std::ifstream input(argv[1], std::ios::binary);
    if (!input) return 2;
    std::vector<uint8_t> rom((std::istreambuf_iterator<char>(input)), {});
    const char* cue = argv[2];

    GeargrafxCore core;
    core.Init(nullptr);
    if (!core.LoadBiosFromBuffer(rom.data(), (int)rom.size(), true)) return 3;
    if (!core.LoadMedia(cue)) return 3;

    std::vector<uint8_t> framebuf(1024 * 512 * 4);
    std::vector<int16_t> audio(65536);
    GeargrafxCore::GG_Debug_Run normal = {};
    int samples = 0;

    for (int f = 1; f <= frames; f++) {
        if (run_start && f == run_start) core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN);
        core.RunToVBlank(framebuf.data(), audio.data(), &samples, &normal, false);
        if (run_start && run_hold > 0 && f == (run_start + run_hold - 1))
            core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
    }

    const uint8_t* wram = core.GetMemory()->GetWorkingRAM();
    size_t wram_size = core.GetMemory()->GetWorkingRAMSize();
    int mpr[8];
    for (int i = 0; i < 8; i++) mpr[i] = core.GetMemory()->GetMpr(i);

    int marker_off = -1;
    int got = -1;
    if (marker_addr >= 0x2000 && marker_addr < 0x4000 && wram_size >= 8192) {
        marker_off = (int)(marker_addr - 0x2000);
        got = wram[marker_off];
    }
    int w_0800 = (wram_size > 0x800) ? wram[0x800] : -1;
    int w_0801 = (wram_size > 0x801) ? wram[0x801] : -1;
    int w_1000 = (wram_size > 0x1000) ? wram[0x1000] : -1;
    int w_1001 = (wram_size > 0x1001) ? wram[0x1001] : -1;
    int w_2fff = (wram_size > 0xFFF) ? wram[0xFFF] : -1;

    std::printf("{\"frames\":%ld,\"run_start\":%ld,\"run_hold\":%ld,", frames, run_start, run_hold);
    std::printf("\"mpr\":[%d,%d,%d,%d,%d,%d,%d,%d],", mpr[0],mpr[1],mpr[2],mpr[3],mpr[4],mpr[5],mpr[6],mpr[7]);
    std::printf("\"marker_addr\":%ld,\"marker_expected\":%ld,\"marker_got\":%d,\"marker_match\":%s,",
        marker_addr, marker_value, got, (got == marker_value) ? "true" : "false");
    std::printf("\"wram_0x800\":%d,\"wram_0x801\":%d,\"wram_0x1000\":%d,\"wram_0x1001\":%d,\"wram_0xFFF\":%d,",
        w_0800, w_0801, w_1000, w_1001, w_2fff);
    std::printf("\"wram_size\":%zu}\n", wram_size);
    return 0;
}
