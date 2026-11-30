"""Issue #696 MINOR-2: pin the default 256 KiB IPL-loader image with an automated test.

docs/635-public-ipl-format.md stated the default (DEV) build was byte-identical
to the previous loader based on a ONE-TIME manual SHA-256 comparison, with no
automated test holding that property. This module rebuilds the 256 KiB default
image from a clean checkout and compares its SHA-256 against the pinned value
below, so a silent change to the default build fails closed.

Baseline provenance (how EXPECTED_DEFAULT_SHA256 was obtained):
- origin commit: 0f7a3257c4ee20c67400cc287438d225248d19e1 (origin/main, 2026-11-18)
  for the original pin b70aa19e9...; re-based for each diet generation below.
- diet generation 1 (origin/main): diet commit 4196fca6 (share the
  MA_DIV16S/MA_DIV16U P-assembly/epilogue tail, OVERRIDES -39 bytes)
  -> 294e2fdc6a6dbcb3f3ca3e8fd858ed195e6f5d5ec389bde26cef1f98e64732cc
  (byte-diff vs the pre-diet image: 652 differing bytes confined to the diet
  region plus 8 assembler link-shift fixups; no unexplained delta).
- diet generation 2 (agent/w12-d-api-shrink): slot_44 trial-select fold
  (DEV ROM -4B; APITABLE entries for slots $45/$46/$4F, the 12B->8B trial
  site, and 4 link-shift fixups only) -> f0ba7648e60b92542a1ef4e18f12...
- triple-diet pin (this merge of origin/main 8d57f95 + agent/w14-g-cd-scsi 43b731f):
  both parents already share the w12-c diet (-39B slot_42/43 tail share);
  origin/main adds the slot_44 trial-select fold (-4B, slot_44.o 0x80) while
  this branch adds the w14-g diet (-4B: slot_41.o 0x4D shared-tail JMP to
  mul16s_epilogue in slot_4F + slot_3E.o 0x32 INC $2500, slot_4F.o 0x8A
  unchanged). The pin below matches neither parent. Merged-tree module
  evidence (dev.map Segment/Modules lists, pinned cc65 71746c8): OVERRIDES
  $E23D-$E7CE (0x592 = either parent's 0x596 minus the other parent's -4B),
  slot_41.o 0x4D / slot_3E.o 0x32 / slot_4F.o 0x8A (w14-g) + slot_42.o 0x122 /
  slot_43.o 0xB8 (w12-c) + slot_44.o 0x80 (slot_44 diet); APITABLE diffs are
  JMP-operand bytes only (opcodes stable); BOOT/VECTORS/padding identical.
  DEV-ROM byte-diff (merged tree vs each parent, pinned toolchain, debug):
  vs origin/main 1131 differing bytes confined to file 0xBE-0x7D2
  (CPU $E0BE-$E7D2: 10 API-table JMP operands + the w14-g diet sites and
  their -4 link-shifted region); vs branch tip 390 differing bytes confined
  to CPU $E0D0-$E7D2 (slot_44 trial-fold site + its -4 link shift); zero
  bytes differ at/above $E800 or outside bank0 in either comparison.
  No unexplained delta.
- procedure: `make setup`, then `python3 tools/build_rom.py --mode debug`,
  then `build_ipl_loader_bios(original, out, sel=0x0109, mode="debug",
  variant="main", defines=())` with no extra defines (the default DEV build).
- SEL 0x0109 is the synthetic INDEX 01 LBA shared with
  tests/integration/geargrafx_ipl_loader.py (no commercial media, no BIOS bytes).
- pinned cc65 revision 71746c829e77f74c2b601a7d16821170c2610df3
  (tools/dependencies.json); the builder refuses any other toolchain.
- observed value (triple diets, merged tree):
  6fc2f4528a4fd80e4496c55e3f97da25f951c9919624b71bd01fdc71ea29c5b3
  (rebuilt in the merged worktree with the pinned cc65 71746c8 toolchain,
  including fresh temporary directories; rebuilt twice byte-identical.
  Byte-diff vs each parent isolates exactly the other parent's diet delta
  (diet region + link-shift fixups only, ranges above); see merge commit.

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
    "6fc2f4528a4fd80e4496c55e3f97da25f951c9919624b71bd01fdc71ea29c5b3"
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
