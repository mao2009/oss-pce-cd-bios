/*
 * Minimal read-only probe for genuine-BIOS boot observation (Issue #1068).
 * Boots a CUE with pinned Geargrafx, optionally presses RUN, then reports:
 *  - MPR[0..7]
 *  - whether a WRAM marker address is observable (WRAM-mapped MPR1 window)
 *  - whether the marker value matches (value-match only; NOT execution confirmation)
 *  - boot-sector placement observability (booleans, not raw bytes)
 *
 * Does NOT dump full RAM, does NOT print ROM identifiers, does NOT perform JSR.
 * Output is local diagnostic data; public evidence must use allowlisted/sanitized fields only.
 * Synthetic media / authorized local ROM only; caller keeps outputs private.
 *
 * Usage:
 *   genuine_boot_marker_probe <bios.pce> <disc.cue> <frames> <run_start> <run_hold> <marker_addr> <marker_value>
 *
 * marker_addr/marker_value accept decimal or 0x... hex. marker_value must be 0..255.
 * marker_addr must be in logical $2000-$3FFF (WRAM window). Observation is reported as
 * not observable when MPR1 is not $F8 or WRAM is unavailable.
 */
#include "geargrafx_core.h"
#include "memory.h"
#include "input.h"
#include "huc6280.h"

#include "genuine_boot_marker_probe_validate.h"

#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>

static void print_json_error(const char* reason) {
    std::printf("{\"ok\":false,\"error\":\"%s\"}\n", reason);
}

int main(int argc, char** argv) {
    MarkerProbeArgs args = {};
    const char* err = "invalid arguments";
    int rc = gbmp_validate_args(argc, argv, &args, &err);
    if (rc != 0) {
        print_json_error(err);
        return rc;
    }

    std::ifstream input(argv[1], std::ios::binary);
    if (!input) {
        print_json_error("cannot open bios file");
        return 2;
    }
    std::vector<uint8_t> rom((std::istreambuf_iterator<char>(input)), std::istreambuf_iterator<char>());
    if (rom.empty()) {
        print_json_error("bios file is empty");
        return 2;
    }
    const char* cue = argv[2];
    if (cue == NULL || *cue == '\0') {
        print_json_error("cue path is empty");
        return 2;
    }

    GeargrafxCore core;
    core.Init(NULL);
    if (!core.LoadBiosFromBuffer(rom.data(), (int)rom.size(), true)) {
        print_json_error("LoadBiosFromBuffer failed");
        return 3;
    }
    if (!core.LoadMedia(cue)) {
        print_json_error("LoadMedia failed");
        return 3;
    }

    std::vector<uint8_t> framebuf(1024 * 512 * 4);
    std::vector<int16_t> audio(65536);
    GeargrafxCore::GG_Debug_Run normal = {};
    int samples = 0;

    for (int f = 1; f <= (int)args.frames; f++) {
        if (args.run_start > 0 && f == (int)args.run_start)
            core.KeyPressed(GG_CONTROLLER_1, GG_KEY_RUN);
        core.RunToVBlank(framebuf.data(), audio.data(), &samples, &normal, false);
        if (args.run_start > 0 && args.run_hold > 0 && f == (int)(args.run_start + args.run_hold - 1))
            core.KeyReleased(GG_CONTROLLER_1, GG_KEY_RUN);
    }

    Memory* mem = core.GetMemory();
    if (mem == NULL) {
        print_json_error("memory unavailable");
        return 3;
    }
    const uint8_t* wram = mem->GetWorkingRAM();
    size_t wram_size = mem->GetWorkingRAMSize();
    int mpr[8];
    for (int i = 0; i < 8; i++) mpr[i] = mem->GetMpr(i);

    bool wram_available = (wram != NULL && wram_size >= 0x2000);
    bool mpr1_is_wram = (mpr[1] == 0xF8);
    // Logical $2000-$3FFF maps to WRAM physical offset (addr - $2000) when MPR1=$F8.
    int marker_off = (int)(args.marker_addr - 0x2000);
    bool marker_observable = (wram_available && mpr1_is_wram && marker_off >= 0 && (size_t)marker_off < wram_size);

    bool marker_value_match = false;
    int marker_got = -1;
    if (marker_observable) {
        marker_got = wram[marker_off];
        marker_value_match = (marker_got == (int)args.marker_value);
    }

    bool boot_sector0_observable = (wram_available && (size_t)0x800 < wram_size);
    bool boot_sector1_observable = (wram_available && (size_t)0x1000 < wram_size);

    std::printf("{");
    std::printf("\"ok\":true,");
    std::printf("\"frames\":%ld,\"run_start\":%ld,\"run_hold\":%ld,", args.frames, args.run_start, args.run_hold);
    std::printf("\"mpr\":[%d,%d,%d,%d,%d,%d,%d,%d],", mpr[0], mpr[1], mpr[2], mpr[3], mpr[4], mpr[5], mpr[6], mpr[7]);
    std::printf("\"marker_addr\":%ld,\"marker_expected\":%ld,", args.marker_addr, args.marker_value);
    std::printf("\"marker_observable\":%s,", marker_observable ? "true" : "false");
    std::printf("\"marker_value_match\":%s,", marker_value_match ? "true" : "false");
    /* marker_got intentionally not printed: arbitrary WRAM byte is local-only diagnostic data. */
    std::printf("\"payload_execution_confirmed\":false,");
    std::printf("\"execution_evidence\":\"none_value_match_only\",");
    std::printf("\"boot_sector0_observable\":%s,", boot_sector0_observable ? "true" : "false");
    std::printf("\"boot_sector1_observable\":%s,", boot_sector1_observable ? "true" : "false");
    std::printf("\"wram_size\":%lu", (unsigned long)wram_size);
    std::printf("}\n");
    return 0;
}
