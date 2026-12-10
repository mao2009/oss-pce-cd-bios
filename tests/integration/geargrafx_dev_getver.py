"""Real Geargrafx functional verification of the DEV EX_GETVER entry (slot $1E).

Contract basis (project-own DEV contract, NOT the reference System Card ABI):
  * src/overrides/slot_1E.s: X = major version (3), Y = minor version (0), A preserved,
    plain RTS, balanced stack.
  * docs/ex-getver-genuine-abi-measurement-plan.md, the "DEV contract (project-only)" row.
  * docs/abi2-getver-observation.md: the observation-record contract; ABI VERIFIED stays 0.

Why this API: EX_BGON $2E already has full functional real-core coverage (positive CR cases,
the SP boundary, a defined reject case and six mutants), so it is not repeated here. Every
implemented slot has some real-core evidence, so there is no API left with host/static
evidence only; $1E is the non-reserved one whose real-core evidence (geargrafx_api.py,
dev_getver_multi_input.py, test_getver_observation_real_core.py) has no load-bearing mutant,
no caller stack boundary and no completeness check of the probe records. This test adds
exactly those layers and does not repeat the 96-case multi-input matrix.

Class: FUNCTIONAL DEV contract with PRESERVATION assertions and MUTATION controls.
  * functional: X=3 and Y=0 whatever the caller X/Y were.
  * preservation: A, the caller carry, I/D (P bits), SP, MPR1/MPR7, and work RAM outside
    the 4-byte result area.
  * the $1E contract has no in-band rejection (no branch in slot_1E.s). The negative side is
    therefore carried by (a) the entry-artifact rejection (a table entry that is not a JMP to
    the linked api_slot_1E body) and (b) ROM mutants that must be rejected with a constrained
    reason. Caller SP=$01 is out of contract (the JSR return address wraps out of the stack
    page) and is NOT executed or claimed.

End state vs transient: only the halted end state is judged. Stack bytes written during the
call, mid-call PC/register state, V/T/B flags, cycle counts and IRQ/NMI behaviour are not
observed. The pinned Geargrafx is an emulator: this is not physical-hardware proof.

Run: python3 tests/integration/geargrafx_dev_getver.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (TOOLS_DIR). Missing tools exit 3 (BLOCKED).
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
from environment import DEPENDENCIES  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
from dev_getver_multi_input import STORE, guest as getver_guest  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x1E
EXPECTED_X = 3
EXPECTED_Y = 0
# Asserted P bits: C(0), Z(1), I(2), D(3), N(7). B(4) is not a stored flag; T(5) and V(6) are recorded only.
P_ASSERTED = 0x8F
# Z=1 and N=0 from LDY #0, I=1/D=0 from the caller's SEI/CLD; C is the caller's carry (LDX/LDY/RTS keep it).
P_FIXED = 0x06
PHASES = ("cold", "warm")
# The linked slot $1E body: LDX #3; LDY #0; RTS. Checked before mutating, so a layout change fails loudly.
BODY_SHAPE = bytes((0xA2, EXPECTED_X, 0xA0, EXPECTED_Y, 0x60))

# Constrained reason codes: a rejection is only counted for the reason the check exists for.
HALT_NOT_REACHED = "HALT_NOT_REACHED"
SP_NOT_BALANCED = "SP_NOT_BALANCED"
MPR_CHANGED = "MPR_CHANGED"
A_NOT_PRESERVED = "A_NOT_PRESERVED"
XY_CONTRACT = "XY_CONTRACT"
P_BITS = "P_BITS"
RAM_CHANGED = "RAM_CHANGED"
ENTRY_NOT_JMP = "ENTRY_NOT_JMP"
ENTRY_OUTSIDE_WINDOW = "ENTRY_OUTSIDE_WINDOW"
ENTRY_WRONG_TARGET = "ENTRY_WRONG_TARGET"
ENTRY_SYMBOL_MISSING = "ENTRY_SYMBOL_MISSING"
ENTRY_SYMBOL_CONTRADICTION = "ENTRY_SYMBOL_CONTRADICTION"

# (label, caller A, caller X/Y, caller SP, caller carry). The last case is the caller stack boundary:
# SP=$02 -> the JSR return address is written at $2101/$2100 and SP ends at $00, the deepest legal use
# without wrapping the stack page. SP=$01 would wrap (out of contract, not run).
CASES = (
    ("a00", 0x00, (0x22, 0x33), 0xFF, 0),
    ("a11", 0x11, (0x22, 0x33), 0xFF, 0),
    ("a7f-carry", 0x7F, (0x00, 0xFF), 0xFF, 1),
    ("a80-xy-00ff", 0x80, (0x00, 0xFF), 0x80, 0),
    ("aff-xy-ffff", 0xFF, (0xFF, 0xFF), 0xFF, 0),
    ("sp02-boundary", 0x55, (0xAA, 0x55), 0x02, 1),
)
MUTANT_CASE = (0x11, (0x22, 0x33), 0xFF, 0)
# (name, offset in the body, original bytes, mutated bytes, the only reason that counts as a rejection).
# major_version: LDX #3 -> LDX #4. a_clobber: LDY #0 -> LDA #0 (same length, A destroyed, Y not loaded).
MUTANTS = (
    ("major_version", 0, bytes((0xA2, EXPECTED_X)), bytes((0xA2, EXPECTED_X + 1)), XY_CONTRACT),
    ("a_clobber", 2, bytes((0xA0, EXPECTED_Y)), bytes((0xA9, 0x00)), A_NOT_PRESERVED),
)


class RecordIncomplete(ValueError):
    """A probe record that cannot be judged (missing, malformed or out of range): fail closed, never PASS."""


class ContractViolation(ValueError):
    """An observed state that contradicts the contract, carrying a stable reason code."""

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(f"{reason}: {detail}")


class EntryRejected(ValueError):
    """The slot $1E table entry is not a JMP to the linked api_slot_1E body."""

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(f"{reason}: {detail}")


def require_int(value, label, low, high):
    """An integer observation (bool is refused) in low..high."""
    if type(value) is not int or not low <= value <= high:
        raise RecordIncomplete(f"{label} must be an integer in {low:#x}..{high:#x}, got {value!r}")
    return value


def require_row(row, label):
    """Completeness of one probe record BEFORE any judgment: every judged field must exist with the
    right type, range and length. An incomplete record is an error, never a contract mismatch."""
    if type(row) is not dict:
        raise RecordIncomplete(f"{label}: record is not an object: {row!r}")
    if row.get("phase") not in ("loaded", "cold", "nonreturning", "warm"):
        raise RecordIncomplete(f"{label}: unknown phase {row.get('phase')!r}")
    for key, high in (("pc", 0xFFFF), ("sp", 0xFF), ("a", 0xFF), ("x", 0xFF), ("y", 0xFF), ("p", 0xFF)):
        require_int(row.get(key), f"{label}.{key}", 0, high)
    mpr = row.get("mpr")
    if type(mpr) is not list or len(mpr) != 8:
        raise RecordIncomplete(f"{label}: mpr is not a list of 8 bytes: {mpr!r}")
    for index, value in enumerate(mpr):
        require_int(value, f"{label}.mpr[{index}]", 0, 0xFF)
    ram = row.get("work_ram_0200_hex")
    if type(ram) is not str or len(ram) != 128 or re.fullmatch(r"[0-9a-f]{128}", ram) is None:
        raise RecordIncomplete(f"{label}: work_ram_0200_hex is not 64 bytes of lowercase hex: {ram!r}")
    return row


def linked_symbols(lbl_text):
    """api_slot_XX -> address from dev.lbl, refusing a contradictory duplicate."""
    symbols = {}
    for address, name in re.findall(r"^al ([0-9A-Fa-f]{6}) \.(\w+)$", lbl_text, re.M):
        value = int(address, 16)
        if symbols.setdefault(name, value) != value:
            raise EntryRejected(ENTRY_SYMBOL_CONTRADICTION, f"{name} has two addresses")
    return symbols


def resolve_entry(data, symbols):
    """The real DEV table entry: a 3-byte JMP at $E000 + 3*slot into the linked api_slot_1E body."""
    table = 3 * SLOT
    if data[table] != 0x4C:
        raise EntryRejected(ENTRY_NOT_JMP, f"slot ${SLOT:02X} table opcode is ${data[table]:02X}, not $4C")
    target = data[table + 1] | data[table + 2] << 8
    if not 0xE000 <= target < 0xFFF6:
        raise EntryRejected(ENTRY_OUTSIDE_WINDOW, f"slot ${SLOT:02X} target ${target:04X} is outside the DEV window")
    body = symbols.get(f"api_slot_{SLOT:02X}")
    if body is None:
        raise EntryRejected(ENTRY_SYMBOL_MISSING, f"dev.lbl has no api_slot_{SLOT:02X}")
    if target != body:
        raise EntryRejected(ENTRY_WRONG_TARGET, f"slot ${SLOT:02X} JMP target ${target:04X} != linked body ${body:04X}")
    return table, body


def judge(label, rows, halt, a_in, sp, carry, baseline_ram):
    """Judge the cold and warm end states against the contract, in this fixed order: halt reached,
    SP balanced, MPR1/MPR7 unchanged, A preserved, X/Y contract, asserted P bits, RAM outside the
    result area unchanged. Returns the recorded P. Raises ContractViolation with a reason code."""
    p_recorded = None
    for phase in PHASES:
        row = next((r for r in rows if r.get("phase") == phase), None)
        if row is None:
            raise RecordIncomplete(f"{label}: no {phase} observation")
        require_row(row, f"{label}/{phase}")
        ram = bytes.fromhex(row["work_ram_0200_hex"])
        stored_a, p, stored_x, stored_y = ram[0], ram[1], ram[2], ram[3]
        if row["pc"] != halt:
            raise ContractViolation(HALT_NOT_REACHED, f"{label}/{phase}: pc ${row['pc']:04X}, halt ${halt:04X}")
        if row["sp"] != sp:
            raise ContractViolation(SP_NOT_BALANCED, f"{label}/{phase}: SP ${row['sp']:02X}, caller ${sp:02X}")
        if row["mpr"][1] != 0xF8 or row["mpr"][7] != 0:
            raise ContractViolation(MPR_CHANGED, f"{label}/{phase}: MPR0-7 {row['mpr']}")
        if stored_a != a_in:
            raise ContractViolation(A_NOT_PRESERVED, f"{label}/{phase}: A ${stored_a:02X}, caller ${a_in:02X}")
        if (stored_x, stored_y) != (EXPECTED_X, EXPECTED_Y):
            raise ContractViolation(XY_CONTRACT, f"{label}/{phase}: X/Y (${stored_x:02X},${stored_y:02X}), "
                                                 f"contract (${EXPECTED_X:02X},${EXPECTED_Y:02X})")
        if p & P_ASSERTED != P_FIXED | carry:
            raise ContractViolation(P_BITS, f"{label}/{phase}: P ${p:02X} on mask ${P_ASSERTED:02X}, "
                                            f"expected ${P_FIXED | carry:02X}")
        if ram[4:] != baseline_ram[4:]:
            changed = [f"${STORE + 4 + i:04X}" for i, (was, now) in enumerate(zip(baseline_ram[4:], ram[4:]))
                       if was != now]
            raise ContractViolation(RAM_CHANGED, f"{label}/{phase}: work RAM written outside the result "
                                                 f"area at {changed}")
        p_recorded = p
    return p_recorded


def execute(probe, rom_bytes, folder, cue, label):
    """Run one ROM image on the pinned core and return (rows, loaded-phase RAM baseline)."""
    rom = folder / f"{label}.pce"
    rom.write_bytes(rom_bytes)
    rows = dev.run_probe(probe, rom.resolve(), cue)
    loaded = next((r for r in rows if r.get("phase") == "loaded"), None)
    if loaded is None:
        raise RecordIncomplete(f"{label}: no loaded observation to use as the RAM baseline")
    require_row(loaded, f"{label}/loaded")
    return rows, bytes.fromhex(loaded["work_ram_0200_hex"])


def run_case(probe, data, folder, cue, reset, entry, label, a_in, xy, sp, carry):
    """One real-core run through the DEV table entry. Returns the recorded case."""
    x_in, y_in = xy
    code, halt = getver_guest(reset, entry, a_in, x_in, y_in, sp, carry)
    variant = bytearray(data)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rows, baseline = execute(probe, bytes(variant), folder, cue, label)
    p_recorded = judge(label, rows, halt, a_in, sp, carry, baseline)
    return {"label": label, "a_in": a_in, "x_in": x_in, "y_in": y_in, "sp": sp, "carry_in": carry,
            "halt": f"${halt:04X}", "p_recorded": p_recorded,
            "executed_rom_sha256": hashlib.sha256(bytes(variant)).hexdigest()}


def self_check_record_validator():
    """The completeness validator must reject malformed records, not just accept good ones."""
    good = {"phase": "cold", "pc": 0x1234, "sp": 0xFF, "a": 0x11, "x": 0x22, "y": 0x33, "p": 0x06,
            "mpr": [0] * 8, "work_ram_0200_hex": "00" * 64}
    require_row(dict(good), "self-check/good")
    forged = [("a-bool", {**good, "a": True}), ("mpr-length", {**good, "mpr": [0] * 7}),
              ("pc-range", {**good, "pc": 0x10000}), ("ram-short", {**good, "work_ram_0200_hex": "00"}),
              ("ram-upper-hex", {**good, "work_ram_0200_hex": "0A" * 64}),
              ("phase", {**good, "phase": "guess"}), ("missing-y", {k: v for k, v in good.items() if k != "y"})]
    rejected = []
    for name, row in forged:
        try:
            require_row(row, f"self-check/{name}")
        except RecordIncomplete as error:
            rejected.append({"case": name, "reason": str(error)})
        else:
            raise ValueError(f"forged record {name} was accepted by the completeness validator")
    return rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")  # the executed artifact is a trusted DEV ROM
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    symbols = linked_symbols((args.rom.parent / "dev.lbl").read_text(encoding="utf-8"))
    table, body = resolve_entry(data, symbols)
    if data[body - 0xE000:body - 0xE000 + len(BODY_SHAPE)] != BODY_SHAPE:
        raise ValueError(f"slot ${SLOT:02X} body is not the documented LDX#{EXPECTED_X};LDY#{EXPECTED_Y};RTS shape: "
                         f"{data[body - 0xE000:body - 0xE000 + len(BODY_SHAPE)].hex()}")
    entry = 0xE000 + table
    # Defined rejection/error case: the entry artifact itself. $1E has no in-band error return, so the
    # negative side of the artifact contract is a table entry that is not a JMP to the linked body.
    entry_rejections = []
    for name, mutate, expected in (
            ("not-jmp", lambda rom: rom.__setitem__(table, 0xEA), ENTRY_NOT_JMP),
            ("outside-window", lambda rom: rom.__setitem__(slice(table + 1, table + 3), b"\x00\x10"),
             ENTRY_OUTSIDE_WINDOW),
            ("wrong-target", lambda rom: rom.__setitem__(slice(table + 1, table + 3),
                                                         bytes((0x96, 0xE1))), ENTRY_WRONG_TARGET)):
        forged = bytearray(data)
        mutate(forged)
        try:
            resolve_entry(bytes(forged), symbols)
        except EntryRejected as error:
            if error.reason != expected:
                raise ValueError(f"forged entry {name} was rejected for {error.reason}, expected {expected}") from error
            entry_rejections.append({"case": name, "reason": error.reason})
        else:
            raise ValueError(f"forged entry {name} was accepted")
    record_rejections = self_check_record_validator()
    probe = api.compile_probe(args.rom.parent)
    evidence = {
        "scope": "DEV ROM real-core run of the project-own EX_GETVER entry; NOT System Card ABI compatibility",
        "api": {"slot": f"${SLOT:02X}", "name": "EX_GETVER", "entry": f"${entry:04X}", "body": f"${body:04X}",
                "class": "FUNCTIONAL DEV contract + PRESERVATION + MUTATION controls"},
        "contract_basis": ["src/overrides/slot_1E.s", "docs/ex-getver-genuine-abi-measurement-plan.md",
                           "docs/abi2-getver-observation.md"],
        "rom_sha256": hashlib.sha256(data).hexdigest(),
        "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
        "probe": {"source": "geargrafx_api_probe.cpp", "instruction_step": True},
        "compared": ["A", "X", "Y", "P bits C/Z/I/D/N", "SP", "MPR1", "MPR7", "work RAM $2204-$223F"],
        "recorded_not_asserted": ["V", "T", "B", "cycle counts", "IRR/IDR", "full MPR snapshot"],
        "cases": [], "negative_cases": [], "entry_rejections": entry_rejections,
        "record_validator_rejections": record_rejections,
        "unverified": ["reference System Card EX_GETVER ABI (caller arguments, genuine return values, "
                       "preserved registers, error/sync semantics): UNVERIFIED",
                       "physical hardware behaviour (pinned Geargrafx emulator only)",
                       "mid-call/transient state and stack contents during the call",
                       "caller SP below $02 (out of contract: the JSR return address wraps the stack page); not run",
                       "caller D=1 (the guest always CLDs)", "IRQ/NMI behaviour and cycle counts", "other slots"],
    }
    with tempfile.TemporaryDirectory(prefix="pce-dev-getver-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for label, a_in, xy, sp, carry in CASES:
            evidence["cases"].append(run_case(probe, data, folder, cue, reset, entry, label, a_in, xy, sp, carry))
        a_in, xy, sp, carry = MUTANT_CASE
        x_in, y_in = xy
        code, halt = getver_guest(reset, entry, a_in, x_in, y_in, sp, carry)
        variant = bytearray(data)
        variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
        for name, offset, original, mutated, expected in MUTANTS:
            at = body - 0xE000 + offset
            if variant[at:at + len(original)] != original:
                raise ValueError(f"mutant {name}: anchor {original.hex()} not found at ${body + offset:04X}")
            mutant = bytearray(variant)
            mutant[at:at + len(mutated)] = mutated
            changed = [i for i in range(len(mutant)) if mutant[i] != variant[i]]
            expected_changes = [at + i for i, (was, now) in enumerate(zip(original, mutated)) if was != now]
            if changed != expected_changes:
                raise ValueError(f"mutant {name} changed offsets {changed}, expected {expected_changes}")
            rows, baseline = execute(probe, bytes(mutant), folder, cue, f"mut-{name}")
            try:
                judge(f"mut-{name}", rows, halt, a_in, sp, carry, baseline)
            except ContractViolation as error:
                if error.reason != expected:
                    raise ValueError(f"mutant {name} was rejected for {error.reason}, expected {expected}") from error
                evidence["negative_cases"].append({"case": name, "kind": "rom_mutant", "reason": error.reason,
                                                   "executed_rom_sha256": hashlib.sha256(bytes(mutant)).hexdigest()})
            else:
                raise ValueError(f"mutant {name} passed all checks (not detected)")
    (args.rom.parent / "geargrafx-dev-getver-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    total_mutants = len(MUTANTS)
    print(f"PASS real Geargrafx DEV ROM: EX_GETVER slot ${SLOT:02X} entry ${entry:04X} -> body ${body:04X}: "
          f"{len(evidence['cases'])} contract cases (cold+warm; X=3, Y=0, A, carry, I/D, SP, MPR1/MPR7, "
          f"RAM outside the result area), {len(evidence['negative_cases'])}/{total_mutants} mutants rejected "
          f"for their constrained reason, {len(entry_rejections)}/{len(entry_rejections)} forged entries and "
          f"{len(record_rejections)} forged records rejected before judgment")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_GETVER integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
