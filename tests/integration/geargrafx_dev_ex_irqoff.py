"""Real Geargrafx E2E test for the project-own EX_IRQOFF slot $2D contract (Issue #55).

The host test tests/host/test_055_ex_irqoff_dev.py checks a Python model and the
assembly shape only; it never executes slot $2D.  This test executes the real DEV
ROM table entry (a 3-byte JMP at $E000 + 3*$2D) on the pinned Geargrafx core and
observes the CPU/VDC/work-RAM state at the guest halt.

Class: FUNCTIONAL DEV contract (mask-only) with PRESERVATION assertions.
  * functional: after the call the CPU I flag is 1, whatever the caller I was.
  * preservation: A/X/Y, SP, all MPRs, the exposed VDC registers (R0/AR/R5/R15),
    IDR/IRR, and work RAM outside the transient stack are unchanged.  P bits B
    and T/bit5 are not observable as flags on the pinned core and are excluded.

This is real-core evidence for this project's DEV contract only, NOT for the
proprietary System Card EX_IRQOFF ABI, which remains UNKNOWN/UNVERIFIED.
No ./rom or commercial media is used: synthetic zero-filled MODE1/2352 disc.

Guarantee scope: the checks judge the FINAL state observed at the guest halt
(end of the run), not a trace of write events; a write that stores the value
already present, or one undone before the halt, is not observable here.
Observation classification is explicit and fail-closed: a probe that omits a
required field or phase is BLOCKED (exit 3), a malformed work-RAM observation
is RAM_INVALID (FAIL), and a work-RAM dump that is not exactly 8 KiB is
RAM_INCOMPLETE (FAIL) -- an incomplete or invalid observation is never PASS.
Missing pinned tools are BLOCKED (exit 3).

Run: python3 tests/integration/geargrafx_dev_ex_irqoff.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Missing pinned tools are BLOCKED (exit 3); a missing observable is never PASS.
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
SLOT = 0x2D
STORE = 0x2200
CANARY_BASE = 0x2800
P_MASK = 0xCF          # B and T/bit5 are not observable as flags on the pinned core; both are excluded.
I_BIT = 0x04
MPR0_CALL = 0x03       # non-default value: proves $2D preserves MPR0.
VDC_R0_INIT = 0x1357    # sentinel in MAWR (R0); $2D must not touch the VDC.


class ProbeRejected(ValueError):
    """An observation that contradicts the contract, with a stable reason code."""

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def entry_address(slot):
    return 0xE000 + 3 * slot  # the DEV API table is 3-byte JMPs from $E000


def guest(reset, entry, a, x, y, p_in, sp):
    """Reset-replacement guest: canaries, VDC sentinel, exact regs, JSR entry, dump, halt.

    Stack mechanics: push writes at $2100+SP then SP := SP-1; pop SP := SP+1 then
    reads at $2100+SP.  $2D is SEI/RTS only, so the JSR return address (2 bytes) is
    the only transient stack use.  SP=$02 is the contract's conservative lower
    bound (documented in src/overrides/slot_2D.s); it is exercised as the
    documented boundary, not derived from this run.  SP=$01 is outside the
    contract.
    """
    code = bytearray([
        0x78, 0xD8,                               # SEI; CLD
        0xA9, 0xF8, 0x53, 0x02,                   # MPR1 = work RAM (stack $2100)
        0xA9, 0xFF, 0x53, 0x01,                   # MPR0 = $FF: VDC ports at $0000-$0003
        0xA9, 0x5A, 0xA2, 0x00,                   # A = canary, X = 0
    ])
    loop = len(code)
    code += bytes([
        0x9D, 0x00, 0x20,                         # STA $2000,x (zero page)
        0x9D, 0x00, 0x28,                         # STA $2800,x (outside stack/store)
        0xE8,                                     # INX
        0xD0, 0xF7,                               # BNE loop
        0x9C, 0x00, 0x00,                         # ST0 = 0 (select MAWR)
        0xA9, VDC_R0_INIT & 0xFF, 0x8D, 0x02, 0x00,   # ST1 = MAWR low
        0xA9, VDC_R0_INIT >> 8, 0x8D, 0x03, 0x00,     # ST2 = MAWR high
        0xA9, MPR0_CALL, 0x53, 0x01,              # MPR0 = $03 (must be preserved)
        0xA2, sp, 0x9A,                           # SP = caller value
        0xA9, p_in, 0x48,                         # push requested caller status
        0xA2, x, 0xA0, y, 0xA9, a,                # X/Y/A inputs
        0x28,                                     # PLP: exact caller P
        0x20, entry & 0xFF, entry >> 8,           # JSR real table entry
        0x08, 0x8D, STORE & 0xFF, STORE >> 8,               # PHP; STA output A
        0x68, 0x8D, (STORE + 1) & 0xFF, (STORE + 1) >> 8,   # PLA; STA output P
        0x8E, (STORE + 2) & 0xFF, (STORE + 2) >> 8,         # STX output X
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,         # STY output Y
        0x80, 0xFE,                              # BRA -2
        0x40,                                    # IRQ handler: RTI (see main)
    ])
    assert loop == 14
    handler = reset + len(code) - 1   # the trailing RTI
    halt = handler - 2               # the BRA -2 in front of it
    return bytes(code), halt, handler


def run_probe(probe, rom, cue):
    result = subprocess.run([str(probe), str(rom), str(cue), "1500"], check=True,
                            capture_output=True, text=True, timeout=120)
    rows = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("CAP ")]
    if (len(caps) != 1 or not isinstance(caps[0], dict)
            or caps[0].get("instruction_step") is not True or caps[0].get("cdrom_media") is not True):
        raise ProbeRejected("BLOCKED", "instruction debugger/System Card capability missing")
    if (not all(isinstance(row, dict) for row in rows)
            or [row.get("phase") for row in rows] != ["loaded", "cold", "nonreturning", "warm"]):
        raise ProbeRejected("BLOCKED", "missing real-core observations")
    return rows


WORK_RAM_BYTES = 0x2000                   # the whole 8 KiB work RAM is the preservation contract


def check_work_ram(label, ram):
    """Full 8 KiB work-RAM check outside the transient stack and the output store.

    The observation must be exactly 8 KiB: a short (truncated) or oversized dump is
    rejected, because unobserved bytes must never be reported as unchanged. This is
    a check of the FINAL state (at the halt loop), not a trace of write events: a
    write that stores the value already present, or one undone before the halt, is
    not visible here. It is evidence of the end state only.
    """
    if len(ram) != WORK_RAM_BYTES:
        raise ProbeRejected("RAM_INCOMPLETE",
                            f"{label}: work RAM observation is {len(ram)} bytes, want exactly {WORK_RAM_BYTES}")
    stack = (0x100, 0x200)                 # $2100-$21FF: JSR/PHA/PLP/RTI transients only
    store = (STORE - 0x2000, STORE - 0x1FFC)   # $2200-$2203: the recorded A/P/X/Y
    for offset, value in enumerate(ram):
        if stack[0] <= offset < stack[1] or store[0] <= offset < store[1]:
            continue
        canary = offset < 0x100 or CANARY_BASE - 0x2000 <= offset < CANARY_BASE - 0x1F00
        want = 0x5A if canary else 0x00
        if value != want:
            raise ProbeRejected("RAM_CHANGED",
                                f"{label}: work RAM ${0x2000 + offset:04X}=${value:02X}, want ${want:02X} "
                                f"outside the transient stack/output store")


COLD_KEYS = ("pc", "a", "x", "y", "p", "sp", "mpr", "work_ram_hex",
             "vdc_ar", "vdc_r0", "vdc_cr", "vdc_dcr", "idr", "irr")
LOADED_KEYS = ("mpr", "vdc_cr", "vdc_dcr", "idr", "irr")
# Widths of the values the probe actually prints: PC is a 16-bit register, the CPU
# registers and IDR/IRR are bytes, VDC AR is cast to u8, and the VDC R[] words
# (R0/R5/R15) are u16.  A bool, null, string or out-of-range value is never an
# observation of that register.
BYTE = (0, 0xFF)
WORD = (0, 0xFFFF)
ROW_FIELDS = {
    "cold": (("pc", WORD), ("a", BYTE), ("x", BYTE), ("y", BYTE), ("p", BYTE), ("sp", BYTE),
             ("vdc_ar", BYTE), ("vdc_r0", WORD), ("vdc_cr", WORD), ("vdc_dcr", WORD),
             ("idr", BYTE), ("irr", BYTE)),
    "loaded": (("vdc_cr", WORD), ("vdc_dcr", WORD), ("idr", BYTE), ("irr", BYTE)),
}


def phase_row(rows, phase, label):
    """The named observation, or a classified BLOCKED (never an uncaught StopIteration/KeyError)."""
    for row in rows:
        if isinstance(row, dict) and row.get("phase") == phase:
            return row
    raise ProbeRejected("BLOCKED", f"{label}: probe did not report the {phase} observation")


def require_keys(row, keys, phase, label):
    missing = [key for key in keys if key not in row]
    if missing:
        raise ProbeRejected("BLOCKED",
                            f"{label}: {phase} observation lacks {', '.join(missing)}")


def work_ram_bytes(label, value):
    """Decode the reported work-RAM hex; a malformed observation is RAM_INVALID (FAIL), never PASS."""
    if not isinstance(value, str):
        raise ProbeRejected("RAM_INVALID", f"{label}: work RAM observation is not a hex string")
    try:
        return bytes.fromhex(value)
    except ValueError as error:
        raise ProbeRejected("RAM_INVALID", f"{label}: work RAM observation is not valid hex: {error}") from error


def require_int(row, key, phase, label, low, high):
    """The observed value must be an int (bool is refused) in the register's width."""
    value = row[key]
    if type(value) is not int or not low <= value <= high:
        raise ProbeRejected("OBSERVATION_INVALID",
                            f"{label}: {phase} {key}={value!r} is not an integer in {low:#x}..{high:#x}")
    return value


def require_mpr(row, phase, label):
    """Exactly 8 elements, each a byte: a short/long list or a non-byte element is invalid."""
    mpr = row["mpr"]
    if type(mpr) is not list or len(mpr) != 8:
        raise ProbeRejected("OBSERVATION_INVALID",
                            f"{label}: {phase} MPR is not a list of exactly 8 entries: {mpr!r}")
    for index, value in enumerate(mpr):
        if type(value) is not int or not 0 <= value <= 0xFF:
            raise ProbeRejected("OBSERVATION_INVALID",
                                f"{label}: {phase} MPR[{index}]={value!r} is not a byte")
    return mpr


def require_observation(label, phase, row):
    """Type/range/structure of one row's values; completeness only, no contract judgment."""
    for key, (low, high) in ROW_FIELDS[phase]:
        require_int(row, key, phase, label, low, high)
    return require_mpr(row, phase, label)


def check(label, rows, halt, a, x, y, p_in, sp):
    # 1-2. fetch the required rows and require the fields the judge reads.
    cold = phase_row(rows, "cold", label)
    loaded = phase_row(rows, "loaded", label)
    require_keys(cold, COLD_KEYS, "cold", label)
    require_keys(loaded, LOADED_KEYS, "loaded", label)
    # 3. every value's type/range/structure, per actual probe width.
    require_observation(label, "cold", cold)
    require_observation(label, "loaded", loaded)
    # 4. work-RAM dump format and exact 8 KiB length before any contract judgment.
    ram = work_ram_bytes(label, cold["work_ram_hex"])
    if len(ram) != WORK_RAM_BYTES:
        raise ProbeRejected("RAM_INCOMPLETE",
                            f"{label}: work RAM observation is {len(ram)} bytes, want exactly {WORK_RAM_BYTES}")
    # 5. contract judgment on the now-complete observations.
    if cold["pc"] != halt:
        raise ProbeRejected("HALT_FAILURE",
                            f"{label}: guest did not reach halt ({cold['pc']!r}, want {halt:#06x})")
    if cold["sp"] != sp:
        raise ProbeRejected("STACK_MISMATCH", f"{label}: SP={cold['sp']!r}, want {sp:#04x}")
    if cold["mpr"] != [MPR0_CALL, 0xF8] + loaded["mpr"][2:7] + [0]:
        raise ProbeRejected("MPR_MISMATCH", f"{label}: MPR={cold['mpr']}, want MPR0={MPR0_CALL:#x}, MPR1=$F8, MPR7=0")
    if (cold["idr"], cold["irr"]) != (loaded["idr"], loaded["irr"]):
        raise ProbeRejected("IRQ_REGISTER_CHANGED",
                            f"{label}: IDR/IRR {(cold['idr'], cold['irr'])} != loaded {(loaded['idr'], loaded['irr'])}")
    if cold["vdc_ar"] != 0 or cold["vdc_r0"] != VDC_R0_INIT:
        raise ProbeRejected("VDC_CHANGED",
                            f"{label}: VDC AR={cold['vdc_ar']!r} R0={cold['vdc_r0']!r}, "
                            f"want AR=0 R0={VDC_R0_INIT:#06x}")
    if (cold["vdc_cr"], cold["vdc_dcr"]) != (loaded["vdc_cr"], loaded["vdc_dcr"]):
        raise ProbeRejected("VDC_CHANGED",
                            f"{label}: VDC R5/R15 {(cold['vdc_cr'], cold['vdc_dcr'])} != "
                            f"loaded {(loaded['vdc_cr'], loaded['vdc_dcr'])}")
    check_work_ram(label, ram)
    got = ram[STORE - 0x2000:STORE - 0x1FFC]
    if (got[0], got[2], got[3]) != (a, x, y):
        raise ProbeRejected("REGISTER_MISMATCH",
                            f"{label}: A/X/Y {tuple(got[0:1]) + tuple(got[2:4])} not preserved, want {(a, x, y)}")
    want_p = (p_in | I_BIT) & P_MASK
    if (got[1] & P_MASK) != want_p:
        raise ProbeRejected("I_NOT_SET" if not got[1] & I_BIT else "REGISTER_MISMATCH",
                            f"{label}: P=${got[1]:02X}, want I=1 and every observable bit preserved "
                            f"(B/T excluded, ${want_p:02X})")
    return {"input": {"a": a, "x": x, "y": y, "p": p_in, "sp": sp},
            "observed": {"a": got[0], "p": got[1], "x": got[2], "y": got[3],
                         "sp": cold["sp"], "mpr": cold["mpr"],
                         "vdc_ar": cold["vdc_ar"], "vdc_r0": cold["vdc_r0"],
                         "vdc_cr": cold["vdc_cr"], "vdc_dcr": cold["vdc_dcr"],
                         "idr": cold["idr"], "irr": cold["irr"]}}


# (A, X, Y, P, SP): P covers I clear/set and every other flag bit class.
CASES = (
    (0x12, 0x34, 0x56, 0x00, 0xFF),
    (0x00, 0x00, 0x00, 0x02, 0xFF),
    (0xFF, 0xFF, 0xFF, 0x06, 0xFF),
    (0x5A, 0xA5, 0x00, 0x20, 0xFF),
    (0xA5, 0x5A, 0xFF, 0xB0, 0xFF),
    (0x00, 0xFF, 0x7F, 0xFB, 0xFF),
    (0xCD, 0x42, 0x81, 0xCD, 0xFF),
    (0x34, 0x12, 0x5A, 0x42, 0xFF),
    (0x12, 0x34, 0x56, 0x00, 0x02),   # SP=$02: contract lower bound
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = entry_address(SLOT)
    if data[3 * SLOT] != 0x4C:
        raise ValueError(f"slot ${SLOT:02X} is not a JMP table entry")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core EX_IRQOFF $2D mask contract, not System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "cases": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-irqoff-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for index, (a, x, y, p_in, sp) in enumerate(CASES):
            code, halt, handler = guest(reset, entry, a, x, y, p_in, sp)
            variant = bytearray(data)
            variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
            # Vectors point at the reset code in this DEV ROM, so an IRQ taken in the
            # one-instruction window where the caller asked for I=0 would restart the
            # guest.  Point IRQ1/IRQ2/timer at the RTI handler instead.
            for vector in (0x1FF6, 0x1FF8, 0x1FFA):
                variant[vector:vector + 2] = handler.to_bytes(2, "little")
            rom = folder / f"irqoff-{index}.pce"
            rom.write_bytes(variant)
            evidence["cases"].append(check(f"irqoff-{index}-p{p_in:02x}-sp{sp:02x}",
                                           run_probe(probe, rom, cue), halt, a, x, y, p_in, sp))
        # Falsifiability: SEI -> CLI in the real slot $2D body must be observed as I=0.
        body = (data[3 * SLOT + 1] | data[3 * SLOT + 2] << 8) - 0xE000
        if data[body:body + 2] != bytes([0x78, 0x60]):
            raise ValueError("slot $2D body is not the expected SEI/RTS")
        mutant = bytearray(data)
        mutant[body] = 0x58  # CLI
        code, halt, handler = guest(reset, entry, 0x12, 0x34, 0x56, I_BIT, 0xFF)
        variant = bytearray(mutant)
        variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
        for vector in (0x1FF6, 0x1FF8, 0x1FFA):
            variant[vector:vector + 2] = handler.to_bytes(2, "little")
        rom = folder / "irqoff-mutant-cli.pce"
        rom.write_bytes(variant)
        try:
            check("mutant-cli", run_probe(probe, rom, cue), halt, 0x12, 0x34, 0x56, I_BIT, 0xFF)
        except ProbeRejected as error:
            if error.reason != "I_NOT_SET":
                raise ValueError(f"mutant CLI rejected for the wrong reason: {error.reason}: {error}")
            evidence["negative_cases"].append({"case": "sei_to_cli", "rejected_by": error.reason})
        else:
            raise ValueError("mutant CLI unexpectedly passed")
    (args.rom.parent / "geargrafx-dev-ex-irqoff-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"PASS real Geargrafx DEV ROM: EX_IRQOFF $2D {len(evidence['cases'])} cases "
          f"(I set; A/X/Y/SP/MPRs preserved; exposed VDC R0/AR/R5/R15, IDR/IRR and work RAM "
          f"outside the stack unchanged; P bits B/T not observable); "
          f"{len(evidence['negative_cases'])} mutant rejected")


if __name__ == "__main__":
    try:
        main()
    except ProbeRejected as error:
        if error.reason == "BLOCKED":
            print(f"DEV EX_IRQOFF integration BLOCKED: {error}", file=sys.stderr)
            raise SystemExit(BLOCKED_EXIT) from error
        print(f"DEV EX_IRQOFF integration FAIL: {error.reason}: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        blocked = getattr(error, "reason", None) == "BLOCKED" or str(error).startswith("BLOCKED:")
        print(f"DEV EX_IRQOFF integration {'BLOCKED' if blocked else 'FAIL'}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if blocked else 1) from error
