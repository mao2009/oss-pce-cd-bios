"""Host tests for the EXPERIMENTAL CD_EXEC RAM-load linkage V1 (Issue #241).

Covers the pure-Python mirror (tools/cd_ram_load_model.py) and static contract
checks on src/cd_ram_load_link.s. No emulator, no cc65 and no commercial media are
needed. Genuine CD_EXEC ABI stays UNKNOWN/BLOCKED; these tests prove only the
experimental linkage's own validation/copy/error-propagation logic and its source
shape (no TAM, no PC transfer, no jump table).
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import cd_ram_load_model as model  # noqa: E402
from cd_read_link import (ERR_AFTER, ERR_BEFORE, ERR_INVALID_STATE, ERR_READ_FAIL,  # noqa: E402
                          ERR_READ_TIMEOUT, SECTOR_BYTES)

SOURCE = ROOT / "src" / "cd_ram_load_link.s"

# A valid CD_READ_LINK_V1 request: base 150, block 0, window [150, 166).
VALID_LINK = dict(base_hi=0, base_mid=0, base_lo=150, gen=1, last=0,
                  blk_lo=0, blk_mid=0, blk_hi=0,
                  win_lo=150, win_mid=0, win_hi=0)


def code_lines():
    """Source lines with comments stripped (so prose never satisfies a check)."""
    lines = []
    for raw in SOURCE.read_text(encoding="ascii").splitlines():
        code = raw.split(";", 1)[0].rstrip()
        if code:
            lines.append(code)
    return lines


class ValidateTests(unittest.TestCase):
    def test_valid_request(self):
        self.assertIsNone(model.validate(1, 0x3000, SECTOR_BYTES))
        self.assertIsNone(model.validate(0xFF, 0x3800, SECTOR_BYTES))
        self.assertIsNone(model.validate(1, 0x37FF, SECTOR_BYTES))

    def test_no_media(self):
        self.assertEqual(model.validate(0, 0x3000, SECTOR_BYTES)[0], model.ERR_NO_MEDIA)
        # media is checked before length/destination (same order as the guest)
        self.assertEqual(model.validate(0, 0x0000, 0)[0], model.ERR_NO_MEDIA)

    def test_length_must_be_one_sector(self):
        for length in (0, 1, 2047, 2049, 0xFFFF):
            self.assertEqual(model.validate(1, 0x3000, length)[0], model.ERR_LEN, length)

    def test_destination_window(self):
        for dest in (0x0000, 0x2000, 0x27FF, 0x2FFF, 0x3801, 0x3900, 0x4000, 0xFFFF):
            self.assertEqual(model.validate(1, dest, SECTOR_BYTES)[0], model.ERR_DEST, hex(dest))

    def test_destination_full_sector_must_fit(self):
        # $3800 is the last start whose 2048 bytes end exactly at $4000.
        self.assertIsNone(model.validate(1, 0x3800, SECTOR_BYTES))
        self.assertEqual(model.validate(1, 0x3801, SECTOR_BYTES)[0], model.ERR_DEST)


class RamLoadTests(unittest.TestCase):
    def test_invalid_requests_never_call_the_transport(self):
        for kwargs in (dict(media=0), dict(length=2047), dict(dest=0x2FFF), dict(dest=0x3801)):
            result = model.ram_load(**VALID_LINK, **kwargs)
            self.assertFalse(result["issued"], kwargs)
            self.assertIsNone(result["copied"], kwargs)
            self.assertNotIn("link", result, kwargs)
            self.assertEqual((result["c"], result["z"]), (1, 0), kwargs)
            self.assertIn(result["a"], (model.ERR_NO_MEDIA, model.ERR_LEN, model.ERR_DEST))

    def test_success_copies_one_sector(self):
        result = model.ram_load(**VALID_LINK)
        self.assertTrue(result["issued"])
        self.assertEqual((result["a"], result["c"], result["z"]), (0, 0, 1))
        self.assertEqual(result["copied"], SECTOR_BYTES)
        self.assertEqual(result["rl"]["stage"], 4)
        self.assertEqual((result["rl"]["bytes_lo"], result["rl"]["bytes_hi"]), (0, 8))

    def test_result_block_records_inputs(self):
        result = model.ram_load(dest=0x3456, length=SECTOR_BYTES, **VALID_LINK)
        self.assertEqual((result["rl"]["dest_lo"], result["rl"]["dest_hi"]), (0x56, 0x34))
        self.assertEqual((result["rl"]["len_lo"], result["rl"]["len_hi"]), (0, 8))

    def test_link_invalid_state_propagates_without_copy(self):
        kwargs = dict(VALID_LINK, last=0x30)
        result = model.ram_load(**kwargs)
        self.assertTrue(result["issued"])
        self.assertEqual(result["a"], ERR_INVALID_STATE)
        self.assertIsNone(result["copied"])
        self.assertEqual(result["rl"]["code"], ERR_INVALID_STATE)
        self.assertEqual(result["rl"]["stage"], 2)

    def test_link_window_refusals_propagate(self):
        before = model.ram_load(**dict(VALID_LINK, base_lo=149, win_lo=150))
        self.assertEqual((before["a"], before["issued"], before["copied"]), (ERR_BEFORE, True, None))
        after = model.ram_load(**dict(VALID_LINK, blk_lo=16))
        self.assertEqual((after["a"], after["copied"]), (ERR_AFTER, None))

    def test_link_read_failure_propagates_partial_bytes(self):
        result = model.ram_load(scsi="premature", partial=512, **VALID_LINK)
        self.assertEqual(result["a"], ERR_READ_FAIL)
        self.assertIsNone(result["copied"])
        self.assertEqual((result["rl"]["bytes_lo"], result["rl"]["bytes_hi"]), (0, 2))
        self.assertEqual(result["rl"]["scsi"], 0)

    def test_link_timeout_propagates(self):
        result = model.ram_load(scsi="timeout", timeout_stage=5, timeout_bytes=100, **VALID_LINK)
        self.assertEqual(result["a"], ERR_READ_TIMEOUT)
        self.assertEqual(result["rl"]["code"], ERR_READ_TIMEOUT)
        self.assertEqual(result["rl"]["bytes_lo"], 100)

    def test_transport_error_keeps_the_wrapper_stage(self):
        # RL_STAGE is the wrapper's own stage (2 = transport called), never the link stage.
        cases = ((dict(scsi="premature", partial=512), 5),
                 (dict(scsi="tail_bad", scsi_status=2), 8),
                 (dict(scsi="timeout", timeout_stage=8, timeout_bytes=SECTOR_BYTES), 8))
        for kwargs, link_stage in cases:
            result = model.ram_load(**VALID_LINK, **kwargs)
            self.assertEqual(result["link"]["stage"], link_stage, kwargs)
            self.assertNotEqual(link_stage, model.STAGE_TRANSPORT, kwargs)
            self.assertEqual(result["rl"]["stage"], model.STAGE_TRANSPORT, kwargs)
            lr = result["link"]["link_res"]
            self.assertEqual(result["rl"]["code"], result["a"], kwargs)
            self.assertEqual(result["rl"]["bytes_lo"], lr["bytes"] & 0xFF, kwargs)
            self.assertEqual(result["rl"]["bytes_hi"], (lr["bytes"] >> 8) & 0xFF, kwargs)
            self.assertEqual(result["rl"]["scsi"], lr["scsi_status"], kwargs)
            self.assertEqual(result["rl"]["msg"], lr["msg"], kwargs)
            self.assertEqual(result["rl"]["last"], lr["last_bus"], kwargs)
            self.assertIsNone(result["copied"], kwargs)

    def test_validation_priority_is_media_then_length_then_destination(self):
        # Documented order: a case invalid in several ways reports the first check.
        self.assertEqual(model.validate(0, 0x0000, 0)[0], model.ERR_NO_MEDIA)
        self.assertEqual(model.validate(1, 0x0000, 0)[0], model.ERR_LEN)
        self.assertEqual(model.validate(1, 0x2FFF, SECTOR_BYTES)[0], model.ERR_DEST)


class SourceContractTests(unittest.TestCase):
    def setUp(self):
        self.lines = code_lines()
        self.text = "\n".join(self.lines)

    def test_entry_is_direct_jsr_helper_with_link_import(self):
        self.assertIn(".export cd_ram_load_entry", self.lines)
        self.assertIn(".import cd_read_link_entry", self.lines)
        self.assertIn("jsr cd_read_link_entry", self.text)

    def test_no_tam_and_no_pc_transfer(self):
        for op in ("tam", "jmp", "jmp (", "jsr cd_entry", "jsr cd_entry_selected"):
            self.assertNotRegex(self.text, rf"(?m)^\s*{re.escape(op)}", op)

    def test_no_jump_table_or_slot_wiring(self):
        self.assertNotRegex(self.text, r"(?i)E00F")
        self.assertNotRegex(self.text, r"(?i)jump\s*table\s*:")
        self.assertNotIn("VECTORS", self.text)

    def test_constants_match_the_host_model(self):
        def equate(name):
            match = re.search(rf"(?m)^{name}\s*=\s*(\$[0-9A-Fa-f]+|\d+)\s*$", self.text)
            self.assertIsNotNone(match, name)
            value = match.group(1)
            return int(value[1:], 16) if value.startswith("$") else int(value)

        self.assertEqual(equate("SECTOR_BYTES"), SECTOR_BYTES)
        self.assertEqual(equate("STAGING"), model.STAGING)
        self.assertEqual(equate("ALLOWED_LO"), model.ALLOWED_LO)
        self.assertEqual(equate("ALLOWED_HI"), model.ALLOWED_HI)
        self.assertEqual(equate("ERR_NO_MEDIA"), model.ERR_NO_MEDIA)
        self.assertEqual(equate("ERR_DEST"), model.ERR_DEST)
        self.assertEqual(equate("ERR_LEN"), model.ERR_LEN)
        for name in ("STAGE_ENTERED", "STAGE_TRANSPORT", "STAGE_COPY", "STAGE_DONE"):
            self.assertEqual(equate(name), getattr(model, name), name)

    def test_zp_scratch_is_isolated_to_12_16(self):
        def equate(name):
            match = re.search(rf"(?m)^{name}\s*=\s*(\$[0-9A-Fa-f]+)\s*$", self.text)
            self.assertIsNotNone(match, name)
            return int(match.group(1)[1:], 16)

        self.assertEqual(equate("cp_src"), model.ZP_SCRATCH_LO)
        self.assertEqual(equate("cp_dst"), model.ZP_SCRATCH_LO + 2)
        self.assertEqual(equate("cp_pages"), model.ZP_SCRATCH_HI)
        equates = {name: int(value[1:], 16) for name, value in
                   re.findall(r"(?m)^(\w+)\s*=\s*(\$[0-9A-Fa-f]+)\s*$", self.text)}
        writes = set()
        for match in re.finditer(
                r"(?m)^\s*(?:sta|stx|sty|inc|dec|asl|lsr|rol|ror)\s+(\w+)(?:\+(\d+))?\s*$",
                self.text):
            name, offset = match.group(1), match.group(2)
            if name in equates:
                writes.add(equates[name] + (int(offset) if offset else 0))
        zp_writes = {address for address in writes if address <= 0xFF}
        self.assertEqual(zp_writes, set(range(model.ZP_SCRATCH_LO, model.ZP_SCRATCH_HI + 1)))
        # CD_READ_LINK_V1 owns $00-$11: no overlap with this linkage's $12-$16.
        link_text = (ROOT / "src" / "cd_read_link.s").read_text(encoding="ascii")
        link_zp = {int(value[1:], 16) for value in
                   re.findall(r"(?m)^\w+\s*=\s*(\$[0-9A-Fa-f]{1,2})\s*(?:;.*)?$", link_text)}
        link_zp = {address for address in link_zp if address <= 0x11}
        self.assertLessEqual(max(link_zp), model.ZP_SCRATCH_LO - 1)
        # Other WRAM users (stack, result blocks, staging, mailbox) are disjoint.
        for lo, hi in ((0x2100, 0x21FF), (model.RL_RES, model.RL_RES + 10),
                       (model.STAGING, 0x3000), (0x3F00, 0x3F10)):
            self.assertTrue(hi < model.ZP_SCRATCH_LO or lo > model.ZP_SCRATCH_HI, hex(lo))

    def test_result_block_does_not_overlap_link_result_or_staging(self):
        def equate(name):
            match = re.search(rf"(?m)^{name}\s*=\s*(\$[0-9A-Fa-f]+)\s*$", self.text)
            self.assertIsNotNone(match, name)
            return int(match.group(1)[1:], 16)

        start = equate("RL_RES")
        end = equate("RL_LEN_HI") + 1
        self.assertEqual(start, model.RL_RES)
        self.assertLessEqual(end, model.STAGING)
        self.assertGreaterEqual(start, 0x2300 + 0x30)  # above the bootloader RES block at $2300
        link_start, link_end = equate("LINK_RES"), 0x232A  # LINK_RES is 10 bytes: $2320-$2329
        self.assertTrue(end <= link_start or start >= link_end)


if __name__ == "__main__":
    unittest.main()
