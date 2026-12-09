"""Real Geargrafx run of the DEV EX_SETRCR (slot $38) and EX_SETDMA (slot $3B) VDC-address entries.

Each API is exercised through its real DEV table entry (a 3-byte JMP at $E000 + 3*slot), never by
calling the override body directly. A guest program replaces the reset code of the built DEV ROM:

  * MPR1 = work RAM ($F8), SP = $FF, MPR0 = $FF (the documented caller precondition: the VDC ports
    appear at logical $0000-$0003 only under MPR0=$FF),
  * preload the target VDC register with a sentinel, then move AR to an unrelated register ($05),
  * set A/X/Y/P exactly (PHA of the requested P, then LDA #A, PLP), JSR the entry,
  * store A/P/X/Y, and repeat for the requested number of calls,
  * halt.

The probe reports the full CPU register/MPR state and the actual VDC R6 (RCR), R17 (DESR) and AR.
Checks per call: A/X/Y preserved, N/Z from CPX #$80, C=0 on the normal path and C=1 on the reject
path, V/D/I/T preserved from the caller. Per case: SP balanced, MPR0/MPR1/MPR7 preserved, the target
register equals the last accepted X:A (or the sentinel when every call was rejected), and AR equals
the target after an accepted call but stays at the unrelated register after rejects only.

Expectations come from this project's own contract (src/overrides/slot_38.s, slot_3B.s and
docs/66-ex-setrcr-contract.md, docs/69-ex-setdma-contract.md), NOT the reference System Card ABI,
which stays UNVERIFIED. This is real-core evidence for the DEV contract only.
Run: python3 tests/integration/geargrafx_dev_vdc_addr.py --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (make setup, TOOLS_DIR on Linux). Missing tools exit 3 (BLOCKED).
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_rom import verify_dev_rom  # noqa: E402
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
CALL_TIMEOUT_STEPS = 400
STORE = 0x2200          # 4 bytes per call: A, P, X, Y
P_MASK = 0xEF           # B is not a stored CPU status flag
AR_AWAY = 0x05         # AR after the sentinel preload: the CR register (unrelated to both targets)
SENTINEL = 0x2A5C      # initial target-register value, distinct from every expected X:A below

# (slot, VDC register, probe field, project API name, observable width)
# RCR (R6) is a 10-bit register on the pinned core: the routine still latches X:A into the
# low/high ports, but the stored value is (X:A) & $03FF. DESR (R17) is a full 16-bit address.
APIS = (
    (0x38, 0x06, "vdc_r6", "EX_SETRCR", 0x03FF),
    (0x3B, 0x11, "vdc_r17", "EX_SETDMA", 0xFFFF),
)

P_INPUT = 0xCD         # N,V,D,I,C set
P_INPUT_ZV = 0x42      # V and Z set, N and C clear: N/Z must come from CPX, not the caller P


def entry_address(slot):
    return 0xE000 + 3 * slot  # the DEV API table is 3-byte JMPs from $E000


def expected_p(p_in, x, carry):
    """P after the call: N/Z/C from CPX #$80 (then CLC/SEC), V/D/I/T from the caller."""
    diff = (x - 0x80) & 0xFF
    nz = (0x80 if diff & 0x80 else 0) | (0x02 if diff == 0 else 0)
    return (p_in & ~0x83) | nz | carry


def guest(reset, entry, target, calls):
    """Reset-replacement guest. calls = [(A, X, P, Y), ...]; each call's A/P/X/Y lands at STORE+4*i.

    Returns (code, halt CPU address).
    """
    def word(value):
        return [value & 0xFF, value >> 8]

    code = bytearray([0x78, 0xD8,                  # SEI, CLD
                      0xA9, 0xF8, 0x53, 0x02,      # LDA #$F8; TAM #$02 -> MPR1 = work RAM
                      0xA2, 0xFF, 0x9A,           # LDX #$FF; TXS
                      0xA9, 0xFF, 0x53, 0x01,      # LDA #$FF; TAM #$01 -> MPR0 = $FF (VDC window)
                      0xA9, target, 0x8D, 0x00, 0x00,   # ST0 = target
                      0xA9, SENTINEL & 0xFF, 0x8D, 0x02, 0x00,   # ST1 = sentinel low
                      0xA9, SENTINEL >> 8, 0x8D, 0x03, 0x00,     # ST2 = sentinel high
                      0xA9, AR_AWAY, 0x8D, 0x00, 0x00])          # ST0 = $05: move AR away
    for index, (a, x, p_in, y) in enumerate(calls):
        out = STORE + 4 * index
        code += bytes([0xA0, y,                     # LDY #Y
                       0xA2, x,                     # LDX #X
                       0xA9, p_in, 0x48,            # LDA #P; PHA
                       0xA9, a, 0x28,               # LDA #A; PLP
                       0x20, *word(entry),          # JSR entry
                       0x08, *[0x8D, *word(out)],   # PHP; STA output A
                       0x68, *[0x8D, *word(out + 1)],  # PLA; STA output P
                       0x8E, *word(out + 2),        # STX output X
                       0x8C, *word(out + 3)])       # STY output Y
    halt = reset + len(code)
    return bytes(code) + bytes([0x80, 0xFE]), halt  # BRA -2


def check(label, rows, halt, target, probe_field, calls, mask):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != 0xFF:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X})")
    if cold["mpr"][0] != 0xFF or cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed (mpr={cold['mpr']})")
    stored = bytes.fromhex(cold["work_ram_0200_hex"])
    last_accepted = None
    for index, (a, x, p_in, y) in enumerate(calls):
        got = stored[4 * index:4 * index + 4]
        if (got[0], got[2], got[3]) != (a, x, y):
            raise ValueError(f"{label}[{index}]: A/X/Y {tuple(got[0:1]) + tuple(got[2:4])} not preserved, "
                             f"want {(a, x, y)}")
        carry = 0 if x < 0x80 else 1
        want_p = expected_p(p_in, x, carry)
        if (got[1] & P_MASK) != (want_p & P_MASK):
            raise ValueError(f"{label}[{index}]: P ${got[1]:02X}, want ${want_p:02X} "
                             f"(N/Z from CPX, C={carry}, V/D/I/T preserved)")
        if x < 0x80:
            last_accepted = (x << 8) | a
    want_reg = (SENTINEL if last_accepted is None else last_accepted) & mask
    if cold[probe_field] != want_reg:
        raise ValueError(f"{label}: VDC {probe_field}={cold[probe_field]:#06x}, want {want_reg:#06x}")
    want_ar = target if last_accepted is not None else AR_AWAY
    if cold["vdc_ar"] != want_ar:
        raise ValueError(f"{label}: VDC AR={cold['vdc_ar']}, want {want_ar}")
    return {"calls": len(calls), "vdc": cold[probe_field], "ar": cold["vdc_ar"], "p": stored[1]}


def run_probe(probe, rom, cue):
    result = subprocess.run([str(probe), str(rom), str(cue), str(CALL_TIMEOUT_STEPS)], timeout=120,
                            check=True, capture_output=True, text=True)
    observations = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("CAP ")]
    if len(caps) != 1 or caps[0].get("instruction_step") is not True or caps[0].get("cdrom_media") is not True:
        raise ValueError("instruction debugger/System Card capability missing")
    if [r["phase"] for r in observations] != ["loaded", "cold", "nonreturning", "warm"]:
        raise ValueError("missing real core observations")
    return observations


def one_case(probe, data, folder, cue, reset, label, slot, target, probe_field, calls, mask):
    code, halt = guest(reset, entry_address(slot), target, calls)
    variant = bytearray(data)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    return check(label, run_probe(probe, rom.resolve(), cue), halt, target, probe_field, calls, mask)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core EX_SETRCR/EX_SETDMA VDC-address writes, not System Card ABI",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "apis": {}}
    with tempfile.TemporaryDirectory(prefix="pce-dev-vdc-addr-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for slot, target, probe_field, name, mask in APIS:
            if data[3 * slot] != 0x4C:
                raise ValueError(f"slot ${slot:02X} is not a JMP table entry")
            cases = (
                ("zero", [(0x00, 0x00, P_INPUT, 0x5A)]),
                ("mid", [(0x34, 0x12, P_INPUT, 0xA5)]),
                ("max", [(0xFF, 0x7F, P_INPUT, 0x00)]),
                ("reject-min", [(0x00, 0x80, P_INPUT, 0x11)]),
                ("reject-max", [(0xAB, 0xFF, P_INPUT, 0x22)]),
                ("pzv", [(0x34, 0x12, P_INPUT_ZV, 0x33)]),
                # repeated calls: accepted, accepted, rejected -> the second accepted value survives
                ("repeat", [(0x11, 0x22, P_INPUT, 0x01),
                            (0x33, 0x44, P_INPUT_ZV, 0x02),
                            (0x55, 0x99, P_INPUT, 0x03)]),
            )
            results = []
            for case, calls in cases:
                for a, x, _, _ in calls:
                    if x < 0x80 and (((x << 8) | a) & mask) == (SENTINEL & mask):
                        raise ValueError(f"{name}/{case}: expected value equals the sentinel")
                results.append({"case": case, **one_case(probe, data, folder, cue, reset,
                                                         f"{name}-{case}", slot, target, probe_field, calls, mask)})
            evidence["apis"][name] = {"slot": f"{slot:02X}", "vdc_register": target, "cases": results}
    (args.rom.parent / "geargrafx-dev-vdc-addr-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    total = sum(len(v["cases"]) for v in evidence["apis"].values())
    print(f"PASS real Geargrafx DEV ROM: EX_SETRCR $38 and EX_SETDMA $3B, {total} cases; "
          f"VDC RCR/DESR + AR, A/X/Y/P (N/Z from CPX, C result, V/D/I/T preserved), SP and MPR observed")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV VDC-address integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
