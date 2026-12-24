"""Real Geargrafx run of MA_DIV16U (slot $43, Issue #478) through the DEV ROM entry $E0C9.

A guest program replaces the reset code of the built DEV ROM. It sets MPR1 to work RAM, sets the caller SP, sets the
caller I and D (see below), sets C=1, stores the caller P before the JSR at $2207, pushes the divisor (low, then high),
preloads Y=$A5, JSRs $E0C9 with X:A = dividend, then stores X:A, P, Y and the remainder bytes (popped from the divisor
slots) and SP at $2200-$2206 and halts.
Caller (I, D): every case runs for all four combinations (I=1 D=1 by SEI/SED, I=0 D=0 by CLI/CLD, I=0 D=1, I=1 D=0).
With I=0 an IRQ could be taken by a line that is asserted. No test drives an IRQ line and the timer is disabled by the
core reset, so the routine is not interrupted in these runs; this is a property of the configuration, not an observed
absence of IRQ entries.
The expectation is this project's own spec (src/overrides/slot_43.s and tools/ma_div16u_model.py, whose oracle is
Python integer division), NOT the reference BIOS MA_DIV16U ABI, which stays UNVERIFIED.
Preconditions under test: (1) S at body entry >= $07 (boundary cases at caller SP=$11, dispatcher entry $0D). (2) Caller T=0 at entry;
T=1 is OUT OF CONTRACT (see the header of slot_43.s). Contract cases never set T.
Scope: CASES (divide by zero, the largest divisors, maximum values), the no-CLD mutant and the arithmetic
mutants (ARITH_MUTANTS, including the I/D-fixing mutants). P is compared on every bit except B (bit 4): C, Z, I, D, V, N,
T. The caller P before the JSR is checked (I, D and C as set, T=0). The full 8 KiB work RAM is diffed before and after each
case: only the call's stack frame $21(SP-10)..$21(SP), $2200-$2207 may change. That diff is of the final state only; see
check_work_ram for what it cannot detect.
Each arithmetic mutant must be rejected with the fields in EXPECTED_REJECTIONS, not by any mismatch.
This is NOT an exhaustive test; the independent oracle is tools/ma_div16u_model.py.
Run: python3 tests/integration/geargrafx_dev_div16u.py --rom build/debug/bios-dev/dev-only-not-compatible-syscard3.pce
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
import geargrafx_dev_bcd as dev  # noqa: E402  (entry_address, run_probe: the shared DEV-entry runner)
from ma_div16u_model import expected as model  # noqa: E402

BLOCKED_EXIT = 3
SLOT_MA_DIV16U = 0x43
# The shared DEV runner defaults to 400 instruction steps; the 16-iteration restoring division needs more.
# The API probe accepts at most 2048 steps (tests/integration/geargrafx_api_probe.cpp). The guest halts in a BRA loop.
CALL_STEPS = 2000
P_BEFORE = 0x2207  # caller P before the JSR (I, D, C, T as set by the guest)
STORE = 0x2200  # $2200 quotient lo, $2201 quotient hi, $2202 P after, $2203 Y, $2204 rem hi, $2205 rem lo, $2206 SP after
CASES = [  # (dividend, divisor), unsigned 16-bit
    (0x0000, 0x0001), (0x0064, 0x0007), (0xFF9C, 0x0007), (0x0064, 0xFFF9), (0xFF9C, 0xFFF9),
    (0x7FFF, 0x0001), (0x8000, 0x0002), (0x8000, 0xFFFF), (0x0005, 0x0000), (0xFFFB, 0x0000),
    (0x0000, 0x0000), (0xFFFF, 0x0002), (0x0007, 0xFFFD), (0x0001, 0x0001), (0xFFFF, 0xFFFF),
    (0x7FFF, 0xFFFF), (0x03E8, 0x0003), (0xFC18, 0x0003), (0x1234, 0x0100), (0x8001, 0x0100),
    (0xFFFF, 0x8001), (0x8001, 0x8000), (0x0001, 0xFFFF), (0xFFFF, 0x0100), (0xABCD, 0x1234),
]
# Inputs where a decimal (D=1) SBC gives a different result, so the no-CLD mutant must mismatch on each of them.
MUTANT_CASES = [(0xABCD, 0x1234), (0xFEDC, 0x0F0F), (0xDCBA, 0x00FF)]
# Arithmetic mutants. Each pattern is the machine code of the instructions in src/overrides/slot_43.s; the listed byte
# is replaced by a same-length value, so the body layout does not change. The pattern must occur exactly once in the
# DEV ROM (slot $42 shares several sequences with this routine, so each pattern includes a DIV16U-only instruction).
ARITH_MUTANTS = [  # (name, pattern, edits): each edit is (index in the pattern, new byte), same length
    ("a_overflow_branch_inverted", bytes.fromhex("3E0221B0"), [(3, 0x90)]),  # rol $2102,x; bcs @sub -> bcc
    ("b_divide_by_zero_quotient_hi_not_ff", bytes.fromhex("A9FF9D0521"), [(1, 0x00)]),  # lda #$FF; sta $2105,x
    ("c_carry_flag_not_restored", bytes.fromhex("BD04212901"), [(4, 0x00)]),  # lda $2104,x; and #$01 (tail assembles P)
    # The P assembly "lda $2107,x; and #$2C; sta $2107,x": the mask keeps I (bit 2), D (bit 3) and T (bit 5).
    # I-forcing mutants are NOT listed: the dispatcher's FAR_RESULT_P merge restores the caller's I
    # (bit 2) from the saved caller P, so a body-I mutation is not observable through the public entry.
    ("d_forced_to_0", bytes.fromhex("BD0721292C9D0721"), [(4, 0x24)]),  # mask without D
    ("d_forced_to_1", bytes.fromhex("BD0721292C9D0721"), [(3, 0x09), (4, 0x08)]),  # ora #$08: D always set
]
# The rejection each arithmetic mutant must show, checked against the observed fields (not only "some mismatch"):
# (fields that must all differ, at least one of these must differ, every rejecting case must be a zero divisor)
EXPECTED_REJECTIONS = {
    # The inverted carry-out branch (bcs -> bcc) sends every iteration into the forced subtraction, so the quotient and
    # the remainder differ. The carry-out itself never happens for 16-bit operands (see slot_43.s), so the branch is
    # never taken; the mutant only changes the path that is taken.
    "a_overflow_branch_inverted": (set(), {"quotient_lo", "quotient_hi", "remainder_lo", "remainder_hi"}, False),
    # Divide by zero: the quotient is loaded with $00 instead of $FFFF (the same A feeds both stores), so the quotient
    # fields differ; the required field is the high byte.
    "b_divide_by_zero_quotient_hi_not_ff": ({"quotient_hi"}, set(), True),
    # Divide by zero: C is cleared, so the returned P.C differs.
    "c_carry_flag_not_restored": ({"P.C"}, set(), True),
    # The P mask and its ORA variants. A flag fixed to a value must show as that flag's mismatch when the caller holds
    # the other value (I=0 or D=0), which the default caller (SEI, SED) cannot show.
    "d_forced_to_0": ({"P.D"}, set(), False),
    "d_forced_to_1": ({"P.D"}, set(), False),
}
Y_PRESET = 0xA5
CALLER_SP = 0xFF
BOUNDARY_SP = 0x11  # caller SP before the divisor pushes: dispatcher entry $0D, body entry $07 (floor)


def body_span(data, slot):
    """ROM offsets [start, end) of the routine body for `slot`: its table JMP target up to the next table target."""
    targets = sorted({data[3 * i + 1] | data[3 * i + 2] << 8 for i in range(81) if data[3 * i] == 0x4C})
    start = data[3 * slot + 1] | data[3 * slot + 2] << 8
    end = next((t for t in targets if t > start), 0xFFF6)
    return start - 0xE000, end - 0xE000


BANK_BYTES = 0x2000
BANK_WINDOW_START = 0xC000


def dev_body_location(data, slot):
    """(file offset, [lo, hi)) of a DEV slot body, following the dev-multibank map.

    The table entry points at the bank0 dispatcher; the body itself is linked in
    an extra bank (`spec/multibank_map_dev.json`). When the map does not list the
    slot (legacy single-bank layout) the table target IS the body.
    """
    table = 3 * slot
    target = data[table + 1] | data[table + 2] << 8
    try:
        mapping = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        spec = mapping["slots"].get(f"{slot:02X}")
    except (OSError, KeyError, json.JSONDecodeError):
        spec = None
    if spec is None:
        lo, hi = body_span(data, slot)
        return lo, (lo, hi)
    bank = int(spec["bank"])
    start = int(spec["body_start"], 0)
    offset = bank * BANK_BYTES + (start - BANK_WINDOW_START)
    return offset, (offset, bank * BANK_BYTES + BANK_BYTES)


class Mismatch(ValueError):
    """The guest ran to its halt loop but returned a value that differs from the spec.

    ``fields`` names the observed differences (quotient, remainder, P bits, Y, SP) so that a mutant rejection can be
    recorded with its reason instead of only a label.
    """

    def __init__(self, message, fields=None):
        super().__init__(message)
        self.fields = list(fields or [])


# The compared P bits. B (bit 4) is masked out on both sides (PHP always pushes it set), so it never differs.
P_BITS = (("N", 0x80), ("V", 0x40), ("T", 0x20), ("D", 0x08), ("I", 0x04), ("Z", 0x02), ("C", 0x01))


def guest(reset, entry, dividend, divisor, sp=CALLER_SP, t_entry=False, i_set=True, d_set=True):
    """Reset-replacement code at CPU address `reset`. Returns (code, halt CPU address).
    t_entry=True is the out-of-contract characterisation: SET before the JSR. The HuC6280 has no clear-T opcode
    (SET is $F4 and $62 is CLA, not CLT), and the pinned core consumes and clears P.T at the start of every
    instruction, so the SET is swallowed by the JSR that follows it. The rest of the guest is byte-identical to the
    contract variant, so the two runs can be compared directly."""
    lo_a, hi_x = dividend & 0xFF, dividend >> 8
    d_lo, d_hi = divisor & 0xFF, divisor >> 8
    store_q = [0x8D, STORE & 0xFF, STORE >> 8,              # STA $2200 (quotient low)
               0x8E, (STORE + 1) & 0xFF, (STORE + 1) >> 8]  # STX $2201 (quotient high)
    store_p = [0x8D, (STORE + 2) & 0xFF, (STORE + 2) >> 8]  # STA $2202 (P after, pulled by PLA)
    head = [0xF4] if t_entry else []   # SET: T=1 (characterisation only)
    p_before = [0x08, 0x68, 0x8D, P_BEFORE & 0xFF, P_BEFORE >> 8]  # PHP; PLA; STA $2207 (caller P before the JSR)
    tail = store_q + [0x08, 0x68] + store_p   # STA; STX; PHP; PLA; STA $2202
    # The probe requires the first guest instruction to be SEI (all execution probes begin SEI). The caller I=0 is set
    # later by CLI, just before the caller flags are set.
    code = bytes([0x78,                   # SEI (first instruction, required by the probe)
                  0xA9, 0xF8, 0x53, 0x02,  # LDA #$F8; TAM #$02 -> MPR1 = work RAM ($2000-$3FFF)
                  0xA2, sp, 0x9A,          # LDX #sp; TXS (caller SP; divisor pushes and the JSR follow)
                  ] + ([] if i_set else [0x58]) + [     # CLI: caller I=0 (no IRQ line is driven)
                  0xF8 if d_set else 0xD8, 0x38,  # SED or CLD (caller D), SEC (caller C=1)
                  ] + p_before + [
                  0xA9, d_lo, 0x48,        # LDA #divisor low; PHA
                  0xA9, d_hi, 0x48,        # LDA #divisor high; PHA (high on top, as the contract requires)
                  0xA0, Y_PRESET,          # LDY #$A5
                  0xA9, lo_a,              # LDA #dividend low
                  0xA2, hi_x] + head + [   # LDX #dividend high
                  0x20, entry & 0xFF, entry >> 8] + tail + [  # JSR entry
                  0x8C, (STORE + 3) & 0xFF, (STORE + 3) >> 8,  # STY $2203
                  0x68, 0x8D, (STORE + 4) & 0xFF, (STORE + 4) >> 8,  # PLA (remainder high); STA $2204
                  0x68, 0x8D, (STORE + 5) & 0xFF, (STORE + 5) >> 8,  # PLA (remainder low); STA $2205
                  0xBA, 0x8E, (STORE + 6) & 0xFF, (STORE + 6) >> 8])  # TSX; STX $2206 (SP after)
    halt = reset + len(code)
    return code + bytes([0x80, 0xFE]), halt  # BRA -2


def expected_p(q16, c, v, i_set=True, d_set=True):
    """P after the call under the contract (caller T=0): I and D kept from the caller; T=0 kept; C, V, N, Z from the
    contract (V is always 0 in this routine). B (bit 4) is not compared: PHP always pushes it set."""
    return (0x04 if i_set else 0) | (0x08 if d_set else 0) | c | (v << 6) | (q16 >> 15) << 7 | (0x02 if q16 == 0 else 0)


class OutOfSet(ValueError):
    """A work-RAM byte outside the allowed set changed. A side effect, not a value mismatch."""


def check_work_ram(label, pre, post, sp):
    """Full 8 KiB diff: pre = 'loaded' (before the guest runs), post = 'cold' (halt loop).

    Allowed writes: the stack frame of the call, $21(sp-17)..$21(sp), where the caller's two divisor pushes, the
    caller JSR return address, the dispatcher's net 6 bytes and the routine's seven pushes lie (body entry S=$07 at
    caller SP=$11, the floor: the lowest byte written is $00), plus the guest's result bytes $2200-$2206 and the
    caller P store $2207. Any other byte that changes is a side effect outside the contract.

    Limit (review LOW): this is a diff of the FINAL state (before the guest runs versus at the halt loop), not a trace of
    write events. A write that stores the value already in the byte, or a write that is undone before the halt, is NOT
    visible here. The check is evidence of the final state only; it is not evidence of which bytes were written.
    """
    if len(pre) != 0x2000 or len(post) != 0x2000:
        raise ValueError(f"{label}: work RAM observation is not 8 KiB (pre {len(pre)}, post {len(post)})")
    # Deepest frame: 2 divisor pushes + 2 JSR return + 6 dispatcher net + 7 body pushes = 17.
    allowed = set(range(0x100 + sp - 17, 0x100 + sp + 1)) | set(range(0x200, 0x208))
    changed = [i for i in range(0x2000) if pre[i] != post[i]]
    outside = [i for i in changed if i not in allowed]
    if outside:
        shown = ", ".join(f"${0x2000 + i:04X}" for i in outside[:8])
        raise OutOfSet(f"{label}: work RAM bytes changed outside the expected set: {shown} ({len(outside)} total)")


def check(label, rows, halt, dividend, divisor, sp=CALLER_SP, i_set=True, d_set=True):
    cold = next(r for r in rows if r["phase"] == "cold")
    loaded = next(r for r in rows if r["phase"] == "loaded")
    if cold["pc"] != halt:
        raise ValueError(f"{label}: guest did not reach its halt loop (pc ${cold['pc']:04X}, want ${halt:04X})")
    if cold["sp"] != sp:
        raise ValueError(f"{label}: stack not balanced (SP ${cold['sp']:02X}, want ${sp:02X})")
    if cold["mpr"][1] != 0xF8 or cold["mpr"][7] != 0:
        raise ValueError(f"{label}: MPR changed (mpr={cold['mpr']})")
    s = bytes.fromhex(cold["work_ram_0200_hex"])
    # The caller precondition, observed before the JSR: I and D as the guest set them, C=1 (SEC), T=0.
    before_mask = 0x04 | 0x08 | 0x01 | 0x20
    before_want = (0x04 if i_set else 0) | (0x08 if d_set else 0) | 0x01
    # The 0200 dump is 64 bytes; $2207 is in the full 8 KiB work RAM (index = CPU address - $2000).
    p_before = bytes.fromhex(cold["work_ram_hex"])[P_BEFORE - 0x2000]
    if p_before & before_mask != before_want:
        raise ValueError(f"{label}: caller P before the JSR is {p_before:#04x}, the guest set "
                         f"I={int(i_set)} D={int(d_set)} C=1 T=0 (guest precondition not met)")
    s = s[:7]
    q16, r16, c, v, n, z = model(dividend, divisor)
    observed = (s[0], s[1], s[2] & 0xEF, s[3], s[4], s[5], s[6])  # P: every bit but B (bit 4), T (bit 5) included
    want = (q16 & 0xFF, q16 >> 8, expected_p(q16, c, v, i_set, d_set) & 0xEF, Y_PRESET, r16 >> 8, r16 & 0xFF, sp)
    if observed != want:
        names = ("quotient_lo", "quotient_hi", "P", "Y", "remainder_hi", "remainder_lo", "SP")
        fields = [n for n, got, want_value in zip(names, observed, want) if got != want_value]
        if "P" in fields:
            fields.remove("P")
            fields += [f"P.{n}" for n, bit in P_BITS if (observed[2] & bit) != (want[2] & bit)]
        raise Mismatch(f"{label}: A/X/P/Y/remHI/remLO/SP observed {observed}, expected {want}", fields)
    # The value check comes first, so a value mutant is rejected by the value comparison and not by this check.
    check_work_ram(label, bytes.fromhex(loaded["work_ram_hex"]), bytes.fromhex(cold["work_ram_hex"]), sp)


def find_one(data, pattern, label, span):
    """Offset of the single occurrence of `pattern` inside `span` (the routine body). Zero or several are a failure.

    The search is limited to the routine's own body because the DEV ROM holds several routines that share instruction
    sequences (for example the restoring-division compare in slot $42 and slot $43).
    """
    lo, hi = span
    hits = [i for i in range(lo, min(hi, len(data) - len(pattern) + 1)) if data[i:i + len(pattern)] == pattern]
    if len(hits) != 1:
        raise ValueError(f"{label}: mutant pattern found {len(hits)} times in the DEV ROM, want exactly 1")
    return hits[0]


def run_case(probe, base, folder, cue, reset, label, entry, dividend, divisor, sp=CALLER_SP, i_set=True, d_set=True):
    code, halt = guest(reset, entry, dividend, divisor, sp, i_set=i_set, d_set=d_set)  # contract variant: caller T=0
    variant = bytearray(base)
    variant[reset - 0xE000:reset - 0xE000 + len(code)] = code
    rom = folder / f"{label}.pce"
    rom.write_bytes(variant)
    rows = dev.run_probe(probe, rom.resolve(), cue, count=CALL_STEPS)
    check(label, rows, halt, dividend, divisor, sp, i_set, d_set)


# The four caller (I, D) combinations. The default run is (I=1, D=1): SEI and SED, as before.
ALL_FLAG_COMBOS = [(True, True), (False, False), (False, True), (True, False)]
FLAG_MUTANTS = {"d_forced_to_0", "d_forced_to_1"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, required=True)
    args = parser.parse_args()
    data = args.rom.read_bytes()
    verify_dev_rom(data, manifest=args.rom.parent / "manifest.json")
    reset = int.from_bytes(data[0x1FFE:0x2000], "little")
    entry = dev.entry_address(SLOT_MA_DIV16U)
    table = 3 * SLOT_MA_DIV16U  # the DEV API table is 3-byte JMPs from $E000
    dispatcher = data[table + 1] | data[table + 2] << 8  # target of the JMP = bank0 dispatcher
    if data[table] != 0x4C or not 0xE000 <= dispatcher < 0xFFF6:
        raise ValueError("slot $43 table entry is not a JMP into the DEV ROM dispatcher")
    body, body_limits = dev_body_location(data, SLOT_MA_DIV16U)
    probe = api.compile_probe(args.rom.parent)
    evidence = {"scope": "DEV ROM real-core run of project-own MA_DIV16U, NOT the reference BIOS ABI",
                "sp_meaning": "caller SP before the divisor pushes; dispatcher entry = caller SP - 4, body entry = caller SP - 10",
                "mpr_checked": "MPR1 and MPR7 only",
                "rom_sha256": hashlib.sha256(data).hexdigest(), "cases": [], "negative_cases": []}
    with tempfile.TemporaryDirectory(prefix="pce-dev-div16u-") as tmp:
        folder = Path(tmp)
        (folder / "original.bin").write_bytes(bytes(2352 * 32))
        cue = folder / "original.cue"
        cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        for dividend, divisor in CASES:
            run_case(probe, data, folder, cue, reset, f"div-{dividend:04x}-{divisor:04x}", entry, dividend, divisor)
            evidence["cases"].append({"dividend": dividend, "divisor": divisor, "caller_sp": CALLER_SP,
                                      "caller_i": 1, "caller_d": 1})
        # The other three caller (I, D) combinations, over every case: the routine must keep I and D as the caller set.
        for i_set, d_set in ALL_FLAG_COMBOS[1:]:
            for dividend, divisor in CASES:
                label = f"flags-i{int(i_set)}d{int(d_set)}-{dividend:04x}-{divisor:04x}"
                run_case(probe, data, folder, cue, reset, label, entry, dividend, divisor, i_set=i_set, d_set=d_set)
                evidence["cases"].append({"dividend": dividend, "divisor": divisor, "caller_sp": CALLER_SP,
                                          "caller_i": int(i_set), "caller_d": int(d_set)})
        # Precondition boundary: caller SP=$11 gives dispatcher entry S=$0D and body entry S=$07,
        # the lowest value that does not wrap the 7 pushes.
        for dividend, divisor in ((0xFF9C, 0x0007), (0x8000, 0xFFFF)):
            run_case(probe, data, folder, cue, reset, f"lowsp-{dividend:04x}-{divisor:04x}", entry, dividend, divisor,
                     sp=BOUNDARY_SP)
            evidence["cases"].append({"dividend": dividend, "divisor": divisor, "caller_sp": BOUNDARY_SP})
        # Negative: the routine's CLD (second byte of the entry) replaced by NOP. With D=1 the SBC/ADC run in BCD, so
        # every mutant case must differ from the spec; a case that still matches means the D=1 check is weak.
        code_at = body
        if data[code_at] != 0x08 or data[code_at + 1] != 0xD8:
            raise ValueError("slot $43 body does not start with PHP; CLD")
        mutant = bytearray(data)
        mutant[code_at + 1] = 0xEA
        rejected = []
        for dividend, divisor in MUTANT_CASES:
            try:
                run_case(probe, bytes(mutant), folder, cue, reset, f"nocld-{dividend:04x}-{divisor:04x}", entry,
                         dividend, divisor)
            except Mismatch as error:  # only a value mismatch counts; infrastructure errors must propagate
                rejected.append(error)
        if len(rejected) != len(MUTANT_CASES):
            raise ValueError("mutant without CLD matched the spec in at least one case "
                             f"(expected {len(MUTANT_CASES)} mismatches)")
        nocld_fields = {f for error in rejected for f in error.fields}
        if not nocld_fields & {"quotient_lo", "quotient_hi", "remainder_lo", "remainder_hi"}:
            raise ValueError(f"no-CLD mutant rejected without a quotient or remainder mismatch: {sorted(nocld_fields)}")
        evidence["negative_cases"].append({"case": "43_without_CLD_D1", "rejected": len(rejected),
                                           "fields": sorted({f for error in rejected for f in error.fields}),
                                           "first": str(rejected[0])})
        # Issue #458: every arithmetic mutant must be rejected by at least one real-core case (value mismatch only),
        # and the rejection reason (which field differed) is recorded for every case.
        for name, pattern, edits in ARITH_MUTANTS:
            mutant = bytearray(data)
            found = find_one(data, pattern, name, body_limits)
            for index, new in edits:
                mutant[found + index] = new
            catching = []
            # A flag mutant must be seen with the caller holding the other value, so it runs over all four (I, D)
            # combinations on the first six cases. The other mutants run with the default caller (I=1, D=1).
            if name in FLAG_MUTANTS:
                runs = [(i_set, d_set, dv, dd) for i_set, d_set in ALL_FLAG_COMBOS for dv, dd in CASES[:6]]
            else:
                runs = [(True, True, dv, dd) for dv, dd in CASES]
            for i_set, d_set, dividend, divisor in runs:
                try:
                    run_case(probe, bytes(mutant), folder, cue, reset,
                             f"{name}-i{int(i_set)}d{int(d_set)}-{dividend:04x}-{divisor:04x}", entry,
                             dividend, divisor, i_set=i_set, d_set=d_set)
                except Mismatch as error:  # only a value mismatch counts; infrastructure errors must propagate
                    catching.append({"case": f"I{int(i_set)}D{int(d_set)} {dividend:04X}/{divisor:04X}",
                                     "dividend": dividend, "divisor": divisor, "fields": error.fields,
                                     "i": int(i_set), "d": int(d_set), "detail": str(error)})
            if not catching:
                raise ValueError(f"{name}: no test case rejects the mutant")
            fields = sorted({f for entry in catching for f in entry["fields"]})
            record = {"mutant": name, "rejected": len(catching), "fields": fields,
                      "rejected_by": [entry["case"] for entry in catching], "first": catching[0]["detail"]}
            required, any_of, zero_only = EXPECTED_REJECTIONS[name]
            seen = set(fields)
            if not required <= seen:
                raise ValueError(f"{name}: the rejection does not name {sorted(required - seen)}")
            if any_of and not any_of & seen:
                raise ValueError(f"{name}: the rejection names none of {sorted(any_of)} (saw {sorted(seen)})")
            if zero_only and any(entry["divisor"] != 0 for entry in catching):
                raise ValueError(f"{name}: a non-zero divisor rejects the mutant, the mutant is not divide-by-zero only")
            if name in FLAG_MUTANTS:
                # A fixed flag shows only with the caller holding the other value: the mismatch of that flag must appear
                # in those runs (the runs with the same value cannot show it).
                flag = "I" if name.startswith("i_") else "D"
                forced = 1 if "forced_to_1" in name else 0
                opposite = [e for e in catching if e[flag.lower()] != forced]
                if not opposite or not any(f"P.{flag}" in e["fields"] for e in opposite):
                    raise ValueError(f"{name}: no run with the caller holding the other {flag} names P.{flag}")
            record["expected_rejection"] = {"required": sorted(required), "any_of": sorted(any_of),
                                            "zero_divisor_only": zero_only}
            evidence.setdefault("arithmetic_mutants", []).append(record)
    (args.rom.parent / "geargrafx-dev-div16u-evidence.json").write_text(json.dumps(evidence, indent=2) + "\n")
    total = len(CASES) + 2  # two boundary cases at caller SP=$11 (body entry S=$07)
    print(f"PASS real Geargrafx DEV ROM: MA_DIV16U slot $43 {total} cases ({len(CASES)} at caller SP=$FF, 2 at caller "
          f"SP=$11 boundary; preconditions dispatcher S>=$0D, body S>=$07 and T=0 at entry); "
          f"quotient, remainder, P (C/Z/I/D/V/N and T=0 exact; "
          f"B ignored), Y, SP, MPR1/MPR7 checked; a SET before the JSR is characterised only (out of contract: the core "
          f"consumes T in the JSR, so the routine is unchanged); "
          f"no-CLD mutant rejected {len(rejected)}/{len(MUTANT_CASES)}; "
          f"arithmetic mutants rejected {len(evidence['arithmetic_mutants'])}/{len(ARITH_MUTANTS)} "
          f"(each rejection checked against its expected fields and cause)")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        status = "BLOCKED" if "BLOCKED" in str(error) else "FAIL"
        print(f"DEV DIV16U integration {status}: {error}", file=sys.stderr)
        sys.exit(BLOCKED_EXIT if status == "BLOCKED" else 1)
