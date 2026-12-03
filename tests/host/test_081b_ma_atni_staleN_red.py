"""Stale-N regression guard for the DEV MA_ATNI override (slot $47, Issue #81).

MERGE_BLOCKER (PR #1010): the sign prologue stored the input high byte with
``stx $FA`` and then branched on it with ``bpl indexed``. STX/STY/STA never
touch N/Z on the HuC6280, so the branch read the *caller's* stale N flag:

* negative input (X bit 7 set) with stale N=0 skips the magnitude negation
  AND indexes the table with the un-negated high byte (h = in_hi >> 3, up to
  31: up to 14 bytes past the 17-entry table);
* non-negative input with stale N=1 takes the negation path and magnitudes a
  wrong (huge) value.

The fix inserts ``bit $FA`` between the sign store and ``bpl indexed`` (a
zero-page read: N comes from the sign byte, no register/store/stack effect;
P is still restored by PLP). This file pins that shape textually (the RED
gate: it FAILS on the unfixed source) and pins the corrected control flow
with an instruction-level model over the full input domain crossed with both
incoming-N values.

Scope: host-only, no emulator, no ./rom media, no System Card ABI claim. The
model mirrors the assembly prologue/index path; exact outputs are checked
against the ``dev_atni`` contract model (table lookup + exact mod-256 sign
negation), which tests/host/test_081_ma_atni_dev.py checks exhaustively
against the independent atan oracle. This file is new and standalone: it does
not edit or import that module.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "tests" / "fixtures" / "slot_47.s"
TABLE_LABEL = "at_t17:"

# Mnemonics that refresh N/Z from an explicit operand (65C02/HuC6280). Stores
# (STA/STX/STY/STZ), stack pulls/pushes and implied-flag ops are deliberately
# absent: none of them makes the sign branch read the sign byte.
FLAG_SETTERS = ("bit", "lda", "ldx", "cpx", "cpy", "tax")


def code_lines(text):
    """Comment-stripped, non-blank routine lines between api_slot_47: and the table."""
    body = text.split("api_slot_47:", 1)[1].split(TABLE_LABEL, 1)[0]
    lines = []
    for raw in body.splitlines():
        code = raw.split(";", 1)[0].strip()
        if code:
            lines.append(code)
    return lines


def sign_window(lines):
    """(anchor, branch, window): second STX (the $FA sign store), `bpl indexed`,
    and the lines strictly between them. Empty window = the stale-N bug."""
    stx = [i for i, line in enumerate(lines) if re.match(r"(?i)^stx\b", line)]
    if len(stx) < 2:
        raise ValueError(f"expected two STX stores (m_hi $F8, sign $FA), found {len(stx)}")
    anchor = stx[1]
    targets = [i for i, line in enumerate(lines) if re.match(r"(?i)^bpl\s+indexed\b", line)]
    if not targets:
        raise ValueError("`bpl indexed` branch missing")
    branch = targets[0]
    if branch < anchor:
        raise ValueError("`bpl indexed` precedes the sign store")
    return anchor, branch, lines[anchor + 1:branch]


def stale_n_problems(text):
    """Non-empty when the sign branch can read a stale N flag (the bug)."""
    try:
        _, _, window = sign_window(code_lines(text))
    except ValueError as error:
        return [str(error)]
    for line in window:
        match = re.match(r"(?i)^([a-z]{3})\b", line)
        if match and match.group(1).lower() in FLAG_SETTERS:
            return []
    return ["no flag-setting instruction (BIT/LDA/LDX/CPX/CPY/TAX) between the "
            "sign store `stx $FA` and `bpl indexed`: STX leaves N/Z untouched, "
            "so the branch reads the caller's stale N flag"]


def table_from_source(text):
    """17 bytes after the at_t17: label in slot_47.s."""
    block = text.split(TABLE_LABEL, 1)[1]
    values = [int(h, 16) for h in re.findall(r"\$([0-9A-Fa-f]{2})\b", block)]
    if len(values) != 17:
        raise ValueError(f"at_t17 table must hold exactly 17 bytes, found {len(values)}")
    return values


def dev_atni(s, table):
    """Contract model: table lookup of |s| with exact mod-256 sign negation."""
    negative = s < 0
    m = -s if negative else s  # $8000 negates to magnitude 32768
    mag = table[m >> 11]
    return (-mag) & 0xFF if negative else mag


def simulate(x, a, n_in, fixed, table):
    """Instruction-level model of the sign prologue + index path.

    fixed=True models the repaired routine (branch reads the sign byte);
    fixed=False models the stale-N bug (branch reads the incoming N flag).
    The magnitude-negation arithmetic and the final `bit $FA` / `bpl positive`
    sign negation are identical in both: only the `bpl indexed` decision
    differs. Returns (out, negated_path, h); h may exceed 16 (and out be None)
    on the stale path, i.e. the index reads past the 17-entry table.
    """
    x &= 0xFF
    a &= 0xFF
    sign = (x & 0x80) != 0
    skip_negation = (not sign) if fixed else (not bool(n_in))
    f8 = x
    if skip_negation:
        negated_path = False
    else:
        negated_path = True
        raw = (x << 8) | a
        f8 = ((0x10000 - raw) & 0xFFFF) >> 8
    h = f8 >> 3
    if h > 16:
        return None, negated_path, h
    mag = table[h]
    return ((-mag) & 0xFF if sign else mag), negated_path, h


def signed_of(x, a):
    raw = ((x & 0xFF) << 8) | (a & 0xFF)
    return raw - 65536 if raw >= 32768 else raw


class StaleNSourceGuardTests(unittest.TestCase):
    """RED gate: fails on the unfixed source, passes with the `bit $FA` fix."""

    def test_sign_branch_reads_the_sign_byte(self):
        self.assertEqual(stale_n_problems(SOURCE.read_text(encoding="utf-8")), [])

    def test_fix_is_a_single_read_between_store_and_branch(self):
        """The repair is exactly one zero-page read: no store/stack/register effect.

        `bit $FA` refreshes N from the sign byte while A/X/Y, the stack and P
        semantics (PLP restores the caller flags) are untouched; a single added
        instruction shifts both short branches equally, so no displacement
        retargeting is needed.
        """
        _, _, window = sign_window(code_lines(SOURCE.read_text(encoding="utf-8")))
        squashed = [re.sub(r"\s+", " ", line).lower() for line in window]
        self.assertEqual(squashed, ["bit $fa"])

    def test_guard_trips_when_the_setter_is_removed(self):
        """Negative test: deleting the flag setter re-trips the guard (fix or no fix)."""
        text = SOURCE.read_text(encoding="utf-8")
        lines = code_lines(text)
        _, _, window = sign_window(lines)
        setters = [i for i, line in enumerate(window)
                   if (m := re.match(r"(?i)^([a-z]{3})\b", line))
                   and m.group(1).lower() in FLAG_SETTERS]
        if setters:
            victim = window[setters[0]]
            mutated = text.replace(victim, "", 1)
            self.assertTrue(stale_n_problems(mutated), "removed setter must re-trip the guard")
            self.assertEqual(stale_n_problems(text), [])
        else:
            # Unfixed source: the guard already trips; inserting the fix clears it.
            self.assertTrue(stale_n_problems(text))
            anchor, _, _ = sign_window(lines)
            patched = lines[:anchor + 1] + ["bit $FA"] + lines[anchor + 1:]
            self.assertEqual(stale_n_problems("api_slot_47:\n" + "\n".join(patched)
                                             + "\nat_t17:\n"), [])


class StaleNModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table = table_from_source(SOURCE.read_text(encoding="utf-8"))
        assert len(cls.table) == 17

    def fixed_out(self, x, a, n_in):
        out, _, h = simulate(x, a, n_in, True, self.table)
        self.assertIsNotNone(out)
        self.assertLessEqual(h, 16)
        return out

    def test_named_cases_branch_on_the_input_not_on_n(self):
        """Task cases: X:A=$FFFF/N=0, $7FFF/N=1, $0000/N=1.

        The fixed routine takes the correct magnitude path whatever the
        incoming N flag is; the stale-N path takes the wrong one in all three
        (for $0000 the output coincides at 0, so the path itself is asserted).
        """
        cases = [
            # (x, a, n_in, correct_negated_path, correct_output)
            (0xFF, 0xFF, 0, True, 0),    # s=-1: negate; T[0]=0 -> -0 = 0
            (0x7F, 0xFF, 1, False, 32),  # s=+32767: skip; T[15] = 32 (rail)
            (0x00, 0x00, 1, False, 0),   # s=0: skip; zero identity
        ]
        for x, a, n_in, want_path, want_out in cases:
            with self.subTest(x=x, a=a, n_in=n_in):
                out, path, h = simulate(x, a, n_in, True, self.table)
                self.assertEqual(path, want_path)
                self.assertEqual(out, want_out)
                self.assertEqual(out, dev_atni(signed_of(x, a), self.table))
                _, buggy_path, _ = simulate(x, a, n_in, False, self.table)
                self.assertNotEqual(buggy_path, want_path,
                                    "stale-N path must diverge when N disagrees with the sign")

    def test_fixed_output_ignores_incoming_n_exhaustive(self):
        """All 65536 inputs x N in {0,1}: the fixed output equals the contract model."""
        for raw in range(65536):
            s = raw - 65536 if raw >= 32768 else raw
            want = dev_atni(s, self.table)
            for n_in in (0, 1):
                out, path, h = simulate(raw >> 8, raw & 0xFF, n_in, True, self.table)
                self.assertEqual(out, want, (s, n_in))
                self.assertEqual(path, s < 0, (s, n_in))
                self.assertEqual(h, (abs(s) >> 11), (s, n_in))

    def test_mismatched_n_always_takes_the_wrong_path(self):
        """Exhaustive: whenever incoming N disagrees with the sign bit, the stale-N
        branch takes the opposite magnitude path from the fixed routine."""
        for raw in range(65536):
            sign = (raw >> 8) & 0x80 != 0
            for n_in in (0, 1):
                _, fixed_path, _ = simulate(raw >> 8, raw & 0xFF, n_in, True, self.table)
                _, buggy_path, _ = simulate(raw >> 8, raw & 0xFF, n_in, False, self.table)
                if bool(n_in) != sign:
                    self.assertNotEqual(buggy_path, fixed_path, (raw, n_in))
                else:
                    self.assertEqual(buggy_path, fixed_path, (raw, n_in))

    def test_index_cells_0_to_16_both_signs_either_n(self):
        """Every table index is reached with the right magnitude for both signs and
        both incoming-N values (cell floors; cell 16 is the single magnitude 32768)."""
        for h in range(17):
            m = 2048 * h if h < 16 else 32768
            for s in ({m, -m} if m not in (0, 32768) else ({0} if m == 0 else {-32768})):
                for n_in in (0, 1):
                    with self.subTest(h=h, s=s, n_in=n_in):
                        x, a = (s & 0xFFFF) >> 8, s & 0xFF
                        out, path, got_h = simulate(x, a, n_in, True, self.table)
                        self.assertEqual(got_h, h)
                        self.assertEqual(path, s < 0)
                        self.assertEqual(out, dev_atni(s, self.table))
            if h < 16 and h > 0:
                for s in (2048 * h + 2047, -(2048 * h + 2047)):  # cell ceilings
                    for n_in in (0, 1):
                        with self.subTest(h=h, s=s, n_in=n_in):
                            x, a = (s & 0xFFFF) >> 8, s & 0xFF
                            out, _, got_h = simulate(x, a, n_in, True, self.table)
                            self.assertEqual(got_h, h)
                            self.assertEqual(out, dev_atni(s, self.table))

    def test_cell_and_domain_boundaries_either_n(self):
        """Cell edges, the Q15 rails and -1.0: fixed output is N-independent and exact."""
        slopes = [0, 1, -1, 2047, 2048, 2049, -2047, -2048, -2049,
                  4095, 4096, -4095, -4096, 32766, 32767, -32766, -32767, -32768]
        for s in slopes:
            for n_in in (0, 1):
                with self.subTest(s=s, n_in=n_in):
                    x, a = (s & 0xFFFF) >> 8, s & 0xFF
                    self.assertEqual(self.fixed_out(x, a, n_in),
                                     dev_atni(s, self.table))

    def test_odd_symmetry_under_adversarial_n(self):
        """atni(-s) == -atni(s) mod 256 with incoming N always mismatched with the sign."""
        for raw in range(65536):
            s = raw - 65536 if raw >= 32768 else raw
            if s == -32768:
                continue
            n_adv = 0 if s < 0 else 1
            n_adv_neg = 0 if -s < 0 else 1
            self.assertEqual(self.fixed_out((s & 0xFFFF) >> 8, s & 0xFF, n_adv),
                             dev_atni(s, self.table), s)
            self.assertEqual(self.fixed_out(((-s) & 0xFFFF) >> 8, (-s) & 0xFF, n_adv_neg),
                             (-dev_atni(s, self.table)) & 0xFF, s)
        self.assertEqual(dev_atni(-32768, self.table), (-dev_atni(32767, self.table)) & 0xFF)

    def test_x_zero_inputs_with_stale_n_set(self):
        """X=$00 (slopes 0..255) with incoming N=1: fixed never negates and outputs
        the contract value; the stale-N path negates every one of them."""
        for a in range(256):
            with self.subTest(a=a):
                out, path, h = simulate(0x00, a, 1, True, self.table)
                self.assertFalse(path)
                self.assertEqual(h, 0)
                self.assertEqual(out, dev_atni(a, self.table))
                _, buggy_path, _ = simulate(0x00, a, 1, False, self.table)
                self.assertTrue(buggy_path)


if __name__ == "__main__":
    unittest.main()
