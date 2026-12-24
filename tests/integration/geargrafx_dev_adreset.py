#!/usr/bin/env python3
"""Real Geargrafx run of the DEV AD_RESET entry (slot $10, candidate $E030, Issue #25).

Calls the linked slot body in the normal DEV ROM once, from idle with a preset
ADPCM ADDRESS, and checks the project-own contract (src/overrides/slot_10.s):
A=$00 and C=0 on an idle outcome, X/Y preserved, SP balanced, MPR0-7 unchanged,
and the core's internal ADPCM state (CONTROL=$80, PLAYING=0, ADDRESS=0,
status & $8D == 0) after the call. NOT the reference System Card AD_RESET; the
genuine ABI stays UNKNOWN.

The guest is test code only (result block at $2300); the probe is the existing
Issue #295 guest probe. Synthetic BIOS/CD media only, no ./rom input.

Run:
  TOOLS_DIR=... python3 tests/integration/geargrafx_dev_adreset.py \
    --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_rom import verify_dev_rom  # noqa: E402
from environment import DEPENDENCIES, executable  # noqa: E402
import geargrafx_api as api  # noqa: E402
from geargrafx_reference_guard import synthetic_media  # noqa: E402

SLOT = 0x10
ENTRY = 0xE000 + 3 * SLOT
RESULT_BASE = 0x2300
RESULT_BYTES = 0x80
DONE_OFFSET = 0x40
DONE = 0xA5
STATUS_MASK = 0x8D
IDLE_RESET_CONTROL = 0x80
EXIT_FAIL = 1

GUEST = """\
.setcpu "huc6280"
.segment "CODE"
.export ad_guest_entry
RES        = $2300
AD_STATUS  = $180C
AD_ADDR_LO = $1808
AD_ADDR_HI = $1809
ad_guest_entry:
    sei
    cld
    ldx #$FF
    txs
    lda #$FF
    tam #$01                 ; MPR0 = hardware I/O (ADPCM at $1808-$180E)
    lda #$F8
    tam #$02                 ; MPR1 = work RAM (stack, result block)
    lda #$00
    sta RES+$40
    lda #$34
    sta AD_ADDR_LO
    lda #$12
    sta AD_ADDR_HI           ; preset ADDRESS (internal; not bus-readable)
    tsx
    stx RES+4                ; S before
    lda AD_STATUS
    sta RES+6                ; status before
    tma #$01
    sta RES+8
    tma #$02
    sta RES+9
    tma #$04
    sta RES+10
    tma #$08
    sta RES+11
    tma #$10
    sta RES+12
    tma #$20
    sta RES+13
    tma #$40
    sta RES+14
    tma #$80
    sta RES+15
    lda #$A5
    ldx #$A5
    ldy #$3C
    jsr $E030
    sta RES+0                ; A after
    php
    pla
    and #$01
    sta RES+1                ; C after
    stx RES+2                ; X after
    sty RES+3                ; Y after
    tsx
    stx RES+5                ; S after
    tma #$01
    sta RES+16
    tma #$02
    sta RES+17
    tma #$04
    sta RES+18
    tma #$08
    sta RES+19
    tma #$10
    sta RES+20
    tma #$20
    sta RES+21
    tma #$40
    sta RES+22
    tma #$80
    sta RES+23
    lda #$A5
    sta RES+$40              ; done marker
@halt:
    bra @halt
"""


def build_guest(directory):
    """Assemble and link the guest at $3E00; return the linked binary."""
    ca65, ld65 = executable("ca65"), executable("ld65")
    source = directory / "guest.s"
    source.write_text(GUEST, encoding="ascii")
    obj = directory / "guest.o"
    subprocess.run([ca65, "--cpu", "huc6280", "-o", str(obj), str(source)], check=True)
    binary = directory / "guest.bin"
    subprocess.run([ld65, "-C", str(ROOT / "tests/fixtures/ad_reset_guest.cfg"),
                    "-o", str(binary), str(obj)], check=True)
    return binary


def run_probe(probe, bios, cue, guest):
    result = subprocess.run([str(probe), str(bios), str(cue), str(guest)], timeout=300,
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f"probe exit {result.returncode}: {result.stderr[-300:]}")
    lines = [line for line in result.stderr.splitlines() if line.startswith("{")]
    if not lines:
        raise ValueError("probe emitted no observation on stderr")
    row = json.loads(lines[-1])
    return bytes.fromhex(row["result_hex"]), row["final"], row.get("stop_pc")


def check(result, final, stop_pc):
    if stop_pc is None or not 0x3E00 <= stop_pc < 0x4000:
        raise ValueError(f"guest did not halt inside its code: stop_pc={stop_pc}")
    if len(result) != RESULT_BYTES or result[DONE_OFFSET] != DONE:
        raise ValueError("guest did not reach its done marker")
    if (result[0], result[1]) != (0, 0):
        raise ValueError(f"AD_RESET returned A={result[0]:#x} C={result[1]}, expected A=0 C=0")
    if (result[2], result[3]) != (0xA5, 0x3C):
        raise ValueError(f"X/Y not preserved (X={result[2]:#x}, Y={result[3]:#x})")
    if result[4] != result[5]:
        raise ValueError(f"stack pointer changed ({result[4]:#x} -> {result[5]:#x})")
    if result[8:16] != result[16:24]:
        raise ValueError(f"MPR0-7 changed across the call ({list(result[8:16])} -> {list(result[16:24])})")
    if final["control"] != IDLE_RESET_CONTROL:
        raise ValueError(f"CONTROL={final['control']:#x}, expected {IDLE_RESET_CONTROL:#x}")
    if final["playing"] != 0:
        raise ValueError("PLAYING still 1 after reset from idle")
    if final["address"] != 0:
        raise ValueError(f"ADDRESS not cleared (address={final['address']:#x})")
    if final["status"] & STATUS_MASK:
        raise ValueError(f"status {final['status']:#x} not idle")
    return {"a": result[0], "c": result[1], "x": result[2], "y": result[3],
            "sp": result[4], "control": final["control"], "playing": final["playing"],
            "address": final["address"], "status": final["status"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    table = 3 * SLOT
    body = data[table + 1] | data[table + 2] << 8
    if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
        raise ValueError(f"slot ${SLOT:02X} table entry is not a JMP into the DEV ROM body")
    with tempfile.TemporaryDirectory(prefix="pce-dev-adreset-") as tmp:
        directory = Path(tmp)
        bios, cue = synthetic_media(directory)
        (directory / "dev-rom.pce").write_bytes(data)
        probe = api.compile_probe(directory, source_name="geargrafx_ad_reset_guest.cpp",
                                  target_name="ad-reset-slot10-probe")
        guest = build_guest(directory)
        result, final, stop_pc = run_probe(probe, directory / "dev-rom.pce", cue, guest)
        observed = check(result, final, stop_pc)
        print("EVIDENCE " + json.dumps({
            "case": "slot10-ad-reset", "observation_kind": "REAL_CORE_DEV_ROM_ENTRY",
            "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
            "rom_sha256": hashlib.sha256(data).hexdigest(),
            "entry": f"${ENTRY:04X}", "body": f"${body:04X}",
            "observed": observed, "verdict": "PASS_IDLE_AFTER_RESET_FROM_IDLE"}, sort_keys=True))
    print("PASS slot $10 AD_RESET DEV entry (pinned core, synthetic BIOS/CD): idle reset, "
          "register/stack/MPR regression, internal PLAYING/ADDRESS cleared")
    print("LIMIT: project-defined DEV contract only; NOT the System Card AD_RESET ABI; "
          "device-layer observation on the pinned core, not physical hardware; release_eligible=false.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(f"FAIL slot $10 AD_RESET DEV entry: {error}", file=sys.stderr)
        raise SystemExit(EXIT_FAIL) from error
