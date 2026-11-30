"""Issue #696 MINOR-2: pin the default 256 KiB IPL-loader image with an automated test.

docs/635-public-ipl-format.md stated the default (DEV) build was byte-identical
to the previous loader based on a ONE-TIME manual SHA-256 comparison, with no
automated test holding that property. This module rebuilds the 256 KiB default
image from a clean checkout and compares its SHA-256 against the pinned value
below, so a silent change to the default build fails closed.

Baseline provenance (how EXPECTED_DEFAULT_SHA256 was obtained):
- origin commit: 0f7a3257c4ee20c67400cc287438d225248d19e1 (origin/main, 2026-11-18)
  for the original pin b70aa19e9...; re-based for each diet generation below.
- diet generation H (agent/w13-h-nonarith-diet): slot_3C/3D entry
  fall-through (-6B) + slot_3F dead-A single-RMW rewrites (-12B), DEV ROM
  OVERRIDES -18B -> 79c3a33c9b1ec188348717764fb25ccbd43b6246b73ff1e4bd59484897345e72
  (byte-diff vs base: 1216 bytes, all in embedded bank0 file range
  0xB8-0x7FD: 11 APITABLE lo-operand fixups + diet-site rewrites +
  cumulative link shift; FALLBACK/BOOT/VECTORS and banks 1-31 identical).
- diet generation C+D (origin/main #931): slot_42/43 tail-share -39B +
  slot_44 trial-select fold -4B -> 6dd24d1097e42c3005ca759555a2f05101ebd92add1062a79d2b447c4caaca2c
  (byte-diff vs base: 681 bytes, diet region + link-shift fixups only).
- combined pin (this merge of origin/main + agent/w13-h-nonarith-diet):
  all three diets are present in the merged tree, so the pin below matches
  neither parent (H-tip 79c3a3... covers only the H diet; main 6dd24d...
  covers only C+D). Merged-tree module evidence (dev.map Modules list):
  slot_42.o 0x122 (290B) == main (-39B tail diet), slot_44.o 0x80 (128B)
  == main (-4B fold), slot_3C.o 0x20 / slot_3D.o 0x25 / slot_3F.o 0x2A ==
  H tip (-3/-3/-12B), all other modules byte-identical across merged tree
  and both parents. OVERRIDES start $E23D, end $E7C0, size 0x584 (1412,
  measured: base 0x5C1 - 61). Byte-diff merged-vs-base: 1248 bytes, all
  in embedded bank0 file range 0xB8-0x7FD (max 0x7FD; FALLBACK/BOOT/
  VECTORS and banks 1-31 bitwise identical); merged-vs-main isolates the
  H sites (same run starts as H-tip-vs-base), merged-vs-HEAD isolates the
  C+D sites (same runs as main-vs-base, shifted -18 downstream).
- procedure: `make setup`, then `python3 tools/build_rom.py --mode debug`,
  then `build_ipl_loader_bios(original, out, sel=0x0109, mode="debug",
  variant="main", defines=())` with no extra defines (the default DEV build).
- SEL 0x0109 is the synthetic INDEX 01 LBA shared with
  tests/integration/geargrafx_ipl_loader.py (no commercial media, no BIOS bytes).
- pinned cc65 revision 71746c829e77f74c2b601a7d16821170c2610df3
  (tools/dependencies.json); the builder refuses any other toolchain.
- observed value (combined diets H+C+D, merged tree):
  a67deebe13b0da48aa4dfb9605c5ec23b5bed28a7147c11de0641760b7967e8f
  (rebuilt in the merged worktree with the pinned cc65 71746c8 toolchain,
  including fresh temporary directories; deterministic, independent rebuild
  cross-checked. Base/HEAD/main-tree rebuilds reproduce b70aa19e9... /
  79c3a33c... / 6dd24d10... respectively; see byte-diff map above).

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
    "a67deebe13b0da48aa4dfb9605c5ec23b5bed28a7147c11de0641760b7967e8f"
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
