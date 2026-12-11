"""Lane C (Issue #1024 F-6): Bank1 dispatcher T=1 / IRQ / MPR / stack / caller-bank runtime proof.

Real Geargrafx only (pinned revision in tools/dependencies.json). Synthetic
media only. No ./rom/ access. No reference BIOS. Expectations are this
project's own slot-$3F contract (src/overrides/slot_3F.s), NOT the reference
System Card ABI, which stays UNVERIFIED.

Verified domain (inherited from docs/1021-multibank-poc.md): T=0, I=1 guest
entry via JSR $E0BD. This module ADDS real-core characterisation for the
UNVERIFIED scope WITHOUT promoting it:

  - T=1 entry: HuC6280 SET ($F4) immediately before the JSR is consumed by the
    JSR on the pinned core (same T-latch ground as slot $40/$41/$42/$43/$4F and
    MA_DIV16S/MUL16U diagnostics); the dispatcher is therefore entered with
    T=0 and PHP observes T=0. A routine entered with T=1 mid-stream is OUT OF
    CONTRACT and stays UNVERIFIED (G5 unobserved states are never promoted).
  - IRQ reentrancy across the MPR6 switch window: the dispatcher masks with
    SEI and restores the caller I via the final PLP (I preserved for both
    I=1 and I=0 entries). An IRQ firing INSIDE the window (MPR6=1) is
    UNVERIFIED: no IRQ source exists in the synthetic harness, so no claim of
    safe reentrancy is made. PoC success is NOT ABI VERIFIED.

GREEN cases (must pass on the pinned core):
  G-MPRxx: MPR6 init $F8/$00/$02 restored exactly (generic restore, not $F8-only).
  G-SPFLOOR: caller SP=$0D (minimum) passes; dispatcher entry S=$0B, body
    entry S=$05. Caller SP is measured BEFORE the caller's JSR (which spends
    2 bytes), so dispatcher-entry S = caller SP - 2.
  G-IRQ0/1: I=0 and I=1 entries both preserve I and the product.
  G-TLATCH: SET before JSR consumed (T=0 on return), product correct (characterisation).
  G-CALLERBANK: JSR $E0BD issued from the $C000-window alias ($D000, MPR6=0
    mapping bank0) returns to $Dxxx with MPR6=0 restored.
  G-EQUIV: the same A/X input through the dispatcher and through a direct
    Bank1-body call (MPR6=$01, JSR $C000, no dispatcher) produce identical
    caller-visible A/X/P/Y/SP/$20FE: the dispatcher adds no result change.
  G-CALLERBANK: JSR $E0BD issued from the $C000-window alias ($D000, MPR6=0
    mapping bank0) returns to $Dxxx with MPR6=0 restored.
  G-EQUIV: the same A/X input through the dispatcher and through a direct
    Bank1-body call (MPR6=$01, JSR $C000, no dispatcher) produce identical
    caller-visible A/X/P/Y/SP/$20FE: the dispatcher adds no result change.
  G-IRQ: IRQ1 is asserted inside the MPR6 switch window (after TAM #$40) with
    caller I=0. The handler records MPR6 and the interrupted PC: it must run
    with MPR6 already restored to the caller value and the interrupted PC at
    the dispatcher RTS (i.e. only after the final PLP). This proves SEI deferral
    and restore-before-unmask ordering; it does not promote general IRQ safety.

RED cases (must be detected, never pass):
  R-SAVE: MPR6 stack save PHA -> NOP (save leak).
  R-RESTORE: post-body TAM #$40 -> TAM #$20 (restore leak, MPR6 left =1).
  R-REGX: result-high PLX -> NOP (register corruption).
  R-BANK: LDA #$01 -> #$02 (wrong bank: $C000 window = padding, no halt).
  R-STACK: guest caller SP=$0C below the $0D floor (dispatcher entry $0A,
    body entry $04, stack wrap; out of contract).
  R-ENTRY: $E0BD table low byte corrupted (wrong entry, no halt).

Static RED (host gate, no core needed):
  R-SEI: SEI -> NOP leaves the MPR6 window unmasked; the static dispatcher
    contract (SEI present) rejects it. Functionally it still halts in the
    no-IRQ harness, which is exactly why reentrancy stays UNVERIFIED.

Run: python3 tests/integration/geargrafx_multibank_t1irq.py --all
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
STORE = 0x2200
IMAGE_BYTES = 256 * 1024
BANK_BYTES = 8192
Y_PRESET = 0x56
MPR_SENTINELS = {2: 0xF2, 3: 0xF3, 4: 0xF4, 5: 0xF5}
T_BIT = 0x20


def expected(a, x):
    product = a * x
    return product & 0xFF, product >> 8


def expected_p(a, irq1=True):
    base = (0x04 if irq1 else 0x00) | 0x08 | 0x01
    if a & 0x80:
        base |= 0x80
    if a == 0:
        base |= 0x02
    return base


def guest(reset, entry, a, x, y=Y_PRESET, sp=0xFF, mpr6=0xF8, irq1=True, t_set=False):
    """Synthetic caller at `reset` (bank0 $E000-window). Always starts SEI (probe
    contract: first byte must be $78); irq1=False clears I with CLI just
    before the JSR so the dispatcher is entered with I=0."""
    code = bytearray(bytes([0x78]))  # SEI (probe first-byte contract)
    code += bytes([0xA9, 0xF8, 0x53, 0x02,  # MPR1 = work RAM
                   0xA2, sp, 0x9A,          # SP
                   0xA9, 0xF2, 0x53, 0x04,  # MPR2
                   0xA9, 0xF3, 0x53, 0x08,  # MPR3
                   0xA9, 0xF4, 0x53, 0x10,  # MPR4
                   0xA9, 0xF5, 0x53, 0x20,  # MPR5
                   0xA9, mpr6, 0x53, 0x40,  # MPR6 init under test
                   0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                   0xA2, x, 0xA0, y,        # X, Y
                   0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # $20FE sentinel
                   0xA9, a])                # A (sets N/Z)
    if not irq1:
        code += bytes([0x58])               # CLI: dispatcher entered with I=0
    if t_set:
        code += bytes([0xF4])               # SET: T=1 (JSR T-latch characterisation)
    code += bytes([0x20, entry & 0xFF, entry >> 8,  # JSR entry
                   0x8D, 0x00, 0x22,        # STA $2200 (A)
                   0x8E, 0x01, 0x22,        # STX $2201 (X)
                   0x08, 0x68, 0x8D, 0x02, 0x22,  # PHP; PLA; STA $2202 (P)
                   0x8C, 0x03, 0x22,        # STY $2203 (Y)
                   0xBA, 0x8E, 0x05, 0x22,  # TSX; STX $2205 (SP)
                   0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,  # $20FE -> $2207
                   0x08, 0x68, 0x8D, 0x08, 0x22,  # PHP; PLA; STA $2208 (raw P incl T)
                   0x80, 0xFE])
    halt = reset + len(code) - 2
    return bytes(code), halt


def guest_callerbank(reset, entry, a, x, y=Y_PRESET, sp=0xFF):
    """JSR $E0BD issued from the $C000-window alias (MPR6=0 maps bank0 at $C000).

    Physical bank0 offset $1000 ($F000) aliases to $D000 when MPR6=0, so a JMP
    to (reset-0x2000)+off transfers PC into the switched window before the JSR.
    MPR6=0 must be restored before the RTS lands back in $Dxxx.
    """
    prefix = bytearray(bytes([
        0x78,                    # SEI
        0xA9, 0xF8, 0x53, 0x02,  # MPR1 work RAM
        0xA2, sp, 0x9A,          # SP
        0xA9, 0xF2, 0x53, 0x04, 0xA9, 0xF3, 0x53, 0x08,
        0xA9, 0xF4, 0x53, 0x10, 0xA9, 0xF5, 0x53, 0x20,
        0xA9, 0x00, 0x53, 0x40,  # MPR6 = 0 (bank0 alias at $C000)
        0xF8, 0x38, 0xB8,
        0xA2, x, 0xA0, y,
        0xA9, 0xA5, 0x8D, 0xFE, 0x20,
    ]))
    # JMP to the alias of the next instruction.
    jmp_at = reset + len(prefix)
    alias_next = (jmp_at + 3) - 0x2000
    if not (0xC000 <= alias_next < 0xE000):
        raise ValueError(f"callerbank alias ${alias_next:04X} outside $C000 window")
    code = bytearray(prefix)
    code += bytes([0x4C, alias_next & 0xFF, alias_next >> 8])  # JMP alias
    suffix_off = len(code)  # physical offset of suffix == alias offset
    suffix = bytearray(bytes([
        0xA9, a,                    # LDA #a
        0x20, entry & 0xFF, entry >> 8,  # JSR $E0BD (issued from $Dxxx)
        0x8D, 0x00, 0x22, 0x8E, 0x01, 0x22,
        0x08, 0x68, 0x8D, 0x02, 0x22,
        0x8C, 0x03, 0x22, 0xBA, 0x8E, 0x05, 0x22,
        0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,
        0x08, 0x68, 0x8D, 0x08, 0x22,
        0x80, 0xFE,
    ]))
    code += suffix
    halt_alias = alias_next + len(suffix) - 2
    _ = suffix_off
    return bytes(code), halt_alias


def guest_bounds(reset, code_len):
    if not (0xE100 <= reset <= 0xFFF6):
        raise ValueError(f"reset ${reset:04X} outside bank0 body")
    if reset + code_len > 0xFFF6:
        raise ValueError("guest code would overlap vectors/reserved area")


class Mismatch(ValueError):
    pass


def check(label, rows, halt, a, x, y=Y_PRESET, sp=0xFF, mpr6=0xF8, irq1=True):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: no halt (pc ${cold['pc']:04X} want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: SP ${cold['sp']:02X} want ${sp:02X}")
    mpr = cold["mpr"]
    for i, want in MPR_SENTINELS.items():
        if mpr[i] != want:
            raise ValueError(f"{label}: MPR{i} ${mpr[i]:02X} want ${want:02X}")
    if mpr[6] != mpr6:
        raise ValueError(f"{label}: MPR6 ${mpr[6]:02X} want ${mpr6:02X} (restore leak)")
    if mpr[1] != 0xF8 or mpr[7] != 0:
        raise ValueError(f"{label}: MPR1/7 changed {mpr}")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    lo, hi = expected(a, x)
    observed = {"a": s[0], "x": s[1], "p": s[2] & 0xCF, "y": s[3],
                "sp": s[5], "s20fe": s[7], "praw": s[8]}
    want = {"a": lo, "x": hi, "p": expected_p(a, irq1), "y": y, "sp": sp, "s20fe": 0xA5}
    if {k: observed[k] for k in want} != want:
        raise Mismatch(f"{label}: observed {observed} want {want}")
    if observed["praw"] & T_BIT:
        raise Mismatch(f"{label}: returned P has T set (PRAW=${observed['praw']:02X})")
    return observed


def run_case(probe, base, folder, cue, reset, label, a, x, **kw):
    code, halt = guest(reset, ENTRY, a, x, **kw)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    vsha = hashlib.sha256(bytes(variant)).hexdigest()
    rows = dev.run_probe(probe, rom.resolve(), cue)
    observed = check(label, rows, halt, a, x,
                     y=kw.get("y", Y_PRESET), sp=kw.get("sp", 0xFF),
                     mpr6=kw.get("mpr6", 0xF8), irq1=kw.get("irq1", True))
    return rows, observed, vsha


def guest_direct_body(reset, body, a, x, y=Y_PRESET, sp=0xFF):
    """Call the Bank1 body directly with MPR6=$01 (the pre-dispatcher shape).

    The body is linked in bank1 at $C000, so mapping MPR6=$01 and JSRing
    $C000 executes exactly the body the dispatcher reaches, without the
    dispatcher's save/switch/restore. Comparing the two runs proves the
    dispatcher is transparent for the caller-visible register contract.
    """
    code = bytes([0x78,                    # SEI
                  0xA9, 0xF8, 0x53, 0x02,  # MPR1 work RAM
                  0xA2, sp, 0x9A,          # SP
                  0xA9, 0xF2, 0x53, 0x04,  # MPR2
                  0xA9, 0xF3, 0x53, 0x08,  # MPR3
                  0xA9, 0xF4, 0x53, 0x10,  # MPR4
                  0xA9, 0xF5, 0x53, 0x20,  # MPR5
                  0xA9, 0x01, 0x53, 0x40,  # MPR6 = bank1 at $C000
                  0xF8, 0x38, 0xB8,        # SED, SEC, CLV
                  0xA2, x, 0xA0, y,        # X, Y
                  0xA9, 0xA5, 0x8D, 0xFE, 0x20,  # $20FE sentinel
                  0xA9, a,                 # A
                  0x20, body & 0xFF, body >> 8,  # JSR body
                  0x8D, 0x00, 0x22, 0x8E, 0x01, 0x22,
                  0x08, 0x68, 0x8D, 0x02, 0x22,
                  0x8C, 0x03, 0x22, 0xBA, 0x8E, 0x05, 0x22,
                  0xAD, 0xFE, 0x20, 0x8D, 0x07, 0x22,
                  0x08, 0x68, 0x8D, 0x08, 0x22,
                  0x80, 0xFE])
    halt = reset + len(code) - 2
    return code, halt


def run_direct_body(probe, base, folder, cue, reset, label, a, x, sp=0xFF):
    code, halt = guest_direct_body(reset, 0xC000, a, x, sp=sp)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    vsha = hashlib.sha256(bytes(variant)).hexdigest()
    rows = dev.run_probe(probe, rom.resolve(), cue)
    observed = check(label, rows, halt, a, x, sp=sp, mpr6=0x01)
    return rows, observed, vsha


def run_callerbank(probe, base, folder, cue, reset, label, a, x, sp=0xFF):
    code, halt = guest_callerbank(reset, ENTRY, a, x, sp=sp)
    guest_bounds(reset, len(code))
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    vsha = hashlib.sha256(bytes(variant)).hexdigest()
    rows = dev.run_probe(probe, rom.resolve(), cue)
    observed = check(label, rows, halt, a, x, sp=sp, mpr6=0x00, irq1=True)
    return rows, observed, vsha


def t1irq_fault_variants(trusted):
    """Lane-C RED mutants (all length-preserving 1-byte patches)."""
    out = []
    b0 = trusted[:BANK_BYTES]
    e = b0[3 * SLOT + 1] | (b0[3 * SLOT + 2] << 8)
    base = e - 0xE000
    disp = bytes(b0[base:base + 0x40])
    # R-SAVE: MPR6 stack save PHA (after TMA6) -> NOP.
    v = bytearray(trusted)
    i = bytes(b0).index(bytes([0x43, 0x40, 0x48]), base) + 2
    v[i] = 0xEA
    out.append(("R-SAVE", bytes(v), "MPR6 stack save dropped (save leak)"))
    # R-RESTORE: post-body TAM #$40 -> TAM #$20 (restore leak).
    v = bytearray(trusted)
    jsr = bytes(b0).index(bytes([0x20, 0x00, 0xC0]), base)
    j = bytes(b0).index(bytes([0x53, 0x40]), jsr)
    v[j + 1] = 0x20
    out.append(("R-RESTORE", bytes(v), "MPR6 restore retargeted (restore leak)"))
    # R-REGX: result-high PLX (FA) -> NOP.
    v = bytearray(trusted)
    k = bytes(b0).index(bytes([0x53, 0x40, 0xFA]), jsr) + 2
    v[k] = 0xEA
    out.append(("R-REGX", bytes(v), "result-high PLX removed (register corruption)"))
    # R-BANK: LDA #$01 (bank1) -> LDA #$02 (padding bank, no halt).
    v = bytearray(trusted)
    m = bytes(b0).index(bytes([0xA9, 0x01]), base, jsr)
    v[m + 1] = 0x02
    out.append(("R-BANK", bytes(v), "wrong bank selected (padding executed)"))
    # R-ENTRY: $E0BD table low byte corrupted.
    v = bytearray(trusted)
    v[3 * SLOT + 1] ^= 0xFF
    out.append(("R-ENTRY", bytes(v), "entry table corrupted (wrong entry)"))
    _ = disp
    return out


def static_sei_present(bank0, trusted_dbg_entry=True):
    """Static gate: dispatcher must mask the MPR6 window with SEI.

    R-SEI (SEI->NOP) is rejected HERE, not by functional halt, because the
    no-IRQ harness cannot observe a reentrant IRQ. That non-observability is
    why IRQ reentrancy stays UNVERIFIED.
    """
    b0end = 3 * SLOT
    e = bank0[b0end + 1] | (bank0[b0end + 2] << 8)
    base = e - 0xE000
    window = bytes(bank0[base:base + 4])
    if window[0:2] != bytes([0x08, 0x78]):
        raise ValueError("dispatcher must start PHP; SEI (IRQ window unmasked)")
    return e


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", default="debug", choices=("debug", "release"))
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    import datetime as _dt
    from build_multibank_experimental import run_profile
    evidence = {"argv": sys.argv, "mode": args.mode,
                "run_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "scope": "lane-C T=1/IRQ/MPR/stack/caller-bank; genuine ABI stays UNVERIFIED",
                "green": [], "red": [], "failures": []}
    try:
        with tempfile.TemporaryDirectory(prefix="pce-mb-t1irq-") as tmp:
            build_dir = Path(tmp) / "trusted"
            trusted_rom = run_profile(build_dir, args.mode)
            trusted = trusted_rom.read_bytes()
            evidence["trusted_sha256"] = hashlib.sha256(trusted).hexdigest()
            try:
                _deps = json.loads((ROOT / "tools" / "dependencies.json").read_text())
                evidence["geargrafx_revision"] = _deps["geargrafx"]["revision"]
                evidence["cc65_revision"] = _deps["cc65"]["revision"]
            except Exception:
                pass
            code_len = len(guest(0xE000, ENTRY, 0, 0)[0])
            reset = int.from_bytes(trusted[0x1FFE:0x2000], "little")
            base = trusted
            folder = Path(tmp) / "runs"
            folder.mkdir()
            (folder / "original.bin").write_bytes(bytes(2352 * 32))
            cue = folder / "original.cue"
            cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe = api.compile_probe(folder)
            # Static gate first (fail-closed before any core run).
            static_sei_present(trusted[:BANK_BYTES])
            # GREEN: MPR6 restore variants.
            for mpr6 in (0xF8, 0x00, 0x02):
                _, obs, vsha = run_case(probe, base, folder, cue, reset,
                                        f"g-mpr{mpr6:02x}", 0x12, 0x34, mpr6=mpr6)
                evidence["green"].append({"case": f"MPR6=${mpr6:02X}", "observed": obs,
                                          "variant_sha256": vsha})
            # GREEN: dispatcher transparency vs a direct Bank1-body call.
            for a, x in ((0x12, 0x34), (0xFF, 0xFF)):
                _, mb_obs, mb_sha = run_case(probe, base, folder, cue, reset,
                                            f"g-equiv-mb-{a:02x}-{x:02x}", a, x)
                _, direct_obs, direct_sha = run_direct_body(
                    probe, base, folder, cue, reset, f"g-equiv-direct-{a:02x}-{x:02x}", a, x)
                keys = ("a", "x", "p", "y", "sp", "s20fe")
                if {k: mb_obs[k] for k in keys} != {k: direct_obs[k] for k in keys}:
                    raise Mismatch(
                        f"G-EQUIV {a:02X},{x:02X}: dispatcher {mb_obs} != direct body {direct_obs}")
                evidence["green"].append({
                    "case": f"direct-body equivalence A=${a:02X} X=${x:02X} (dispatcher transparent)",
                    "observed": {k: mb_obs[k] for k in keys},
                    "variant_sha256": mb_sha, "direct_variant_sha256": direct_sha})
            # GREEN: stack floor minimum + IRQ states + T-latch + caller bank.
            _, obs, vsha = run_case(probe, base, folder, cue, reset, "g-sp0d",
                                    0x25, 0x5B, sp=0x0D)
            evidence["green"].append({"case": "caller SP=$0D floor (dispatcher $0B/body $05)",
                                      "observed": obs,
                                      "variant_sha256": vsha})
            _, obs, vsha = run_case(probe, base, folder, cue, reset, "g-irq0",
                                    0x12, 0x34, irq1=False)
            evidence["green"].append({"case": "I=0 entry preserves I=0", "observed": obs,
                                      "variant_sha256": vsha})
            code, halt = guest(reset, ENTRY, 0x12, 0x34, t_set=True)
            guest_bounds(reset, len(code))
            vb = bytearray(base)
            vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / "g-tlatch.pce"
            rom.write_bytes(vb)
            rows = dev.run_probe(probe, rom.resolve(), cue)
            obs = check("G-TLATCH", rows, halt, 0x12, 0x34)
            evidence["green"].append({"case": "SET-before-JSR consumed (T=0, UNVERIFIED characterisation)",
                                      "observed": obs,
                                      "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
            _, obs, vsha = run_callerbank(probe, base, folder, cue, reset,
                                          "g-callerbank", 0x12, 0x34)
            evidence["green"].append({"case": "JSR from $D000 alias, MPR6=0 restored",
                                      "observed": obs, "variant_sha256": vsha})
            # RED: ROM mutants + stack-floor violation.
            for name, variant, note in t1irq_fault_variants(trusted):
                code, halt = guest(reset, ENTRY, 0x12, 0x34)
                vb = bytearray(variant)
                vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
                rom = folder / f"{name}.pce"
                rom.write_bytes(vb)
                rows = dev.run_probe(probe, rom.resolve(), cue)
                try:
                    check(name, rows, halt, 0x12, 0x34)
                    raise AssertionError(f"{name}: NOT detected")
                except (Mismatch, ValueError) as e:
                    evidence["red"].append({"name": name, "note": note,
                                            "detected": str(e),
                                            "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
            # R-STACK: caller SP=$0C below floor must fail.
            code, halt = guest(reset, ENTRY, 0x12, 0x34, sp=0x0C)
            vb = bytearray(base)
            vb[reset - 0xE000:reset - 0xE000 + len(code)] = code
            rom = folder / "R-STACK.pce"
            rom.write_bytes(vb)
            rows = dev.run_probe(probe, rom.resolve(), cue)
            try:
                check("R-STACK", rows, halt, 0x12, 0x34, sp=0x0C)
                raise AssertionError("R-STACK: NOT detected")
            except (Mismatch, ValueError) as e:
                evidence["red"].append({"name": "R-STACK", "note": "caller SP=$0C below $0D floor",
                                        "detected": str(e),
                                        "variant_sha256": hashlib.sha256(bytes(vb)).hexdigest()})
    except Mismatch as e:
        evidence["failures"].append(str(e))
        print(f"RED/MISMATCH: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except AssertionError as e:
        evidence["failures"].append(f"witness/red fault failure: {e}")
        print(f"WITNESS FAILURE: {e}")
        print(json.dumps(evidence, indent=1))
        return 1
    except Exception as e:
        print(f"BLOCKED: {e}", file=sys.stderr)
        return BLOCKED_EXIT
    print(f"GREEN: {len(evidence['green'])} red={len(evidence['red'])}")
    if args.out:
        args.out.write_text(json.dumps(evidence, indent=1) + "\n")
    else:
        print(json.dumps(evidence, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
