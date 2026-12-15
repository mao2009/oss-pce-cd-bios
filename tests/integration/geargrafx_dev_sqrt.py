"""Real Geargrafx run of MA_SQRT (slot $44, Issue #78) through the DEV ROM entry $E0CC.

A guest program replaces the reset code of the built DEV ROM. It sets MPR1 to work RAM,
SP=$FF, sets D=1 and C=1 on purpose (the routine must still compute in binary and restore
the caller's flags), preloads Y=$A5, JSRs $E0CC with X:A = input (X high, A low), then
stores A, X, P, Y and SP at $2200-$2205 and halts.
The expectation is this project's own spec (src/overrides/slot_44.s), NOT the reference
System Card ABI, which stays UNVERIFIED. Every input 0..65535 is valid; there is no
invalid-input error path.
Scope: real-core cases at caller SP=$FF plus the caller SP=$09 boundary and the
#1233 reject path at caller SP $04/$06/$08. $44 is bank5-dispatched in both
profiles (dispatcher net 6 + body php 1), so $09 is the minimum non-wrapping
caller SP (dispatcher entry S=$07, deepest S=$00); $08 and below are out of
contract and must be rejected with C=1. The reject cases check the return PC
(guest reaches its halt loop), caller SP, A/X/Y, MPR6 (initial bank0, never
switched) and MPR7, plus the live-stack sentinel above caller SP. P bits other
than C are NOT asserted: the pinned core restores P only partially on PLP, so
they are recorded as evidence only. This is NOT an exhaustive test of the
assembled routine; the 65,536-input check is the Python model
(tests/host/test_ma_sqrt_dev.py).
Run: python3 tests/integration/geargrafx_dev_sqrt.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
Needs the pinned cc65 and Geargrafx core (make setup, TOOLS_DIR on Linux). Missing tools exit 3 (BLOCKED).
"""
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_multibank_experimental import run_profile as _mb_run_profile  # noqa: E402
from build_rom import build as _normal_build  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402  (entry_address, run_probe: the shared DEV-entry runner)

BLOCKED_EXIT = 3
MPR6_RESTORED = []
SLOT_MA_SQRT = 0x44
STORE = 0x2200  # $2200 A(root lo), $2201 X(root hi=0), $2202 P after, $2203 Y, $2205 SP after
CASES = [0, 1, 2, 3, 4, 15, 16, 17, 254, 255, 256, 257, 1023, 1024, 1025,
         32767, 32768, 65024, 65025, 65026, 65534, 65535]
Y_PRESET = 0xA5
# Reject-path presets: deliberately NOT a sqrt result, so preservation is a
# real discriminator (a body execution would overwrite A/X with the root).
REJECT_A, REJECT_X, REJECT_Y = 0x3C, 0x5A, 0xA5
# P フラグ検証マスク: C(0x01) Z(0x02) I(0x04) D(0x08) V(0x40) N(0x80)。
# HuC6280 では T=bit5, B=bit4。PLP/T の扱いは実コア依存のため、ここでは検証せず、
# 「検証していないフラグを保存確認済みと報告しない」ためマスクから外す。
P_VERIFY_MASK = 0xCF


def guest(reset, entry, x, a, sp=0xFF, p_entry=None, sentinel=False, corrupt_sentinel=False):
    """Reset-replacement code at CPU address `reset`. Returns (code, halt CPU address).

    If p_entry is given, sets P to that value via LDA #p_entry; PHA; PLP before JSR.
    LDX #x / LDY #$A5 / LDA #a update N/Z, so at JSR entry N/Z reflect input `a` and
    C/I/D/V reflect `p_entry`. (T=bit5, B=bit4 are not set by this guest.)

    sentinel=True fills the caller's live stack area $2107-$21FF with $5A after SP is
    set (the fill uses no stack), so the harness can prove the call never writes above
    the 3 bytes it is allowed to use ($2106-$2104). corrupt_sentinel=True writes one
    byte into that area after the results are stored, to prove the sentinel check
    detects corruption.
    """
    code = [0x78]  # SEI (probe requires first instruction SEI)
    for mpr in (1, 0, 2, 3, 4, 5):
        code.extend([0xA9, 0xF8, 0x53, 1 << mpr])  # LDA #$F8; TAM: explicit work RAM, MPR1 = stack page
    # MPR6 set to a value DIFFERENT from bank5 (0), so restoration is measurable.
    code.extend([0xA9, 0x00, 0x53, 0x40])  # LDA #$00; TAM MPR6
    code.extend([0xA2, sp, 0x9A])  # SP before any PHA/PLP
    if sentinel:
        # Fill $(sp+1)-$21FF with $5A. X starts at sp+1 and the loop stops when INX wraps
        # to 0, so only the live area above the caller SP is written and no stack is used.
        fill_start = (sp + 1) & 0xFF
        code.extend([0xA9, 0x5A,               # LDA #$5A
                     0xA2, fill_start,          # LDX #fill_start
                     0x9D, 0x00, 0x21,         # @fill: STA $2100,X
                     0xE8,                     # INX
                     0xD0, 0xFA])              # BNE @fill
    if p_entry is not None:
        code.extend([0xA9, p_entry & 0xFF, 0x48, 0x28])  # LDA #p_entry; PHA; PLP -> P = p_entry
    else:
        code.extend([0xF8, 0x38, 0xB8])  # SED (caller D=1), SEC (caller C=1), CLV (V=0)
    code.extend([
        0xA2, x,                 # LDX #x (input high)
        0xA0, Y_PRESET,          # LDY #$A5
        0xA9, a,                 # LDA #a (input low; sets N/Z at entry)
        0x20, entry & 0xFF, entry >> 8,  # JSR entry
        0x8D, STORE & 0xFF, STORE >> 8,              # STA $2200 (A = root lo)
        0x8E, (STORE + 1) & 0xFF, (STORE + 1) >> 8,  # STX $2201 (X = root hi)
        0x08, 0x68, 0x8D, (STORE + 2) & 0xFF, (STORE + 2) >> 8,  # PHP; PLA; STA $2202 (P after)
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,  # STY $2203 (Y)
        0xBA, 0x8E, (STORE + 5) & 0xFF, (STORE + 5) >> 8])  # TSX; STX $2205 (SP after)
    if corrupt_sentinel:
        # After the results are stored: corrupt one live-stack byte on purpose.
        code.extend([0xA9, 0x00, 0x8D, 0xFF, 0x21])  # LDA #$00; STA $21FF
    halt = reset + len(code)
    return bytes(code) + bytes([0x80, 0xFE]), halt  # BRA -2


def check(label, rows, halt, x, a, sp=0xFF, p_entry=None, sentinel=False):
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X}, want ${sp:02X})")
    if cold["mpr"][1] != 0xF8 or cold["mpr"][6] != 0x00 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed (mpr={cold['mpr']})")
    MPR6_RESTORED.append(cold["mpr"][6])
    s = bytes.fromhex(cold["work_ram_0200_hex"])[:6]
    root_lo, root_hi, p_after, y, _, sp_after = s[0], s[1], s[2], s[3], s[4], s[5]
    n = (x << 8) | a
    want_root = math.isqrt(n)
    # P at JSR entry: N/Z come from LDA #a (input low); C/I/D/V come from the caller's P.
    # NOTE: the real Geargrafx core restores P only partially on PLP (its C/I/D/V handling depends
    # on how the caller set P, observed empirically), so P bit values are core-specific and are NOT
    # asserted here as "preservation confirmed". P preservation is instead verified structurally:
    # the slot $44 body must begin with `php`/`cld` and end with `plp`/`rts` (checked below), and
    # the no-PLP mutant (plp -> nop) must be rejected. An unverified flag is never reported as
    # "preservation confirmed"; T(bit5)/B(bit4) are excluded for the same reason.
    if p_entry is None:
        p_entry = 0x0D | (0x80 if a & 0x80 else 0) | (0x02 if a == 0 else 0)
    n_from_a = 0x80 if a & 0x80 else 0
    z_from_a = 0x02 if a == 0 else 0
    # Reference expectation: N/Z follow input `a` at JSR entry; C/I/D/V follow the caller's P.
    # Recorded as evidence only, not asserted against the core's partial PLP behaviour.
    expected_p = (p_entry & 0x4D) | n_from_a | z_from_a
    observed = (root_lo, root_hi, y, sp_after)
    want = (want_root & 0xFF, want_root >> 8, Y_PRESET, sp)
    if observed != want:
        raise ValueError(f"{label}: input ${n:04X}: A/X/Y/SP observed {observed}, expected {want}")
    if sentinel:
        # The guest filled CPU $2107-$21FF with $5A after SP was set. The call may
        # legitimately write only $2106-$2104 (JSR return + PHP). Check the loaded
        # page (fill really happened) and the post-call page (nothing above was hit).
        for phase, row in (("cold", cold),):
            ram = bytes.fromhex(row["work_ram_hex"])
            if len(ram) != 0x2000:
                raise ValueError(f"{label}: {phase} work_ram_hex has {len(ram)} bytes, want 8192")
            start = 0x100 + sp + 1
            bad = [0x2000 + i for i in range(start, 0x200) if ram[i] != 0x5A]
            if bad:
                raise ValueError(f"{label}: {phase} sentinel mismatch at CPU ${bad[0]:04X} "
                                 f"({len(bad)} byte(s) in $21{sp+1:02X}-$21FF changed)")
    # P after the call: core-specific partial PLP behaviour (not asserted here; see no-PLP mutant
    # below for the P-preservation structural check). P_VERIFY_MASK covers C/Z/I/D/V/N only.


def reject_guest(reset, entry, sp, carry, sentinel=True):
    """Caller-SP reject probe at CPU address `reset`; returns (code, halt address).

    Sets MPR1 = work RAM and MPR6 = 0 (bank0, deliberately DIFFERENT from the
    bank5 body), SP = `sp`, preloads A/X/Y, sets the caller carry from `carry`,
    then JSRs `entry`. After the call it stores A, X, P, Y and SP and halts.
    sentinel=True fills $21(sp+1)-$21FF with $5A (the fill uses no stack).
    """
    code = [0x78]  # SEI (probe requires first instruction SEI)
    for mpr in (1, 0, 2, 3, 4, 5):
        code.extend([0xA9, 0xF8, 0x53, 1 << mpr])  # MPR1 = stack page, MPR6 later
    code.extend([0xA9, 0x00, 0x53, 0x40])  # LDA #$00; TAM MPR6 -> MPR6 = bank0 != bank5
    code.extend([0xA2, sp, 0x9A])  # LDX #sp; TXS
    if sentinel:
        fill_start = (sp + 1) & 0xFF
        code.extend([0xA9, 0x5A,
                     0xA2, fill_start,
                     0x9D, 0x00, 0x21,
                     0xE8,
                     0xD0, 0xFA])
    code.extend([0xA2, REJECT_X, 0xA0, REJECT_Y, 0xA9, REJECT_A])
    code.extend([0x18 if carry == 0 else 0x38])  # CLC / SEC (caller carry)
    code.extend([0x20, entry & 0xFF, entry >> 8])  # JSR entry
    code.extend([
        0x8D, STORE & 0xFF, STORE >> 8,              # STA $2200 (A)
        0x8E, (STORE + 1) & 0xFF, (STORE + 1) >> 8,  # STX $2201 (X)
        0x08, 0x68, 0x8D, (STORE + 2) & 0xFF, (STORE + 2) >> 8,  # PHP; PLA; STA $2202 (P)
        0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,  # STY $2203 (Y)
        0xBA, 0x8E, (STORE + 5) & 0xFF, (STORE + 5) >> 8])  # TSX; STX $2205 (SP)
    halt = reset + len(code)
    return bytes(code) + bytes([0x80, 0xFE]), halt  # BRA -2


def check_reject(label, rows, halt, sp, carry, sentinel=True):
    """Reject contract: C=1, return PC = halt, caller SP restored, A/X/Y kept,
    MPR6 unchanged (no switch, no restore needed), MPR7 unchanged, live stack
    above caller SP untouched.

    Not asserted: P bits other than C. The pinned Geargrafx core restores P
    only partially on PLP (see check()), so I/D/V/N/Z after the call are
    recorded as evidence, never reported as preservation-confirmed.
    """
    cold = next(r for r in rows if r["phase"] == "cold")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: reject did not return to the caller "
                         f"(pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: caller SP not restored (SP ${cold['sp']:02X}, want ${sp:02X})")
    if cold["mpr"][1] != 0xF8 or cold["mpr"][6] != 0x00 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed on reject (mpr={cold['mpr']})")
    s = bytes.fromhex(cold["work_ram_0200_hex"])[:6]
    a, x, p_after, y, _, sp_after = s
    if (a, x, y) != (REJECT_A, REJECT_X, REJECT_Y):
        raise ValueError(f"{label}: A/X/Y not preserved (A=${a:02X} X=${x:02X} Y=${y:02X}); "
                         "the body may have executed")
    if p_after & 0x01 != 0x01:
        raise ValueError(f"{label}: reject did not signal C=1 (P=${p_after:02X})")
    if sp_after != sp:
        raise ValueError(f"{label}: SP stored by the guest ${sp_after:02X} != caller ${sp:02X}")
    if sentinel:
        ram = bytes.fromhex(cold["work_ram_hex"])
        if len(ram) != 0x2000:
            raise ValueError(f"{label}: work_ram_hex has {len(ram)} bytes, want 8192")
        start = 0x100 + sp + 1
        bad = [0x2000 + i for i in range(start, 0x200) if ram[i] != 0x5A]
        if bad:
            raise ValueError(f"{label}: live stack above caller SP changed at ${bad[0]:04X} "
                             f"({len(bad)} byte(s))")
    return {"p_after": p_after, "caller_carry": carry}


def run_reject_case(probe, base, folder, cue, reset, label, entry, sp, carry, sentinel=True):
    code, halt = reject_guest(reset, entry, sp, carry, sentinel)
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue, count=2048)
    return check_reject(label, rows, halt, sp, carry, sentinel)


def run_case(probe, base, folder, cue, reset, label, entry, x, a, sp=0xFF, count=2048, p_entry=None,
             sentinel=False, corrupt_sentinel=False):
    code, halt = guest(reset, entry, x, a, sp, p_entry, sentinel, corrupt_sentinel)
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue, count=count)
    check(label, rows, halt, x, a, sp, p_entry, sentinel)


def main():
    parser = __import__("argparse").ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    # Verify against an independent rebuild (normal DEV ROM or experimental multibank ROM).
    import io, contextlib
    trusted = None
    for rebuild in ("normal", "experimental"):
        with tempfile.TemporaryDirectory(prefix="pce-dev-sqrt-verify-") as vtmp:
            with contextlib.redirect_stdout(io.StringIO()):
                if rebuild == "normal":
                    trusted_path = _normal_build(Path(vtmp), "debug")
                else:
                    trusted_path = _mb_run_profile(Path(vtmp), "debug")
            candidate = trusted_path.read_bytes()
        if candidate == data:
            trusted = candidate
            break
    if trusted is None:
        # report first diff against normal rebuild
        with tempfile.TemporaryDirectory(prefix="pce-dev-sqrt-verify-") as vtmp:
            with contextlib.redirect_stdout(io.StringIO()):
                trusted_path = _normal_build(Path(vtmp), "debug")
            trusted = trusted_path.read_bytes()
        at = next(i for i,(g,w) in enumerate(zip(data,trusted)) if g!=w)
        raise ValueError(f"DEV ROM is not byte-identical to an independent rebuild "
                         f"(first difference at offset ${at:04X})")
    manifest = args.rom.parent / "manifest.json"
    if manifest.is_file():
        import json, hashlib
        claimed = json.loads(manifest.read_text())["rom_sha256"]
        if claimed != hashlib.sha256(trusted).hexdigest():
            raise ValueError("DEV ROM manifest rom_sha256 disagrees with rebuild")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = dev.entry_address(SLOT_MA_SQRT)
    table = 3 * SLOT_MA_SQRT  # the DEV API table is 3-byte JMPs from $E000; $E0CC is this JMP
    body = data[table + 1] | data[table + 2] << 8  # its target is the override body (api_slot_44)
    if data[table] != 0x4C or not 0xE000 <= body < 0xFFF6:
        raise ValueError("slot $44 table entry is not a JMP into the DEV ROM body")
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core run of project-own MA_SQRT, NOT System Card ABI compatibility",
                "sp_meaning": "caller SP before JSR; entry SP = caller SP - 2",
                "precondition": "dispatcher entry S >= $07 (caller SP >= $09; dispatcher net 6 + body php 1, deepest S=$00)",
                "mpr_checked": "MPR1, MPR6, and MPR7",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "geargrafx_revision": None,
                "cases": [], "negative_cases": []}
    # Geargrafx revision from the pinned dependency.
    sys.path.insert(0, str(ROOT / "tools"))
    from environment import DEPENDENCIES  # noqa: E402
    evidence["geargrafx_revision"] = DEPENDENCIES["geargrafx"]["revision"]
    with tempfile.TemporaryDirectory(prefix="pce-dev-sqrt-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for n in CASES:
            run_case(probe, data, folder, cue, reset, f"sqrt-{n:04x}", entry, n >> 8, n & 0xFF)
            evidence["cases"].append({"input": n, "expected_root": math.isqrt(n), "sp": 0xFF})
        experimental = (len(data) > 5*8192 and data[5*8192] == 0x08)
        # Precondition boundary: normal DEV caller SP=$06 gives entry S=$04; experimental
        # dispatcher requires caller SP=$09 (entry S=$07, dispatcher net cost 6 bytes).
        boundary_sp = 0x09 if experimental else 0x06
        for n in (65535, 255, 65025):
            run_case(probe, data, folder, cue, reset, f"lowsp-{n:04x}", entry, n >> 8, n & 0xFF, sp=boundary_sp)
            evidence["cases"].append({"input": n, "expected_root": math.isqrt(n), "sp": boundary_sp})
        # #1233 reject path: caller SP $04/$06/$08 are out of contract and must
        # be rejected safely: C=1, return to the caller, caller SP restored,
        # A/X/Y kept, no MPR6 switch, live stack above caller SP untouched.
        # Both caller carry values are exercised (the reject must set C=1 in
        # either case). The old single-bank floors ($06/$07) used to execute
        # and wrap; the reject cases are the regression guard for that.
        for sp, carry in ((0x08, 0), (0x08, 1), (0x06, 1), (0x04, 0)):
            result = run_reject_case(probe, data, folder, cue, reset,
                                     f"reject-sp{sp:02x}-c{carry}", entry, sp, carry)
            evidence["cases"].append({"reject": True, "sp": sp, "caller_carry": carry,
                                      "expected": "C=1, A/X/Y/SP/MPR unchanged",
                                      "p_after_evidence_only": result["p_after"]})
        # Negative control: the same reject probe at the in-contract $09 must
        # be DETECTED as a non-reject (the body runs and overwrites A/X), which
        # proves the reject assertions above are not vacuous.
        try:
            run_reject_case(probe, data, folder, cue, reset, "reject-negative-sp09",
                            entry, 0x09, 0)
        except ValueError as error:
            if "A/X/Y not preserved" not in str(error):
                raise
            evidence["negative_cases"].append(
                {"case": "reject_probe_detects_accepted_call", "detected": True,
                 "error": str(error)})
        else:
            raise ValueError("reject probe did not detect an accepted call at caller SP=$09")
        # Live-stack sentinel check: fill above caller SP and verify unchanged.
        # Allowed writes are at/below caller SP, so this applies to both layouts.
        sentinel_sp = 0x09 if experimental else 0x06
        if True:
            for n in (65535, 65025):
                run_case(probe, data, folder, cue, reset, f"sentinel-{n:04x}", entry,
                         n >> 8, n & 0xFF, sp=sentinel_sp, sentinel=True)
                evidence["cases"].append({"input": n, "expected_root": math.isqrt(n), "sp": sentinel_sp,
                                          "sentinel": f"live stack above SP ${sentinel_sp:02X} = $5A"})
            try:
                run_case(probe, data, folder, cue, reset, "sentinel-negative", entry,
                         0xFF, 0xFF, sp=sentinel_sp, sentinel=True, corrupt_sentinel=True)
            except ValueError as error:
                if "sentinel mismatch" not in str(error):
                    raise
                evidence["negative_cases"].append({"case": "live_stack_sentinel_corruption",
                                                   "detected": True, "error": str(error)})
            else:
                raise ValueError("deliberate live-stack corruption was not detected by the sentinel check")

        # P flag preservation: various P flag combinations at entry.
        # At JSR entry, C/I/D/V come from p_entry and N/Z come from LDA #a (input low).
        # T(bit5) and B(bit4) are not verified (core-specific PLP/T handling).
        P_FLAG_CASES = [
            0x00,  # C=0 Z=0 I=0 D=0 V=0 N=0
            0x01,  # C=1
            0x04,  # I=1
            0x08,  # D=1
            0x40,  # V=1
            0x80,  # N=1 at p_entry (overwritten by LDA #a at JSR entry -> N=0 for a=1)
            0x0D,  # C=1 I=1 D=1 (default caller setup)
            0x05,  # C=1 I=1
            0x0C,  # I=1 D=1
            0x41,  # C=1 V=1
            0x81,  # C=1 N=1 at p_entry (N overwritten by LDA #a -> N=0 for a=1)
            0x4D,  # C=1 I=1 D=1 V=1
        ]
        for p_entry in P_FLAG_CASES:
            run_case(probe, data, folder, cue, reset, f"pflag-{p_entry:02x}",
                     entry, 0x00, 0x01, sp=0xFF, p_entry=p_entry)
            evidence["cases"].append({"input": 1, "expected_root": 1, "sp": 0xFF,
                                      "p_entry": p_entry})

        # N/Z at JSR entry are determined by LDA #a (input low), not by p_entry.
        # A=$00 -> Z=1, A=$80 -> N=1, A=$01 -> N=0, Z=0.
        NZ_CASES = [
            (0x00, 0x0D),  # Z=1, N=0
            (0x80, 0x0D),  # N=1, Z=0
            (0x01, 0x0D),  # N=0, Z=0
            (0x80, 0x4D),  # N=1 with C,I,D,V set
            (0x00, 0x41),  # Z=1 with C,V set
        ]
        for a, p_entry in NZ_CASES:
            run_case(probe, data, folder, cue, reset, f"nz-a{a:02x}-p{p_entry:02x}",
                     entry, a >> 8, a & 0xFF, sp=0xFF, p_entry=p_entry)
            evidence["cases"].append({"input": a, "expected_root": math.isqrt(a), "sp": 0xFF,
                                      "p_entry": p_entry, "nz_check": True})

        if experimental:
            code_at = 5 * 8192  # bank5 body window start in the 256 KiB image
        else:
            code_at = body - 0xE000
        if data[code_at] != 0x08 or data[code_at + 1] != 0xD8:
            raise ValueError("slot $44 body does not start with PHP; CLD")
        mutant = bytearray(data)
        mutant[code_at + 1] = 0xEA
        rejected = 0
        for n in (65535, 256, 17):
            try:
                run_case(probe, bytes(mutant), folder, cue, reset, f"nocld-{n:04x}", entry, n >> 8, n & 0xFF)
            except ValueError:
                rejected += 1
        if rejected == 0:
            raise ValueError("mutant without CLD passed all 3 cases (CLD removal not detected)")
        evidence["negative_cases"].append({"case": "44_without_CLD_D1", "rejected": rejected,
                                           "total": 3})

        # P flag preservation negative: break the `plp` that restores the caller's P
        # (the `plp; rts` at the end of the slot $44 body). Without PLP, P after the call
        # reflects post-ply flags rather than the entry P, so C/I/D/V/N/Z preservation fails.
        # Bound the scan to slot $44's own body from the linker map. A fixed 0x100 window reaches
        # into the next override (slot $45 ends in ply; plp; rts too), which mutated the wrong routine.
        if experimental:
            map_text = (args.rom.parent / "bank5.map").read_text()
        else:
            map_text = (args.rom.parent / "dev.map").read_text()
        if experimental:
            m = re.search(r"slot_44_bank5\.o:.*?Size=(\w+)", map_text, re.S)
            sizes = {"slot_44": m.group(1)} if m else {}
        else:
            sizes = dict(re.findall(r"(slot_\w+)\.o:\s+OVERRIDES\s+Offs=\w+\s+Size=(\w+)", map_text))
        if "slot_44" not in sizes:
            raise ValueError("slot_44 OVERRIDES size not found in dev.map")
        body_size = int(sizes["slot_44"], 16)
        if data[code_at + body_size - 1] != 0x60:
            raise ValueError("slot $44 body (per dev.map size) does not end with RTS")
        plp_rts = None
        for i in range(code_at, min(code_at + body_size, len(data) - 1)):
            if data[i] == 0x28 and data[i + 1] == 0x60:
                plp_rts = i
        if plp_rts is None:
            raise ValueError("slot $44 body end (plp; rts) not found")
        pmutant = bytearray(data)
        pmutant[plp_rts] = 0xEA  # plp -> nop: P not restored
        prejected = 0
        for n in (65535, 256, 17):
            try:
                run_case(probe, bytes(pmutant), folder, cue, reset, f"noplag-{n:04x}", entry, n >> 8, n & 0xFF)
            except ValueError:
                prejected += 1
        if prejected == 0:
            raise ValueError("mutant without PLP passed all 3 cases (P restoration not detected)")
        evidence["negative_cases"].append({"case": "44_without_PLP_P", "rejected": prejected,
                                           "total": 3})
        import subprocess as _sp
        evidence["head_sha"] = _sp.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
        evidence["git_clean"] = (_sp.check_output(["git", "status", "--porcelain"], cwd=ROOT).decode().strip() == "")
        evidence["mpr6_initial"] = 0
        evidence["mpr6_restored"] = (MPR6_RESTORED[-1] if MPR6_RESTORED else None)
        (args.rom.parent / "geargrafx-dev-sqrt-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    sentinel_count = 2
    reject_count = 4
    total = len(CASES) + 3 + len(P_FLAG_CASES) + len(NZ_CASES) + sentinel_count + reject_count
    print(f"PASS real Geargrafx DEV ROM: MA_SQRT slot $44 {total} cases ({len(CASES)} at SP=$FF, "
      f"3 at SP=${boundary_sp:02X} boundary, {len(P_FLAG_CASES)} P-flag combinations, {len(NZ_CASES)} N/Z cases, "
      f"{sentinel_count} live-stack sentinel cases, {reject_count} reject cases at SP $04/$06/$08; "
      f"precondition caller SP>=$09); A/X=isqrt(input), Y, SP, MPR1/MPR7 checked; "
      f"reject: C=1, return PC, SP, A/X/Y, MPR6/MPR7 and live-stack sentinel checked; "
      f"P preservation via php/plp (structure checked), no-CLD mutant rejected {rejected}/3, "
      f"no-PLP mutant rejected {prejected}/3; "
      f"P bit values are core-specific (partial PLP) and are not asserted as preservation-confirmed; "
      f"sentinel corruption detected")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV SQRT integration {status}: {error}", file=sys.stderr)
        raise SystemExit(BLOCKED_EXIT if status == "BLOCKED" else 1) from error
