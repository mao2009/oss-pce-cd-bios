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
from blackbox_case_result import CaseResultError, classify_runner_result, parse_state  # noqa: E402
from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from environment import DEPENDENCIES, core_path, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_api_entry import classify_apicall, entry_of, jsr_confirmed  # noqa: E402
from geargrafx_harness import EXIT, MAX_EVENTS, run_job  # noqa: E402
import geargrafx_ipl_loader as L  # noqa: E402

MARKER = 0x5A
GUARD = bytes((i * 3 + 0x5A) & 0xFF for i in range(16))
P_MASK = 0xCF  # B/T/I/D are not deterministic across entry conventions
TAGS = {"CAP", "HIT", "PHASE", "RUN", "APICALL", "BLOCK", "INJECT"}
MAX_REAL_RUNS = 3
EXIT = {"PASS": 0, "FAIL": 1, "BLOCKED": 3}
# Fixed buffer layout within the 6144-byte probe dump window at $2800-$3FFF.
PRE_STACK_ADDR = 0x2800   # 256 bytes
POST_STACK_ADDR = 0x2900  # 256 bytes
GUARD_COPY_ADDR = 0x2A00  # 16 bytes
WORK_COPY_ADDR = 0x2A10   # 16 bytes
REGS_ADDR = 0x2A20        # 5 bytes: SP,P,A,X,Y
MARKER_ADDR = 0x2A30      # 1 byte
BUF_BASE = 0x2800
BUF_SIZE = 6144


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
        "work": {0x2500: 0x11, 0x2501: 0x22}, "stack_depth": 7,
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
        "work": {0x2502: 0x25, 0x2503: 0xA5}, "stack_depth": 5,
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
    lines = [
        '.setcpu "huc6280"',
        '.segment "CODE"',
        '.export payload_entry, payload_halt, bb_call, bb_after',
        'payload_entry:',
        '    sei',
        '    cld',
        # MPR0 = $FF, MPR1 = $F8 (WRAM bank 0), MPR2..MPR7 = 0.
        '    lda #$FF', '    tam #$01',
        '    lda #$F8', '    tam #$02',
        '    lda #$00', '    tam #$04', '    tam #$08', '    tam #$10',
        '    tam #$20', '    tam #$40', '    tam #$80',
        '    ldx #$FF', '    txs',
        # Init guard region at $2200.
        '    ldx #15', '@guard_init:',
        '    lda guard_seed,x', '    sta $2200,x', '    dex', '    bpl @guard_init',
        # Pre-call stack snapshot (256 bytes, contiguous).
        f'    tii $2100,${PRE_STACK_ADDR:04X},$0100',
    ]
    if case["kind"] == "unimplemented":
        lines += [f'    lda #$00', f'    sta ${MARKER_ADDR:04X}']  # no marker may be published
    # Zero work region so unspecified bytes have deterministic expected values.
    lines += ['    ldx #15', '    lda #$00', '@zero_work:', '    sta $2500,x', '    dex', '    bpl @zero_work']
    for address, value in case.get("work", {}).items():
        lines += [f'    lda #${value:02X}', f'    sta ${address:04X}']
    # Set up call registers: P pushed first, then A/X/Y loaded, then PLP restores P without clobbering A/X/Y.
    lines += [
        f'    lda #${case.get("p", 0):02X}', '    pha',
        f'    lda #${case.get("a", 0):02X}',
        f'    ldx #${case.get("x", 0):02X}',
        f'    ldy #${case.get("y", 0):02X}',
        '    plp',
        f'bb_call: jsr ${entry_of(case["slot"]):04X}',
    ]
    if case["kind"] == "unimplemented":
        lines += ['@fail_nonret:', '    bra @fail_nonret', 'bb_after:', 'payload_halt:', '    bra payload_halt']
    else:
        lines += [
            'bb_after:',
            '    pha',                          # save A on stack
            '    php', '    pla', f'    sta ${REGS_ADDR+1:04X}',  # P (original, before N/Z clobber)
            '    pla', f'    sta ${REGS_ADDR+2:04X}',              # A
            f'    stx ${REGS_ADDR+3:04X}',                        # X
            f'    sty ${REGS_ADDR+4:04X}',                        # Y
            '    tsx', f'    stx ${REGS_ADDR:04X}',              # SP (restored to original)
            f'    tii $2100,${POST_STACK_ADDR:04X},$0100',      # 256-byte contiguous post-call stack
            '    ldx #15', '@copy_guard:',
            '    lda $2200,x', f'    sta ${GUARD_COPY_ADDR:04X},x', '    dex', '    bpl @copy_guard',
            '    ldx #15', '@copy_work:',
            '    lda $2500,x', f'    sta ${WORK_COPY_ADDR:04X},x', '    dex', '    bpl @copy_work',
            f'    lda #${MARKER:02X}', f'    sta ${MARKER_ADDR:04X}',
            'payload_halt:', '    bra payload_halt',
        ]
    lines += ['guard_seed:', '    .byte ' + ', '.join(f'${b:02X}' for b in GUARD)]
    return '\n'.join(lines) + '\n'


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


def _slice(buf, addr, length):
    off = addr - BUF_BASE
    if off < 0 or off + length > len(buf):
        return None
    return bytes(buf[off:off + length])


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
        trunc = run.get("apicall_truncated")
        drop = run.get("apicall_dropped")
        bad_trunc_drop = trunc is not False or type(drop) is not int or drop != 0
        if len(calls) != 1:
            failures.append(f"{cycle}: expected exactly one payload->BIOS transfer")
            if bad_trunc_drop:
                failures.append(f"{cycle}: apicall trace truncated/dropped ({trunc!r},{drop!r})")
            continue
        call = calls[0]
        method = classify_apicall(call, stub)
        if method != "JSR" or call.get("entry_pc") != entry_of(case["slot"]):
            failures.append(f"{cycle}: entry method/PC mismatch ({method})")
        slot = call.get("slot")
        if type(slot) is not int or slot != case["slot"]:
            failures.append(f"{cycle}: APICALL slot mismatch")
        if bad_trunc_drop:
            failures.append(f"{cycle}: apicall trace truncated/dropped ({trunc!r},{drop!r})")
        if not jsr_confirmed(call):
            failures.append(f"{cycle}: JSR return/MPR1 contract not confirmed")
        if run.get("reason") == "budget" and run.get("halt_confirmed") is not True:
            failures.append(f"{cycle}: TIMEOUT (step budget exhausted)")
            continue
        buf_hex = run.get("buffer_hex")
        if not isinstance(buf_hex, str) or len(buf_hex) % 2 != 0:
            failures.append(f"{cycle}: invalid buffer_hex")
            continue
        try:
            ram = bytes.fromhex(buf_hex)
        except ValueError:
            failures.append(f"{cycle}: invalid buffer_hex")
            continue
        if len(ram) != BUF_SIZE:
            failures.append(f"{cycle}: short RAM capture ({len(ram)} != {BUF_SIZE})")
            continue
        if case["kind"] == "unimplemented":
            state = classify_halt(run, stub_address=stub, expected_slot=case["slot"])["state"]
            marker = _slice(ram, MARKER_ADDR, 1)
            marker_written = marker == bytes([MARKER])
            if state != API_UNIMPLEMENTED_HALT or run.get("halt_confirmed") is not True or \
                    run.get("x") != case["slot"]:
                failures.append(f"{cycle}: fail-closed stub not confirmed ({state})")
            if marker_written:
                failures.append(f"{cycle}: unimplemented call published a return marker")
            observed[cycle] = {"state": state, "x": run.get("x"), "pc": run.get("pc"),
                               "marker_written": marker_written}
            continue
        if run.get("reason") != "cd_halt_ok" or run.get("halt_confirmed") is not True:
            failures.append(f"{cycle}: call did not reach a confirmed payload halt")
            continue
        marker = _slice(ram, MARKER_ADDR, 1)
        if marker != bytes([MARKER]):
            failures.append(f"{cycle}: return marker missing or wrong")
        hits = by_tag(records, "HIT", cycle)
        before = [r for r in hits if r.get("name") == "bb_call"]
        after = [r for r in hits if r.get("name") == "bb_after"]
        if len(before) != 1 or len(after) != 1:
            failures.append(f"{cycle}: missing pre/post CPU capture")
            continue
        before, after = before[0], after[0]
        for reg in "axy":
            if not _byte(before.get(reg)) or before[reg] != case[reg]:
                failures.append(f"{cycle}: {reg} input not delivered")
        if not _byte(before.get("p")) or (before["p"] ^ case["p"]) & P_MASK:
            failures.append(f"{cycle}: P input not delivered")
        if before.get("sp") != 0xFF or before.get("mpr") != [0xFF, 0xF8, 0, 0, 0, 0, 0, 0]:
            failures.append(f"{cycle}: input MPR/SP setup mismatch")
        # Strict after-observation validation (R2-2: reject bool/invalid shape).
        after_ok = True
        for reg in ("a", "x", "y", "p", "sp"):
            if not _byte(after.get(reg)):
                failures.append(f"{cycle}: invalid after.{reg}")
                after_ok = False
        mpr = after.get("mpr")
        if not (isinstance(mpr, list) and len(mpr) == 8 and all(_byte(v) for v in mpr)):
            failures.append(f"{cycle}: invalid after.mpr")
            after_ok = False
        if not (type(after.get("pc")) is int and 0 <= after["pc"] <= 0xFFFF):
            failures.append(f"{cycle}: invalid after.pc")
            after_ok = False
        if not after_ok:
            continue
        if after.get("sp") != before.get("sp") or after.get("mpr") != before.get("mpr"):
            failures.append(f"{cycle}: SP/MPR not balanced")
        captured = _slice(ram, REGS_ADDR, 5)
        expected_capture = bytes((after.get("sp", 0), after.get("p", 0) | 0x10, after.get("a", 0),
                                  after.get("x", 0), after.get("y", 0)))
        if captured is not None and len(captured) == 5:
            cap_list = bytearray(captured)
            exp_list = bytearray(expected_capture)
            if cap_list != exp_list:
                failures.append(f"{cycle}: guest register capture disagrees with probe")
        else:
            failures.append(f"{cycle}: guest register capture missing/short")
        for reg, value in case["expect"].items():
            if reg in ("ram", "p_mask"):
                continue
            if reg == "p":
                mask = case["expect"].get("p_mask", 0xFF)
                if (after.get("p", 0) ^ value) & mask:
                    failures.append(f"{cycle}: P mask mismatch")
            elif after.get(reg) != value:
                failures.append(f"{cycle}: {reg}={after.get(reg)!r}, expected {value}")
        expected_work = bytearray(16)
        for address, value in case.get("work", {}).items():
            expected_work[address - 0x2500] = value
        for address, value in case["expect"].get("ram", {}).items():
            expected_work[address - 0x2500] = value
        work_copy = _slice(ram, WORK_COPY_ADDR, 16)
        if work_copy != bytes(expected_work):
            failures.append(f"{cycle}: work RAM mismatch")
        guard_copy = _slice(ram, GUARD_COPY_ADDR, 16)
        if guard_copy != GUARD:
            failures.append(f"{cycle}: guard region modified")
        pre_stack = _slice(ram, PRE_STACK_ADDR, 256)
        post_stack = _slice(ram, POST_STACK_ADDR, 256)
        if pre_stack is None or post_stack is None or len(pre_stack) != 256 or len(post_stack) != 256:
            failures.append(f"{cycle}: stack snapshot missing/short")
        else:
            stack_depth = case.get("stack_depth", 0)
            active_lo = (0x100 - stack_depth) & 0xFF
            for offset, (old, new) in enumerate(zip(pre_stack, post_stack)):
                in_active = offset >= active_lo
                if not in_active and old != new:
                    failures.append(f"{cycle}: stack guard changed at ${0x2100 + offset:04X}")
                    break
        observed[cycle] = {"before": {k: before.get(k) for k in ("pc", "a", "x", "y", "p", "sp", "mpr")},
                           "after": {k: after.get(k) for k in ("pc", "a", "x", "y", "p", "sp", "mpr")},
                           "entry_method": method, "ram_sha256": hashlib.sha256(ram).hexdigest()}
    return ("FAIL" if failures else "PASS"), "; ".join(failures), failures, observed


def run_records(probe, bios, cue, labels, folder, budget, timeout):
    """One probe process. All stdout is parsed as tagged JSON or the case fails closed."""
    result = run_job([str(probe), str(bios), str(cue), str(labels), str(budget), "synthetic"],
                     folder, timeout)
    if result["status"] or result["exit_code"] != 0:
        return result["status"] or "FAIL", result["reason"] or f"probe exit {result['exit_code']}", [], \
            {"exit_code": result["exit_code"], "stderr_tail": result["stderr"][-300:]}
    try:
        return None, None, parse_json_lines(result["stdout"]), {"exit_code": 0}
    except (ValueError, TypeError) as error:
        return "FAIL", f"invalid JSON lines: {error}", [], {"exit_code": 0}


def _case_result(name, status, code=None, detail="", result_state=None, **extra):
    # Issue #1059: result_state is per-case execution evidence, separate from the
    # legacy status and from BB_* verification states. Unknown is never PASS, and an
    # explicit state may not contradict the legacy status/code classification.
    expected_state = classify_runner_result(status, code)
    if result_state is None:
        state = expected_state
    else:
        state = parse_state(result_state)
        if state != expected_state:
            raise CaseResultError(
                f"invalid verdict: result_state {state} contradicts runner status "
                f"{status!r} ({expected_state})")
    r = {"case": name, "status": status, "result_state": state, "detail": detail}
    if code is not None:
        r["code"] = code
    r.update(extra)
    return r


def run_prepared_cases(names, folder, probe, bios, stub, execute, max_real_runs, timeout,
                       build_payload_fn=build_payload):
    """Run cases against an already-prepared bios/probe. Per-case isolated, fail-closed."""
    results = []
    used = 0
    for name in names:
        case = CASES[name]
        try:
            if case["kind"] == "blocked":
                results.append(_case_result(name, "BLOCKED", case["blocked"], case["blocked"],
                                            result_state="BLOCKED_IMPLEMENTATION"))
                continue
            if used >= max_real_runs:
                results.append(_case_result(name, "BLOCKED", "BLOCKED_RUN_LIMIT",
                                            f"real-core process cap {max_real_runs} reached",
                                            result_state="BLOCKED_ENVIRONMENT"))
                continue
            body = folder / name
            body.mkdir(parents=True, exist_ok=True)
            code, symbols = build_payload_fn(body, name, case)
            cue = L.make_disc(body / "disc", L.case_disc(
                {"n": 1, "iplblk": 2}, L.body_for(code, 1), L.info_sector(
                    2, 1, 0x3000, 0x3000, L.MPRS_STD, 0, sum(L.body_for(code, 1)) & 0xFFFF)))
            labels = body / "labels.txt"
            labels.write_text(
                f"cd_halt_ok {symbols['payload_halt']:04x}\n"
                f"cd_halt_fail {0xF000:04x}\n"
                "cd_unexpected_interrupt 0xF000\n"
                f"api_unimplemented {stub:04x}\n"
                f"bb_call {symbols['bb_call']:04x}\n"
                f"bb_after {symbols['bb_after']:04x}\n",
                encoding="ascii")
            used += 1
            status, detail, records, meta = execute(probe, bios, cue, labels, body, 2_000_000, timeout)
            if status:
                results.append(_case_result(name, status, detail, detail, **meta))
                continue
            verdict, detail, failures, observed = judge(records, case, stub)
            results.append(_case_result(name, verdict, detail, detail, failures=failures,
                                        observations=observed,
                                        scope="synthetic DEV entry observation; NOT BIOS ABI"))
        except Exception as error:  # per-case isolation; do not discard prior results
            results.append(_case_result(name, "FAIL", "CASE_ERROR", f"{type(error).__name__}: {error}"))
    return results


def run_cases(selected=None, mode="debug", real_core=False, max_real_runs=MAX_REAL_RUNS,
              timeout=120, execute=run_records):
    """Execute selected cases; batch order must not change a case's own verdict or observations."""
    names = case_names(selected)
    if type(max_real_runs) is not int or not 0 <= max_real_runs <= MAX_REAL_RUNS:
        raise ValueError("max_real_runs must be 0..3")
    if not real_core:
        return [_case_result(name, "BLOCKED", "BLOCKED_ENVIRONMENT", "real-core execution not requested")
                for name in names]
    try:
        core_path()  # pinned .so presence is required even though the debugger probe links source objects
        if not (ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce").is_file():
            raise ValueError("DEV ROM missing; run make dev-rom")
    except ValueError as error:
        return [_case_result(name, "BLOCKED", "BLOCKED_ENVIRONMENT", str(error)) for name in names]
    with tempfile.TemporaryDirectory(prefix="pce-blackbox-1056-") as temporary:
        folder = Path(temporary)
        original = ROOT / "build" / mode / "bios-dev" / "dev-only-not-compatible-syscard3.pce"
        bios, _ = build_ipl_loader_bios(original, folder / "bios", L.SEL, mode, "main")
        probe = compile_probe(folder / "bios", "geargrafx_api_entry_probe.cpp", "blackbox-1056-probe")
        loader_labels = parse_labels((folder / "bios" / "ipl-loader-bios-main.lbl").read_text())
        if "api_unimplemented" not in loader_labels:
            raise ValueError("fresh loader BIOS has no api_unimplemented label")
        return run_prepared_cases(names, folder, probe, bios, loader_labels["api_unimplemented"],
                                  execute, max_real_runs, timeout)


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
        results = [_case_result(name, "BLOCKED", "BLOCKED_ENVIRONMENT", str(error))
                   for name in case_names(args.case)]
    for result in results:
        print(json.dumps(result, sort_keys=True))
    statuses = [r.get("status") for r in results]
    if any(s == "FAIL" for s in statuses):
        return 1
    if all(s == "PASS" for s in statuses) and statuses:
        return 0
    return EXIT["BLOCKED"]


if __name__ == "__main__":
    raise SystemExit(main())
