#ifndef GENUINE_BOOT_MARKER_PROBE_VALIDATE_H
#define GENUINE_BOOT_MARKER_PROBE_VALIDATE_H

#include <cerrno>
#include <cstdlib>

struct MarkerProbeArgs {
    long frames;
    long run_start;
    long run_hold;
    long marker_addr;
    long marker_value;
};

static bool gbmp_parse_long_strict(const char* s, long min_v, long max_v, long* out) {
    if (s == 0 || *s == '\0') return false;
    errno = 0;
    char* end = 0;
    long v = std::strtol(s, &end, 0);
    if (errno != 0 || end == s || *end != '\0') return false;
    if (v < min_v || v > max_v) return false;
    *out = v;
    return true;
}

/* Returns 0 on success; fills *err with a static error string on failure. */
static int gbmp_validate_args(int argc, char* const argv[], MarkerProbeArgs* out, const char** err) {
    if (argc != 8) {
        *err = "usage: bios cue frames run_start run_hold marker_addr marker_value";
        return 2;
    }
    if (!gbmp_parse_long_strict(argv[3], 1, 20000, &out->frames)) {
        *err = "frames must be integer 1..20000";
        return 2;
    }
    if (!gbmp_parse_long_strict(argv[4], 0, out->frames, &out->run_start)) {
        *err = "run_start must be integer 0..frames";
        return 2;
    }
    if (!gbmp_parse_long_strict(argv[5], 0, out->frames, &out->run_hold)) {
        *err = "run_hold must be integer 0..frames";
        return 2;
    }
    if (out->run_start == 0 && out->run_hold != 0) {
        *err = "run_hold requires run_start > 0";
        return 2;
    }
    if (out->run_start > 0 && out->run_hold < 1) {
        *err = "run_hold must be >=1 when run_start > 0";
        return 2;
    }
    if (out->run_start > 0) {
        long run_release = out->run_start + out->run_hold - 1;
        if (run_release < out->run_start || run_release > out->frames) {
            *err = "run schedule exceeds frame budget";
            return 2;
        }
    }
    if (!gbmp_parse_long_strict(argv[6], 0x2000, 0x3FFF, &out->marker_addr)) {
        *err = "marker_addr must be integer in logical WRAM window 0x2000..0x3FFF";
        return 2;
    }
    if (!gbmp_parse_long_strict(argv[7], 0, 0xFF, &out->marker_value)) {
        *err = "marker_value must be integer 0..255";
        return 2;
    }
    return 0;
}
#endif
