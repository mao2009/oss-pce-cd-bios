"""W14-H: the IPL loader program never touches the controller port (RUN-less pin).

Host-only source-property test: pure stdlib, no cc65, no emulator, no
``./rom/`` access, no commercial bytes, no System Card compatibility claim.
NOT a BIOS ABI. ``release_eligible=false`` is unchanged.

Grounds (SOURCE_CONFIRMED, re-verified by this test on every run):
``tests/integration/ipl_loader_rom.s`` -- the DEV/PUBLIC multi-sector IPL
loader that runs from RESET through ``jmp (R_ENTRY)`` -- performs CD-hardware
I/O at ``$1800-$1804`` and stages sectors in work-RAM BUF ``$2200-$29FF``,
but contains no reference to the controller port ``$1000`` and no
controller/joystick symbols. A RUN-wait (``LDA $1000`` / ``AND #$08`` /
``BNE`` spin, cf. the #929 RED fragment for ``src/startup_probe.s``) inserted
into this path would hang synthetic boots the same way; this test is the
loader-side guard for that #929 regression class and for the standing rule
that OSS stays RUN-less (genuine RUN observations never become OSS
expectations).

Detector (R15-1, mirrors the #929 ``controller_literal_hits`` tripwire):
direct literal spellings of ``$1000 == 4096`` trip the detector wherever they
appear -- hex with any leading zeros (``$1000``, ``$01000``, ``$001000``,
...), decimal with any leading zeros (``4096``, ``04096``, ...), and ca65
``%``-prefix binary with any leading zeros (``%1000000000000``,
``%0001000000000000``). The detector is literal-based and therefore
mnemonic-agnostic by construction: ``LDX``/``LDY`` and every other direct CPU
memory-read mnemonic (``CMP``, ``AND``, ``ORA``, ``EOR``, ``BIT``, ``ADC``,
``SBC``, ``CPX``, ``CPY``, ...) trip on the operand exactly like ``LDA``,
and ``,X``/``,Y`` indexed operands trip because the base literal still
matches (the hex lookahead only excludes further hex digits, so a trailing
``,X``/``,Y`` never shields the hit). The RED tests below pin each of these
spellings with genuine wait-shaped fragments.

Comment ban (NOT weakened by R15-1): the whole-file check covers code AND
comments -- a commented address is one paste away from a RUN-wait. RED
fixtures include commented spellings to pin this.

Completeness note: any DIRECT-literal controller access from this
self-contained file must spell one of the covered forms somewhere (even an
alias definition such as ``JOY = $1000`` contains the token), so the
whole-file literal check is the complete guard for the direct-literal class;
the word check is a readability backstop only.

Residual scope (NOT covered, documented, unchanged by R15-1): computed
addresses (``4095+1``, ``ADDR+1``, ``$1000+0``), base+index tricks that land
on the port without naming it (``$0FFF,X`` with ``X=1``), indirect forms
(``LDA (zp),Y``), underscore-separated binary (``%0001_0000_0000_0000``),
octal spellings, aliases defined in another file, and immediate low/high
derivations (``#<$1000``/``#>$1000`` trip the tripwire fail-closed by design,
same as comments, even though an immediate alone cannot fetch memory).

Scope: the loader program file only. The DEV/PUBLIC BIOS images additionally
link the normal DEV override set (which legitimately includes controller
readers such as EX_JOYSNS ``$21``) plus ``src/ipl_loader_g5_glue.s`` (data
record only), ``src/cd_base_proto.s`` and ``src/cd_read_link.s``; no claim is
made about those files here. The handoff/entry state at IPLJMP (MPRs, stack,
registers) is UNKNOWN commercial behavior and is not asserted.

Fit: this file adds zero ROM bytes (tracked tree untouched; proven by
``git status`` showing only this test file plus the green
``test_dev_capacity_floor`` $E800 gate).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOADER = ROOT / "tests" / "integration" / "ipl_loader_rom.s"

# Direct literal spellings of the controller port ($1000 == 4096) that a
# single-file string search can trip on. Hex allows any leading zeros
# ($1000, $01000, $001000, ...); decimal allows any leading zeros
# (4096, 04096, ...); binary allows any leading zeros on the 13-bit minimal
# form (%1000000000000, %0001000000000000, ...). The hex lookahead keeps
# longer LBA literals such as $10000/$010000 unflagged; the decimal
# lookarounds keep $4096 (hex), 14096/40960 (longer decimals) and identifier
# characters unflagged; the binary lookarounds keep longer binaries such as
# %10000000000000000 ($10000) and identifier characters unflagged.
# CONTROLLER_HEX is a strict superset of the original ``\$1000`` pin, so the
# $1000/comment ban is strengthened, never weakened.
CONTROLLER_HEX = re.compile(r"\$0*1000(?![0-9A-Fa-f])")
CONTROLLER_DEC = re.compile(r"(?<![0-9A-Za-z_$%])0*4096(?![0-9A-Za-z_])")
CONTROLLER_BIN = re.compile(r"(?<![0-9A-Za-z_$%])%0*1000000000000(?![01])")
CONTROLLER_WORDS = re.compile(
    r"(?i)\b(joypad|joystick|joy|keypressed|keyreleased|controller)\b"
)


def controller_literal_hits(text):
    """(lineno, line, kind) for each direct $1000/4096 literal in ``text``.

    ``kind`` is one of ``"hex"``/``"dec"``/``"bin"``. Code and comments are
    both scanned: the comment ban is part of the pin.
    """
    hits = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if CONTROLLER_HEX.search(line):
            hits.append((lineno, line.strip(), "hex"))
        if CONTROLLER_DEC.search(line):
            hits.append((lineno, line.strip(), "dec"))
        if CONTROLLER_BIN.search(line):
            hits.append((lineno, line.strip(), "bin"))
    return hits


def _code_part(line):
    """Assembly code before the ``;`` comment (ca65 has no other comment form)."""
    return line.split(";")[0]


# RED fixtures (R15-1): each spelling trips the detector. Every fragment is
# wait-shaped -- a port load masked/tested in a spin, the genuine RUN-wait
# shape -- so the pin proves the RUN-wait class is caught, not just the
# token in isolation. Each entry also names the detector kind expected.
RED_SNIPPETS = [
    ("lda-hex", "    lda $1000\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-dec", "    lda 4096\n    and #$08\nwait: bne wait\n", "dec"),
    ("lda-dec-pad", "    lda 04096\n    and #$08\nwait: bne wait\n", "dec"),
    ("lda-dec-pad2", "    lda 004096\n    and #$08\nwait: bne wait\n", "dec"),
    ("lda-hex-pad1", "    lda $01000\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-hex-pad2", "    lda $001000\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-hex-pad3", "    lda $00001000\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-bin", "    lda %1000000000000\n    and #$08\nwait: bne wait\n", "bin"),
    ("lda-bin-pad",
     "    lda %0001000000000000\n    and #$08\nwait: bne wait\n", "bin"),
    ("lda-x", "    lda $1000,x\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-x-padhex", "    lda $01000,X\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-x-dec", "    lda 4096,X\n    and #$08\nwait: bne wait\n", "dec"),
    ("lda-y", "    lda $1000,Y\n    and #$08\nwait: bne wait\n", "hex"),
    ("lda-y-dec", "    lda 4096,Y\n    and #$08\nwait: bne wait\n", "dec"),
    ("ldx", "    ldx $1000\nwait: bne wait\n", "hex"),
    ("ldy", "    ldy $1000\nwait: bne wait\n", "hex"),
    ("cmp", "    cmp $1000\nwait: bne wait\n", "hex"),
    ("and", "    and $1000\nwait: bne wait\n", "hex"),
    ("ora", "    ora $1000\nwait: bne wait\n", "hex"),
    ("eor", "    eor $1000\nwait: bne wait\n", "hex"),
    ("bit", "    bit $1000\nwait: bmi wait\n", "hex"),
    ("adc", "    adc $1000\nwait: bne wait\n", "hex"),
    ("sbc", "    sbc $1000\nwait: bne wait\n", "hex"),
    ("cpx", "    cpx $1000\nwait: bne wait\n", "hex"),
    ("cpy", "    cpy $1000\nwait: bne wait\n", "hex"),
    ("comment-hex", "; commented lda $1000 is one paste away\n", "hex"),
    ("comment-dec", "; poll port 4096 before boot\n", "dec"),
    ("comment-bin", "; mask %0001000000000000 leftover\n", "bin"),
]

# GREEN fixtures (R15-1): lookalikes that must stay clean -- longer LBA
# hex/dec/bin literals, immediate (non-memory-fetching) operands, the
# unrelated hex value $4096 (= 16534, not $1000), and ordinary loader traffic.
GREEN_SNIPPETS = [
    "    lda $10000\n",
    "    lda $010000\n",
    "; IPL_SEL=$FFFF -> $010000\n",
    "    and #$08\n",
    "    lda #$00\n",
    "    ldx #$FF\n",
    "    lda #1\n",
    "    lda #<IPL_SEL\n",
    "    lda #>IPL_SEL\n",
    "    lda 40960\n",
    "    lda 14096\n",
    "    lda FOO4096\n",
    "    lda $4096\n",
    "    lda $2200\n",
    "    lda $1801\n",
    "    lda %10000000000000000\n",
    "    lda %0000000000000000\n",
    "    jmp (R_ENTRY)\n",
]


class IplLoaderRunlessTests(unittest.TestCase):
    def test_loader_is_the_known_program(self):
        # Anti-vacuity: the file under test is the real CD-talking loader,
        # so the absences below are meaningful rather than empty-file passes.
        self.assertTrue(LOADER.is_file(), f"missing loader source: {LOADER}")
        text = LOADER.read_text(encoding="utf-8")
        self.assertGreater(len(text.splitlines()), 100,
                           "loader source unexpectedly short; wrong file?")
        for marker in ("validate_info", "probe_last", "copy_body", "launch",
                       "jmp (R_ENTRY)", "$1800", "BUF"):
            self.assertIn(marker, text,
                          f"loader identity marker missing: {marker!r}")

    def test_no_controller_address_anywhere(self):
        # The controller-port literal appears nowhere in the file -- not in
        # code and not even in comments (a commented address is one paste
        # away from a RUN-wait). R15-1: hex with any leading zeros, decimal
        # with any leading zeros, and %-binary forms are all banned; longer
        # LBA literals such as ``$010000`` stay allowed via the lookahead
        # guards (pinned GREEN below and by the live loader line 134 shape).
        text = LOADER.read_text(encoding="utf-8")
        hits = controller_literal_hits(text)
        self.assertEqual(hits, [],
                         f"controller port literal referenced: {hits!r}")

    def test_no_controller_symbols_in_code(self):
        text = LOADER.read_text(encoding="utf-8")
        hits = [(i + 1, line.strip()) for i, line in enumerate(text.splitlines())
                if CONTROLLER_WORDS.search(_code_part(line))]
        self.assertEqual(hits, [],
                         f"controller symbols in loader code: {hits!r}")

    def test_controller_detector_red_on_every_spelling(self):
        # RED sensitivity: every spelling family from R15-1 -- decimal,
        # leading-zero decimal, zero-padded hex, binary, X/Y-indexed
        # operands, LDX/LDY and the other direct CPU memory-read mnemonics,
        # and commented spellings -- must trip, with the expected kind.
        for label, snippet, kind in RED_SNIPPETS:
            hits = controller_literal_hits(snippet)
            self.assertNotEqual(hits, [],
                                f"detector missed equivalent spelling: {label!r}")
            kinds = {hit[2] for hit in hits}
            self.assertIn(kind, kinds,
                          f"detector kind mismatch for {label!r}: {kinds!r}")

    def test_controller_detector_green_on_lookalikes(self):
        # GREEN specificity: longer LBA literals, immediates (which fetch no
        # memory), longer decimals, identifiers, the unrelated value $4096,
        # longer/zero binaries, and ordinary loader traffic stay clean.
        for snippet in GREEN_SNIPPETS:
            self.assertEqual(controller_literal_hits(snippet), [],
                             f"detector false-positive: {snippet!r}")


if __name__ == "__main__":
    unittest.main()
