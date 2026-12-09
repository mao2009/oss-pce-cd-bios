"""Real Geargrafx run of the DEV EX_SCRSIZ entry (slot $23, candidate $E069).

DEV_EXPERIMENTAL, project-own contract -- NOT the reference System Card EX_SCRSIZ ABI.
Genuine ABI is UNKNOWN/UNVERIFIED. release_eligible: false.

DEV contract (src/overrides/slot_23.s): writes VDC MWR (R09) low byte from A through
the MPR0 I/O window, writes high byte $00, leaves AR at 9, preserves A/X/Y/P/MPR0,
balances the stack and touches no work RAM.

Each case pre-loads MWR with a value different from the expected low byte and leaves
AR at 0, so "MWR low written" and "AR ends at 9" are load-bearing for every case.
Cases cover the value boundaries ($00/$7F/$80/$FF), an ignored high input byte, and
the documented stack lower bound SP=$07 (5 routine pushes + 2 JSR bytes reaches
$2101, still inside the $2100-$21FF stack page; SP=$06 would wrap). The DEV contract
has no reject path (the VDC write is unconditional), so the negative side is carried
by mutants rather than by an error return.

Mutants edit instructions inside the linked slot $23 body only and must each be
rejected by the same judge for the expected reason. This proves real VDC register
processing on pinned Geargrafx, not ABI compatibility.

Run: TOOLS_DIR=... python3 tests/integration/geargrafx_dev_scrsiz.py \\
       --rom build/<mode>/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core. Missing tools exit 3 (BLOCKED).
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
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x23
STORE = 0x2200
SENTINEL = 0x2300
SENTINEL_LEN = 16
P_MASK = 0xCF  # PHP always pushes B (bit 4) and bit 5; both are not stored CPU flags.

# (reg_lo, reg_hi, initial MWR low, caller SP)
CASES = [
    (0x00, 0x00, 0xA5, 0xFF),  # minimum value must clear a non-zero initial MWR
    (0x01, 0xFF, 0x00, 0xFF),
    (0x34, 0x12, 0xA5, 0xFF),
    (0x7F, 0x80, 0x00, 0xFF),  # bit-7 boundary of the low byte
    (0x80, 0x7F, 0xFF, 0xFF),
    (0xFF, 0xFF, 0x00, 0xFF),  # maximum value; high input byte is ignored
    (0x34, 0x12, 0xA5, 0x08),  # stack boundary + 1
    (0x34, 0x12, 0xA5, 0x07),  # stack lower bound: deepest write is $2101, no wrap
]

# (name, anchor, patch, case, expected reason)
MUTANTS = [
    ("wrong_register_selected", bytes([0xA9, 0x09, 0x8D, 0x00, 0x00]),
     bytes([0xA9, 0x08, 0x8D, 0x00, 0x00]), (0x34, 0x12, 0xA5, 0xFF), "AR_MISMATCH"),
    ("low_write_nopped", bytes([0x8D, 0x02, 0x00]), bytes([0xEA, 0xEA, 0xEA]),
     (0x34, 0x12, 0xA5, 0xFF), "MWR_MISMATCH"),
    ("high_write_stomps_low", bytes([0x9C, 0x03, 0x00]), bytes([0x9C, 0x02, 0x00]),
     (0x34, 0x12, 0xA5, 0xFF), "MWR_MISMATCH"),
    ("mpr0_not_restored", bytes([0x98, 0x53, 0x01]), bytes([0x98, 0xEA, 0xEA]),
     (0x34, 0x12, 0xA5, 0xFF), "MPR_MISMATCH"),
]


class ContractViolation(ValueError):
    """The observation violates the DEV EX_SCRSIZ contract (reason generated at the failing check)."""

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def slot_body_window(data, slot, rom_dir):
    """File-offset window of exactly the api_slot_XX body, from link symbols.

    Start = the slot's JMP target; End = the lowest api_slot_* symbol above it
    (the next linked override body), read from dev.lbl written by tools/build_rom.py.
    No fixed post-body length is assumed.
    """
    start = data[3 * slot + 1] | data[3 * slot + 2] << 8
    lbl = rom_dir / "dev.lbl"
    symbols = {}
    for address, name in re.findall(r'^al ([0-9A-Fa-f]{6}) \.(api_slot_[0-9A-Fa-f]{2})$',
                                   lbl.read_text(encoding="utf-8"), re.M):
        value = int(address, 16)
        if name in symbols and symbols[name] != value:
            raise ValueError(f"contradictory link symbol {name}")
        symbols[name] = value
    if symbols.get(f"api_slot_{slot:02X}") != start:
        raise ValueError(f"link symbols disagree with the slot ${slot:02X} table entry")
    ends = sorted(addr for addr in symbols.values() if addr > start)
    if not ends:
        raise ValueError(f"no link symbol above the slot ${slot:02X} body: body end underivable")
    return start - 0xE000, ends[0] - 0xE000


def compile_probe(folder):
    return api.compile_probe(folder, source_name="geargrafx_dev_scrsiz_probe.cpp",
                             target_name="geargrafx-dev-scrsiz-probe")


def run_probe(probe, rom, cue, lo, hi, init, sp, steps=2048):
    result = subprocess.run([str(probe), str(rom), str(cue), str(steps), str(lo), str(hi), str(init), str(sp)],
                            capture_output=True, text=True, timeout=120, check=True)
    for line in result.stdout.splitlines():
        if line.startswith("RESULT "):
            return json.loads(line[7:])
    raise ValueError("no RESULT line\n" + result.stderr)


def judge(case, res):
    """Check one observation against the DEV contract. Raises ContractViolation with a reason."""
    lo, hi, init, sp = case
    label = f"lo={lo:02X} hi={hi:02X} init={init:02X} sp={sp:02X}"
    if init == lo:
        raise ContractViolation("CASE_CONSTRUCTION", f"{label}: initial MWR equals expected; no-op undetectable")
    if res["pc"] != res["halt"]:
        raise ContractViolation("HALT_FAILURE", f"{label}: guest did not halt (pc ${res['pc']:04X}, want ${res['halt']:04X})")
    if res["vdc_ar"] != 9:
        raise ContractViolation("AR_MISMATCH", f"{label}: VDC AR={res['vdc_ar']}, want 9 (MWR left selected)")
    if res["vdc_r9"] != lo:
        raise ContractViolation("MWR_MISMATCH", f"{label}: VDC R9={res['vdc_r9']:#06x}, want {lo:#04x}")
    if res["a"] != lo or res["x"] != hi or res["y"] != 0xA5:
        raise ContractViolation("REGISTER_MISMATCH",
                                f"{label}: A/X/Y={res['a']:02X}/{res['x']:02X}/{res['y']:02X}, want {lo:02X}/{hi:02X}/A5")
    want_p = (res["p_pre"] & 0x7D) | (0x80 if lo & 0x80 else 0) | (0x02 if lo == 0 else 0)
    if (res["p"] & P_MASK) != (want_p & P_MASK):
        raise ContractViolation("FLAGS_MISMATCH",
                                f"{label}: P=${res['p']:02X}, want entry P ${want_p:02X} preserved")
    if res["sp_stored"] != sp or res["sp"] != sp:
        raise ContractViolation("STACK_MISMATCH",
                                f"{label}: SP stored={res['sp_stored']:02X} halt={res['sp']:02X}, want {sp:02X}")
    if res["mpr"][0] != 0xF8 or res["mpr"][1] != 0xF8 or res["mpr"][7] != 0 or res["mpr0_stored"] != 0xF8:
        raise ContractViolation("MPR_MISMATCH",
                                f"{label}: MPR={res['mpr']} MPR0 stored={res['mpr0_stored']:02X}, "
                                "want MPR0/MPR1=$F8, MPR7=$00")
    want_sentinel = [i ^ 0xA5 for i in range(SENTINEL_LEN)]
    if res["sentinel"] != want_sentinel:
        raise ContractViolation("RAM_CHANGED",
                                f"{label}: work RAM sentinel ${SENTINEL:04X} changed "
                                f"({res['sentinel']}, want {want_sentinel})")
    return {"case": label, "a": res["a"], "x": res["x"], "y": res["y"], "p": res["p"],
            "p_pre": res["p_pre"], "sp": res["sp"], "mpr": res["mpr"],
            "vdc_ar": res["vdc_ar"], "vdc_r9": res["vdc_r9"]}


def one_case(probe, data, folder, cue, reset, entry, lo, hi, init, sp):
    rom = folder / f"scrsiz-{hi:02x}{lo:02x}-init{init:02x}-sp{sp:02x}.pce"
    rom.write_bytes(data)
    return judge((lo, hi, init, sp), run_probe(probe, rom, cue, lo, hi, init, sp))


def build_mutant(data, window, name, anchor, patch):
    """Patch exactly one unique instruction anchor inside the linked slot body."""
    if len(anchor) != len(patch):
        raise ValueError(f"mutant {name}: replacement length mismatch")
    at = data.find(anchor, *window)
    if at < 0 or data.find(anchor, at + 1, window[1]) >= 0:
        raise ValueError(f"mutant {name}: anchor {anchor.hex()} not unique in the slot ${SLOT:02X} body")
    mutant = bytearray(data)
    mutant[at:at + len(anchor)] = patch
    changed = [i for i, (a, b) in enumerate(zip(data, mutant)) if a != b]
    if any(i not in range(at, at + len(anchor)) for i in changed):
        raise ValueError(f"mutant {name}: bytes outside the anchor changed")
    return bytes(mutant)


def expect_rejected(probe, mutant, folder, cue, case, expected_reason):
    """The mutant must be rejected by judge() for exactly expected_reason (not another failure)."""
    lo, hi, init, sp = case
    rom = folder / f"mut-{hi:02x}{lo:02x}.pce"
    rom.write_bytes(mutant)
    try:
        judge(case, run_probe(probe, rom, cue, lo, hi, init, sp))
    except ContractViolation as error:
        if error.reason != expected_reason:
            raise ValueError(f"mutant rejected for the wrong reason: got {error.reason!r}, "
                             f"want {expected_reason!r} ({error})") from error
        return {"reason": error.reason, "detail": str(error)}
    raise ValueError("mutant unexpectedly passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = 0xE000 + 3 * SLOT
    if data[3 * SLOT] != 0x4C:
        raise ValueError(f"slot ${SLOT:02X} is not a JMP table entry")
    window = slot_body_window(data, SLOT, args.rom.parent)
    evidence = {"scope": "DEV ROM real-core EX_SCRSIZ, not System Card ABI compatibility",
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "slot_body": [f"{window[0]:#x}", f"{window[1]:#x}"],
                "cases": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-scrsiz-") as tmp:
        folder = Path(tmp)
        (folder / "d.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "d.cue"
        cue.write_text('FILE "d.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        probe = compile_probe(folder)
        for lo, hi, init, sp in CASES:
            evidence["cases"].append(one_case(probe, data, folder, cue, reset, entry, lo, hi, init, sp))
        for name, anchor, patch, case, expected_reason in MUTANTS:
            if case not in CASES:
                raise ValueError(f"mutant {name}: case {case} is not a positive case")
            mutant = build_mutant(data, window, name, anchor, patch)
            rejected = expect_rejected(probe, mutant, folder, cue, case, expected_reason)
            evidence["negative_cases"].append({"case": name, "mutant_rom_sha256": hashlib.sha256(mutant).hexdigest(),
                                               "expected_reason": expected_reason, "rejected_by": rejected})
    (args.rom.parent / "geargrafx-dev-scrsiz-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"PASS real Geargrafx DEV ROM: EX_SCRSIZ ${SLOT:02X} {len(evidence['cases'])} cases "
          f"(value boundaries + SP=$07 stack boundary), MWR initialised differently so the write is "
          f"load-bearing; {len(evidence['negative_cases'])} mutants rejected for the expected reason")


if __name__ == "__main__":
    try:
        main()
    except ContractViolation as error:
        print(f"DEV EX_SCRSIZ integration FAIL: {error.reason}: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_SCRSIZ integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
