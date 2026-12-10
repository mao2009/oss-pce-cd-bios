"""R2-01/R3-03/Phase E: EX_DMAMOD (slot $34) public API via multibank-experimental ROM.

Public entry $E09C only (dispatcher -> bank2 body -> restore). Synthetic fixture, pinned
Geargrafx. No commercial ROM/CD/System Card. Not ABI verification/compatibility evidence.

Verifies: Carry result (not input echo), A/X/Y preservation, caller I/D/T/N/V/Z preservation
(T=0/I=1 verified domain only), SP/MPR restoration, $2243 update/no-change, VDC AR/DCR
write/no-write evidence, stack footprint, multiple MPR0/MPR6 initial values and SP bounds.
"""
import copy
import sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from environment import requires_cc65  # noqa: E402
import geargrafx_api as api  # noqa: E402
import geargrafx_dev_bcd as dev  # noqa: E402

SLOT = 0x34
ENTRY = 0xE000 + 3 * SLOT  # $E09C
BANK_BYTES = 8192

# Work RAM layout (MPR1=$F8 -> $2000-$3FFF window):
# $2200: A, $2201: X, $2202: Y, $2203: P_after_php, $2204: SP_after, $2205: MPR0
# $2206: MPR6, $2207: MPR1, $2208: MPR2, $2209: MPR3, $220A: MPR4, $220B: MPR5
# $220C: MPR7, $220D: $2243, $220E: caller_P_intended (construction proof)
# $2210-$223F: canary region (must remain unchanged)

CANARY_BASE = 0x2210
CANARY_LEN = 0x30
CANARY_BYTE = 0x5A

P_MASK_CONTRACT = 0xFF ^ 0x10  # mask B bit for PHP-observed comparison (R3-03)
DCR_MASK = 0x001F  # HuC6270 DCR mask (Geargrafx k_register_mask[0x0F]); no high-byte bits exist in model.
DCR_SENTINEL = 0x0015  # within mask, distinct from $00/$01 write values.

# The probe's compact work-RAM window is exactly $2200-$223F.  A shorter or
# longer hex string would make the index-based contract reads meaningless.
RAM_OBS_BYTES = 64
_REQUIRED_ROW_FIELDS = ("pc", "a", "x", "y", "p", "sp", "mpr", "vdc_ar", "vdc_dcr",
                       "work_ram_0200_hex")


class InvalidObservation(ValueError):
    """An observation row is missing, malformed, or incomplete: never judge a contract from it."""


def _require_uint(value, name, bits):
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidObservation(f'{name} {value!r} is not an integer')
    if not 0 <= value < (1 << bits):
        raise InvalidObservation(f'{name} {value!r} is outside 0..{(1 << bits) - 1}')
    return value


def _require_observation(row, label='cold', ram_bytes=RAM_OBS_BYTES):
    """Validate one probe row before any contract judgement (R45-01).

    Required keys, then types/ranges, then the work-RAM window length.  VDC AR
    is printed as one byte by the probe; DCR is the 16-bit register value (the
    contract masks it with DCR_MASK).  Returns the decoded work-RAM bytes.
    """
    if not isinstance(row, dict):
        raise InvalidObservation(f'{label}: row is {type(row).__name__}, want a mapping')
    missing = [k for k in _REQUIRED_ROW_FIELDS if k not in row]
    if missing:
        raise InvalidObservation(f'{label}: row missing required field(s) {missing}')
    for name, bits in (('pc', 16), ('a', 8), ('x', 8), ('y', 8), ('p', 8), ('sp', 8),
                       ('vdc_ar', 8), ('vdc_dcr', 16)):
        _require_uint(row[name], f'{label} {name}', bits)
    mpr = row['mpr']
    if not isinstance(mpr, (list, tuple)):
        raise InvalidObservation(f'{label}: mpr {mpr!r} is not a sequence')
    if len(mpr) != 8:
        raise InvalidObservation(f'{label}: mpr has {len(mpr)} entries, want 8: {mpr!r}')
    for i, value in enumerate(mpr):
        _require_uint(value, f'{label} mpr[{i}]', 8)
    ram = row['work_ram_0200_hex']
    if not isinstance(ram, str):
        raise InvalidObservation(f'{label}: work_ram_0200_hex {ram!r} is not a hex string')
    try:
        raw = bytes.fromhex(ram)
    except ValueError as error:
        raise InvalidObservation(f'{label}: work_ram_0200_hex is not valid hex: {error}') from error
    if len(raw) != ram_bytes:
        raise InvalidObservation(
            f'{label}: work_ram_0200_hex has {len(raw)} bytes, want exactly {ram_bytes}')
    return raw


def _p_byte(carry, i=1, d=0, t=0, n=0, v=0, z=0):
    p = 0x20  # bit 5 always 1 in pushed form on 65C02; we'll keep T=0 in value
    if carry: p |= 0x01
    if z: p |= 0x02
    if i: p |= 0x04
    if d: p |= 0x08
    # B bit 4 left 0 in intended P
    if t: p |= 0x20
    if v: p |= 0x40
    if n: p |= 0x80
    # ensure T=0 in verified domain
    if not t:
        p &= ~0x20
    # keep bit 5 as 1 as typical pushed representation? HuC6280 PLP takes all bits.
    # Use bit5=0 for T=0 (T is bit 5 on HuC6280).
    return p & 0xFF


def build_guest(reset, a, x, y, sp, p_intended, mpr0=0xF8, mpr6=0xF8, dcr_sentinel=DCR_SENTINEL, pre_ar=0x00):
    """Guest: set state, call public $E09C, capture results. First insn is SEI (probe requirement)."""
    dcr_lo = dcr_sentinel & 0xFF
    dcr_hi = (dcr_sentinel >> 8) & 0xFF
    code = bytearray()
    def emit(*bs): code.extend(bs)
    # SEI (required first instruction)
    emit(0x78)
    # MPR1 = $F8 work RAM
    emit(0xA9, 0xF8, 0x53, 0x02)
    # Set SP
    emit(0xA2, sp & 0xFF, 0x9A)
    # MPR sentinels
    emit(0xA9, 0xF2, 0x53, 0x04)  # MPR2
    emit(0xA9, 0xF3, 0x53, 0x08)  # MPR3
    emit(0xA9, 0xF4, 0x53, 0x10)  # MPR4
    emit(0xA9, 0xF5, 0x53, 0x20)  # MPR5
    emit(0xA9, mpr6 & 0xFF, 0x53, 0x40)  # MPR6
    # Set DCR sentinel via VDC (MPR0 must map I/O page $FF).
    emit(0xA9, 0xFF, 0x53, 0x01)  # MPR0 = $FF (I/O)
    emit(0xA9, 0x0F, 0x8D, 0x00, 0x00)  # LDA #$0F; STA $0000 (AR=15)
    emit(0xA9, dcr_lo, 0x8D, 0x02, 0x00)  # STA $0002 (DCR low)
    emit(0xA9, dcr_hi, 0x8D, 0x03, 0x00)  # STA $0003 (DCR high)
    emit(0xA9, pre_ar & 0x1F, 0x8D, 0x00, 0x00)  # STA $0000 (AR=pre_ar, for reject no-write proof)
    # Restore test MPR0 value for the API call.
    emit(0xA9, mpr0 & 0xFF, 0x53, 0x01)  # MPR0 = test value
    # Set $2243 sentinel
    emit(0xA9, 0xA5, 0x8D, 0x43, 0x22)
    # Fill canaries $2210-$223F
    emit(0xA2, CANARY_LEN - 1)  # LDX
    loop_off = len(code)
    emit(0xA9, CANARY_BYTE)
    emit(0x9D, CANARY_BASE & 0xFF, CANARY_BASE >> 8)  # STA abs,X
    emit(0xCA)  # DEX
    rel = (loop_off - (len(code) + 2)) & 0xFF  # BPL back to loop_off
    emit(0x10, rel)
    # Store intended P for construction proof
    emit(0xA9, p_intended & 0xFF, 0x8D, 0x0E, 0x22)
    # Set X, Y
    emit(0xA2, x & 0xFF)
    emit(0xA0, y & 0xFF)
    # Set A and P: push P, load A, PLP (R3-03: no PLA after PLP, no N/Z corruption)
    emit(0xA9, p_intended & 0xFF, 0x48)  # LDA #P; PHA
    emit(0xA9, a & 0xFF)                  # LDA #A
    emit(0x28)                            # PLP - sets P from stack, A preserved
    # JSR public entry
    emit(0x20, ENTRY & 0xFF, ENTRY >> 8)
    # Capture state
    emit(0x08)                            # PHP
    emit(0x8D, 0x00, 0x22)                # STA $2200
    emit(0x8E, 0x01, 0x22)                # STX $2201
    emit(0x8C, 0x02, 0x22)                # STY $2202
    emit(0x68, 0x8D, 0x03, 0x22)          # PLA; STA $2203 (P)
    emit(0xBA, 0x8E, 0x04, 0x22)          # TSX; STX $2204 (SP)
    emit(0x43, 0x01, 0x8D, 0x05, 0x22)    # TMA0; STA $2205
    emit(0x43, 0x40, 0x8D, 0x06, 0x22)    # TMA6; STA $2206
    emit(0x43, 0x02, 0x8D, 0x07, 0x22)    # TMA1; STA $2207
    emit(0x43, 0x04, 0x8D, 0x08, 0x22)    # TMA2
    emit(0x43, 0x08, 0x8D, 0x09, 0x22)    # TMA3
    emit(0x43, 0x10, 0x8D, 0x0A, 0x22)    # TMA4
    emit(0x43, 0x20, 0x8D, 0x0B, 0x22)    # TMA5
    emit(0x43, 0x80, 0x8D, 0x0C, 0x22)    # TMA7
    emit(0xAD, 0x43, 0x22, 0x8D, 0x0D, 0x22)  # LDA $2243; STA $220D
    emit(0x80, 0xFE)  # BRA -2 halt
    halt = reset + len(code) - 2
    return bytes(code), halt


class ExDmamodPublicApiR3(unittest.TestCase):
    @classmethod
    @requires_cc65
    def setUpClass(cls):
        from build_multibank_experimental import run_profile
        cls.td = tempfile.TemporaryDirectory()
        td = Path(cls.td.name)
        out = td / 'mb'
        cls.rom_path = run_profile(out, 'debug')
        cls.base = bytearray(cls.rom_path.read_bytes())
        cls.reset = int.from_bytes(cls.base[0x1FFE:0x2000], 'little')
        cls.folder = td / 'runs'
        cls.folder.mkdir()
        (cls.folder / 'original.bin').write_bytes(bytes(2352 * 32))
        cls.cue = cls.folder / 'original.cue'
        cls.cue.write_text('FILE "original.bin" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n')
        cls.probe = api.compile_probe(cls.folder)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def _run(self, name, rom_base=None, **kw):
        code, halt = build_guest(self.reset, **kw)
        variant = bytearray(self.base if rom_base is None else rom_base)
        off = self.reset - 0xE000
        variant[off:off + len(code)] = code
        rom = self.folder / f'{name}.pce'
        rom.write_bytes(variant)
        rows = dev.run_probe(self.probe, rom.resolve(), self.cue)
        cold_rows = [r for r in rows if isinstance(r, dict) and r.get('phase') == 'cold']
        if len(cold_rows) != 1:
            raise InvalidObservation(
                f'{name}: expected exactly 1 cold observation, got {len(cold_rows)}')
        return cold_rows[0], halt

    def _check_common(self, cold, halt, a, x, y, sp, p_intended, mpr0, mpr6):
        self.assertEqual(cold['pc'], halt, 'halt')
        s = bytes.fromhex(cold['work_ram_0200_hex'])
        got_a, got_x, got_y = s[0], s[1], s[2]
        got_p = s[3]
        got_sp = s[4]
        got_mpr = [s[5], s[7], s[8], s[9], s[10], s[11], s[6], s[12]]  # MPR0-7 by index
        got_2243 = s[13]
        got_p_intended = s[14]
        # construction proof
        self.assertEqual(got_p_intended, p_intended & 0xFF, 'intended P stored')
        # A/X/Y preserved
        self.assertEqual(got_a, a & 0xFF, f'A preserved (got {got_a:#x})')
        self.assertEqual(got_x, x & 0xFF, f'X preserved (got {got_x:#x})')
        self.assertEqual(got_y, y & 0xFF, f'Y preserved (got {got_y:#x})')
        # SP restored
        self.assertEqual(got_sp, sp & 0xFF, f'SP restored (got {got_sp:#x})')
        # MPRs preserved
        exp_mprs = [mpr0 & 0xFF, 0xF8, 0xF2, 0xF3, 0xF4, 0xF5, mpr6 & 0xFF, 0x00]
        self.assertEqual(got_mpr, exp_mprs, f'MPRs restored {got_mpr} != {exp_mprs}')
        self.assertEqual(cold['mpr'][0], mpr0 & 0xFF)
        self.assertEqual(cold['mpr'][6], mpr6 & 0xFF)
        self.assertEqual(cold['mpr'][7], 0)
        # I/D/T/N/V/Z preserved (mask B from PHP)
        got_flags = got_p & P_MASK_CONTRACT
        exp_flags = p_intended & P_MASK_CONTRACT & 0xFE  # exclude C
        got_flags_no_c = got_flags & 0xFE
        self.assertEqual(got_flags_no_c, exp_flags, f'flags preserved got={got_p:#x} intended={p_intended:#x}')
        # canaries
        canary = bytes.fromhex(cold['work_ram_0200_hex'])[0x10:0x10 + CANARY_LEN]
        self.assertEqual(canary, bytes([CANARY_BYTE]) * CANARY_LEN, 'canary corrupted')
        return got_p, got_2243

    def _check_vdc_dcr(self, cold, expected_dcr, expected_ar=15):
        self.assertEqual(cold['vdc_ar'], expected_ar, f'VDC AR={cold.get("vdc_ar")}')
        self.assertEqual(cold['vdc_dcr'], expected_dcr & DCR_MASK, f'VDC DCR={cold.get("vdc_dcr"):#x}')

    def _check_stack_footprint(self, cold, sp):
        # Allowed footprint: JSR(2) + dispatcher(4 pushes + 1 transient balanced + 2 JSR) + body(4 pushes)
        # Deepest S relative to entry S: S-12 (approx). Conservative allowed window: [sp-0x10, sp].
        full = bytes.fromhex(cold['work_ram_hex'])
        stack_base = 0x2100
        lo = max(0, sp - 0x14)
        hi = min(0xFF, sp)
        for i in range(0x100):
            if lo <= i <= hi:
                continue
            addr = stack_base + i
            val = full[addr - 0x2000]
            self.assertEqual(val, 0x00, f'stack byte outside footprint changed at ${addr:04X}={val:#02X} (sp={sp:#x})')


    def test_carry_matrix_and_side_effects(self):
        """R2-01/R3-03: A={00,01,02,FF} x C_in={0,1}, T=0/I=1, normal SP."""
        dcr_sentinel = DCR_SENTINEL
        for a in (0x00, 0x01, 0x02, 0xFF):
            for cin in (0, 1):
                with self.subTest(a=a, cin=cin):
                    p = _p_byte(carry=cin, i=1, d=0, t=0, n=0, v=0, z=0)
                    pre_ar = 0x00  # non-15: success proves write, reject proves no-write
                    cold, halt = self._run(
                        f'mat-{a:02x}-{cin}', a=a, x=0x34, y=0x56, sp=0xFF,
                        p_intended=p, mpr0=0xF8, mpr6=0xF8,
                        dcr_sentinel=dcr_sentinel, pre_ar=pre_ar)
                    got_p, got_2243 = self._check_common(
                        cold, halt, a=a, x=0x34, y=0x56, sp=0xFF,
                        p_intended=p, mpr0=0xF8, mpr6=0xF8)
                    expect_c = 0 if a <= 0x01 else 1
                    self.assertEqual(got_p & 0x01, expect_c, f'C result a={a:#x} cin={cin}')
                    if a <= 0x01:
                        self.assertEqual(got_2243, a, '$2243 updated on success')
                        self._check_vdc_dcr(cold, expected_dcr=a & DCR_MASK, expected_ar=15)
                    else:
                        self.assertEqual(got_2243, 0xA5, '$2243 unchanged on reject')
                        self._check_vdc_dcr(cold, expected_dcr=dcr_sentinel & DCR_MASK, expected_ar=pre_ar)
                    self._check_stack_footprint(cold, 0xFF)

    def test_caller_p_preservation_patterns(self):
        """R3-03: I/D/T/N/V/Z preserved across multiple caller P patterns (T=0,I=1)."""
        patterns = [
            dict(carry=0, i=1, d=0, t=0, n=0, v=0, z=0),
            dict(carry=1, i=1, d=1, t=0, n=1, v=1, z=1),
            dict(carry=0, i=1, d=1, t=0, n=0, v=1, z=0),
            dict(carry=1, i=1, d=0, t=0, n=1, v=0, z=1),
        ]
        for i, pat in enumerate(patterns):
            for a in (0x00, 0x02):  # one success, one reject
                with self.subTest(pat=i, a=a):
                    p = _p_byte(**pat)
                    pre_ar = 0x00
                    dcr_sentinel = DCR_SENTINEL
                    cold, halt = self._run(
                        f'p-{i}-{a:02x}', a=a, x=0xA1, y=0xB2, sp=0xFF,
                        p_intended=p, mpr0=0xF8, mpr6=0xF8,
                        dcr_sentinel=dcr_sentinel, pre_ar=pre_ar)
                    got_p, got_2243 = self._check_common(
                        cold, halt, a=a, x=0xA1, y=0xB2, sp=0xFF,
                        p_intended=p, mpr0=0xF8, mpr6=0xF8)
                    expect_c = 0 if a <= 0x01 else 1
                    self.assertEqual(got_p & 0x01, expect_c)
                    if a <= 0x01:
                        self.assertEqual(got_2243, a)
                    else:
                        self.assertEqual(got_2243, 0xA5)

    def test_mpr_init_and_sp_boundaries(self):
        """Phase E: multiple legal MPR0/MPR6 initial values, normal SP and min SP=$0C."""
        cases = [
            dict(mpr0=0xF8, mpr6=0xF8, sp=0xFF, a=0x01, cin=0),
            dict(mpr0=0x00, mpr6=0x02, sp=0xFF, a=0x00, cin=1),
            dict(mpr0=0x01, mpr6=0xF8, sp=0x0C, a=0x01, cin=1),  # min SP, success
            dict(mpr0=0xF8, mpr6=0x00, sp=0x0C, a=0x02, cin=0),  # min SP, reject
        ]
        dcr_sentinel = DCR_SENTINEL
        for i, c in enumerate(cases):
            with self.subTest(i=i, **c):
                p = _p_byte(carry=c['cin'], i=1)
                pre_ar = 0x00
                cold, halt = self._run(
                    f'bnd-{i}', a=c['a'], x=0x11, y=0x22, sp=c['sp'],
                    p_intended=p, mpr0=c['mpr0'], mpr6=c['mpr6'],
                    dcr_sentinel=dcr_sentinel, pre_ar=pre_ar)
                got_p, got_2243 = self._check_common(
                    cold, halt, a=c['a'], x=0x11, y=0x22, sp=c['sp'],
                    p_intended=p, mpr0=c['mpr0'], mpr6=c['mpr6'])
                expect_c = 0 if c['a'] <= 0x01 else 1
                self.assertEqual(got_p & 0x01, expect_c)
                if c['a'] <= 0x01:
                    self.assertEqual(got_2243, c['a'])
                    self._check_vdc_dcr(cold, expected_dcr=0xBB00 | c['a'], expected_ar=15)
                else:
                    self.assertEqual(got_2243, 0xA5)
                    self._check_vdc_dcr(cold, expected_dcr=dcr_sentinel & DCR_MASK, expected_ar=pre_ar)
                self._check_stack_footprint(cold, c['sp'])

    def _judge_mirror_mutant(self, cold, halt, a, x, y, sp, p_intended, mpr0, mpr6):
        """Judge a mirror-store mutant observation, cheapest contract checks first.

        Every earlier contract must hold before the mirror sentinel means
        anything: a malformed record or a concurrent SP/MPR/flags/Carry/VDC
        violation must never be reported as successful mutation detection.
        """
        _require_observation(cold)
        got_p, got_2243 = self._check_common(
            cold, halt, a=a, x=x, y=y, sp=sp, p_intended=p_intended, mpr0=mpr0, mpr6=mpr6)
        expect_c = 0 if a <= 0x01 else 1
        self.assertEqual(got_p & 0x01, expect_c, f'normal Carry result (P={got_p:#x})')
        self._check_vdc_dcr(cold, expected_dcr=a & DCR_MASK, expected_ar=15)
        self.assertEqual(got_2243, 0xA5,
                         'mutant detected: $2243 mirror store is missing (stale sentinel)')

    def test_mutant_mirror_write_dropped_is_detected(self):
        """Constrained mutant: STA $2243 -> NOP NOP NOP in the bank2 body.

        The VDC DCR write still happens, so only the $2243 mirror check can
        see the loss: the observed mirror must stay at its sentinel while the
        accepted mode reaches the VDC. This is a detection assertion for the
        existing contract checks, not a new API claim.
        """
        find = bytes([0x8D, 0x43, 0x22])  # STA $2243
        start = 2 * BANK_BYTES            # slot $34 body lives in bank2 at $C000
        at = self.base.find(find, start, start + 0x60)
        self.assertGreaterEqual(at, 0, 'mirror-store anchor not found in bank2')
        self.assertEqual(self.base.find(find, at + 1, start + 0x60), -1,
                         'mirror-store anchor must be unique in the body window')
        mutant = bytearray(self.base)
        mutant[at:at + len(find)] = b'\xEA' * len(find)
        p = _p_byte(carry=0, i=1)
        cold, halt = self._run(
            'mut-mirror', rom_base=mutant, a=0x01, x=0x34, y=0x56, sp=0xFF,
            p_intended=p, mpr0=0xF8, mpr6=0xF8, dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
        self._judge_mirror_mutant(cold, halt, a=0x01, x=0x34, y=0x56, sp=0xFF,
                                  p_intended=p, mpr0=0xF8, mpr6=0xF8)

    def test_mutant_judge_rejects_incomplete_or_concurrent_violations(self):
        """R45-01: the mirror sentinel alone must never be accepted as detection.

        Each case corrupts one aspect of a real mirror-only observation.  The
        mirror byte still matches its sentinel, so the old single-byte judge
        would call every one of them a successful mutation detection.
        """
        find = bytes([0x8D, 0x43, 0x22])
        start = 2 * BANK_BYTES
        at = self.base.find(find, start, start + 0x60)
        self.assertGreaterEqual(at, 0, 'mirror-store anchor not found in bank2')
        mutant = bytearray(self.base)
        mutant[at:at + len(find)] = b'\xEA' * len(find)
        p = _p_byte(carry=0, i=1)
        cold, halt = self._run(
            'mut-mirror-neg', rom_base=mutant, a=0x01, x=0x34, y=0x56, sp=0xFF,
            p_intended=p, mpr0=0xF8, mpr6=0xF8, dcr_sentinel=DCR_SENTINEL, pre_ar=0x00)
        args = dict(a=0x01, x=0x34, y=0x56, sp=0xFF, p_intended=p, mpr0=0xF8, mpr6=0xF8)

        def ram(row):
            return bytearray(bytes.fromhex(row['work_ram_0200_hex']))

        def put_ram(row, index, value):
            b = ram(row)
            b[index] = value
            row['work_ram_0200_hex'] = b.hex()

        def legacy_judge(row):
            """The pre-R45-01 assertion: only the $2243 byte, nothing else."""
            return bytes.fromhex(row['work_ram_0200_hex'])[13] == 0xA5

        # name -> (corruption, substring of the rejection that must be the cause)
        cases = {
            '14-byte RAM': (lambda r: r.update(work_ram_0200_hex=ram(r)[:14].hex()), 'want exactly 64'),
            '63-byte RAM': (lambda r: r.update(work_ram_0200_hex=ram(r)[:63].hex()), 'want exactly 64'),
            '65-byte RAM': (lambda r: r.update(work_ram_0200_hex=(ram(r) + b'\x00').hex()), 'want exactly 64'),
            'invalid hex': (lambda r: r.update(work_ram_0200_hex='zz' * RAM_OBS_BYTES), 'not valid hex'),
            'missing required value': (lambda r: r.pop('vdc_ar'), 'missing required field'),
            'bool pc': (lambda r: r.update(pc=True), 'pc True is not an integer'),
            'null vdc_dcr': (lambda r: r.update(vdc_dcr=None), 'vdc_dcr None is not an integer'),
            'short MPR': (lambda r: r.update(mpr=r['mpr'][:7]), 'mpr has 7 entries'),
            'non-int MPR entry': (lambda r: r.update(mpr=[True] + list(r['mpr'][1:])),
                                  'mpr[0] True is not an integer'),
            'mirror sentinel but bad SP': (lambda r: put_ram(r, 4, 0xFE), 'SP restored'),
            'bad MPR': (lambda r: put_ram(r, 5, 0x00), 'MPRs restored'),
            'bad A': (lambda r: put_ram(r, 0, 0x00), 'A preserved'),
            'bad X': (lambda r: put_ram(r, 1, 0x00), 'X preserved'),
            'bad Y': (lambda r: put_ram(r, 2, 0x00), 'Y preserved'),
            'bad Carry': (lambda r: put_ram(r, 3, ram(r)[3] | 0x01), 'normal Carry result'),
            'mirror missing + DCR abnormal': (lambda r: r.update(vdc_dcr=DCR_SENTINEL & DCR_MASK),
                                              'VDC DCR='),
        }
        for name, (corrupt, cause) in cases.items():
            with self.subTest(case=name):
                row = copy.deepcopy(cold)
                corrupt(row)
                try:
                    legacy_ok = legacy_judge(row)
                except ValueError:
                    legacy_ok = False  # undecodable hex: the old judge crashed, it did not accept
                if name == 'invalid hex':
                    self.assertFalse(legacy_ok)
                else:
                    self.assertTrue(legacy_ok,
                                    'old judge would accept this row (RED): mirror byte is the sentinel')
                with self.assertRaises((AssertionError, ValueError)) as caught:
                    self._judge_mirror_mutant(row, halt, **args)
                self.assertIn(cause, str(caught.exception),
                              f'rejection must be {cause!r}, not an unrelated failure')


if __name__ == '__main__':
    unittest.main()
