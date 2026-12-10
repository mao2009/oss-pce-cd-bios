"""Real Geargrafx run of the DEV EX_JOYSNS entry (slot $21, table entry $E063).

DEV_EXPERIMENTAL, project-own contract - NOT the reference System Card EX_JOYSNS ABI.
Genuine ABI (inputs/outputs, work-RAM, multi-pad, trigger/delta state, timing) is
UNKNOWN/UNVERIFIED. release_eligible: false.

Contract basis (src/overrides/slot_21.s header): the routine reads pad 1 through
I/O port $1000 (SEL=1 for directions, SEL=0 for buttons) and returns
A = (dir_nibble << 4) | (btn_nibble & $0F), active-low as read. It preserves X,
Y, MPR0 and MPR1, keeps its stack balanced, and leaves C=1 and N/Z from the returned A
(the routine ends PLP; CMP #$00), with I/D taken from the caller's saved P.
The only work-RAM writes are the transient stack pushes below the JSR return;
the 16-byte sentinel at $2300 must be untouched. MPR0 = $FF during the I/O
window is transient and is NOT directly observed; only the end-state restore is.

Positive cases exercise all eight individual pad lines, combinations and the
no-input baseline. A negative mutant (the direction-nibble merge removed) must
be rejected by the A check alone; an incomplete observation or an unrelated
failure is never counted as a successful mutant rejection.

Run: python3 tests/integration/geargrafx_dev_joysns.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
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
from environment import DEPENDENCIES  # noqa: E402
import geargrafx_api as api  # noqa: E402

BLOCKED_EXIT = 3
SLOT_EX_JOYSNS = 0x21
ENTRY = 0xE000 + 3 * SLOT_EX_JOYSNS
STORE = 0x2200
SENTINEL = 0x2300
SENTINEL_LEN = 16
RUN_STEPS = 2048
X_PRESET = 0x5A
Y_PRESET = 0xA5
P_MASK = 0x8F  # C,Z,I,D,N. V is excluded: the pinned core restores it only partially on PLP
               # (observed V=1 for some inputs). T/B are core-specific and not asserted either.

GG_KEY_I, GG_KEY_II, GG_KEY_SELECT, GG_KEY_RUN = 0x01, 0x02, 0x04, 0x08
GG_KEY_UP, GG_KEY_RIGHT, GG_KEY_DOWN, GG_KEY_LEFT = 0x10, 0x20, 0x40, 0x80

INT_RESULT_FIELDS = {"pc": 0xFFFF, "sp": 0xFF, "a": 0xFF, "p": 0xFF, "x": 0xFF, "y": 0xFF,
                     "sp_stored": 0xFF, "mpr0_stored": 0xFF, "halt": 0xFFFF}
MPR_COUNT = 8


def sentinel_byte(i):
    return i ^ 0xA5


def expected_a(keymask):
    # active-low: 0 bit = pressed. SEL=1 nibble: Up,Right,Down,Left -> bits 0-3
    dir_bits = 0x0F
    if keymask & GG_KEY_UP: dir_bits &= ~0x01
    if keymask & GG_KEY_RIGHT: dir_bits &= ~0x02
    if keymask & GG_KEY_DOWN: dir_bits &= ~0x04
    if keymask & GG_KEY_LEFT: dir_bits &= ~0x08
    btn_bits = 0x0F
    if keymask & GG_KEY_I: btn_bits &= ~0x01
    if keymask & GG_KEY_II: btn_bits &= ~0x02
    if keymask & GG_KEY_SELECT: btn_bits &= ~0x04
    if keymask & GG_KEY_RUN: btn_bits &= ~0x08
    return (dir_bits << 4) | btn_bits


def expected_p(a):
    """End-state P after the call, for the guest's caller P (I=1, D=0).

    C=1 (CMP #$00), N/Z from the returned A, I/D from the caller. V, T and B
    are outside P_MASK (partial PLP restoration / core-specific bits).
    """
    return 0x04 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)


CASES = [
    ("no-input", 0),
    ("run", GG_KEY_RUN),
    ("i", GG_KEY_I),
    ("ii", GG_KEY_II),
    ("select", GG_KEY_SELECT),
    ("up", GG_KEY_UP),
    ("down", GG_KEY_DOWN),
    ("left", GG_KEY_LEFT),
    ("right", GG_KEY_RIGHT),
    ("run+i", GG_KEY_RUN | GG_KEY_I),
    ("up+left+run", GG_KEY_UP | GG_KEY_LEFT | GG_KEY_RUN),
    ("all-dirs", GG_KEY_UP | GG_KEY_RIGHT | GG_KEY_DOWN | GG_KEY_LEFT),
]


def compile_probe(folder):
    return api.compile_probe(folder, source_name="geargrafx_dev_joysns_probe.cpp", target_name="geargrafx-dev-joysns-probe")


def validate_result(res):
    """Reject an incomplete or malformed observation before any contract judgment."""
    if not isinstance(res, dict):
        raise ValueError(f"RESULT is not an object: {res!r}")
    for field, maximum in INT_RESULT_FIELDS.items():
        value = res.get(field)
        if type(value) is not int or not 0 <= value <= maximum:
            raise ValueError(f"RESULT field {field!r} missing or out of range: {value!r}")
    mpr = res.get("mpr")
    if not isinstance(mpr, list) or len(mpr) != MPR_COUNT:
        raise ValueError(f"RESULT mpr is not a {MPR_COUNT}-entry list: {mpr!r}")
    if any(type(v) is not int or not 0 <= v <= 0xFF for v in mpr):
        raise ValueError(f"RESULT mpr has a non-byte entry: {mpr!r}")
    sentinel = res.get("sentinel_hex")
    if (not isinstance(sentinel, str) or len(sentinel) != 2 * SENTINEL_LEN
            or any(c not in "0123456789abcdef" for c in sentinel)):
        raise ValueError(f"RESULT sentinel_hex is not {SENTINEL_LEN} lowercase hex bytes: {sentinel!r}")


def contract_failures(res, halt, keymask):
    """Every mismatch against the DEV contract. The caller validates the observation shape first."""
    failures = []
    want = expected_a(keymask)
    if res["pc"] != halt:
        failures.append(f"pc=${res['pc']:04X} want=${halt:04X}")
    if res["a"] != want:
        failures.append(f"A=0x{res['a']:02X} want=0x{want:02X} mask=0x{keymask:X}")
    if (res["x"], res["y"]) != (X_PRESET, Y_PRESET):
        failures.append(f"X/Y={res['x']:02X}/{res['y']:02X} want={X_PRESET:02X}/{Y_PRESET:02X}")
    if res["sp_stored"] != 0xFF or res["sp"] != 0xFF:
        failures.append(f"SP not balanced sp_stored={res['sp_stored']:02X} halt_sp={res['sp']:02X} want=FF")
    if res["mpr"][0] != 0xF8 or res["mpr"][1] != 0xF8 or res["mpr"][7] != 0:
        failures.append(f"MPR changed {res['mpr']} want MPR0=MPR1=$F8 MPR7=$00")
    if res["mpr0_stored"] != 0xF8:
        failures.append(f"MPR0 not restored mpr0_stored=${res['mpr0_stored']:02X} want=$F8")
    # N/Z are derived from the observed A: this checks flag/result consistency plus the
    # constant I/D/C bits, not an independent N/Z oracle.
    if res["p"] & P_MASK != expected_p(res["a"]) & P_MASK:
        failures.append(f"P=0x{res['p']:02X} want=0x{expected_p(res['a']):02X} on mask 0x{P_MASK:02X}")
    sentinel = bytes.fromhex(res["sentinel_hex"])
    want_sentinel = bytes(sentinel_byte(i) for i in range(SENTINEL_LEN))
    if sentinel != want_sentinel:
        failures.append(f"RAM sentinel ${SENTINEL:04X} changed ({sentinel.hex()} want {want_sentinel.hex()})")
    return failures


def run_case(probe, rom, cue, keymask):
    if not 0 <= keymask <= 0xFF:
        raise ValueError(f"keymask out of range: {keymask}")
    r = subprocess.run([str(probe), str(rom), str(cue), str(RUN_STEPS), str(keymask)],
                       capture_output=True, text=True, timeout=120, check=True)
    for line in r.stdout.splitlines():
        if line.startswith("RESULT "):
            res = json.loads(line[7:])
            validate_result(res)
            return res
    raise ValueError("no RESULT line")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rom", type=Path, required=True)
    args = ap.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    table = 3 * SLOT_EX_JOYSNS
    body = data[table + 1] | data[table + 2] << 8
    if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
        raise ValueError(f"slot ${SLOT_EX_JOYSNS:02X} table entry is not a JMP into the DEV ROM body")
    with tempfile.TemporaryDirectory(prefix="pce-dev-joysns-") as tmp:
        folder = Path(tmp)
        (folder / "d.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "d.cue"
        cue.write_text('FILE "d.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        probe = compile_probe(folder)
        evidence = {"scope": "DEV ROM real-core run of project-own EX_JOYSNS, NOT System Card ABI compatibility",
                    "rom_sha256": hashlib.sha256(data).hexdigest(),
                    "geargrafx_revision": DEPENDENCIES["geargrafx"]["revision"],
                    "entry": f"${ENTRY:04X}", "table_target": f"${body:04X}",
                    "p_mask": f"${P_MASK:02X}", "test_class": "functional",
                    "ci_wiring": "Makefile dev-integration (existing)",
                    "verified": ["A pad-1 dir/button nibbles (12 input masks)", "X/Y preserved",
                                 "SP balanced", "MPR0/MPR1/MPR7 end state", "P end state on mask $8F (C/Z/I/D/N)",
                                 "16-byte work-RAM sentinel untouched", "halt PC"],
                    "unverified": ["MPR0=$FF during the I/O window (transient, not observable)",
                                   "pad-2/paddle/mouse, timing, IRQ acceptance, VDC/PSG/CD state",
                                   "P bit 6 (V): the pinned core's PLP restoration is partial",
                                   "P bit 4 (B) and any T=1 caller"],
                    "cases": [], "negative_cases": [], "failures": []}
        for name, mask in CASES:
            res = run_case(probe, args.rom.resolve(), cue.resolve(), mask)
            halt = res["halt"]
            failures = contract_failures(res, halt, mask)
            if failures:
                evidence["failures"].append({"case": name, "failures": failures})
            evidence["cases"].append({"case": name, "keymask": mask, "expected_a": expected_a(mask),
                                      "observed_a": res["a"], "observed_p": res["p"],
                                      "observed_x": res["x"], "observed_y": res["y"],
                                      "observed_sp": res["sp"], "observed_mpr": res["mpr"],
                                      "observed_mpr0_stored": res["mpr0_stored"], "halt": halt,
                                      "status": "PASS" if not failures else "FAIL"})
        # Negative control: remove the direction-nibble merge (ORA $2101,X -> NOP; ORA #$00).
        code_at = body - 0xE000
        pattern = bytes([0x1D, 0x01, 0x21])
        at = data.find(pattern, code_at, code_at + 0x80)
        if at < 0:
            raise ValueError("mutant no_dir_merge: ORA $2101,X not found in slot $21 body")
        if data.find(pattern, at + 1, code_at + 0x80) >= 0:
            raise ValueError("mutant no_dir_merge: ORA $2101,X is not unique in slot $21 body")
        mutant = bytearray(data)
        mutant[at:at + len(pattern)] = bytes([0xEA, 0x09, 0x00])
        mutant_rom = folder / "mutant.pce"
        mutant_rom.write_bytes(bytes(mutant))
        res = run_case(probe, mutant_rom.resolve(), cue.resolve(), GG_KEY_UP)
        failures = contract_failures(res, res["halt"], GG_KEY_UP)
        if not failures:
            raise ValueError("mutant no_dir_merge passed all checks (not detected)")
        if len(failures) != 1 or not failures[0].startswith("A="):
            raise ValueError(f"mutant no_dir_merge rejected by an unrelated check: {failures}")
        evidence["negative_cases"].append({"case": "no_dir_merge",
                                           "base_rom_sha256": evidence["rom_sha256"],
                                           "mutant_rom_sha256": hashlib.sha256(bytes(mutant)).hexdigest(),
                                           "rejected_by": failures[0]})
    (args.rom.parent / "geargrafx-dev-joysns-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    if evidence["failures"]:
        for failure in evidence["failures"]:
            print(f"FAIL {failure['case']}: {failure['failures']}", file=sys.stderr)
        print(f"FAIL EX_JOYSNS DEV real-core: {len(evidence['failures'])}/{len(CASES)} cases failed")
        raise SystemExit(1)
    print(f"PASS EX_JOYSNS DEV real-core: {len(CASES)} cases (pad-1 dir/button nibbles), A/X/Y/SP/"
          f"MPR0-MPR1-MPR7/P(mask ${P_MASK:02X}) end state and RAM sentinel checked; "
          f"{len(evidence['negative_cases'])} mutant rejected by the A check (DEV_EXPERIMENTAL, not ABI)")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV EX_JOYSNS integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
