"""Real Geargrafx run of the multibank $3F dispatcher (Issue #1021, PR #1023).

Exercises the experimental ROM through the DEV API entry $E0BD (Bank0
dispatcher -> MPR6 switch -> Bank1 body -> restore -> caller). Expectations
are this project's own slot-$3F contract (src/overrides/slot_3F.s), NOT the
reference System Card ABI, which stays UNVERIFIED.

Trust boundary (R3-1): the harness builds the trusted experimental ROM
in-harness from project sources. A supplied --rom is executed only after it
passes structural pre-checks AND byte-identity with the trusted build.
RED/fault variants are generated inside the harness from trusted bytes;
no --force/--skip-verify bypass exists.

Guest: SEI, MPR1=$F8 work RAM, caller SP param, MPR2-5/MPR6 sentinels,
D=1/C=1 on purpose, Y preset, $20FE sentinel, LDA #a, JSR $E0BD, stores
A/X/P/Y/SP/sentinel, halts. MPR state is read from the probe cold row.

Witness mode (R3-2): instrumented trusted copy proves same-run Bank1 entry
(A/X/Y at $2212-14, live MPR6=1 at $2215). Exit values come from the caller
guest stores ($2200/01) in the same run; the restore path is covered by the
trusted build verification plus the MPR/X-entry fault injections.

Run: python3 tests/integration/geargrafx_multibank_3f.py --all
Needs the pinned cc65 and Geargrafx core (make setup). Missing tools exit 3.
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
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x3F
ENTRY = 0xE000 + 3 * SLOT
STORE = 0x2200  # $2200 A, $2201 X, $2202 P, $2203 Y, $2205 SP, $2207 $20FE
IMAGE_BYTES = 256 * 1024
BANK_BYTES = 8192
CASES = [(0x00, 0x00), (0x00, 0xFF), (0x01, 0xFF), (0x12, 0x34),
         (0x80, 0x80), (0xFF, 0xFF), (0x10, 0x10)]
Y_PRESET = 0x56
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5, 6: 0xF8}
# Historical RED reference (R2 session): old dispatcher (d8fee1f3) built ROM
# executed A=$12 X=$34 as A=$F8 X=$00 Y=$F8 (MPR6 coincidentally restored).
HISTORICAL_RED = {"base": "d8fee1f3",
                  "rom_sha256": "6228b3deaeb24fde7b800a74957e6b4379bc81e0d582a549834afcb92a1189ce",
                  "observed": {"a": 0xF8, "x": 0x00, "y": 0xF8}}


def guest(reset, entry, a, x, y=Y_PRESET, sp=0xFF):
    code = bytes([0x78,                    # SEI
                  0xA9, 0xF8, 0x53, 0x02,  # LDA #$F8; TAM #$02 -> MPR1 work RAM
                  0xA2, sp, 0x9A,          # LDX #sp; TXS
                  0xA9, 0xF2, 0x53, 0x04,  # MPR2 sentinel
                  0xA9, 0xF3, 0x53, 0x08,  # MPR3
                  0xA9, 0xF4, 0x53, 0x10,  # MPR4
                  0xA9, 0xF5, 0x53, 0x20,  # MPR5
                  0xA9, 0xF8, 0x53, 0x40,  # MPR6 = $F8 (dispatcher must restore)
                  0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                  0xA2, x,                 # LDX #x (multiplier)
                  0xA0, y,                 # LDY #y
                  0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # LDA #$A5; STA $20FE sentinel
                  0xA9, a,                 # LDA #a (multiplicand; sets N/Z)
                  0x20, entry & 0xFF, entry >> 8,  # JSR entry
                  0x8D, 0x00, 0x22,        # STA $2200
                  0x8E, 0x01, 0x22,        # STX $2201
                  0x08, 0x68, 0x8D, 0x02, 0x22,  # PHP; PLA; STA $2202 (P)
                  0x8C, 0x03, 0x22,        # STY $2203
                  0xBA, 0x8E, 0x05, 0x22,  # TSX; STX $2205 (SP)
                  0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # LDA $20FE; STA $2207
                  0x80, 0xFE])             # BRA -2 (included above)
    halt = reset + len(code) - 2  # address of the BRA itself
    return code, halt


def guest_bounds(reset, code_len):
    if not (0xE100 <= reset <= 0xFFF6):
        raise ValueError(f"reset ${reset:04X} outside bank0 body")
    if reset + code_len > 0xFFF6:
        raise ValueError("guest code would overlap vectors/reserved area")


class Mismatch(ValueError):
    pass


class WitnessFailure(Mismatch):
    """Witness gate failure (missing/corrupt markers, anchor loss).

    A subclass of Mismatch so witness failures exit 1 as test failures,
    never exit 3 (BLOCKED/infra). Caught explicitly in main()."""
    pass


def expected(a, x):
    product = a * x
    return product & 0xFF, product >> 8


def expected_p(a):
    return 0x04 | 0x08 | 0x01 | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)


def verify_input_rom(data: bytes, trusted: bytes, code_len: int) -> dict:
    """Fail-closed gate run BEFORE any probe execution. Raises ValueError."""
    if len(data) != IMAGE_BYTES:
        raise ValueError(f"ROM size {len(data)} != {IMAGE_BYTES} (not multibank profile)")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    guest_bounds(reset, code_len)
    if data[BANK_BYTES:2 * BANK_BYTES] == b"\xFF" * BANK_BYTES:
        raise ValueError("bank1 is all padding: single-bank DEV ROM, not the multibank profile")
    entry = data[3 * SLOT + 1] | (data[3 * SLOT + 2] << 8)
    if data[3 * SLOT] != 0x4C or not (0xE100 <= entry < 0xE800):
        raise ValueError(f"$E0BD entry invalid (target ${entry:04X})")
    if data != trusted:
        raise ValueError("ROM differs from the in-harness trusted experimental build")
    return {"reset": reset, "entry": entry}


def check(label, rows, halt, a, x, y=Y_PRESET, sp=0xFF):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp:02X}")
    mpr = cold["mpr"]
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    lo, hi = expected(a, x)
    observed = {"a": s[0], "x": s[1], "p": s[2] & 0xCF, "y": s[3],
                "sp": s[5], "s20fe": s[7],
                "pc": cold["pc"], "mpr": list(cold["mpr"])}
    want = {"a": lo, "x": hi, "p": expected_p(a), "y": y, "sp": sp, "s20fe": 0xA5}
    if {k: observed[k] for k in want} != want:
        raise Mismatch(f"{label}: observed {observed} want {want}")
    return observed


def run_case(probe, base, folder, cue, reset, label, a, x, y=Y_PRESET, sp=0xFF):
    code, halt = guest(reset, ENTRY, a, x, y, sp)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    vsha = hashlib.sha256(bytes(variant)).hexdigest()
    rows = dev.run_probe(probe, rom.resolve(), cue)
    observed = check(label, rows, halt, a, x, y, sp)
    return rows, observed, vsha


def _apply_witness_body(body_text: str) -> str:
    """Insert entry/mpr6 marker stores at the bank1 body entry point.

    Raises WitnessFailure (never assert: this gate must survive `python -O`)
    when the anchor is missing, so a silently uninstrumented body can never
    pass as witnessed."""
    body_anchor = ".export api_slot_3F\napi_slot_3F:\n"
    if body_anchor not in body_text:
        raise WitnessFailure("witness anchor missing: body source moved")
    return body_text.replace(
        body_anchor,
        body_anchor + "    sta $2212          ; WITNESS: body-entry A\n"
                      "    stx $2213          ; WITNESS: body-entry X\n"
                      "    sty $2214          ; WITNESS: body-entry Y\n"
                      "    tma6               ; WITNESS: live MPR6 (A clobbered)\n"
                      "    sta $2215          ; WITNESS: MPR6==1 expected\n"
                      "    lda $2212          ; WITNESS: restore entry A\n")


def validate_witness_markers(markers: dict, a: int, x: int) -> dict:
    """Fail-closed witness check. Raises WitnessFailure on any mismatch, missing
    key or malformed observation (explicit branches: immune to `python -O`)."""
    try:
        got = (markers["entry_a"], markers["entry_x"],
               markers["entry_y"], markers["entry_mpr6"])
    except (KeyError, TypeError) as e:
        raise WitnessFailure(f"witness markers missing/malformed: {e}")
    want = (a, x, Y_PRESET, 1)
    if tuple(got) != tuple(want):
        raise WitnessFailure(f"witness mismatch: observed {tuple(got)} want {want}")
    for k in ("entry_a", "entry_x", "entry_y", "entry_mpr6"):
        v = markers[k]
        if not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 0xFF):
            raise WitnessFailure(f"witness {k} not a byte: {v!r}")
    return dict(markers)


def witness_variants():
    """Instrumented trusted copy: body stores entry A/X/Y at $2212-14 and live
    MPR6 at $2215, then restores entry A. Dispatcher is UNCHANGED (bank0
    overlay floor preserved); exit values are proven by the guest stores plus
    the restore-path faults. Stores use the MPR1 work-RAM window; no stack,
    flag-contract or MPR changes (entry N/Z is recomputed by the body)."""
    from build_multibank_experimental import BANK1_SRC
    return {"body": _apply_witness_body(BANK1_SRC.read_text(encoding="utf-8"))}


def red_variants(trusted: bytes):
    """Synthetic REDs reproducing historical violation classes (1-byte patches).
    R-AIN: Amult fetch redirected (multiplicand ignored, cf. old LDA #1 bug).
    R-MPR: MPR restore retargeted (MPR leak class)."""
    out = []
    b0end = 3 * SLOT
    e = trusted[b0end + 1] | (trusted[b0end + 2] << 8)
    base = e - 0xE000
    v = bytearray(trusted)
    i = bytes(v).index(bytes([0xBD, 0x03, 0x21]), base)
    v[i + 1] = 0x02  # lda $2103,x (Amult) -> lda $2102,x (Xmult again)
    out.append(("R-AIN", bytes(v),
                "Amult fetch destroyed (historical class: TAY/LDA#1/TYA)"))
    v = bytearray(trusted)
    j = bytes(v).index(bytes([0x53, 0x40]), base + 30)
    v[j + 1] = 0x20  # restore tam #$40 -> tam #$20 (MPR6 never restored)
    out.append(("R-MPR", bytes(v), "MPR6 restore retargeted (MPR leak class)"))
    return out


def fault_variants(trusted: bytes):
    """Four controlled faults (all length-preserving, 1-2 byte patches)."""
    out = []
    b0 = bytearray(trusted[:BANK_BYTES])
    e = b0[3 * SLOT + 1] | (b0[3 * SLOT + 2] << 8)
    base = e - 0xE000
    jsr = bytes(b0).index(bytes([0x20, 0x00, 0xC0]), base)
    v = bytearray(trusted)
    i = bytes(b0).rindex(bytes([0xA9, 0x01]), base, jsr)
    v[i + 1] = 0x02  # MPR6 = bank2 (padding): wrong-bank class
    out.append(("F-bank", bytes(v), "expect no-halt (padding executed)"))
    v = bytearray(trusted)
    j = bytes(b0).index(bytes([0x53, 0x40]), jsr)
    v[j + 1] = 0x20
    out.append(("F-mpr", bytes(v), "expect MPR mismatch"))
    v = bytearray(trusted)
    k = bytes(b0).index(bytes([0x53, 0x40, 0xFA]), jsr)
    v[k + 2] = 0xEA  # plx (result high) -> nop
    out.append(("F-X", bytes(v), "expect failure (result corrupted)"))
    v = bytearray(trusted)
    v[3 * SLOT + 1] ^= 0xFF  # table entry low byte
    out.append(("F-entry", bytes(v), "expect no-halt (wrong entry)"))
    return out


def git_state():
    """(commit, tree, clean) of the harness checkout; None-fields on failure."""
    def _out(*a):
        try:
            r = subprocess.run(["git", *a], cwd=ROOT, capture_output=True,
                               text=True, timeout=30)
            if r.returncode != 0:
                return None
            return r.stdout.strip()
        except Exception:
            return None
    commit = _out("rev-parse", "HEAD") or None
    tree = None
    _wt = _out("write-tree")
    if _wt:
        tree = _wt
    dirty = _out("status", "--porcelain")
    clean = (dirty == "") if (commit and dirty is not None) else None
    return {"commit": commit, "tree": tree, "clean": clean}


def tool_revisions():
    try:
        deps = json.loads((ROOT / "tools" / "dependencies.json").read_text())
        return {"cc65": deps["cc65"]["revision"],
                "geargrafx": deps.get("geargrafx", {}).get("revision")}
    except Exception:
        return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=None,
                        help="optional supplied ROM; verified against trusted build")
    parser.add_argument("--mode", default="debug", choices=("debug", "release"))
    parser.add_argument("--witness", action="store_true")
    parser.add_argument("--red", action="store_true")
    parser.add_argument("--faults", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    if args.all:
        args.witness = args.red = args.faults = True
    import datetime as _dt
    from build_multibank_experimental import run_profile
    evidence = {"argv": sys.argv, "git": git_state(),
                "run_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "tools": tool_revisions(),
                "mode": args.mode, "cases": [], "witness": [], "red": [],
                "faults": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb3f-") as tmp:
            build_dir = Path(tmp) / "trusted"
            trusted_rom = run_profile(build_dir, args.mode)
            trusted = trusted_rom.read_bytes()
            evidence["trusted_sha256"] = hashlib.sha256(trusted).hexdigest()
            evidence["historical_red"] = HISTORICAL_RED
            supplied = args.rom.read_bytes() if args.rom else trusted
            evidence["supplied_sha256"] = hashlib.sha256(supplied).hexdigest()
            evidence["supplied_is_trusted"] = (supplied == trusted)
            code_len = len(guest(0xE000, ENTRY, 0, 0)[0])
            info = verify_input_rom(supplied, trusted, code_len)
            reset = info["reset"]
            base = supplied
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)
            evidence["probe"] = str(probe)
            try:
                evidence["probe_sha256"] = hashlib.sha256(
                    Path(probe).read_bytes()).hexdigest()
            except OSError:
                evidence["probe_sha256"] = None
            for a, x in CASES:
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mb-{a:02x}-{x:02x}", a, x)
                lo, hi = expected(a, x)
                evidence["cases"].append({"a": a, "x": x, "y": Y_PRESET, "sp": 0xFF,
                                          "expected": {"a": lo, "x": hi},
                                          "observed": obs, "variant_sha256": vsha})
            _, obs, vsha = run_case(probe, base, folder, cue, reset, "mb-y00",
                              0x12, 0x34, y=0x00)
            evidence["cases"].append({"a": 0x12, "x": 0x34, "y": 0x00, "sp": 0xFF,
                                      "observed": obs, "variant_sha256": vsha})
            for sp in (0x0D, 0x80):
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"mbsp-{sp:02x}", 0x25, 0x5B, sp=sp)
                evidence["cases"].append({"a": 0x25, "x": 0x5B, "y": Y_PRESET,
                                          "sp": sp, "observed": obs, "variant_sha256": vsha})
            if args.witness:
                wdir = Path(tmp) / "witness"
                wrom = run_profile(wdir, args.mode,
                                   variant_sources=witness_variants())
                wbytes = wrom.read_bytes()
                evidence["witness_build_sha256"] = hashlib.sha256(wbytes).hexdigest()
                for a, x in ((0x12, 0x34), (0xFF, 0xFF)):
                    code, halt = guest(reset, ENTRY, a, x)
                    variant = bytearray(wbytes)
                    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom = folder / f"wit-{a:02x}-{x:02x}.pce"
                    rom.write_bytes(variant)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    obs = check(f"wit-{a:02x}-{x:02x}", rows, halt, a, x)
                    s = bytes.fromhex(next(
                        r for r in rows if r["phase"] == "cold")["work_ram_0200_hex"])
                    markers = {"entry_a": s[0x12], "entry_x": s[0x13],
                               "entry_y": s[0x14], "entry_mpr6": s[0x15]}
                    validate_witness_markers(markers, a, x)
                    evidence["witness"].append(
                        {"a": a, "x": x, "markers": markers, "observed": obs,
                         "variant_sha256": hashlib.sha256(variant).hexdigest()})
            if args.red:
                for name, variant, note in red_variants(trusted):
                    code, halt = guest(reset, ENTRY, 0x12, 0x34)
                    rom = folder / f"{name}.pce"
                    vb = bytearray(variant)
                    vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom.write_bytes(vb)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    try:
                        check(name, rows, halt, 0x12, 0x34)
                        raise AssertionError(f"{name}: NOT detected")
                    except (Mismatch, ValueError) as e:
                        evidence["red"].append(
                            {"name": name, "note": note, "detected": str(e),
                             "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
            if args.faults:
                for name, variant, note in fault_variants(trusted):
                    code, halt = guest(reset, ENTRY, 0x12, 0x34)
                    rom = folder / f"{name}.pce"
                    vb = bytearray(variant)
                    vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
                    rom.write_bytes(vb)
                    rows = dev.run_probe(probe, rom.resolve(), cue)
                    try:
                        check(name, rows, halt, 0x12, 0x34)
                        raise AssertionError(f"{name}: NOT detected")
                    except (Mismatch, ValueError) as e:
                        evidence["faults"].append(
                            {"name": name, "note": note, "detected": str(e),
                             "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
    except Mismatch as e:
        evidence["failures"].append(str(e))
        print(f"RED/MISMATCH: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except AssertionError as e:
        evidence["failures"].append(f"witness/red/fault failure: {e}")
        print(f"WITNESS FAILURE: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    print(f"GREEN: {len(evidence['cases'])} cases, "
          f"witness={len(evidence['witness'])} red={len(evidence['red'])} "
          f"faults={len(evidence['faults'])}")
    if args.out:
        args.out.write_text(json.dumps(evidence, indent=1) + "\n")
    else:
        print(json.dumps(evidence, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
