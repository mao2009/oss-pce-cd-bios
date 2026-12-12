"""DEV ROM capacity floor: bank0 budget, fixed areas, and the $E800 probe-overlay floor.

Host-only, cc65-gated (it links the real DEV ROM). No emulator, no ./rom media,
no System Card compatibility claim. This is a diagnostic-layout budget check only:
the 8 KiB bank0 window ($E000-$FFFF) hosts the API table, fallback stubs, linked
overrides, BOOT and VECTORS, while file $0800-$1000 (CPU $E800-$EFFF) is reserved
for the diagnostic probe overlay (tools/diagnostics.py). Anything linked at or
above $E800 would be silently discarded by the overlay copy, and any growth that
reaches the fixed BOOT/VECTORS areas collides at link time. The optional
OVERRIDES_HI segment sits after BOOT (above the overlay; $F005-$FFF5 in the normal
DEV image) for NEW API bodies only, so existing API bodies and their caller stack
bounds never move.

What this pins (all from the linked dev.map Segment list, parsed with the
existing tools/integration map machinery, cross-checked against ROM bytes):
  fixed starts  APITABLE $E000, FALLBACK $E100, BOOT $F000, VECTORS $FFF6
                (src/bank0.cfg; a moved fixed area must update this test);
  dynamic rule  OVERRIDES starts immediately after FALLBACK (no hidden
                alignment gap) and ends strictly below $E800; optional
                OVERRIDES_HI starts after BOOT and ends below VECTORS $FFF6;
  total size    image is exactly 256 KiB; banks not declared by the active
                normal-dev multibank map are padding (declared extra banks may
                contain mapped slot bodies);
  consumer      the probe builder accepts the real ROM and refuses intruders.

Blind spot this closes: build() + verify_dev_rom() accept an $E800-intruding
image (ld65 places free-range OVERRIDES bytes into the overlay gap without an
error, and the structural verifier allows code anywhere below $FFF6). The two
synthetic fixtures below prove the floor trips on growth the old gates accept;
they are generated in a temporary directory and never merged as production code.
"""
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import BANK_BYTES, IMAGE_BYTES, build, override_code, verify_dev_rom  # noqa: E402
from diagnostics import OVERLAY_FILE_START, OVERLAY_START, build_probe_images  # noqa: E402
from environment import requires_cc65  # noqa: E402

APITABLE_START = 0xE000  # src/bank0.cfg: fixed table window
FALLBACK_START = 0xE100  # src/bank0.cfg: fixed stub window
BOOT_START = 0xF000  # src/bank0.cfg: fixed reset-code window
VECTORS_START = 0xFFF6  # src/bank0.cfg: fixed vector window
FLOOR = OVERLAY_START  # first reserved probe-overlay address ($E800)
TAIL_START = BOOT_START + 5  # src/bank0.cfg: minimum BOOT is the 5-byte reset marker
NOMINAL_TAIL = VECTORS_START - TAIL_START  # 4081 B, geometric only


def _load_map_parser():
    """Reuse the existing ld65 Segment-list parser (do not reinvent it)."""
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16s.py"
    spec = importlib.util.spec_from_file_location("dev_capacity_floor_map_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod.parse_dev_map_segments


parse_dev_map_segments = _load_map_parser()


def _module_overrides_size(map_text, object_name):
    """OVERRIDES bytes contributed by one linked object module (0 when absent).

    Lets a fixture that overwrites src/overrides/<stem>.s account for the bytes
    it replaces (the new <stem>.o module size) instead of assuming pure append
    growth. Parses the ld65 Modules list, not the Segment list.
    """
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


def declared_extra_banks(root=ROOT):
    """Extra banks declared by the active normal-dev multibank map (may be non-padding)."""
    map_path = root / "spec" / "multibank_map_dev.json"
    if not map_path.exists():
        return frozenset()
    data = json.loads(map_path.read_text())
    banks = set()
    for spec in (data.get("slots") or {}).values():
        bank = spec.get("bank")
        if isinstance(bank, int) and bank != 0:
            banks.add(bank)
    return frozenset(banks)


def check_capacity_floor(rom, segments, populated_extra_banks=()):
    """Raise ValueError when the linked bank0 layout violates the capacity floor."""
    for name in ("APITABLE", "FALLBACK", "OVERRIDES", "BOOT", "VECTORS"):
        if name not in segments:
            raise ValueError(f"dev.map Segment list is missing {name}")
    starts = {name: segments[name]["start"] for name in segments}
    ends = {name: segments[name]["end"] for name in segments}
    if starts["APITABLE"] != APITABLE_START:
        raise ValueError(f'APITABLE moved to ${starts["APITABLE"]:04X}: fixed area must stay at $E000')
    if starts["FALLBACK"] != FALLBACK_START:
        raise ValueError(f'FALLBACK moved to ${starts["FALLBACK"]:04X}: fixed area must stay at $E100')
    if starts["BOOT"] != BOOT_START:
        raise ValueError(f'BOOT moved to ${starts["BOOT"]:04X}: fixed area must stay at $F000')
    if starts["VECTORS"] != VECTORS_START:
        raise ValueError(f'VECTORS moved to ${starts["VECTORS"]:04X}: fixed area must stay at $FFF6')
    if starts["OVERRIDES"] != ends["FALLBACK"] + 1:
        raise ValueError(f'OVERRIDES starts at ${starts["OVERRIDES"]:04X}, not immediately after '
                         f'FALLBACK end ${ends["FALLBACK"]:04X}: hidden alignment/padding gap')
    if ends["OVERRIDES"] >= FLOOR:
        raise ValueError(f'OVERRIDES ends at ${ends["OVERRIDES"]:04X}: '
                         f'intrudes into the reserved ${FLOOR:04X}-$EFFF probe overlay')
    ordered = ["APITABLE", "FALLBACK", "OVERRIDES", "BOOT"]
    if "OVERRIDES_HI" in segments:
        if starts["OVERRIDES_HI"] <= FLOOR:
            raise ValueError(f'OVERRIDES_HI starts at ${starts["OVERRIDES_HI"]:04X}: '
                             f'must stay above the reserved ${FLOOR:04X}-$EFFF probe overlay')
        ordered.append("OVERRIDES_HI")
    ordered.append("VECTORS")
    for first, second in zip(ordered, ordered[1:]):
        if not ends[first] < starts[second]:
            raise ValueError(f"{first} ${ends[first]:04X} overlaps {second} ${starts[second]:04X}")
    if len(rom) != IMAGE_BYTES:
        raise ValueError(f"DEV ROM must contain exactly 32 8 KiB banks, got {len(rom)} bytes")
    populated = {int(bank) for bank in populated_extra_banks}
    for bank in range(1, IMAGE_BYTES // BANK_BYTES):
        if bank in populated:
            continue
        start = bank * BANK_BYTES
        bank_end = start + BANK_BYTES
        if rom[start:bank_end] != b"\xff" * BANK_BYTES:
            raise ValueError(f"DEV ROM bank {bank} must be padding")
    if rom[OVERLAY_FILE_START:0x1000] != b"\xff" * (0x1000 - OVERLAY_FILE_START):
        raise ValueError(f"linked bytes in the ${FLOOR:04X}-$EFFF probe overlay window")
    return ends["OVERRIDES"]


@requires_cc65
class DevCapacityFloorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        out = cls.folder / "real"
        cls.rom = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        cls.segments = parse_dev_map_segments(cls.map_text)
        cls.populated_extra_banks = declared_extra_banks(ROOT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_total_rom_size_and_padding(self):
        self.assertEqual(len(self.rom), IMAGE_BYTES)
        for bank in range(1, IMAGE_BYTES // BANK_BYTES):
            start = bank * BANK_BYTES
            bank_end = start + BANK_BYTES
            if bank in self.populated_extra_banks:
                continue
            self.assertEqual(self.rom[start:bank_end], b"\xff" * BANK_BYTES,
                             f"undeclared bank {bank} must be padding")

    def test_fixed_areas_and_overrides_floor_from_dev_map(self):
        end = check_capacity_floor(self.rom, self.segments, self.populated_extra_banks)
        self.assertLess(end, FLOOR)
        verify_dev_rom(self.rom, root=ROOT)

    def test_probe_overlay_window_stays_padding_and_consumable(self):
        self.assertEqual(self.rom[OVERLAY_FILE_START:0x1000], b"\xff" * 0x800)
        build_probe_images(self.rom, self.folder / "real-probe", root=ROOT)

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
        rom2[OVERLAY_FILE_START] = 0xEA  # one byte inside the overlay window
        with self.assertRaisesRegex(ValueError, r"linked bytes in the \$E800-\$EFFF probe overlay window|probe overlay"):
            check_capacity_floor(bytes(rom2), byte_intruding)

    def _synthetic_root(self, name, body=None, align=None, segment="OVERRIDES", slot=0x03):
        """Temp-only fixture root: never merged as production code."""
        root = self.folder / name
        shutil.copytree(ROOT / "src", root / "src", dirs_exist_ok=True)
        (root / "spec").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "spec" / "multibank_map_dev.json", root / "spec" / "multibank_map_dev.json")
        if align:
            cfg = root / "src" / "bank0.cfg"
            text = cfg.read_text(encoding="utf-8")
            marker = 'OVERRIDES: load = ROM0, type = ro, optional = yes;'
            self.assertIn(marker, text)
            cfg.write_text(text.replace(
                marker,
                f'OVERRIDES: load = ROM0, type = ro, optional = yes, align = ${align:X};'),
                encoding="utf-8")
        if body is not None:
            (root / "src" / "overrides" / f"slot_{slot:02X}.s").write_text(
                f'.setcpu "huc6280"\n.segment "{segment}"\n.export api_slot_{slot:02X}\napi_slot_{slot:02X}:\n' + body,
                encoding="utf-8")
        return root

    def test_new_override_can_live_in_overrides_hi(self):
        """A NEW body in OVERRIDES_HI grows the tail, never the $E800-bounded OVERRIDES area."""
        root = self._synthetic_root("hi-root", body=" nop\n" * 15 + " rts\n", segment="OVERRIDES_HI")
        out = self.folder / "hi-out"
        rom = build(out, root=root).read_bytes()
        segments = parse_dev_map_segments((out / "dev.map").read_text())
        self.assertIn("OVERRIDES_HI", segments)
        self.assertGreater(segments["OVERRIDES_HI"]["start"], segments["BOOT"]["end"])
        self.assertLess(segments["OVERRIDES_HI"]["end"], VECTORS_START)
        self.assertLess(segments["OVERRIDES"]["end"], FLOOR)
        check_capacity_floor(rom, segments, declared_extra_banks(root))
        verify_dev_rom(rom, root=root)
        self.assertEqual(rom[OVERLAY_FILE_START:0x1000], b"\xff" * 0x800)
        entry = int.from_bytes(rom[3 * 3 + 1:3 * 3 + 3], "little")
        self.assertGreaterEqual(entry, BOOT_START)

    def test_existing_override_cannot_move_to_overrides_hi(self):
        """A pre-existing API body may not be relocated into the tail.

        RED before the placement contract existed: $1E linked in OVERRIDES_HI and
        the build accepted it. GREEN now: spec/bank0_api_placement.json pins the
        approved segment and the build refuses the relocation.
        """
        root = self._synthetic_root("hi-existing-root", body=" nop\n nop\n rts\n",
                                    segment="OVERRIDES_HI", slot=0x1E)
        with self.assertRaisesRegex(ValueError, r"Existing API \$1E relocated to OVERRIDES_HI"):
            build(self.folder / "hi-existing-out", root=root)

    def test_existing_override_keeps_its_approved_segment(self):
        """The same existing body in its approved OVERRIDES segment still builds."""
        root = self._synthetic_root("hi-existing-ok-root", body=" nop\n nop\n rts\n",
                                    segment="OVERRIDES", slot=0x1E)
        rom = build(self.folder / "hi-existing-ok-out", root=root).read_bytes()
        verify_dev_rom(rom, root=root)

    def test_tail_capacity_is_measured_per_profile(self):
        """Nominal 4081 B is geometric; usable tail is BOOT-relative in each profile.

        Measured at this HEAD: normal DEV $4081 B and multibank-experimental
        $4081 B, both with the 5-byte reset marker as BOOT. The figure is not a
        guarantee: it shrinks by every BOOT growth (see the BOOT-heavy overflow
        regression) and never includes VECTORS or the $E800-$EFFF overlay.
        """
        def usable(segments):
            return VECTORS_START - (segments["BOOT"]["end"] + 1)
        self.assertEqual(NOMINAL_TAIL, 0xFF1)
        normal = usable(self.segments)
        from build_multibank_experimental import run_profile  # noqa: E402
        out = self.folder / "experimental"
        run_profile(out, "debug", root=ROOT)
        experimental = usable(parse_dev_map_segments((out / "dev.map").read_text()))
        for label, value in (("normal DEV", normal), ("multibank-experimental", experimental)):
            with self.subTest(profile=label):
                self.assertGreater(value, 0)
                self.assertLessEqual(value, NOMINAL_TAIL)

    def test_overrides_hi_in_probe_overlay_is_refused(self):
        """OVERRIDES_HI is above the overlay by contract; a span inside it is rejected."""
        def dbg_for(address, size=3):
            return {"mod": [{"id": "1", "name": "slot_03.o"}],
                    "file": [{"id": "2", "mod": "1"}],
                    "seg": [{"id": "3", "name": "OVERRIDES_HI", "start": f"0x{address:04X}"},
                            {"id": "5", "name": "BOOT", "start": "0xF000", "size": "5"}],
                    "span": [{"id": "4", "seg": "3", "start": "0", "size": str(size)}],
                    "line": [{"file": "2", "span": "4"}]}
        self.assertEqual(override_code(dbg_for(0xF005), 3), [(0xF005, 3)])
        with self.assertRaisesRegex(ValueError, r"OVERRIDES_HI.*outside the bank0 tail"):
            override_code(dbg_for(0xE900), 3)

    def test_overrides_hi_cannot_overlap_boot_or_vectors(self):
        """The tail excludes BOOT below and VECTORS above; both boundaries are checked."""
        def dbg_for(address, size):
            return {"mod": [{"id": "1", "name": "slot_03.o"}],
                    "file": [{"id": "2", "mod": "1"}],
                    "seg": [{"id": "3", "name": "OVERRIDES_HI", "start": f"0x{address:04X}"},
                            {"id": "5", "name": "BOOT", "start": "0xF000", "size": "5"}],
                    "span": [{"id": "4", "seg": "3", "start": "0", "size": str(size)}],
                    "line": [{"file": "2", "span": "4"}]}
        for address, size in ((0xF000, 1), (0xF004, 1), (0xFFF5, 2), (0xFFF6, 1)):
            with self.subTest(address=address, size=size):
                with self.assertRaisesRegex(ValueError, r"OVERRIDES_HI.*outside the bank0 tail"):
                    override_code(dbg_for(address, size), 3)
        self.assertEqual(override_code(dbg_for(0xFFF5, 1), 3), [(0xFFF5, 1)])

    def test_overrides_hi_cannot_collide_with_a_large_boot_region(self):
        """A BOOT-heavy (experimental-style) bank0 cannot silently overlap OVERRIDES_HI."""
        root = self._synthetic_root("hi-boot-root", body=" nop\n" * 0x101 + " rts\n",
                                    segment="OVERRIDES_HI")
        boot = root / "src" / "boot.s"
        text = boot.read_text(encoding="utf-8")
        self.assertIn("@loop:\n    bra @loop", text)
        boot.write_text(text.replace("@loop:\n    bra @loop", "@loop:\n    bra @loop\n    .res $0F00"),
                        encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"overflow|does not fit"):
            build(self.folder / "hi-boot-out", root=root)

    def test_overfloor_growth_fixture_trips_the_floor(self):
        """RED proof: dynamically sized growth crosses the $E800 floor.

        Sized from the REAL linked dev.map at runtime (inclusive-end convention:
        the last used OVERRIDES byte is segments["OVERRIDES"]["end"], so the
        first free byte is end + 1 and headroom is FLOOR - end - 1). The fixed
        33-byte (32 NOP + RTS) fixture this replaces crossed only while
        headroom was 2 bytes; on diet-sized maps it lands back below $E800
        while build() + verify_dev_rom() stay green, so the floor silently
        stops tripping. The dynamic body instead lands at $E801 on every tree:
        the initial estimate covers the pure-growth shortfall, then one bounded
        top-up accounts for the bytes the fixture reclaims by converting slot
        $03's FALLBACK stub into an override (5 bytes on the current map, read
        from the maps rather than assumed).

        The intruding image still links and passes the structural verifier, so
        only this floor (map end + overlay bytes + probe refusal) goes red.
        """
        real_end = self.segments["OVERRIDES"]["end"]
        shortfall = FLOOR - real_end  # pure-growth bytes that reach $E800
        self.assertGreater(shortfall, 0)  # the real ROM itself stays below the floor
        body_size = shortfall + 1  # +1 margin: land strictly past $E800
        if body_size < 2:
            body_size = 2  # keep the NOP* + RTS body shape valid
        segments = None
        rom = None
        root = None
        for attempt in range(3):
            label = "growth-root" if attempt == 0 else f"growth-root-topup{attempt}"
            # slot_03.s is new on the current tree (pure append there); when a
            # tree already ships it, overwriting reclaims its old module bytes
            # and the top-up below covers exactly that (measured, not assumed).
            root = self._synthetic_root(label, body=" nop\n" * (body_size - 1) + " rts\n")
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
                self._assert_probe_builder_acceptance_path("growth")
                return
            verify_dev_rom(rom, root=root)  # old gates stay green: the documented blind spot
            fixture_map = (out / "dev.map").read_text()
            segments = parse_dev_map_segments(fixture_map)
            if segments["OVERRIDES"]["end"] >= FLOOR:
                break
            added = _module_overrides_size(fixture_map, "slot_03.o")
            reclaimed = added - (segments["OVERRIDES"]["end"] - real_end)
            body_size = shortfall + reclaimed + 1
        self.assertGreaterEqual(segments["OVERRIDES"]["end"], FLOOR)
        with self.assertRaisesRegex(ValueError, "probe overlay"):
            check_capacity_floor(rom, segments, declared_extra_banks(root))
        with self.assertRaisesRegex(ValueError, "probe overlay"):
            build_probe_images(rom, self.folder / "growth-probe", root=root)

    def test_alignment_shift_fixture_trips_the_floor(self):
        """RED proof: a segment align requirement shifts OVERRIDES over the floor.

        No source byte is added; ld65 pads the start forward and the end crosses
        $E800 while the build and the structural verifier stay green. The
        alignment is the smallest of $100/$200/$400/$800 that the REAL linked
        map predicts will cross ($100 on the current and diet-sized maps), so a
        diet that moves FALLBACK cannot silently shrink the shift below the
        floor the way the old fixed align = $100 could.
        """
        natural = self.segments["FALLBACK"]["end"] + 1
        real_end = self.segments["OVERRIDES"]["end"]
        chosen = None
        for candidate in (0x100, 0x200, 0x400, 0x800):
            shifted = ((natural + candidate - 1) // candidate) * candidate
            if shifted != natural and real_end + (shifted - natural) >= FLOOR:
                chosen = candidate
                break
        self.assertIsNotNone(chosen, f"no probing alignment crosses $E800 from end ${real_end:04X}")
        root = self._synthetic_root("align-root", align=chosen)
        out = self.folder / "align-out"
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
            self._assert_probe_builder_acceptance_path("align")
            return
        verify_dev_rom(rom, root=root)  # old gates stay green: the documented blind spot
        segments = parse_dev_map_segments((out / "dev.map").read_text())
        self.assertNotEqual(segments["OVERRIDES"]["start"], segments["FALLBACK"]["end"] + 1)
        with self.assertRaisesRegex(ValueError, "probe overlay|immediately after"):
            check_capacity_floor(rom, segments, declared_extra_banks(root))
        with self.assertRaisesRegex(ValueError, "probe overlay"):
            build_probe_images(rom, self.folder / "align-probe", root=root)


if __name__ == "__main__":
    unittest.main()
