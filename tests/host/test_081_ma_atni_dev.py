"""Host model of the DEV MA_ATNI override (slot $47, Issue #81). Exhaustive over all 65,536 inputs.

Contract (LIMITED DEV-only, project's own spec in docs/81-ma-atni-contract.md; NOT the
System Card MA_ATNI ABI, which stays UNVERIFIED):
  in : X:A = signed 16-bit Q15 slope s (-32768..+32767; X high byte, A low byte).
  out: A = T[m >> 11] negated mod 256 for negative inputs (T = 17-entry minimax angle
       table below; 1 LSB = 360/256 degrees); X = $00. Y untouched, P restored.
  rounding: per-cell minimax constants (NOT round-half-up per input). Proven bounds
       vs the round-half-up oracle: exact on 31032 inputs, |err| <= 1 on 63554,
       |err| <= 2 on 65468, max |err| = 3 on 68 inputs. Zero, rails, odd symmetry and
       magnitude-monotonicity are exact. No DENY cases (atan is total over Q15).

The model mirrors src/overrides/slot_47.s: unsigned magnitude (with $8000 negating to
magnitude 32768), index h = m >> 11 (0..16), table lookup, sign negation mod 256. The
independent oracle is floor(128/pi * atan(s/32768) + 0.5) computed directly with
math.atan (no table, no index). The 17 table bytes are parsed from the assembled source
and checked for byte-exactness against the independently derived minimax-with-pins rule.

This does NOT execute the assembled bytes. The assembled routine is checked by a future
pinned-Geargrafx run (not yet written; real_core_evidence stays empty). Source-level checks
below cover the side-effect contract (ZP, stores, MPR, stack, flags) textually.
"""
import functools
import math
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from build_rom import overrides  # noqa: E402

SOURCE = ROOT / "tests" / "fixtures" / "slot_47.s"
TABLE_LABEL = "at_t17:"

K = 128.0 / math.pi  # binary-angle LSBs per radian (256 units = 2 * pi)

# Proven error bounds of the LIMITED table vs the round-half-up oracle, over all 65536
# signed inputs (measured once, asserted exhaustively below; deterministic pure math).
EXPECT_EXACT = 31032
EXPECT_WITHIN_1 = 63554
EXPECT_WITHIN_2 = 65468
EXPECT_ERR_3 = 68
EXPECT_MAXERR = 3


def oracle_angle(s):
    """Independent oracle: round(128/pi * atan(s/32768)) mod 256 (round half up, no table)."""
    if type(s) is not int or not -32768 <= s <= 32767:
        raise ValueError(f"slope must be an integer -32768..32767, got {s!r}")
    return math.floor(K * math.atan(s / 32768.0) + 0.5) & 0xFF


def oracle_mag(m):
    """Round-half-up oracle for an unsigned magnitude m in 0..32768 (no mod-256 wrap)."""
    return math.floor(K * math.atan(m / 32768.0) + 0.5)


@functools.lru_cache(maxsize=1)
def expected_table():
    """Minimax-with-pins rule from docs/81-ma-atni-contract.md, derived from the oracle only.

    Cell i (0..15) covers magnitudes [2048*i, 2048*i+2047]; cell 16 is {32768}.
    T[i] = mid-range of the oracle values the cell attains, pinned T[0] = 0 (zero
    identity) and T[15] = T[16] = 32 (rails).
    """
    table = []
    for i in range(16):
        vals = sorted({oracle_mag(m) for m in range(2048 * i, 2048 * i + 2048)})
        table.append((vals[0] + vals[-1]) // 2)
    table.append(oracle_mag(32768))
    table[0] = 0
    table[15] = 32
    return table


def table_from_source(text):
    """17 bytes after the at_t17: label in slot_47.s."""
    block = text.split(TABLE_LABEL, 1)[1]
    values = [int(h, 16) for h in re.findall(r"\$([0-9A-Fa-f]{2})\b", block)]
    if len(values) != 17:
        raise ValueError(f"at_t17 table must hold exactly 17 bytes, found {len(values)}")
    return values


def dev_atni(s, table=None):
    """Model of slot_47.s for signed slope s in -32768..32767. Returns the output byte."""
    if type(s) is not int or not -32768 <= s <= 32767:
        raise ValueError(f"slope must be an integer -32768..32767, got {s!r}")
    if table is None:
        table = TABLE
    negative = s < 0
    m = -s if negative else s  # m in 0..32768 ($8000 negates to magnitude 32768)
    mag = table[m >> 11]      # h = m >> 11 in 0..16
    return (-mag) & 0xFF if negative else mag


def circ_diff(a, b):
    """Signed circular difference of two bytes in -128..127."""
    d = (a - b) & 0xFF
    return d - 256 if d > 128 else d


def source_problems(text):
    """Structural side-effect checks on slot_47.s text. Returns problems (empty = clean)."""
    problems = []
    if "api_slot_47:" not in text:
        return ["api_slot_47 label missing"]
    if TABLE_LABEL not in text:
        return ["at_t17 table label missing"]
    body = text.split("api_slot_47:", 1)[1].split(TABLE_LABEL, 1)[0]
    code = [line.split(";", 1)[0].strip() for line in body.splitlines()]
    code = [line for line in code if line]
    if code[:2] != ["php", "cld"]:
        problems.append("entry is not php / cld")
    if code[-2:] != ["plp", "rts"]:
        problems.append("exit is not plp / rts")
    if re.search(r"\b(phy|ply)\b", "\n".join(code), re.I):
        problems.append("PHY/PLY present but Y is never used (must stay untouched)")
    code_text = "\n".join(code)
    if re.search(r"\b(tam|tma|jsr|brk|sei|cli)\b", code_text, re.I):
        problems.append("MPR, call, interrupt-mask or BRK instruction in the body")
    y_use = re.search(r"\b(ldy|sty|tay|tya|dey|iny|cpy|cpy)\b", code_text, re.I)
    if y_use:
        problems.append(f"Y register used ({y_use.group(0)}): Y must stay untouched")
    stores = re.findall(r"\bst[axyz]\s+(\S+)", code_text, re.I)
    allowed = {"$F8", "$FA"}
    bad = [s for s in stores if s.upper() not in allowed]
    if bad:
        problems.append(f"stores outside zero page $F8/$FA: {bad}")
    if re.search(r"\b(stz|inc|dec)\s+\S+", code_text, re.I):
        problems.append("read-modify-write to memory in the body")
    return problems


TABLE = None  # filled from the source below


class DevAtniModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global TABLE
        TABLE = table_from_source(SOURCE.read_text(encoding="utf-8"))
        cls.table = TABLE

    def test_table_has_17_bytes_and_matches_minimax_rule(self):
        """The source table equals the independently derived minimax-with-pins table."""
        self.assertEqual(len(self.table), 17)
        self.assertEqual(self.table, expected_table())
        self.assertEqual(self.table[0], 0)
        self.assertEqual(self.table[15], 32)
        self.assertEqual(self.table[16], 32)

    def test_table_values_lie_inside_their_cells(self):
        """Each constant lies within its cell's attained oracle range (minimax property)."""
        for i in range(16):
            attained = sorted({oracle_mag(m) for m in range(2048 * i, 2048 * i + 2048)})
            self.assertTrue(attained[0] <= self.table[i] <= attained[-1], (i, attained))
        self.assertEqual(self.table[16], oracle_mag(32768))

    def test_oracle_margin_is_far_from_rounding_ties(self):
        """Float oracle is trustworthy: no magnitude is within 1e-6 of a .5 rounding tie."""
        for m in range(0, 32769):
            x = K * math.atan(m / 32768.0)
            self.assertGreater(abs((x % 1.0) - 0.5), 1e-6, m)

    def test_all_65536_inputs_within_proven_bounds(self):
        """Exhaustive: |model - oracle| distribution equals the proven LIMITED bounds."""
        exact = within1 = within2 = err3 = 0
        maxerr = 0
        for raw in range(65536):
            s = raw - 65536 if raw >= 32768 else raw
            d = abs(circ_diff(dev_atni(s), oracle_angle(s)))
            maxerr = max(maxerr, d)
            if d == 0:
                exact += 1
            if d <= 1:
                within1 += 1
            if d <= 2:
                within2 += 1
            if d == 3:
                err3 += 1
        self.assertLessEqual(maxerr, EXPECT_MAXERR)
        self.assertEqual(exact, EXPECT_EXACT)
        self.assertEqual(within1, EXPECT_WITHIN_1)
        self.assertEqual(within2, EXPECT_WITHIN_2)
        self.assertEqual(err3, EXPECT_ERR_3)

    def test_zero_and_rails_are_exact(self):
        """0 -> 0; +32767 -> 32; -32767 -> 224; -32768 (-1.0 exactly) -> 224."""
        self.assertEqual(dev_atni(0), 0)
        self.assertEqual(oracle_angle(0), 0)
        self.assertEqual(dev_atni(32767), 32)
        self.assertEqual(dev_atni(-32767), 224)
        self.assertEqual(dev_atni(-32768), 224)
        self.assertEqual(oracle_angle(-32768), 224)

    def test_output_range_is_pm32_only(self):
        """Every output lies in 0..32 or 224..255; wider angles (e.g. 64, 128, 192) never appear.

        LIMITED means sparse: only the 16 distinct table magnitudes (and their negations)
        are produced, but zero, +32 and -32 are all attained."""
        seen = {dev_atni(raw - 65536 if raw >= 32768 else raw) for raw in range(65536)}
        allowed = set(range(0, 33)) | set(range(224, 256))
        self.assertTrue(seen <= allowed)
        self.assertEqual(seen, {v for v in TABLE} | {(-v) & 0xFF for v in TABLE})
        self.assertTrue({0, 32, 224} <= seen)

    def test_odd_symmetry_is_exact(self):
        """atni(-s) == -atni(s) mod 256 for every input (negation is exact, table included)."""
        for raw in range(65536):
            s = raw - 65536 if raw >= 32768 else raw
            if s == -32768:
                continue  # -(-32768) is out of range; checked against -32767 below
            self.assertEqual(dev_atni(-s), (-dev_atni(s)) & 0xFF, s)
        self.assertEqual(dev_atni(-32768), (-dev_atni(32767)) & 0xFF)

    def test_magnitude_monotonicity(self):
        """|angle| is non-decreasing in |slope| (both signs)."""
        prev = -1
        for m in range(0, 32768):
            mag = dev_atni(m)  # non-negative input -> 0..32
            self.assertGreaterEqual(mag, prev, m)
            prev = mag
        prev = -1
        for m in range(0, 32769):
            mag = (-dev_atni(-m)) & 0xFF  # inputs 0..-32768
            self.assertGreaterEqual(mag, prev, m)
            prev = mag

    def test_out_of_range_inputs_rejected(self):
        """Negative test: inputs outside -32768..32767 (or non-int) are rejected, never wrapped."""
        for bad in (-32769, 32768, 65536, 1.0, "0", None, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                dev_atni(bad)
            with self.assertRaises(ValueError, msg=repr(bad)):
                oracle_angle(bad)

    def test_table_mutant_is_detected(self):
        """Negative test: one wrong table byte breaks the proven distribution."""
        mutated = list(self.table)
        mutated[7] ^= 0x01
        dist = [0, 0, 0, 0]
        for raw in range(65536):
            s = raw - 65536 if raw >= 32768 else raw
            d = abs(circ_diff(dev_atni(s, table=mutated), oracle_angle(s)))
            dist[min(d, 3)] += 1
        self.assertNotEqual((dist[0], dist[0] + dist[1], dist[0] + dist[1] + dist[2], dist[3]),
                            (EXPECT_EXACT, EXPECT_WITHIN_1, EXPECT_WITHIN_2, EXPECT_ERR_3))

    def test_algorithm_mutants_are_detected(self):
        """Negative test: plausible wrong routines each break the proven distribution."""
        def no_negate(s):
            m = -s if s < 0 else s
            return TABLE[m >> 11]

        def sign_from_bit11(s):
            m = -s if s < 0 else s
            mag = TABLE[m >> 11]
            return (-mag) & 0xFF if s & 0x800 else mag  # nonsense sign bit, never set

        def coarse_index(s):
            m = -s if s < 0 else s
            fine = expected_table()
            coarse = [fine[min(i * 2, 16)] for i in range(9)]
            mag = coarse[min(m >> 12, 8)]
            return (-mag) & 0xFF if s < 0 else mag

        for name, fn in (("no_negate", no_negate),
                         ("sign_from_bit11", sign_from_bit11),
                         ("coarse_index", coarse_index)):
            exact = sum(1 for raw in range(65536)
                        if fn(raw - 65536 if raw >= 32768 else raw)
                        == oracle_angle(raw - 65536 if raw >= 32768 else raw))
            self.assertNotEqual(exact, EXPECT_EXACT, name)

    def test_source_is_clean(self):
        """The shipped routine passes the structural side-effect checks."""
        self.assertEqual(source_problems(SOURCE.read_text(encoding="utf-8")), [])

    def test_source_mutants_are_detected(self):
        """Negative test: edits to the routine text are caught."""
        good = SOURCE.read_text(encoding="utf-8")
        mutants = {
            "store_to_io": good.replace("    plp                 ; P", "    sta $2000\n    plp                 ; P", 1),
            "tam_mpr_change": good.replace("    php                 ; save caller's P",
                                           "    tam #$02\n    php                 ; save caller's P", 1),
            "no_plp": good.replace("    plp                 ; P", "    nop                 ; P", 1),
            "zp_write_c": good.replace("    stx $F8", "    stx $C0", 1),
            "jsr_call": good.replace("    plp                 ; P", "    jsr $E000\n    plp                 ; P", 1),
            "phy_added": good.replace("    cld                 ; binary",
                                      "    cld                 ; binary\n    phy", 1),
        }
        for name, text in mutants.items():
            self.assertNotEqual(text, good, name)
            self.assertTrue(source_problems(text), name)

    def test_exhaustive_fixture_matches_shipped_source(self):
        """The oracle/structural checks must judge the shipped routine text."""
        shipped = ROOT / "src" / "overrides" / "slot_47.s"
        self.assertEqual(
            SOURCE.read_text(encoding="utf-8"), shipped.read_text(encoding="utf-8"),
            "tests/fixtures/slot_47.s drifted from src/overrides/slot_47.s")

    def test_slot_47_is_a_dev_override(self):
        self.assertIn(0x47, overrides())  # promoted: DEV-only override in OVERRIDES_HI
        source = (ROOT / "src" / "overrides" / "slot_47.s").read_text(encoding="utf-8")
        self.assertIn("api_slot_47:", source)
        self.assertIn("MA_ATNI", source)
        self.assertIn("Issue #81", source)
        self.assertIn("LIMITED", source)
        self.assertIn("release_eligible: false", source)
        self.assertIn('.segment "OVERRIDES_HI"', source)
        self.assertIsNone(re.search(r"\bst[azxy]\s+\$0[0-7]\b", source, re.I))
