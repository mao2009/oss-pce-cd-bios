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
        from build_multibank_experimental import run_profile, verify_multibank
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'mb'
            run_profile(out, 'debug')
            bank0, data, dbg, ov, extra = _base(out)
            bad_body, bad_dbg = _build_variant(asm, slot=slot, bank=bank)
            badd = bytearray(data); badd[bank*8192:(bank+1)*8192] = bad_body
            eb = dict(extra); eb[bank] = (bad_body, bad_dbg)
            with self.assertRaises(ValueError) as ctx:
                verify_multibank(bank0, bytes(badd), dbg, ov, extra_banks=eb)
            self.assertIn(expected_substr, str(ctx.exception))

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
            0x34, 2, 'escapes MPR0 window')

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
            0x34, 2, 'restore not preceded by TYA')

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

if __name__ == '__main__':
    unittest.main()
