"""Static guards for the Issue #145 guest TOC data-track selection (DEV-only).

Pure text/contract checks: no cc65, no ROM build, no emulator, no commercial media.
They pin the source-level properties the design relies on; the real-core behaviour
is covered by tests/integration/geargrafx_1274_boot_transition.py.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOC = ROOT / "src" / "cd_toc_select.s"
BOOT = ROOT / "src" / "boot_cd_continue.s"


def code_lines(path):
    out = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split(";", 1)[0].strip()
        if line:
            out.append(line)
    return out


class TocSourceTests(unittest.TestCase):
    def setUp(self):
        self.lines = code_lines(TOC)
        self.text = TOC.read_text(encoding="utf-8")

    def test_read_toc_is_the_only_scsi_command_and_is_ten_bytes(self):
        self.assertIn("lda #$DE", self.lines)
        self.assertIn("sta TOC_CDB", self.lines)
        self.assertIn("cpy #10", self.lines)          # READ TOC CDB length in the pinned core
        # mode 0 (track count) then mode 2 (per-track start/type); never another opcode
        first = self.lines.index("jsr toc_command")
        self.assertIn("lda #$00", self.lines[:first])
        self.assertIn("ldx #$00", self.lines[:first])
        self.assertIn("lda #$02", self.lines)
        opcodes = [line for line in self.lines if line.startswith("lda #$") and line[6:8] in ("D8", "D9", "DA", "DD")]
        self.assertEqual(opcodes, [])

    def test_selects_the_first_data_track_by_type_bit(self):
        # type byte bit 2 = DATA (pinned core); AUDIO falls through to the next track
        self.assertIn("and #$04", self.lines)
        self.assertIn("bne @data", self.lines)
        # track numbers stay BCD and are incremented manually (no decimal-mode dependency)
        self.assertIn("jsr bcd_inc_track", self.lines)
        self.assertNotIn("sed", [line.lower() for line in self.lines])

    def test_index01_msf_is_converted_with_lead_in_offset_and_range_gate(self):
        self.assertIn("sbc #150", self.lines)          # absolute MSF -> LBA
        self.assertIn("cmp #$20", self.lines)          # 21-bit READ(6) range
        self.assertIn("sta toc_lba", self.lines)
        self.assertIn("sta toc_lba+1", self.lines)
        self.assertIn("sta toc_lba+2", self.lines)

    def test_every_failure_path_returns_with_carry_set(self):
        # No success label may be reachable by falling through an error branch:
        # each error sets a state byte and jumps to one @fail that returns SEC.
        fail = self.lines.index("@fail:")
        self.assertEqual(self.lines[fail + 1:fail + 3], ["sec", "rts"])
        self.assertIn("@fail_code:", self.lines)
        self.assertLess(self.lines.index("@fail_code:"), fail)

    def test_documented_result_fields_are_the_written_ones(self):
        # docs/145-guest-toc-data-track.md: +8 last $1800, +9 SCSI status, +10 message
        self.assertIn("TOC_STATUS = TOC_RES + 9", self.lines)
        self.assertIn("TOC_MSG = TOC_RES + 10", self.lines)
        self.assertIn("sta TOC_RES+8", self.lines)
        # the whole 16-byte block is cleared at entry, so unwritten fields are not stale
        self.assertIn("cpx #16", self.lines)

    def test_msf_field_ranges_are_owned_by_msf_to_lba(self):
        # msf_to_lba is the single owner of MSF component range validity.
        start = self.lines.index("msf_to_lba:")
        end = self.lines.index("toc_command:")     # following routine boundary
        routine = self.lines[start:end]
        se = routine.index("cmp #60")
        fr = routine.index("cmp #75")
        self.assertLess(se, fr)
        self.assertIn("jmp @bad", routine[se:])
        # the caller no longer duplicates the checks
        caller = self.lines[self.lines.index("cd_toc_select:"):start]
        self.assertNotIn("cmp #60", caller)
        self.assertNotIn("cmp #75", caller)

    def test_result_block_does_not_overlap_documented_regions(self):
        import re
        source = self.text
        def value(name):
            m = re.search(rf"^{name} = \$(3F[0-9A-F]{{2}})", source, re.M)
            self.assertIsNotNone(m, name)
            return int(m.group(1), 16)
        toc = value("TOC_RES")
        occupied = {0x2300: 8,       # cd_load_exec result block
                    0x2800: 0x800,   # staging sector
                    0x3000: 0x100,   # exec area (one page guard)
                    0x3F00: 0x13,    # payload marker + mailbox
                    0x3F40: 8}       # cd_media_state result block
        self.assertEqual(toc, 0x3F60)
        for name in ("TOC_CDB", "TOC_RESP"):
            m = re.search(rf"^{name} = \$(3F[0-9A-F]{{2}})", source, re.M)
            self.assertIsNotNone(m, name)
            self.assertFalse(toc <= int(m.group(1), 16) < toc + 16, f"{name} inside the cleared TOC_RES block")
        for start, size in occupied.items():
            self.assertFalse(toc < start + size and start < toc + 16,
                             f"TOC_RES overlaps ${start:04X}")


class BootContinuationTests(unittest.TestCase):
    def setUp(self):
        self.lines = code_lines(BOOT)

    def test_synthetic_magic_path_is_preserved(self):
        jsr = self.lines.index("jsr cd_media_state")
        cmp_ = self.lines.index("cmp #$01", jsr)
        beq = self.lines.index("beq @synthetic", cmp_)
        jmp = self.lines.index("jmp cd_entry", beq)
        self.assertLess(jsr, cmp_)
        self.assertLess(cmp_, beq)
        self.assertLess(beq, jmp)

    def test_unrecognised_media_goes_through_toc_then_selected_loader(self):
        jsr = self.lines.index("jsr cd_media_state")
        cmp_ = self.lines.index("cmp #$02", jsr)
        bne = self.lines.index("bne dev_media_halt", cmp_)
        toc = self.lines.index("jsr cd_toc_select", bne)
        setlba = self.lines.index("jsr cd_set_read_lba", toc)
        selected = self.lines.index("jmp cd_entry_selected", setlba)
        self.assertLess(cmp_, bne)
        self.assertLess(bne, toc)
        self.assertLess(toc, setlba)
        self.assertLess(setlba, selected)
        # TOC failure parks; it never falls into the loader.
        self.assertIn("bcs dev_media_halt", self.lines[toc:setlba])

    def test_no_data_or_bus_error_parks_without_toc(self):
        jsr = self.lines.index("jsr cd_media_state")
        bne = self.lines.index("bne dev_media_halt", jsr)
        toc = self.lines.index("jsr cd_toc_select", bne)
        # only the $02 comparison falls through to the TOC branch
        self.assertEqual(self.lines[self.lines.index("cmp #$02", jsr) + 1], "bne dev_media_halt")
        self.assertLess(bne, toc)

    def test_selected_loader_is_reached_only_after_toc(self):
        text = "\n".join(self.lines)
        self.assertEqual(self.lines.count("jmp cd_entry_selected"), 1)
        self.assertEqual(self.lines.count("jmp cd_entry"), 1)
        self.assertLess(text.index("jsr cd_toc_select"), text.index("jmp cd_entry_selected"))


if __name__ == "__main__":
    unittest.main()
