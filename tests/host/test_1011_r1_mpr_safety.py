"""R1-01 negative tests for multibank body MPR safety gate."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import requires_cc65  # noqa: E402

def _build_variant(asm_body, slot=0x34, bank=2):
    from build_rom import parse_dbg, executable
    from build_multibank_experimental import _bank_cfg_src, _run_ld65_for_bank
    ca65, ld65 = executable("ca65"), executable("ld65")
    tmp = Path(tempfile.mkdtemp(prefix="r1mpr-"))
    src = tmp / f"slot_{slot:02X}_bank{bank}.s"
    src.write_text('.setcpu "huc6280"\n.segment "CODE"\n'
                   f'.export api_slot_{slot:02X}\napi_slot_{slot:02X}:\n'
                   + asm_body + '\n', encoding='utf-8')
    obj = tmp / f"slot_{slot:02X}_bank{bank}.o"
    subprocess.run([ca65, str(src), '-o', str(obj), '-g'], check=True, timeout=60)
    outbin = tmp / "bank.bin"
    dbgfile = tmp / "bank.dbg"
    _run_ld65_for_bank([ld65, '-C', str(_bank_cfg_src(bank)), '-o', str(outbin),
                        '--dbgfile', str(dbgfile), str(obj)], bank)
    return outbin.read_bytes(), parse_dbg(dbgfile.read_text(encoding='utf-8'))

def _base(out):
    from build_rom import parse_dbg
    bank0 = (out/'bank0.bin').read_bytes()
    data = (out/'dev-multibank-experimental-not-compatible.pce').read_bytes()
    dbg = parse_dbg((out/'dev.dbg').read_text(encoding='utf-8'))
    extra = {}
    for p in sorted(out.glob('bank*.bin')):
        n = int(p.stem.replace('bank',''))
        if n == 0: continue
        extra[n] = (p.read_bytes(), parse_dbg((out/f'bank{n}.dbg').read_text(encoding='utf-8')))
    ov = set(json.loads((out/'manifest.json').read_text())['overridden_slots'])
    return bank0, data, dbg, ov, extra

class R1MprSafety(unittest.TestCase):
    @requires_cc65
    def _run_case(self, asm, slot, bank, expected_substr):
        from build_multibank_experimental import (run_profile, verify_multibank,
                                                  load_multibank_map,
                                                  parse_bank0_labels,
                                                  resolve_shared_routines)
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'mb'
            run_profile(out, 'debug')
            bank0, data, dbg, ov, extra = _base(out)
            ledger = load_multibank_map(ROOT / 'spec' / 'multibank_map.json')
            labels = parse_bank0_labels((out / 'dev.lbl').read_text())
            shared = resolve_shared_routines(ledger['shared_names'], labels,
                                             (0xE000, 0x10000))
            bad_body, bad_dbg = _build_variant(asm, slot=slot, bank=bank)
            badd = bytearray(data); badd[bank*8192:(bank+1)*8192] = bad_body
            eb = dict(extra); eb[bank] = (bad_body, bad_dbg)
            with self.assertRaises(ValueError) as ctx:
                verify_multibank(bank0, bytes(badd), dbg, ov, extra_banks=eb,
                                  shared_resolved=shared)
            msg = str(ctx.exception)
            if isinstance(expected_substr, (tuple, list)):
                self.assertTrue(any(s in msg for s in expected_substr),
                                f'none of {expected_substr!r} in {msg!r}')
            else:
                self.assertIn(expected_substr, msg)

    def test_reject_mpr1_tam(self):
        self._run_case('    lda #$ff\n    tam #$02\n    rts\n', 0x34, 2, 'not in slot allow contract')

    def test_reject_mpr6_tam(self):
        self._run_case('    lda #$ff\n    tam #$40\n    rts\n', 0x34, 2, 'not in slot allow contract')

    def test_reject_mpr7_tam(self):
        self._run_case('    lda #$ff\n    tam #$80\n    rts\n', 0x34, 2, 'not in slot allow contract')

    def test_reject_multibit_mask(self):
        self._run_case('    lda #$ff\n    tam #$03\n    rts\n', 0x34, 2, 'not in slot allow contract')

    def test_reject_mpr_op_in_non_allowed_slot(self):
        # slot 3F must not allow MPR0 ops
        self._run_case('    tma #$01\n    rts\n', 0x3F, 1, 'not allowed for this slot')

    def test_reject_mpr0_restore_missing(self):
        self._run_case(
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n    pla\n    rts\n',
            0x34, 2, 'never restored')

    def test_reject_restore_bypass_branch(self):
        self._run_case(
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n    bra out\n'
            '    pla\n    tam #$01\nout:\n    rts\n',
            0x34, 2, ('escapes MPR0 window', 'breaks MPR0 window control-flow contract', 'exact approved shape required'))

    def test_reject_brk_in_mpr_window(self):
        self._run_case(
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n    brk\n'
            '    pla\n    tam #$01\n    rts\n',
            0x34, 2, 'BRK inside MPR0 window')

    # R2-02 negative tests
    def test_reject_fake_restore_wrong_value(self):
        # R2-02 counterexample: restore TAM writes $FF, not saved MPR0
        self._run_case(
            '    sei\n    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    pla\n    lda #$ff\n    tam #$01\n    rts\n',
            0x34, 2, ('restore not preceded by TYA', 'exact approved shape required'))

    def test_reject_missing_sei(self):
        self._run_case(
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    pla\n    tay\n    tya\n    tam #$01\n    rts\n',
            0x34, 2, 'without prior SEI')

    def test_reject_cli_in_window(self):
        self._run_case(
            '    sei\n    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    cli\n    pla\n    tay\n    tya\n    tam #$01\n    rts\n',
            0x34, 2, 're-enables IRQ inside MPR0 window')

    def test_reject_branch_into_window(self):
        # Branch from outside window into middle of window
        self._run_case(
            '    sei\n    bra skip\n    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            'skip:\n    pla\n    tay\n    tya\n    tam #$01\n    rts\n',
            0x34, 2, 'enters MPR0 window')

    def test_reject_branch_into_window_at_switch_addr(self):
        # #1082: branch from outside lands exactly on switch_addr (TAM switch).
        self._run_case(
            '    sei\n    bra at_switch\n    tma #$01\n    pha\n    lda #$ff\n'
            'at_switch:\n    tam #$01\n    pla\n    tay\n    tya\n    tam #$01\n    rts\n',
            0x34, 2, 'enters MPR0 window')

    def test_reject_branch_into_window_at_save_addr(self):
        # #1082/#1174: branch from outside lands exactly on the pre-switch TMA
        # save, which would re-run the save (or skip the switch) and corrupt
        # MPR0. The label must sit on the TMA itself; a label after it would
        # test the following instruction instead of the save_addr boundary.
        self._run_case(
            '    sei\n    bra at_save\nat_save:\n    tma #$01\n    pha\n    lda #$ff\n'
            '    tam #$01\n    pla\n    tay\n    tya\n    tam #$01\n    rts\n',
            0x34, 2, 'enters MPR0 window')

    def test_window_rule_exact_boundaries_unit(self):
        # #1174: direct unit test of the generic MPR0-window entry rule, which
        # the strict $34 exact-shape contract cannot express positively.
        # Body at $C000: SEI; BRA target; TMA save; PHA; LDA #$FF; TAM switch;
        # PLA; TAY; TYA; TAM restore; RTS
        from build_multibank_experimental import _verify_body_mpr_window
        base = 0xC000
        code = bytes([0x78, 0x80, 0x0C, 0x43, 0x01, 0x48, 0xA9, 0xFF,
                      0x53, 0x01, 0x68, 0xA8, 0x98, 0x53, 0x01, 0x60])
        # save=$C003, switch=$C008, restore=$C00D
        mpr = [(0xC003, 'tma', 1), (0xC008, 'tam', 1), (0xC00D, 'tam', 1)]
        # The verifier expects one span per instruction (as produced by the
        # linker dbg file), not one span for the whole body.
        spans, address = [], base
        for size in (1, 2, 2, 1, 2, 2, 1, 1, 1, 2, 1):
            spans.append((address, size)); address += size
        self.assertEqual(address, base + len(code))
        # positive: branch to restore+1 is outside the window
        _verify_body_mpr_window(bytearray(code), spans, 0x3F, base, mpr)
        # negative: exactly save_addr
        bad = bytearray(code); bad[2] = 0x00  # $C001+2+0 = $C003
        with self.assertRaisesRegex(ValueError, 'enters MPR0 window'):
            _verify_body_mpr_window(bad, spans, 0x3F, base, mpr)
        # negative: exactly restore_addr
        bad = bytearray(code); bad[2] = 0x0A  # $C001+2+$0A = $C00D
        with self.assertRaisesRegex(ValueError, 'enters MPR0 window'):
            _verify_body_mpr_window(bad, spans, 0x3F, base, mpr)

    # R3-01 required negative cases (linked verifier)
    def test_r3_01_branch_after_switch_skips_pla_tay(self):
        # Case 1: BRA immediately after TAM switch to TYA before restore TAM.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    bra skip\n    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n'
            'skip:\n    tya\n    tam #$01\n    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('breaks MPR0 window control-flow contract', 'exact approved shape required'))

    def test_r3_01_cli_after_sei_before_switch(self):
        # Case 2: CLI immediately after SEI, before MPR0 switch.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    cli\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n    tam #$01\n'
            '    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('without prior SEI', 'exact approved shape required'))

    def test_r3_01_plp_before_switch_destroys_irq_mask(self):
        # Case 3a: PLP before switch destroys IRQ mask.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    plp\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n    tam #$01\n'
            '    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('without prior SEI', 'exact approved shape required'))

    def test_r3_01_plp_in_window_destroys_irq_mask(self):
        # Case 3b: PLP inside window destroys IRQ mask.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    plp\n    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n    tam #$01\n'
            '    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('re-enables IRQ inside MPR0 window', 'exact approved shape required'))

    def test_r3_01_skip_save_before_switch(self):
        # Case 4: skip MPR0 save before switch.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    lda #$ff\n    tam #$01\n'
            '    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n    tam #$01\n'
            '    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('TAM before TMA save', 'MPR0 switch not at approved sequence position', 'exact approved shape required'))

    def test_r3_01_overwrite_saved_mpr0(self):
        # Case 5: saved MPR0 overwritten with different value before restore.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    lda #$00\n    tay\n'
            '    tya\n    tam #$01\n    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, 'exact approved shape required')

    def test_r3_01_corrupt_saved_stack_slot(self):
        # Case 6: corrupt saved stack slot (extra PHA before PLA;TAY).
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    pha\n    lda #$0f\n    sta a:$0000\n    pla\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n    tam #$01\n'
            '    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, 'exact approved shape required')

    def test_r3_01_branch_directly_to_restore_skips_prep(self):
        # Case 7: direct branch to restore TAM skipping required prep.
        self._run_case(
            '    cmp #$02\n    bcs reject\n    php\n    sei\n    phy\n    pha\n'
            '    tma #$01\n    pha\n    lda #$ff\n    tam #$01\n'
            '    bra do_restore\n    lda #$0f\n    sta a:$0000\n    pla\n    tay\n    pla\n'
            '    sta $2243\n    sta a:$0002\n    pha\n    tya\n'
            'do_restore:\n    tam #$01\n    pla\n    ply\n    plp\n    clc\n    rts\n'
            'reject:\n    sec\n    rts\n',
            0x34, 2, ('breaks MPR0 window control-flow contract', 'exact approved shape required'))

if __name__ == '__main__':
    unittest.main()
