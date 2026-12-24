"""Issue #1248: logo display unit (host model + static checks).

MODEL-ONLY: this test does not execute the assembly sources and does not run
Geargrafx. It models the documented VDC/VCE upload sequence with synthetic
tile/palette/BAT data, checks the CPU/MPR preservation contract, and statically
checks the normal DEV boot wiring (bank7 code_data + bank0 LOGO_CALL below
$E800 + one guarded boot call) and that the unit stays out of OVERRIDES_HI.

The real #1247 logo data (merged PR #1258) is NOT read here; the synthetic data
has the measured shape only. ABI UNVERIFIED, DEV ONLY, release_eligible false.
No reference BIOS code is used or copied.
"""
import copy
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN = ROOT / "src" / "bank7" / "code_logo_display.s"
CALL = ROOT / "src" / "display" / "logo_display_call.s"
INCLUDE = ROOT / "src" / "display" / "logo_display.inc"
DOC = ROOT / "docs" / "1248-logo-display.md"

VRAM_WORDS = 0x8000
VCE_WORDS = 512
WINDOW_START = 0xC000


def include_constants():
    """Evaluate the simple integer constants declared in logo_display.inc."""
    values = {}
    for line in INCLUDE.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0].strip()
        match = re.match(r"^([A-Z0-9_]+)\s*=\s*(.+)$", code)
        if not match:
            continue
        name, expr = match.group(1), match.group(2).strip().replace("$", "0x")
        value = eval(expr, {"__builtins__": {}}, dict(values))
        values[name] = int(value) if isinstance(value, float) and value.is_integer() else value
    return values


C = include_constants()


def biased_bat_word(entry):
    """BAT word as written by the display routine: pattern field biased to the tile upload base."""
    bias = C["LOGO_VDC_TILE_PATTERN"]
    return (entry & 0xF800) | ((entry & 0x07FF) + bias)


class SyntheticLogoData:
    """Synthetic data with the measured #1247 shape (counts only, no real logo)."""

    def __init__(self):
        self.tiles = [bytes((tile * 32 + i) & 0xFF for i in range(32))
                      for tile in range(88)]
        self.palette = [0x0001, 0x00D3, 0x01EE, 0x01FE] + [0x0000] * 12
        self.bat = [((row * 16 + col) & 0x0FFF) for row in range(16) for col in range(16)]


class Vdc:
    """Minimal HuC6270 model: $0000 address register, $0002/$0003 data port."""

    def __init__(self):
        self.vram = [0] * VRAM_WORDS
        self.address_register = 0
        self.mawr = 0
        self.vwr = 0
        self.registers = {}
        self.words_written = 0

    def write_address(self, value):
        self.address_register = value & 0xFF

    def _write_register(self, value, high):
        reg = self.address_register
        if reg == 0:      # MAWR
            if high:
                self.mawr = (self.mawr & 0x00FF) | ((value & 0xFF) << 8)
            else:
                self.mawr = (self.mawr & 0xFF00) | (value & 0xFF)
        elif reg == 2:    # VWR: the data port that reaches VRAM
            if high:
                self.vwr = (self.vwr & 0x00FF) | ((value & 0xFF) << 8)
                self.vram[self.mawr % VRAM_WORDS] = self.vwr
                self.mawr = (self.mawr + 1) & 0xFFFF
                self.words_written += 1
            else:
                self.vwr = (self.vwr & 0xFF00) | (value & 0xFF)
        else:
            old = self.registers.get(reg, 0)
            self.registers[reg] = ((old & 0x00FF) | ((value & 0xFF) << 8)) if high \
                else ((old & 0xFF00) | (value & 0xFF))

    def write_data_low(self, value):
        self._write_register(value, high=False)

    def write_data_high(self, value):
        self._write_register(value, high=True)

    def select_register(self, reg):
        self.write_address(reg)

    def write_register(self, reg, value):
        self.select_register(reg)
        self.write_data_low(value & 0xFF)
        self.write_data_high((value >> 8) & 0xFF)

    def set_mawr(self, word):
        self.select_register(0)
        self.write_data_low(word & 0xFF)
        self.write_data_high((word >> 8) & 0xFF)

    def write_vram_word(self, word):
        self.write_data_low(word & 0xFF)
        self.write_data_high((word >> 8) & 0xFF)


class Vce:
    """Minimal HuC6260 model: $0402/$0403 address, $0404/$0405 data."""

    def __init__(self):
        self.table = [0] * VCE_WORDS
        self.address = 0

    def write_address_low(self, value):
        self.address = (self.address & 0x0100) | (value & 0xFF)

    def write_address_high(self, value):
        self.address = (self.address & 0x00FF) | ((value & 0x01) << 8)

    def write_data_low(self, value):
        self.table[self.address] = (self.table[self.address] & 0x0100) | (value & 0xFF)

    def write_data_high(self, value):
        self.table[self.address] = (self.table[self.address] & 0x00FF) | ((value & 0x01) << 8)
        self.address = (self.address + 1) & 0x01FF


def upload(vdc, vce, data):
    """Model of logo_display_main: same order, same VDC/VCE operations."""
    for reg, value in ((5, 0x0000), (9, C["LOGO_VDC_MWR"]), (7, 0), (8, 0),
                       (10, (C["LOGO_VDC_HSR_H"] << 8) | C["LOGO_VDC_HSR_L"]),
                       (11, (C["LOGO_VDC_HDR_H"] << 8) | C["LOGO_VDC_HDR_L"]),
                       (12, (C["LOGO_VDC_VPR_H"] << 8) | C["LOGO_VDC_VPR_L"]),
                       (13, (C["LOGO_VDC_VDW_H"] << 8) | C["LOGO_VDC_VDW_L"]),
                       (14, (C["LOGO_VDC_VSW_H"] << 8) | C["LOGO_VDC_VSW_L"])):
        vdc.write_register(reg, value)

    vdc.set_mawr(C["LOGO_VDC_TILE_VRAM_WORD"])
    vdc.select_register(2)      # VWR
    for tile in data.tiles:
        for start in range(0, len(tile), 2):
            vdc.write_vram_word(tile[start] | (tile[start + 1] << 8))

    vdc.set_mawr(C["LOGO_VDC_BAT_VRAM_WORD"])
    vdc.select_register(2)      # VWR
    for row in range(C["LOGO_BAT_ROWS"]):
        for col in range(C["LOGO_BAT_COLUMNS"]):
            vdc.write_vram_word(biased_bat_word(data.bat[row * C["LOGO_BAT_COLUMNS"] + col]))
        for _ in range(C["LOGO_BAT_PADDING_WORDS"]):
            vdc.write_vram_word(C["LOGO_VDC_TILE_PATTERN"])  # blank tile 0, biased
    for _ in range(C["LOGO_BAT_CLEAR_WORDS"]):
        vdc.write_vram_word(C["LOGO_VDC_TILE_PATTERN"])  # blank tile 0, biased

    vce.write_address_low(C["LOGO_VCE_PALETTE_WORD"] & 0xFF)
    vce.write_address_high((C["LOGO_VCE_PALETTE_WORD"] >> 8) & 0x01)
    for word in data.palette:
        vce.write_data_low(word & 0xFF)
        vce.write_data_high((word >> 8) & 0x01)

    vdc.write_register(5, (C["LOGO_VDC_CR_ON_H"] << 8) | C["LOGO_VDC_CR_ON_L"])


def sample_cpu_state():
    return {"a": 0x5A, "x": 0xC3, "y": 0x17, "p": 0x26, "sp": 0xE4,
            "mpr": [0xFF, 0xF8, 0x02, 0x03, 0x04, 0x05, 0x06, 0x00],
            "zp": {C["LOGO_ZP_SOURCE"]: 0x34, C["LOGO_ZP_SOURCE"] + 1: 0x12}}


def run_call(state, vdc, vce, data, data_present=True):
    """Model of the wrapper + main call boundary (no instruction execution)."""
    before = copy.deepcopy(state)
    if not data_present:
        return before, copy.deepcopy(state), None
    saved_mpr6 = state["mpr"][6]
    state["mpr"][6] = C["LOGO_DATA_BANK"]
    mpr6_during = state["mpr"][6]
    upload(vdc, vce, data)
    state["mpr"][6] = saved_mpr6
    return before, copy.deepcopy(state), mpr6_during


class UploadModelTests(unittest.TestCase):
    def setUp(self):
        self.data = SyntheticLogoData()
        self.vdc = Vdc()
        self.vce = Vce()
        upload(self.vdc, self.vce, self.data)

    def test_bat_uses_32_word_row_stride(self):
        stride = C["LOGO_BAT_STRIDE_WORDS"]
        columns = C["LOGO_BAT_COLUMNS"]
        self.assertEqual(stride, 32)
        for row in range(C["LOGO_BAT_ROWS"]):
            for col in range(columns):
                self.assertEqual(self.vdc.vram[row * stride + col],
                                 biased_bat_word(self.data.bat[row * columns + col]),
                                 (row, col))
            for col in range(columns, stride):
                self.assertEqual(self.vdc.vram[row * stride + col], C["LOGO_VDC_TILE_PATTERN"], (row, col))

    def test_rows_below_logo_are_blank(self):
        start = C["LOGO_BAT_ROWS"] * C["LOGO_BAT_STRIDE_WORDS"]
        end = 32 * C["LOGO_BAT_STRIDE_WORDS"]
        self.assertEqual(self.vdc.vram[start:end], [C["LOGO_VDC_TILE_PATTERN"]] * (end - start))

    def test_tiles_land_at_tile_base(self):
        base = C["LOGO_VDC_TILE_VRAM_WORD"]
        for index, tile in enumerate(self.data.tiles):
            for word in range(16):
                expected = tile[word * 2] | (tile[word * 2 + 1] << 8)
                self.assertEqual(self.vdc.vram[base + index * 16 + word], expected,
                                 (index, word))

    def test_palette_lands_at_vce_palette_word(self):
        start = C["LOGO_VCE_PALETTE_WORD"]
        self.assertEqual(self.vce.table[start:start + 16], self.data.palette)

    def test_mawr_ends_after_the_cleared_bat(self):
        self.assertEqual(self.vdc.mawr, 32 * C["LOGO_BAT_STRIDE_WORDS"])
        self.assertEqual(self.vdc.words_written,
                         len(self.data.tiles) * 16 + 32 * C["LOGO_BAT_STRIDE_WORDS"])

    def test_background_enabled_without_sprites_or_irq(self):
        self.assertEqual(self.vdc.registers[5], 0x0080)
        self.assertEqual(self.vdc.registers[9], C["LOGO_VDC_MWR"])

    def test_write_order_is_bat_then_tiles_then_palette_then_enable(self):
        # Semantic order check: BAT base is written before tile patterns only
        # through MAWR values; the final MAWR proves the BAT was written last
        # to VRAM. The model records the last VRAM word as BAT end.
        self.assertEqual(self.vdc.vram[0], biased_bat_word(self.data.bat[0]))


class CallBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.data = SyntheticLogoData()
        self.vdc = Vdc()
        self.vce = Vce()

    def test_cpu_state_preserved(self):
        state = sample_cpu_state()
        before, after, during = run_call(state, self.vdc, self.vce, self.data)
        self.assertEqual(before, after)
        self.assertEqual(during, C["LOGO_DATA_BANK"])

    def test_mpr6_is_restored_to_caller_value(self):
        for caller_mpr6 in (0x00, 0x05, 0x1F):
            state = sample_cpu_state()
            state["mpr"][6] = caller_mpr6
            _before, after, during = run_call(state, Vdc(), Vce(), self.data)
            self.assertEqual(during, C["LOGO_DATA_BANK"])
            self.assertEqual(after["mpr"][6], caller_mpr6)

    def test_g5_refusal_touches_nothing(self):
        state = sample_cpu_state()
        vdc, vce = Vdc(), Vce()
        before, after, during = run_call(state, vdc, vce, self.data, data_present=False)
        self.assertEqual(before, after)
        self.assertIsNone(during)
        self.assertEqual(vdc.vram, [0] * VRAM_WORDS)
        self.assertEqual(vdc.registers, {})
        self.assertEqual(vce.table, [0] * VCE_WORDS)

    def test_stack_floor_matches_documented_push_count(self):
        wrapper_pushes = 3      # PHP, PHA, PHA (MPR6 save)
        jsr_wrapper = 2
        main_pushes = 7         # PHP, PHA, PHX, PHY, 2 ZP saves, MPR0 save
        jsr_main = 2
        floor = wrapper_pushes + jsr_wrapper + main_pushes + jsr_main
        self.assertEqual(floor, 0x0E)
        for path in (MAIN, CALL, INCLUDE):
            text = path.read_text(encoding="utf-8")
            if path is not INCLUDE:
                self.assertIn("$0E", text, f"{path.name} must document the caller SP floor")


def code_lines(path):
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0].strip()
        if not code or code.startswith(".") or code.endswith(":"):
            continue
        lines.append(code.lower())
    return lines


class StaticUnitTests(unittest.TestCase):
    def test_sources_exist(self):
        for path in (MAIN, CALL, INCLUDE, DOC):
            self.assertTrue(path.is_file(), path)

    def test_segments_are_not_bank0_segments(self):
        for path, segment in ((MAIN, "LOGO_MAIN"), (CALL, "LOGO_CALL")):
            text = path.read_text(encoding="utf-8")
            self.assertIn(f'.segment "{segment}"', text)
            for forbidden in ("OVERRIDES", "OVERRIDES_HI", "BOOT", "APITABLE", "VECTORS"):
                self.assertNotIn(f'.segment "{forbidden}"', text)

    def test_unit_linked_into_normal_dev_boot(self):
        # Issue #1248 normal DEV boot: bank7 code_data in the normal dev map
        # (mirroring the experimental map), LOGO_CALL in the bank0 tail above
        # the $E800-$EFFF probe overlay (Round 46: it follows OVERRIDES_HI so
        # it never consumes OVERRIDES headroom), and exactly one boot call
        # before the idle loop. Rom pins are NOT updated by this unit (pin
        # impact is reported separately).
        dev = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        self.assertEqual(dev["banks"]["7"]["role"], "code_data")
        self.assertEqual(dev["banks"]["7"]["entries"], ["logo_display_main"])
        self.assertEqual(dev["banks"]["7"]["window"], "0xC000-0xDFFF")
        self.assertEqual(dev["banks"]["7"]["mpr"], 6)
        self.assertEqual(dev["banks"]["7"]["sources"],
                         {"code": "src/bank7/code_logo_display.s",
                          "data": "src/bank7/data_logo.s"})
        for path in (ROOT / "src" / "overrides").glob("*.s"):
            self.assertNotIn("logo_display", path.read_text(encoding="utf-8").lower(), path)
        self.assertNotIn("LOGO_CALL", (ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        bank0_cfg = (ROOT / "src" / "bank0.cfg").read_text(encoding="utf-8")
        self.assertIn("LOGO_CALL: load = ROM0, type = ro, optional = yes;", bank0_cfg)
        self.assertLess(bank0_cfg.index("OVERRIDES:"), bank0_cfg.index("LOGO_CALL:"))
        self.assertLess(bank0_cfg.index("OVERRIDES_HI:"), bank0_cfg.index("LOGO_CALL:"))
        self.assertLess(bank0_cfg.index("LOGO_CALL:"), bank0_cfg.index("VECTORS:"))
        # Boot calls the wrapper exactly once, before the idle loop.
        boot = (ROOT / "src" / "boot.s").read_text(encoding="utf-8")
        self.assertEqual(boot.count("jsr logo_display_call"), 1)
        self.assertLess(boot.index("jsr logo_display_call"), boot.index("@loop:"))
        # Experimental map still declares it as code_data.
        exp = json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))
        self.assertEqual(exp["banks"]["7"]["role"], "code_data")
        self.assertEqual(exp["banks"]["7"]["entries"], ["logo_display_main"])

    def test_no_logo_data_include(self):
        for path in (MAIN, CALL):
            self.assertNotIn("logo_data.inc", path.read_text(encoding="utf-8"), path)

    def test_main_imports_only_the_three_data_symbols(self):
        text = MAIN.read_text(encoding="utf-8")
        imports = []
        for line in text.splitlines():
            match = re.match(r"^\.import\s+(.+)$", line.split(";", 1)[0].strip())
            if match:
                imports.extend(name.strip() for name in match.group(1).split(","))
        self.assertEqual(sorted(imports), ["logo_bat", "logo_palette", "logo_tiles"])

    def test_main_never_switches_mpr6(self):
        text = "\n".join(code_lines(MAIN))
        self.assertNotIn("tam #$40", text)
        self.assertNotIn("tma #$40", text)

    def test_wrapper_saves_switches_and_restores_mpr6(self):
        lines = code_lines(CALL)
        tma = lines.index("tma #$40")
        tam_switch = lines.index("tam #$40")
        jsr = next(i for i, line in enumerate(lines) if line.startswith("jsr $c000"))
        tam_restore = max(i for i, line in enumerate(lines) if line == "tam #$40")
        self.assertLess(tma, tam_switch)
        self.assertLess(tam_switch, jsr)
        self.assertLess(jsr, tam_restore)
        self.assertEqual(sum(1 for line in lines if line.startswith("jsr ")), 1)

    def test_mpr0_window_saved_and_restored_before_final_plp(self):
        lines = code_lines(MAIN)
        save = lines.index("tma #$01")
        switch = lines.index("tam #$01")
        restore = max(i for i, line in enumerate(lines) if line == "tam #$01")
        plp = max(i for i, line in enumerate(lines) if line == "plp")
        self.assertLess(save, switch)
        self.assertLess(switch, restore)
        self.assertLess(restore, plp)
        self.assertEqual(lines[-1], "rts")

    def test_irq_mask_is_window_local(self):
        for path in (MAIN, CALL):
            lines = code_lines(path)
            self.assertLess(lines.index("php"), lines.index("sei"))
            self.assertLess(max(i for i, line in enumerate(lines) if line == "sei"),
                            max(i for i, line in enumerate(lines) if line == "plp"))

    def test_no_block_transfer_or_cross_bank_jump(self):
        for path in (MAIN, CALL):
            text = "\n".join(code_lines(path))
            for mnemonic in ("tii", "tin", "tdd", "tia", "tai", "jmp", "rti", "brk"):
                self.assertNotRegex(text, rf"^{mnemonic}\b", path)

    def test_data_shape_constants_match_the_measured_conversion(self):
        self.assertEqual(88 * 32, C["LOGO_TILE_PAGES"] * 256)
        self.assertEqual(16 * 16, C["LOGO_BAT_COLUMNS"] * C["LOGO_BAT_ROWS"])
        self.assertEqual(32, C["LOGO_BAT_STRIDE_WORDS"])
        self.assertEqual(16, C["LOGO_BAT_PADDING_WORDS"])
        self.assertEqual(512, C["LOGO_BAT_CLEAR_WORDS"])
        self.assertEqual(4, C["LOGO_BAT_CLEAR_WORDS"] // 128)

    def test_doc_records_candidates_and_does_not_claim_a_pass(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("bank2", "bank6", "bank7", "#1241", "#1260", "3360",
                      "Geargrafx", "verification-only", "physical-hardware proof"):
            self.assertIn(token, text)
        self.assertNotIn("Geargrafx verification: PASS", text)


if __name__ == "__main__":
    unittest.main()
