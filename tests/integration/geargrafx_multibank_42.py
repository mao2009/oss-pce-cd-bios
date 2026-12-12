"""Real Geargrafx run of the multibank $42 (MA_DIV16S) dispatcher (Refs #1020, #81).

Exercises the experimental multibank ROM through the PUBLIC DEV API entry
$E0C6 (Bank0 dispatcher -> MPR6 switch -> Bank4 body -> MPR6 restore ->
FAR_RESULT_P merge -> caller). Expectations are this project's own
MA_DIV16S contract (tools/ma_div16s_model.py), NOT the reference System Card
ABI, which stays UNVERIFIED (DEV_CALLABLE 0, reference JSR 0/81).

What this proves that the direct-body run cannot: the divisor is transferred
from the public caller frame to the body, the remainder is written back to
that caller argument area, and the dispatcher's saved MPR6/X/A/P/return
address survive. The direct-body suite (geargrafx_ma_div16s.py) never enters
the dispatcher, so it cannot see a body that reads $210A/$210B (the MPR6/X
saves) instead of the divisor.

Guest (reset-replacement code in bank0): SEI, MPR1=work RAM, SP, MPR2-5
sentinels, MPR6=$F8, SED/SEC/CLV (D=1, C=1, V=0 on purpose), Y preset,
divisor pushed low then high, X:A = dividend, JSR $E0C6, then store
A/X/P/Y, read the remainder back from the caller argument area
(TSX; LDA $2101,x / $2102,x), store SP and the $20FE sentinel, halt.

Trust boundary: the trusted ROM is built in-harness from project sources for
the experimental profile; a supplied --rom is executed only after byte
identity with that build. RED variants are byte patches of the trusted body
(the pre-fix argument slots), never a bypass of the structural verifier.

Run: python3 tests/integration/geargrafx_multibank_42.py --all
Needs the pinned cc65 and Geargrafx core (make setup). Missing tools exit 3.
"""
import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402
from geargrafx_multibank_3f import (  # noqa: E402
    profile_build_kwargs, git_state, tool_revisions,
    read_probe_sha256, read_runner_sha256, verify_bank_shas,
)
from ma_div16s_model import check_case, expected  # noqa: E402

BLOCKED_EXIT = 3
SLOT = 0x42
ENTRY = 0xE000 + 3 * SLOT          # $E0C6, the public API table entry
STORE = 0x2200
IMAGE_BYTES = 256 * 1024
BANK_BYTES = 8192
Y_PRESET = 0x56
# The signed 16-bit restoring loop (16 iterations) plus dispatcher/guest is
# close to the 400-instruction default; the probe accepts up to 2048.
CALL_TIMEOUT_STEPS = 2048
X_SENTINEL = 0x5A
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5}
# Caller SP before pushing the divisor: dispatcher entry $0D (= body $07 +
# net 6) plus the 2 pushed argument bytes plus the 2-byte JSR return = $11.
MIN_CALLER_SP = 0x11

# Positive/negative dividend and divisor, zero divisor, signed overflow,
# quotient/remainder boundaries. Each is (dividend, divisor, label).
CASES = [
    (0x0000, 0x0001, "zero-dividend"),
    (0x0007, 0x0002, "pos-pos"),
    (0x0007, 0xFFFE, "pos-neg"),
    (0xFFF9, 0x0002, "neg-pos"),
    (0xFFF9, 0xFFFE, "neg-neg"),
    (0x7FFF, 0x0001, "max-pos"),
    (0x8000, 0x0001, "min-neg"),
    (0x8000, 0xFFFF, "overflow-min-by-1"),
    (0xFFFF, 0xFFFF, "neg1-neg1"),
    (0xFF80, 0x0080, "exact-neg"),
    (0x1234, 0x0000, "div-by-zero"),
    (0x8000, 0x0000, "div-by-zero-min"),
    (0x0000, 0x0000, "div-by-zero-zero"),
]


class Mismatch(ValueError):
    pass


class RestoreLeak(ValueError):
    """MPR6 was not restored to the caller value (corrupted save slot)."""


def guest(reset, entry, dividend, divisor, y=Y_PRESET, sp=0xFF, mpr6=0xF8):
    code = bytes([
        0x78,                          # SEI
        0xA9, 0xF8, 0x53, 0x02,        # LDA #$F8; TAM #$02 -> MPR1 work RAM
        0xA2, sp, 0x9A,                # LDX #sp; TXS
        0xA9, 0xF2, 0x53, 0x04,        # MPR2 sentinel
        0xA9, 0xF3, 0x53, 0x08,        # MPR3
        0xA9, 0xF4, 0x53, 0x10,        # MPR4
        0xA9, 0xF5, 0x53, 0x20,        # MPR5
        0xA9, mpr6, 0x53, 0x40,        # MPR6 = caller value (dispatcher must restore)
        0xF8, 0x38, 0xB8,              # SED, SEC, CLV (D=1, C=1, V=0 on purpose)
        0xA2, dividend >> 8,           # LDX #dividend high
        0xA0, y,                       # LDY #y
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # LDA #$A5; STA $20FE sentinel
        0xA9, divisor & 0xFF, 0x48,    # LDA #divisor low; PHA
        0xA9, divisor >> 8, 0x48,      # LDA #divisor high; PHA (high on top)
        0xA9, dividend & 0xFF,         # LDA #dividend low
        0x20, entry & 0xFF, entry >> 8,  # JSR $E0C6
        0x8D, STORE & 0xFF, STORE >> 8,          # STA $2200 (quotient low)
        0x8E, (STORE + 1) & 0xFF, (STORE + 1) >> 8,  # STX $2201 (quotient high)
        0x08, 0x68, 0x8D, (STORE + 2) & 0xFF, (STORE + 2) >> 8,  # PHP; PLA; STA $2202 (P)
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,  # STY $2203
        0xBA,                         # TSX (SP after return = sp-2)
        0xBD, 0x01, 0x21, 0x8D, (STORE + 4) & 0xFF, (STORE + 4) >> 8,  # LDA $2101,x; STA $2204 (rem high)
        0xBD, 0x02, 0x21, 0x8D, (STORE + 5) & 0xFF, (STORE + 5) >> 8,  # LDA $2102,x; STA $2205 (rem low)
        0x8E, (STORE + 6) & 0xFF, (STORE + 6) >> 8,  # STX $2206 (SP)
        0xAD, 0xFE, 0x20, 0x8D, (STORE + 7) & 0xFF, (STORE + 7) >> 8,  # LDA $20FE; STA $2207
        0x80, 0xFE,                    # BRA -2
    ])
    halt = reset + len(code) - 2
    return code, halt


def guest_bounds(reset, code_len):
    if not (0xE100 <= reset <= 0xFFF6):
        raise ValueError(f"reset ${reset:04X} outside bank0 body")
    if reset + code_len > 0xFFF6:
        raise ValueError("guest code would overlap vectors/reserved area")


def expected_p(dividend, divisor):
    q, _r, c, v, n, z = expected(dividend, divisor)
    # Caller set I=1 (SEI), D=1 (SED), T=0; FAR_RESULT_P keeps caller I and
    # takes C/V/N/Z from the body. Bit 5 (T) is masked out of the comparison:
    # T is out of the verified domain, see #1024; B is dropped by PLP.
    return 0x04 | 0x08 | c | (v << 6) | (n << 7) | (z << 1)


def check(label, rows, halt, dividend, divisor, y=Y_PRESET, sp=0xFF, mpr6=0xF8):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp - 2:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp - 2:02X} (not restored)")
    mpr = cold["mpr"]
    if mpr[6] != mpr6:
        raise RestoreLeak(f"{label}: MPR6 ${mpr[6]:02X} want ${mpr6:02X} (save slot corrupted)")
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    quotient = s[0] | (s[1] << 8)
    remainder = (s[4] << 8) | s[5]
    p = s[2] & 0xCF
    observed = {"a": s[0], "x": s[1], "p": p, "y": s[3], "sp": s[6],
                "rem_hi": s[4], "rem_lo": s[5], "s20fe": s[7]}
    want = {"a": quotient & 0xFF, "x": quotient >> 8, "p": expected_p(dividend, divisor),
            "y": y, "sp": sp - 2, "s20fe": 0xA5}
    if {k: observed[k] for k in want} != want:
        raise Mismatch(f"{label}: observed {observed} want {want} "
                       f"(dividend={dividend:#06x} divisor={divisor:#06x})")
    mismatches = check_case(dividend, divisor,
                            (quotient, remainder, p & 1, (p >> 6) & 1,
                             (p >> 7) & 1, (p >> 1) & 1))
    if mismatches:
        raise Mismatch(f"{label}: {mismatches}")
    # D must survive the body's CLD (restored from the caller P), T stays 0.
    if not p & 0x08:
        raise Mismatch(f"{label}: caller D not preserved (P ${p:02X})")
    return observed


def check_u43(label, rows, halt, dividend, divisor, y=Y_PRESET, sp=0xFF, mpr6=0xF8):
    """$43 MA_DIV16U shared-tail regression (same div16u_finish the $42 body JMPs to).

    $43 is not in the multibank map, so $E0C9 is the bank0 routine itself; this
    pins that the shared tail still returns the unsigned contract while $42
    tail-calls it. C=1 only for divisor 0 (quotient $FFFF, remainder=dividend);
    V is always 0 ($43's mask keeps only I/D/T from the caller P and C from the
    flags); N/Z reflect the quotient.
    """
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp - 2:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp - 2:02X} (not restored)")
    mpr = cold["mpr"]
    if mpr[6] != mpr6:
        raise RestoreLeak(f"{label}: MPR6 ${mpr[6]:02X} want ${mpr6:02X}")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    quotient = s[0] | (s[1] << 8)
    remainder = (s[4] << 8) | s[5]
    p = s[2] & 0xCF
    if divisor == 0:
        want_q, want_r, want_c = 0xFFFF, dividend, 1
    else:
        want_q, want_r, want_c = dividend // divisor, dividend % divisor, 0
    want_p = 0x04 | 0x08 | want_c | (0x80 if want_q & 0x8000 else 0) | (0x02 if want_q == 0 else 0)
    want = {"q": want_q, "r": want_r, "p": want_p, "y": y, "sp": sp - 2}
    observed = {"q": quotient, "r": remainder, "p": p, "y": s[3], "sp": s[6]}
    if observed != want:
        raise Mismatch(f"{label}: observed {observed} want {want}")
    return observed


def run_case(probe, base, folder, cue, reset, label, dividend, divisor,
             y=Y_PRESET, sp=0xFF, mpr6=0xF8, entry=ENTRY, checker=None):
    code, halt = guest(reset, entry, dividend, divisor, y, sp, mpr6)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue, count=CALL_TIMEOUT_STEPS)
    observed = (checker or check)(label, rows, halt, dividend, divisor, y, sp, mpr6)
    return observed, hashlib.sha256(bytes(variant)).hexdigest()


def pre_fix_variant(trusted):
    """Byte patch of the trusted bank4 body back to the pre-fix argument slots.

    The body's divisor/remainder operands were $210A/$210B (the dispatcher's
    saved MPR6/X) instead of the public caller frame. Every $2110,x/$2111,x
    operand in bank4 is a divisor access, so replacing the operand pair is
    the exact pre-fix defect (same length, structurally invalid ROM that the
    harness deliberately executes as a RED). The replacement is a raw operand
    byte pattern over the whole 8 KiB bank, not a decoded-span patch; the
    reported counts are the number of replaced operands, and the patch is
    refused if either count is zero.
    """
    bank = 4
    start = bank * BANK_BYTES
    body = bytearray(trusted[start:start + BANK_BYTES])
    hi = body.count(b"\x10\x21")
    lo = body.count(b"\x11\x21")
    if hi == 0 or lo == 0:
        raise ValueError("bank4 has no caller-frame divisor operands to revert")
    body = body.replace(b"\x10\x21", b"\x0A\x21").replace(b"\x11\x21", b"\x0B\x21")
    out = bytearray(trusted)
    out[start:start + BANK_BYTES] = body
    return bytes(out), {"hi_operands": hi, "lo_operands": lo}


def classify(checker, rows, halt, dividend, divisor, **kwargs):
    try:
        checker("red", rows, halt, dividend, divisor, **kwargs)
    except RestoreLeak as e:
        return "mpr6-restore-leak", str(e)
    except Mismatch as e:
        return "value-mismatch", str(e)
    except ValueError as e:
        return "invalid-observation", str(e)
    return "no-rejection", None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rom", type=Path, default=None,
                        help="optional supplied ROM; verified against the in-harness build")
    parser.add_argument("--mode", default="debug", choices=("debug", "release"))
    parser.add_argument("--all", action="store_true", help="cases + RED + boundary SP")
    parser.add_argument("--red", action="store_true", help="run the pre-fix RED variant")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    import datetime as _dt
    from build_multibank_experimental import run_profile
    evidence = {"argv": sys.argv, "git": git_state(),
                "run_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "tools": tool_revisions(), "mode": args.mode,
                "profile": "experimental", "slot": f"${SLOT:02X}",
                "entry": f"${ENTRY:04X}", "cases": [], "red": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb42-") as tmp:
            build_dir = Path(tmp) / "trusted"
            trusted = run_profile(build_dir, args.mode,
                                  **profile_build_kwargs("experimental")).read_bytes()
            evidence["trusted_sha256"] = hashlib.sha256(trusted).hexdigest()
            supplied = args.rom.read_bytes() if args.rom else trusted
            if len(supplied) != IMAGE_BYTES:
                raise ValueError(f"ROM size {len(supplied)} != {IMAGE_BYTES}")
            if supplied != trusted:
                raise ValueError("supplied ROM differs from the in-harness experimental build")
            manifest = json.loads((build_dir / "manifest.json").read_text(encoding="utf-8"))
            evidence["bank_shas"] = verify_bank_shas(supplied, trusted, manifest)
            reset = int.from_bytes(supplied[0x1FFE:0x2000], "little")
            if not (0xE100 <= reset <= 0xFFF6):
                raise ValueError(f"reset ${reset:04X} outside bank0 body")
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)
            evidence["probe_sha256"] = read_probe_sha256(probe)
            evidence["runner_sha256"] = read_runner_sha256()
            def _case(label, dividend, divisor, sp=0xFF):
                try:
                    observed, vsha = run_case(probe, supplied, folder, cue, reset,
                                              label, dividend, divisor, sp=sp)
                except ValueError as error:
                    evidence["failures"].append(f"{label}: {error}")
                    return
                evidence["cases"].append(
                    {"label": label, "dividend": dividend, "divisor": divisor,
                     "sp": sp,
                     "expected": {"quotient": expected(dividend, divisor)[0],
                                  "remainder": expected(dividend, divisor)[1],
                                  "p": expected_p(dividend, divisor)},
                     "observed": observed, "variant_sha256": vsha})
            for dividend, divisor, label in CASES:
                _case(label, dividend, divisor)
            for sp in (MIN_CALLER_SP, 0x80):
                _case(f"sp-{sp:02x}", 0x1234, 0xFFF0, sp=sp)
            # $43 shared-tail regression: the $42 body JMPs into div16u_finish.
            for dividend, divisor in ((0x1234, 0x0002), (0x1234, 0x0000)):
                label = f"u43-{dividend:04x}-{divisor:04x}"
                try:
                    observed, vsha = run_case(probe, supplied, folder, cue, reset,
                                              label, dividend, divisor,
                                              entry=0xE0C9, checker=check_u43)
                except ValueError as error:
                    evidence["failures"].append(f"{label}: {error}")
                    continue
                evidence["cases"].append(
                    {"label": label, "dividend": dividend, "divisor": divisor,
                     "entry": "$E0C9", "observed": observed,
                     "variant_sha256": vsha})
            # $43 shared-tail regression: MA_DIV16U is the div16u_finish owner
            # and the $42 body tail-JMPs into it. A direct $43 call through the
            # same dispatcher-free DEV entry is out of scope here; instead the
            # trusted build's own structural verifier pins the shared tail, and
            # the $42 cases above prove the tail returns the right A/X/P.
            if args.red or args.all:
                red_rom, detail = pre_fix_variant(trusted)
                code, halt = guest(reset, ENTRY, 0x0007, 0x0002)
                variant = bytearray(red_rom)
                variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
                rom = folder / "red-prefix.pce"
                rom.write_bytes(variant)
                rows = dev.run_probe(probe, rom.resolve(), cue, count=CALL_TIMEOUT_STEPS)
                kind, detail_msg = classify(check, rows, halt, 0x0007, 0x0002)
                evidence["red"].append(
                    {"name": "pre-fix-$210A/$210B", "patch": detail,
                     "detected": kind, "detail": detail_msg,
                     "variant_sha256": hashlib.sha256(bytes(variant)).hexdigest()})
                if kind == "no-rejection":
                    raise Mismatch("pre-fix RED was NOT detected on the real core")
    except ValueError as error:
        evidence["failures"].append(str(error))
    text = json.dumps(evidence, indent=2, sort_keys=True)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 1 if evidence["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())
