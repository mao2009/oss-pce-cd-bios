"""Issue #696 MINOR-2: pin the default 256 KiB IPL-loader image with an automated test.

docs/635-public-ipl-format.md stated the default (DEV) build was byte-identical
to the previous loader based on a ONE-TIME manual SHA-256 comparison, with no
automated test holding that property. This module rebuilds the 256 KiB default
image from a clean checkout and compares its SHA-256 against the pinned value
below, so a silent change to the default build fails closed.

Baseline provenance (how EXPECTED_DEFAULT_SHA256 was obtained):
- origin commit: 0f7a3257c4ee20c67400cc287438d225248d19e1 (origin/main, 2026-11-18)
  for the original pin b70aa19e9...; re-based per diet generation below.
- diet generation C (origin/main 4196fca6): MA_DIV16S/MA_DIV16U P-assembly/
  epilogue tail share (OVERRIDES -39B). Diet generation D
  (agent/w12-d-api-shrink): slot_44 trial-select fold (DEV ROM -4B).
  Diet generation G-sin (agent/w13-g-arith-diet): slot_45 MA_SIN
  arith diet (DEV ROM -8B: quadrant bit/bvc -2B, 1s-complement+1 negate -6B).
  Diet generation H (origin/main 61e6c50 via agent/w13-h-nonarith-diet):
  slot_3C/3D entry fall-through (-6B) + slot_3F dead-A single-RMW rewrites
  (-12B), DEV ROM OVERRIDES -18B.
  Diet generation G-extra (origin/main 51cd80a2 via agent/w14-g-cd-scsi
  #936): slot_41 shared-tail JMP to mul16s_epilogue in slot_4F (-2B) +
  slot_3E INC $2500 (-2B), DEV ROM -4B.
- combined pin (this merge of agent/w13-g-arith-diet 9816516c +
  origin/main 51cd80a2): all five diets present in the merged tree
  (C -39B + D -4B + H -18B + G-sin -8B + G-extra -4B = -73B).
  Merged-tree module evidence (dev.map Modules list, pinned cc65 71746c8):
  slot_42.o 0x122 / slot_43.o 0xB8 (C) + slot_44.o 0x80 (D) +
  slot_3C.o 0x20 / slot_3D.o 0x25 / slot_3F.o 0x2A (H) +
  slot_45.o 0xB5 (G-sin) + slot_41.o 0x4D / slot_3E.o 0x32 /
  slot_4F.o 0x8A (G-extra); OVERRIDES start $E23D end $E7B4 size 0x578
  (1400B = base 0x5C1 - 73), $E800 floor intact (headroom 0x4B);
  MA_COS (slot $46) still a 9-byte CLC/ADC/JMP tail-call into
  api_slot_45 (operand-only move).
- procedure: `make setup`, then `python3 tools/build_rom.py --mode debug`,
  then `build_ipl_loader_bios(original, out, sel=0x0109, mode="debug",
  variant="main", defines=())` with no extra defines (the default DEV build).
- SEL 0x0109 is the synthetic INDEX 01 LBA shared with
  tests/integration/geargrafx_ipl_loader.py (no commercial media, no BIOS bytes).
- pinned cc65 revision 71746c829e77f74c2b601a7d16821170c2610df3
  (tools/dependencies.json); the builder refuses any other toolchain.
- byte-diff evidence (DEV ROM, pinned toolchain, file offsets, ref builds
  from `git archive` of both parents in /tmp): merged vs HEAD 9816516c
  1112 diff bytes in file 0xBE-0x7B8 = the G-extra diet only (APITABLE
  lo-operand fixups on the -2/-4 staircase, slot_3E INC rewrite, slot_41
  shared tail, -4 link-shifted tail; tail run 0x73B-0x7B8 is a pure -4
  shift). Merged vs MAIN 51cd80a2 328 diff bytes in file 0xD3-0x7BC =
  the G-sin diet only (3 -8 fixups: APITABLE 0xD3 slot $46 + 0xEE slot
  $4F + slot_41 JMP operand 0x411 tracking the -8-shifted epilogue,
  BIT/BVC opcode site 0x676, diet rewrite, -8 link-shifted tail
  0x678-0x7BC; tail run 0x73B-0x7BC is a pure -8 shift). Zero diff
  bytes at/above file 0x800 in both comparisons (FALLBACK/BOOT/VECTORS
  and banks 1-31 bitwise identical). No unexplained delta (STOP rule
  satisfied).
- observed value (merged tree): 0e4c63c1bf03bc3599420782659ad79c04f96882bc287403a90ddf934eda811f
  (rebuilt in the merged worktree with the pinned cc65 71746c8 toolchain,
  including fresh temporary directories; DEV ROM deterministic across
  three independent rebuilds, SHA 08652c9b...; independent rebuild
  cross-checked against test-reported actuals).
- Issue #81 branch (agent/81-matni-dev, MA_ATNI slot $47 LIMITED override):
  slot_47.o 0x3C (60B: 43B code + 17B minimax table) at cpu $E726-$E761;
  OVERRIDES start $E238 end $E7EB size 0x5B4 (1460B = base 0x578 + 0x3C
  body - 0x5 FALLBACK stub removal), $E800 floor intact (headroom 0x15).
  Removal of the old 5-byte $47 FALLBACK stub shifts FALLBACK/OVERRIDES
  -5, so absolute-operand fixups ripple through APITABLE/FALLBACK/
  OVERRIDES; slot $4F shifts +0x37 ($E72B->$E762).
- byte-diff evidence (256 KiB image, pinned toolchain, base origin/main
  00b497db image 0e4c63c1... vs branch image): 1496 diff bytes in
  149 ranges, ALL within file 0x0000-0x07EB (DEV ROM bank0 window:
  $47 table-entry retarget at file 0xD5-0xD7, -5 operand fixups,
  60 new override bytes at file 0x726-0x761). Zero diff bytes at/above
  file 0x0800 (remaining banks, loader and synthetic media bitwise
  identical). No unexplained delta (STOP rule satisfied).
- observed value (Issue #81 branch):
  05a18579a0aed9e68c34c11bb451b2d150abd435216bd3ccea8d681db9114d1f
  (rebuilt in the branch worktree with the pinned cc65 71746c8 toolchain
  in two independent temporary directories; both builds byte-identical;
  base image rebuilt from origin/main 00b497db reproduces 0e4c63c1...).

Scope notes:
- The pinned value covers the full 256 KiB image, i.e. the DEV API table plus
  the loader. An unrelated API-slot change therefore also moves this hash; that
  is intentional fail-closed behaviour, not a false alarm. Re-baseline only by
  rebuilding at a clean HEAD and recording the new commit plus procedure here;
  never edit the constant to match an unexplained build.
- NOT a compatibility claim: synthetic media only, NOT a System Card BIOS, NOT
  a BIOS ABI, release_eligible=false. API VERIFIED states are untouched.

Reference: pre-split base c41137e7 (main before PR #691) builds a different
full-image hash because the DEV API table and the loader both evolved since
(e.g. Issue #744); only the format-split commit itself kept the default build
byte-identical, as recorded in the PR. This test pins the current baseline and
guards all future default builds.
"""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_dev_ipl_loader_bios import build_ipl_loader_bios  # noqa: E402
from build_rom import build as build_dev_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

SEL = 0x0109
MODE = "debug"
VARIANT = "main"

EXPECTED_DEFAULT_SHA256 = (
    "05a18579a0aed9e68c34c11bb451b2d150abd435216bd3ccea8d681db9114d1f"
)

REBASELINE_HINT = (
    "default 256 KiB image hash moved; refusing to pass silently (Issue #696). "
    "If the change is intended, rebuild at a clean HEAD with "
    "`python3 tools/build_rom.py --mode debug` plus build_ipl_loader_bios("
    "original, out, sel=0x0109, mode='debug', variant='main'), record the new "
    "origin commit and procedure in this module, and update EXPECTED_DEFAULT_SHA256."
)


def _build_default_image(directory: Path, sel: int = SEL, defines=()):
    """Build the original DEV ROM and the loader image inside `directory`."""
    original = build_dev_rom(directory / "bios-dev", MODE)
    out = directory / "loader"
    rom, _symbols = build_ipl_loader_bios(original, out, sel, MODE, VARIANT, defines)
    data = rom.read_bytes()
    if len(data) != 262144:
        raise ValueError(f"loader image must be exactly 262,144 bytes, got {len(data)}")
    return data


@requires_cc65
class DefaultImageHashTest(unittest.TestCase):
    def test_default_image_matches_pinned_sha256(self):
        with tempfile.TemporaryDirectory(prefix="pce-696-default-hash-") as directory:
            data = _build_default_image(Path(directory))
            digest = hashlib.sha256(data).hexdigest()
            self.assertEqual(digest, EXPECTED_DEFAULT_SHA256, REBASELINE_HINT)

    def test_default_build_is_deterministic(self):
        with tempfile.TemporaryDirectory(prefix="pce-696-repro-a-") as first, \
                tempfile.TemporaryDirectory(prefix="pce-696-repro-b-") as second:
            digest_a = hashlib.sha256(_build_default_image(Path(first))).hexdigest()
            digest_b = hashlib.sha256(_build_default_image(Path(second))).hexdigest()
            self.assertEqual(digest_a, digest_b,
                             "same-source rebuilds must be byte-identical; "
                             "a flaky hash cannot guard the default build")
            self.assertEqual(digest_a, EXPECTED_DEFAULT_SHA256, REBASELINE_HINT)

    def test_public_build_differs_from_default_pin(self):
        # The golden must be configuration-specific: the PUBLIC format build
        # (IPL_PUBLIC) must NOT match the default pin. If this ever passes with
        # equality, the pin no longer distinguishes the default build.
        with tempfile.TemporaryDirectory(prefix="pce-696-public-") as directory:
            data = _build_default_image(Path(directory), defines=("-D", "IPL_PUBLIC"))
            self.assertEqual(len(data), 262144)
            self.assertNotEqual(hashlib.sha256(data).hexdigest(), EXPECTED_DEFAULT_SHA256,
                                "PUBLIC build must differ from the default pin")

    def test_different_sel_differs_from_default_pin(self):
        # The embedded synthetic INDEX 01 LBA is part of the image; a different
        # SEL must move the hash, proving the pin covers the embedded value.
        with tempfile.TemporaryDirectory(prefix="pce-696-sel-") as directory:
            data = _build_default_image(Path(directory), sel=0x010A)
            self.assertNotEqual(hashlib.sha256(data).hexdigest(), EXPECTED_DEFAULT_SHA256,
                                "SEL 0x010A image must differ from the SEL 0x0109 pin")


if __name__ == "__main__":
    unittest.main()
