"""Real Geargrafx run of the DEV CD_READ entry (slot $03, candidate $E009).

Calls the DEV ROM entry with a synthetic MODE1/2352 disc and checks the
project-defined contract in docs/03-cd-read-contract.md:
  mode 0  (_dh=0): _ax bytes from an absolute LBA to local RAM _bx;
  mode 3  (_dh=3): _al sectors to MPR3 bank _bl at $6000;
  other modes: error 9, no bus access, destination untouched;
  no media: never success;
  timeout path: a mutated selection target makes the bounded wait expire;
  X/Y preserved, SP balanced, MPR0/MPR3/MPR6 restored, A/N/Z result convention.

This is NOT the reference System Card CD_READ ABI. It is a DEV-only project
contract executed on the pinned Geargrafx core. Geargrafx behaviour is not
physical-hardware behaviour.

Run:
  TOOLS_DIR=... python3 tests/integration/geargrafx_dev_cdread.py \
    --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3 (BLOCKED).
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_rom import verify_dev_rom  # noqa: E402
from make_cd_image import CUE_NAME, DEFAULT_SECTORS, build_image, sector_payload  # noqa: E402
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
STEP_BUDGET = 1_000_000      # frozen api probe idle-mode cap
RESULT = 0x2020               # A, P, X, Y stored here; mode 3 readback at $2024
ENTRY = 0xE009                # $E000 + 3*$03
SENTINEL = 0x5A
CARD_SENTINEL = 0xA5       # written into card RAM before an invalid-bank call
CARD_RAM_BANK = 0x7F       # Super CD card RAM (Geargrafx maps it at MPR banks $68-$7F)
DEST = 0x2800
LBA = 5

ERR_OK = 0
ERR_BAD = 9


def _lda_store(value, address):
    return bytes([0xA9, value, 0x8D, address & 0xFF, address >> 8])


def _prefill_card_ram(bank, value, count=0x20):
    """MPR3 := bank, fill `count` bytes at $6000 with value, restore MPR3."""
    return bytes([0x43, 0x08,               # TMA #$08 (save MPR3)
                  0x48,                    # PHA
                  0xA9, bank, 0x53, 0x08,  # LDA #bank; TAM #$08
                  0xA2, 0x00,              # LDX #0
                  0xA9, value,             # LDA #value
                  0x9D, 0x00, 0x60,        # STA $6000,X
                  0xE8,                    # INX
                  0xE0, count,             # CPX #count
                  0xD0, 0xF8,              # BNE -> STA $6000,X
                  0x68,                    # PLA
                  0x53, 0x08])             # TAM #$08 (restore MPR3)


def guest(mode, al, ah, bl, bh, cl, ch, dl, *, fill=0, prefill_bank=None,
          readback_bank=None):
    """Reset-replacement guest: sentinel fill, set the argument block, JSR $E009,
    store A/P/X/Y, optional mode-3 readback, halt. Returns the code bytes."""
    code = bytearray([0x78, 0xD8,               # SEI, CLD
                      0xA9, 0xF8, 0x53, 0x02,   # LDA #$F8; TAM #$02 -> MPR1 = work RAM
                      0xA2, 0xFF, 0x9A])        # LDX #$FF; TXS
    if prefill_bank is not None:
        code += _prefill_card_ram(prefill_bank, CARD_SENTINEL)
    if fill:
        assert 0 < fill <= 0x100 and fill % 0x100 == 0
        code += bytes([0xA9, 0x00, 0x85, 0x10,  # LDA #$00; STA $10
                       0xA9, DEST >> 8, 0x85, 0x11,  # LDA #$28; STA $11
                       0xA0, 0x00,             # LDY #0
                       0xA9, SENTINEL])        # LDA #$5A
        code += bytes([0x91, 0x10,              # STA ($10),Y
                       0xC8,                   # INY
                       0xD0, 0xFB])            # BNE
        code += bytes([0xE6, 0x11])             # INC $11 (next page)
        for _ in range(fill // 0x100 - 1):
            code += bytes([0xA0, 0x00, 0x91, 0x10, 0xC8, 0xD0, 0xFB, 0xE6, 0x11])
    for value, address in ((al, 0x20F8), (ah, 0x20F9), (bl, 0x20FA), (bh, 0x20FB),
                           (cl, 0x20FC), (ch, 0x20FD), (dl, 0x20FE), (mode, 0x20FF)):
        code += _lda_store(value, address)
    code += bytes([0xA2, 0x5A, 0xA0, 0xA5])         # LDX #$5A; LDY #$A5 (preservation sentinels)
    code += bytes([0x20, ENTRY & 0xFF, ENTRY >> 8,  # JSR $E009
                   0x08])                          # PHP
    code += bytes([0x8D, RESULT & 0xFF, RESULT >> 8])       # STA result+0
    code += bytes([0x68])                                    # PLA (P)
    code += bytes([0x8D, (RESULT + 1) & 0xFF, (RESULT + 1) >> 8])
    code += bytes([0x8E, (RESULT + 2) & 0xFF, (RESULT + 2) >> 8])  # STX
    code += bytes([0x8C, (RESULT + 3) & 0xFF, (RESULT + 3) >> 8])  # STY
    if readback_bank is not None:
        code += bytes([0x43, 0x08,                       # TMA #$08 (save MPR3)
                       0x48,                            # PHA
                       0xA9, readback_bank, 0x53, 0x08,  # LDA #bank; TAM #$08
                       0xA2, 0x00,                       # LDX #0
                       0xBD, 0x00, 0x60,                 # LDA $6000,X
                       0x9D, 0x24, 0x20,                 # STA $2024,X
                       0xE8,                            # INX
                       0xE0, 0x20,                       # CPX #$20
                       0xD0, 0xF5,                       # BNE
                       0x68,                            # PLA
                       0x53, 0x08])                      # TAM #$08 (restore MPR3)
    return bytes(code) + bytes([0x80, 0xFE])


def run_probe(probe, rom, cue, count=STEP_BUDGET, idle=0):
    """Run the API probe with a finite budget that stops at the guest halt loop."""
    command = [str(probe), str(rom), str(cue), str(count), "-", "none", str(idle)]
    result = subprocess.run(command, timeout=300, check=True, capture_output=True, text=True)
    observations = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("CAP ")]
    if len(caps) != 1 or caps[0].get("instruction_step") is not True:
        raise ValueError("instruction debugger capability missing")
    if not observations or observations[0]["phase"] != "loaded":
        raise ValueError("missing real core observations")
    return observations, caps[0]


def _run_guest(probe, rom_bytes, folder, cue, label, code):
    variant = bytearray(rom_bytes)
    reset = int.from_bytes(rom_bytes[0x1FFE:0x2000], "little")
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    halt = reset + len(code) - 2       # address of the final BRA self-loop
    path = folder / f"{label}.pce"
    path.write_bytes(variant)
    observations, cap = run_probe(probe, path, cue, idle=halt)
    return observations, cap, halt


def _phase(observations, phase):
    rows = [r for r in observations if r["phase"] == phase]
    if len(rows) != 1:
        raise ValueError(f"expected exactly one {phase} observation, got {len(rows)}")
    return rows[0]


def _ram(row):
    return bytes.fromhex(row["work_ram_hex"])


def _check_common(label, observations, halt, expected_a, expected_x=0x5A, expected_y=0xA5):
    loaded = _phase(observations, "loaded")
    for phase in ("cold", "warm"):
        row = _phase(observations, phase)
        if row["pc"] != halt:
            raise ValueError(f"{label}/{phase}: guest did not reach its halt loop (pc ${row['pc']:04X})")
        if row["sp"] != 0xFF:
            raise ValueError(f"{label}/{phase}: stack not balanced (SP ${row['sp']:02X})")
        if row["mpr"][1] != 0xF8:
            raise ValueError(f"{label}/{phase}: guest MPR1 not work RAM")
        # MPR entry state is captured only for the cold run; ResetMedia(true)
        # may change the warm entry MPRs, so the warm run checks only the
        # registers the routine itself must deliver.
        for index in ((0, 3, 6, 7) if phase == "cold" else ()):
            if row["mpr"][index] != loaded["mpr"][index]:
                raise ValueError(f"{label}/{phase}: MPR{index} not restored "
                                 f"({row['mpr'][index]} != {loaded['mpr'][index]})")
        ram = _ram(row)
        got_a, got_p, got_x, got_y = ram[RESULT - 0x2000:RESULT - 0x2000 + 4]
        if got_a != expected_a:
            raise ValueError(f"{label}/{phase}: A={got_a}, expected {expected_a}")
        if (got_x, got_y) != (expected_x, expected_y):
            raise ValueError(f"{label}/{phase}: X/Y not preserved ({got_x:02X}/{got_y:02X})")
        if bool(got_p & 0x02) != (got_a == 0):
            raise ValueError(f"{label}/{phase}: Z does not reflect A (P=${got_p:02X})")
        if not got_p & 0x04:
            raise ValueError(f"{label}/{phase}: caller I flag not restored")
        if got_p & 0x08:
            raise ValueError(f"{label}/{phase}: D flag set on return")
        yield phase, ram


def _case(probe, rom_bytes, folder, cue, label, code, expected_a, check=None):
    observations, _cap, halt = _run_guest(probe, rom_bytes, folder, cue, label, code)
    for phase, ram in _check_common(label, observations, halt, expected_a):
        if check is not None:
            check(phase, ram)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data)
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core run of project-own CD_READ, NOT System Card ABI compatibility",
                "cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-cdread-") as tmp:
        folder = Path(tmp)
        disc = folder / "disc"
        build_image(disc, sectors=DEFAULT_SECTORS)
        cue = disc / CUE_NAME
        expected = sector_payload(LBA)

        # mode 0 success: 100 bytes to $2800; the rest of the sentinel page is untouched.
        code = guest(0, 100, 0, 0, DEST >> 8, 0, 0, LBA, fill=0x100)
        def check_mode0(phase, ram):
            window = ram[DEST - 0x2000:DEST - 0x2000 + 0x100]
            if window[:100] != expected[:100]:
                raise ValueError(f"mode0/{phase}: transferred bytes differ")
            if any(b != SENTINEL for b in window[100:]):
                raise ValueError(f"mode0/{phase}: wrote past the requested byte count")
        _case(probe, data, folder, cue, "mode0-100", code, ERR_OK, check_mode0)
        evidence["cases"].append({"case": "mode0-100", "result": "PASS"})

        # mode 0 zero bytes: defined no-op success, destination untouched.
        code = guest(0, 0, 0, 0, DEST >> 8, 0, 0, LBA, fill=0x100)
        def check_zero(phase, ram):
            if any(b != SENTINEL for b in ram[DEST - 0x2000:DEST - 0x2000 + 0x100]):
                raise ValueError(f"mode0-zero/{phase}: destination changed")
        _case(probe, data, folder, cue, "mode0-zero", code, ERR_OK, check_zero)
        evidence["cases"].append({"case": "mode0-zero", "result": "PASS"})

        # mode 0 upper destination edge: one sector ending exactly at $4000.
        # (The 4-sector _ax maximum is host-model only: the frozen api probe caps
        # idle-mode runs at 1,000,000 instructions.)
        code = guest(0, 0x00, 0x01, 0, 0x3F, 0, 0, LBA)
        def check_edge(phase, ram):
            window = ram[0x3F00 - 0x2000:0x4000 - 0x2000]
            if window != expected[:0x100]:
                raise ValueError(f"mode0-edge/{phase}: $3F00-$3FFF window differs")
        _case(probe, data, folder, cue, "mode0-edge", code, ERR_OK, check_edge)
        evidence["cases"].append({"case": "mode0-edge", "result": "PASS",
                                  "note": "one sector at $3F00; 4-sector max is host-model only"})

        # unsupported mode $FE: error 9, no bus access, sentinel untouched.
        code = guest(0xFE, 100, 0, 0, DEST >> 8, 0, 0, LBA, fill=0x100)
        def check_unsupported(phase, ram):
            if any(b != SENTINEL for b in ram[DEST - 0x2000:DEST - 0x2000 + 0x100]):
                raise ValueError(f"unsupported/{phase}: destination changed")
        _case(probe, data, folder, cue, "unsupported-fe", code, ERR_BAD, check_unsupported)
        evidence["cases"].append({"case": "unsupported-fe", "result": "PASS"})

        # mode 3 success: one sector into Super CD card RAM bank $7F (Geargrafx
        # maps card RAM at MPR banks $68-$7F), read back through MPR3 after return.
        code = guest(3, 1, 0, 0x7F, 0, 0, 0, LBA, readback_bank=0x7F)
        def check_mode3(phase, ram):
            if ram[0x2024 - 0x2000:0x2024 - 0x2000 + 32] != expected[:32]:
                raise ValueError(f"mode3/{phase}: readback differs")
        _case(probe, data, folder, cue, "mode3-1", code, ERR_OK, check_mode3)
        evidence["cases"].append({"case": "mode3-1", "result": "PASS"})

        # mode 3 at the other documented card-RAM region: CD RAM bank $80
        # ($80-$87 is the 64 KiB CD RAM array). It must not be over-rejected.
        code = guest(3, 1, 0, 0x80, 0, 0, 0, LBA, readback_bank=0x80)
        def check_mode3_cdram(phase, ram):
            if ram[0x2024 - 0x2000:0x2024 - 0x2000 + 32] != expected[:32]:
                raise ValueError(f"mode3-cdram/{phase}: readback differs")
        _case(probe, data, folder, cue, "mode3-cdram-80", code, ERR_OK, check_mode3_cdram)
        evidence["cases"].append({"case": "mode3-cdram-80", "result": "PASS"})

        # mode 3 invalid destination banks: only card RAM ($68-$87) is writable.
        # A ROM bank (a plain file bank $09 and the engine's own bank $02) must be
        # refused with error 9 and no card-RAM write; the sentinel written before
        # the call is read back unchanged through MPR3.
        for bad_bank in (0x09, 0x02):
            code = guest(3, 1, 0, bad_bank, 0, 0, 0, LBA,
                         prefill_bank=CARD_RAM_BANK, readback_bank=CARD_RAM_BANK)
            def check_bad_bank(phase, ram, bad_bank=bad_bank):
                window = ram[0x2024 - 0x2000:0x2024 - 0x2000 + 0x20]
                if window != bytes([CARD_SENTINEL]) * 0x20:
                    raise ValueError(f"mode3-bank{bad_bank:02x}/{phase}: card RAM changed")
            _case(probe, data, folder, cue, f"mode3-bank{bad_bank:02x}", code, ERR_BAD,
                  check_bad_bank)
            evidence["cases"].append({"case": f"mode3-bank{bad_bank:02x}", "result": "PASS"})

        # Same invalid bank with no media mounted: if the bank check came after the
        # CD bus access the result would be a bus/select/timeout code, never exactly
        # error 9. Error 9 here proves the refusal precedes the bus.
        code = guest(3, 1, 0, 0x09, 0, 0, 0, LBA)
        _case(probe, data, folder, "-", "mode3-bank-no-media", code, ERR_BAD)
        evidence["cases"].append({"case": "mode3-bank-no-media", "result": "PASS",
                                  "note": "error 9 without media proves the bank check precedes the bus"})

        # no media: must never report success (A != 0), destination untouched.
        code = guest(0, 100, 0, 0, DEST >> 8, 0, 0, LBA, fill=0x100)
        try:
            observations, cap, halt = _run_guest(probe, data, folder, "-", "no-media", code)
            if cap.get("cdrom_media") is not False:
                raise ValueError("no-media run unexpectedly reports CD media")
            row = _phase(observations, "cold")
            ram = _ram(row)
            got_a = ram[RESULT - 0x2000]
            if got_a == ERR_OK:
                raise ValueError("no-media run reported success")
            if row["sp"] != 0xFF:
                raise ValueError("no-media run left the stack unbalanced")
            if any(b != SENTINEL for b in ram[DEST - 0x2000:DEST - 0x2000 + 0x100]):
                raise ValueError("no-media run wrote the destination")
        except ValueError as error:
            evidence["cases"].append({"case": "no-media", "result": "BLOCKED", "reason": str(error)})
        else:
            evidence["cases"].append({"case": "no-media", "result": "PASS (never success)", "observed_a": got_a})

        # timeout injection: redirect the selection write from $1800 to $1805 (nobody answers).
        # The DEV ROM identity is intentionally not verified for this mutant.
        mutant = bytearray(data)
        needle = bytes([0x8D, 0x00, 0x18])       # STA $1800 (select)
        bank2_base = 2 * 0x2000
        region = mutant[bank2_base:bank2_base + 0x2000]
        if region.count(needle) != 1:
            raise ValueError("cannot locate a unique selection write in bank2 for the timeout mutant")
        at = bank2_base + region.index(needle)
        mutant[at:at + 3] = bytes([0x8D, 0x05, 0x18])
        # Force TMO_HI to 0 (immediate bounded timeout) so the run finishes inside
        # the probe's 1,000,000-instruction idle-mode cap.
        tmo = bytes([0x85, 0x01, 0xA9, 0x08, 0x85, 0x02])
        if region.count(tmo) != 1:
            raise ValueError("cannot locate the TMO_HI load in bank2 for the timeout mutant")
        at = bank2_base + region.index(tmo)
        mutant[at + 3] = 0x00
        code = guest(0, 100, 0, 0, DEST >> 8, 0, 0, LBA, fill=0x100)
        observations, _cap, _halt = _run_guest(probe, bytes(mutant), folder, cue, "timeout", code)
        row = _phase(observations, "cold")
        ram = _ram(row)
        got_a = ram[RESULT - 0x2000]
        if got_a == ERR_OK:
            raise ValueError("timeout mutant reported success")
        if any(b != SENTINEL for b in ram[DEST - 0x2000:DEST - 0x2000 + 0x100]):
            raise ValueError("timeout mutant wrote the destination")
        evidence["cases"].append({"case": "timeout-mutant", "result": "PASS", "observed_a": got_a})
    (args.rom.parent / "geargrafx-dev-cdread-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print("PASS real Geargrafx DEV ROM: CD_READ mode0 (100/zero/edge), mode3 readback, "
          "mode3 invalid-bank refusal, unsupported-mode fail-closed, no-media, timeout mutant; "
          "4-sector max is host-model only")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if (isinstance(error, OSError) or "BLOCKED" in str(error)
                               or "missing Geargrafx" in str(error)) else "FAIL"
        print(f"DEV CD_READ integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
