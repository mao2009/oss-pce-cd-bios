"""HYPOTHESIS-ONLY host model for slot $50 MA_DIV8U / MA_CBASIS (Issue #90).

This is NOT a verified System Card ABI and NOT an implemented DEV override. It exists
as an independent contract-verification *base* so that a future, license-clean,
genuinely-executed measurement can be compared against a written-down hypothesis.

Status: HYPOTHESIS. The two published names (Zeograd: MA_CBASIS base conversion;
Stum: MA_DIV8U 8-bit division) conflict on slot $50 and no System Card 3.0
executable callee has been observed. Every field below is a *candidate* project
hypothesis, never a reference fact. Do not treat outputs as compatibility evidence.
"""

# Hypothesis status; must stay HYPOTHESIS until genuine System Card 3.0 evidence.
ABI_STATUS = "HYPOTHESIS"
REFERENCE_ABI_VERIFIED = False
MA_CBASIS_IN_SCOPE = False  # radix conversion explicitly out of scope

# Candidate semantics (HYPOTHESIS): unsigned 8-bit division, truncating.
# Divide-by-zero: quotient 0xFF, remainder = dividend, C=1, V=0 (mirrors the
# slot $43 16-bit convention as an 8-bit analogue; itself unverified for $50).
EDGE_PAIRS = [
    (0x00, 0x01), (0xFF, 0x01), (0xFF, 0xFF), (0xFF, 0x02), (0x07, 0x03),
    (0x00, 0x00), (0x01, 0x00), (0x7B, 0x00), (0xFF, 0x00),
]


def hypothesis(dividend, divisor):
    """Return (quotient, remainder, C, V, N, Z) under the HYPOTHESIS semantics.

    Independent oracle is Python integer division (n // d, n % d). This function
    is a hypothesis, not a reference ABI.
    """
    n, d = dividend & 0xFF, divisor & 0xFF
    if d == 0:
        q, r, c = 0xFF, n, 1
    else:
        q, r, c = n // d, n % d, 0
    return q, r, c, 0, (q >> 7) & 1, int(q == 0)


def check_case(dividend, divisor, observed):
    """Mismatch strings for one case; observed = (quotient, remainder, C, V, N, Z).

    Strict validation: ``observed`` must be a tuple/list of exactly 6 elements.
    Quotient and remainder must be ints in 0..255 (bool is NOT accepted, even
    though bool is an int subclass). C/V/N/Z must be ints of exactly 0 or 1
    (bool likewise rejected). Missing/extra/malformed inputs produce a
    non-empty error list instead of a false match.
    """
    want = hypothesis(dividend, divisor)
    names = ("quotient", "remainder", "C", "V", "N", "Z")
    if not isinstance(observed, (tuple, list)):
        return [f"observed: expected a 6-element tuple/list, got {type(observed).__name__}"]
    if len(observed) != 6:
        return [f"observed: expected 6 elements, got {len(observed)}"]
    errors = []
    for idx in (0, 1):
        got = observed[idx]
        if isinstance(got, bool) or not isinstance(got, int):
            errors.append(f"{names[idx]}: invalid value {got!r} (expected int 0..255)")
        elif not (0 <= got <= 255):
            errors.append(f"{names[idx]}: {got} out of range 0..255")
    for idx in (2, 3, 4, 5):
        got = observed[idx]
        if isinstance(got, bool) or not isinstance(got, int):
            errors.append(f"{names[idx]}: invalid value {got!r} (expected 0 or 1)")
        elif got not in (0, 1):
            errors.append(f"{names[idx]}: {got} out of range (expected 0 or 1)")
    if errors:
        return errors
    return [f"{names[i]}: got {observed[i]:02x} want {want[i]:02x}"
            for i in range(6) if observed[i] != want[i]]
