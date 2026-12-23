"""Issue #1248: bank7 placement tests for the logo display unit.

MODEL-ONLY / STATIC: no Geargrafx run here. These tests pin the bank7
code+data layout (src/bank7.cfg, src/bank7/code_logo_display.s,
src/bank7/data_logo.s) against the merged #1247 conversion data, and re-check
the assembly-level contracts the host model in test_1248_logo_display.py cannot
see (BAT padding word count, VDC port use, mnemonic set, write targets).

ABI UNVERIFIED, DEV ONLY, release_eligible false. No reference BIOS code is
used or copied. `./rom/` is never accessed.
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "tools"))

from environment import executable, requires_cc65  # noqa: E402
from test_1248_logo_display import C, Vdc, Vce, biased_bat_word, upload  # noqa: E402

MAIN = ROOT / "src" / "bank7" / "code_logo_display.s"
CALL = ROOT / "src" / "display" / "logo_display_call.s"
INCLUDE = ROOT / "src" / "display" / "logo_display.inc"
BANK7_CFG = ROOT / "src" / "bank7.cfg"
DATA_SOURCE = ROOT / "src" / "bank7" / "data_logo.s"
DATA_INC = ROOT / "src" / "branding" / "logo_data.inc"
DOC = ROOT / "docs" / "1248-logo-display.md"
LEGACY_MAIN = ROOT / "src" / "display" / "logo_display_main.s"

# Mnemonics already used by the project on the HuC6280 core (subset check).
KNOWN_MNEMONICS = frozenset("""
adc and asl bcc bcs beq bit bmi bne bpl bra brk bvc bvs cla clc cld cli clv cmp
cpx cpy dec dex dey eor inc inx iny jmp jsr lda ldx ldy lsr nop ora pha php phx
phy pla plp plx ply rol ror rti rts sbc sec sed sei sta st0 st1 st2 stx sty stz
tax tay tsx txa txs tya bsr tam tma
""".split())


def code_lines(path):
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0].strip()
        if not code or code.startswith(".") or code.endswith(":"):
            continue
        lines.append(code.lower())
    return lines


def mnemonics(path):
    return {line.split()[0] for line in code_lines(path)}


def macro_names():
    text = INCLUDE.read_text(encoding="utf-8")
    return {m.group(1).lower() for m in re.finditer(r"^\.macro\s+(\w+)", text, re.M)}


def parse_values(text, label, directive):
    """Read one labelled run of `.word`/`.byte` values from logo_data.inc."""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.split(";", 1)[0].strip() != f"{label}:":
            continue
        values = []
        for following in lines[index + 1:]:
            code = following.split(";", 1)[0].strip()
            if not code:
                continue
            match = re.match(rf"^{directive}\s+(.+)$", code)
            if not match:
                break
            values.extend(int(token.strip().replace("$", "0x"), 16)
                          for token in match.group(1).split(","))
        return values
    raise AssertionError(f"{label}: {directive} run not found")


class RealLogoData:
    """The merged #1247 conversion output, in the host model's shape."""

    def __init__(self):
        text = DATA_INC.read_text(encoding="utf-8")
        self.palette = parse_values(text, "logo_palette", ".word")
        raw_tiles = parse_values(text, "logo_tiles", ".byte")
        self.bat = parse_values(text, "logo_bat", ".word")
        self.tiles = [bytes(raw_tiles[i:i + 32]) for i in range(0, len(raw_tiles), 32)]
        self.raw_tile_bytes = raw_tiles


class Bank7DataUnitTests(unittest.TestCase):
    def setUp(self):
        self.data = RealLogoData()

    def test_merged_conversion_data_has_the_measured_shape(self):
        self.assertEqual(len(self.data.tiles), 88)
        self.assertEqual(len(self.data.raw_tile_bytes), 2816)
        self.assertEqual(len(self.data.bat), 256)
        self.assertEqual(len(self.data.palette), 16)
        self.assertEqual(2816 + 512 + 32, 3360)
        self.assertLess(max(self.data.bat), 88, "BAT pattern index must be a real tile")
        self.assertEqual(C["LOGO_BAT_COLUMNS"] * C["LOGO_BAT_ROWS"], len(self.data.bat))

    def test_real_data_uploads_to_the_documented_vram_and_vce_addresses(self):
        vdc, vce = Vdc(), Vce()
        upload(vdc, vce, self.data)
        base = C["LOGO_VDC_TILE_VRAM_WORD"]
        for index, tile in enumerate(self.data.tiles):
            for word in range(16):
                expected = tile[word * 2] | (tile[word * 2 + 1] << 8)
                self.assertEqual(vdc.vram[base + index * 16 + word], expected,
                                 (index, word))
        stride = C["LOGO_BAT_STRIDE_WORDS"]
        for row in range(C["LOGO_BAT_ROWS"]):
            for col in range(C["LOGO_BAT_COLUMNS"]):
                self.assertEqual(vdc.vram[row * stride + col],
                                 biased_bat_word(self.data.bat[row * C["LOGO_BAT_COLUMNS"] + col]),
                                 (row, col))
        start = C["LOGO_VCE_PALETTE_WORD"]
        self.assertEqual(vce.table[start:start + 16], self.data.palette)
        self.assertEqual(vdc.mawr, 32 * stride)

    def test_bank7_layout_fits_and_keeps_main_reserved(self):
        self.assertGreater(C["LOGO_DATA_BASE"], C["LOGO_MAIN_ENTRY"])
        self.assertGreaterEqual(C["LOGO_DATA_BASE"] - C["LOGO_MAIN_ENTRY"], 0x1000)
        self.assertLessEqual(C["LOGO_DATA_BASE"] + 3360, 0xE000)
        self.assertEqual(C["LOGO_DATA_BANK"], 7)

    def test_bank7_cfg_is_single_output_identity_mapped_code_data(self):
        # R2: single MEMORY, single output (%O), identity-mapped window $C000-$DFFF.
        # Both LOGO_MAIN and LOGO_DATA in the same ROM7 memory; no split output /
        # no second file / no load!=run.
        text = BANK7_CFG.read_text(encoding="utf-8")
        self.assertRegex(text, r"ROM7:\s*start = \$C000,\s*size = \$2000,\s*file = %O")
        self.assertRegex(text, r"LOGO_MAIN:\s*load = ROM7,\s*type = ro,\s*start = \$C000")
        self.assertRegex(text, r"LOGO_DATA:\s*load = ROM7,\s*type = ro,\s*start = \$D000")
        self.assertNotIn("LOGO_CALL", text)
        self.assertNotIn("file =", text.replace("file = %O", ""))  # no other output file
        self.assertNotIn("load =", text.replace("load = ROM7", ""))  # no other memory
        for line in text.splitlines():
            if line.lstrip().startswith("LOGO_"):
                self.assertNotIn("run", line.lower(), line)  # no load!=run dir(args)

    def test_data_source_is_data_only(self):
        text = DATA_SOURCE.read_text(encoding="utf-8")
        self.assertIn('.include "../branding/logo_data.inc"', text)
        self.assertIn('.segment "LOGO_DATA"', text)
        exports = re.findall(r"^\.export\s+(.+)$", text, re.M)
        self.assertEqual(len(exports), 1)
        self.assertEqual(sorted(name.strip() for name in exports[0].split(",")),
                         ["logo_bat", "logo_palette", "logo_tiles"])
        for line in code_lines(DATA_SOURCE):
            self.fail(f"data-only source contains executable line: {line!r}")

    def test_code_source_is_compliant_code_data_layout(self):
        # Code lives at src/bank7/code_logo_display.s (code_<name>.s, same bank dir).
        self.assertTrue(MAIN.is_file(), MAIN)
        self.assertFalse(LEGACY_MAIN.exists(), "legacy src/display/logo_display_main.s should be moved")
        text = MAIN.read_text(encoding="utf-8")
        self.assertIn('.segment "LOGO_MAIN"', text)
        self.assertIn('.export logo_display_main', text)
        self.assertIn('.include "../display/logo_display.inc"', text)
        imports = []
        for line in text.splitlines():
            m = re.match(r"^\.import\s+(.+)$", line.split(";", 1)[0].strip())
            if m:
                imports.extend(name.strip() for name in m.group(1).split(","))
        self.assertEqual(sorted(imports), ["logo_bat", "logo_palette", "logo_tiles"])

    def test_bank7_declared_in_both_maps_not_an_api_slot(self):
        # Issue #1248 normal DEV boot: bank7 code_data is declared in the
        # normal dev map identically to the experimental map, but no API
        # slot targets it in either map. Rom pins are unchanged by this unit.
        dev = json.loads((ROOT / "spec" / "multibank_map_dev.json").read_text(encoding="utf-8"))
        exp = json.loads((ROOT / "spec" / "multibank_map.json").read_text(encoding="utf-8"))
        self.assertEqual(dev["banks"]["7"], exp["banks"]["7"])
        for slot, spec in dev["slots"].items():
            self.assertNotEqual(spec["bank"], 7, ("dev", slot))

        bank7 = exp["banks"]["7"]
        self.assertEqual(bank7["role"], "code_data")
        self.assertEqual(bank7["window"], "0xC000-0xDFFF")
        self.assertEqual(bank7["mpr"], 6)
        self.assertEqual(bank7["sources"]["code"], "src/bank7/code_logo_display.s")
        self.assertEqual(bank7["sources"]["data"], "src/bank7/data_logo.s")
        self.assertEqual(bank7["entries"], ["logo_display_main"])
        for slot, spec in exp["slots"].items():
            self.assertNotEqual(spec["bank"], 7, ("exp slot targets bank7", slot))
            self.assertNotEqual(spec.get("dispatcher"), "bank7")
            self.assertNotEqual(spec.get("body"), "bank7")
        self.assertNotIn("bank7", (ROOT / "spec" / "rom_pins.json").read_text(encoding="utf-8"))
        bank0_cfg = (ROOT / "src" / "bank0.cfg").read_text(encoding="utf-8")
        self.assertIn("LOGO_CALL:", bank0_cfg)

    def test_bank0_logo_call_outside_probe_overlay_no_overrides_hi_change(self):
        bank0 = (ROOT / "src" / "bank0.cfg").read_text(encoding="utf-8")
        # LOGO_CALL floats after OVERRIDES_HI (above $E800-$EFFF probe overlay)
        # so it does not consume OVERRIDES headroom or the diagnostic-tail gap;
        # OVERRIDES_HI placement is unchanged.
        self.assertLess(bank0.index("OVERRIDES_HI:"), bank0.index("LOGO_CALL:"))
        self.assertLess(bank0.index("BOOT:"), bank0.index("OVERRIDES_HI:"))
        self.assertIn("OVERRIDES_HI: load = ROM0, type = ro, optional = yes, start = $FF7A;", bank0)
        # Scope the scan to code: a comment that merely mentions the bank7 logo
        # unit is not a placement regression, but any real logo reference in an
        # override body (include, segment, symbol, call) still fails here.
        for path in (ROOT / "src" / "overrides").glob("*.s"):
            code = "\n".join(line.split(";", 1)[0]
                             for line in path.read_text(encoding="utf-8").splitlines())
            self.assertNotIn("logo", code.lower(), path)
        doc = DOC.read_text(encoding="utf-8")
        for token in ("213", "140", "21"):
            self.assertIn(token, doc)


class LinkedScaffoldTests(unittest.TestCase):
    @requires_cc65
    def test_sources_assemble_and_fit_bank7_and_bank0_limits(self):
        ca65, ld65 = executable("ca65"), executable("ld65")
        data = RealLogoData()
        with tempfile.TemporaryDirectory(prefix="logo-bank7-") as tmp:
            tmp = Path(tmp)
            objects = {}
            for name, source in (("main", MAIN), ("call", CALL), ("data", DATA_SOURCE)):
                obj = tmp / f"{name}.o"
                subprocess.run([ca65, "-o", str(obj), str(source)], cwd=ROOT,
                               check=True, capture_output=True, text=True)
                objects[name] = obj

            both_cfg = tmp / "bank7_both.cfg"
            both_cfg.write_text(
                "MEMORY {\n"
                "    ROM7: start = $C000, size = $2000, file = %O, fill = yes, fillval = $FF;\n"
                "}\n"
                "SEGMENTS {\n"
                "    LOGO_MAIN: load = ROM7, type = ro, start = $C000;\n"
                "    LOGO_DATA: load = ROM7, type = ro, start = $D000;\n"
                "}\n", encoding="utf-8")
            bank7_bin, bank7_map = tmp / "bank7.bin", tmp / "bank7.map"
            subprocess.run([ld65, "-C", str(both_cfg), "-o", str(bank7_bin),
                            "-m", str(bank7_map), str(objects["main"]),
                            str(objects["data"])],
                           cwd=ROOT, check=True, capture_output=True, text=True)
            image = bank7_bin.read_bytes()
            self.assertEqual(len(image), 0x2000)
            segments = {}
            for line in bank7_map.read_text(encoding="utf-8").splitlines():
                fields = line.split()
                if (len(fields) == 5 and fields[0] in ("LOGO_MAIN", "LOGO_DATA")
                        and re.fullmatch(r"[0-9A-Fa-f]{6}", fields[1])):
                    segments[fields[0]] = (int(fields[1], 16), int(fields[2], 16))
            self.assertEqual(segments["LOGO_MAIN"][0], C["LOGO_MAIN_ENTRY"])
            self.assertEqual(segments["LOGO_DATA"][0], C["LOGO_DATA_BASE"])
            self.assertLess(segments["LOGO_MAIN"][1], segments["LOGO_DATA"][0])
            self.assertEqual(segments["LOGO_DATA"][1], C["LOGO_DATA_BASE"] + 3360 - 1)
            main_start, main_end = segments["LOGO_MAIN"]
            data_start, data_end = segments["LOGO_DATA"]
            self.assertEqual((main_start, main_end), (0xC000, 0xC0F7))
            self.assertEqual((data_start, data_end), (0xD000, 0xDD1F))
            main_size = main_end - main_start + 1
            data_size = data_end - data_start + 1
            self.assertEqual(main_size, 248)
            self.assertEqual(data_size, 3360)
            self.assertEqual(main_size + data_size, 3608)
            # The 3608 B figure includes code; the gap is reserved, not free.
            self.assertEqual(data_start - main_end - 1, 0xF08)
            self.assertEqual(0xE000 - data_end - 1, 0x2E0)
            self.assertEqual(0x2000 - (main_size + data_size), 4584)
            offset = C["LOGO_DATA_BASE"] - 0xC000
            self.assertEqual(image[offset:offset + 2],
                             bytes((data.palette[0] & 0xFF, data.palette[0] >> 8)))

            call_cfg = tmp / "call.cfg"
            call_cfg.write_text(
                "MEMORY { ROM0: start = $E000, size = $2000, file = %O, fill = yes, fillval = $FF; }\n"
                "SEGMENTS { LOGO_CALL: load = ROM0, type = ro, start = $E000; }\n",
                encoding="utf-8")
            call_map = tmp / "call.map"
            subprocess.run([ld65, "-C", str(call_cfg), "-o", str(tmp / "call.bin"),
                            "-m", str(call_map), str(objects["call"])],
                           cwd=ROOT, check=True, capture_output=True, text=True)
            for line in call_map.read_text(encoding="utf-8").splitlines():
                fields = line.split()
                if (len(fields) == 5 and fields[0] == "LOGO_CALL"
                        and re.fullmatch(r"[0-9A-Fa-f]{6}", fields[1])):
                    wrapper_size = int(fields[3], 16)
                    break
            else:
                self.fail("LOGO_CALL segment missing from the link map")
            # 140 B is bank0's recorded headroom when unmerged #1260 lands.
            self.assertLessEqual(wrapper_size, 140)
            self.assertEqual(wrapper_size, 0x13)


class AssemblyContractTests(unittest.TestCase):
    def test_vdc_ports_use_cpu_instructions_not_shadowing_macros(self):
        # ST0/ST1/ST2 are HuC6280 instructions. Defining project macros with
        # those names is an assembly error, so the include must not do it.
        self.assertEqual(macro_names() & {"st0", "st1", "st2"}, set())
        for path in (MAIN, CALL):
            unknown = mnemonics(path) - KNOWN_MNEMONICS
            self.assertEqual(unknown, set(), path)

    def test_bat_padding_writes_exactly_sixteen_words_per_row(self):
        text = MAIN.read_text(encoding="utf-8")
        self.assertIn("ldy #LOGO_BAT_PADDING_WORDS\n", text)
        self.assertNotIn("LOGO_BAT_PADDING_WORDS*2", text)
        words_per_row = C["LOGO_BAT_COLUMNS"] + C["LOGO_BAT_PADDING_WORDS"]
        self.assertEqual(words_per_row, C["LOGO_BAT_STRIDE_WORDS"])
        self.assertEqual(C["LOGO_BAT_ROWS"] * words_per_row
                         + C["LOGO_BAT_CLEAR_WORDS"], 32 * 32)
        self.assertIn("ldx #LOGO_BAT_CLEAR_WORDS / 128", text)

    def test_g5_flag_defaults_present_and_guards_all_hardware_access(self):
        self.assertEqual(C["LOGO_DATA_PRESENT"], 1)
        self.assertNotEqual(C["LOGO_DATA_BANK"], 0)
        for path in (MAIN, CALL):
            self.assertIn(".if LOGO_DATA_PRESENT", path.read_text(encoding="utf-8"))
        main_lines = MAIN.read_text(encoding="utf-8").splitlines()
        guard = next(i for i, line in enumerate(main_lines)
                     if line.strip() == ".if LOGO_DATA_PRESENT")
        first_hw = next(i for i, line in enumerate(main_lines)
                        if line.strip().startswith(("st0 ", "tam #$01")))
        self.assertLess(guard, first_hw)

    def test_mpr6_switch_is_bracketed_by_sei_and_restore(self):
        # Exactly two MPR6 writes: switch after SEI, restore after the bank7
        # call and before the final PLP. The bank7 code never switches MPR6.
        lines = code_lines(CALL)
        sei = lines.index("sei")
        switches = [i for i, line in enumerate(lines) if line == "tam #$40"]
        self.assertEqual(len(switches), 2, lines)
        switch, restore = switches
        jsr = lines.index("jsr $c000")
        plp = lines.index("plp")
        self.assertLess(sei, switch)
        self.assertLess(switch, jsr)
        self.assertLess(jsr, restore)
        self.assertLess(restore, plp)
        self.assertNotIn("tam #$40", code_lines(MAIN))
        # The design record carries the NMI headroom and the #1266 dependency.
        doc = DOC.read_text(encoding="utf-8")
        for token in ("#1266", "$11", "NMI", "IRQ"):
            self.assertIn(token, doc)

    @requires_cc65
    def test_g5_override_assembles_to_plain_rts_without_data_imports(self):
        # The documented G5 mechanism is -D LOGO_DATA_PRESENT=0. It must really
        # override the include default and remove both the hardware access and
        # the logo-data imports (G5 has no logo data bank to satisfy them).
        ca65, ld65 = executable("ca65"), executable("ld65")
        with tempfile.TemporaryDirectory(prefix="logo-g5-") as tmp:
            tmp = Path(tmp)
            for name, source, segment, start in (
                    ("main", MAIN, "LOGO_MAIN", 0xC000),
                    ("call", CALL, "LOGO_CALL", 0xE000)):
                obj = tmp / f"{name}.o"
                subprocess.run([ca65, "-D", "LOGO_DATA_PRESENT=0", "-o", str(obj), str(source)],
                               cwd=ROOT, check=True, capture_output=True, text=True)
                cfg = tmp / f"{name}.cfg"
                cfg.write_text(
                    "MEMORY { ROM: start = $%04X, size = $2000, file = %%O, "
                    "fill = yes, fillval = $FF; }\n"
                    "SEGMENTS { %s: load = ROM, type = ro, start = $%04X; }\n"
                    % (start, segment, start), encoding="utf-8")
                image, link_map = tmp / f"{name}.bin", tmp / f"{name}.map"
                subprocess.run([ld65, "-C", str(cfg), "-o", str(image),
                                "-m", str(link_map), str(obj)],
                               cwd=ROOT, check=True, capture_output=True, text=True)
                fields = next(line.split() for line in link_map.read_text(encoding="utf-8").splitlines()
                              if len(line.split()) == 5 and line.split()[0] == segment
                              and re.fullmatch(r"[0-9A-Fa-f]{6}", line.split()[1]))
                self.assertEqual(int(fields[3], 16), 1, (name, fields))
                self.assertEqual(image.read_bytes()[0], 0x60, name)  # RTS only
                map_text = link_map.read_text(encoding="utf-8")
                for symbol in ("logo_tiles", "logo_bat", "logo_palette"):
                    self.assertNotIn(symbol, map_text, name)

    def test_safe_return_and_write_targets(self):
        lines = code_lines(MAIN)
        self.assertEqual(lines[-1], "rts")
        for forbidden in ("jmp", "rti", "brk"):
            self.assertFalse(any(line.startswith(forbidden) for line in lines), forbidden)
        writes = re.findall(r"\b(?:sta|stz)\s+(\S+)", "\n".join(lines))
        allowed = {"a:$0002", "a:$0003", "$0402", "$0403", "$0404", "$0405",
                   "LOGO_ZP_SOURCE", "LOGO_ZP_SOURCE+1"}
        self.assertEqual(set(writes) - {w.lower() for w in allowed}, set())
        call_lines = code_lines(CALL)
        self.assertEqual([line for line in call_lines if line.startswith("jsr ")],
                         ["jsr $c000"])

    def test_doc_records_bank7_verdict_and_1263_dependency(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("bank7", "#1267", "data_only", "#1241", "#1260", "3360",
                      "Geargrafx", "verification-only", "Not enabled in normal DEV boot"):
            self.assertIn(token, text)
        self.assertNotIn("Geargrafx verification: PASS", text)


if __name__ == "__main__":
    unittest.main()
