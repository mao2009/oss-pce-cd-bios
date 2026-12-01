#!/usr/bin/env python3
"""Issue #296: project-own ad_reset_idle caller-observable preservation pre-step (opt-in, local).

Extends the Issue #295 fixture (placed $3E00, synthetic BIOS/CD, pinned Geargrafx
b49ae82a012eade566d72e9d61c9d95a5caa4da3) to record the full caller-observable
frame around an INTERNAL JSR ad_reset_idle (NOT via slot-$10 vector/jump-table):
pre/post A/X/Y/P/SP/MPR plus a WRAM result block plus the authoritative
post-reset ADPCM snapshot (playing/status/dma/address/length/irq), for idle $80
and playing $A0 states.

What runs on the pinned core (three real-core stages, each a separate probe run):
  1. pos-only: ADDRESS preset $1234, INTERNAL JSR ad_reset_idle with CONTROL $80
     from idle. Host checks internal PLAYING=0, ADDRESS=0, LENGTH=0, CONTROL=$80,
     STATUS idle, DMA=0, END/HALF IRQ clear, plus the full caller frame.
  2. neg-only: playback started with CONTROL $20, then INTERNAL JSR with $A0
     (play bit kept). Host checks PLAYING stays 1 and the judge refuses to call
     the result idle.
  3. full fixture (tests/fixtures/ad_reset_preservation_guest.s): both cases in
     one image with 36-byte records; guest fields for both cases plus the final
     (neg) device snapshot are judged. The pos device snapshot is authoritative
     from stage 1.

The same judge accepts pos-idle and refuses neg-playing-as-idle. Judge-forgery
mutations (each must be rejected): flip C, flip A, corrupt one preserved reg
(X), corrupt one MPR byte, forge one ADPCM status bit guest-side, forge host
PLAYING. No slot-$10/jump-table change, no BIOS call, no ./rom media, no
genuine-ABI claim (release_eligible=false).
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from environment import DEPENDENCIES, executable  # noqa: E402
from geargrafx_api import compile_probe  # noqa: E402
from geargrafx_reference_guard import synthetic_media  # noqa: E402

GUEST_BASE = 0x3E00
GUEST_MAX = 0x200
RESULT_BYTES = 0x80
RECORD = 36
DONE_OFFSET = 72
DONE = 0xA5
STATUS_MASK = 0x8D
STATUS_PLAY = 0x08
PRESET_ADDRESS = 0x1234
PLAY_RESET_CONTROL = 0xA0
IDLE_RESET_CONTROL = 0x80
POS_VERDICT = "PASS_IDLE_AFTER_RESET_FROM_IDLE"
POS_DEVICE_VERDICT = "PASS_PLAYING0_ADDRESS0_AFTER_RESET"
NEG_VERDICT = "NOT_IDLE_RESET_WITH_PLAY_BIT_SET"
EXIT_FAIL = 1

# Hand encoding of src/ad_reset_idle.s (HuC6280). build_guest() checks that the
# linked binary ends with it, proving the INTERNAL routine (not slot $10) ran.
HEAD = [0xDA, 0x5A, 0x09, 0x80, 0x8D, 0x0D, 0x18, 0xA2, 0x00,
        0xAD, 0x0C, 0x18, 0x29, 0x8D, 0xF0, 0x06, 0xCA, 0xD0, 0xF6]
TAIL = [0x38, 0x80, 0x01, 0x18, 0x7A, 0xFA, 0x60]
ROUTINE = bytes(HEAD + TAIL)

# Offsets inside one 36-byte preservation record.
O_A_PRE, O_X_PRE, O_Y_PRE, O_P_PRE, O_S_PRE = 0, 1, 2, 3, 4
O_MPR_PRE = 5  # 8 bytes
O_STATUS_BEFORE, O_PLAYING_BEFORE, O_CONTROL_IN = 13, 14, 15
O_A_POST, O_C_POST, O_X_POST, O_Y_POST, O_P_POST, O_S_POST = 16, 17, 18, 19, 20, 21
O_MPR_POST = 22  # 8 bytes
O_STATUS_AFTER, O_CONTROL_AFTER, O_DMA_AFTER, O_RATE_AFTER = 30, 31, 32, 33
O_ADDR_LO_RD, O_ADDR_HI_RD = 34, 35

SNAP_MACRO = """\
.macro SNAP dst
    tma #$01
    sta dst+0
    tma #$02
    sta dst+1
    tma #$04
    sta dst+2
    tma #$08
    sta dst+3
    tma #$10
    sta dst+4
    tma #$20
    sta dst+5
    tma #$40
    sta dst+6
    tma #$80
    sta dst+7
.endmacro
"""

SAVE_PRE_MACRO = """\
.macro SAVE_PRE base
    sta base+0
    stx base+1
    sty base+2
    php
    pla
    sta base+3
    tsx
    stx base+4
    SNAP base+5
.endmacro
"""

SAVE_POST_MACRO = """\
.macro SAVE_POST base
    sta base+16
    stx base+18
    sty base+19
    php
    pla
    sta base+20
    and #$01
    sta base+17
    tsx
    stx base+21
    SNAP base+22
    lda $180C
    sta base+30
    lda $180D
    sta base+31
    lda $180B
    sta base+32
    lda $180E
    sta base+33
    lda $1808
    sta base+34
    lda $1809
    sta base+35
.endmacro
"""

POS_DRIVER = """\
.setcpu "huc6280"
.segment "CODE"
.import ad_reset_idle
.export ad_guest_entry
.export ad_halt
RES = $2300
""" + SNAP_MACRO + SAVE_PRE_MACRO + SAVE_POST_MACRO + """\
ad_guest_entry:
    sei
    cld
    ldx #$FF
    txs
    lda #$FF
    tam #$01
    lda #$F8
    tam #$02
    lda #$00
    sta RES+72
    lda #$34
    sta $1808
    lda #$12
    sta $1809
    lda #0
    sta RES+14
    lda $180C
    sta RES+13
    lda #$80
    sta RES+15
    lda #$80
    ldx #$A5
    ldy #$3C
    SAVE_PRE RES
    lda #$80
    ldx #$A5
    ldy #$3C
    jsr ad_reset_idle
    SAVE_POST RES
    lda #$A5
    sta RES+72
ad_halt:
    bra ad_halt
"""

NEG_DRIVER = """\
.setcpu "huc6280"
.segment "CODE"
.import ad_reset_idle
.export ad_guest_entry
.export ad_halt
RES = $2300
PLAY_WAIT_OUTER = $40
""" + SNAP_MACRO + SAVE_PRE_MACRO + SAVE_POST_MACRO + """\
ad_guest_entry:
    sei
    cld
    ldx #$FF
    txs
    lda #$FF
    tam #$01
    lda #$F8
    tam #$02
    lda #$00
    sta RES+72
    lda #0
    sta RES+14
    lda #$20
    sta $180D
    ldy #PLAY_WAIT_OUTER
@wait_out:
    ldx #0
@wait:
    lda $180C
    and #$08
    bne @playing
    dex
    bne @wait
    dey
    bne @wait_out
    bra @armed
@playing:
    lda #1
    sta RES+14
@armed:
    lda $180C
    sta RES+13
    lda #$A0
    sta RES+15
    lda #$A0
    ldx #$A5
    ldy #$3C
    SAVE_PRE RES
    lda #$A0
    ldx #$A5
    ldy #$3C
    jsr ad_reset_idle
    SAVE_POST RES
    lda #$A5
    sta RES+72
ad_halt:
    bra ad_halt
"""


def build_guest(output, driver=None):
    """Assemble driver + routine with cc65 (driver first, entry $3E00).

    Return (binary_path, expected_halt_pc) where expected_halt_pc is the linked
    address of the exported ad_halt BRA-self spin for this exact image. Each
    driver links the halt at a different address (pos/neg/full differ), so the
    caller must judge each run against its own link result, never a range.
    """
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    ca65, ld65 = executable("ca65"), executable("ld65")
    sources = [Path(driver) if driver else ROOT / "tests/fixtures/ad_reset_preservation_guest.s",
               ROOT / "src/ad_reset_idle.s"]
    objects = []
    for source in sources:
        obj = output / (source.stem + ".o")
        subprocess.run([ca65, "--cpu", "huc6280", "-o", str(obj), str(source)], check=True)
        objects.append(str(obj))
    binary, labels = output / "ad-reset-preservation.bin", output / "ad-reset-preservation.lbl"
    subprocess.run([ld65, "-C", str(ROOT / "tests/fixtures/ad_reset_guest.cfg"), "-Ln", str(labels),
                    "-o", str(binary), *objects], check=True)
    symbols = {name: int(address, 16) for address, name in
               re.findall(r"^al ([0-9A-Fa-f]{6}) \.(\w+)$", labels.read_text(), re.M)}
    if symbols.get("ad_guest_entry") != GUEST_BASE or "ad_reset_idle" not in symbols:
        raise ValueError("guest layout mismatch: entry must be $3E00 and ad_reset_idle must link")
    if "ad_halt" not in symbols:
        raise ValueError("guest layout mismatch: exported ad_halt halt address must link")
    if not GUEST_BASE <= symbols["ad_halt"] < GUEST_BASE + GUEST_MAX:
        raise ValueError("guest layout mismatch: ad_halt outside the $3E00 guest window")
    if not binary.read_bytes().endswith(ROUTINE):
        raise ValueError("routine encoding mismatch: linked ad_reset_idle differs from the hand encoding")
    return binary, symbols["ad_halt"]


def run_probe(probe, bios, cue, guest):
    """Return (result bytes, internal final snapshot, stop_pc). Halting/marker checks are the judge."""
    result = subprocess.run([str(probe), str(bios), str(cue), str(guest)], timeout=300,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"probe exit {result.returncode}: {result.stderr[-300:]}")
    lines = [line for line in result.stderr.splitlines() if line.startswith("{")]
    if not lines:
        raise ValueError("probe emitted no observation on stderr")
    row = json.loads(lines[-1])
    return bytes.fromhex(row["result_hex"]), row["final"], row.get("stop_pc")


def _halted(stop_pc, expected_pc):
    """Require the sampled PC to equal this run's linked halt address.

    The done marker (RES+72 == DONE) proves the guest finished both cases; the
    sampled stop_pc proves it then stayed on its BRA-self halt. A mid-routine
    PC inside $3E00-$3FFF with a valid marker is NOT a halt and is rejected.
    """
    if stop_pc != expected_pc:
        raise ValueError(f"guest not on its halt: stop_pc={stop_pc} "
                         f"({hex(stop_pc) if isinstance(stop_pc, int) else stop_pc}), "
                         f"expected halt {expected_pc} ({hex(expected_pc)})")


def _check_frame(record, label, control_expected):
    """Caller-observable frame: sentinels, stack/MPR balance, I/D preservation."""
    if (record[O_A_PRE], record[O_X_PRE], record[O_Y_PRE]) != (control_expected, 0xA5, 0x3C):
        raise ValueError(f"{label}: pre frame A/X/Y = "
                         f"{record[O_A_PRE]:#x}/{record[O_X_PRE]:#x}/{record[O_Y_PRE]:#x}, "
                         f"expected {control_expected:#x}/0xa5/0x3c")
    if record[O_CONTROL_IN] != control_expected:
        raise ValueError(f"{label}: control input {record[O_CONTROL_IN]:#x}, expected {control_expected:#x}")
    if record[O_X_POST] != 0xA5 or record[O_Y_POST] != 0x3C:
        raise ValueError(f"{label}: X/Y not preserved (X={record[O_X_POST]:#x}, Y={record[O_Y_POST]:#x})")
    if record[O_S_PRE] != record[O_S_POST]:
        raise ValueError(f"{label}: stack pointer changed ({record[O_S_PRE]:#x} -> {record[O_S_POST]:#x})")
    if record[O_MPR_PRE:O_MPR_PRE + 8] != record[O_MPR_POST:O_MPR_POST + 8]:
        raise ValueError(f"{label}: MPR0-7 changed across the call")
    # P: N/Z/V/C are result flags, but I (sei) and D (cld) must survive the INTERNAL call.
    if (record[O_P_PRE] & 0x04) == 0 or (record[O_P_POST] & 0x04) == 0:
        raise ValueError(f"{label}: I flag not preserved (pre={record[O_P_PRE]:#x} post={record[O_P_POST]:#x})")
    if (record[O_P_PRE] & 0x08) != 0 or (record[O_P_POST] & 0x08) != 0:
        raise ValueError(f"{label}: D flag not preserved (pre={record[O_P_PRE]:#x} post={record[O_P_POST]:#x})")
    if record[O_ADDR_LO_RD] != 0 or record[O_ADDR_HI_RD] != 0:
        raise ValueError(f"{label}: ADDRESS is not bus-readable (lo={record[O_ADDR_LO_RD]:#x} "
                         f"hi={record[O_ADDR_HI_RD]:#x}, expected 0/0)")
    if len(record) != RECORD:
        raise ValueError(f"{label}: record length {len(record)}, expected {RECORD}")


def _check_device_cross(record, final, label):
    """Guest bus-visible snapshot must agree with the authoritative host snapshot."""
    if record[O_STATUS_AFTER] != final["status"]:
        raise ValueError(f"{label}: guest status_after {record[O_STATUS_AFTER]:#x} != "
                         f"host status {final['status']:#x}")
    if record[O_CONTROL_AFTER] != final["control"]:
        raise ValueError(f"{label}: guest control_after {record[O_CONTROL_AFTER]:#x} != "
                         f"host control {final['control']:#x}")
    if record[O_DMA_AFTER] != final["dma"]:
        raise ValueError(f"{label}: guest dma_after {record[O_DMA_AFTER]:#x} != host dma {final['dma']:#x}")
    if record[O_RATE_AFTER] != final["sample_rate"]:
        raise ValueError(f"{label}: guest rate_after {record[O_RATE_AFTER]:#x} != "
                         f"host sample_rate {final['sample_rate']:#x}")


def _check_device_idle(final, label):
    if final["control"] != IDLE_RESET_CONTROL:
        raise ValueError(f"{label}: control={final['control']:#x}, expected {IDLE_RESET_CONTROL:#x}")
    if final["playing"] != 0:
        raise ValueError(f"{label}: PLAYING still 1 after reset from idle")
    if final["address"] != 0 or final["read_address"] != 0 or final["write_address"] != 0:
        raise ValueError(f"{label}: address not cleared {final}")
    if final["length"] != 0:
        raise ValueError(f"{label}: LENGTH not cleared (length={final['length']})")
    if final["status"] & STATUS_MASK:
        raise ValueError(f"{label}: status {final['status']:#x} not idle")
    if final["dma"] != 0:
        raise ValueError(f"{label}: dma {final['dma']:#x} changed by the reset")
    if final["end_irq"] != 0 or final["half_irq"] != 0:
        raise ValueError(f"{label}: IRQ pending after idle reset {final}")
    if final["sample_rate"] != 0x0F:
        raise ValueError(f"{label}: sample_rate {final['sample_rate']:#x} changed by the reset")


def judge_single(record, final, stop_pc, expected_pc, expect_idle, label):
    """Judge one preservation record plus its authoritative device snapshot.

    expect_idle=True accepts only the idle result (A=0 C=0, status idle);
    expect_idle=False accepts only the refused result (C=1, A keeps the play bit)
    and raises if the record is presented as idle. The done marker (checked by
    the caller) proves completion; stop_pc == expected_pc (this run's linked
    ad_halt) proves the guest then stayed on its halt spin.
    """
    _halted(stop_pc, expected_pc)
    control_expected = IDLE_RESET_CONTROL if expect_idle else PLAY_RESET_CONTROL
    _check_frame(record, label, control_expected)
    if expect_idle:
        if record[O_PLAYING_BEFORE] != 0 or record[O_STATUS_BEFORE] & STATUS_MASK:
            raise ValueError(f"{label}: precondition not idle (status {record[O_STATUS_BEFORE]:#x})")
        if (record[O_A_POST], record[O_C_POST]) != (0, 0):
            raise ValueError(f"{label}: routine returned A={record[O_A_POST]:#x} "
                             f"C={record[O_C_POST]}, expected idle A=0 C=0")
        if record[O_STATUS_AFTER] & STATUS_MASK:
            raise ValueError(f"{label}: status_after {record[O_STATUS_AFTER]:#x} not idle")
        if record[O_CONTROL_AFTER] != IDLE_RESET_CONTROL or record[O_DMA_AFTER] != 0:
            raise ValueError(f"{label}: control_after={record[O_CONTROL_AFTER]:#x} "
                             f"dma_after={record[O_DMA_AFTER]:#x}")
    else:
        if record[O_PLAYING_BEFORE] != 1 or not record[O_STATUS_BEFORE] & STATUS_PLAY:
            raise ValueError(f"{label}: playback not started before the reset "
                             f"(status {record[O_STATUS_BEFORE]:#x})")
        if record[O_C_POST] != 1:
            raise ValueError(f"{label}: routine claimed success while playback continues")
        if not record[O_A_POST] & STATUS_PLAY or record[O_A_POST] & ~STATUS_MASK & 0xFF:
            raise ValueError(f"{label}: failure value A={record[O_A_POST]:#x} does not report the play bit")
        if record[O_STATUS_AFTER] & STATUS_MASK == 0 or not record[O_STATUS_AFTER] & STATUS_PLAY:
            raise ValueError(f"{label}: status_after {record[O_STATUS_AFTER]:#x} lost the play bit")
        if record[O_CONTROL_AFTER] != PLAY_RESET_CONTROL:
            raise ValueError(f"{label}: control_after={record[O_CONTROL_AFTER]:#x}, "
                             f"expected {PLAY_RESET_CONTROL:#x}")
    _check_device_cross(record, final, label)
    if expect_idle:
        _check_device_idle(final, label)
        return POS_VERDICT
    if final["control"] != PLAY_RESET_CONTROL or final["address"] != 0 or final["length"] != 0:
        raise ValueError(f"{label}: final device state: control={final['control']:#x} "
                         f"address={final['address']:#x} length={final['length']}")
    if final["playing"] != 1:
        raise ValueError(f"{label}: final device state: playback stopped, the play-bit case was not kept")
    if not final["status"] & STATUS_PLAY or final["status"] & ~STATUS_MASK & 0xFF:
        raise ValueError(f"{label}: final status {final['status']:#x} does not report the play bit")
    if final["end_irq"] != 0:
        raise ValueError(f"{label}: unexpected END IRQ after play-bit reset")
    return NEG_VERDICT


def judge_full(result, final, stop_pc, expected_pc):
    """Judge the two-case fixture block; the final snapshot belongs to the neg case."""
    if len(result) != RESULT_BYTES or result[DONE_OFFSET] != DONE:
        raise ValueError("guest did not reach its done marker")
    _halted(stop_pc, expected_pc)
    pos, neg = result[0:RECORD], result[RECORD:2 * RECORD]
    # The pos device snapshot is authoritative from the pos-only run; here only the
    # guest-visible pos frame plus done/halt are checked against the neg final for
    # cross-consistency of the shared tail (control_after/dma/rate must still match
    # the neg final for the neg record only).
    verdict_pos = judge_single(pos, dict(final, control=IDLE_RESET_CONTROL, playing=0, address=0,
                                        read_address=0, write_address=0, length=0,
                                        dma=pos[O_DMA_AFTER], sample_rate=pos[O_RATE_AFTER],
                                        end_irq=0, half_irq=0, status=pos[O_STATUS_AFTER]),
                               stop_pc, expected_pc, True, "pos-reset")
    # Re-check the pos guest/host cross fields that the synthetic final above skipped.
    if pos[O_CONTROL_AFTER] != IDLE_RESET_CONTROL or pos[O_DMA_AFTER] != 0:
        raise ValueError("pos-reset: control_after/dma_after not idle")
    verdict_neg = judge_single(neg, final, stop_pc, expected_pc, False, "neg-reset-playing")
    return {"pos-reset": verdict_pos, "neg-reset-playing": verdict_neg}


def _forgery_cases(record_pos, final_pos):
    """Judge-forgery mutations on a valid pos record+snapshot; each must be rejected."""
    cases = {}
    r = bytearray(record_pos)
    r[O_C_POST] ^= 0x01
    cases["flip-C-pos-c-0-to-1"] = (bytes(r), dict(final_pos))
    r = bytearray(record_pos)
    r[O_A_POST] = 0x08
    cases["flip-A-pos-a-0-to-play-bit"] = (bytes(r), dict(final_pos))
    r = bytearray(record_pos)
    r[O_X_POST] ^= 0xFF
    cases["corrupt-preserved-X"] = (bytes(r), dict(final_pos))
    r = bytearray(record_pos)
    r[O_MPR_POST] ^= 0x01
    cases["corrupt-preserved-MPR0"] = (bytes(r), dict(final_pos))
    r = bytearray(record_pos)
    r[O_STATUS_AFTER] = 0x08
    cases["forge-ADPCM-status-bit-guest"] = (bytes(r), dict(final_pos))
    f = dict(final_pos)
    f["playing"] = 1
    f["status"] = STATUS_PLAY
    cases["forge-ADPCM-playing-host"] = (bytes(record_pos), f)
    return cases


def main():
    with tempfile.TemporaryDirectory(prefix="pce-ad-reset-preservation-") as tmp:
        directory = Path(tmp)
        bios, cue = synthetic_media(directory)
        probe = compile_probe(directory, source_name="geargrafx_ad_reset_preservation_probe.cpp",
                              target_name="ad-reset-preservation-probe")
        (directory / "pos-driver.s").write_text(POS_DRIVER, encoding="ascii")
        (directory / "neg-driver.s").write_text(NEG_DRIVER, encoding="ascii")
        driver_shas = {
            "pos-driver.s": hashlib.sha256(POS_DRIVER.encode("ascii")).hexdigest(),
            "neg-driver.s": hashlib.sha256(NEG_DRIVER.encode("ascii")).hexdigest(),
        }
        pos_bin, pos_halt = build_guest(directory / "pos", directory / "pos-driver.s")
        pos_result, pos_final, pos_stop = run_probe(probe, bios, cue, pos_bin)
        if len(pos_result) != RESULT_BYTES or pos_result[DONE_OFFSET] != DONE:
            raise ValueError("pos-only guest did not reach its done marker")
        verdict_pos = judge_single(pos_result[0:RECORD], pos_final, pos_stop, pos_halt, True, "pos-reset")
        neg_bin, neg_halt = build_guest(directory / "neg", directory / "neg-driver.s")
        neg_result, neg_final, neg_stop = run_probe(probe, bios, cue, neg_bin)
        if len(neg_result) != RESULT_BYTES or neg_result[DONE_OFFSET] != DONE:
            raise ValueError("neg-only guest did not reach its done marker")
        verdict_neg = judge_single(neg_result[0:RECORD], neg_final, neg_stop, neg_halt, False,
                                   "neg-reset-playing")
        # Same judge must refuse the neg playing record presented as idle.
        try:
            judge_single(neg_result[0:RECORD], neg_final, neg_stop, neg_halt, True, "neg-as-idle")
        except ValueError as error:
            print(f"refusal ok: neg-playing-as-idle refused: {error}")
        else:
            raise ValueError("judge FAILED: neg playing record accepted as idle")
        # Regression (R1-1): a valid done marker plus an in-range but non-halt PC
        # (guest entry, mid-routine) must be REJECTED. The old range check
        # ($3E00-$3FFF) accepted this; the strict halt check must not.
        try:
            judge_single(pos_result[0:RECORD], pos_final, GUEST_BASE, pos_halt, True,
                         "regression-mid-routine-pc")
        except ValueError as error:
            print(f"halt-check ok: in-range non-halt PC rejected: {error}")
        else:
            raise ValueError("halt-check FAILED: in-range non-halt PC was accepted as halted")
        try:
            judge_single(pos_result[0:RECORD], pos_final, pos_halt + 1, pos_halt, True,
                         "regression-halt-plus-one")
        except ValueError as error:
            print(f"halt-check ok: halt+1 PC rejected: {error}")
        else:
            raise ValueError("halt-check FAILED: halt+1 PC was accepted as halted")
        guest, full_halt = build_guest(directory / "guest")
        full_result, full_final, full_stop = run_probe(probe, bios, cue, guest)
        verdicts = judge_full(full_result, full_final, full_stop, full_halt)
        if verdicts["pos-reset"] != verdict_pos or verdicts["neg-reset-playing"] != verdict_neg:
            raise ValueError(f"full-fixture verdicts diverge from single runs: {verdicts}")
        for name, (record, final) in _forgery_cases(pos_result[0:RECORD], pos_final).items():
            try:
                judge_single(record, final, pos_stop, pos_halt, True, f"forgery-{name}")
            except ValueError as error:
                print(f"mutation rejected: {name}: {error}")
            else:
                raise ValueError(f"mutation FAILED: {name} was accepted by the judge")
        guest_sha = hashlib.sha256(guest.read_bytes()).hexdigest()
        pos_sha = hashlib.sha256(pos_bin.read_bytes()).hexdigest()
        neg_sha = hashlib.sha256(neg_bin.read_bytes()).hexdigest()
        probe_sha = hashlib.sha256((Path(__file__).with_name(
            "geargrafx_ad_reset_preservation_probe.cpp")).read_bytes()).hexdigest()
        driver_sha = hashlib.sha256(
            (ROOT / "tests/fixtures/ad_reset_preservation_guest.s").read_bytes()).hexdigest()
        routine_sha = hashlib.sha256((ROOT / "src/ad_reset_idle.s").read_bytes()).hexdigest()
        rom_shas = {"synthetic-bios-sha256": hashlib.sha256(bios.read_bytes()).hexdigest(),
                    "guest-sha256": guest_sha, "pos-guest-sha256": pos_sha, "neg-guest-sha256": neg_sha,
                    "probe-sha256": probe_sha, "fixture-driver-sha256": driver_sha,
                    "routine-sha256": routine_sha, "pos-driver-sha256": driver_shas["pos-driver.s"],
                    "neg-driver-sha256": driver_shas["neg-driver.s"]}
        for case, verdict, sha in (("pos-reset", verdict_pos, pos_sha),
                                   ("pos-reset-device", POS_DEVICE_VERDICT, pos_sha),
                                   ("neg-reset-playing", verdict_neg, neg_sha),
                                   ("full-pos-reset", verdicts["pos-reset"], guest_sha),
                                   ("full-neg-reset-playing", verdicts["neg-reset-playing"], guest_sha)):
            print("EVIDENCE " + json.dumps({
                "case": case, "observation_kind": "REAL_CORE_GUEST_CPU", "bios": "SYNTHETIC",
                "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                "guest_sha256": sha, "verdict": verdict}, sort_keys=True))
        print("MANIFEST " + json.dumps({
            "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
            "geargrafx_source_sha256": DEPENDENCIES["geargrafx"]["sha256"],
            "roms": rom_shas, "verdicts": {
                "pos-reset": verdict_pos, "pos-reset-device": POS_DEVICE_VERDICT,
                "neg-reset-playing": verdict_neg},
            "forgeries_rejected": sorted(_forgery_cases(pos_result[0:RECORD], pos_final).keys()),
            "slot10": "UNTOUCHED", "bios_calls": "NONE", "release_eligible": False}, sort_keys=True))
        print(f"pos-reset: A={pos_result[16]:#x} C={pos_result[17]} halt={pos_halt:#x} "
              f"stop={pos_stop:#x} -> {verdict_pos}")
        print(f"pos-reset device (host, internal): PLAYING=0 ADDRESS=0 LENGTH=0 -> {POS_DEVICE_VERDICT}")
        print(f"neg-reset-playing: A={neg_result[16]:#x} C={neg_result[17]} halt={neg_halt:#x} "
              f"stop={neg_stop:#x} -> {verdict_neg}")
        print(f"full-fixture halt={full_halt:#x} stop={full_stop:#x}")
    print("PASS issue-296 ad_reset preservation pre-step (pinned core, synthetic BIOS/CD): "
          "INTERNAL JSR frame, idle accepted, play-bit refused, forgeries rejected")
    print("LIMIT: device-layer observation of the pinned core only; C/A are status-based idle "
          "(PLAYING checked host-side); no BIOS AD_RESET executed; no slot wiring; "
          "release_eligible=false.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"FAIL issue-296 ad_reset preservation: {error}", file=sys.stderr)
        raise SystemExit(EXIT_FAIL) from error
