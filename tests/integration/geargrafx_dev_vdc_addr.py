"""Real Geargrafx run of the DEV EX_SETRCR (slot $38), EX_SETRED (slot $39) and EX_SETDMA (slot $3B) VDC entries.

Each API is exercised through its real DEV table entry (a 3-byte JMP at $E000 + 3*slot), never by
calling the override body directly. A guest program replaces the reset code of the built DEV ROM:

  * MPR1 = work RAM ($F8), SP = $FF, MPR0 = $FF (the documented caller precondition: the VDC ports
    appear at logical $0000-$0003 only under MPR0=$FF),
  * preload the target VDC register with a sentinel, then move AR to an unrelated register ($05),
  * set A/X/Y/P exactly (PHA of the requested P, then LDA #A, PLP), JSR the entry,
  * store A/P/X/Y, and repeat for the requested number of calls,
  * halt.

The probe reports the full CPU register/MPR state and the actual VDC R1 (MARR), R6 (RCR), R17 (DESR) and AR.
Checks per call: A/X/Y preserved, N/Z from CPX #$80, C=0 on the normal path and C=1 on the reject
path, V/D/I/T preserved from the caller. Per run: SP balanced, MPR0/MPR1/MPR7 preserved, the target
register equals the last accepted X:A (or the sentinel when every call was rejected; +1 for MARR,
whose MSB write queues a VRAM read that the core auto-increments the address for), and AR equals
the target after an accepted call but stays at the unrelated register after rejects only.

VDC registers are write-only from the guest, so the target register and AR can only be observed at
a halt. A multi-call case therefore runs once per call prefix (after 1 call, after 2, ...), which
observes both after EACH call instead of only at the final halt. Each prefix also falsifies the
next prefix's values on its own observation: if an intermediate write failed and a later call
repaired it, the forged prefix (carrying the later call's register/AR value) must be rejected by
the prefix judge. Without that control a final-halt-only check could not tell a correct final write
from a repaired intermediate one.

Expectations come from this project's own contract (src/overrides/slot_38.s, slot_39.s, slot_3B.s and
docs/66-ex-setrcr-contract.md, docs/67-ex-setred-contract.md, docs/69-ex-setdma-contract.md), NOT the
reference System Card ABI,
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

# (slot, VDC register, probe field, project API name, observable width, post-write auto-increment)
# RCR (R6) is a 10-bit register on the pinned core: the routine still latches X:A into the
# low/high ports, but the stored value is (X:A) & $03FF. MARR (R1) and DESR (R17) are full
# 16-bit addresses. MARR is the only one auto-incremented: its MSB write queues a VRAM read
# and the core adds 1 to MARR when it is processed (CR=0), so the halted value is X:A + 1.
APIS = (
    (0x38, 0x06, "vdc_r6", "EX_SETRCR", 0x03FF, 0),
    (0x39, 0x01, "vdc_r1", "EX_SETRED", 0xFFFF, 1),
    (0x3B, 0x11, "vdc_r17", "EX_SETDMA", 0xFFFF, 0),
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


def expected_vdc(calls, target, mask, increment):
    """(target-register value, AR) after `calls`: last accepted X:A, else the preload state.

    `increment` is the core's post-write MARR auto-increment (0 except for MARR): writing the MSB of
    MARR queues a VRAM read and the pinned core adds k_huc6270_read_write_increment[CR>>11 & 3]
    (here 1, CR=0) when it processes it, so the halted observation is the written address + 1.
    The sentinel preload goes through the same MSB write, hence the same +1 when nothing is accepted.
    """
    last_accepted = None
    for a, x, _, _ in calls:
        if x < 0x80:
            last_accepted = (x << 8) | a
    value = ((SENTINEL if last_accepted is None else last_accepted) + increment) & mask
    return value, target if last_accepted is not None else AR_AWAY


def check(label, rows, halt, target, probe_field, calls, mask, increment):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != 0xFF:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X})")
    if cold["mpr"][0] != 0xFF or cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed (mpr={cold['mpr']})")
    stored = bytes.fromhex(cold["work_ram_0200_hex"])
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
    want_reg, want_ar = expected_vdc(calls, target, mask, increment)
    if cold[probe_field] != want_reg:
        raise ValueError(f"{label}: VDC {probe_field}={cold[probe_field]:#06x}, want {want_reg:#06x}")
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


def mutant_rejection(label, error, probe_field, calls, target, mask, increment):
    """Classify an implementation-mutant rejection by the check that raised it.

    Only the target VDC register (MARR) mismatch, or a VDC AR mismatch whose expected value is
    the contract's own expected AR, proves the mutant. Halt, SP, MPR, A/X/Y and P failures are
    unrelated observations and return None, so they cannot satisfy the mutant's negative.
    """
    message = str(error)
    want_reg, want_ar = expected_vdc(calls, target, mask, increment)
    if message.startswith(f"{label}: VDC {probe_field}=") and message.endswith(f"want {want_reg:#06x}"):
        return "target-register"
    if message.startswith(f"{label}: VDC AR=") and message.endswith(f"want {want_ar}"):
        return "ar"
    return None


def mutation_control(label, rows, halt, target, probe_field, earlier, later, mask, increment):
    """Forge the earlier-prefix observation with a later prefix's VDC/AR values.

    This is the transient/intermediate error a final-halt-only check cannot see: a wrong value
    after an early call repaired by a later call. The earlier-prefix judge must reject each forged
    field, otherwise the repeated-call case does not prove per-call VDC/AR behavior.
    """
    earlier_reg, earlier_ar = expected_vdc(earlier, target, mask, increment)
    later_reg, later_ar = expected_vdc(later, target, mask, increment)
    rejected = []
    for field, value, want in ((probe_field, later_reg, earlier_reg), ("vdc_ar", later_ar, earlier_ar)):
        if value == want:
            continue  # this later call does not change the field, nothing to repair
        forged = [dict(r) for r in rows]
        next(r for r in forged if r["phase"] == "cold")[field] = value
        try:
            check(label, forged, halt, target, probe_field, earlier, mask, increment)
        except ValueError as error:
            print(f"mutation rejected: {label} {field}={value:#06x} (later call's value): {error}")
            rejected.append(f"{field}={value:#06x}")
        else:
            raise ValueError(f"{label}: forged {field}={value:#06x} from a later call was accepted")
    return rejected


def one_case(probe, data, folder, cue, reset, label, slot, target, probe_field, calls, mask, increment):
    summary, previous, rejected = None, None, []
    for count in range(1, len(calls) + 1):
        prefix = calls[:count]
        code, halt = guest(reset, entry_address(slot), target, prefix)
        variant = bytearray(data)
        variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
        rom = folder / f"{label}-after-{count}.pce"
        rom.write_bytes(variant)
        rows = run_probe(probe, rom.resolve(), cue)
        summary = check(f"{label}/after-{count}", rows, halt, target, probe_field, prefix, mask, increment)
        if previous is not None:
            rejected += mutation_control(f"{label}/after-{count - 1}", previous[0], previous[1], target,
                                         probe_field, previous[2], prefix, mask, increment)
        previous = (rows, halt, prefix)
    return {**summary, "prefix_runs": len(calls), "intermediate_mutants_rejected": rejected}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core EX_SETRCR/EX_SETRED/EX_SETDMA VDC writes, not System Card ABI",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "apis": {}}
    with tempfile.TemporaryDirectory(prefix="pce-dev-vdc-addr-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for slot, target, probe_field, name, mask, increment in APIS:
            if data[3 * slot] != 0x4C:
                raise ValueError(f"slot ${slot:02X} is not a JMP table entry")
            cases = (
                ("zero", [(0x00, 0x00, P_INPUT, 0x5A)]),
                ("mid", [(0x34, 0x12, P_INPUT, 0xA5)]),
                ("max", [(0xFF, 0x7F, P_INPUT, 0x00)]),
                ("reject-min", [(0x00, 0x80, P_INPUT, 0x11)]),
                ("reject-max", [(0xAB, 0xFF, P_INPUT, 0x22)]),
                ("pzv", [(0x34, 0x12, P_INPUT_ZV, 0x33)]),
                # rejected then accepted: AR must stay away after the reject (a final-only check
                # would accept a wrong intermediate AR repaired by the accepted call)
                ("repeat-reject-first", [(0x00, 0x80, P_INPUT, 0x11),
                                          (0x11, 0x22, P_INPUT, 0x22)]),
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
                                                         f"{name}-{case}", slot, target, probe_field, calls, mask,
                                                         increment)})
            evidence["apis"][name] = {"slot": f"{slot:02X}", "vdc_register": target, "cases": results}
        # Load-bearing implementation mutant for EX_SETRED: its ST0 select byte $01 (MARR) -> $00
        # (MAWR). The same judge must reject it (MARR stays at the preload value, AR moves to 0).
        slot = 0x39
        body = int.from_bytes(data[3 * slot + 1:3 * slot + 3], "little") - 0xE000
        at = data.find(bytes([0xA9, 0x01, 0x8D, 0x00, 0x00]), body, body + 0x30)
        if at < 0:
            raise ValueError("EX_SETRED mutant: MARR select sequence not found")
        mutant = bytearray(data)
        mutant[at + 1] = 0x00
        calls = [(0x34, 0x12, P_INPUT, 0xA5)]
        code, halt = guest(reset, entry_address(slot), 0x01, calls)
        variant = bytearray(mutant)
        variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
        rom = folder / "EX_SETRED-mutant-marr-to-mawr.pce"
        rom.write_bytes(variant)
        rows = run_probe(probe, rom.resolve(), cue)
        label = "EX_SETRED-mutant-marr-to-mawr"
        try:
            check(label, rows, halt, 0x01, "vdc_r1", calls, 0xFFFF, 1)
        except ValueError as error:
            reason = mutant_rejection(label, error, "vdc_r1", calls, 0x01, 0xFFFF, 1)
            if reason is None:
                raise ValueError(f"{label}: rejected by an unrelated check, not the MARR/AR mismatch: {error}")
            evidence["apis"]["EX_SETRED"]["implementation_mutant"] = {
                "mutation": "ST0 select $01 (MARR) -> $00 (MAWR)",
                "rejected_field": reason, "rejected_by": str(error)}
        else:
            raise ValueError("EX_SETRED mutant (MARR->MAWR) was accepted (not detected)")
        # Control: an unrelated observation error must NOT count as the expected mutant rejection.
        forged = [dict(r) for r in rows]
        next(r for r in forged if r["phase"] == "cold")["sp"] = 0x00
        try:
            check(label, forged, halt, 0x01, "vdc_r1", calls, 0xFFFF, 1)
        except ValueError as error:
            if mutant_rejection(label, error, "vdc_r1", calls, 0x01, 0xFFFF, 1) is not None:
                raise ValueError(f"{label}: unrelated SP error counted as the expected rejection: {error}")
            evidence["apis"]["EX_SETRED"]["implementation_mutant"]["unrelated_error_control"] = {
                "injected": "cold sp $FF -> $00", "rejected_by": str(error), "counted_as_expected": False}
        else:
            raise ValueError(f"{label}: unrelated SP error was not rejected at all")
    (args.rom.parent / "geargrafx-dev-vdc-addr-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    total = sum(len(v["cases"]) for v in evidence["apis"].values())
    mutants = sum(len(c["intermediate_mutants_rejected"]) for v in evidence["apis"].values()
                  for c in v["cases"])
    impl_mutants = sum(1 for v in evidence["apis"].values() if "implementation_mutant" in v)
    print(f"PASS real Geargrafx DEV ROM: EX_SETRCR $38, EX_SETRED $39 and EX_SETDMA $3B, {total} cases; "
          f"VDC MARR/RCR/DESR + AR observed after every call prefix, A/X/Y/P (N/Z from CPX, C result, "
          f"V/D/I/T preserved), SP and MPR; {mutants} repaired-intermediate mutants and "
          f"{impl_mutants} implementation mutant rejected")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV VDC-address integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
