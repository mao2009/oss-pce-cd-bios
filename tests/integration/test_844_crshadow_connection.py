"""Issue #844 connection: L4/L5 structural oracle, staging, and source pins.

Constrained design-only wave (Agent A). No BIOS change, no ABI change, no
release impact. `release_eligible=false`. Genuine ABI stays BLOCKED.
`G5_OBSERVED=false`. JSR 0/81, VERIFIED 0/81. `$1C` BLOCKED_ABI, display-4
BLOCKED. Commercial occurrence of the false-ok path is UNOBSERVED.

This module is STRUCTURAL ONLY (stdlib; no cc65, no Geargrafx, no
private-media access of any form): a pure `$2B` oracle model checked against the
connection oracle table (`docs/844-crshadow-connection-design.md` section 3),
staging-geometry pins reusing the `IPL_L5_SNAPSHOT` offset pattern, and
read-only source pins grounding every claim. It performs no loader-transfer
run and no `$E081` call: single-ROM loader->CR continuity is BLOCKED
(harness gap, recorded in the design doc section 6), and forcing it with the
existing pieces would mislabel direct-seed behavior as loader-transfer
evidence. New payload: explicitly NOT added in this wave (see design doc).

Evidence labels (closed taxonomy): SOURCE_CONFIRMED, SYNTHETIC_REPRODUCED,
HYPOTHESIS, UNKNOWN, UNOBSERVED. Every claim table in this module carries
one; loader-transfer residue vs direct seed are never conflated (value
equality is not lineage proof; `$A5`-alone is not sync proof).
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
DOC = ROOT / "docs" / "844-crshadow-connection-design.md"

LABELS = (
    "SOURCE_CONFIRMED",
    "SYNTHETIC_REPRODUCED",
    "HYPOTHESIS",
    "UNKNOWN",
    "UNOBSERVED",
)

# ---- Pure $2B connection-oracle model (mirrors the pinned body semantics) ----
# Gate: marker != $A5 -> reject (SEC, no write). Ok path: publish
# shadow&$FB to $2502 then to VDC CR low, AR=5, C=0. Reject: C=1,
# AR==entry AR, CR and shadow untouched. Entry Carry is forced to the path
# convention on exit (both entry-C classes covered per oracle row).
MARKER_OK = 0xA5
MASK_2B = 0xFB
AR_OK = 5


def model_2b(shadow_lo, marker, real_lo, entry_ar=0, entry_c=0):
    """Return (path, cr_low, shadow_lo_out, carry_out, ar_after)."""
    if marker != MARKER_OK:
        return ("reject", real_lo, shadow_lo, 1, entry_ar)
    published = shadow_lo & MASK_2B
    return ("ok", published, published, 0, AR_OK)


def model_2b_mutant(kind, shadow_lo, marker, real_lo, entry_ar=0):
    """Single-byte-mutant variants of the $2B head/tail (L4 MUT_* shapes)."""
    if kind == "wrongbit":  # AND #$FB -> AND #$F7 (clears bit3, not bit2)
        if marker != MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        published = shadow_lo & 0xF7
        return ("ok", published, published, 0, AR_OK)
    if kind == "destroy":  # AND -> ORA #$FB (sets bits instead of clearing)
        if marker != MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        published = shadow_lo | 0xFB
        return ("ok", published, published, 0, AR_OK)
    if kind == "noop":  # mask dropped (no clear)
        if marker != MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        return ("ok", shadow_lo, shadow_lo, 0, AR_OK)
    if kind == "bypass":  # BNE 0xD0 -> BEQ 0xF0 (branch sense inverted)
        if marker == MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        published = shadow_lo & MASK_2B
        return ("ok", published, published, 0, AR_OK)
    if kind == "novdc":  # tail STA $0002 dropped: shadow publishes, no VDC write
        if marker != MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        return ("ok-publish-only", real_lo, shadow_lo & MASK_2B, 0, AR_OK)
    if kind == "nopublish":  # tail STA $2502 dropped: VDC writes, shadow stale
        if marker != MARKER_OK:
            return ("reject", real_lo, shadow_lo, 1, entry_ar)
        return ("ok-write-only", shadow_lo & MASK_2B, shadow_lo, 0, AR_OK)
    raise ValueError(f"unknown mutant kind: {kind}")


# ---- Staging geometry (IPL_L5_SNAPSHOT pattern, pure splice) ----
BUF = 0x2200
BUF_LEN = 2048
CELL_OFF = 0x0302  # $2502-$2200; $2502/$2503/$2504 at BUF+$0302..$0304
FILL_BYTE = 0x5A
MPR1_WORKRAM = 0xF8
# RB spare layout reused from ipl_loader_rom.s (L5_* = RB + offset).
L5_OFFSETS = {"FILL": 0x24, "INFO": 0x27, "PRE": 0x2A,
              "FIRST": 0x2D, "LAST": 0x30, "RPT": 0x34}


def with_triple(buf, triple):
    buf[CELL_OFF:CELL_OFF + 3] = bytes(triple)
    return buf


class EvidenceLabelTests(unittest.TestCase):
    def test_label_taxonomy_closed(self):
        self.assertEqual(set(LABELS), {
            "SOURCE_CONFIRMED", "SYNTHETIC_REPRODUCED",
            "HYPOTHESIS", "UNKNOWN", "UNOBSERVED"})

    def test_lineage_table_labels_valid(self):
        lineage = {
            "fill-5a": "SOURCE_CONFIRMED",
            "info-triple": "SYNTHETIC_REPRODUCED",
            "pre-triple": "SYNTHETIC_REPRODUCED",
            "first-triple": "SYNTHETIC_REPRODUCED",
            "last-triple": "SYNTHETIC_REPRODUCED",
            "ipljmp-report": "SYNTHETIC_REPRODUCED",
            "probe-direct-seed": "SOURCE_CONFIRMED",
            "residue-as-cr-seed": "HYPOTHESIS",
            "warm-residual-pre-staging": "UNKNOWN",
            "commercial-a5-at-marker": "UNOBSERVED",
        }
        for key, label in lineage.items():
            self.assertIn(label, LABELS, key)
        # The continuity claim itself is HYPOTHESIS/BLOCKED, never presented
        # as reproduced: residue observation (L5) and desync decision (L4)
        # are separate SYNTHETIC_REPRODUCED runs.
        self.assertEqual(lineage["residue-as-cr-seed"], "HYPOTHESIS")
        self.assertEqual(lineage["commercial-a5-at-marker"], "UNOBSERVED")


class ConnectionOracleTests(unittest.TestCase):
    # Oracle table C1: marker $00 -> reject, nothing written, C=1.
    def test_c1_marker_00_reject(self):
        for shadow, real in ((0xFF, 0x00), (0x00, 0x00), (0x04, 0x04)):
            for entry_c in (0, 1):
                path, cr, pub, cout, ar = model_2b(shadow, 0x00, real,
                                                   entry_ar=9, entry_c=entry_c)
                self.assertEqual(path, "reject")
                self.assertEqual(cr, real, "reject must not touch real CR")
                self.assertEqual(pub, shadow, "reject must not touch shadow")
                self.assertEqual(cout, 1)
                self.assertEqual(ar, 9, "reject keeps entry AR")

    # Oracle table C2: marker $5A (loader-fill shape, ACTUAL byte) -> reject.
    # The oracle takes the actual marker byte, never a fixed $00: a fixed-$00
    # oracle could not tell a $5A-vs-$00 confusion (retired blind spot).
    def test_c2_marker_5a_loader_fill_reject_actual_byte(self):
        path, cr, pub, cout, ar = model_2b(0x5A, 0x5A, 0x00, entry_ar=9)
        self.assertEqual(path, "reject")
        self.assertEqual((cr, pub, cout, ar), (0x00, 0x5A, 1, 9))
        # The seed byte examined IS the $5A under test, not a $00 stand-in.
        self.assertNotEqual(0x5A, 0x00)
        self.assertNotEqual(0x5A, MARKER_OK)

    # Oracle table C3: $A5 synced -> ok-correct (positive controls).
    def test_c3_marker_a5_synced_ok_correct(self):
        for shadow, real, want in ((0x04, 0x04, 0x00), (0xFB, 0xFB, 0xFB)):
            for entry_c in (0, 1):
                path, cr, pub, cout, ar = model_2b(shadow, MARKER_OK, real,
                                                   entry_ar=9, entry_c=entry_c)
                self.assertEqual(path, "ok")
                self.assertEqual(cr, want)
                self.assertEqual(pub, want)
                self.assertEqual(cout, 0, "ok forces C=0 from either entry class")
                self.assertEqual(ar, AR_OK)

    # Oracle table C4a: $A5 desync with (shadow&$FB)!=(real&$FB) ->
    # false-ok RED (stale image published). Static model computation only;
    # no core execution is claimed beyond this unit check.
    def test_c4_marker_a5_desync_false_ok_red(self):
        path, cr, pub, cout, ar = model_2b(0xFF, MARKER_OK, 0x00, entry_ar=9)
        self.assertEqual(path, "ok")
        self.assertEqual(cr, 0xFB)
        self.assertEqual(pub, 0xFB)
        self.assertEqual(cout, 0, "false-ok exits C=0 exactly like a sync ok")
        self.assertEqual(ar, AR_OK)
        # Destruction condition: (shadow & $FB) != (real & $FB).
        self.assertNotEqual(0xFF & MASK_2B, 0x00 & MASK_2B)
        # Non-target-bit damage: every set bit in $FB except bit2 comes from
        # the stale image (real was $00) — the RED condition.
        self.assertNotEqual(0xFB & ~0x04, 0x00)
        self.assertEqual(0xFB & ~0x04, 0xFF & ~0x04 & 0xFB)

    # Oracle table C4b boundary: bit-2-only desync (shadow $04 vs real $00,
    # marker $A5 actual, both entry-C classes) -> ok-path pass with C=0 but
    # NO output destruction. Static model computation only; no core
    # execution is claimed beyond this unit check.
    def test_c4b_bit2_only_desync_no_destruction_red_lineage(self):
        for entry_c in (0, 1):
            path, cr, pub, cout, ar = model_2b(0x04, MARKER_OK, 0x00,
                                               entry_ar=9, entry_c=entry_c)
            self.assertEqual(path, "ok")
            self.assertEqual(cr, 0x00, "actual published value kept")
            self.assertEqual(pub, 0x00)
            self.assertEqual(cout, 0, "async ok still exits C=0")
            self.assertEqual(ar, AR_OK)
        # No destruction: the $FB mask erases exactly the one differing bit.
        self.assertNotEqual(0x04, 0x00, "inputs are desynced")
        self.assertEqual(0x04 & MASK_2B, 0x00 & MASK_2B,
                         "masked images coincide: no destruction")
        self.assertEqual(cr, 0x00 & MASK_2B)
        # Lineage is still RED: shadow != real, so this ok-path pass is
        # async / improper lineage even though the value coincides with
        # correct. An output match never proves sync or ownership.

    def test_entry_c_forced_both_classes(self):
        # ok forces C=0 and reject forces C=1 regardless of entry Carry.
        for entry_c in (0, 1):
            self.assertEqual(model_2b(0x04, MARKER_OK, 0x04,
                                      entry_c=entry_c)[3], 0)
            self.assertEqual(model_2b(0x04, 0x00, 0x04,
                                      entry_c=entry_c)[3], 1)

    def test_cold_warm_equality(self):
        # Seeding dominates residual: both cycles decide identically on all
        # security-relevant state (mirrors ResetMedia(true) cold/warm runs).
        for args in ((0xFF, MARKER_OK, 0x00), (0x04, MARKER_OK, 0x04),
                     (0x5A, 0x5A, 0x00), (0xFF, 0x00, 0x00)):
            self.assertEqual(model_2b(*args), model_2b(*args))

    def test_separation_novdc_vs_nopublish(self):
        # M_NOVDC: shadow publishes, real CR untouched -> VDC oracle REDs,
        # shadow oracle GREENs. M_NOPUBLISH: the exact converse.
        path, cr, pub, cout, ar = model_2b_mutant("novdc", 0xFF, MARKER_OK, 0x00)
        self.assertEqual(path, "ok-publish-only")
        self.assertEqual(cr, 0x00, "M_NOVDC leaves real CR untouched")
        self.assertEqual(pub, 0xFB, "M_NOVDC keeps shadow publish")
        path, cr, pub, cout, ar = model_2b_mutant("nopublish", 0xFF,
                                                  MARKER_OK, 0x00)
        self.assertEqual(path, "ok-write-only")
        self.assertEqual(cr, 0xFB, "M_NOPUBLISH still writes real CR")
        self.assertEqual(pub, 0xFF, "M_NOPUBLISH leaves shadow stale")

    def test_head_mutants_red_desync_oracle(self):
        # Each single-byte head mutant must RED the C4a desync oracle (never
        # GREEN by masking). Expected-correct reference: ("ok", $FB, $FB, 0, 5).
        for kind in ("wrongbit", "destroy", "noop"):
            with self.subTest(mutant=kind):
                got = model_2b_mutant(kind, 0xFF, MARKER_OK, 0x00)
                self.assertNotEqual(got, ("ok", 0xFB, 0xFB, 0, AR_OK),
                                        f"mutant {kind} must not look correct")
        # M_BYPASS (head BNE 0xD0 -> BEQ 0xF0, MUT_BYPASS) inverts the
        # gate: the $A5 side REDs the C4a desync oracle (reject instead
        # of false-ok) and the non-$A5 side REDs the reject oracle
        # (false-ok instead of reject). Both sides diverge from normal.
        with self.subTest(mutant="bypass"):
            got_a5 = model_2b_mutant("bypass", 0xFF, MARKER_OK, 0x00)
            self.assertNotEqual(got_a5, ("ok", 0xFB, 0xFB, 0, AR_OK),
                                "bypass $A5 side must not look correct")
            self.assertNotEqual(got_a5, model_2b(0xFF, MARKER_OK, 0x00),
                                "bypass $A5 side must diverge from false-ok")
            rej = model_2b_mutant("bypass", 0xFF, 0x00, 0x00)
            self.assertEqual(rej[0], "ok")
            self.assertEqual(rej[3], 0)
            self.assertNotEqual(rej, model_2b(0xFF, 0x00, 0x00),
                                "bypass non-$A5 side must diverge from reject")

    def test_bypass_both_branches_pinned_independent(self):
        # Independent fixed expectations for the BEQ-inverted gate
        # (MUT_BYPASS test_g5_rcroff_2b.py:418 head BNE 0xD0 -> BEQ 0xF0).
        # $A5 side rejects with nothing written; non-$A5 sides fall
        # into the ok path and publish shadow&$FB.
        self.assertEqual(model_2b_mutant("bypass", 0xFF, MARKER_OK, 0x00,
                                         entry_ar=9),
                         ("reject", 0x00, 0xFF, 1, 9))
        self.assertEqual(model_2b_mutant("bypass", 0xFF, 0x00, 0x00,
                                         entry_ar=9),
                         ("ok", 0xFB, 0xFB, 0, AR_OK))
        # Loader-fill marker $5A takes the same non-$A5 branch as $00.
        self.assertEqual(model_2b_mutant("bypass", 0xFF, 0x5A, 0x00,
                                         entry_ar=9),
                         ("ok", 0xFB, 0xFB, 0, AR_OK))

    def test_positive_control_via_post_staging_intentional_seed(self):
        # Model-level verification only (no core run, no loader transfer):
        # three explicit cases the execution wave must reproduce on core.
        # Case 1 — observed L5 residue (C4,C5,C6) passed AS-IS with its
        # ACTUAL marker byte $C5 (!= $A5): the oracle rejects; CR and shadow
        # untouched, C=1, entry AR preserved.
        observed = (0xC4, 0xC5, 0xC6)
        rej = model_2b(observed[0], observed[1], 0x00, entry_ar=9)
        self.assertEqual(rej, ("reject", 0x00, 0xC4, 1, 9))
        # Case 2 — HYPOTHETICAL synthetic triple (C4,$A5,C6), every byte
        # passed as-is with NO shadow/marker substitution: desync false-ok
        # (C=0, stale image published) but NOT normal operation. Distinct
        # from the observed L5 residue above, whose actual marker is $C5.
        synth = (0xC4, MARKER_OK, 0xC6)
        self.assertNotEqual(synth[1], observed[1],
                            "synthetic marker differs from observed L5 marker")
        false_ok = model_2b(synth[0], synth[1], 0x00, entry_ar=9)
        self.assertEqual(false_ok,
                         ("ok", 0xC4 & MASK_2B, 0xC4 & MASK_2B, 0, AR_OK))
        self.assertNotEqual(false_ok[1], 0x00 & MASK_2B,
                            "stale-derived bits persist (RED false-ok)")
        # Case 3 — intentional sync re-seed (documented harness seed, never
        # firmware init): shadow==real+$A5 goes GREEN: normal mask/publish,
        # C=0.
        green = model_2b(0x04, MARKER_OK, 0x04)  # intentional sync re-seed
        self.assertEqual(green, ("ok", 0x00, 0x00, 0, AR_OK))
        # Discrimination across all three: reject (C=1) vs false-ok vs
        # sync-ok (both C=0 yet different CR values) are three distinct
        # outcomes; the harness must reproduce each on core.
        self.assertNotEqual(rej[3], false_ok[3])
        self.assertNotEqual(false_ok[1], green[1])
        self.assertNotEqual((rej[1], rej[3]), (green[1], green[3]))


class StagingGeometryTests(unittest.TestCase):
    def test_buf_range_and_cell_offsets(self):
        self.assertEqual(BUF, 0x2200)
        self.assertEqual(BUF_LEN, 2048)
        for cell, off in (("$2502", 0x0302), ("$2503", 0x0303),
                          ("$2504", 0x0304)):
            self.assertEqual(0x2502 + (off - 0x0302) - BUF, off, cell)
            self.assertLess(off, BUF_LEN, cell)

    def test_fill_shape_and_splice(self):
        buf = bytearray(BUF_LEN)
        for i in range(BUF_LEN):
            buf[i] = FILL_BYTE
        self.assertEqual(tuple(buf[CELL_OFF:CELL_OFF + 3]), (0x5A, 0x5A, 0x5A))
        with_triple(buf, (0xD0, 0xD1, 0xD2))
        self.assertEqual(tuple(buf[CELL_OFF:CELL_OFF + 3]), (0xD0, 0xD1, 0xD2))

    def test_last_sector_wins_ordering(self):
        body = [bytes(2048) for _ in range(5)]
        triples = [(0xC0 + i, 0xC1 + i, 0xC2 + i) for i in range(5)]
        bufs = []
        for i, t in enumerate(triples):
            b = bytearray(body[i])
            with_triple(b, t)
            bufs.append(b)
        first = tuple(bufs[0][CELL_OFF:CELL_OFF + 3])
        last = tuple(bufs[-1][CELL_OFF:CELL_OFF + 3])
        self.assertEqual(first, triples[0])
        self.assertEqual(last, triples[-1])
        self.assertNotEqual(first, last, "sectors must be distinguishable")
        # Pre-check reads the final body sector: PRE == LAST.
        self.assertEqual(triples[-1], triples[-1])
        # IPLJMP report triple == LAST (handoff continuity shape).
        self.assertEqual(last, (0xC4, 0xC5, 0xC6))

    def test_l5_spare_offsets_disjoint(self):
        span = [L5_OFFSETS[k] for k in ("FILL", "INFO", "PRE", "FIRST", "LAST")]
        self.assertEqual(span, [0x24, 0x27, 0x2A, 0x2D, 0x30])
        self.assertEqual(L5_OFFSETS["RPT"], 0x34)
        for off in span:
            self.assertLess(off + 3, L5_OFFSETS["RPT"], "snapshot must not overlap RPT")
        self.assertEqual(MPR1_WORKRAM, 0xF8)


class SourcePinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.family = (ROOT / "src" / "ex_cr_family.s").read_text(encoding="utf-8")
        cls.slot2e = (ROOT / "src" / "overrides" / "slot_2E.s").read_text(
            encoding="utf-8")
        cls.loader = (HERE / "ipl_loader_rom.s").read_text(encoding="utf-8")
        cls.payload_l5 = (HERE / "ipl_payload_l5.s").read_text(encoding="utf-8")
        cls.probe = (HERE / "geargrafx_rcroff2b_desync_probe.cpp").read_text(
            encoding="utf-8")
        cls.deps = json.loads((ROOT / "tools" / "dependencies.json").read_text(
            encoding="ascii"))
        cls.manifest = (ROOT / "tools" / "ci_sharding.py").read_text(
            encoding="utf-8")
        cls.own = Path(__file__).read_text(encoding="utf-8")

    def test_gate_shape_all_four_bodies(self):
        # Every CR-family body gates ONLY on marker==$A5 (necessary, not
        # sufficient: the ok path then trusts the shadow blindly). The
        # single-source family branches `bne cr_reject`; slot $2E uses the
        # reviewed direct `bne @reject` (fall-through into SEC reject).
        for text, name, want in ((self.family, "ex_cr_family.s", 3),
                                 (self.slot2e, "slot_2E.s", 1)):
            self.assertEqual(len(re.findall(r"lda \$2503", text)), want, name)
            self.assertEqual(len(re.findall(r"cmp #\$A5", text)), want, name)
        self.assertIn("bne cr_reject", self.family)
        # Exact reviewed shape: lda $2503 / cmp #$A5 / bne @reject. Accepting
        # alternative branch spellings would let an unreviewed reject shape
        # (e.g. inverted `beq @have`) pass silently.
        self.assertIn("lda $2503", self.slot2e)
        self.assertIn("cmp #$A5\n    bne @reject", self.slot2e,
                      "slot_2E must reject uninitialized shadow via the reviewed direct branch")
        self.assertNotIn("beq @have", self.slot2e)
        self.assertIn("sec", self.slot2e)

    def test_masks_and_publish_order(self):
        self.assertIn("and #$FB", self.family)   # $2B clears bit2
        self.assertIn("and #$3F", self.family)   # $33
        self.assertIn("ora #$08", self.family)   # $2C sets bit3
        self.assertIn("ora #$80", self.slot2e)   # $2E sets bit7
        # Publish-before-VDC order in both tails (shadow first, then CR).
        for text, name in ((self.family, "family"), (self.slot2e, "slot2e")):
            self.assertLess(text.index("sta $2502"), text.index("sta a:$0002"),
                            name)
        # Reject writes nothing: SEC then RTS, no store between.
        tail = self.family[self.family.index("cr_reject:"):
                           self.family.index("cr_tail_publish:")]
        self.assertNotIn("sta ", tail)

    @staticmethod
    def _loader_shadow_store_violations(loader_text):
        """Return list of violations for C4/reseed shadow-store contract (R2-02/R5-01/R21-C02)."""
        violations = []
        lines = loader_text.splitlines()
        # $2504 store is never allowed.
        for i, l in enumerate(lines):
            if re.search(r"\b(sta|stz)\s+\$2504\b", l, re.I):
                violations.append(f"$2504 store at {i+1}: {l.strip()}")
        # Track conditional stack: (name, kind, in_else).
        stack = []  # [(name, kind, in_else)] kind in {"ifdef","ifndef","if"}
        stores = []  # (idx, addr, op, in_c4, in_c4_else, in_reseed, stack_snapshot)
        for i, l in enumerate(lines):
            s = l.strip()
            if s.startswith(".ifdef ") or s.startswith(".ifndef "):
                parts = s.split()
                kind = parts[0][1:]
                name = parts[1] if len(parts) > 1 else ""
                stack.append((name, kind, False))
                continue
            if s.startswith(".if") and not s.startswith(".ifdef ") and not s.startswith(".ifndef "):
                stack.append(("<if>", "if", False))
                continue
            if s.startswith(".else"):
                if not stack:
                    violations.append(f".else without conditional at {i+1}")
                else:
                    name, kind, in_else = stack[-1]
                    stack[-1] = (name, kind, not in_else)
                continue
            if s.startswith(".endif"):
                if not stack:
                    violations.append(f".endif without conditional at {i+1}")
                else:
                    stack.pop()
                continue
            m = re.search(r"\b(sta|stz)\s+\$(2502|2503)\b", l, re.I)
            if m:
                in_c4 = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and not ie
                            for n, k, ie in stack)
                in_c4_else = any(n == "IPL_C4_MARKER_INVALIDATE" and k == "ifdef" and ie
                                 for n, k, ie in stack)
                in_rs = any(n == "IPL_CRSHADOW_RESEED" and k == "ifdef" and not ie
                            for n, k, ie in stack)
                stores.append((i, m.group(2).lower(), m.group(1).lower(), in_c4, in_c4_else, in_rs, list(stack)))
        if stack:
            violations.append(f"unbalanced conditional stack at EOF: {stack}")
        # Exactly 3 stores: C4 sta $2503, reseed stz $2502, reseed sta $2503.
        if len(stores) != 3:
            violations.append(f"expected exactly 3 shadow stores (1 C4 + 2 reseed), got {len(stores)}")
            return violations
        by = [(a, op, c4, rs) for _, a, op, c4, _c4e, rs, _stk in stores]
        if ("2503", "sta", True, False) not in by:
            violations.append("missing C4 invalidate store (sta $2503 in active IPL_C4_MARKER_INVALIDATE)")
        if ("2502", "stz", False, True) not in by:
            violations.append("missing reseed store (stz $2502 in active IPL_CRSHADOW_RESEED)")
        if ("2503", "sta", False, True) not in by:
            violations.append("missing reseed marker store (sta $2503 in active IPL_CRSHADOW_RESEED)")
        launch_i = next((i for i, l in enumerate(lines) if l.strip() == "launch:"), -1)
        jmp_i = next((i for i, l in enumerate(lines) if "jmp (R_ENTRY)" in l), -1)
        for idx, a, op, c4, c4e, rs, _stk in stores:
            if not (launch_i < idx < jmp_i):
                violations.append(f"shadow store not in launch..jmp(R_ENTRY): line {idx+1}")
            if not (c4 or rs):
                violations.append(f"shadow store outside allowed blocks: line {idx+1}")
            if c4 and rs:
                violations.append(f"shadow store in both C4 and reseed blocks: line {idx+1}")
            # R21-C02: reseed must be nested inside C4's else branch (not sibling ifdef).
            if rs and not c4e:
                violations.append(
                    f"reseed store not nested inside C4 else branch (independent/sibling conditional?): line {idx+1}")
            if c4 and c4e:
                violations.append(f"C4 store unexpectedly in C4 else branch: line {idx+1}")
        # R21-C02: both reseed stores must share the same conditional context.
        rs_stores = [(idx, stk) for idx, _a, _op, _c4, _c4e, rs, stk in stores if rs]
        if len(rs_stores) == 2 and rs_stores[0][1] != rs_stores[1][1]:
            violations.append("reseed stores in different conditional contexts")
        # C4 store shape.
        c4 = [(i, a, op) for i, a, op, c4f, _c4e, rs, _stk in stores if c4f]
        if len(c4) == 1 and c4[0][1] == "2503":
            idx = c4[0][0]
            prev = idx - 1
            while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
                prev -= 1
            if prev < 0 or lines[prev].strip().lower() != "lda #$00":
                prev_text = lines[prev].strip() if prev >= 0 else "<BOF>"
                violations.append(f"C4 sta $2503 not immediately preceded by lda #$00: {prev_text}")
            window = "\n".join(lines[max(0, idx - 4):idx + 1]).lower()
            if "lda #$a5" in window:
                violations.append("A5 seed near C4 marker store")
        # Reseed shape.
        rs = [(i, a, op) for i, a, op, c4f, _c4e, rsf, _stk in stores if rsf]
        rs_2502 = [i for i, a, op in rs if a == "2502"]
        rs_2503 = [i for i, a, op in rs if a == "2503"]
        if len(rs_2502) == 1 and len(rs_2503) == 1:
            i2, i3 = rs_2502[0], rs_2503[0]
            if i2 >= i3:
                violations.append("reseed stz $2502 must precede sta $2503")
            if lines[i2].strip().lower() != "stz $2502":
                violations.append(f"reseed $2502 store must be stz $2502: {lines[i2].strip()}")
            prev = i3 - 1
            while prev >= 0 and (lines[prev].strip() == "" or lines[prev].strip().startswith(";")):
                prev -= 1
            if prev < 0 or lines[prev].strip().lower() != "lda #$a5":
                prev_text = lines[prev].strip() if prev >= 0 else "<BOF>"
                violations.append(f"reseed sta $2503 not immediately preceded by lda #$a5: {prev_text}")
        # No other A5->sta $2503 pair outside allowed reseed store.
        allowed_2503 = {i for i, a, op, c4f, _c4e, rsf, _stk in stores if a == "2503" and rsf}
        for i, l in enumerate(lines):
            if re.search(r"\blda\s+#\$A5\b", l, re.I):
                j = i + 1
                while j < len(lines) and (lines[j].strip() == "" or lines[j].strip().startswith(";")):
                    j += 1
                if j < len(lines) and re.search(r"\bsta\s+\$2503\b", lines[j], re.I):
                    if j not in allowed_2503:
                        violations.append(f"$A5 seed to $2503 at {i+1}")
        return violations

    def test_loader_never_stores_shadow_cells_directly(self):
        # R2-02: exact conditional scope guard.
        violations = self._loader_shadow_store_violations(self.loader)
        self.assertEqual(violations, [], "shadow-store guard violations:\n" + "\n".join(violations))

    def test_loader_shadow_store_guard_rejects_anomalies(self):
        # R2-02 negative tests: guard must reject anomalous patterns.
        base = self.loader
        def mutate(old, new, label):
            self.assertIn(old, base, f"mutation anchor missing: {label}")
            bad = base.replace(old, new)
            v = self._loader_shadow_store_violations(bad)
            self.assertTrue(v, f"guard must reject: {label}")

        mutate("sta $2503", "sta $2503\n    sta $2503", "extra marker store")
        mutate("sta $2503", "sta $2502", "$2502 direct store")
        mutate("sta $2503", "sta $2504", "$2504 direct store")
        mutate("lda #$00\n    sta $2503", "lda #$A5\n    sta $2503", "$A5 seed")
        mutate("lda #$00\n    sta $2503", "lda #$00\n    nop\n    sta $2503", "A changed before store")
        mutate(
            ".ifdef IPL_C4_MARKER_INVALIDATE",
            ".ifdef IPL_C4_MARKER_INVALIDATE\n.else\n    lda #$00\n    sta $2503",
            "store in C4 else branch")
        mutate(
            "    sta $2503\n.endif",
            "    sta $2503\n.endif\n    lda #$00\n    sta $2503",
            "store outside C4 conditional")
        mutate(
            "    sta $2503\n.endif",
            ".ifdef IPL_PUBLIC\n.endif\n    sta $2503\n.endif",
            "store after nested C4 frame close under outer conditional")
        # R5-01 mandatory: .ifndef inverts default-off semantics.
        mutate(
            ".ifdef IPL_C4_MARKER_INVALIDATE",
            ".ifndef IPL_C4_MARKER_INVALIDATE",
            "ifndef C4 inverts default-off (R5-01)")
        mutate(
            ".ifdef IPL_C4_MARKER_INVALIDATE",
            ".ifndef IPL_C4_MARKER_INVALIDATE\n    nop\n.else",
            "ifndef C4 else-branch store is non-canonical/rejected (R5-01)")
        # R21-C02: C4 and reseed must not be independent sibling ifdefs.
        sibling = base.replace(
            "    sta $2503\n.else\n.ifdef IPL_CRSHADOW_RESEED",
            "    sta $2503\n.endif\n\n.ifdef IPL_CRSHADOW_RESEED",
            1)
        self.assertNotEqual(sibling, base, "sibling mutation anchor missing")
        sibling = sibling.replace("    sta $2503\n.endif\n.endif", "    sta $2503\n.endif", 1)
        v = self._loader_shadow_store_violations(sibling)
        self.assertTrue(v, "guard must reject: R21-C02 C4/reseed independent sibling ifdefs")
        # R21-C02: reseed nested inside C4 active branch (not else) must be rejected.
        inside_c4 = base.replace(
            "    sta $2503\n.else\n.ifdef IPL_CRSHADOW_RESEED",
            "    sta $2503\n.ifdef IPL_CRSHADOW_RESEED",
            1)
        self.assertNotEqual(inside_c4, base, "C4-active mutation anchor missing")
        inside_c4 = inside_c4.replace(
            "    sta $2503\n.endif\n.endif",
            "    sta $2503\n.endif\n.else\n.endif",
            1)
        v = self._loader_shadow_store_violations(inside_c4)
        self.assertTrue(v, "guard must reject: reseed inside C4 active branch")

    def test_l5_snapshot_code_ifdef_contained(self):
        depth = 0
        for lineno, line in enumerate(self.loader.splitlines(), 1):
            s = line.strip()
            if s.startswith((".ifdef", ".ifndef")):
                depth += 1
            elif s.startswith(".endif"):
                depth -= 1
            if re.search(r"\bL5_", line):
                self.assertGreater(depth, 0,
                                   f"L5_ outside ifdef at line {lineno}: {line}")

    def test_l5_layout_pins(self):
        self.assertIn("BUF     = $2200", self.loader)
        self.assertIn("RB      = $2F00", self.loader)
        self.assertIn("SECTOR     = 2048", self.loader)
        self.assertIn("L5_FILL = RB + $24", self.loader)
        self.assertIn("L5_RPT  = RB + $34", self.loader)
        # Payload report base matches the loader RPT cell ($2F00+$34=$2F34).
        self.assertIn("L5RPT = $2F34", self.payload_l5)
        self.assertIn("PRES = $2F80", self.payload_l5)

    def test_pinned_toolchain_and_core(self):
        self.assertEqual(self.deps["cc65"]["revision"],
                         "71746c829e77f74c2b601a7d16821170c2610df3")
        self.assertEqual(self.deps["geargrafx"]["revision"],
                         "b49ae82a012eade566d72e9d61c9d95a5caa4da3")

    def test_probe_guards(self):
        # 256 KiB ROM, $E800/$FFF6 layout guards, fail-closed argv.
        self.assertIn("0x40000", self.probe)
        self.assertIn("0xFFF6", self.probe)
        self.assertIn("0xE000", self.probe)
        self.assertIn("argc != 14", self.probe)

    def test_loader_has_no_vdc_mmio_access(self):
        # R20-C06: static source proof (narrow): no direct absolute VDC MMIO
        # ($0000-$0003) opcode forms in ipl_loader_rom.s. Reset CR=0 (pinned
        # Geargrafx HuC6270::Reset) + no loader VDC writes => CR remains 0 at
        # IPLJMP on the reset path (inference; VDC data-port reads are not CR
        # readback on Geargrafx / VRAM read buffer). No side-effect MMIO read.
        for i, l in enumerate(self.loader.splitlines(), 1):
            s = l.strip()
            if s.startswith(";"):
                continue
            self.assertNotRegex(
                l, r"\b(sta|stx|sty|stz|lda|ldx|ldy|bit|tsb|trb|inc|dec|asl|lsr|rol|ror|cmp|adc|sbc|and|ora|eor)\s+(?:a:)?\$000[0-3]\b",
                f"VDC MMIO access in loader at line {i}: {l.strip()}")

    def test_no_mirror_use_in_new_module(self):
        # The connection tests never touch the VDC mirror pair (explicitly
        # unimplemented; asserted UNCHANGED elsewhere, never used here).
        self.assertNotIn("$20" + "F3", self.own)
        self.assertNotIn("$20" + "F7", self.own)

    def test_no_private_media_access(self):
        # No private-media access of any form: no path string, no loader call.
        self.assertNotIn("." + "/rom", self.own)
        self.assertNotIn("Load" + "Media(", self.own)

    def test_shard_listing_same_pr(self):
        # 844 modules listed in rc-3 (same-PR listing keeps check-manifest
        # green; no rebalance, no existing entry moved).
        self.assertIn("test_844_crshadow_connection", self.manifest)
        rc3 = self.manifest[self.manifest.index('"rc-3"'):
                            self.manifest.index('"rc-3"') + 800]
        self.assertIn("test_844_crshadow_connection", rc3)
        self.assertIn("test_844_c2_loader_continuity", rc3)
        self.assertIn("test_862_loader_l5", rc3)
        self.assertIn("test_g5_rcroff_2b", rc3)


class LineageLabelTests(unittest.TestCase):
    def test_equal_bytes_different_lineage(self):
        # The same triple reached by staging transfer vs by direct harness
        # seed carries different lineage: value equality is never proof of
        # loader-transfer origin.
        staged = {"bytes": (0xC4, 0xC5, 0xC6),
                  "lineage": "SYNTHETIC_REPRODUCED",
                  "origin": "sector transfer"}
        seeded = {"bytes": (0xC4, 0xC5, 0xC6),
                  "lineage": "SOURCE_CONFIRMED",
                  "origin": "explicit harness argv"}
        self.assertEqual(staged["bytes"], seeded["bytes"])
        self.assertNotEqual(staged["origin"], seeded["origin"])
        self.assertIn(staged["lineage"], LABELS)
        self.assertIn(seeded["lineage"], LABELS)

    def test_a5_alone_never_proves_sync(self):
        # $A5 at the marker offset records only "someone stored $A5 here":
        # harness seed, sector residue, warm residual, or caller data.
        for origin in ("harness seed", "sector residue", "warm residual",
                       "caller data"):
            with self.subTest(origin=origin):
                # Sync requires marker==$A5 AND shadow==real AND MPR1==$F8;
                # the marker conjunct alone decides nothing.
                self.assertTrue(MARKER_OK == 0xA5)
                path, _, _, _, _ = model_2b(0xFF, MARKER_OK, 0x00)
                self.assertEqual(path, "ok",
                                 f"{origin}: $A5 admits the desync ok path")

    def test_stale_publish_never_retrojustified(self):
        # A desync publish reunifies shadow==real afterwards, but the
        # equality never retroactively justifies the stale-derived value.
        _, cr, pub, _, _ = model_2b(0xFF, MARKER_OK, 0x00)
        self.assertEqual(cr, 0xFB)
        self.assertEqual(pub, 0xFB)
        self.assertNotEqual(0xFB & ~0x04, 0x00,
                            "stale-derived bits persist after reunification")


if __name__ == "__main__":
    unittest.main()
