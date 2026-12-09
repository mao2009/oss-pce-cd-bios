#include "genuine_boot_marker_probe_validate.h"

#include <cstdio>
#include <cstring>

static int failures = 0;

static void expect(bool cond, const char* name) {
    if (!cond) {
        std::fprintf(stderr, "FAIL: %s\n", name);
        failures++;
    }
}

static int validate(int argc, char* const argv[], MarkerProbeArgs* out) {
    const char* err = "";
    return gbmp_validate_args(argc, argv, out, &err);
}

static void test_accepts_valid_args() {
    char p0[] = "probe"; char p1[] = "bios"; char p2[] = "cue";
    char p3[] = "120"; char p4[] = "60"; char p5[] = "10";
    char p6[] = "0x2FFF"; char p7[] = "0x42";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    int rc = validate(8, argv, &out);
    expect(rc == 0, "valid args accepted");
    expect(out.frames == 120, "frames parsed");
    expect(out.run_start == 60, "run_start parsed");
    expect(out.run_hold == 10, "run_hold parsed");
    expect(out.marker_addr == 0x2FFF, "marker_addr parsed");
    expect(out.marker_value == 0x42, "marker_value parsed");
}

static void test_accepts_no_run() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="1"; char p4[]="0"; char p5[]="0"; char p6[]="0x2000"; char p7[]="0";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) == 0, "no-run accepted");
}

static void test_rejects_marker_value_minus_one() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="120"; char p4[]="60"; char p5[]="10"; char p6[]="0x2FFF"; char p7[]="-1";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) != 0, "marker_value -1 rejected");
}

static void test_rejects_marker_value_256() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="120"; char p4[]="60"; char p5[]="10"; char p6[]="0x2FFF"; char p7[]="256";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) != 0, "marker_value 256 rejected");
}

static void test_rejects_invalid_marker_addr() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="120"; char p4[]="60"; char p5[]="10"; char p6[]="0x1FFF"; char p7[]="1";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) != 0, "marker_addr below WRAM window rejected");
    char p6b[]="0x4000";
    char* argv2[] = {p0,p1,p2,p3,p4,p5,p6b,p7};
    expect(validate(8, argv2, &out) != 0, "marker_addr above WRAM window rejected");
}

static void test_rejects_trailing_garbage() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="120"; char p4[]="60"; char p5[]="10"; char p6[]="0x2FFF"; char p7[]="42abc";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) != 0, "trailing garbage rejected");
}

static void test_rejects_huge_number() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p3[]="99999999999999999999999999"; char p4[]="0"; char p5[]="0"; char p6[]="0x2FFF"; char p7[]="0";
    char* argv[] = {p0,p1,p2,p3,p4,p5,p6,p7};
    MarkerProbeArgs out = {};
    expect(validate(8, argv, &out) != 0, "overflowing number rejected");
}

static void test_rejects_run_schedule_errors() {
    char p0[]="p"; char p1[]="b"; char p2[]="c"; char p6[]="0x2FFF"; char p7[]="0";
    MarkerProbeArgs out = {};
    { char p3[]="10"; char p4[]="11"; char p5[]="1"; char* a[]={p0,p1,p2,p3,p4,p5,p6,p7}; expect(validate(8,a,&out)!=0, "run_start > frames rejected"); }
    { char p3[]="10"; char p4[]="5"; char p5[]="20"; char* a[]={p0,p1,p2,p3,p4,p5,p6,p7}; expect(validate(8,a,&out)!=0, "run_hold > frames rejected"); }
    { char p3[]="10"; char p4[]="0"; char p5[]="1"; char* a[]={p0,p1,p2,p3,p4,p5,p6,p7}; expect(validate(8,a,&out)!=0, "run_hold without run_start rejected"); }
    { char p3[]="10"; char p4[]="5"; char p5[]="0"; char* a[]={p0,p1,p2,p3,p4,p5,p6,p7}; expect(validate(8,a,&out)!=0, "run_start with hold 0 rejected"); }
    { char p3[]="10"; char p4[]="10"; char p5[]="2"; char* a[]={p0,p1,p2,p3,p4,p5,p6,p7}; expect(validate(8,a,&out)!=0, "run schedule exceeds frame budget rejected"); }
}

static void test_rejects_bad_argc() {
    char p0[]="p"; char p1[]="b"; char p2[]="c";
    char* argv[] = {p0,p1,p2};
    MarkerProbeArgs out = {};
    expect(validate(3, argv, &out) != 0, "wrong argc rejected");
}

int main() {
    test_accepts_valid_args();
    test_accepts_no_run();
    test_rejects_marker_value_minus_one();
    test_rejects_marker_value_256();
    test_rejects_invalid_marker_addr();
    test_rejects_trailing_garbage();
    test_rejects_huge_number();
    test_rejects_run_schedule_errors();
    test_rejects_bad_argc();
    if (failures != 0) {
        std::fprintf(stderr, "%d failure(s)\n", failures);
        return 1;
    }
    std::printf("ok\n");
    return 0;
}
