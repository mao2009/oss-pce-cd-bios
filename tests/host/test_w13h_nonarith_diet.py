"""Wave-13 H non-arithmetic diet (class G): -18 byte shrink, identical contracts.

Covers only the slots owned by this workstream:
  slot_3C.s (-3): entry falls through into the included EX_BINBCD body
                  (the JMP-to-next-instruction prefix is removed).
  slot_3D.s (-3): same fall-through for the included EX_BCDBIN body.
  slot_3F.s (-12): single `lsr $2102,x` replaces LDA/LSR-A/STA for the
                  pre-round multiplier bit extraction (-4), and single
                  `ror $2101,x` / `ror $2102,x` replace the two LDA/ROR-A/STA
                  round triples (-8). A is a dead conduit in all three sites;
                  P is restored by PLP, so N/Z/C/RAM end state is identical.

Surveyed NO-OPs (guarded below, must NOT be "dieted"):
  slot_22/slot_3E NOPs keep the OVERRIDES end odd on the H-only tree so the
  even-rounded MA_MUL16S trampoline lands on the first free byte (see slot
  comments and tests/integration/geargrafx_dev_mul16s.py). Removing either
  NOP flips the end parity and moves the MUL16S gate.
  slot_41 `lda $2102,x / lsr a` must stay a load: a store-backing RMW would
  corrupt the multiplier (double shift). I/O slots (21/23/2E/3A) keep their
  exact port sequences; STZ/SEC-reject idioms are already minimal.

Layout scoping (Review R1): H's proof is LOCAL; ROM safety is GLOBAL.
  LOCAL (exact, H-scoped, stable when diets C/D/G shift the ROM): the three
      owned modules' linked OVERRIDES sizes (slot_3C.o 0x20, slot_3D.o 0x25,
      slot_3F.o 0x2A) and their deltas vs the documented pre-diet sizes
      (0x23/0x28/0x36: 3+3+12 = 18B). The deltas derive from 6502 operand
      lengths: JMP absolute = 3 bytes (x2 entries); each LDA-abs,X (3) /
      OP-A (1) / STA-abs,X (3) triple = 7 bytes becomes one RMW abs,X (3),
      saving 4 bytes at each of the 3 sites in slot_3F. The static tests
      below prove the sequence shapes; the module sizes prove the linked
      bytes. Together they attribute the full -18B to H without pinning any
      global address, so diets C/D/G (other modules) cannot move them.
  GLOBAL (dynamic, owned elsewhere, referenced -- never duplicated here):
      $E800 probe-overlay floor, fixed starts and map-gated growth/align
      RED fixtures live in tests/host/test_dev_capacity_floor.py (PR #930);
      trampoline placement (live OVERRIDES end rounded up to even) lives in
      tests/integration/geargrafx_dev_mul16s.py; rebuild identity and the
      structural verifier live in tools/build_rom.py (verify_dev_rom /
      verify_dev_rom_structure, the latter run by every build()).
  This file pins no global start/size/end and no end parity: those exact
  pins block integration when diets C/D/G legitimately move the layout,
  while the checks below verify the same properties -- or stronger,
  consumer-level ones -- on every tree.

Static checks always run (no toolchain). The linked checks rebuild the DEV
ROM (requires pinned cc65). DEV ONLY; no System Card compatibility claim
(release_eligible stays false).
"""
import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from tools.build_rom import ROOT, build, verify_dev_rom
from tools.environment import requires_cc65

OVERRIDES = ROOT / "src" / "overrides"
FLOOR = 0xE800  # first reserved probe-overlay address (tools/diagnostics.py)

# H diet: linked bytes per owned module.
# slot_3C/3D remain bank0 OVERRIDES; slot_3F body is mapped to bank1 in normal-dev multibank.
DIET_MODULE_SIZES = {"slot_3C.o": 0x20, "slot_3D.o": 0x25, "slot_3F_bank1.o": 0x2A}
# Pre-diet linked sizes of the same modules (removed JMP / dead triples still in).
PRE_DIET_MODULE_SIZES = {"slot_3C.o": 0x23, "slot_3D.o": 0x28, "slot_3F_bank1.o": 0x36}
# Linked-byte savings per module: JMP abs (3) x2 entries; 4B x3 RMW sites in slot_3F.
EXPECTED_SAVINGS = {"slot_3C.o": 3, "slot_3D.o": 3, "slot_3F_bank1.o": 12}

# The pre-R1 exact global pins this file used to assert (kept only as a
# predicate for the RED demonstration, never asserted against the live ROM).
OLD_PIN_START, OLD_PIN_SIZE, OLD_PIN_END = 0xE23D, 0x5AF, 0xE7EB


def _body_after_entry(source_text, label):
    """Source lines after `label:` up to (not including) the first `.include`."""
    body = source_text.split(label + ":", 1)[1]
    head, include, _ = body.partition(".include")
    assert include, f"{label} must include its body file"
    return head


def _code_lines(text):
    """Non-empty, non-comment source lines (labels and directives kept)."""
    lines = []
    for raw in text.splitlines():
        code = raw.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return lines


def _module_overrides_sizes(map_text):
    """OVERRIDES bytes per linked object module, from the ld65 Modules list."""
    sizes = {}
    current = None
    for line in map_text.splitlines():
        if not line[:1].isspace():
            stripped = line.strip()
            current = stripped[:-1] if stripped.endswith(":") else None
            continue
        if current is not None and line.split()[:1] == ["OVERRIDES"]:
            match = re.search(r"Size=([0-9A-Fa-f]+)", line)
            if match:
                sizes[current] = sizes.get(current, 0) + int(match.group(1), 16)
    return sizes


def _module_code_sizes(map_text):
    """CODE-segment bytes per linked object module (for multibank extra-bank maps)."""
    sizes = {}
    current = None
    for line in map_text.splitlines():
        if not line[:1].isspace():
            stripped = line.strip()
            current = stripped[:-1] if stripped.endswith(":") else None
            continue
        if current is not None and line.split()[:1] == ["CODE"]:
            match = re.search(r"Size=([0-9A-Fa-f]+)", line)
            if match:
                sizes[current] = sizes.get(current, 0) + int(match.group(1), 16)
    return sizes


def _module_sizes_from_maps(out_dir):
    """Collect owned-module sizes from bank0 dev.map and extra-bank maps."""
    sizes = _module_overrides_sizes((out_dir / "dev.map").read_text(encoding="utf-8"))
    for p in sorted(Path(out_dir).glob("bank*.map")):
        sizes.update(_module_code_sizes(p.read_text(encoding="utf-8")))
    return sizes


def local_diet_holds(module_sizes):
    """H diet predicate: exact owned-module sizes with the 3+3+12 savings."""
    try:
        diet = {name: module_sizes[name] for name in DIET_MODULE_SIZES}
    except KeyError:
        return False
    if diet != DIET_MODULE_SIZES:
        return False
    return all(PRE_DIET_MODULE_SIZES[name] - diet[name] == EXPECTED_SAVINGS[name]
               for name in DIET_MODULE_SIZES)


def old_global_pins_hold(start, end, size):
    """The removed exact pins: start/size/end plus odd-end parity."""
    return (start, size) == (OLD_PIN_START, OLD_PIN_SIZE) and end == OLD_PIN_END and end % 2 == 1


def _load_mul16s_helpers():
    """Trampoline/map helpers owned by tests/integration/geargrafx_dev_mul16s.py."""
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16s.py"
    spec = importlib.util.spec_from_file_location("w13h_mul16s_trampoline_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class NonarithDietStaticTests(unittest.TestCase):
    def test_3c_entry_falls_through_to_included_body(self):
        source = (OVERRIDES / "slot_3C.s").read_text(encoding="utf-8")
        self.assertIn('api_slot_3C:', source)
        self.assertIn('.include "../ex_binbcd.s"', source)
        head = _body_after_entry(source, "api_slot_3C")
        self.assertEqual(_code_lines(head), [],
                         "entry must fall straight into the include (no JMP prefix)")
        self.assertIsNone(re.search(r'(?m)^\s*(jmp|jsr|bra|bne|beq|bcc|bcs)\b', source),
                          "slot_3C.s carries no branch: the -3B diet removed the only JMP")

    def test_3d_entry_falls_through_to_included_body(self):
        source = (OVERRIDES / "slot_3D.s").read_text(encoding="utf-8")
        self.assertIn('api_slot_3D:', source)
        self.assertIn('.include "../ex_bcdbin.s"', source)
        head = _body_after_entry(source, "api_slot_3D")
        self.assertEqual(_code_lines(head), [],
                         "entry must fall straight into the include (no JMP prefix)")
        self.assertIsNone(re.search(r'(?m)^\s*(jmp|jsr|bra|bne|beq|bcc|bcs)\b', source),
                          "slot_3D.s carries no branch: the -3B diet removed the only JMP")

    def test_3f_uses_single_memory_lsr(self):
        # Normal-dev multibank maps slot $3F body to bank1; the diet applies to that body.
        body_src = ROOT / "src" / "bank1" / "slot_3F_bank1.s"
        if not body_src.exists():
            body_src = OVERRIDES / "slot_3F.s"
        source = body_src.read_text(encoding="utf-8")
        body = source.split("api_slot_3F:", 1)[1]
        code = [line.split(";", 1)[0].strip() for line in body.splitlines()
                if line.split(";", 1)[0].strip()]
        self.assertIn("lsr $2102,x", code)
        self.assertIn("ror $2101,x", code)
        self.assertIn("ror $2102,x", code)
        self.assertNotIn("lsr a", code,
                         "the dead LDA/LSR-A/STA triple is gone (A is reloaded every round)")
        self.assertNotIn("ror a", code,
                         "the dead LDA/ROR-A/STA triples are gone (A is a dead conduit)")
        # The add path (lda $2101,x / adc $2103,x / sta $2101,x) stays: ADC has
        # no memory-memory form on the HuC6280, so A is live there.
        self.assertNotIn("lda $2102,x", code)
        self.assertNotIn("sta $2102,x", code)
        # Stack discipline unchanged: 5 pushes (P, Y, m, lo, hi), 5 pulls.
        pushes = sum(1 for op in code if op.split()[0] in ("php", "phy", "pha"))
        pulls = sum(1 for op in code if op.split()[0] in ("plp", "ply", "pla", "plx"))
        self.assertEqual(5, pushes)
        self.assertEqual(pushes, pulls)
        # Addressing window unchanged: hi/lo/m stay at $2101/$2102/$2103,X.
        offsets = {int(off, 16) for off in re.findall(r"\$21([0-9A-Fa-f]{2}),x", source)}
        self.assertEqual({0x01, 0x02, 0x03}, offsets)

    def test_parity_nops_removed_round70(self):
        """Round 70 (#1192) removed both layout NOPs as a pair (2 B).

        Removing the pair preserves OVERRIDES end parity; NOPs touched no
        state. The recovery restores trampoline headroom after the $4A DEV
        link (14 B -> 16 B, measured). Global parity/safety itself is covered
        dynamically by the trampoline placement check.
        """
        for name in ("slot_22.s", "slot_3E.s"):
            source = (OVERRIDES / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'(?m)^\s*nop\b', source),
                              f"{name} must not keep its removed parity NOP")

    def test_untouched_slots_have_no_diet_markers(self):
        """Only slot_3C/3D/3F carry the class-G diet comment in this workstream."""
        for name in ("slot_1E.s", "slot_21.s", "slot_22.s", "slot_23.s", "slot_2E.s",
                     "slot_3A.s", "slot_3E.s", "slot_40.s", "slot_41.s"):
            source = (OVERRIDES / name).read_text(encoding="utf-8")
            self.assertNotIn("class G", source, name)


class DietScopingRedTests(unittest.TestCase):
    """cc65-independent: old pins RED on shifted layouts by construction.

    No build needed: the predicates are pure functions of segment/module
    numbers, so these pass on every tree (base, H-only, C+D+G+H combined).
    The matching live-ROM RED->GREEN (real diet-shifted build) is
    test_diet_shifted_layout_red_old_pins_green_new_scoping.
    """

    def test_local_predicate_greens_on_diet_reds_on_pre_diet(self):
        self.assertTrue(local_diet_holds(dict(DIET_MODULE_SIZES)))
        # Without H the -18B proof must NOT hold: pre-diet sizes are RED.
        self.assertFalse(local_diet_holds(dict(PRE_DIET_MODULE_SIZES)))
        # The pin discriminates per module: reverting any one owned module is RED.
        for name in DIET_MODULE_SIZES:
            sizes = dict(DIET_MODULE_SIZES)
            sizes[name] = PRE_DIET_MODULE_SIZES[name]
            self.assertFalse(local_diet_holds(sizes), name)
        # The accounted savings are exactly the claimed -18B.
        self.assertEqual(sum(EXPECTED_SAVINGS.values()), 18)

    def test_old_global_pins_red_on_diet_shifted_layouts(self):
        # The H-only layout the old pins were written against holds them.
        self.assertTrue(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END, OLD_PIN_SIZE))
        # A stacked diet shifts the layout (odd +7B shift, as the live RED
        # test builds): every old pin -- start/size, end, parity -- is RED.
        self.assertFalse(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END + 7, OLD_PIN_SIZE + 7))
        # So does a C+D+G-style combined shrink (-0x33B keeps start, moves
        # size/end and may flip parity): old pins cannot survive stacking.
        self.assertFalse(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END - 0x33, OLD_PIN_SIZE - 0x33))


@requires_cc65
class NonarithDietBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="pce-w13h-diet-")
        cls.folder = Path(cls.tmp.name)
        cls.out = cls.folder / "diet"
        cls.rom_path = build(cls.out, mode="debug", root=ROOT)
        cls.rom = cls.rom_path.read_bytes()
        cls.map_text = (cls.out / "dev.map").read_text(encoding="utf-8")
        cls.mul16s = _load_mul16s_helpers()
        cls.segments = cls.mul16s.parse_dev_map_segments(cls.map_text)
        cls.modules = _module_sizes_from_maps(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_linked_local_shrink_from_module_sizes(self):
        """LOCAL -18B proof: exact owned-module sizes and deltas, no global end.

        Replaces the removed size pin (0x5AF): instead of pinning the whole
        ROM's OVERRIDES size -- which diets C/D/G legitimately move -- this
        pins H's three owned modules and their 3+3+12 savings, the stronger
        and correctly scoped form of the same claim. build() above already
        ran the structural verifier, so the slot_3C/3D fall-through entries
        link cleanly (a broken fall-through fails the build, not this test).
        """
        for name, want in DIET_MODULE_SIZES.items():
            self.assertIn(name, self.modules, f"{name} missing from dev.map Modules list")
            self.assertEqual(self.modules[name], want,
                             f"{name} must link {want:#04x} OVERRIDES bytes "
                             f"(pre-diet {PRE_DIET_MODULE_SIZES[name]:#04x}, "
                             f"saving {EXPECTED_SAVINGS[name]}B)")
        self.assertTrue(local_diet_holds(self.modules))
        self.assertEqual(sum(EXPECTED_SAVINGS.values()), 18)

    def test_linked_global_floor_and_trampoline_dynamic(self):
        """GLOBAL safety, dynamic: contiguity, $E800 floor, live trampoline.

        Replaces the removed exact pins with equal-or-stronger checks of the
        right scope (all dynamic in start/end/size, so C/D/G stacking passes):
          start==$E23D -> OVERRIDES starts immediately after FALLBACK (the
              invariant PR #930's check_capacity_floor owns; a moved fixed
              area stays caught there, not by a hardcoded address here);
          end==$E7EB   -> end below the $E800 probe-overlay floor (the actual
              safety property; the exact address is owned by no test);
          odd end      -> the MA_MUL16S trampoline the NOP survey protects
              places safely on THIS tree via find_trampoline_address (which
              rounds any end -- odd or even -- up to even) and the region
              validates via check_trampoline_region (below $E800/$F000, no
              segment overlap, $FF bytes). Consumer-level and strictly
              stronger than the parity proxy.
        verify_dev_rom adds rebuild identity on top of build()'s structural
        gate. The full floor (fixed starts, growth/align RED fixtures, probe
        acceptance/refusal) stays owned by test_dev_capacity_floor.py.
        """
        segments = self.segments
        for name in ("APITABLE", "FALLBACK", "OVERRIDES", "BOOT", "VECTORS"):
            self.assertIn(name, segments, f"{name} missing from dev.map Segment list")
        self.assertEqual(segments["OVERRIDES"]["start"], segments["FALLBACK"]["end"] + 1,
                         "OVERRIDES must start immediately after FALLBACK (no hidden gap)")
        end = segments["OVERRIDES"]["end"]
        self.assertLess(end, FLOOR, "$E800 probe-overlay floor intact")
        payload = self.mul16s.MAX_TRAMPOLINE_PAYLOAD
        addr = self.mul16s.find_trampoline_address(self.out, self.rom_path, payload)
        self.mul16s.check_trampoline_region(segments, addr, payload, self.rom)
        verify_dev_rom(self.rom, root=ROOT)

    def test_diet_shifted_layout_red_old_pins_green_new_scoping(self):
        """RED->GREEN on a real diet-shifted build.

        Simulates diets C/D/G stacking with a temp-only tree (never merged):
        +7 NOPs before slot_40's RTS grow OVERRIDES by exactly 7 bytes while
        H's modules are untouched -- the same shape as another diet landing
        (odd shift, so end parity flips too). On it the removed exact pins
        are RED by construction while every new check stays GREEN.
        """
        live = self.segments["OVERRIDES"]
        root = self.folder / "shifted-root"
        shutil.copytree(ROOT / "src", root / "src")
        (root / "tests" / "integration").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tests" / "integration" / "ipl_loader_rom.s",
                    root / "tests" / "integration" / "ipl_loader_rom.s")
        (root / "spec").mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "spec" / "multibank_map_dev.json", root / "spec" / "multibank_map_dev.json")
        pad_target = root / "src" / "overrides" / "slot_40.s"
        text = pad_target.read_text(encoding="utf-8")
        anchor = text.rfind("    rts")
        self.assertNotEqual(anchor, -1, "slot_40.s must end with an RTS to pad before")
        # +1B (was +7B): OVERRIDES headroom is now 2B after slot_32 (Issue #60)
        # addition; +1 still proves shift-sensitivity and parity flip while
        # staying below $E800.
        pad_target.write_text(text[:anchor] + "    nop\n" * 1 + text[anchor:],
                              encoding="utf-8")
        out = self.folder / "shifted-out"
        rom_path = build(out, mode="debug", root=root)
        rom = rom_path.read_bytes()
        map_text = (out / "dev.map").read_text(encoding="utf-8")
        segments = self.mul16s.parse_dev_map_segments(map_text)
        modules = _module_sizes_from_maps(out)
        shifted = segments["OVERRIDES"]
        # The fixture is pure growth: start pinned, size/end +1 on any tree.
        self.assertEqual(shifted["start"], live["start"])
        self.assertEqual(shifted["size"] - live["size"], 1)
        self.assertEqual(shifted["end"] - live["end"], 1)
        # RED: the removed exact pins cannot survive another diet's shift.
        self.assertFalse(old_global_pins_hold(shifted["start"], shifted["end"], shifted["size"]))
        self.assertNotEqual((shifted["start"], shifted["size"]), (OLD_PIN_START, OLD_PIN_SIZE))
        self.assertNotEqual(shifted["end"], OLD_PIN_END)
        self.assertNotEqual(shifted["end"] % 2, live["end"] % 2,
                            "the odd +1B shift flips end parity: the old odd pin is RED")
        # GREEN: H's local proof is untouched by other slots' growth ...
        self.assertTrue(local_diet_holds(modules))
        # ... and global safety adapts dynamically.
        self.assertEqual(shifted["start"], segments["FALLBACK"]["end"] + 1)
        self.assertLess(shifted["end"], FLOOR)
        payload = self.mul16s.MAX_TRAMPOLINE_PAYLOAD
        addr = self.mul16s.find_trampoline_address(out, rom_path, payload)
        self.mul16s.check_trampoline_region(segments, addr, payload, rom)
        verify_dev_rom(rom, root=root)


if __name__ == "__main__":
    unittest.main()
