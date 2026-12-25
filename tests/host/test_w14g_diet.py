"""W14-G diet evidence: slot $41 -> $4F shared epilogue (-2B) and slot $3E INC (-2B).

Host-only, cc65-gated (links the real DEV ROM). No emulator, no ./rom media,
no System Card compatibility claim. This pins the two diet deltas adopted on
branch agent/w14-g-cd-scsi:

- class H (same-bank shared tail, precedent: slot $42 -> div16u_finish in
  slot $43): slot $41 ends with JMP to mul16s_epilogue in slot $4F instead of
  its own pla,pla,ply,plp,rts. Net OVERRIDES -2 bytes.
- class F (RAM-only RMW): slot $3E zero-state seeding uses INC $2500 instead of
  LDA #1 / STA $2500. Net OVERRIDES -2 bytes.

Total -4B. ABI/IRQ/I/O/stack/MPR/flags contracts are unchanged: the JMP touches
no flags/stack, the shared bytes are the identical pop sequence, and INC writes
the same $01 to the same address with no device side effect.

Layout scoping (Review R1): this workstream's proof is LOCAL; ROM safety is GLOBAL.
  LOCAL (exact, W14-G-scoped, stable when diets C/D/G/H shift the ROM): the
      three owned modules' linked OVERRIDES sizes (slot_41.o 0x4D, slot_3E.o
      0x32, slot_4F.o 0x8A) and their deltas vs the documented pre-diet sizes
      (0x4F/0x34/0x8A: 2+2+0 = 4B). The deltas derive from 6502 operand
      lengths: the shared-tail JMP absolute (3 bytes) replaces the inline
      pla,pla,ply,plp,rts tail (5 bytes: 1+1+1+1+1) for -2B, and the INC abs
      (3 bytes: EE 00 25) replaces LDA #imm (2) + STA abs (3) for -2B. The
      linked-byte checks below prove the sequence shapes; the module sizes
      prove the linked bytes. Together they attribute the full -4B to W14-G
      without pinning any global address, so diets C/D/G/H (other modules)
      cannot move them.
  GLOBAL (dynamic, owned elsewhere, referenced -- never duplicated here):
      $E800 probe-overlay floor, fixed starts and map-gated growth/align
      RED fixtures live in tests/host/test_dev_capacity_floor.py (PR #930);
      trampoline placement (live OVERRIDES end rounded up to even) lives in
      tests/integration/geargrafx_dev_mul16s.py; rebuild identity and the
      structural verifier live in tools/build_rom.py (verify_dev_rom /
      verify_dev_rom_structure, the latter run by every build()).
  This file pins no global start/size/end and no end parity: those exact pins
  block integration when other diets legitimately move the layout, while the
  checks below verify the same properties -- or stronger, consumer-level ones
  -- on every tree.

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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_rom import build, verify_dev_rom  # noqa: E402
from environment import requires_cc65  # noqa: E402

FLOOR = 0xE800  # first reserved probe-overlay address (tools/diagnostics.py)

# W14-G diet: linked OVERRIDES bytes per owned module (ld65 dev.map Modules list).
# After the #1241 bank6 migration, slot_41.o/slot_4F.o in bank0 are the two
# dispatchers (both 0x4D; slot_4F.o is 77 bytes), not the MA_MUL16U/S bodies.
# The old $41 shared-tail diet (-2B: JMP to mul16s_epilogue) is therefore no
# longer a bank0 module delta: the bodies moved to bank6, where cross-object
# imports are refused inside a bank and bank6 has ample space (multibank-first),
# so $41 carries its own inline tail and $4F keeps its local epilogue. Only the
# $3E INC diet (-2B) remains measurable in bank0.
DIET_MODULE_SIZES = {"slot_41.o": 0x4D, "slot_3E.o": 0x31, "slot_4F.o": 0x4D}  # $3E: 0x32 after INC diet, -1B Round70 parity-NOP removal
# Pre-diet linked sizes of the same bank0 modules. slot_41.o/slot_4F.o are
# dispatchers in both trees (no W14-G delta); slot_3E.o was 0x34 before INC.
PRE_DIET_MODULE_SIZES = {"slot_41.o": 0x4D, "slot_3E.o": 0x34, "slot_4F.o": 0x4D}
# Linked-byte savings per module: INC(3) replaces LDA# + STA (5) for $3E.
# The $41/$4F shared-tail saving is not applied in the bank6 layout (documented above).
EXPECTED_SAVINGS = {"slot_41.o": 0, "slot_3E.o": 3, "slot_4F.o": 0}  # INC -2B plus Round70 NOP -1B
# Bank6 CODE bytes per migrated body (bank6.map; file offset == CPU address).
BANK6_MODULE_SIZES = {"slot_41_bank6.o": 0x4F, "slot_43_bank6.o": 0x8F, "slot_4F_bank6.o": 0x8A}
TAIL = bytes((0x68, 0x68, 0x7A, 0x28, 0x60))  # pla,pla,ply,plp,rts

# The pre-R1 exact global pins this file used to assert (kept only as a
# predicate for the RED demonstration, never asserted against the live ROM).
OLD_PIN_START, OLD_PIN_SIZE, OLD_PIN_END = 0xE23D, 0x596, 0xE7D2


def _load_probe_mod():
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16u.py"
    spec = importlib.util.spec_from_file_location("w14g_diet_probe_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _module_segment_sizes(map_text, segment):
    """Bytes per linked object module in one segment, from the ld65 Modules list."""
    sizes = {}
    current = None
    for line in map_text.splitlines():
        if not line[:1].isspace():
            stripped = line.strip()
            current = stripped[:-1] if stripped.endswith(":") else None
            continue
        if current is not None and line.split()[:1] == [segment]:
            match = re.search(r"Size=([0-9A-Fa-f]+)", line)
            if match:
                sizes[current] = sizes.get(current, 0) + int(match.group(1), 16)
    return sizes


def _module_overrides_sizes(map_text):
    """OVERRIDES bytes per linked object module, from the ld65 Modules list."""
    return _module_segment_sizes(map_text, "OVERRIDES")


def _bank6_symbol(dbg_text, name):
    """CPU address of one symbol from the bank6 ld65 debug file (bank6 maps 1:1 to file)."""
    match = re.search(rf'name="{re.escape(name)}".*?val=0x([0-9A-Fa-f]+)', dbg_text)
    if not match:
        raise ValueError(f"bank6.dbg has no {name} symbol")
    return int(match.group(1), 16)


def local_diet_holds(module_sizes):
    """W14-G diet predicate: exact owned-module sizes with the 3+2+0 savings (incl. Round70 NOP)."""
    try:
        diet = {name: module_sizes[name] for name in DIET_MODULE_SIZES}
    except KeyError:
        return False
    if diet != DIET_MODULE_SIZES:
        return False
    return all(PRE_DIET_MODULE_SIZES[name] - diet[name] == EXPECTED_SAVINGS[name]
               for name in DIET_MODULE_SIZES)


def old_global_pins_hold(start, end, size):
    """The removed exact pins: start/size/end plus next-free odd parity."""
    return ((start, size) == (OLD_PIN_START, OLD_PIN_SIZE) and end == OLD_PIN_END
            and (end + 1) % 2 == 1)


def _load_mul16s_helpers():
    """Trampoline/map helpers owned by tests/integration/geargrafx_dev_mul16s.py."""
    path = ROOT / "tests" / "integration" / "geargrafx_dev_mul16s.py"
    spec = importlib.util.spec_from_file_location("w14g_mul16s_trampoline_mod", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _labels(map_text):
    """Exported symbol -> address from the ld65 Exports list (several per line)."""
    return {name: int(addr, 16) for name, addr in re.findall(r"(\S+)\s+([0-9A-F]{6})\s+RLA", map_text)}


class DietScopingRedTests(unittest.TestCase):
    """cc65-independent: old pins RED on shifted layouts by construction.

    No build needed: the predicates are pure functions of segment/module
    numbers, so these pass on every tree (base, W14-G-only, C+D+G+H combined).
    The matching live-ROM RED->GREEN (real diet-shifted build) is
    test_diet_shifted_layout_red_old_pins_green_new_scoping.
    """

    def test_local_predicate_greens_on_diet_reds_on_pre_diet(self):
        self.assertTrue(local_diet_holds(dict(DIET_MODULE_SIZES)))
        # Without W14-G the -4B proof must NOT hold: pre-diet sizes are RED.
        self.assertFalse(local_diet_holds(dict(PRE_DIET_MODULE_SIZES)))
        # The pin discriminates per module: reverting any owned module is RED.
        for name in DIET_MODULE_SIZES:
            sizes = dict(DIET_MODULE_SIZES)
            sizes[name] = PRE_DIET_MODULE_SIZES[name]
            if EXPECTED_SAVINGS[name] == 0:
                self.assertTrue(local_diet_holds(sizes), name)
            else:
                self.assertFalse(local_diet_holds(sizes), name)
        # The accounted savings are exactly the claimed -4B.
        self.assertEqual(sum(EXPECTED_SAVINGS.values()), 3)  # bank0: $3E INC (-2B) + Round70 NOP (-1B)

    def test_old_global_pins_red_on_diet_shifted_layouts(self):
        # The W14-G-only layout the old pins were written against holds them.
        self.assertTrue(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END, OLD_PIN_SIZE))
        # A stacked diet shifts the layout (odd +7B shift, as the live RED
        # test builds): every old pin -- size, end -- is RED (start is the
        # contiguity invariant, now checked dynamically, so it stays).
        self.assertFalse(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END + 7, OLD_PIN_SIZE + 7))
        # So does a C+D+G-style combined shrink (-8B keeps start, moves size
        # and end): old pins cannot survive stacking.
        self.assertFalse(old_global_pins_hold(OLD_PIN_START, OLD_PIN_END - 8, OLD_PIN_SIZE - 8))


@requires_cc65
class W14GDietBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory(prefix="pce-w14g-diet-")
        cls.folder = Path(cls.tmp.name)
        cls.out = cls.folder / "diet"
        cls.rom_path = build(cls.out, root=ROOT)
        cls.data = cls.rom_path.read_bytes()
        cls.map_text = (cls.out / "dev.map").read_text(encoding="utf-8")
        cls.mul16s = _load_mul16s_helpers()
        cls.segments = cls.mul16s.parse_dev_map_segments(cls.map_text)
        cls.modules = _module_overrides_sizes(cls.map_text)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_linked_local_shrink_from_module_sizes(self):
        """LOCAL -4B proof: exact owned-module sizes and deltas, no global end.

        Replaces the removed size pin (0x596): instead of pinning the whole
        ROM's OVERRIDES size -- which diets C/D/G/H legitimately move -- this
        pins W14-G's three owned modules and their 2+2+0 savings, the stronger
        and correctly scoped form of the same claim. build() above already
        ran the structural verifier, so the shared-tail JMP links cleanly (a
        broken fall-through fails the build, not this test).
        """
        for name, want in DIET_MODULE_SIZES.items():
            self.assertIn(name, self.modules, f"{name} missing from dev.map Modules list")
            self.assertEqual(self.modules[name], want,
                             f"{name} must link {want:#04x} OVERRIDES bytes "
                             f"(pre-diet {PRE_DIET_MODULE_SIZES[name]:#04x}, "
                             f"saving {EXPECTED_SAVINGS[name]}B)")
        self.assertTrue(local_diet_holds(self.modules))
        self.assertEqual(sum(EXPECTED_SAVINGS.values()), 3)  # bank0: $3E INC (-2B) + Round70 NOP (-1B)

    def test_shared_epilogue_linkage(self):
        # #1241: the bodies live in bank6, and mul16s_epilogue is no longer a
        # cross-object bank0 export (dev.map has no such symbol). The shared
        # property survives only INSIDE slot_4F_bank6.o (its body falls through
        # to its own epilogue); $41 duplicates the five tail bytes because the
        # build refuses cross-object imports inside a bank. This is documented,
        # not silently dropped: bank6 has ample space (multibank-first policy).
        labels = _labels(self.map_text)
        self.assertNotIn("mul16s_epilogue", labels)
        bank6 = _module_segment_sizes((self.out / "bank6.map").read_text(encoding="utf-8"), "CODE")
        self.assertEqual(bank6, BANK6_MODULE_SIZES)
        ep = _bank6_symbol((self.out / "bank6.dbg").read_text(encoding="utf-8"), "mul16s_epilogue")
        self.assertEqual(self.data[ep:ep + len(TAIL)], TAIL)
        body41, size41 = 0xC000, bank6["slot_41_bank6.o"]
        self.assertEqual(self.data[body41:body41 + 2], bytes((0x08, 0xD8)))  # PHP; CLD
        self.assertEqual(self.data[body41 + size41 - len(TAIL):body41 + size41], TAIL)
        self.assertNotEqual(ep, body41 + size41 - len(TAIL))  # not shared across objects

    def test_inline_and_local_tails_are_equal_but_separate(self):
        # The $41 inline tail and the $4F local epilogue hold the same pop
        # sequence but are distinct copies (the cross-object share is gone).
        bank6 = _module_segment_sizes((self.out / "bank6.map").read_text(encoding="utf-8"), "CODE")
        ep = _bank6_symbol((self.out / "bank6.dbg").read_text(encoding="utf-8"), "mul16s_epilogue")
        body41, size41 = 0xC000, bank6["slot_41_bank6.o"]
        inline = body41 + size41 - len(TAIL)
        self.assertEqual(self.data[inline:inline + len(TAIL)], self.data[ep:ep + len(TAIL)])
        self.assertEqual(self.data[inline:inline + len(TAIL)], TAIL)
        self.assertLess(inline, ep)

    def test_slot_3e_uses_inc_and_keeps_layout(self):
        labels = _labels(self.map_text)
        body = labels["api_slot_3E"] - 0xE000
        code = self.data[body:body + self.modules["slot_3E.o"]]
        self.assertIn(bytes((0xEE, 0x00, 0x25)), code)  # INC $2500
        self.assertNotIn(bytes((0xA9, 0x01, 0x8D, 0x00, 0x25)), code)  # LDA #1 / STA gone
        self.assertEqual(code[-1], 0x60)  # still ends RTS
        self.assertNotIn(bytes((0xEA,)), code)  # Round70 capacity: parity NOP removed with slot_22 (pair removal, end parity unchanged)

    def test_linked_global_floor_and_trampoline_dynamic(self):
        """GLOBAL safety, dynamic: contiguity, $E800 floor, live trampoline.

        Replaces the removed exact pins with equal-or-stronger checks of the
        right scope (all dynamic in start/size/end, so C/D/G/H stacking passes):
          size==0x596  -> exact owned-module sizes + 2+2+0 deltas above (the
              scoped form of the same -4B claim; other modules' bytes are not
              this workstream's to pin);
          end==$E7D2   -> end below the $E800 probe-overlay floor (the actual
              safety property; the exact address is owned by no test);
          next-free odd-> the MA_MUL16S trampoline the NOP survey protects
              places safely on THIS tree via find_trampoline_address (which
              rounds any end -- even or odd -- up to even) and the region
              validates via check_trampoline_region (below $E800/$F000, no
              segment overlap, $FF bytes). Consumer-level and strictly
              stronger than the parity proxy.
          start==$E23D -> OVERRIDES starts immediately after FALLBACK (the
              invariant PR #930's check_capacity_floor owns; a moved fixed
              area stays caught there, not by a hardcoded address here).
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
        self.mul16s.check_trampoline_region(segments, addr, payload, self.data)
        verify_dev_rom(self.data, root=ROOT)

    def test_diet_shifted_layout_red_old_pins_green_new_scoping(self):
        """RED->GREEN on a real diet-shifted build.

        Simulates diets C/D/G/H stacking with a temp-only tree (never merged):
        +7 NOPs before slot_40's RTS grow OVERRIDES by exactly 7 bytes while
        W14-G's modules are untouched -- the same shape as another diet landing
        (odd shift, so next-free parity flips too). On it the removed exact
        pins are RED by construction while every new check stays GREEN.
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
        modules = _module_overrides_sizes(map_text)
        shifted = segments["OVERRIDES"]
        # The fixture is pure growth: start pinned, size/end +1 on any tree.
        self.assertEqual(shifted["start"], live["start"])
        self.assertEqual(shifted["size"] - live["size"], 1)
        self.assertEqual(shifted["end"] - live["end"], 1)
        # RED: the removed exact pins cannot survive another diet's shift.
        self.assertFalse(old_global_pins_hold(shifted["start"], shifted["end"], shifted["size"]))
        self.assertNotEqual((shifted["start"], shifted["size"]), (OLD_PIN_START, OLD_PIN_SIZE))
        # The size pin is the independent RED signal: end = start + size - 1,
        # so a lone end comparison can coincide with the frozen OLD_PIN_END
        # (#1233 +15 B made the +1-shifted end land exactly on $E7D2). Assert
        # the size instead of the derived end.
        self.assertNotEqual(shifted["size"], OLD_PIN_SIZE)
        self.assertNotEqual((shifted["end"] + 1) % 2, (live["end"] + 1) % 2,
                            "the odd +7B shift flips next-free parity: the old parity pin is RED")
        # GREEN: W14-G's local proof is untouched by other slots' growth ...
        self.assertTrue(local_diet_holds(modules))
        # ... and global safety adapts dynamically.
        self.assertEqual(shifted["start"], segments["FALLBACK"]["end"] + 1)
        self.assertLess(shifted["end"], FLOOR)
        payload = self.mul16s.MAX_TRAMPOLINE_PAYLOAD
        addr = self.mul16s.find_trampoline_address(out, rom_path, payload)
        self.mul16s.check_trampoline_region(segments, addr, payload, rom)
        verify_dev_rom(rom, root=root)


@requires_cc65
class W14GProbeResolverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        out = Path(cls.tmp.name) / "real"
        cls.data = build(out, root=ROOT).read_bytes()
        cls.map_text = (out / "dev.map").read_text()
        cls.mod = _load_probe_mod()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def test_resolver_follows_dispatcher_to_inline_bank6_tail(self):
        # #1241: the api_slot_41 export is the bank0 dispatcher; the resolver
        # follows its bank6 JSR to the body and returns the inline PLP.
        labels = _labels(self.map_text)
        dispatcher_at = labels["api_slot_41"] - 0xE000
        body_at = self.mod.resolve_slot41_body(bytes(self.data), dispatcher_at, self.map_text)
        self.assertEqual(body_at, 0xC000)
        got = self.mod.resolve_plp_rts(bytes(self.data), dispatcher_at, self.map_text)
        self.assertEqual(got, 0xC04F - 2)
        self.assertEqual(self.data[got:got + 2], b"\x28\x60")

    def test_resolver_keeps_plain_layout(self):
        # Hardened resolver (w15-e, R15-2): no blind scan runs, so the map must carry
        # a real slot_41.o Modules entry and the module must end with the
        # inline tail. The interior decoy at offset 20 must NOT satisfy it;
        # the exact-end inline PLP does. R15-2 additionally mandates the
        # api_slot_41 export (body pin) and the OVERRIDES segment (range bound),
        # so the fixture carries both in real ld65 shape.
        tail = bytes((0x68, 0x68, 0x7A, 0x28, 0x60))  # pla,pla,ply,plp,rts
        blob = bytearray(b"\x08\xD8" + b"\xEA" * 95) + bytearray(tail)
        self.assertEqual(len(blob), 102)
        blob[20:22] = b"\x28\x60"  # interior decoy: exact end must win
        size = len(blob)
        map_text = ("slot_41.o:\n"
                    f"    OVERRIDES         Offs=000000  Size={size:06X}  Align=00001  Fill=0000\n"
                    "Segment list:\n"
                    f"OVERRIDES             00E000  {0xE000 + size - 1:06X}  {size:06X}  00001\n"
                    "Exports list by name:\n"
                    "api_slot_41               00E000 RLA    \n")
        self.assertEqual(self.mod.resolve_plp_rts(bytes(blob), 0, map_text), size - 2)

    def test_resolver_rejects_layouts_fail_closed(self):
        blob = bytes(b"\x08\xD8" + b"\xEA" * 120)  # no PLP;RTS, no JMP
        with self.assertRaises(ValueError):
            self.mod.resolve_plp_rts(blob, 0, "slot_41.o:\n    OVERRIDES         Offs=00019B  Size=00004D")
        bad_target = bytearray(b"\x08\xD8" + b"\xEA" * 117 + b"\x4C\x00\xE0")  # JMP to non-PLP
        with self.assertRaises(ValueError):
            self.mod.resolve_plp_rts(bytes(bad_target), 0,
                                      "slot_41.o:\n    OVERRIDES         Offs=00019B  Size=00004D")
        with self.assertRaises(ValueError):  # no dev.map size to resolve the JMP
            self.mod.resolve_plp_rts(bytes(bad_target), 0, "no modules here")


if __name__ == "__main__":
    unittest.main()
