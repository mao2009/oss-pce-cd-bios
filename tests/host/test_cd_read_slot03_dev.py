"""MODEL-ONLY host checks of the DEV CD_READ ($03) contract (Issue #12, Round 44).

Not the System Card ABI. The project-defined contract is docs/03-cd-read-contract.md:
mode 0 copies _ax bytes from an absolute-LBA sector to local RAM _bx; mode 3 transfers
_al sectors to MPR3 bank _bl; every other mode fails closed with error 9 and no bus
access. The assembled bank0 wrapper + bank2 engine are executed by
tests/integration/geargrafx_dev_cdread.py on the pinned Geargrafx core; this file
checks the Python model and static source/map properties only and does not assemble
or run anything.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WRAPPER = ROOT / "src" / "overrides" / "slot_03.s"
ENGINE = ROOT / "src" / "bank2" / "code_cd_read.s"
DATA = ROOT / "src" / "bank2" / "data_cd_read.s"
BANK2_CFG = ROOT / "src" / "bank2.cfg"
DEV_MAP = ROOT / "spec" / "multibank_map_dev.json"
LEDGER = ROOT / "spec" / "dev_implementations.json"
CONTRACT_DOC = ROOT / "docs" / "03-cd-read-contract.md"

ERR_OK = 0
ERR_BAD = 9
WORK_RAM_START = 0x2000
WORK_RAM_END = 0x4000
STACK_PAGE = 0x2100
ZP_SCRATCH_END = 0x201C
MPR3_WINDOW = 0x6000
SECTOR = 2048
ENGINE_BANK = 2


def plan(dh, al, ah, bl, bh, cl, ch, dl):
    """Mirror the argument validation of src/bank2/code_cd_read.s.

    Returns a dict with error, bus (whether the CD bus would be touched), sectors,
    store (destination bytes), dest (destination start) and lba.
    """
    lba = (cl << 16) | (ch << 8) | dl
    result = {"error": ERR_OK, "bus": False, "sectors": 0, "store": 0,
              "dest": None, "lba": lba, "bank": None}
    if lba >= 0x200000:
        return dict(result, error=ERR_BAD)
    if dh == 0:
        ax = al | (ah << 8)
        if ax == 0:
            return result                      # no-op success, no bus access
        # _bx is _bl:_bh: the destination low byte is $20FA (_bl), not _al.
        bx = (bh << 8) | bl
        if bh < 0x22:
            return dict(result, error=ERR_BAD)
        if bx + ax > WORK_RAM_END:
            return dict(result, error=ERR_BAD)
        sectors = (ax + 2047) // 2048
        return dict(result, error=ERR_OK, bus=True, sectors=sectors,
                    store=ax, dest=bx)
    if dh == 3:
        if al == 0 or al > 4:
            return dict(result, error=ERR_BAD)
        if bl in (0x00, ENGINE_BANK, 0xF8, 0xFF):
            return dict(result, error=ERR_BAD)
        return dict(result, error=ERR_OK, bus=True, sectors=al,
                    store=al * SECTOR, dest=MPR3_WINDOW, bank=bl)
    return dict(result, error=ERR_BAD)


class ModeModelTests(unittest.TestCase):
    UNSUPPORTED = (1, 2, 4, 5, 6, 0x7F, 0xFE, 0xFF)

    def test_unsupported_modes_fail_closed_without_bus(self):
        for mode in self.UNSUPPORTED:
            with self.subTest(mode=hex(mode)):
                got = plan(mode, 1, 0, 0, 0x22, 0, 0, 5)
                self.assertEqual(got["error"], ERR_BAD)
                self.assertFalse(got["bus"])
                self.assertEqual(got["store"], 0)
                self.assertIsNone(got["dest"])

    def test_mode0_zero_bytes_is_noop_success(self):
        got = plan(0, 0, 0, 0, 0x22, 0, 0, 5)
        self.assertEqual(got["error"], ERR_OK)
        self.assertFalse(got["bus"])
        self.assertEqual(got["store"], 0)

    def test_mode0_max_at_lowest_destination(self):
        # destination $2200, 2048*4 bytes transferred, $1E00 stored
        got = plan(0, 0x00, 0x1E, 0, 0x22, 0, 0, 5)
        self.assertEqual(got["error"], ERR_OK)
        self.assertEqual(got["dest"], 0x2200)
        self.assertEqual(got["store"], 0x1E00)
        self.assertEqual(got["sectors"], 4)
        got = plan(0, 0x01, 0x1E, 0, 0x22, 0, 0, 5)
        self.assertEqual(got["error"], ERR_BAD)          # one byte past $4000

    def test_mode0_destination_guards(self):
        for bh in (0x00, 0x20, 0x21):
            with self.subTest(bh=hex(bh)):
                self.assertEqual(plan(0, 1, 0, 0, bh, 0, 0, 5)["error"], ERR_BAD)
        # destination low byte comes from _bl, not _al
        self.assertEqual(plan(0, 0, 1, 0x00, 0x22, 0, 0, 5)["dest"], 0x2200)
        self.assertEqual(plan(0, 0, 1, 0xFF, 0x22, 0, 0, 5)["dest"], 0x22FF)

    def test_mode0_sector_count_is_ceiling(self):
        for ax, sectors in ((1, 1), (2047, 1), (2048, 1), (2049, 2), (4096, 2),
                            (4097, 3), (6144, 3), (6145, 4)):
            with self.subTest(ax=ax):
                got = plan(0, ax & 0xFF, ax >> 8, 0, 0x22, 0, 0, 5)
                self.assertEqual(got["sectors"], sectors)

    def test_mode3_accepts_one_to_four_sectors_in_a_safe_bank(self):
        for al in (1, 2, 3, 4):
            with self.subTest(al=al):
                got = plan(3, al, 0, 3, 0, 0, 0, 5)
                self.assertEqual(got["error"], ERR_OK)
                self.assertEqual(got["dest"], MPR3_WINDOW)
                self.assertEqual(got["store"], al * SECTOR)
                self.assertEqual(got["bank"], 3)

    def test_mode3_rejects_bad_counts_and_aliasing_banks(self):
        for al in (0, 5, 0xFF):
            with self.subTest(al=al):
                self.assertEqual(plan(3, al, 0, 3, 0, 0, 0, 5)["error"], ERR_BAD)
        for bl in (0x00, ENGINE_BANK, 0xF8, 0xFF):
            with self.subTest(bl=hex(bl)):
                self.assertEqual(plan(3, 1, 0, bl, 0, 0, 0, 5)["error"], ERR_BAD)

    def test_mode3_ignores_bx(self):
        a = plan(3, 1, 0, 3, 0x11, 0, 0, 5)
        b = plan(3, 1, 0, 3, 0xEE, 0, 0, 5)
        self.assertEqual(a, b)

    def test_lba_must_fit_21_bits(self):
        self.assertEqual(plan(0, 1, 0, 0, 0x22, 0x1F, 0xFF, 0xFF)["error"], ERR_OK)
        self.assertEqual(plan(0, 1, 0, 0, 0x22, 0x20, 0x00, 0x00)["error"], ERR_BAD)
        self.assertEqual(plan(3, 1, 0, 3, 0, 0x20, 0x00, 0x01)["error"], ERR_BAD)

    def test_lba_is_cl_ch_dl_high_middle_low(self):
        got = plan(0, 1, 0, 0, 0x22, 0x12, 0x34, 0x56)
        self.assertEqual(got["lba"], 0x123456)


def _code_lines(path):
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        code = line.split(";", 1)[0].strip()
        if not code or code.startswith(".") or code.endswith(":"):
            continue
        lines.append(code)
    return lines


class StaticSourceTests(unittest.TestCase):
    def test_wrapper_switches_and_restores_mpr6_only(self):
        code = _code_lines(WRAPPER)
        text = WRAPPER.read_text(encoding="utf-8")
        self.assertIn("tma #$40", code)
        self.assertEqual(sum(1 for c in code if c == "tam #$40"), 3)  # switch + two return paths
        self.assertNotIn("tam #$80", code)                            # MPR7 never changed
        self.assertNotIn("tma #$80", code)
        self.assertIn("jsr CD_READ_ENTRY", code)
        self.assertIn("sei", code)
        self.assertIn("plp", code)
        self.assertRegex(text, r"CD_READ_MAGIC\s*=\s*\$C35A")

    def test_engine_masks_irqs_and_restores_mpr0_mpr3(self):
        code = _code_lines(ENGINE)
        self.assertIn("sei", code)
        self.assertIn("tam #$01", code)
        self.assertIn("tam #$08", code)
        self.assertIn("plp", code)
        self.assertEqual(sum(1 for c in code if c.startswith("tam #$01")), 2)  # set + restore
        self.assertEqual(sum(1 for c in code if c.startswith("tam #$08")), 2)

    def test_engine_has_only_mode0_and_mode3_dispatch(self):
        text = ENGINE.read_text(encoding="utf-8")
        self.assertIn("cmp #$00", text)
        self.assertIn("cmp #$03", text)
        self.assertIn("@bad:", text)

    def test_engine_rejects_aliasing_banks(self):
        text = ENGINE.read_text(encoding="utf-8")
        for value in ("#$00", "#2", "#$F8", "#$FF"):
            self.assertIn(f"cmp {value}", text)
        self.assertIn("@bank_bad:", text)

    def test_data_unit_holds_the_checked_signature(self):
        # The wrapper compares the low byte at $D000 first, so the data unit must
        # store the magic little-endian; tie it to the wrapper's own constant.
        wrapper = WRAPPER.read_text(encoding="utf-8")
        magic = int(re.search(r"CD_READ_MAGIC\s*=\s*\$([0-9A-Fa-f]+)", wrapper).group(1), 16)
        text = DATA.read_text(encoding="utf-8")
        self.assertIn("cd_read_signature:", text)
        match = re.search(r"cd_read_signature:.*?\.byte \$([0-9A-Fa-f]+), \$([0-9A-Fa-f]+)", text, re.S)
        self.assertIsNotNone(match)
        self.assertEqual((int(match.group(1), 16), int(match.group(2), 16)),
                         (magic & 0xFF, magic >> 8))
        self.assertIn("cmp #<CD_READ_MAGIC", wrapper)
        self.assertIn("cmp #>CD_READ_MAGIC", wrapper)


class PlacementConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.map = json.loads(DEV_MAP.read_text(encoding="utf-8"))
        self.bank2 = self.map["banks"]["2"]
        self.wrapper = WRAPPER.read_text(encoding="utf-8")
        self.cfg = BANK2_CFG.read_text(encoding="utf-8")

    def test_bank2_is_a_code_data_unit_with_the_engine_entry(self):
        self.assertEqual(self.bank2["role"], "code_data")
        self.assertEqual(self.bank2["window"], "0xC000-0xDFFF")
        self.assertEqual(self.bank2["sources"],
                         {"code": "src/bank2/code_cd_read.s",
                          "data": "src/bank2/data_cd_read.s"})
        self.assertEqual(self.bank2["entries"], ["cd_read_engine"])
        self.assertTrue((ROOT / self.bank2["sources"]["code"]).is_file())
        self.assertTrue((ROOT / self.bank2["sources"]["data"]).is_file())

    def test_wrapper_constants_match_map_and_cfg(self):
        bank = int(re.search(r"CD_READ_BANK\s*=\s*(\d+)", self.wrapper).group(1))
        entry = int(re.search(r"CD_READ_ENTRY\s*=\s*\$([0-9A-Fa-f]+)", self.wrapper).group(1), 16)
        data = int(re.search(r"CD_READ_DATA\s*=\s*\$([0-9A-Fa-f]+)", self.wrapper).group(1), 16)
        self.assertEqual(bank, 2)
        self.assertEqual(entry, 0xC000)
        self.assertEqual(data, 0xD000)
        self.assertIn("DATA: load = ROM2, type = ro, start = $D000;", self.cfg)

    def test_not_in_the_api_slot_map(self):
        # $03 stays bank0-required for G5; it must not become a standard map slot.
        self.assertNotIn("03", self.map["slots"])


class LedgerAndDocTests(unittest.TestCase):
    def test_ledger_entry_is_not_ready_and_unapproved(self):
        ledger = json.loads(LEDGER.read_text(encoding="utf-8"))
        slot = ledger["slots"][3]
        self.assertEqual(slot["state"], "NOT_READY")
        self.assertEqual(slot["abi_contract"]["status"], "PROJECT_SPEC_ONLY")
        self.assertEqual(slot["implementation"]["source"], "src/overrides/slot_03.s")
        self.assertIsNone(slot["approval"]["approved_by"])
        self.assertIsNone(slot["approval"]["review_ref"])
        self.assertFalse(ledger["release_eligible"])

    def test_contract_doc_states_the_axes_and_non_claims(self):
        text = CONTRACT_DOC.read_text(encoding="utf-8")
        for item in ("PROJECT-DEFINED", "UNKNOWN", "SOURCE_CONFIRMED",
                     "genuine System Card CD_READ ABI",
                     "DEV_CALLABLE", "absolute LBA", "error 9"):
            self.assertIn(item, text)


if __name__ == "__main__":
    unittest.main()
