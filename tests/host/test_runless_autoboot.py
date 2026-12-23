"""Runless auto-boot: the OSS/probe boot path reaches its stage with RUN released.

The harness never presses or releases RUN: the real-core probe used here
(tests/integration/geargrafx_api_probe.cpp) contains no KeyPressed/KeyReleased
calls, so the controller input stays at its power-on released baseline for the
whole run. The guest under test (src/startup_probe.s, the development-only
startup checkpoint) contains no controller reads at all, so its reset path
cannot wait for RUN.

Asserted auto-boot stage (synthetic only): after reset, on both cold and warm
cycles, the guest reaches ``startup_checkpoint`` with X=$B0, SP=$FF, the
expected MPR mapping, I=1/D=0, work-RAM marker ``BOOT!`` at $2200 and the
non-zero CD init state at $2205 -- all within the budgets below.

Budgets (explicit and distinct):
  RUNLESS_STEP_BUDGET  = 128 instructions per cold/warm cycle (probe count arg)
  RUNLESS_FRAME_BUDGET = 600 RunToVBlank calls per probe run (analytic bound:
                         1 loaded check + 128 cold + 32 nonreturning + 128 warm)
  RUNLESS_TIMEOUT_S    = 120 wall-clock seconds per probe subprocess

RED-proof (shift-aware, wait-loop parked): inserting a genuine 12-byte RUN-wait
(select button nibble via $1000, spin while the RUN bit reads set = released)
at the MPR-ready point shifts every downstream byte by +12, so the RED test
must handle the shifted layout explicitly: IRQ vectors are repointed to the
shifted unexpected-interrupt handler, mutant symbols/labels are shifted by
+12 past the anchor, and the assertion targets the ACTUAL wait-loop PCs
(LDA $1000 at anchor+5, AND #$08 at anchor+8, BNE at anchor+10) with the
guest observably remaining inside that loop on cold AND warm separately while
RUN stays released. The same stage check must report NOT-reached checkpoint
(not any ValueError). A wait-disabled control mutant (same 12-byte
shape/shift, AND #$00 so BNE never takes) must still reach the shifted
checkpoint (GREEN), proving the RED parks on the RUN condition and not on
the insertion shift. The mutant is built purely in-memory/in-temp-dir inside
the RED/control tests (no src/ change, never committed) and the file is
deleted before each test ends.

Static spelling guard (option-a fix for the Wave-14 follow-up review, R16-1
extends it to TST/TSB/TRB): the probe source must contain no DIRECT numeric
spelling of the controller port ``$1000`` (= 4096) in assembly code --
plain ``$1000``, ca65-legal padded hex (``$01000``, ``$001000``, ...), bare
decimal (``4096``, ``04096``, ..., optional ``,X``/``,Y``), or the exact binary
form. HuC6280 test/set/clear forms count as direct reads: ``TST #imm,mem``
reads the absolute address in its SECOND operand (``tst #$08,4096`` spins on
the RUN bit exactly like ``lda 4096`` / ``and #$08`` / ``bne``), and absolute
``TSB``/``TRB`` read-modify-write the port -- so decimal/binary spellings of
those operands trip the guard too (``tst #$08,%1000000000000``, ``tsb 4096``,
``trb 4096``). Longer LBA-style literals (``$10000``, ``$010000``), immediate
constant loads (``LDA #4096``, bare ``TST #4096`` with no memory operand), and
longer decimals stay silent (negative controls below). Detection boundary:
literal spellings only. The hex rule is mnemonic-ungated (any ``$1000``
spelling trips it, TST/TSB/TRB included); decimal/binary stay
operand-positioned behind the mnemonic gate. JMP/JSR stay excluded (control
flow to a wait loop, not reads). Constructed/indirect ports (a
runtime-computed pointer fed to ``LDA (zp),Y``, off-file alias equates,
equate/`=` aliases resolving to $1000, macro-generated operands) stay OUT OF
SCOPE: this is a literal-spelling guard, not assembler analysis.

Genuine System Card RUN behavior (press-to-boot, disc boot, CD-hardware IPL,
commercial media, reference BIOS behavior) is UNKNOWN and stays UNOBSERVED:
see UNOBSERVED_STAGES and build_runless_report(). Those stages are never
claimed here.
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "integration"))

from build_rom import build  # noqa: E402
from build_startup import (  # noqa: E402
    EXPECTED_MPR,
    MARKER,
    STARTUP_CODE,
    SYMBOL_OFFSETS,
    build_startup,
    verify_startup,
)
from environment import requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402

# Explicit, distinct budgets (steps: instructions/cycle; frames: VBlanks/run; timeout: seconds/run).
RUNLESS_STEP_BUDGET = 128
RUNLESS_FRAME_BUDGET = 600
RUNLESS_TIMEOUT_S = 120

# The only stage this file ever asserts (synthetic diagnostic checkpoint, not a BIOS boot).
OBSERVED_STAGE = "startup_checkpoint (X=$B0, SP=$FF, MPR pinned, RAM BOOT!, CD state 1)"

# Genuine behaviors that cannot be observed with synthetic inputs: never claimed, always UNOBSERVED.
UNOBSERVED_STAGES = (
    "genuine RUN-press boot requirement",
    "disc-present CD boot",
    "CD-hardware IPL",
    "commercial-media behavior",
    "reference System Card behavior",
)

# Genuine RUN-wait fragment: LDA #$00 / STA $1000 (button nibble) / loop: LDA $1000 /
# AND #$08 / BNE loop. RUN is active-low bit 3, so with RUN released the bit reads
# set and the loop spins; a RUN press (bit clear) would fall through.
RUN_WAIT = bytes.fromhex("a9 00 8d 00 10 ad 00 10 29 08 d0 f9")
RUN_WAIT_LOOP_TARGET = 5  # the BNE lands on the loop's LDA $1000 (byte 5 of the fragment)
# The 12-byte insert shifts every downstream byte by this amount: mutant
# symbols/labels/vectors must be shifted explicitly (Review R2). The RED test
# never uses the original symbols against the mutant for attribution.
RUN_WAIT_SHIFT = len(RUN_WAIT)
# Wait-loop instruction offsets inside the fragment: LDA $1000 / AND #$08 / BNE.
RUN_WAIT_LOOP_OFFSETS = (5, 8, 10)
# Wait-disabled control: identical 12-byte shape/shift, but AND #$00 forces
# Z=1 so BNE never takes and the guest falls through to the shifted checkpoint.
RUN_WAIT_DISABLED = bytes.fromhex("a9 00 8d 00 10 ad 00 10 29 00 d0 f9")
MPR_READY_OFFSET = SYMBOL_OFFSETS["startup_mpr_ready"]
OVERRIDES_HI_FILE = 0xFF7A - 0xE000  # bank0 file offset of the OVERRIDES_HI tail

# Direct numeric spellings of the controller port $1000 (= 4096) that ca65
# accepts in an absolute-address operand. The hex form allows leading zeros
# ($01000, $001000, ...) but refuses a longer hex tail so LBA-style literals
# ($10000, $010000, ...) stay silent. Decimal/binary forms are
# operand-positioned (memory-access mnemonic + bare number, optional ,X/,Y)
# so immediates (LDA #4096: a constant load, not a port read) and longer
# numerics (40960, ...) stay silent. The mnemonic allow-list covers every
# absolute-addressed load/store/compare/read-modify op that can observe the
# port, including LDX/LDY (index-register loads), CPX/CPY (index-register
# compares), TSB/TRB (absolute read-modify-write: `tsb 4096`, `trb 4096`),
# and TST (HuC6280 `TST #imm,mem` reads the absolute address in its SECOND
# operand: `tst #$08,4096` spins on the RUN bit exactly like `lda 4096` /
# `and #$08` / `bne`, so it must be caught; the TST branch matches `#imm,`
# then the port, so bare `tst #4096` (immediate shape, no memory operand)
# stays silent). The binary-spelled `ldx %0001000000000000` reads the port
# and must be caught, as must `tst #$08,%1000000000000000`. JMP/JSR stay
# deliberately unlisted: jumps to a wait loop are control flow, not reads
# (no port observation) -- silent by decision, not omission. The optional
# ,X/,Y suffix is tolerated uniformly without enforcing which indexed forms
# the hardware offers (fail-closed spelling guard, not assembler validation).
# Matching runs on the `;`-stripped code part of each line: prose may name
# the port, code may not spell it.
# Constructed/indirect forms (runtime-computed pointers, off-file equates,
# macro-generated operands) are OUT OF SCOPE -- literal spellings only.
CONTROLLER_HEX = re.compile(r"\$0*1000(?![0-9A-Fa-f])")
CONTROLLER_DEC = re.compile(
    r"(?:lda|sta|stx|sty|ldx|ldy|cpx|cpy|cmp|and|ora|eor|adc|sbc|bit|inc|dec|asl|lsr|rol|ror|tsb|trb)"
    r"\s+0*4096(?![0-9])(?:\s*,\s*[xy])?"
    r"|tst\s+#[^;\n]*?,\s*0*4096(?![0-9])(?:\s*,\s*[xy])?", re.IGNORECASE)
CONTROLLER_BIN = re.compile(
    r"(?:lda|sta|stx|sty|ldx|ldy|cpx|cpy|cmp|and|ora|eor|adc|sbc|bit|inc|dec|asl|lsr|rol|ror|tsb|trb)"
    r"\s+%0*1000000000000(?![01])(?:\s*,\s*[xy])?"
    r"|tst\s+#[^;\n]*?,\s*%0*1000000000000(?![01])(?:\s*,\s*[xy])?", re.IGNORECASE)


def find_direct_controller_accesses(text):
    """(line, code) hits spelling the controller port directly in assembly code.

    Pure string scan of the `;`-stripped code part of each line: no assembly,
    no emulation, no file I/O. The whole-text `$1000` ban stays asserted
    separately (even a commented address is one paste away from a RUN-wait).
    """
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        code = line.split(";")[0]
        if CONTROLLER_HEX.search(code) or CONTROLLER_DEC.search(code) or CONTROLLER_BIN.search(code):
            hits.append((lineno, code.strip()))
    return hits


# Committed RED fixtures: the review's evasions, shaped as the genuine
# RUN-wait (LDA port / AND #$08 / BNE spin) so the guard is proven against the
# attack itself, plus minimal single-line spelling variants.
RUN_WAIT_EVASION_DECIMAL = "wait:\n    lda 4096\n    and #$08\n    bne wait\n"
RUN_WAIT_EVASION_HEX_PADDED = "wait:\n    lda $01000\n    and #$08\n    bne wait\n"
# Index-register evasions (review miss: LDX/LDY/CPX/CPY were absent from the
# allow-lists). Each is shaped as a genuine RUN-wait -- port read into or
# compared against the index register, flag test, BNE spin -- so the guard is
# proven against the attack itself, not a bare spelling.
RUN_WAIT_EVASION_LDX_DECIMAL = "wait:\n    ldx 4096\n    txa\n    and #$08\n    bne wait\n"
RUN_WAIT_EVASION_LDY_DECIMAL = "wait:\n    ldy 4096\n    tya\n    and #$08\n    bne wait\n"
RUN_WAIT_EVASION_CPX_DECIMAL = "    ldx #$08\nwait:\n    cpx 4096\n    bne wait\n"
RUN_WAIT_EVASION_LDX_BINARY = "wait:\n    ldx %0001000000000000\n    txa\n    and #$08\n    bne wait\n"
# TST evasions (R16-1 residual: TST was absent from the allow-lists, so
# `tst #$08,4096` / `tst #$08,%1000000000000` evaded as genuine two-instruction
# RUN-waits -- TST sets flags from the port read, BNE spins while RUN reads
# released). TSB/TRB absolute (`tsb 4096`, `trb 4096`) read-modify-write the
# port and must be caught in decimal/binary spellings (hex stays covered by
# the mnemonic-ungated hex rule). ca65-legal: assembled with the pinned
# toolchain ca65 (V2.19 Git 71746c829) -- `tst #$08,4096` ($93),
# `tst #$08,4096,x` / `TST #$08,$01000,X` ($B3), `tsb`/`trb 4096` all
# assemble; `tst #$08,4096,y` and `tsb 4096,x` are rejected (Illegal
# addressing mode), so the guard's uniform ,X/,Y tolerance is fail-closed
# rather than a hardware claim. Consistent with the committed
# `tst #$80, $2200` fixture (tests/fixtures/opcodes.s) and the repo parser
# (`TST #imm, mem[,x]` in tools/c3_asm.py).
RUN_WAIT_EVASION_TST_DECIMAL = "wait:\n    tst #$08,4096\n    bne wait\n"
RUN_WAIT_EVASION_TST_BINARY = "wait:\n    tst #$08,%0001000000000000\n    bne wait\n"
CONTROLLER_SPELLING_RED_CASES = (
    RUN_WAIT_EVASION_DECIMAL,
    RUN_WAIT_EVASION_HEX_PADDED,
    RUN_WAIT_EVASION_LDX_DECIMAL,
    RUN_WAIT_EVASION_LDY_DECIMAL,
    RUN_WAIT_EVASION_CPX_DECIMAL,
    RUN_WAIT_EVASION_LDX_BINARY,
    RUN_WAIT_EVASION_TST_DECIMAL,
    RUN_WAIT_EVASION_TST_BINARY,
    "    sta $001000\n",
    "    lda 04096\n",
    "    lda $01000,x\n",
    "    LDA 4096,Y\n",
    "    lda %0001000000000000\n",
    "    tst #$08,04096\n",
    "    TST #$08,4096,X\n",
    "    tst #$02,%0001000000000000,x\n",
    "    tsb 4096\n",
    "    trb 4096\n",
    "    tsb %0001000000000000\n",
    "    trb 04096\n",
)
# Negative controls: legitimate numerics the guard must NOT flag (LBA-style
# long hex incl. longer binary, immediates, longer decimals, the probe's own
# work-RAM stores and diagnostic immediates).
CONTROLLER_SPELLING_GREEN_CASES = (
    "    lda $010000 ; LBA math, not the controller port\n",
    "    lda $10000\n",
    "    lda %10000000000000 ; 8192, longer binary stays silent\n",
    "    lda #4096 ; immediate constant load, not a port read\n",
    "    lda 40960 ; longer decimal, not 4096\n",
    "    sta $2200\n",
    "    ldx #$B0\n",
    "    tst #$08,40960 ; longer decimal, not 4096\n",
    "    tst #$08,$10 ; zero-page test, not the port\n",
    "    tsb $2200 ; work-RAM RMW, not the port\n",
    "    tst #4096 ; immediate shape, no memory operand\n",
)


def probe_vblank_total(steps):
    """Analytic RunToVBlank count for one api-probe run: 1 loaded check + steps + 32 + steps."""
    return 1 + steps + 32 + steps


def _insert_wait_fragment(payload, fragment):
    """Length-preserving insert of a 12-byte wait fragment at the MPR-ready point.

    Pure bytes-in/bytes-out on a built image: no src/ change. The insert drops
    12 bytes of 0xFF padding just before the vectors (refuses when the dropped
    tail is not padding), so the bank stays 8 KiB, but every downstream guest
    address shifts by +12. IRQ vectors are repointed to the shifted
    unexpected-interrupt handler; the reset vector is unchanged. Callers must
    use shifted_mutant_symbols()/mutant labels for attribution, never the
    original symbols. MPR0=$FF at the anchor, so $1000 is controller I/O.
    """
    if len(fragment) != RUN_WAIT_SHIFT:
        raise ValueError("wait fragment must stay 12 bytes so the shift is exact")
    if bytes(payload[0x1000:0x1000 + len(payload)] or b"") == b"":
        raise ValueError("empty ROM image")
    anchor = 0x1000 + SYMBOL_OFFSETS["startup_mpr_ready"]
    if bytes(payload[anchor:anchor + 3]) != bytes.fromhex("a2 ff 9a"):
        raise ValueError("MPR-ready anchor is not LDX #$FF; refusing to place the RUN-wait")
    if fragment[-2] != 0xD0:
        raise ValueError("wait fragment does not end in BNE")
    landing = len(fragment) + (fragment[-1] - 256 if fragment[-1] & 0x80 else fragment[-1])
    if landing != RUN_WAIT_LOOP_TARGET:
        raise ValueError("wait fragment does not loop to its own LDA $1000")
    bank = bytearray(payload[0x0000:0x2000])
    if len(bank) != 0x2000:
        raise ValueError("bank image missing")
    # The 12 bytes are reclaimed from the verified BOOT tail padding, never
    # from the code: the startup builder places exactly STARTUP_CODE at $F000,
    # so 0x1000 + len(STARTUP_CODE) is the first padding byte (the same code_end
    # verify_diagnostic_tail checks). OVERRIDES_HI ($FF7A-$FFF5) is fully linked,
    # so the padding window ends at $FF7A. Searching from the code end means a
    # run of $FF bytes *inside* BOOT code can never be selected.
    padding_start = 0x1000 + len(STARTUP_CODE)
    if bytes(bank[padding_start:OVERRIDES_HI_FILE]) != b"\xff" * (OVERRIDES_HI_FILE - padding_start):
        raise ValueError("BOOT tail is not all padding; refusing")
    drop_at = None
    for i in range(padding_start, OVERRIDES_HI_FILE - len(fragment) + 1):
        if bytes(bank[i:i + len(fragment)]) == b"\xff" * len(fragment):
            drop_at = i
            break
    if drop_at is None:
        raise ValueError("no 12-byte padding run in the BOOT tail; refusing")
    dropped = bytes(bank[drop_at:drop_at + len(fragment)])
    if dropped != b"\xff" * len(fragment):
        raise ValueError("mutant would clobber non-padding bytes; refusing")
    old_unexpected = 0xF000 + SYMBOL_OFFSETS["startup_unexpected_interrupt"]
    if bytes(bank[0x1FF6:0x1FFE]) != old_unexpected.to_bytes(2, "little") * 4:
        raise ValueError("IRQ vectors differ; refusing to place the RUN-wait")
    if bytes(bank[0x1FFE:0x2000]) != b"\x00\xf0":
        raise ValueError("reset vector differs; refusing to place the RUN-wait")
    new_unexpected = old_unexpected + len(fragment)
    new_vectors = new_unexpected.to_bytes(2, "little") * 4 + b"\x00\xf0"
    mutant = (bank[:anchor] + fragment + bank[anchor:drop_at]
              + bank[drop_at + len(fragment):0x1FF6] + new_vectors)
    if len(mutant) != 0x2000:
        raise ValueError("mutant bank size drifted")
    out = bytearray(payload)
    out[0x0000:0x2000] = mutant
    return bytes(out)


def make_run_wait_mutant(payload):
    """Insert the genuine RUN-wait (spins while RUN reads released)."""
    return _insert_wait_fragment(payload, RUN_WAIT)


def make_wait_disabled_mutant(payload):
    """Control mutant: same 12-byte shift, AND #$00 so the wait never spins."""
    return _insert_wait_fragment(payload, RUN_WAIT_DISABLED)


def shifted_mutant_symbols(base_symbols):
    """Mutant addresses for the shifted layout: +12 past the MPR-ready anchor."""
    shifted = {}
    for name, addr in base_symbols.items():
        shifted[name] = addr + (RUN_WAIT_SHIFT if SYMBOL_OFFSETS[name] > MPR_READY_OFFSET else 0)
    return shifted


def wait_loop_pcs(mutant_symbols):
    """ACTUAL wait-loop PCs: LDA/AND/BNE at anchor+5/+8/+10 (RUN released parks here)."""
    anchor = mutant_symbols["startup_mpr_ready"]
    return {anchor + offset for offset in RUN_WAIT_LOOP_OFFSETS}


def write_mutant_labels(path, mutant_symbols):
    """Probe labels for the shifted layout plus explicit wait-loop PCs."""
    text = "".join(f"{name} {addr:04x}\n" for name, addr in sorted(mutant_symbols.items()))
    anchor = mutant_symbols["startup_mpr_ready"]
    text += f"run_wait_lda {anchor + 5:04x}\nrun_wait_and {anchor + 8:04x}\nrun_wait_bne {anchor + 10:04x}\n"
    Path(path).write_text(text, encoding="ascii")
    return Path(path)


def assert_parked_in_run_wait(records, mutant_symbols):
    """RED attribution: guest observably remains inside the RUN-wait loop.

    Checks the ACTUAL wait-loop PCs on cold AND warm separately, plus
    per-cycle TRACE showing wait-loop entry and no checkpoint. Raises
    ValueError naming the parked-vs-checkpoint mismatch (never a bare flag).
    """
    expected_phases = [row["phase"] for row in records["OBS"]]
    if expected_phases != ["loaded", "cold", "nonreturning", "warm"]:
        raise ValueError("missing real-core cold/warm observations")
    pcs = wait_loop_pcs(mutant_symbols)
    checkpoint = mutant_symbols["startup_checkpoint"]
    by_phase = {row["phase"]: row for row in records["OBS"]}
    for phase in ("cold", "warm"):
        if phase not in by_phase:
            raise ValueError(f"RED {phase}: observation missing, cannot attribute wait-loop parking")
        pc = by_phase[phase]["pc"]
        if pc == checkpoint:
            raise ValueError(f"RED {phase}: reached startup_checkpoint, did not park in RUN-wait loop")
        if pc not in pcs:
            wanted = ", ".join(f"{p:#06x}" for p in sorted(pcs))
            raise ValueError(
                f"RED {phase}: did not park in RUN-wait loop: pc {pc:#06x} not in wait PCs ({wanted}) while RUN released")
    for cycle in ("cold", "warm"):
        phases = {row["phase"] for row in records["TRACE"] if row["cycle"] == cycle}
        if "startup_checkpoint" in phases:
            raise ValueError(f"RED {cycle}: TRACE reached startup_checkpoint, did not park in RUN-wait loop")
        if "startup_mpr_ready" not in phases:
            raise ValueError(f"RED {cycle}: never reached MPR-ready wait entry")
        if not {"run_wait_lda", "run_wait_and", "run_wait_bne"} & phases:
            raise ValueError(f"RED {cycle}: never entered RUN-wait loop PCs while RUN released")


def check_runless_autoboot(records, symbols):
    """The stage the OSS/probe path must reach automatically (RUN released, never driven)."""
    if [row["phase"] for row in records["OBS"]] != ["loaded", "cold", "nonreturning", "warm"]:
        raise ValueError("missing real-core cold/warm observations")
    if records["OBS"][0]["pc"] != symbols["startup_entry"]:
        raise ValueError("guest did not load the reset vector")
    for row in records["OBS"][1:]:
        if (row["pc"], row["x"], row["sp"]) != (symbols["startup_checkpoint"], 0xB0, 0xFF):
            raise ValueError("guest did not auto-boot to the checkpoint (RUN-wait would park it here)")
        if row["mpr"] != EXPECTED_MPR:
            raise ValueError("auto-boot MPR mapping mismatch")
        if not row["p"] & 4 or row["p"] & 8:
            raise ValueError("auto-boot interrupt/decimal flags differ")
        window = bytes.fromhex(row["work_ram_0200_hex"])
        if window[:len(MARKER)] != MARKER:
            raise ValueError("auto-boot RAM marker mismatch")
        if window[5] != 1:
            raise ValueError("auto-boot CD init state byte differs (must be non-zero, unlike power-on RAM)")
    for cycle in ("cold", "warm"):
        seen = {row["phase"] for row in records["TRACE"] if row["cycle"] == cycle}
        for phase in ("startup_mpr_ready", "startup_stack_ready", "startup_marker_write",
                      "startup_checkpoint"):
            if phase not in seen:
                raise ValueError(f"guest never reached {phase} on {cycle} without RUN")
        if any(row["cycle"] == cycle and row["phase"] == "startup_unexpected_interrupt"
               for row in records["TRACE"]):
            raise ValueError("unexpected interrupt trap executed")


def build_runless_report(stage, observed_ok, budgets, unobserved=UNOBSERVED_STAGES):
    """Evidence report: the observed stage gets PASS/FAIL, everything else stays UNOBSERVED."""
    return {
        "scope": "synthetic runless auto-boot ONLY; no genuine BIOS, disc, or commercial media",
        "observed_stage": stage,
        "status": "PASS" if observed_ok else "FAIL",
        "budgets": dict(budgets),
        "input": "released baseline; harness never presses or releases RUN",
        "unobserved": {name: "UNOBSERVED" for name in unobserved},
    }


def run_probe(probe, rom, cue, labels, steps):
    """Run the api probe with this file's step/timeout budgets and parse its records."""
    completed = subprocess.run(
        [str(probe), str(rom), str(cue), str(steps), str(labels)],
        check=True, capture_output=True, text=True, timeout=RUNLESS_TIMEOUT_S)
    records = {}
    for prefix in ("OBS", "TRACE", "CAP", "BANK"):
        records[prefix] = [json.loads(line[len(prefix) + 1:]) for line in completed.stdout.splitlines()
                           if line.startswith(prefix + " ")]
    if len(records["CAP"]) != 1 or records["CAP"][0].get("instruction_step") is not True:
        raise ValueError("instruction-step debugger capability missing")
    if records["CAP"][0].get("cdrom_hardware") is not True or records["CAP"][0].get("cdrom_media") is not True:
        raise ValueError("System Card/CD path not used for the runless observation")
    return records


class RunlessStaticTests(unittest.TestCase):
    def test_autoboot_source_never_reads_run(self):
        text = (ROOT / "src" / "startup_probe.s").read_text(encoding="ascii")
        self.assertNotIn("$1000", text)
        for token in ("RUN", "KeyPressed", "KeyReleased", "JOY", "$1800"):
            self.assertNotIn(token, text)
        # Direct numeric spellings (Wave-14 follow-up: `lda 4096` / `lda $01000`
        # evaded the bare-`$1000` check). The shipped probe stays silent (GREEN);
        # committed evasion fixtures shaped as the genuine RUN-wait must be
        # caught (RED); legitimate LBA math and immediates stay silent.
        self.assertEqual(find_direct_controller_accesses(text), [],
                         "probe source spells the controller port directly")
        for snippet in CONTROLLER_SPELLING_RED_CASES:
            self.assertNotEqual(find_direct_controller_accesses(snippet), [],
                                f"evasion not caught: {snippet!r}")
        for snippet in CONTROLLER_SPELLING_GREEN_CASES:
            self.assertEqual(find_direct_controller_accesses(snippet), [],
                             f"legitimate numeric flagged: {snippet!r}")

    def test_harness_never_drives_run_baseline_is_released(self):
        text = (ROOT / "tests" / "integration" / "geargrafx_api_probe.cpp").read_text(encoding="ascii")
        for token in ("KeyPressed", "KeyReleased", "GG_KEY_RUN", "GG_CONTROLLER"):
            self.assertNotIn(token, text)

    def test_budgets_explicit_distinct_and_sufficient(self):
        self.assertEqual(len({RUNLESS_STEP_BUDGET, RUNLESS_FRAME_BUDGET, RUNLESS_TIMEOUT_S}), 3)
        for budget in (RUNLESS_STEP_BUDGET, RUNLESS_FRAME_BUDGET, RUNLESS_TIMEOUT_S):
            self.assertIs(type(budget), int)
            self.assertGreater(budget, 0)
        # Each debugger step costs exactly one RunToVBlank (one_instruction), plus the
        # probe's 1 loaded check and 32 nonreturning steps: the frame budget must cover that.
        self.assertEqual(probe_vblank_total(RUNLESS_STEP_BUDGET), 2 * RUNLESS_STEP_BUDGET + 33)
        self.assertLessEqual(probe_vblank_total(RUNLESS_STEP_BUDGET), RUNLESS_FRAME_BUDGET)

    def test_genuine_run_requirements_are_not_expectations(self):
        report = build_runless_report(OBSERVED_STAGE, True, {"steps": RUNLESS_STEP_BUDGET})
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(set(report["unobserved"]), set(UNOBSERVED_STAGES))
        for name, verdict in report["unobserved"].items():
            self.assertEqual(verdict, "UNOBSERVED", name)
        self.assertNotIn("genuine", report["observed_stage"].lower())

    def test_run_wait_fragment_loops_on_released_run(self):
        self.assertEqual((len(RUN_WAIT), len(RUN_WAIT_DISABLED)), (12, 12))
        self.assertEqual(RUN_WAIT[:5], bytes.fromhex("a9 00 8d 00 10"))
        self.assertEqual(RUN_WAIT[5:10], bytes.fromhex("ad 00 10 29 08"))
        landing = len(RUN_WAIT) + (RUN_WAIT[-1] - 256)
        self.assertEqual((RUN_WAIT[-2], landing), (0xD0, RUN_WAIT_LOOP_TARGET))
        # Wait-loop instruction offsets inside the fragment (LDA/AND/BNE).
        self.assertEqual(RUN_WAIT_LOOP_OFFSETS, (5, 8, 10))
        self.assertEqual(RUN_WAIT[5], 0xAD)
        self.assertEqual(RUN_WAIT[8], 0x29)
        self.assertEqual(RUN_WAIT[10], 0xD0)
        # Control keeps the 12-byte shape/shift but can never spin (AND #$00).
        self.assertEqual(RUN_WAIT_DISABLED[:8], RUN_WAIT[:8])
        self.assertEqual((RUN_WAIT_DISABLED[8], RUN_WAIT_DISABLED[9]), (0x29, 0x00))
        self.assertEqual(RUN_WAIT_DISABLED[10:], RUN_WAIT[10:])
        self.assertEqual(RUN_WAIT_SHIFT, 12)

    def test_shifted_mutant_symbols_preserve_anchor_shift_downstream(self):
        base = {name: 0xF000 + offset for name, offset in SYMBOL_OFFSETS.items()}
        shifted = shifted_mutant_symbols(base)
        self.assertEqual(shifted["startup_entry"], base["startup_entry"])
        self.assertEqual(shifted["startup_mpr_ready"], base["startup_mpr_ready"])
        for name in ("startup_stack_ready", "startup_marker_write", "startup_cd_state",
                       "startup_checkpoint", "startup_unexpected_interrupt"):
            self.assertEqual(shifted[name], base[name] + RUN_WAIT_SHIFT, name)
        anchor = shifted["startup_mpr_ready"]
        self.assertEqual(wait_loop_pcs(shifted), {anchor + 5, anchor + 8, anchor + 10})

    def test_mutant_builder_is_fail_closed(self):
        with self.assertRaises(ValueError):
            make_run_wait_mutant(b"")
        with self.assertRaises(ValueError):
            make_run_wait_mutant(bytes(262144))
        with self.assertRaises(ValueError):
            make_wait_disabled_mutant(b"")
        with self.assertRaises(ValueError):
            make_wait_disabled_mutant(bytes(262144))


@requires_cc65
class RunlessAutobootRealCoreTests(unittest.TestCase):
    STEP_BUDGET = RUNLESS_STEP_BUDGET

    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="pce-runless-autoboot-")
        root = Path(cls.temp.name)
        try:
            cls.base_path = build(root / "base")
            cls.base = cls.base_path.read_bytes()
            cls.output = root / "startup"
            cls.rom_path = build_startup(cls.base_path, cls.output, "debug")
            cls.payload = cls.rom_path.read_bytes()
            verify_startup(cls.payload, cls.base)
            cls.symbols = {name: 0xF000 + offset for name, offset in SYMBOL_OFFSETS.items()}
            cls.labels = cls.output / "trace-labels.txt"
            (root / "disc.bin").write_bytes(bytes(2352 * 32))
            cls.cue = root / "disc.cue"
            cls.cue.write_text('FILE "disc.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
            probe_dir = root / "probe"
            probe_dir.mkdir(parents=True, exist_ok=True)
            cls.probe = api.compile_probe(probe_dir)
        except Exception as error:
            if "BLOCKED" in str(error) or "missing" in str(error).lower():
                raise unittest.SkipTest(f"SKIP real-core runless auto-boot: {error}")
            raise

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_autoboot_reaches_checkpoint_with_run_released(self):
        records = run_probe(self.probe, self.rom_path, self.cue, self.labels, self.STEP_BUDGET)
        check_runless_autoboot(records, self.symbols)
        report = build_runless_report(OBSERVED_STAGE, True, {
            "steps_per_cycle": RUNLESS_STEP_BUDGET,
            "frame_budget": RUNLESS_FRAME_BUDGET,
            "timeout_s": RUNLESS_TIMEOUT_S,
        })
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(all(v == "UNOBSERVED" for v in report["unobserved"].values()))

    def test_run_wait_insertion_flips_red(self):
        # 12-byte insert shifts downstream +12: attribute RED to wait-loop
        # parking with shifted symbols/labels/vectors, never original symbols.
        mutant = make_run_wait_mutant(self.payload)

        self.assertNotEqual(mutant, self.payload)
        with self.assertRaises(ValueError):
            verify_startup(mutant, self.base)
        mutant_symbols = shifted_mutant_symbols(self.symbols)
        self.assertEqual(mutant_symbols["startup_mpr_ready"], self.symbols["startup_mpr_ready"])
        self.assertEqual(mutant_symbols["startup_checkpoint"],
                         self.symbols["startup_checkpoint"] + RUN_WAIT_SHIFT)
        new_unexpected = mutant_symbols["startup_unexpected_interrupt"]
        self.assertEqual(mutant[0x1FF6:0x1FFE], new_unexpected.to_bytes(2, "little") * 4)
        self.assertEqual(mutant[0x1FFE:0x2000], b"\x00\xf0")
        # Steps are instructions/cycle; frames stay analytic-only (see budgets test).
        mutant_labels = write_mutant_labels(Path(self.temp.name) / "run-wait-mutant-labels.txt",
                                             mutant_symbols)
        mutant_path = Path(self.temp.name) / "run-wait-mutant-not-bios.pce"
        try:
            mutant_path.write_bytes(mutant)
            records = run_probe(self.probe, mutant_path, self.cue, mutant_labels, self.STEP_BUDGET)
            # ACTUAL wait-loop PCs on cold AND warm separately (RUN released parks here).
            try:
                assert_parked_in_run_wait(records, mutant_symbols)
            except ValueError as error:
                self.fail(f"RED attribution failed: {error}")
            # NOT-reached checkpoint (not any ValueError): the same stage check
            # against the SHIFTED checkpoint must report the checkpoint miss.
            with self.assertRaises(ValueError) as ctx:
                check_runless_autoboot(records, mutant_symbols)
            self.assertIn("checkpoint", str(ctx.exception).lower(),
                            f"RED must report NOT-reached checkpoint, got: {ctx.exception}")
        finally:
            mutant_path.unlink(missing_ok=True)
            mutant_labels.unlink(missing_ok=True)
        self.assertFalse(mutant_path.exists())
        self.assertFalse(mutant_labels.exists())

    def test_wait_disabled_control_reaches_checkpoint(self):
        # Same 12-byte shape/shift with the wait disabled: GREEN at the shifted
        # checkpoint proves the RED parks on the RUN condition, not the shift.
        mutant = make_wait_disabled_mutant(self.payload)
        self.assertNotEqual(mutant, self.payload)
        mutant_symbols = shifted_mutant_symbols(self.symbols)
        mutant_labels = write_mutant_labels(Path(self.temp.name) / "wait-disabled-mutant-labels.txt",
                                             mutant_symbols)
        mutant_path = Path(self.temp.name) / "wait-disabled-mutant-not-bios.pce"
        try:
            mutant_path.write_bytes(mutant)
            records = run_probe(self.probe, mutant_path, self.cue, mutant_labels, self.STEP_BUDGET)
            check_runless_autoboot(records, mutant_symbols)  # must not raise: GREEN
        finally:
            mutant_path.unlink(missing_ok=True)
            mutant_labels.unlink(missing_ok=True)
        self.assertFalse(mutant_path.exists())
        self.assertFalse(mutant_labels.exists())

    def test_step_budget_too_small_is_not_a_verdict(self):
        records = run_probe(self.probe, self.rom_path, self.cue, self.labels, 4)
        with self.assertRaises(ValueError):
            check_runless_autoboot(records, self.symbols)


    def test_insert_refuses_when_boot_tail_is_not_padding(self):
        # RED proof for CR50-01: a non-$FF byte anywhere in the BOOT tail must
        # refuse, instead of the old "search backwards for any $FF run" behaviour
        # that could delete bytes inside BOOT code.
        padding_start = 0x1000 + len(STARTUP_CODE)
        mutated = bytearray(self.payload)
        mutated[padding_start] = 0x00
        with self.assertRaisesRegex(ValueError, "BOOT tail is not all padding"):
            make_run_wait_mutant(bytes(mutated))

if __name__ == "__main__":
    unittest.main()
