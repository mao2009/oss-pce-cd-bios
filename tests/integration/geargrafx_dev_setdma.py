"""Real Geargrafx E2E test for the project-own EX_SETDMA slot $3B contract (Issue #69).

The host test tests/host/test_069_ex_setdma_dev.py checks a Python model and the
assembly shape only; it never executes slot $3B.  This test executes the real DEV
ROM API table entry (the 3-byte JMP at $E000 + 3*$3B) on the pinned Geargrafx core
and observes the CPU/VDC/work-RAM state at the guest halt.

Class: FUNCTIONAL DEV contract (DESR program + range reject) judged from final
endpoint state with PRESERVATION assertions.
  * observed endpoints: VDC AR (selected register), DESR (R$11), R0/MAWR,
    R5/CR, R6/RCR and R15/DCR at the guest halt.  ok path expects DESR = X:A
    and AR = $11; reject path expects AR = 0 (MAWR left selected) and DESR
    unchanged, with C=1.
  * MARR (R$1) is not compared: the shared probe on this branch does not
    expose it.
  * SOUR (R$10), LENR (R$12) and DVSSR (R$13) are unobserved: the probe does
    not expose them.
  * endpoint invariance is NOT proof of no I/O access: it cannot see a
    transient VDC write that is later overwritten or restored, and it says
    nothing about a DMA transfer (the contract starts none, but the judge
    cannot observe that).
  * preservation: A/X/Y, SP, MPR0/MPR1/MPR2-7 and work RAM are checked at the
    halt, excluding exactly $2100-$21FF (stack), $2200-$2203 (output store)
    and $2300-$2301 (MPR mark).
  * wiring: the call target is the table JMP, not api_slot_3B directly, so the
    table entry is exercised too.
  * scaffold: the guest, the probe invocation and the dump are test-only.

MARR/R1, SOUR/LENR/DVSSR are not exposed by the pinned probe, so no claim is
made about them (the host test covers the assembly shape; this run covers what
is observable).  This is real-core evidence for this project's DEV contract only,
NOT for the proprietary System Card EX_SETDMA ABI, which stays UNKNOWN/VERIFIED
neither way.  No ./rom or commercial media is used: synthetic zero-filled
MODE1/2352 disc.

Run: python3 tests/integration/geargrafx_dev_setdma.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Missing pinned tools are BLOCKED (exit 3); a missing observable is never PASS.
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
SLOT = 0x3B
DESR = 0x11
STORE = 0x2200          # recorded A/P/X/Y after the call
MARK = 0x2300           # MPR0/MPR1 captured immediately before the call
STEPS = 512
P_MASK = 0xCF           # B and T/bit5 are not observable as flags on the pinned core; both excluded.
P_INPUT = 0xCD          # N,V,D,I,C set: V/D/I must survive, N/Z come from CPX, C ends clear on ok.
P_INPUT_ZV = 0x42       # V and Z set, N/C/I clear: N/Z must come from CPX, not the caller P.
Y_INPUT = 0x5A
VDC_RCR_INIT = 0x0155   # sentinel in R6/RCR: $3B must never select or write it (10-bit register).
VDC_MAWR_INIT = 0x1357  # sentinel in R0/MAWR: $3B must never select or write it.
WORK_RAM_BYTES = 0x2000
RAM_EXCLUSIONS = ("$2100-$21FF stack", "$2200-$2203 output store", "$2300-$2301 MPR mark")
SCOPE = (
    "DEV ROM real-core EX_SETDMA $3B DESR endpoint contract, not System Card ABI compatibility; "
    "observed endpoints only: AR/DESR expected, R0/R5/R6/R15 and AR unchanged on reject; "
    "MARR/R1, SOUR/LENR/DVSSR unobserved; endpoint invariance is NOT proof of no I/O access and "
    "says nothing about transient writes or DMA transfer; work RAM compared outside "
    "$2100-$21FF stack, $2200-$2203 output store, $2300-$2301 MPR mark")


class ProbeRejected(ValueError):
    """An observation that contradicts the contract (or is incomplete), with a stable reason code."""

    def __init__(self, reason, detail):
        self.reason = reason
        super().__init__(detail)


def patched_variant(base, reset, code):
    """Return `base` with `code` patched over the trusted image at reset."""
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    return bytes(variant)


def executed_identity(label, base, reset, code):
    """Return (mutant/base SHA, executed SHA) for the guest-patched image actually run."""
    base_sha = hashlib.sha256(base).hexdigest()
    executed_sha = hashlib.sha256(patched_variant(base, reset, code)).hexdigest()
    if executed_sha == base_sha:
        raise ValueError(f"{label}: guest patch did not change the image; "
                         f"executed identity equals the mutant base {base_sha}")
    return base_sha, executed_sha


def entry_address(slot):
    return 0xE000 + 3 * slot  # the DEV API table is 3-byte JMPs from $E000


def guest(reset, entry, low, high, desr_init, p_in=P_INPUT, sp=0xFF):
    """Reset-replacement guest: sentinels, exact caller regs, JSR table entry, dump, halt.

    Stack mechanics: push writes at $2100+SP then SP := SP-1; pop SP := SP+1 then
    reads at $2100+SP.  Inside api_slot_3B the normal path pushes php, pha (2
    bytes) and JSR adds 2 below the caller SP, so the contract lower bound
    SP=$04 (deepest write $2101, inside $2100-$21FF) is exercised.  The reject
    path pushes nothing.
    """
    code = bytearray([
        0x78, 0xD8,                               # SEI; CLD
        0xA9, 0xF8, 0x53, 0x02,                   # MPR1 = work RAM (stack $2100, store $2200)
        0xA9, 0xFF, 0x53, 0x01,                   # MPR0 = $FF: VDC ports at $0000-$0003 (contract)
        # DESR sentinel: the positive path must overwrite it, the reject path must not.
        0xA9, DESR, 0x8D, 0x00, 0x00,             # ST0 = $11 (DESR)
        0xA9, desr_init & 0xFF, 0x8D, 0x02, 0x00, # ST1 = DESR low
        0xA9, desr_init >> 8, 0x8D, 0x03, 0x00,   # ST2 = DESR high
        # RCR sentinel: $3B must never select or write R6.
        0xA9, 0x06, 0x8D, 0x00, 0x00,             # ST0 = $06 (RCR)
        0xA9, VDC_RCR_INIT & 0xFF, 0x8D, 0x02, 0x00,
        0xA9, VDC_RCR_INIT >> 8, 0x8D, 0x03, 0x00,
        # MAWR sentinel: $3B must never select or write R0.
        0xA9, 0x00, 0x8D, 0x00, 0x00,             # ST0 = $00 (MAWR)
        0xA9, VDC_MAWR_INIT & 0xFF, 0x8D, 0x02, 0x00,
        0xA9, VDC_MAWR_INIT >> 8, 0x8D, 0x03, 0x00,
        0x43, 0x01, 0x8D, 0x00, 0x23,             # TMA #1 -> $2300 (MPR0 before the call)
        0x43, 0x02, 0x8D, 0x01, 0x23,             # TMA #2 -> $2301 (MPR1 before the call)
        0xA2, sp, 0x9A,                           # SP = caller value
        0xA9, p_in, 0x48,                         # push requested caller status
        0xA2, high, 0xA0, Y_INPUT, 0xA9, low,     # X/Y/A inputs
        0x28,                                     # PLP: exact caller P after the loads
        0x20, entry & 0xFF, entry >> 8,           # JSR real table entry
        0x08, 0x8D, STORE & 0xFF, STORE >> 8,               # PHP; STA recorded A
        0x68, 0x8D, (STORE + 1) & 0xFF, (STORE + 1) >> 8,   # PLA; STA recorded P
        0x8E, (STORE + 2) & 0xFF, (STORE + 2) >> 8,         # STX recorded X
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,         # STY recorded Y
    ])
    halt = reset + len(code)
    return bytes(code) + bytes([0x80, 0xFE]), halt


def run_probe(probe, rom, cue):
    result = subprocess.run([str(probe), str(rom), str(cue), str(STEPS)], check=True,
                            capture_output=True, text=True, timeout=120)
    rows = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("OBS ")]
    caps = [json.loads(line[4:]) for line in result.stdout.splitlines() if line.startswith("CAP ")]
    if len(caps) != 1 or caps[0].get("instruction_step") is not True or caps[0].get("cdrom_media") is not True:
        raise ProbeRejected("BLOCKED", "instruction debugger/System Card capability missing")
    if [row.get("phase") for row in rows] != ["loaded", "cold", "nonreturning", "warm"]:
        raise ProbeRejected("BLOCKED", "missing real-core observations")
    return rows


CPU_FIELDS = ("pc", "a", "x", "y", "p", "sp")
VDC_FIELDS = ("vdc_ar", "vdc_r0", "vdc_r6", "vdc_r17", "vdc_cr", "vdc_dcr")


def require_observation(label, row):
    """Reject an incomplete/malformed observation before any contract judgment.

    A missing or ill-typed observable is BLOCKED (no evidence), never PASS: an
    unobserved field must not be silently treated as matching.
    """
    for key in CPU_FIELDS:
        value = row.get(key)
        if type(value) is not int or not 0 <= value <= 0xFFFF:
            raise ProbeRejected("BLOCKED", f"{label}: probe does not expose a valid {key}: {value!r}")
    if row["sp"] > 0xFF or any(row[key] > 0xFF for key in ("a", "x", "y", "p")):
        raise ProbeRejected("BLOCKED", f"{label}: non-byte CPU register observation")
    if row["pc"] > 0xFFFF:
        raise ProbeRejected("BLOCKED", f"{label}: PC out of range")
    for key in VDC_FIELDS:
        value = row.get(key)
        if type(value) is not int or not 0 <= value <= 0xFFFF:
            raise ProbeRejected("BLOCKED", f"{label}: probe does not expose a valid {key}: {value!r}")
    mpr = row.get("mpr")
    if type(mpr) is not list or len(mpr) != 8 or any(type(v) is not int or not 0 <= v <= 0xFF for v in mpr):
        raise ProbeRejected("BLOCKED", f"{label}: malformed MPR snapshot {mpr!r}")
    ram_hex = row.get("work_ram_hex")
    if type(ram_hex) is not str:
        raise ProbeRejected("BLOCKED", f"{label}: missing work RAM dump")
    try:
        ram = bytes.fromhex(ram_hex)
    except ValueError:
        raise ProbeRejected("BLOCKED", f"{label}: work RAM dump is not hex")
    if len(ram) != WORK_RAM_BYTES:
        raise ProbeRejected("RAM_INCOMPLETE",
                            f"{label}: work RAM observation is {len(ram)} bytes, want exactly {WORK_RAM_BYTES}")
    return ram


def check_work_ram(label, ram):
    """Full 8 KiB final-state check outside the transient stack, the output store and the MPR mark.

    The length gate lives in require_observation: a truncated dump leaves bytes
    unobserved and can never be PASS.  This is the end state at the halt loop,
    not a trace of write events.
    """
    if len(ram) != WORK_RAM_BYTES:
        raise ProbeRejected("RAM_INCOMPLETE",
                            f"{label}: work RAM observation is {len(ram)} bytes, want exactly {WORK_RAM_BYTES}")
    stack = (0x100, 0x200)                 # $2100-$21FF: JSR/PHP/PHA/PLP transients only
    store = (STORE - 0x2000, STORE - 0x1FFC)   # $2200-$2203: recorded A/P/X/Y
    mark = (MARK - 0x2000, MARK - 0x1FFE)      # $2300-$2301: MPR0/MPR1 before the call
    for offset, value in enumerate(ram):
        if stack[0] <= offset < stack[1] or store[0] <= offset < store[1] or mark[0] <= offset < mark[1]:
            continue
        if value != 0x00:
            raise ProbeRejected("RAM_CHANGED",
                                f"{label}: work RAM ${0x2000 + offset:04X}=${value:02X}, want $00 "
                                f"outside {', '.join(RAM_EXCLUSIONS)}")


def check(label, rows, halt, low, high, desr_init, p_in=P_INPUT, sp=0xFF):
    """Compare one run with the contract; every failure carries the reason of the check that fired."""
    loaded = next(row for row in rows if row["phase"] == "loaded")
    cold = next(row for row in rows if row["phase"] == "cold")
    require_observation(f"{label}:loaded", loaded)
    ram = require_observation(f"{label}:cold", cold)
    if cold["pc"] != halt:
        raise ProbeRejected("HALT_FAILURE",
                            f"{label}: guest did not reach halt (${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != sp:
        raise ProbeRejected("STACK_MISMATCH", f"{label}: SP={cold['sp']:#04x}, want SP={sp:#04x}")
    if cold["mpr"] != [0xFF, 0xF8] + loaded["mpr"][2:]:
        raise ProbeRejected("MPR_MISMATCH",
                            f"{label}: MPR={cold['mpr']}, want [0xFF, 0xF8] + caller MPR2-7 {loaded['mpr'][2:]}")
    if (ram[MARK - 0x2000], ram[MARK - 0x1FFF]) != (0xFF, 0xF8):
        raise ProbeRejected("MPR_MISMATCH",
                            f"{label}: MPR before call was {ram[MARK - 0x2000]:#x}/{ram[MARK - 0x1FFF]:#x}, "
                            f"want 0xFF/0xF8")
    observed = (ram[STORE - 0x2000], ram[STORE - 0x1FFF], ram[STORE - 0x1FFE], ram[STORE - 0x1FFD])
    if (observed[0], observed[2], observed[3]) != (low, high, Y_INPUT):
        raise ProbeRejected("REGISTER_MISMATCH",
                            f"{label}: A/X/Y RAM dump {observed} does not preserve inputs {(low, high, Y_INPUT)}")
    p = observed[1]
    expected = (high << 8) | low
    if high < 0x80:
        # ok path: DESR must be programmed and nothing else exposed may move.
        if desr_init == expected:
            raise ProbeRejected("NOOP_UNDETECTED",
                                f"{label}: initial DESR equals expected value; case cannot detect a no-op")
        if cold["vdc_ar"] != DESR:
            raise ProbeRejected("VDC_AR_CHANGED",
                                f"{label}: VDC AR={cold['vdc_ar']:#x}, want {DESR:#x} (DESR left selected)")
        if cold["vdc_r17"] != expected:
            raise ProbeRejected("DESR_CHANGED",
                                f"{label}: VDC DESR R17={cold['vdc_r17']:#06x}, want {expected:#06x}")
        if (cold["vdc_r0"], cold["vdc_r6"], cold["vdc_cr"], cold["vdc_dcr"]) != (
                VDC_MAWR_INIT, VDC_RCR_INIT, loaded["vdc_cr"], loaded["vdc_dcr"]):
            raise ProbeRejected("VDC_CHANGED",
                                f"{label}: unrelated VDC registers moved (R0={cold['vdc_r0']:#06x} "
                                f"R6={cold['vdc_r6']:#06x} R5={cold['vdc_cr']:#06x} R15={cold['vdc_dcr']:#06x})")
        want_p = ((p_in & ~0x83) | 0x80) & P_MASK
        if (p & P_MASK) != want_p:
            raise ProbeRejected("REGISTER_MISMATCH",
                                f"{label}: P=${p:02X}, want V/D/I preserved, N=1/Z=0 from CPX and C=0 "
                                f"(${want_p:02X}, B/T excluded)")
    else:
        # reject path: the observed endpoints (AR=0 from the last ST0=MAWR select, DESR
        # and R0/R5/R6/R15) stay unchanged; N/Z are post-CPX values.  Endpoint
        # invariance is not proof of no I/O access (see module scope).
        if cold["vdc_ar"] != 0:
            raise ProbeRejected("VDC_CHANGED",
                                f"{label}: rejected address changed VDC AR to {cold['vdc_ar']:#x}, want 0")
        if cold["vdc_r17"] != desr_init:
            raise ProbeRejected("VDC_CHANGED",
                                f"{label}: rejected address changed DESR to {cold['vdc_r17']:#06x}, "
                                f"want {desr_init:#06x}")
        if (cold["vdc_r0"], cold["vdc_r6"], cold["vdc_cr"], cold["vdc_dcr"]) != (
                VDC_MAWR_INIT, VDC_RCR_INIT, loaded["vdc_cr"], loaded["vdc_dcr"]):
            raise ProbeRejected("VDC_CHANGED",
                                f"{label}: rejected address changed another VDC register")
        if not p & 0x01:
            raise ProbeRejected("C_NOT_SET", f"{label}: rejected address did not return C=1 (P=${p:02X})")
        if (p & 0x4C) != (p_in & 0x4C):
            raise ProbeRejected("REGISTER_MISMATCH",
                                f"{label}: P=${p:02X}, want V/D/I preserved (${p_in & 0x4C:02X})")
    check_work_ram(label, ram)
    return {"input": {"a": low, "x": high, "y": Y_INPUT, "p": p_in, "sp": sp, "desr_init": desr_init},
            "observed": {"a": observed[0], "p": p, "x": observed[2], "y": observed[3],
                         "sp": cold["sp"], "mpr": cold["mpr"],
                         "vdc_ar": cold["vdc_ar"], "vdc_r17": cold["vdc_r17"],
                         "vdc_r0": cold["vdc_r0"], "vdc_r6": cold["vdc_r6"],
                         "vdc_cr": cold["vdc_cr"], "vdc_dcr": cold["vdc_dcr"]}}


CASES = (
    # (low, high, desr_init, p_in, sp)
    (0x00, 0x00, 0x1234, P_INPUT, 0xFF),
    (0x34, 0x12, 0x0001, P_INPUT, 0xFF),
    (0xFF, 0x7F, 0x0000, P_INPUT, 0xFF),     # top of the valid range
    (0x34, 0x12, 0x0001, P_INPUT_ZV, 0xFF),  # N/Z must come from CPX, not the caller P
    (0x34, 0x12, 0x0001, P_INPUT, 0x04),     # SP=$04: contract lower bound
    (0x34, 0x80, 0x2468, P_INPUT, 0xFF),     # boundary reject
    (0xAB, 0xFF, 0x1357, P_INPUT, 0xFF),     # out-of-range reject
    (0x00, 0x80, 0x1357, P_INPUT_ZV, 0xFF),  # boundary reject with other P
)


def slot_body_window(data, slot, rom_dir):
    """File-offset window of exactly the api_slot_XX body, from link symbols.

    Start = the slot's JMP target. End = the lowest api_slot_* symbol above it
    (the next linked override body), read from dev.lbl written next to the ROM
    by tools/build_rom.py. The window tracks link order instead of a fixed
    post-body length, so neighbouring bodies reusing opcode bytes cannot break
    mutant-pattern uniqueness.
    """
    start = data[3 * slot + 1] | data[3 * slot + 2] << 8
    symbols = {}
    for address, name in re.findall(r'^al ([0-9A-Fa-f]{6}) \.(api_slot_[0-9A-Fa-f]{2})$',
                                     (rom_dir / "dev.lbl").read_text(encoding="utf-8"), re.M):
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


def expect_rejected(probe, data, folder, cue, reset, entry, label, low, high, desr_init,
                    expected_reason, p_in=P_INPUT, sp=0xFF):
    """Run a mutant and require rejection for the intended reason code (exact match).

    The reason is generated by the check that fired, never passed in, so a
    mutant caught by a different check is a failure, not a pass.  BLOCKED and
    timeouts are not valid rejections.  Returns (detail, executed SHA, mutant
    base SHA): the artifact identity always names the image that was executed
    (mutant body + guest patch), never the pre-guest mutant base alone.
    """
    code, halt = guest(reset, entry, low, high, desr_init, p_in, sp)
    base_sha, executed_sha = executed_identity(label, data, reset, code)
    variant = patched_variant(data, reset, code)
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    if hashlib.sha256(rom.read_bytes()).hexdigest() != executed_sha:
        raise ValueError(f"{label}: written artifact does not match the executed identity")
    try:
        check(label, run_probe(probe, rom, cue), halt, low, high, desr_init, p_in, sp)
    except ProbeRejected as error:
        if error.reason == "BLOCKED":
            raise
        if error.reason != expected_reason:
            raise ValueError(f"mutant {label} rejected for the wrong reason: got {error.reason!r}, "
                             f"want {expected_reason!r} (detail: {error})")
        return str(error), executed_sha, base_sha
    raise ValueError(f"mutant {label} unexpectedly passed")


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
    body = data[3 * SLOT + 1] | data[3 * SLOT + 2] << 8
    if not 0xE000 <= body < 0xFFF6:
        raise ValueError(f"slot ${SLOT:02X} table entry is not a JMP into the DEV ROM body")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": SCOPE,
                "rom_sha256": hashlib.sha256(data).hexdigest(),
                "slot": SLOT, "entry": entry, "body": body,
                "unobserved": ["VDC MARR R$01", "VDC SOUR R$10", "VDC LENR R$12", "VDC DVSSR R$13"],
                "ram_exclusions": list(RAM_EXCLUSIONS),
                "cases": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-setdma-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for low, high, desr_init, p_in, sp in CASES:
            label = f"setdma-{high:02x}{low:02x}-init{desr_init:04x}-p{p_in:02x}-sp{sp:02x}"
            code, halt = guest(reset, entry, low, high, desr_init, p_in, sp)
            variant = patched_variant(data, reset, code)
            rom = folder / f"{label}.pce"
            rom.write_bytes(variant)
            record = check(label, run_probe(probe, rom, cue), halt, low, high, desr_init, p_in, sp)
            record["name"] = label
            record["artifact_sha256"] = hashlib.sha256(variant).hexdigest()
            evidence["cases"].append(record)
        # Each mutant edits the real slot $3B body only (window from link symbols).
        # The intended rejection reason is the check that must be load-bearing.
        window = slot_body_window(data, SLOT, args.rom.parent)
        mutants = (
            # high-byte store skipped: DESR high keeps its sentinel -> DESR_CHANGED
            ("high_write_nopped", bytes([0x8E, 0x03, 0x00]), bytes([0xEA] * 3),
             0x34, 0x12, 0x0001, P_INPUT, 0xFF, "DESR_CHANGED"),
            # SEC -> CLC on the reject path: C=1 is the only reject-side contract -> C_NOT_SET
            ("reject_clears_carry", bytes([0x38, 0x60]), bytes([0x18, 0x60]),
             0x34, 0x80, 0x2468, P_INPUT, 0xFF, "C_NOT_SET"),
        )
        for name, find, replace, low, high, desr_init, p_in, sp, expected in mutants:
            at = data.find(find, *window)
            if at < 0 or data.find(find, at + 1, window[1]) >= 0:
                raise ValueError(f"mutant {name}: pattern {find.hex()} not unique in the slot ${SLOT:02X} body")
            mutant = bytearray(data)
            mutant[at:at + len(replace)] = replace
            rejected_by, executed_sha, base_sha = expect_rejected(
                probe, bytes(mutant), folder, cue, reset, entry,
                f"mut-{name}", low, high, desr_init, expected, p_in, sp)
            evidence["negative_cases"].append({
                "case": name,
                "artifact_sha256": executed_sha,
                "mutant_base_sha256": base_sha,
                "patch": {"offset": at, "from": find.hex(), "to": replace.hex()},
                "rejected_by": rejected_by})
    (args.rom.parent / "geargrafx-dev-setdma-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(f"PASS real Geargrafx DEV ROM: EX_SETDMA $3B {len(evidence['cases'])} cases "
          f"(observed endpoints: DESR/AR as expected, R0/R5/R6/R15 unchanged; boundary/out-of-range "
          f"rejected with C=1; A/X/Y/SP/MPRs preserved; 8 KiB work RAM unchanged outside "
          f"$2100-$21FF stack, $2200-$2203 output store, $2300-$2301 MPR mark; "
          f"endpoint invariance is NOT proof of no I/O access; MARR/R1 and SOUR/LENR/DVSSR unobserved); "
          f"{len(evidence['negative_cases'])} mutants rejected for their intended reason")


if __name__ == "__main__":
    try:
        main()
    except ProbeRejected as error:
        if error.reason == "BLOCKED":
            print(f"DEV EX_SETDMA integration BLOCKED: {error}", file=sys.stderr)
            raise SystemExit(BLOCKED_EXIT) from error
        print(f"DEV EX_SETDMA integration FAIL: {error.reason}: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        blocked = getattr(error, "reason", None) == "BLOCKED" or str(error).startswith("BLOCKED")
        print(f"DEV EX_SETDMA integration {'BLOCKED' if blocked else 'FAIL'}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if blocked else 1) from error
