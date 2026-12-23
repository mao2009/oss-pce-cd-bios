"""Real pinned assembler and diagnostic-only binary contract tests."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest
from tools.environment import requires_cc65
from pathlib import Path
from unittest.mock import patch

import subprocess

from tools.build_rom import (ROOT, BANK_BYTES, IMAGE_BYTES, build, load_slots, overrides, parse_dbg,
                             release_gate, source_provenance, verify_bank, verify_dev_rom,
                             verify_dev_rom_layout, verify_dev_rom_structure, verify_image)


def _overrides_file_offset(root=ROOT, rom=None):
    """File offset of the OVERRIDES segment start in a ROM image.

    Read from bank0.cfg when fixed; when placed dynamically (immediately after
    FALLBACK), derive from the first overridden slot's JMP target in the given
    or freshly-built ROM for that root (so custom test roots are handled).
    """
    cfg = (root / "src" / "bank0.cfg").read_text(encoding="utf-8")
    match = re.search(r"OVERRIDES:[^\n]*start\s*=\s*\$(E[0-9A-F]+)", cfg)
    if match:
        return int(match.group(1), 16) - 0xE000
    ov = overrides(root)
    if not ov:
        raise ValueError("no overrides")
    if rom is None:
        with tempfile.TemporaryDirectory() as tmp:
            rom = build(Path(tmp) / "offs", root=root).read_bytes()
    first = min(ov)
    at = first * 3
    addr = int.from_bytes(rom[at + 1:at + 3], 'little')
    return addr - 0xE000


@requires_cc65
class ApiBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        cls.rom = build(cls.folder / 'debug').read_bytes()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_actual_image_structure(self):
        verify_dev_rom(self.rom)
        self.assertEqual(len(self.rom), IMAGE_BYTES)
        mb_map = json.loads((ROOT / 'spec' / 'multibank_map_dev.json').read_text())
        declared = {0}
        for spec in mb_map.get("slots", {}).values():
            declared.add(int(spec.get("bank", 0)))
        # Declared banks without slots (e.g. bank7 code_data logo, Issue #1248)
        # are linked banks too, not undeclared padding.
        for bank_key in mb_map.get("banks", {}):
            declared.add(int(bank_key))
        for i in range(1, IMAGE_BYTES // BANK_BYTES):
            seg = self.rom[i * BANK_BYTES:(i + 1) * BANK_BYTES]
            if i in declared:
                self.assertNotEqual(seg, b'\xff' * BANK_BYTES, f"declared bank{i} unexpectedly all padding")
            else:
                self.assertEqual(seg, b'\xff' * BANK_BYTES, f"undeclared bank{i} not all padding")

    def test_actual_all_81_jmps_and_ids(self):
        overridden = set(overrides())
        for slot in range(81):
            with self.subTest(slot=slot):
                at = slot * 3
                self.assertEqual(self.rom[at], 0x4c)
                address = int.from_bytes(self.rom[at+1:at+3], 'little')
                if slot in overridden:
                    # An override replaces the generated LDX #slot stub; its own body
                    # is checked separately (test_slot_1e_override_matches_measured_contract).
                    self.assertNotEqual(self.rom[address-0xe000:address-0xe000+2], bytes((0xa2, slot)))
                else:
                    self.assertEqual(self.rom[address-0xe000:address-0xe000+2], bytes((0xa2, slot)))
        self.assertEqual(0xe000+80*3, 0xe0f0)

    def test_slot_1e_override_matches_measured_contract(self):
        """Structure test: the slot_1E override body contains the expected instruction
        bytes (LDX #3; LDY #0; RTS). This verifies the override was linked correctly,
        NOT API compatibility. The guest-visible behaviour (X=3, Y=0, A preserved,
        Z=1/N=0/I=1 with carry preserved) is verified on the real Geargrafx core in
        tests/integration/geargrafx_contracts.py; the absolute P byte is not fixed.
        """
                # Re-pinned for the linked $02 CD_BASE override + G5 table redirect ($02 is linked).
        self.assertEqual(set(overrides()), {0x01, 0x02, 0x03, 0x1E, 0x21, 0x22, 0x23, 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x4A, 0x4F, 0x50})  # 1E measured; 21/22/23/2D/2E/32/38/39/3A/3B/3C/3D/3E/3F/40/41/42/43/44/45/46/4F project-own DEV routines
        at = 0x1E * 3
        entry = int.from_bytes(self.rom[at+1:at+3], 'little')
        self.assertEqual(self.rom[entry-0xe000:entry-0xe000+5], bytes.fromhex('a2 03 a0 00 60'))

    def test_api_implementation_list_matches_overrides(self):
        """The API_IMPLEMENTATION string in build_rom.py must list every override slot exactly once."""
        import tools.build_rom as br
        ov = br.overrides()
        impl = br._API_IMPLEMENTATION
        for slot in sorted(ov):
            self.assertIn(f"slot_{slot:02X}", impl,
                          f"API_IMPLEMENTATION missing slot_{slot:02X}")
        # Count of slots in the string must match the override count
        slot_count = impl.count("slot_")
        self.assertEqual(slot_count, len(ov),
                         f"API_IMPLEMENTATION has {slot_count} slot references, expected {len(ov)}")
        # Unimplemented count must match
        unimplemented = 81 - len(ov)
        self.assertIn(f"{unimplemented} slots unimplemented", impl,
                      f"API_IMPLEMENTATION should say {unimplemented} slots unimplemented")

    def test_debug_release_and_rebuild_match(self):
        for name, mode in [('release', 'release'), ('again', 'debug')]:
            self.assertEqual(build(self.folder / name, mode).read_bytes(), self.rom)

    def test_wrong_size(self):
        for data in (self.rom[:-1], self.rom+b'\xff', self.rom[:8192]):
            with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_headered_image(self):
        with self.assertRaises(ValueError): verify_dev_rom(bytes(512)+self.rom)

    def test_wrong_bank_order(self):
        with self.assertRaises(ValueError): verify_dev_rom(self.rom[8192:16384]+self.rom[:8192]+self.rom[16384:])

    def test_non_padding_bank(self):
        data = bytearray(self.rom); data[8192] = 0
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_target_crosses_bank(self):
        data = bytearray(self.rom); data[1:3] = b'\x00\xc0'
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_handler_outside_bank(self):
        data = bytearray(self.rom); data[0x103:0x105] = b'\x00\xc0'
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_returning_halt_rejected(self):
        data = bytearray(self.rom)
        target = int.from_bytes(data[0x103:0x105], 'little') - 0xe000
        data[target] = 0x60
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_bad_reset_vector(self):
        data = bytearray(self.rom); data[0x1ffe:0x2000] = b'\x00\xe0'
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_bad_irq_vector(self):
        data = bytearray(self.rom); data[0x1ff6:0x1ff8] = b'\x00\x00'
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_reset_success_return_rejected(self):
        data = bytearray(self.rom); data[0x1003] = 0x60
        with self.assertRaises(ValueError): verify_dev_rom(data)

    def test_manifest_never_claims_release(self):
        manifest = json.loads((self.folder/'debug/manifest.json').read_text())
        self.assertFalse(manifest['release_eligible'])
        self.assertEqual(manifest["overridden_slots"], [0x01, 0x02, 0x03, 0x1E, 0x21, 0x22, 0x23, 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34, 0x38, 0x39, 0x3A, 0x3B, 0x3C, 0x3D, 0x3E, 0x3F, 0x40, 0x41, 0x42, 0x43, 0x44, 0x45, 0x46, 0x47, 0x4A, 0x4F, 0x50])
        # Re-pinned for the linked $02 CD_BASE override + G5 table redirect (33 overridden / 48 unimplemented).
        self.assertEqual(len(manifest["unimplemented_slots"]), 47)
        self.assertEqual(manifest['abi'], 'UNVERIFIED')

    def make_root(self, name, **slots):
        """Source tree with slot_XX overrides; each body is assembled under api_slot_XX."""
        root = self.folder / name
        (root / 'src/overrides').mkdir(parents=True)
        (root / 'src/trampoline').mkdir(parents=True)
        (root / 'spec').mkdir(parents=True)
        map_dict = json.loads((ROOT / 'spec' / 'multibank_map_dev.json').read_text())
        bank_ids = sorted(int(key) for key in map_dict.get('banks', {}))
        for item in ['boot.s', 'boot_cd_continue.s', 'cd_media_state.s', 'cd_toc_select.s', 'cd_load_exec_probe.s'] \
                + [f'bank{bank}.cfg' for bank in bank_ids]:
            src = ROOT / 'src' / item
            if src.exists():
                shutil.copy(src, root / 'src' / item)
        # Copy trampoline sources needed by multibank build inputs.
        for tf in (ROOT / 'src' / 'trampoline').glob('*'):
            if tf.is_file():
                shutil.copy(tf, root / 'src' / 'trampoline' / tf.name)
        # Copy every bank body directory the map declares (bank0 has no body dir).
        for bank in bank_ids:
            bdir = ROOT / 'src' / f'bank{bank}'
            if bdir.is_dir():
                shutil.copytree(bdir, root / 'src' / f'bank{bank}')
        # Bank7 code includes ../display/logo_display.inc and its data unit
        # includes ../branding/logo_data.inc; copy both units the normal DEV
        # boot now links (bank7 code_data + bank0 LOGO_CALL wrapper).
        for unit in ('display', 'branding'):
            unit_dir = ROOT / 'src' / unit
            if unit_dir.is_dir():
                shutil.copytree(unit_dir, root / 'src' / unit)
        # Normal DEV build links the shared PUBLIC IPL loader core from the tree.
        (root / 'tests' / 'integration').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'tests' / 'integration' / 'ipl_loader_rom.s',
                    root / 'tests' / 'integration' / 'ipl_loader_rom.s')
        # Normal DEV build requires the formal dev multibank map.
        shutil.copy(ROOT / 'spec' / 'multibank_map_dev.json', root / 'spec' / 'multibank_map_dev.json')
        # Keep experimental map available for provenance/input compatibility when referenced.
        exp = ROOT / 'spec' / 'multibank_map.json'
        if exp.is_file():
            shutil.copy(exp, root / 'spec' / 'multibank_map.json')
        # The dev-multibank map requires its mapped slots to exist as overrides.
        mapped = json.loads((ROOT / 'spec' / 'multibank_map_dev.json').read_text()).get('slots', {})
        provided = {k.lower() for k in slots}
        for slot_hex in mapped:
            key = f'slot_{slot_hex.lower()}'
            if key in provided:
                continue
            src = ROOT / 'src' / 'overrides' / f'slot_{slot_hex.upper()}.s'
            if not src.exists():
                src = ROOT / 'src' / 'overrides' / f'slot_{slot_hex.lower()}.s'
            if src.exists():
                shutil.copy(src, root / 'src' / 'overrides' / src.name)
        # Named bank0 shared routines must have their exporting override present,
        # otherwise the shared-symbol resolution fails closed.
        shared = json.loads((ROOT / 'spec' / 'multibank_map_dev.json').read_text()).get(
            'shared_routines', {}).get('bank0', [])
        for name in shared:
            for src in sorted((ROOT / 'src' / 'overrides').glob('slot_*.s')):
                if re.search(rf'\.export\s+{re.escape(name)}\b', src.read_text(encoding='utf-8')):
                    shutil.copy(src, root / 'src' / 'overrides' / src.name)
                    break
        for slot, body in slots.items():
            header = f'.setcpu "huc6280"\n.import api_slot_00\n.segment "OVERRIDES"\n.export api_{slot}\napi_{slot}:\n'
            (root / f'src/overrides/{slot}.s').write_text(header + body)
        return root

    def _dev_linked_slots(self):
        """Slots whose override sources the normal DEV profile links into bank0.

        Map-declared slots plus the overrides that export a named bank0 shared
        routine (e.g. $43 exports div16u_finish for the bank4 $42 body).
        """
        spec = json.loads((ROOT / 'spec' / 'multibank_map_dev.json').read_text())
        slots = {int(k, 16) for k in spec.get('slots', {})}
        for name in spec.get('shared_routines', {}).get('bank0', []):
            for src in sorted((ROOT / 'src' / 'overrides').glob('slot_*.s')):
                if re.search(rf'\.export\s+{re.escape(name)}\b', src.read_text(encoding='utf-8')):
                    slots.add(int(src.stem.removeprefix('slot_'), 16))
                    break
        return slots

    def _extra_bank_dbgs(self, out_dir):
        dbgs = {}
        for p in sorted(Path(out_dir).glob('bank*.dbg')):
            m = re.match(r'bank(\d+)\.dbg$', p.name)
            if m:
                dbgs[int(m.group(1))] = parse_dbg(p.read_text())
        return dbgs

    def _dev_linked_override_names(self):
        return {f"SLOT_{k:02X}" for k in self._dev_linked_slots()}

    GOOD = ' ldx #$03\n bra @skip\n nop\n@skip: jsr helper\n jmp api_slot_00\n.byte $12,$34\nhelper: rts\n'

    def test_override_assembles_without_disabling_other_stubs(self):
        root = self.make_root('override-root', slot_03=self.GOOD)
        out = self.folder/'override-output'
        data = build(out, root=root).read_bytes()
        dbg = parse_dbg((out/'dev.dbg').read_text())
        extra = self._extra_bank_dbgs(out)
        ov = {3} | self._dev_linked_slots()
        verify_image(data, ov, dbg, extra_bank_dbgs=extra)
        self.assertEqual(int.from_bytes(data[10:12], 'little'), _overrides_file_offset(root, data) + 0xe000)
        # Valid structure is a mechanism test, not an implemented API or approval.
        with self.assertRaises(ValueError): release_gate({3})
        manifest = json.loads((out/'manifest.json').read_text())
        self.assertIn('structural-only', manifest['override_checks'])
        self.assertEqual(manifest['abi'], 'UNVERIFIED')
        self.assertEqual(manifest['overridden_slots'], sorted(ov))

    def test_override_debug_and_release_bytes_match(self):
        root = self.make_root('override-modes', slot_03=self.GOOD)
        self.assertEqual(build(self.folder/'om-debug', root=root).read_bytes(),
                         build(self.folder/'om-release', 'release', root).read_bytes())

    def test_override_without_link_info_is_rejected(self):
        data = build(self.folder/'override-nodbg', root=self.make_root('nodbg-root', slot_03=self.GOOD)).read_bytes()
        with self.assertRaisesRegex(ValueError, 'without ld65 debug info'):
            verify_image(data, {3} | self._dev_linked_slots())

    def test_bad_overrides_are_rejected(self):
        cases = {
            'falls into padding': (' ldx #$03\n nop\n', 'falls through'),
            'conditional falls into data': (' ldx #$03\n beq api_slot_03\n.byte $60\n', 'falls through'),
            'entry is data': ('.byte $60\n', 'not the address of an instruction|contains no code'),
            'jumps to padding': (' jmp $E900\n', r'jumps to \$E900'),
            'jumps into table gap': (' jmp $E0F5\n', r'jumps to \$E0F5'),
            'jumps mid-instruction': (' ldx #$03\n jmp api_slot_03+1\n', r'jumps to \$E[0-9A-F]{3}'),
            'jumps to boot body': (' jsr $F002\n rts\n', r'jumps to \$F002'),
            'branches to data': (' bra data\n rts\ndata: .byte $EA\n', 'jumps to'),
        }
        for name, (body, message) in cases.items():
            slug = name.replace(' ', '-')
            with self.subTest(name), self.assertRaisesRegex(ValueError, message):
                build(self.folder/('bad-'+slug), root=self.make_root('root-'+slug, slot_03=body))

    def test_two_overrides_may_jump_to_each_other(self):
        root = self.make_root('two-root', slot_03=' ldx #$03\n jmp api_slot_04\n', slot_04=' rts\n')
        text = (root/'src/overrides/slot_03.s').read_text().replace('.import api_slot_00', '.import api_slot_00, api_slot_04')
        (root/'src/overrides/slot_03.s').write_text(text)
        out = self.folder/'two-out'
        data = build(out, root=root).read_bytes()
        verify_image(data, {3, 4} | self._dev_linked_slots(), parse_dbg((out/'dev.dbg').read_text()),
                     extra_bank_dbgs=self._extra_bank_dbgs(out))

    def test_conditional_branches_and_loops_are_accepted(self):
        body = ' ldx #$03\nagain: dex\n bne again\n beq done\n nop\ndone: bbr0 $10, done2\ndone2: rts\n'
        out = self.folder/'cond-out'
        data = build(out, root=self.make_root('cond-root', slot_03=body)).read_bytes()
        verify_image(data, {3} | self._dev_linked_slots(), parse_dbg((out/'dev.dbg').read_text()),
                     extra_bank_dbgs=self._extra_bank_dbgs(out))

    def tampered(self, name, offset, value, body=None):
        """Valid build, then ROM bytes altered while the ORIGINAL debug info is kept."""
        root = self.make_root(name + '-root', slot_03=body or self.GOOD)
        out = self.folder/name
        data = bytearray(build(out, root=root).read_bytes())
        dbg = parse_dbg((out/'dev.dbg').read_text())
        extra = self._extra_bank_dbgs(out)
        ov = {3} | self._dev_linked_slots()
        verify_image(bytes(data), ov, dbg, extra_bank_dbgs=extra)  # untampered baseline must pass
        data[_overrides_file_offset(root, bytes(data)) + offset] = value
        return bytes(data), dbg, extra, ov

    def test_opcode_length_mismatch_is_rejected(self):
        # GOOD starts with LDX #$03 (2 bytes). $0F is BBR0 (3 bytes) -> debug-info size no longer matches.
        data, dbg, extra, ov = self.tampered('tamper-bbr0', 0, 0x0F)
        with self.assertRaisesRegex(ValueError, 'instruction length|undefined opcode'):
            verify_image(data, ov, dbg, extra_bank_dbgs=extra)

    def test_three_byte_instruction_turned_into_shorter_one_is_rejected(self):
        body = ' ldx #$03\n jsr api_slot_00\n rts\n'
        data, dbg, extra, ov = self.tampered('tamper-short', 2, 0xA2, body)  # JSR abs ($20, 3 bytes) -> LDX # (2 bytes)
        with self.assertRaisesRegex(ValueError, 'instruction length'):
            verify_image(data, ov, dbg, extra_bank_dbgs=extra)

    def test_tampered_branch_displacement_is_rejected(self):
        body = ' ldx #$03\n bra done\n nop\ndone: rts\n'
        # BRA -3 from the operand lands on api_slot_03+1, the LDX operand byte:
        # a mid-instruction target the verifier must refuse. (A forward +127
        # used to land in padding, but the mapped-slot dispatchers now follow
        # the override, so the layout-independent backward case is used.)
        data, dbg, extra, ov = self.tampered('tamper-rel', 3, 0xFD, body)
        with self.assertRaisesRegex(ValueError, 'jumps to'):
            verify_image(data, ov, dbg, extra_bank_dbgs=extra)
        data, dbg, extra, ov = self.tampered('tamper-rel2', 3, 0xFF, body)  # BRA -1 -> into its own operand byte
        with self.assertRaisesRegex(ValueError, 'its own operand'):
            verify_image(data, ov, dbg, extra_bank_dbgs=extra)

    def test_tampered_override_binary_is_rejected(self):
        root = self.make_root('tamper-root', slot_03=self.GOOD)
        out = self.folder/'tamper'
        data = bytearray(build(out, root=root).read_bytes())
        dbg = parse_dbg((out/'dev.dbg').read_text())
        extra = self._extra_bank_dbgs(out)
        ov = {3} | self._dev_linked_slots()
        base = _overrides_file_offset(root, bytes(data))
        at = base + data[base:base + 0x20].index(0x4C)       # the override's JMP api_slot_00
        data[at+1:at+3] = bytes((0x00, 0xE9))               # ...retargeted into padding
        with self.assertRaisesRegex(ValueError, r'jumps to \$E900'):
            verify_image(bytes(data), ov, dbg, extra_bank_dbgs=extra)
        out2 = self.folder/'tamper2'
        data = bytearray(build(out2, root=root).read_bytes())
        extra2 = self._extra_bank_dbgs(out2)
        dbg2 = parse_dbg((out2/'dev.dbg').read_text())
        data[1:3] = bytes((0x00, 0xE9))                     # table JMP no longer reaches the override
        with self.assertRaises(ValueError):
            verify_image(bytes(data), ov, dbg2, extra_bank_dbgs=extra2)

    def test_manifest_describes_the_actual_source_root(self):
        root = self.make_root('provenance-root', slot_03=self.GOOD)
        build(self.folder/'prov-plain', root=root)
        plain = json.loads((self.folder/'prov-plain/manifest.json').read_text())
        self.assertIsNone(plain['source_sha'])            # never the tool checkout's SHA
        self.assertFalse(plain['source_root_is_git_repo'])
        self.assertIsNone(plain['working_tree_dirty'])
        self.assertEqual(plain['source_sha256']['src/overrides/slot_03.s'],
                         hashlib.sha256((root/'src/overrides/slot_03.s').read_bytes()).hexdigest())
        for args in (['init', '-q'], ['add', '.'], ['-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'x']):
            subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True)
        head = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], check=True, capture_output=True, text=True).stdout.strip()
        build(self.folder/'prov-git', root=root)
        tracked = json.loads((self.folder/'prov-git/manifest.json').read_text())
        self.assertEqual((tracked['source_sha'], tracked['working_tree_dirty']), (head, False))
        (root/'src/overrides/slot_03.s').write_text((root/'src/overrides/slot_03.s').read_text() + '; edit' + chr(10))
        self.assertTrue(source_provenance(root, overrides(root))['working_tree_dirty'])
        self.assertNotEqual(source_provenance(root, overrides(root))['source_sha256'], tracked['source_sha256'])

    def test_included_files_are_hashed_in_manifest(self):
        root = self.make_root('include-root', slot_03=' ldx #$03\n .include "extra.inc"\n jmp api_slot_00\n')
        (root/'src/overrides/extra.inc').write_text(' nop\n')
        build(self.folder/'inc-out', root=root)
        hashes = json.loads((self.folder/'inc-out/manifest.json').read_text())['source_sha256']
        self.assertEqual(hashes['include:src/overrides/extra.inc'], hashlib.sha256(b' nop\n').hexdigest())

    # --- verify_dev_rom trust boundary and mutation matrix ---
    #
    # verify_dev_rom_layout()   layout only (table/stubs/vectors/padding), no override byte claim
    # verify_dev_rom_structure() layout + ld65/da65 structural check; blind to same-length changes
    # verify_dev_rom()          layout + byte identity against an independent rebuild of trusted
    #                           sources; the only acceptance gate for a loaded ROM

    SLOT_1E_BODY_BYTES = bytes.fromhex('a2 03 a0 00 60')  # LDX #3; LDY #0; RTS

    def _find_override_body(self, rom: bytes) -> int:
        """Find the file offset of the slot_1E override body in a built ROM."""
        idx = rom.find(self.SLOT_1E_BODY_BYTES)
        if idx < 0:
            raise ValueError('slot_1E override body not found in ROM')
        return idx

    def _build_slot_1e_rom(self, suffix=''):
        """Build a DEV ROM with the slot_1E override and return (rom_bytes, dbg, root, extra_bank_dbgs)."""
        root = self.folder / f'slot1e-{suffix}-root'
        shutil.copytree(ROOT / 'src', root / 'src')
        (root / 'tests' / 'integration').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'tests' / 'integration' / 'ipl_loader_rom.s',
                    root / 'tests' / 'integration' / 'ipl_loader_rom.s')
        ov = root / 'src' / 'overrides'
        mapped = self._dev_linked_override_names()
        for f in ov.glob('slot_*.s'):
            if f.stem.upper() not in mapped:
                f.unlink()
        (root / 'spec').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'spec' / 'multibank_map_dev.json', root / 'spec' / 'multibank_map_dev.json')
        # Write slot_1E.s with correct filename and symbol name so overrides()
        # finds it and the linker can resolve api_slot_1E from the API table
        (root / 'src/overrides' / 'slot_1E.s').write_text(
            '.setcpu "huc6280"\n'
            '.import api_slot_00\n'
            '.segment "OVERRIDES"\n'
            '.export api_slot_1E\n'
            'api_slot_1E:\n'
            ' ldx #$03\n'
            ' ldy #$00\n'
            ' rts\n'
        )
        out = self.folder/f'slot1e-{suffix}'
        rom = build(out, root=root).read_bytes()
        dbg = parse_dbg((out/'dev.dbg').read_text())
        extra = self._extra_bank_dbgs(out)
        return rom, dbg, root, extra

    def _tamper(self, suffix, offset, value):
        """Build the slot_1E ROM, change one byte inside the override body, keep its dbg."""
        rom, dbg, root, extra = self._build_slot_1e_rom(suffix)
        data = bytearray(rom)
        at = self._find_override_body(data)
        self.assertEqual(data[at:at+5], self.SLOT_1E_BODY_BYTES)
        data[at+offset] = value
        tampered = bytes(data)
        self.assertNotEqual(tampered, rom)
        return rom, tampered, dbg, root, extra

    def test_identity_accepts_untampered_slot_1e(self):
        """The normal ROM passes every layer; no false positive from identity."""
        rom, dbg, root, extra = self._build_slot_1e_rom('accept')
        verify_dev_rom_layout(rom, root)
        verify_dev_rom_structure(rom, dbg, root, extra_bank_dbgs=extra)
        verify_dev_rom(rom, root)
        verify_dev_rom(rom, root, manifest=self.folder / 'slot1e-accept' / 'manifest.json')

    def test_same_length_substitutions_pass_structure_but_fail_identity(self):
        """RED: structural verification cannot see equal-length substitutions.

        LDX #3 -> LDX #4 and LDY #0 -> LDY #1 change only an operand; RTS -> RTI swaps a
        one-byte terminator for another. Every instruction boundary, length and target
        still checks out, so the ld65/da65 structure check accepts all three. GREEN:
        verify_dev_rom() rejects them because the bytes no longer match an independent
        rebuild from the trusted sources.
        """
        mutations = {'ldx3-ldx4': (1, 0x04), 'ldy0-ldy1': (3, 0x01), 'rts-rti': (4, 0x40)}
        for name, (offset, value) in mutations.items():
            with self.subTest(mutation=name):
                rom, tampered, dbg, root, extra = self._tamper('same-' + name, offset, value)
                verify_dev_rom_structure(tampered, dbg, root, extra_bank_dbgs=extra)  # documented structural blind spot
                with self.assertRaisesRegex(ValueError, 'not byte-identical'):
                    verify_dev_rom(tampered, root)

    def test_length_changing_or_falling_through_mutations_are_rejected_by_structure_and_identity(self):
        """LDX #3 -> NOP and LDY #0 -> NOP shorten the body (instruction length mismatch);
        RTS -> NOP makes the last instruction fall out of the override. Structure and
        identity both reject all three."""
        for name, offset, value, message in [('ldx-nop', 0, 0xEA, 'instruction length'),
                                             ('ldy-nop', 2, 0xEA, 'instruction length'),
                                             ('rts-nop', 4, 0xEA, 'falls through')]:
            with self.subTest(mutation=name):
                rom, tampered, dbg, root, extra = self._tamper(name, offset, value)
                with self.assertRaisesRegex(ValueError, message):
                    verify_dev_rom_structure(tampered, dbg, root, extra_bank_dbgs=extra)
                with self.assertRaisesRegex(ValueError, 'not byte-identical'):
                    verify_dev_rom(tampered, root)

    def test_table_target_change_evades_layout_but_not_identity(self):
        """A same-length retarget of the slot_1E table JMP stays in range, so the
        layout-only check accepts it; structure and identity reject it because the
        rebuild's table still points at the linked override."""
        rom, dbg, root, extra = self._build_slot_1e_rom('table-change')
        data = bytearray(rom)
        at = 0x1E * 3
        self.assertEqual(data[at], 0x4C)
        original_target = int.from_bytes(data[at+1:at+3], 'little')
        self.assertGreaterEqual(original_target, 0xE247)
        self.assertLess(original_target, 0xE800)
        data[at+1:at+3] = (0xE700).to_bytes(2, 'little')  # within $E100-$FFF6, so layout passes
        tampered = bytes(data)
        dbg = parse_dbg((self.folder / 'slot1e-table-change' / 'dev.dbg').read_text())
        extra = self._extra_bank_dbgs(self.folder / 'slot1e-table-change')
        verify_dev_rom_layout(tampered, root)               # layout alone cannot see this
        with self.assertRaises(ValueError):
            verify_dev_rom_structure(tampered, dbg, root, extra_bank_dbgs=extra)
        with self.assertRaisesRegex(ValueError, 'not byte-identical'):
            verify_dev_rom(tampered, root)

    def test_identity_needs_no_debug_info(self):
        """Byte identity is decided by the rebuild, so it rejects tampering even when
        no ld65 debug info is available."""
        rom, tampered, _, root, _extra = self._tamper('no-dbg', 1, 0x04)
        with self.assertRaisesRegex(ValueError, 'not byte-identical'):
            verify_dev_rom(tampered, root)
        verify_dev_rom(rom, root)

    def test_manifest_alone_cannot_make_a_rom_trusted(self):
        """Manifest cross-check: the manifest is only compared against the rebuild."""
        rom, _, root, _extra = self._build_slot_1e_rom('manifest-only')
        out = self.folder / 'slot1e-manifest-only'
        manifest = out / 'manifest.json'
        trusted_manifest = json.loads(manifest.read_text())
        # 1. ROM tampered, manifest untouched -> rejected by ROM byte identity.
        data = bytearray(rom); data[self._find_override_body(data)] = 0x04  # LDX #4
        with self.assertRaisesRegex(ValueError, 'not byte-identical'):
            verify_dev_rom(bytes(data), root, manifest)
        # 2. ROM untouched, manifest rom_sha256 rewritten -> rejected as inconsistent.
        manifest.write_text(json.dumps({**trusted_manifest, 'rom_sha256': '0' * 64}, indent=2) + '\n')
        with self.assertRaisesRegex(ValueError, 'manifest rom_sha256 disagrees'):
            verify_dev_rom(rom, root, manifest)
        # 3. ROM + manifest both rewritten to be self-consistent -> still rejected.
        tampered = bytearray(rom); tampered[self._find_override_body(tampered)] = 0x04
        manifest.write_text(json.dumps({**trusted_manifest,
                                        'rom_sha256': hashlib.sha256(bytes(tampered)).hexdigest()},
                                       indent=2) + '\n')
        with self.assertRaisesRegex(ValueError, 'not byte-identical'):
            verify_dev_rom(bytes(tampered), root, manifest)
        # 4. Restored manifest + normal ROM -> accepted.
        manifest.write_text(json.dumps(trusted_manifest, indent=2) + '\n')
        verify_dev_rom(rom, root, manifest)

    def test_overlay_region_override_is_refused_by_probe_builder(self):
        """The probe overlay is copied over $E800-$EFFF, so an override linked there would
        be silently discarded. build_probe_images() must refuse such a trusted ROM up front."""
        from tools.diagnostics import build_probe_images
        root = self.folder / 'overlay-root'
        shutil.copytree(ROOT / 'src', root / 'src')
        (root / 'tests' / 'integration').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'tests' / 'integration' / 'ipl_loader_rom.s',
                    root / 'tests' / 'integration' / 'ipl_loader_rom.s')
        mapped = self._dev_linked_override_names()
        for f in (root / 'src' / 'overrides').glob('slot_*.s'):
            if f.stem.upper() not in mapped:
                f.unlink()
        (root / 'spec').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'spec' / 'multibank_map_dev.json', root / 'spec' / 'multibank_map_dev.json')
        # Same bank0 geometry, but OVERRIDES forced into the probe overlay window.
        cfg_text = (ROOT / 'src' / 'bank0.cfg').read_text()
        if 'start = $E292' in cfg_text:
            cfg_text = cfg_text.replace('start = $E292', 'start = $E900')
        else:
            cfg_text = cfg_text.replace('OVERRIDES: load = ROM0, type = ro, optional = yes;',
                                        'OVERRIDES: load = ROM0, type = ro, start = $E900, optional = yes;')
        (root / 'src' / 'bank0.cfg').write_text(cfg_text)
        (root / 'src/overrides' / 'slot_1E.s').write_text(
            '.setcpu "huc6280"\n.import api_slot_00\n.segment "OVERRIDES"\n.export api_slot_1E\napi_slot_1E:\n'
            ' ldx #$03\n ldy #$00\n rts\n')
        try:
            rom = build(self.folder / 'overlay-out', root=root).read_bytes()
        except ValueError as e:
            # Builder enforces the $E800 overlay floor before producing a ROM
            # (stricter). Assert the specific builder rejection reason.
            self.assertRegex(
                str(e),
                r"(OVERRIDES extent \$[0-9A-F]+-\$[0-9A-F]+ erodes \$E800 overlay floor|reserved \$E800-\$EFFF region not all padding at \$[0-9A-F]+)",
            )
            # R36-04: still exercise an independent rejection path with a
            # synthetic intruding ROM. B2 makes verify_dev_rom() reject the
            # overlay intrusion before probe-builder's own check; either
            # rejection is acceptable (both are independent fail-closed gates).
            base = build(self.folder / 'overlay-base', root=ROOT).read_bytes()
            bad = bytearray(base)
            bad[0x800] = 0xEA  # non-padding in probe overlay window
            with self.assertRaisesRegex(ValueError,
                    r'(probe overlay|reserved \$E800-\$EFFF region not all padding)'):
                build_probe_images(bytes(bad), self.folder / 'overlay-probe-synth', root=ROOT)
            return
        self.assertEqual(int.from_bytes(rom[0x1E*3+1:0x1E*3+3], 'little'), 0xE900)
        verify_dev_rom(rom, root)  # genuinely built, so identity accepts it
        with self.assertRaisesRegex(ValueError, 'probe overlay'):
            build_probe_images(rom, self.folder / 'overlay-probe', root=root)

    def test_linked_dev_rom_keeps_overrides_out_of_probe_overlay(self):
        """Regression for the MA_COS overflow: the REAL linked DEV ROM (not a synthetic fixture) must keep
        every override below $E800, and the same overrides moved into the window must be refused."""
        from tools.diagnostics import build_probe_images
        rom = build(self.folder / 'real-overlay', root=ROOT).read_bytes()
        self.assertEqual(rom[0x800:0x1000], b'\xff' * 0x800)  # linked image: overlay window is still padding
        build_probe_images(rom, self.folder / 'real-overlay-probe', root=ROOT)  # real ROM is accepted
        mutant = self.folder / 'overlay-mutant-root'
        (mutant / 'src').mkdir(parents=True)
        shutil.copytree(ROOT / 'src', mutant / 'src', dirs_exist_ok=True)
        (mutant / 'tests' / 'integration').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'tests' / 'integration' / 'ipl_loader_rom.s',
                    mutant / 'tests' / 'integration' / 'ipl_loader_rom.s')
        (mutant / 'spec').mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / 'spec' / 'multibank_map_dev.json', mutant / 'spec' / 'multibank_map_dev.json')
        cfg_text = (ROOT / 'src' / 'bank0.cfg').read_text()
        if 'start = $E292' in cfg_text:
            cfg_text = cfg_text.replace('start = $E292', 'start = $E7F0')
        else:
            cfg_text = cfg_text.replace('OVERRIDES: load = ROM0, type = ro, optional = yes;',
                                        'OVERRIDES: load = ROM0, type = ro, start = $E7F0, optional = yes;')
        (mutant / 'src' / 'bank0.cfg').write_text(cfg_text)
        try:
            mutant_rom = build(self.folder / 'overlay-mutant', root=mutant).read_bytes()
        except ValueError as e:
            # Builder enforces the $E800 overlay floor before producing a ROM
            # (stricter). Assert the specific builder rejection reason.
            self.assertRegex(
                str(e),
                r"(OVERRIDES extent \$[0-9A-F]+-\$[0-9A-F]+ erodes \$E800 overlay floor|reserved \$E800-\$EFFF region not all padding at \$[0-9A-F]+)",
            )
            # R36-04: still exercise an independent rejection path with a
            # synthetic intruding ROM. B2 makes verify_dev_rom() reject the
            # overlay intrusion before probe-builder's own check; either
            # rejection is acceptable (both are independent fail-closed gates).
            base = build(self.folder / 'overlay-base2', root=ROOT).read_bytes()
            bad = bytearray(base)
            bad[0x900] = 0xEA  # non-padding in probe overlay window
            with self.assertRaisesRegex(ValueError,
                    r'(probe overlay|reserved \$E800-\$EFFF region not all padding)'):
                build_probe_images(bytes(bad), self.folder / 'overlay-probe-synth2', root=ROOT)
            return
        with self.assertRaisesRegex(ValueError, 'probe overlay'):
            build_probe_images(mutant_rom, self.folder / 'overlay-mutant-probe', root=mutant)

class ApiContractTests(unittest.TestCase):
    """cc65-independent API checks: no built ROM is needed, so these always run."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_names_match_documented_inventory(self):
        text = (ROOT / 'docs/api-inventory.md').read_text(encoding='utf-8')
        rows = re.findall(r'^\| `\$([0-9A-F]{2})` \| `\$[0-9A-F]+` \| `([^`]+)`', text, re.M)
        self.assertEqual([(s['id'], s['candidate_name']) for s in load_slots()],
                         [(int(i, 16), name) for i, name in rows])

    def test_psg_is_one_main_slot_with_nine_subcommands(self):
        self.assertEqual(load_slots()[0x48]['candidate_name'], 'PSG_BIOS')
        children = re.findall(r'^\| `48/([0-9A-F]{2})`', (ROOT/'docs/api-inventory.md').read_text(encoding='utf-8'), re.M)
        self.assertEqual(children, ['00', '01', '02', '03', '04', '0B', '0C', '10', '13'])

    def test_missing_tool(self):
        with patch.dict(os.environ, {'CA65': '/missing/ca65'}):
            with self.assertRaisesRegex(ValueError, 'missing tool'): build(self.folder/'missing')

    def test_invalid_mode(self):
        with self.assertRaisesRegex(ValueError, 'MODE'): build(self.folder/'invalid', 'invalid')

    def test_release_gate_missing_and_all_overrides(self):
        with self.assertRaisesRegex(ValueError, '81 unimplemented'): release_gate(set())
        with self.assertRaisesRegex(ValueError, '80 unimplemented'): release_gate({3})
        with self.assertRaisesRegex(ValueError, 'does not prove implementation'): release_gate(set(range(81)))

    def test_subdirectory_of_unrelated_repo_is_not_attributed(self):
        outer = self.folder/'outer'; outer.mkdir()
        subprocess.run(['git', '-C', str(outer), 'init', '-q'], check=True, capture_output=True)
        root = self.folder/'outer/tree'; (root/'src/overrides').mkdir(parents=True)
        for item in ('boot.s', 'bank0.cfg'):
            shutil.copy(ROOT / 'src' / item, root / 'src' / item)
        self.assertIsNone(source_provenance(root, {})['source_sha'])

    def test_bad_override_filename(self):
        root = self.folder/'bad-root'; (root/'src/overrides').mkdir(parents=True)
        (root/'src/overrides/slot_51.s').write_text('')
        with self.assertRaisesRegex(ValueError, 'Invalid override'): overrides(root)
