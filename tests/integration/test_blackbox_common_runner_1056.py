"""Issue #1056 Wave2+8: common synthetic blackbox runner PoC.

This runner observes project-owned DEV entry points on the pinned Geargrafx core.
It is NOT a System Card ABI test, CD-boot proof, or compatibility claim. No media
outside the temporary synthetic disc is opened. Each selected case is one isolated
probe process (cold+warm); stdout is one JSON object per case. --case selects one
case for rerun. Real-core execution is opt-in and capped at three processes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "tools"), str(HERE)]

from api_halt_classify import API_UNIMPLEMENTED_HALT, classify as classify_halt  # noqa: E402
from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from environment import DEPENDENCIES, core_path, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_api_entry import classify_apicall, entry_of, jsr_confirmed  # noqa: E402
from geargrafx_harness import EXIT, MAX_EVENTS, run_job  # noqa: E402
import geargrafx_ipl_loader as L  # noqa: E402

MARKER = 0xAB
GUARD = bytes((i * 3 + 0x5A) & 0xFF for i in range(16))
P_MASK = 0xCF  # B/T are not caller inputs
TAGS = {"CAP", "HIT", "PHASE", "RUN", "APICALL", "BLOCK", "INJECT"}
MAX_REAL_RUNS = 3


def rnd_next(state):
    """Eight Galois-LFSR steps from the src/overrides/slot_3E.s contract."""
    low, high = state
    if state == 0:
        low = 1
    for _ in range(8):
        carry = low & 1
        low = (low >> 1) | ((high & 1) << 7)
        high >>= 1
        if carry:
            high ^= 0xB4
    return low, high


RND_STATE = (0x34, 0x12)
RND_LOW, RND_HIGH = rnd_next(RND_STATE)
CASES = {
    "math_3f": {
        "slot": 0x3F, "kind": "return", "a": 13, "x": 17, "y": 0x5A, "p": 0xCB,
        "work": {0x2500: 0x11, 0x2501: 0x22}, "stack_depth": 5,
        "expect": {"a": 13 * 17 & 0xFF, "x": 13 * 17 >> 8, "y": 0x5A,
                   "p": 0xCB, "p_mask": 0xCF},
    },
    "ram_3e": {
        "slot": 0x3E, "kind": "return", "a": 0x99, "x": 0x66, "y": 0, "p": 0xCB,
        "work": {0x2500: RND_STATE[0], 0x2501: RND_STATE[1]}, "stack_depth": 2,
        "expect": {"a": RND_LOW, "x": 0x66, "y": 0, "p_mask": 0x0C,
                   "p": 0xCB, "ram": {0x2500: RND_LOW, 0x2501: RND_HIGH}},
    },
    "device_2e": {
        "slot": 0x2E, "kind": "return", "a": 0x11, "x": 0x22, "y": 0x33, "p": 0xCB,
        "work": {0x2502: 0x25, 0x2503: 0xA5}, "stack_depth": 4,
        "expect": {"a": 0x11, "x": 0x22, "y": 0x33, "p_mask": 0xCC,
                   "p": 0xCB & 0xCC, "ram": {0x2502: 0xA5, 0x2503: 0xA5}},
    },
    "unimplemented_02": {"slot": 0x02, "kind": "unimplemented"},
    # The approved common-runner seam does not build/load an experimental multibank image.
    "bankswitch_3f": {"slot": 0x3F, "kind": "blocked", "blocked":
                      "BLOCKED_EXPERIMENTAL_IMAGE: bank1 dispatcher build is outside this PoC seam"},
}


def case_names(case=None):
    if case is None:
        return list(CASES)
    if case not in CASES:
        raise ValueError(f"unknown case {case!r}; choose from {', '.join(CASES)}")
    return [case]


def payload_source(case):
    """Assembly for one call; all expectations remain in Python, never read from BIOS output."""
    if case["kind"] == "blocked":
        raise ValueError("blocked cases must not build or execute a payload")
    setup = ["    lda #$F8", "    tam #$01", "    ldx #$FF", "    txs",
             "    lda #$00", "    sta $2000"]  # fixed zero-page reset, not an expectation
    for address, value in case.get("work", {}).items():
        setup += [f"    lda #${value:02X}", f"    sta ${address:04X}"]
    setup += ["    ldx #15", "@guard:", f"    lda guard_seed,x",
              "    sta $2200,x", "    dex", "    bpl @guard",
              "    tia $2100,$27C0,$00"]  # pre-call stack snapshot
    if case["kind"] == "unimplemented":
        setup += ["    lda #$00", "    sta $2F80"]  # no marker may be published by a nonreturning call
    setup += ["    lda #$FF", "    pha", f"    lda #${case.get('a', 0):02X}",
              f"    ldx #${case.get('x', 0):02X}", f"    ldy #${case.get('y', 0):02X}",
              f"    lda #${case.get('p', 0xCB):02X}", "    plp"]
    call = f"    jsr ${entry_of(case['slot']):04X}"
    return f""".setcpu "huc6280"
.segment "CODE"
.export payload_entry, payload_halt, bb_call, bb_after
guard_seed:
{chr(10).join('    .byte $%02X' % b for b in GUARD)}
payload_entry:
    sei
    cld
{chr(10).join(setup)}
bb_call:
{call}
bb_after:
    tia $2100,$2800,$00
    php
    pla
    sta $2981
    tsx
    stx $2980
    sta $2982
    stx $2983
    sty $2984
    ldx #15
@copy_guard:
    lda $2200,x
    sta $2900,x
    dex
    bpl @copy_guard
    ldx #15
@copy_work:
    lda $2500,x
    sta $2940,x
    dex
    bpl @copy_work
    lda #${MARKER:02X}
    sta $2F80
payload_halt:
    bra payload_halt
"""


def parse_labels(text):
    return {name: int(address, 16) for address, name in
            re.findall(r"^al ([0-9A-Fa-f]{6}) \.(\w+)$", text, re.M)}


def build_payload(folder, name, case):
    """Build the synthetic RAM payload with the pinned cc65 tools."""
    src, obj = folder / f"{name}.s", folder / f"{name}.o"
    binary, labels, cfg = folder / f"{name}.bin", folder / f"{name}.lbl", folder / f"{name}.cfg"
    src.write_text(payload_source(case), encoding="ascii")
    cfg.write_text("MEMORY {\n RAM: start = $3000, size = $0F00, file = %O;\n}\n"
                   "SEGMENTS {\n CODE: load = RAM, type = ro, start = $3000;\n}\n", encoding="ascii")
    subprocess.run([executable("ca65"), str(src), "-o", str(obj), "-g"],
                   check=True, capture_output=True, text=True, timeout=60)
    subprocess.run([executable("ld65"), "-C", str(cfg), "-o", str(binary), "-Ln", str(labels), str(obj)],
                   check=True, capture_output=True, text=True, timeout=60)
    code = binary.read_bytes()
    symbols = parse_labels(labels.read_text())
    if not 1 <= len(code) <= 2048 or symbols.get("payload_entry") != 0x3000:
        raise ValueError("synthetic payload must start at $3000 and fit one sector")
    if not {"payload_halt", "bb_call", "bb_after"} <= set(symbols):
        raise ValueError("synthetic payload checkpoints missing")
    return code, symbols


def parse_json_lines(stdout):
    records = []
    for line in stdout.splitlines():
        tag, _, body = line.partition(" ")
        if tag not in TAGS:
            continue
        row = json.loads(body)
        if not isinstance(row, dict) or "tag" in row:
            raise ValueError("invalid blackbox probe record")
        records.append({"tag": tag, **row})
    if len(records) > MAX_EVENTS:
        raise ValueError("blackbox probe record cap exceeded")
    return records


def by_tag(records, tag, cycle=None):
    return [r for r in records if r["tag"] == tag and (cycle is None or r.get("cycle") == cycle)]


def _byte(value):
    return type(value) is int and 0 <= value <= 0xFF


def judge(records, case, stub):
    """Return (verdict, detail, failures, observations). Expectations are math/project contracts."""
    failures, observed = [], {}
    caps, runs = by_tag(records, "CAP"), by_tag(records, "RUN")
    if len(caps) != 1 or caps[0].get("instruction_step") is not True or \
            caps[0].get("cdrom_media") is not True or caps[0].get("disc_given") is not True:
        return "BLOCKED", "pinned-core/synthetic-disc capability not established", failures, observed
    if [r.get("cycle") for r in runs] != ["cold", "warm"]:
        return "FAIL", "missing cold+warm RUN records", failures, observed
    for run in runs:
        cycle = run["cycle"]
        calls = by_tag(records, "APICALL", cycle)
        if len(calls) != 1:
            failures.append(f"{cycle}: expected exactly one payload->BIOS transfer")
            continue
        call = calls[0]
        method = classify_apicall(call, stub)
        if method != "JSR" or call.get("entry_pc") != entry_of(case["slot"]):
            failures.append(f"{cycle}: entry method/PC mismatch ({method})")
        if run.get("reason") == "budget" and not run.get("halt_confirmed"):
            failures.append(f"{cycle}: TIMEOUT (step budget exhausted)")
            continue
        if case["kind"] == "unimplemented":
            state = classify_halt(run, stub_address=stub, expected_slot=case["slot"])["state"]
            if state != API_UNIMPLEMENTED_HALT or not run.get("halt_confirmed") or \
                    run.get("x") != case["slot"]:
                failures.append(f"{cycle}: fail-closed stub not confirmed ({state})")
            ram = bytes.fromhex(run["buffer_hex"])
            if ram[0x2F80 - 0x2800] == MARKER:
                failures.append(f"{cycle}: unimplemented call published a return marker")
            observed[cycle] = {"state": state, "x": run.get("x"), "pc": run.get("pc"),
                               "marker_written": ram[0x2F80 - 0x2800] == MARKER}
            continue
        if run.get("reason") != "cd_halt_ok" or not run.get("halt_confirmed"):
            failures.append(f"{cycle}: call did not reach a confirmed payload halt")
            continue
        if not jsr_confirmed(call):
            failures.append(f"{cycle}: JSR return/MPR1 contract not confirmed")
        hits = by_tag(records, "HIT", cycle)
        before = [r for r in hits if r.get("name") == "bb_call"]
        after = [r for r in hits if r.get("name") == "bb_after"]
        if len(before) != 1 or len(after) != 1:
            failures.append(f"{cycle}: missing pre/post CPU capture")
            continue
        before, after = before[0], after[0]
        ram = bytes.fromhex(run["buffer_hex"])
        if len(ram) != 6144:
            failures.append(f"{cycle}: short RAM capture")
            continue
        for reg in "axy":
            if not _byte(before.get(reg)) or before[reg] != case[reg]:
                failures.append(f"{cycle}: {reg} input not delivered")
        if not _byte(before.get("p")) or (before["p"] ^ case["p"]) & P_MASK:
            failures.append(f"{cycle}: P input not delivered")
        if before.get("sp") != 0xFF or before.get("mpr") != [0xFF, 0xF8, 0, 0, 0, 0, 0, 0]:
            failures.append(f"{cycle}: input MPR/SP setup mismatch")
        if after.get("sp") != before.get("sp") or after.get("mpr") != before.get("mpr"):
            failures.append(f"{cycle}: SP/MPR not balanced")
        captured = ram[0x2980 - 0x2800:0x2985 - 0x2800]
        if captured != bytes((after.get("sp", 0), after.get("p", 0), after.get("a", 0),
                              after.get("x", 0), after.get("y", 0))):
            failures.append(f"{cycle}: guest register capture disagrees with probe")
        if bytes.fromhex(before.get("buffer_head_hex", "")) != bytes(32):
            failures.append(f"{cycle}: pre-call stack capture is not 32 bytes")
        for reg, value in case["expect"].items():
            if reg in ("ram", "p_mask"):
                continue
            if reg == "p":
                if (after.get("p", 0) ^ value) & case["expect"]["p_mask"]:
                    failures.append(f"{cycle}: P mask mismatch")
            elif after.get(reg) != value:
                failures.append(f"{cycle}: {reg}={after.get(reg)!r}, expected {value}")
        expected_work = bytearray(case.get("work", {}).get(i, 0) for i in range(16))
        for address, value in case["expect"].get("ram", {}).items():
            expected_work[address - 0x2500] = value
        if ram[0x2940 - 0x2800:0x2950 - 0x2800] != expected_work:
            failures.append(f"{cycle}: work RAM mismatch")
        if ram[0x2900 - 0x2800:0x2910 - 0x2800] != GUARD:
            failures.append(f"{cycle}: guard region modified")
        pre_stack, post_stack = ram[0x27C0 - 0x2800:0x28C0 - 0x2800], ram[0x2800 - 0x2800:0x2900 - 0x2800]
        active = range(0xFF - case["stack_depth"], 0x100)
        for offset, (old, new) in enumerate(zip(pre_stack, post_stack)):
            if offset not in active and old != new:
                failures.append(f"{cycle}: stack guard changed at ${0x2100 + offset:04X}")
        observed[cycle] = {"before": {k: before.get(k) for k in ("pc", "a", "x", "y", "p", "sp", "mpr")},
                           "after": {k: after.get(k) for k in ("pc", "a", "x", "y", "p", "sp", "mpr")},
                           "entry_method": method, "ram_sha256": hashlib.sha256(ram).hexdigest()}
    return ("FAIL" if failures else "PASS"), "; ".join(failures), failures, observed


def run_records(probe, bios, cue, labels, folder, budget, timeout):
    job = folder / "job"
    job.mkdir()
    result = run_job([str(probe), str(bios), str(cue), str(labels), str(budget), "synthetic"],
                     job, timeout)
    if result["status"] or result["exit_code"] != 0:
        return result["status"] or "FAIL", result["reason"] or f"probe exit {result['exit_code']}", [], \
            {"exit_code": result["exit_code"], "stderr_tail": result["stderr"][-300:]}
    try:
        return None, None, parse_json_lines(result["stdout"]), {"exit_code": 0}
    except (ValueError, TypeError) as error:
        return "FAIL", f"invalid JSON lines: {error}", [], {"exit_code": 0}


def run_cases(selected=None, mode="debug", real_core=False, max_real_runs=MAX_REAL_RUNS,
              timeout=120, execute=run_records):
    """Execute selected cases; batch order must not change a case's own verdict or observations."""
    names = case_names(selected)
    if type(max_real_runs) is not int or not 0 <= max_real_runs <= MAX_REAL_RUNS:
        raise ValueError("max_real_runs must be 0..3")
    results = []
    if not real_core:
        for name in names:
            results.append({"case": name, "status": "BLOCKED", "code": "BLOCKED_ENVIRONMENT",
                            "detail": "real-core execution not requested"})
        return results
    try:
        core_path()  # pinned .so presence is required even though the debugger probe links source objects
        if not (ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce").is_file():
            raise ValueError("DEV ROM missing; run make dev-rom")
    except ValueError as error:
        return [{"case": name, "status": "BLOCKED", "code": "BLOCKED_ENVIRONMENT", "detail": str(error)}
                for name in names]
    with tempfile.TemporaryDirectory(prefix="pce-blackbox-1056-") as temporary:
        folder = Path(temporary)
        original = ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
        bios, _ = build_ipl_loader_bios(original, folder / "bios", L.SEL, mode, "main")
        probe = compile_probe(folder / "bios", "geargrafx_api_entry_probe.cpp", "blackbox-1056-probe")
        used = 0
        for name in names:
            case = CASES[name]
            if case["kind"] == "blocked":
                results.append({"case": name, "status": "BLOCKED", "code": case["blocked"],
                                "detail": case["blocked"]})
                continue
            if used >= max_real_runs:
                results.append({"case": name, "status": "BLOCKED", "code": "BLOCKED_RUN_LIMIT",
                                "detail": f"real-core process cap {max_real_runs} reached"})
                continue
            body = folder / name
            body.mkdir()
            code, symbols = build_payload(body, name, case)
            cue = L.make_disc(body / "disc", L.case_disc(
                {"n": 1, "iplblk": 2}, L.body_for(code, 1), L.info_sector(
                    2, 1, 0x3000, 0x3000, L.MPRS_STD, 0, sum(L.body_for(code, 1)) & 0xFFFF)))
            labels = body / "labels.txt"
            labels.write_text(f"cd_halt_ok {symbols['payload_halt']:04x}\n"
                              f"cd_halt_fail {0xF000:04x}\n"
                              "cd_unexpected_interrupt 0xF000\n"
                              "api_unimplemented 0xE000\n", encoding="ascii")
            # Stub address comes from the freshly built loader labels, never a guessed default.
            loader_labels = parse_labels((folder / "bios" / "ipl-loader-bios-main.lbl").read_text())
            if "api_unimplemented" not in loader_labels:
                raise ValueError("fresh loader BIOS has no api_unimplemented label")
            labels.write_text(labels.read_text().replace("api_unimplemented 0xE000",
                                f"api_unimplemented {loader_labels['api_unimplemented']:04x}"), encoding="ascii")
            used += 1
            status, detail, records, meta = execute(probe, bios, cue, labels, body, 2_000_000, timeout)
            if status:
                results.append({"case": name, "status": status, "code": detail, "detail": detail, **meta})
                continue
            verdict, detail, failures, observed = judge(records, case, loader_labels["api_unimplemented"])
            results.append({"case": name, "status": verdict, "detail": detail, "failures": failures,
                            "observations": observed, "scope": "synthetic DEV entry observation; NOT BIOS ABI"})
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=tuple(CASES), help="rerun exactly one case")
    parser.add_argument("--mode", choices=("debug", "release"), default="debug")
    parser.add_argument("--real-core", action="store_true", help="opt in to at most three real-core processes")
    parser.add_argument("--max-real-runs", type=int, default=MAX_REAL_RUNS)
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    try:
        results = run_cases(args.case, args.mode, args.real_core, args.max_real_runs, args.timeout)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        results = [{"case": name, "status": "BLOCKED", "code": "BLOCKED_ENVIRONMENT", "detail": str(error)}
                   for name in case_names(args.case)]
    for result in results:
        print(json.dumps(result, sort_keys=True))
    return 1 if any(r["status"] == "FAIL" for r in results) else EXIT["BLOCKED"]


if __name__ == "__main__":
    raise SystemExit(main())
