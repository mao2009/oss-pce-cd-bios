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

Completeness note: any controller access from this self-contained file must
spell ``$1000`` somewhere (even an alias definition such as ``JOY = $1000``
contains the token), so the whole-file address check is the complete guard;
the word check is a readability backstop only.

Scope: the loader program file only. The DEV/PUBLIC BIOS images additionally
link the normal DEV override set (which legitimately includes controller
readers such as EX_JOYSNS ``$21``) plus ``src/ipl_loader_g5_glue.s`` (data
record only), ``src/cd_base_proto.s`` and ``src/cd_read_link.s``; no claim is
made about those files here. The handoff/entry state at IPLJMP (MPRs, stack,
registers) is UNKNOWN commercial behavior and is not asserted.

Fit: this file adds zero ROM bytes (tracked tree untouched; proven by
``git status`` showing only this untracked file plus the green
``test_dev_capacity_floor`` $E800 gate).
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOADER = ROOT / "tests" / "integration" / "ipl_loader_rom.s"

# ``$1000`` must not appear even as a prefix of a longer hex literal
# (``$10000``/``$010000`` LBA arithmetic in comments stays allowed).
CONTROLLER_ADDR = re.compile(r"\$1000(?![0-9A-Fa-f])")
CONTROLLER_WORDS = re.compile(
    r"(?i)\b(joypad|joystick|joy|keypressed|keyreleased|controller)\b"
)


def _code_part(line):
    """Assembly code before the ``;`` comment (ca65 has no other comment form)."""
    return line.split(";")[0]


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
        # The ``$1000`` token appears nowhere in the file -- not in code and
        # not even in comments (a commented address is one paste away from
        # a RUN-wait). Longer LBA literals such as ``$010000`` are unaffected
        # by the lookahead guard.
        text = LOADER.read_text(encoding="utf-8")
        hits = [(i + 1, line) for i, line in enumerate(text.splitlines())
                if CONTROLLER_ADDR.search(line)]
        self.assertEqual(hits, [],
                         f"controller port $1000 referenced: {hits!r}")

    def test_no_controller_symbols_in_code(self):
        text = LOADER.read_text(encoding="utf-8")
        hits = [(i + 1, line.strip()) for i, line in enumerate(text.splitlines())
                if CONTROLLER_WORDS.search(_code_part(line))]
        self.assertEqual(hits, [],
                         f"controller symbols in loader code: {hits!r}")


if __name__ == "__main__":
    unittest.main()
