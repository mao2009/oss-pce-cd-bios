#!/usr/bin/env python3
"""Wave3 pilot W3 (writer, isolated): host-only Tier1 metamorphic/boundary tests for MATH slots.

Scope: pure-Python arithmetic oracles from PUBLIC_SPEC math truth only.
No implementation copy: this file does NOT import tools/ma_* models and does
NOT mirror src/overrides/slot_*.s step by step. Oracles are plain integer
arithmetic (``a * b``, ``//``/``%``, ``math.isqrt``, ``math.sin``/``math.cos``/
``math.atan2``) plus fixed vectors and fixed-seed random sampling.

Covered candidate slots (spec/api_slots.json):
  $3F MA_MUL8U, $40 MA_MUL8S, $41 MA_MUL16U, $4F MA_MUL16S,
  $42 MA_DIV16S, $43 MA_DIV16U,
  $44 MA_SQRT, $45 MA_SIN, $46 MA_COS, $47 MA_ATNI.

Evidence class: host-only Tier1. No ROM, no emulator, no build, no merge.
Genuine reference-BIOS ABI execution is BLOCKED_ABI / OBSERVATION_ONLY:
this file asserts only math truth and divide-by-zero SAFETY handling and
never claims BIOS parity or System Card compatibility.

Reporting contract (CI fail-closed aggregation): this file contains ZERO
``skipTest`` calls. Arithmetic-oracle validation (38 tests: MUL/DIV/SQRT/
SIN-COS/ATNI math truth) EXECUTES here and must PASS. Genuine-ABI
non-execution is recorded as host-side safety-gate PASS pins against the
authorized ledgers (``spec/api_contracts.json`` verification NOT_RUN,
``spec/dev_implementations.json`` NOT_READY, ``spec/abi1_reference_review.json``
VERIFIED 0) -- explicitly NOT ABI execution. A PASS in
``MathAbiBlockedLedgerTests`` means "ledger still says BLOCKED", never
"BIOS executed". Unlisted SKIP reasons are rejected by
``tools/ci_sharding.py`` aggregation, so BLOCKED_ABI must be pinned via
ledger assertions, never via skips or allowlist edits.

Fixed-seed random: SEED = 20261201 (recorded here; every randomized case
below derives from ``random.Random(SEED + slot_tag)`` so reruns are exact).
"""

import json
import math
import random
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SEED = 20261201

# Genuine ABI status markers. Grep-able on purpose.
BLOCKED_ABI = "BLOCKED_ABI"
OBSERVATION_ONLY = "OBSERVATION_ONLY"

U8_MAX = 0xFF
U16_MAX = 0xFFFF
U32_MAX = 0xFFFFFFFF
Q15_SCALE = 32767


# ---------------------------------------------------------------------------
# Pure-Python oracles (PUBLIC_SPEC arithmetic truth, not impl copies).
# ---------------------------------------------------------------------------

def s8(value):
    """Unsigned byte -> signed -128..127."""
    value &= 0xFF
    return value - 0x100 if value & 0x80 else value


def s16(value):
    """Unsigned halfword -> signed -32768..32767."""
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def s32(value):
    """Unsigned word -> signed -2**31..2**31-1."""
    value &= 0xFFFFFFFF
    return value - 0x100000000 if value & 0x80000000 else value


def oracle_mul8u(a, b):
    """Unsigned 8x8 -> 16-bit product. Inputs 0..255."""
    if not (0 <= a <= U8_MAX and 0 <= b <= U8_MAX):
        raise ValueError("MUL8U operands must be 0..255")
    return (a * b) & 0xFFFF


def oracle_mul8s(a, b):
    """Signed 8x8 -> 16-bit two's complement product. Inputs 0..255 encoded."""
    return (s8(a) * s8(b)) & 0xFFFF


def oracle_mul16u(a, b):
    """Unsigned 16x16 -> 32-bit product. Inputs 0..65535."""
    if not (0 <= a <= U16_MAX and 0 <= b <= U16_MAX):
        raise ValueError("MUL16U operands must be 0..65535")
    return (a * b) & U32_MAX


def oracle_mul16s(a, b):
    """Signed 16x16 -> 32-bit two's complement product. Inputs 0..65535 encoded."""
    return (s16(a) * s16(b)) & U32_MAX


def oracle_div16u(n, d):
    """Unsigned 16-bit truncating division with divide-by-zero SAFETY case.

    Returns (quotient, remainder, C, V). Divide by zero is a SAFETY case
    (no exception): quotient 0xFFFF, remainder = dividend, C=1, V=0.
    Otherwise C=0, V=0. Pure math truth: q = n // d, r = n % d.
    """
    n &= U16_MAX
    d &= U16_MAX
    if d == 0:
        return (0xFFFF, n, 1, 0)
    return (n // d, n % d, 0, 0)


def oracle_div16s(a, b):
    """Signed 16-bit truncating division (toward zero) with SAFETY cases.

    Returns (quotient_u16, remainder_u16, C, V). Divide by zero is a SAFETY
    case (no exception): quotient 0, remainder = dividend, C=1, V=0.
    The -32768 / -1 overflow saturates at 0x8000 with V=1 (C=0).
    Remainder sign follows the dividend. Pure math truth via abs()//abs().
    """
    dividend, divisor = s16(a), s16(b)
    if divisor == 0:
        return (0, dividend & U16_MAX, 1, 0)
    magnitude = abs(dividend) // abs(divisor)
    quotient = -magnitude if (dividend < 0) != (divisor < 0) else magnitude
    if quotient == 32768:  # only -32768 / -1 overflows signed 16-bit
        return (0x8000, 0, 0, 1)
    remainder = dividend - quotient * divisor
    return (quotient & U16_MAX, remainder & U16_MAX, 0, 0)


def oracle_sqrt(n):
    """Unsigned 16-bit integer square root: floor(sqrt(n)). Domain 0..65535."""
    if not (0 <= n <= U16_MAX):
        raise ValueError("SQRT input must be 0..65535")
    return math.isqrt(n)


def oracle_sin_q15(angle):
    """Binary-angle sine as signed Q15: floor(32767*sin(2*pi*a/256)+0.5).

    Domain: every angle 0..255 is valid. Range -32767..+32767; -32768 is
    never produced. Round-half-up on the magnitude; this equals
    floor(x + 0.5) for all 256 inputs because no input is an exact
    half-integer. Independent of any quarter-wave table or folding.
    """
    if not (0 <= angle <= U8_MAX):
        raise ValueError("SIN angle must be 0..255")
    return math.floor(Q15_SCALE * math.sin(2.0 * math.pi * angle / 256.0) + 0.5)


def oracle_cos_q15(angle):
    """Binary-angle cosine as signed Q15, same rounding/domain as sine."""
    if not (0 <= angle <= U8_MAX):
        raise ValueError("COS angle must be 0..255")
    return math.floor(Q15_SCALE * math.cos(2.0 * math.pi * angle / 256.0) + 0.5)


def oracle_atan2_deg(y, x):
    """Pure-math atan2 reference in degrees (math truth only, not an ABI model).

    The genuine MA_ATNI ($47) input/return contract is UNKNOWN (DEV-only
    override, ABI UNVERIFIED); any BIOS-level claim is BLOCKED_ABI /
    OBSERVATION_ONLY. This oracle only pins generic quadrant/monotonic
    properties of math.atan2 for domain reasoning.
    Returns None for the undefined (0, 0) origin case.
    """
    if x == 0 and y == 0:
        return None
    return math.degrees(math.atan2(y, x))


# ---------------------------------------------------------------------------
# MUL fixed vectors (boundary truth).
# ---------------------------------------------------------------------------

MUL8U_FIXED = (
    (0x00, 0x00, 0x0000), (0x00, 0xFF, 0x0000), (0xFF, 0x00, 0x0000),
    (0x01, 0x01, 0x0001), (0x01, 0xFF, 0x00FF), (0xFF, 0x01, 0x00FF),
    (0x80, 0x02, 0x0100), (0x10, 0x10, 0x0100), (0xFF, 0xFF, 0xFE01),
    (0x7F, 0x7F, 0x3F01), (0x80, 0x80, 0x4000), (0xFE, 0x02, 0x01FC),
)

MUL8S_FIXED = (
    # ((a, b) signed, expected u16 product)
    ((-128, -128), 0x4000), ((-128, 127), 0xC080), ((127, -128), 0xC080),
    ((-128, -1), 0x0080), ((-1, -1), 0x0001), ((-1, 1), 0xFFFF),
    ((127, 127), 0x3F01), ((1, -128), 0xFF80), ((0, -128), 0x0000),
    ((-128, 0), 0x0000), ((1, 1), 0x0001),
)

MUL16U_FIXED = (
    (0x0000, 0x0000, 0x00000000), (0x0000, 0xFFFF, 0x00000000),
    (0xFFFF, 0x0000, 0x00000000), (0x0001, 0x0001, 0x00000001),
    (0x0001, 0xFFFF, 0x0000FFFF), (0xFFFF, 0x0001, 0x0000FFFF),
    (0xFFFF, 0xFFFF, 0xFFFE0001), (0x8000, 0x8000, 0x40000000),
    (0x8000, 0x0002, 0x00010000), (0x00FF, 0x0100, 0x0000FF00),
    (0x1234, 0x0100, 0x00123400), (0x8001, 0x0002, 0x00010002),
)

MUL16S_FIXED = (
    # ((a, b) signed, expected u32 product)
    ((-32768, -32768), 0x40000000), ((-32768, 32767), 0xC0008000),
    ((32767, -32768), 0xC0008000), ((32767, 32767), 0x3FFF0001),
    ((-1, -1), 0x00000001), ((-1, 1), 0xFFFFFFFF),
    ((-1, 32767), 0xFFFF8001), ((-32768, -1), 0x00008000),
    ((-32768, 1), 0xFFFF8000), ((1, 1), 0x00000001),
    ((0, -32768), 0x00000000), ((-32768, 0), 0x00000000),
)


class Mul8UTests(unittest.TestCase):
    """MA_MUL8U ($3F) math truth: unsigned 8x8 -> 16-bit. Genuine ABI: BLOCKED."""

    def test_fixed_vectors(self):
        for a, b, want in MUL8U_FIXED:
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul8u(a, b), want)

    def test_max_product_boundary(self):
        self.assertEqual(oracle_mul8u(0xFF, 0xFF), 0xFE01)  # 65025
        self.assertLessEqual(oracle_mul8u(0xFF, 0xFF), 0xFFFF)

    def test_commutativity_metamorphic(self):
        rng = random.Random(SEED + 0x3F)
        for _ in range(300):
            a, b = rng.randrange(256), rng.randrange(256)
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul8u(a, b), oracle_mul8u(b, a))

    def test_zero_annihilator_and_identity(self):
        rng = random.Random(SEED + 0x3F01)
        for _ in range(100):
            a = rng.randrange(256)
            self.assertEqual(oracle_mul8u(a, 0), 0)
            self.assertEqual(oracle_mul8u(0, a), 0)
            self.assertEqual(oracle_mul8u(a, 1), a)
            self.assertEqual(oracle_mul8u(1, a), a)

    def test_repeated_addition_agrees(self):
        # Independent of a*b: X additions of A in a 16-bit accumulator.
        for a, b in ((0, 0), (7, 13), (255, 255), (128, 3), (17, 200)):
            acc = 0
            for _ in range(b):
                acc = (acc + a) & 0xFFFF
            self.assertEqual(oracle_mul8u(a, b), acc, (a, b))


class Mul8STests(unittest.TestCase):
    """MA_MUL8S ($40) math truth: signed 8x8 -> 16-bit. Genuine ABI: BLOCKED."""

    def test_fixed_vectors(self):
        for (a, b), want in MUL8S_FIXED:
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul8s(a & 0xFF, b & 0xFF), want)

    def test_range_and_sign_truth(self):
        for a in range(256):
            for b in (0x00, 0x01, 0x7F, 0x80, 0xFF):
                got = oracle_mul8s(a, b)
                self.assertEqual(s16(got), s8(a) * s8(b), (a, b))
        self.assertEqual(s16(oracle_mul8s(0x80, 0x80)), 16384)
        self.assertEqual(s16(oracle_mul8s(0x80, 0x7F)), -16256)

    def test_commutativity_and_negation_metamorphic(self):
        rng = random.Random(SEED + 0x40)
        for _ in range(300):
            a, b = rng.randrange(256), rng.randrange(256)
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul8s(a, b), oracle_mul8s(b, a))
                # (-a)*b == -(a*b) mod 2**16
                neg_a = (-s8(a)) & 0xFF
                self.assertEqual(oracle_mul8s(neg_a, b),
                                 (-s16(oracle_mul8s(a, b))) & 0xFFFF)


class Mul16UTests(unittest.TestCase):
    """MA_MUL16U ($41) math truth: unsigned 16x16 -> 32-bit. Genuine ABI: BLOCKED."""

    def test_fixed_vectors(self):
        for a, b, want in MUL16U_FIXED:
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul16u(a, b), want)

    def test_max_boundary(self):
        self.assertEqual(oracle_mul16u(0xFFFF, 0xFFFF), 0xFFFE0001)
        self.assertLessEqual(oracle_mul16u(0xFFFF, 0xFFFF), 0xFFFFFFFF)

    def test_commutativity_metamorphic(self):
        rng = random.Random(SEED + 0x41)
        edges = (0x0000, 0x0001, 0x0002, 0x00FF, 0x0100, 0x7FFF,
                 0x8000, 0x8001, 0xFFFE, 0xFFFF, 0x5555, 0xAAAA, 0x1234)
        pairs = [(a, b) for a in edges for b in edges]
        pairs += [(rng.randrange(65536), rng.randrange(65536)) for _ in range(300)]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul16u(a, b), oracle_mul16u(b, a))
                self.assertEqual(oracle_mul16u(a, b), (a * b) & U32_MAX)

    def test_distributive_metamorphic(self):
        rng = random.Random(SEED + 0x4101)
        for _ in range(100):
            a = rng.randrange(65536)
            b = rng.randrange(65536)
            c = rng.randrange(65536)
            with self.subTest(a=a, b=b, c=c):
                # a*(b+c) mod 2**32 == a*b + a*c mod 2**32 (lower 16 bits of b+c wrap)
                lhs = oracle_mul16u(a, (b + c) & U16_MAX)
                rhs = (oracle_mul16u(a, b) + oracle_mul16u(a, c)) & U32_MAX
                # b+c may overflow 16 bits; compare against full-integer truth masked
                self.assertEqual(lhs, (a * ((b + c) & U16_MAX)) & U32_MAX)
                self.assertEqual(rhs, (a * b + a * c) & U32_MAX)

    def test_zero_identity(self):
        rng = random.Random(SEED + 0x4102)
        for _ in range(50):
            a = rng.randrange(65536)
            self.assertEqual(oracle_mul16u(a, 0), 0)
            self.assertEqual(oracle_mul16u(a, 1), a)


class Mul16STests(unittest.TestCase):
    """MA_MUL16S ($4F) math truth: signed 16x16 -> 32-bit. Genuine ABI: BLOCKED."""

    def test_fixed_vectors(self):
        for (a, b), want in MUL16S_FIXED:
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul16s(a & 0xFFFF, b & 0xFFFF), want)

    def test_range_truth(self):
        rng = random.Random(SEED + 0x4F)
        edges = (0x0000, 0x0001, 0xFFFF, 0x0002, 0xFFFE, 0x7FFF,
                 0x8001, 0x8000, 0x00FF, 0x0100, 0xFF00, 0x5555, 0xAAAA)
        pairs = [(a, b) for a in edges for b in edges]
        pairs += [(rng.randrange(65536), rng.randrange(65536)) for _ in range(300)]
        for a, b in pairs:
            with self.subTest(a=a, b=b):
                got = oracle_mul16s(a, b)
                self.assertEqual(s32(got), s16(a) * s16(b))
                self.assertTrue(-1073709056 <= s32(got) <= 0x40000000)

    def test_commutativity_and_negation_metamorphic(self):
        rng = random.Random(SEED + 0x4F01)
        for _ in range(200):
            a, b = rng.randrange(65536), rng.randrange(65536)
            with self.subTest(a=a, b=b):
                self.assertEqual(oracle_mul16s(a, b), oracle_mul16s(b, a))
                neg_a = (-s16(a)) & 0xFFFF
                self.assertEqual(s32(oracle_mul16s(neg_a, b)),
                                 -s32(oracle_mul16s(a, b)))


class DivSafetyTests(unittest.TestCase):
    """MA_DIV16S ($42) / MA_DIV16U ($43) math truth + divide-by-zero SAFETY.

    Genuine BIOS flag/register ABI: BLOCKED_ABI. Only the arithmetic identity
    (q*b+r == a, |r| < |b|, r sign follows dividend) and the SAFETY handling
    (no exception on divisor 0) are asserted here.
    """

    def test_div16u_fixed_vectors(self):
        cases = {
            (0x0000, 0x0001): (0x0000, 0x0000), (0x0001, 0x0001): (0x0001, 0x0000),
            (0xFFFF, 0x0001): (0xFFFF, 0x0000), (0xFFFF, 0xFFFF): (0x0001, 0x0000),
            (0xFFFE, 0xFFFF): (0x0000, 0xFFFE), (0x8000, 0x0002): (0x4000, 0x0000),
            (0x1000, 0x0003): (0x0555, 0x0001), (0x00FF, 0x0100): (0x0000, 0x00FF),
        }
        for (n, d), (q, r) in cases.items():
            with self.subTest(n=n, d=d):
                got_q, got_r, c, v = oracle_div16u(n, d)
                self.assertEqual((got_q, got_r, c, v), (q, r, 0, 0))

    def test_div16u_divide_by_zero_is_safety_case(self):
        # SAFETY: must not raise; defined sentinel (q=0xFFFF, r=dividend, C=1).
        for n in (0x0000, 0x0001, 0xFFFF, 0x8000, 0x7FFF, 0x1234):
            with self.subTest(n=n):
                got = oracle_div16u(n, 0)
                self.assertEqual(got, (0xFFFF, n, 1, 0))
        # No ZeroDivisionError may escape the oracle on any dividend.
        rng = random.Random(SEED + 0x4300)
        for _ in range(50):
            n = rng.randrange(65536)
            try:
                q, r, c, v = oracle_div16u(n, 0)
            except ZeroDivisionError:
                self.fail("DIV16U oracle raised on divisor 0: must be SAFETY case")
            self.assertEqual((q, r, c), (0xFFFF, n, 1))

    def test_div16u_identity_and_remainder_bound(self):
        rng = random.Random(SEED + 0x43)
        values = [0x0000, 0x0001, 0x00FF, 0x0100, 0x1234, 0x7FFF,
                  0x8000, 0xFFFE, 0xFFFF, 0xABCD]
        values += [rng.randrange(65536) for _ in range(40)]
        for n in values:
            for d in values:
                if d == 0:
                    continue
                with self.subTest(n=n, d=d):
                    q, r, c, v = oracle_div16u(n, d)
                    self.assertEqual(q, n // d)
                    self.assertEqual(r, n % d)
                    self.assertEqual(q * d + r, n)
                    self.assertLess(r, d)
                    self.assertEqual((c, v), (0, 0))

    def test_div16s_fixed_vectors(self):
        cases = {
            (7, 2): (3, 1), (-7, 2): (-3, -1), (7, -2): (-3, 1),
            (-7, -2): (3, -1), (0, 5): (0, 0), (-1, 2): (0, -1),
            (32767, 1): (32767, 0),
        }
        for (a, b), (q, r) in cases.items():
            with self.subTest(a=a, b=b):
                got_q, got_r, c, v = oracle_div16s(a & 0xFFFF, b & 0xFFFF)
                self.assertEqual((got_q, got_r, c, v),
                                 (q & 0xFFFF, r & 0xFFFF, 0, 0))

    def test_div16s_divide_by_zero_is_safety_case(self):
        # SAFETY: must not raise; sentinel q=0, r=dividend, C=1, V=0.
        for a in (0, 1, 0xFFFF, 0x8000, 0x7FFF):
            with self.subTest(a=a):
                self.assertEqual(oracle_div16s(a, 0), (0, a, 1, 0))
        rng = random.Random(SEED + 0x4200)
        for _ in range(50):
            a = rng.randrange(65536)
            try:
                got = oracle_div16s(a, 0)
            except ZeroDivisionError:
                self.fail("DIV16S oracle raised on divisor 0: must be SAFETY case")
            self.assertEqual(got, (0, a, 1, 0))

    def test_div16s_overflow_and_identity(self):
        self.assertEqual(oracle_div16s(0x8000, 0x0001)[:4], (0x8000, 0, 0, 0))
        self.assertEqual(oracle_div16s(0x8000, 0xFFFF)[:4], (0x8000, 0, 0, 1))
        self.assertEqual(oracle_div16s(0x8000, 0x8000)[:4], (1, 0, 0, 0))
        rng = random.Random(SEED + 0x42)
        values = [-32768, -32767, -256, -7, -2, -1, 0, 1, 2, 7,
                  255, 16384, 32766, 32767]
        values += [rng.randint(-32768, 32767) for _ in range(40)]
        for a in values:
            for b in values:
                if b == 0:
                    continue
                with self.subTest(a=a, b=b):
                    q, r, c, v = oracle_div16s(a & 0xFFFF, b & 0xFFFF)
                    self.assertEqual(c, 0)
                    if v:
                        self.assertEqual((a, b), (-32768, -1))
                        continue
                    qs, rs = s16(q), s16(r)
                    self.assertEqual(qs * b + rs, a)
                    self.assertLess(abs(rs), abs(b))
                    self.assertTrue(rs == 0 or (rs < 0) == (a < 0))


class SqrtDomainTests(unittest.TestCase):
    """MA_SQRT ($44) domain checks: floor(sqrt(n)) for n in 0..65535."""

    def test_fixed_boundaries(self):
        self.assertEqual(oracle_sqrt(0), 0)
        self.assertEqual(oracle_sqrt(1), 1)
        self.assertEqual(oracle_sqrt(2), 1)
        self.assertEqual(oracle_sqrt(3), 1)
        self.assertEqual(oracle_sqrt(4), 2)
        self.assertEqual(oracle_sqrt(0xFFFF), 255)  # 255^2=65025 <= 65535 < 256^2
        self.assertEqual(oracle_sqrt(65025), 255)
        self.assertEqual(oracle_sqrt(65024), 254)

    def test_perfect_squares(self):
        for k in (0, 1, 2, 15, 16, 100, 200, 254, 255):
            with self.subTest(k=k):
                self.assertEqual(oracle_sqrt(k * k), k)

    def test_bracketing_metamorphic(self):
        rng = random.Random(SEED + 0x44)
        cases = [0, 1, 2, 3, 4, 8, 15, 16, 24, 35, 99, 100, 101,
                 1000, 32768, 65024, 65025, 65535]
        cases += [rng.randrange(65536) for _ in range(300)]
        for n in cases:
            with self.subTest(n=n):
                s = oracle_sqrt(n)
                self.assertLessEqual(s * s, n)
                self.assertGreater((s + 1) * (s + 1), n)
                self.assertTrue(0 <= s <= 255)
                self.assertEqual(s, math.isqrt(n))

    def test_monotonic_metamorphic(self):
        rng = random.Random(SEED + 0x4401)
        for _ in range(200):
            a = rng.randrange(65535)
            with self.subTest(a=a):
                self.assertLessEqual(oracle_sqrt(a), oracle_sqrt(a + 1))

    def test_out_of_domain_rejected(self):
        for bad in (-1, 65536, 1 << 32):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    oracle_sqrt(bad)


class SinCosDomainTests(unittest.TestCase):
    """MA_SIN ($45) / MA_COS ($46) domain checks: 256 binary-angle steps.

    Only generic Q15 math truth is asserted (cardinals, range, symmetry,
    sin/cos identity, circle bound). Register/flag/stack ABI: BLOCKED_ABI.
    """

    def test_domain_and_range(self):
        for a in range(256):
            with self.subTest(a=a):
                s, c = oracle_sin_q15(a), oracle_cos_q15(a)
                self.assertTrue(-32767 <= s <= 32767, a)
                self.assertTrue(-32767 <= c <= 32767, a)
                self.assertNotEqual(s, -32768)
                self.assertNotEqual(c, -32768)

    def test_cardinal_angles(self):
        self.assertEqual(oracle_sin_q15(0), 0)
        self.assertEqual(oracle_sin_q15(64), 32767)
        self.assertEqual(oracle_sin_q15(128), 0)
        self.assertEqual(oracle_sin_q15(192), -32767)
        self.assertEqual(oracle_cos_q15(0), 32767)
        self.assertEqual(oracle_cos_q15(64), 0)
        self.assertEqual(oracle_cos_q15(128), -32767)
        self.assertEqual(oracle_cos_q15(192), 0)

    def test_cos_is_shifted_sin_metamorphic(self):
        for a in range(256):
            with self.subTest(a=a):
                self.assertEqual(oracle_cos_q15(a), oracle_sin_q15((a + 64) & 0xFF))

    def test_half_turn_negation_metamorphic(self):
        for a in range(256):
            with self.subTest(a=a):
                self.assertEqual(oracle_sin_q15((a + 128) & 0xFF),
                                 -oracle_sin_q15(a))
                self.assertEqual(oracle_cos_q15((a + 128) & 0xFF),
                                 -oracle_cos_q15(a))

    def test_circle_bound_metamorphic(self):
        # Quantized Q15: s^2 + c^2 stays near 32767^2 (observed max |err| 31359).
        for a in range(256):
            with self.subTest(a=a):
                s, c = oracle_sin_q15(a), oracle_cos_q15(a)
                self.assertLessEqual(abs(s * s + c * c - Q15_SCALE * Q15_SCALE), 40000)

    def test_fixed_seed_random_sample_matches_direct_math(self):
        rng = random.Random(SEED + 0x45)
        for _ in range(100):
            a = rng.randrange(256)
            with self.subTest(a=a):
                want_s = math.floor(Q15_SCALE * math.sin(2.0 * math.pi * a / 256.0) + 0.5)
                want_c = math.floor(Q15_SCALE * math.cos(2.0 * math.pi * a / 256.0) + 0.5)
                self.assertEqual(oracle_sin_q15(a), want_s)
                self.assertEqual(oracle_cos_q15(a), want_c)

    def test_out_of_domain_rejected(self):
        for bad in (-1, 256, 512):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    oracle_sin_q15(bad)
                with self.assertRaises(ValueError):
                    oracle_cos_q15(bad)


class AtniDomainTests(unittest.TestCase):
    """MA_ATNI ($47) domain reasoning: pure math truth only.

    The genuine MA_ATNI input/quadrant/return contract is UNKNOWN (DEV-only
    override in spec/dev_implementations.json). Every BIOS-parity assertion
    here is BLOCKED_ABI / OBSERVATION_ONLY; only generic atan2 properties are
    checked.
    """

    def test_origin_is_undefined_safety(self):
        self.assertIsNone(oracle_atan2_deg(0, 0))

    def test_cardinal_axes_math_truth(self):
        self.assertEqual(oracle_atan2_deg(0, 1), 0.0)
        self.assertEqual(oracle_atan2_deg(1, 0), 90.0)
        self.assertEqual(oracle_atan2_deg(0, -1), 180.0)
        self.assertEqual(oracle_atan2_deg(-1, 0), -90.0)

    def test_quadrant_signs_math_truth(self):
        self.assertTrue(0.0 < oracle_atan2_deg(1, 1) < 90.0)
        self.assertTrue(90.0 < oracle_atan2_deg(1, -1) < 180.0)
        self.assertTrue(-180.0 < oracle_atan2_deg(-1, -1) < -90.0)
        self.assertTrue(-90.0 < oracle_atan2_deg(-1, 1) < 0.0)
        self.assertAlmostEqual(oracle_atan2_deg(1, 1), 45.0)

    def test_odd_symmetry_and_scale_metamorphic(self):
        rng = random.Random(SEED + 0x47)
        for _ in range(100):
            x = rng.randint(-1000, 1000)
            y = rng.randint(-1000, 1000)
            if x == 0 and y == 0:
                continue
            with self.subTest(x=x, y=y):
                # Odd in y, even-ish in x up to the branch cut; scale invariant.
                self.assertAlmostEqual(oracle_atan2_deg(-y, x),
                                       -oracle_atan2_deg(y, x))
                self.assertAlmostEqual(oracle_atan2_deg(2 * y, 2 * x),
                                       oracle_atan2_deg(y, x))


class MathAbiBlockedLedgerTests(unittest.TestCase):
    """MATH genuine-ABI state: BLOCKED_ABI / OBSERVATION_ONLY ledger PIN.

    Host-side safety-gate PIN, explicitly NOT ABI execution. Each test
    PASSES iff the authorized ledger still records the MATH ABI as
    un-runnable (``spec/api_contracts.json`` contract UNKNOWN +
    verification NOT_RUN with zero executed callee evidence;
    ``spec/dev_implementations.json`` NOT_READY with null approval).
    A PASS here means "still blocked", never "BIOS executed".
    Genuine reference-BIOS callee execution remains NOT_RUN; this file
    performs none and claims no System Card parity.
    """

    # spec/api_contracts.json slot numbers for the MATH group.
    MUL_SLOTS = (0x3F, 0x40, 0x41, 0x4F)
    DIV_SLOTS = (0x42, 0x43)
    SQRT_SLOTS = (0x44,)
    SINCOS_SLOTS = (0x45, 0x46)
    ATNI_SLOTS = (0x47,)
    MATH_SLOTS = MUL_SLOTS + DIV_SLOTS + SQRT_SLOTS + SINCOS_SLOTS + ATNI_SLOTS
    # spec/dev_implementations.json ids mirror the same candidates.
    DEV_MUL_IDS = (63, 64, 65, 79)
    DEV_DIV_IDS = (66, 67)
    DEV_SQRT_IDS = (68,)
    DEV_SINCOS_IDS = (69, 70)
    DEV_ATNI_IDS = (71,)

    @staticmethod
    def _load_api_contracts():
        path = ROOT / "spec" / "api_contracts.json"
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _load_dev_ledger():
        path = ROOT / "spec" / "dev_implementations.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def _assert_api_slot_blocked(self, contracts, slot, allow_hypothesis=True):
        apis = contracts["apis"]
        self.assertLess(slot, len(apis), f"slot {slot:#04x} missing from ledger")
        api = apis[slot]
        allowed = ("UNKNOWN", "HYPOTHESIS") if allow_hypothesis else ("UNKNOWN",)
        for field, claim in api["contract"].items():
            self.assertIn(
                claim.get("status"), allowed,
                f"{BLOCKED_ABI}: slot {slot:#04x} field {field} must stay in {allowed}, "
                f"got {claim.get('status')!r} ({OBSERVATION_ONLY}, no callee fact)",
            )
        self.assertEqual(
            api.get("verification"),
            {"status": "NOT_RUN", "executed_callee": False, "evidence": []},
            f"{BLOCKED_ABI}: slot {slot:#04x} verification must stay NOT_RUN "
            f"with zero callee evidence ({OBSERVATION_ONLY})",
        )

    def _assert_dev_slot_blocked(self, ledger, dev_id, allowed_abi, allow_callable=False):
        by_id = {entry["id"]: entry for entry in ledger["slots"]}
        self.assertIn(dev_id, by_id, f"dev slot {dev_id} missing from ledger")
        entry = by_id[dev_id]
        if allow_callable and entry.get("state") == "DEV_CALLABLE":
            import tools.dev_implementations as _dev  # noqa: E402
            self.assertTrue(_dev._owner_approved(entry))
            for kind in ("host_evidence", "real_core_evidence"):
                self.assertTrue(entry.get(kind))
        else:
            self.assertEqual(entry.get("state"), "NOT_READY",
                              f"{BLOCKED_ABI}: dev slot {dev_id} must stay NOT_READY")
        contract = entry.get("abi_contract") or {}
        self.assertIn(contract.get("status"), allowed_abi,
                      f"{BLOCKED_ABI}: dev slot {dev_id} abi must stay in {allowed_abi}")
        if entry.get("state") != "DEV_CALLABLE":
            approval = entry.get("approval") or {}
            self.assertIsNone(approval.get("approved_by"),
                               f"dev slot {dev_id} must stay unapproved")
            self.assertIsNone(approval.get("review_ref"),
                               f"dev slot {dev_id} must stay unapproved")

    def test_mul_register_abi_is_blocked(self):
        contracts = self._load_api_contracts()
        ledger = self._load_dev_ledger()
        for slot in self.MUL_SLOTS:
            with self.subTest(slot=hex(slot)):
                self._assert_api_slot_blocked(contracts, slot)
        for dev_id in self.DEV_MUL_IDS:
            with self.subTest(dev_id=dev_id):
                self._assert_dev_slot_blocked(ledger, dev_id, {"PROJECT_SPEC_ONLY"}, allow_callable=True)
        self.assertIs(False, ledger.get("release_eligible"),
                      "dev ledger release_eligible must stay false")

    def test_div_flag_abi_is_blocked(self):
        contracts = self._load_api_contracts()
        ledger = self._load_dev_ledger()
        for slot in self.DIV_SLOTS:
            with self.subTest(slot=hex(slot)):
                self._assert_api_slot_blocked(contracts, slot)
        for dev_id in self.DEV_DIV_IDS:
            with self.subTest(dev_id=dev_id):
                self._assert_dev_slot_blocked(ledger, dev_id, {"PROJECT_SPEC_ONLY"}, allow_callable=True)
        # spec/api_slots.json carries candidate names only: slots 66/67
        # define no flag/register/div-zero contract, so the oracle div-zero
        # sentinels asserted above stay project SAFETY pins, not ABI claims.
        api_slots = json.loads((ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
        names = {entry["id"]: entry.get("candidate_name") for entry in api_slots["slots"]}
        self.assertEqual(names.get(66), "MA_DIV16S")
        self.assertEqual(names.get(67), "MA_DIV16U")
        for entry in api_slots["slots"]:
            if entry["id"] in (66, 67):
                self.assertEqual(set(entry.keys()), {"id", "candidate_name"},
                                 "api_slots 66/67 must carry no ABI contract")

    def test_sqrt_register_abi_is_blocked(self):
        contracts = self._load_api_contracts()
        ledger = self._load_dev_ledger()
        for slot in self.SQRT_SLOTS:
            with self.subTest(slot=hex(slot)):
                self._assert_api_slot_blocked(contracts, slot)
        for dev_id in self.DEV_SQRT_IDS:
            with self.subTest(dev_id=dev_id):
                self._assert_dev_slot_blocked(ledger, dev_id, {"UNKNOWN"}, allow_callable=True)

    def test_sin_cos_register_abi_is_blocked(self):
        contracts = self._load_api_contracts()
        ledger = self._load_dev_ledger()
        for slot in self.SINCOS_SLOTS:
            with self.subTest(slot=hex(slot)):
                self._assert_api_slot_blocked(contracts, slot)
        for dev_id in self.DEV_SINCOS_IDS:
            with self.subTest(dev_id=dev_id):
                self._assert_dev_slot_blocked(ledger, dev_id, {"UNKNOWN"}, allow_callable=True)

    def test_atni_full_abi_is_blocked(self):
        contracts = self._load_api_contracts()
        ledger = self._load_dev_ledger()
        for slot in self.ATNI_SLOTS:
            with self.subTest(slot=hex(slot)):
                self._assert_api_slot_blocked(contracts, slot, allow_hypothesis=False)
        by_id = {entry["id"]: entry for entry in ledger["slots"]}
        implementation = by_id[71].get("implementation") or {}
        self.assertEqual(implementation.get("source"), "src/overrides/slot_47.s",
                         f"{BLOCKED_ABI}: MA_ATNI ($47) DEV body must stay the DEV-only override")
        for dev_id in self.DEV_ATNI_IDS:
            with self.subTest(dev_id=dev_id):
                self._assert_dev_slot_blocked(ledger, dev_id, {"UNKNOWN"}, allow_callable=False)
        # Global gate: genuine reference ABI VERIFIED stays 0; the MATH
        # verification above stays NOT_RUN, so no callee PASS exists.
        review = json.loads((ROOT / "spec" / "abi1_reference_review.json").read_text(encoding="utf-8"))
        self.assertEqual(review.get("summary", {}).get("reference_abi_verified"), 0,
                          "reference_abi_verified must stay 0")
        self.assertIs(False, review.get("release_eligible"),
                      "abi1 review release_eligible must stay false")


if __name__ == "__main__":
    unittest.main()
