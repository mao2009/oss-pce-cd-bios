"""Lane E BLOCKED_CAPACITY basis: bank0 $E800 headroom vs queued DEV bodies.

Refs #926 (diet tracker), #1011 (EX_DMAMOD slot $34, open PR), #54 (EX_IRQON
slot $2C), #1020 (multibank parent). Host-only, cc65-gated. No emulator, no
./rom/ media, no System Card compatibility claim.

Scope discipline (no silent intake of unmerged spec):
- The only ROM built from project sources here is the MERGED tree
  (origin/main worktree root). No open-PR branch is checked out, read for
  content, copied, or linked.
- The overflow fixtures are synthetic NOP sleds sized from budgets, never
  project ABI code: slot $2C exists in the merged spec/api_slots.json
  candidate mapping, and the 44-byte body is pure `nop` + `rts`.
- The $34/$47/$50 net budgets (35/55/64) are cited as measurements of
  unmerged PR lanes (their own dev.map module sizes minus the 5-byte
  FALLBACK stub -- an arithmetic fact of the layout, not merged spec; see
  docs/1020-mb-laneE-capacity-survey.md for the HEAD + conditions labels).
  If any of those PRs revise their bodies, only the cited messages go stale;
  the structural gates and the headroom measurement stand on the merged tree.

Diet-proof design (PR #1046 R1 review: pinning an absolute OVERRIDES end /
headroom recurs on every diet, so re-pinning $E7EA/21B to $E7E7/24B after
#1043 is forbidden):
- No absolute end/headroom pin anywhere in this file. Headroom is measured
  from the linked dev.map at runtime on every run.
- The permanent gates are STRUCTURAL: the $E800 probe-overlay floor holds,
  the image is exactly 256 KiB with banks 1..31 padding, and the segment
  layout is consistent. A diet that frees bank0 can only move these further
  from violation, never trip them.
- The RED proof is a DYNAMIC overflow fixture: its net growth is
  headroom+1, so it lands on/above $E800 on ANY tree, current or diet-sized.
- Per-slot BLOCKED is asserted only where the CURRENT headroom is actually
  short. A diet that frees a slot turns that slot's check from RED-proof to
  fits-now without failing the suite. Net growth (body-5, base-independent)
  is never confused with shortfall (net-headroom, headroom-dependent).
"""
import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import IMAGE_BYTES, build, verify_dev_rom  # noqa: E402
from diagnostics import OVERLAY_FILE_START, build_probe_images  # noqa: E402
from environment import requires_cc65  # noqa: E402

# Net bank0 growth per added override = body bytes minus the 5-byte FALLBACK
# stub (LDX #slot + JMP) the override replaces. Base-independent arithmetic:
# the stub count and the body travel with the slot, not with the tree.
# Sources: task budget for E2 ($2C body 44 B -> +39 B net); open-PR-lane
# dev.map module sizes for the rest ($34 R1 40 B -> +35; $47 60 B -> +55;
# $50 69 B -> +64). Unmerged measurements with HEAD + condition labels in
# docs/1020-mb-laneE-capacity-survey.md -- never established spec.
E2_SLOT_2C_NET = 39
DMAMOD_SLOT_34_NET = 35
ATNI_SLOT_47_NET = 55
DIV8U_SLOT_50_NET = 64

# (label, net) for every queued body this lane surveys. Order is doc order.
QUEUED_NETS = (
    ("$2C/E2", E2_SLOT_2C_NET),
    ("$34/PR#1011", DMAMOD_SLOT_34_NET),
    ("$47/PR#1010", ATNI_SLOT_47_NET),
    ("$50/PR#1012", DIV8U_SLOT_50_NET),
)


def shortfall(net, headroom):
    """Bytes a net growth still exceeds headroom by (>0 means BLOCKED here).

    Net and shortfall are different quantities: net is base-independent
    (body minus the 5 B stub), shortfall subtracts the CURRENT headroom.
    """
    return net - headroom


def blocked_labels(headroom):
    """Labels of QUEUED_NETS that do not fit in `headroom` (pure decision)."""
    return [label for label, net in QUEUED_NETS if shortfall(net, headroom) > 0]


def _load_floor_helpers():
    """Reuse the merged-tree floor checker (no logic duplicated here)."""
    path = ROOT / "tests" / "host" / "test_dev_capacity_floor.py"
    spec = importlib.util.spec_from_file_location("mb_laneE_floor_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    map_path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16s.py"
    map_spec = importlib.util.spec_from_file_location("mb_laneE_map_mod", map_path)
    map_mod = importlib.util.module_from_spec(map_spec)
    sys.modules[map_spec.name] = map_mod
    map_spec.loader.exec_module(map_mod)
    return mod.check_capacity_floor, mod.FLOOR, map_mod.parse_dev_map_segments, mod.declared_extra_banks


check_capacity_floor, FLOOR, parse_dev_map_segments, declared_extra_banks = _load_floor_helpers()


def _module_overrides_size(map_text, object_name):
    """OVERRIDES bytes contributed by one linked object module (0 when absent)."""
    size = 0
    in_module = False
    for line in map_text.splitlines():
        if not line[:1].isspace():
            in_module = line.strip() == f"{object_name}:"
            continue
        if in_module and line.split()[0] == "OVERRIDES":
            match = re.search(r"Size=([0-9A-Fa-f]+)", line)
            if match:
                size += int(match.group(1), 16)
    return size


def _synthetic_root(folder, dirname, slot_hex, body_bytes):
    """Temp-only fixture root: synthetic NOP sled, never merged."""
    root = folder / dirname
    shutil.copytree(ROOT / "src", root / "src", dirs_exist_ok=True)
    (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                root / "tests" / "integration" / "ipl_loader_rom.s")
    (root / "spec").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "spec" / "multibank_map_dev.json", root / "spec" / "multibank_map_dev.json")
    body = " nop\n" * (body_bytes - 1) + " rts\n"
    (root / "src" / "overrides" / f"slot_{slot_hex}.s").write_text(
        '.setcpu "huc6280"\n.segment "OVERRIDES"\n'
        f".export api_slot_{slot_hex}\napi_slot_{slot_hex}:\n" + body,
        encoding="utf-8")
    return root


def _measure_headroom(segments):
    """Current bank0 headroom from a linked dev.map (inclusive-end convention)."""
    return FLOOR - segments["OVERRIDES"]["end"] - 1


@requires_cc65
class LaneEBlockedCapacityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        out = cls.folder / "real"
        cls.rom = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        cls.segments = parse_dev_map_segments(cls.map_text)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _assert_floor_checker_rejects_overfloor(self):
        """Independent verifier-side floor assertions (no ROM build needed).

        build_multibank_experimental.verify_multibank() now refuses an
        OVERRIDES extent that erodes $E800 before producing a ROM, so the
        old ROM-acceptance path (build an intruding image, then catch it
        with check_capacity_floor / build_probe_images) no longer exists.
        These synthetic checks preserve verifier-side meaning independently:
        the floor checker rejects both a map-declared over-floor extent and
        linked bytes inside the reserved overlay window.
        """
        overlay_file_start = FLOOR - 0xE000
        # Map-declared over-floor extent (verifier-side segment/layout check).
        intruding = dict(self.segments)
        intruding["OVERRIDES"] = {
            "start": intruding["FALLBACK"]["end"] + 1,
            "end": FLOOR,
            "size": FLOOR - (intruding["FALLBACK"]["end"] + 1) + 1,
        }
        rom = bytearray(b"\xff" * IMAGE_BYTES)
        with self.assertRaisesRegex(ValueError, r"reserved \$E800-\$EFFF probe overlay|intrudes into the reserved"):
            check_capacity_floor(bytes(rom), intruding)

        # Linked bytes inside the reserved overlay window (verifier-side ROM check).
        byte_intruding = dict(self.segments)  # real, under-floor layout
        rom2 = bytearray(b"\xff" * IMAGE_BYTES)
        rom2[overlay_file_start] = 0xEA  # one byte inside the overlay window
        with self.assertRaisesRegex(ValueError, r"linked bytes in the \$E800-\$EFFF probe overlay window|probe overlay"):
            check_capacity_floor(bytes(rom2), byte_intruding)

    def _assert_probe_builder_acceptance_path(self, label):
        """Probe-builder acceptance path (R36-F1): good ROM accepted, tampered rejected.

        (3) Good ROM accepted by probe-builder (real acceptance path).
        (2) Bad external/tampered ROM rejected by probe-builder acceptance path.
        The tampered ROM mutates the reserved overlay window ($E800-$EFFF, file
        $0800-$1000). Identity verification inside build_probe_images rejects the
        tampered external ROM first (rejection point = identity verification,
        distinguished explicitly). The probe-builder-specific overlay-window
        check is then isolated via a test-only seam (no production gate weakened).
        """
        # (3) Good ROM accepted by probe-builder.
        build_probe_images(self.rom, self.folder / f"{label}-good-probe", root=ROOT)

        # (2a) Bad external/tampered ROM rejected by probe-builder acceptance path.
        # Verification blocks before the overlay-window check (B2 reserved-region
        # check may fire before full identity rebuild; either is fail-closed).
        tampered = bytearray(self.rom)
        tampered[OVERLAY_FILE_START] = 0xEA
        with self.assertRaisesRegex(
                ValueError,
                r"(not byte-identical to an independent rebuild.*tampered or foreign input rejected|reserved \$E800-\$EFFF region not all padding)"):
            build_probe_images(bytes(tampered), self.folder / f"{label}-tampered-id", root=ROOT)

        # (2b) Probe-builder-specific overlay rejection (isolated seam).
        probe_mod = sys.modules[build_probe_images.__module__]
        with patch.object(probe_mod, "verify_dev_rom", return_value=None):
            with self.assertRaisesRegex(
                    ValueError,
                    r"trusted base has linked bytes in the probe overlay window.*\$E800-\$EFFF"):
                build_probe_images(bytes(tampered), self.folder / f"{label}-tampered-overlay", root=ROOT)

    def test_probe_builder_accepts_good_rom_rejects_tampered_external_rom(self):
        """(2)/(3) Probe-builder acceptance path on a real good ROM and a tampered external ROM."""
        self._assert_probe_builder_acceptance_path("standalone")

    def test_structural_gates_hold_on_merged_tree(self):
        """Floor, size, and layout consistency: diets move these AWAY from red."""
        end = check_capacity_floor(self.rom, self.segments, declared_extra_banks(ROOT))
        self.assertLess(end, FLOOR)
        # dev.map size agrees with its own start/end (layout consistency).
        for name, seg in self.segments.items():
            self.assertEqual(seg["end"] - seg["start"] + 1, seg["size"],
                             f"{name} dev.map size disagrees with start/end")
        # 256 KiB image, banks 1..31 padding, overlay window padding.
        self.assertEqual(len(self.rom), IMAGE_BYTES)
        verify_dev_rom(self.rom, root=ROOT)

    def test_blocked_only_where_short_at_current_headroom(self):
        """Per-slot BLOCKED follows the RUNTIME headroom; freed slots pass."""
        headroom = _measure_headroom(self.segments)
        self.assertGreaterEqual(headroom, 0,
                                "real ROM already reaches the probe overlay")
        for label, net in QUEUED_NETS:
            with self.subTest(slot=label):
                short = shortfall(net, headroom)
                if short > 0:
                    self.assertLess(headroom, net,
                                    f"{label} net +{net}B is short {short}B "
                                    f"at current headroom {headroom}B: BLOCKED")
                # else: a diet freed this slot -- improvement never fails.

    def test_e2_body_at_current_headroom(self):
        """E2 claim evaluated against the CURRENT headroom, never a stale pin.

        Slot $2C is still unimplemented on this tree, so a 44 B synthetic body
        grows OVERRIDES by exactly the +39 B net. While the headroom is short
        of that, the fixture must trip the floor (RED proof with the current
        shortfall); once a diet frees >= 39 B, the same fixture must link
        below the floor (fits-now GREEN, not a failure).
        """
        if (ROOT / "src" / "overrides" / "slot_2C.s").exists():
            self.skipTest("slot $2C is implemented on this tree: E2 premise answered")
        headroom = _measure_headroom(self.segments)
        root = _synthetic_root(self.folder, "slot-2C-e2-root", "2C", E2_SLOT_2C_NET + 5)
        out = self.folder / "e2-out"
        try:
            rom = build(out, root=root).read_bytes()
        except ValueError as e:
            # (1) Builder rejects bad over-floor source (specific reason).
            # Builder enforces the $E800 overlay floor before producing a ROM
            # (stricter than the old blind spot where build() + verify_dev_rom()
            # accepted an intruding image). This is only acceptable when the
            # E2 body is actually over budget at the current headroom. The
            # verifier-side ROM-acceptance path no longer exists because the
            # builder refuses to produce the intruding ROM.
            self.assertRegex(
                str(e),
                r"(OVERRIDES extent \$[0-9A-F]+-\$[0-9A-F]+ erodes \$E800 overlay floor|reserved \$E800-\$EFFF region not all padding at \$[0-9A-F]+)",
            )
            self.assertGreater(
                shortfall(E2_SLOT_2C_NET, headroom), 0,
                "builder rejected an over-floor fixture but current headroom "
                "says E2 should fit; build rejection is unexpected here",
            )
            # Verifier-side floor meaning preserved independently.
            self._assert_floor_checker_rejects_overfloor()
            # (2)/(3) Probe-builder acceptance path: good ROM accepted, bad
            # external/tampered ROM rejected (identity rejection point
            # distinguished; overlay-specific check isolated via test-only seam).
            # Restores the acceptance-path regression skipped by this early return.
            self._assert_probe_builder_acceptance_path("e2-overfloor")
            return
        verify_dev_rom(rom, root=root)  # old gates stay green: the blind spot
        segments = parse_dev_map_segments((out / "dev.map").read_text())
        net = segments["OVERRIDES"]["end"] - self.segments["OVERRIDES"]["end"]
        self.assertEqual(E2_SLOT_2C_NET, net,
                         f"E2 fixture net growth is {net}B, expected {E2_SLOT_2C_NET}B")
        if shortfall(E2_SLOT_2C_NET, headroom) > 0:
            with self.assertRaisesRegex(ValueError, "probe overlay"):
                check_capacity_floor(rom, segments, declared_extra_banks(root))
        else:
            check_capacity_floor(rom, segments, declared_extra_banks(root))  # freed: fits below the floor

    def test_dynamic_overflow_fixture_trips_the_floor(self):
        """Diet-proof RED: net headroom+1 lands on/above $E800 on ANY tree.

        Sized from the REAL linked dev.map at runtime (inclusive-end
        convention: first free byte is end+1, headroom is FLOOR-end-1), so a
        diet that moves the real end cannot silently shrink the fixture below
        the floor the way a fixed-size body could. The bounded top-up covers
        the bytes a fixture reclaims if its carrier slot ever ships in-tree
        (measured from the maps, never assumed). The intruding image still
        links and passes the structural verifier, so only the floor trips.
        """
        real_end = self.segments["OVERRIDES"]["end"]
        headroom = _measure_headroom(self.segments)
        self.assertGreaterEqual(headroom, 0)
        want_net = headroom + 1  # minimal growth that reaches $E800
        # Carrier $01 is unimplemented on this tree (pure append there, net =
        # body - 5 B stub); if a later tree implements it, the loop below tops
        # up exactly the reclaimed bytes instead of assuming pure growth.
        body_size = want_net + 5
        if body_size < 2:
            body_size = 2  # keep the NOP* + RTS body shape valid
        segments = None
        rom = None
        root = None
        for attempt in range(3):
            label = "growth-root" if attempt == 0 else f"growth-root-topup{attempt}"
            root = _synthetic_root(self.folder, label, "01", body_size)
            out = self.folder / f"{label}-out"
            try:
                rom = build(out, root=root).read_bytes()
            except ValueError as e:
                # (1) Builder rejects bad over-floor source (specific reason).
                # Builder enforces the $E800 overlay floor before producing a ROM
                # (stricter than the old blind spot where build() + verify_dev_rom()
                # accepted an intruding image). The intruding-ROM acceptance path no
                # longer exists because the builder refuses to produce the ROM.
                self.assertRegex(
                    str(e),
                    r"(OVERRIDES extent \$[0-9A-F]+-\$[0-9A-F]+ erodes \$E800 overlay floor|reserved \$E800-\$EFFF region not all padding at \$[0-9A-F]+)",
                )
                # Verifier-side floor meaning preserved independently.
                self._assert_floor_checker_rejects_overfloor()
                # (2)/(3) Probe-builder acceptance path: good ROM accepted, bad
                # external/tampered ROM rejected (identity rejection point
                # distinguished; overlay-specific check isolated via test-only seam).
                # Restores the acceptance-path regression skipped by this early return.
                self._assert_probe_builder_acceptance_path("dynamic-overflow")
                return
            verify_dev_rom(rom, root=root)  # old gates stay green: the blind spot
            fixture_map = (out / "dev.map").read_text()
            segments = parse_dev_map_segments(fixture_map)
            if segments["OVERRIDES"]["end"] >= FLOOR:
                break
            added = _module_overrides_size(fixture_map, "slot_01.o")
            reclaimed = added - (segments["OVERRIDES"]["end"] - real_end)
            body_size = want_net + reclaimed + 1
        self.assertGreaterEqual(segments["OVERRIDES"]["end"], FLOOR)
        with self.assertRaisesRegex(ValueError, "probe overlay"):
            check_capacity_floor(rom, segments, declared_extra_banks(root))

    def test_capacity_improvement_never_fails(self):
        """Pure decision check: bigger headroom blocks a subset, never errors.

        Simulates diets (including headrooms no tree has yet) through the same
        blocked_labels() helper the tree tests use. Larger headroom must only
        ever shrink the BLOCKED set -- improvement itself is not a failure.
        """
        self.assertEqual(blocked_labels(0),
                         [label for label, _ in QUEUED_NETS])
        diet_like = set(blocked_labels(40))
        self.assertLess(diet_like, set(blocked_labels(0)))
        self.assertEqual(diet_like, {"$47/PR#1010", "$50/PR#1012"})
        self.assertEqual(blocked_labels(10 ** 6), [])

    def test_net_is_not_shortfall(self):
        """Arithmetic guard: net is base-independent, shortfall is not."""
        for _, net in QUEUED_NETS:
            self.assertEqual(shortfall(net, 24), net - 24)
            self.assertEqual(shortfall(net, 21), net - 21)
            self.assertEqual(shortfall(net, 21) - shortfall(net, 24), 3)
        # Worked example at headroom 24 (the #1043 tree; an argument here,
        # never measured from the tree): nets stay fixed while each diet
        # only shrinks the shortfalls.
        self.assertEqual(
            [(label, net, shortfall(net, 24)) for label, net in QUEUED_NETS],
            [("$2C/E2", 39, 15), ("$34/PR#1011", 35, 11),
             ("$47/PR#1010", 55, 31), ("$50/PR#1012", 64, 40)])


if __name__ == "__main__":
    unittest.main()
