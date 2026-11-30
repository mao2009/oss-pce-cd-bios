"""Host guard for the Issue #150 CD_PLAY ($06) caller-ABI ledger.

Scope: docs-only. No emulator, no ROM, no System Card callee execution.
Implements the ledger-check in docs/research/150-cd-play-abi.md §4.
The check never verifies the truth of the values: it pins the caller-side
(HuCC) code spellings as CALLER claims, pins that spec/api_contracts.json
keeps CD_PLAY (slot 6) at UNKNOWN/HYPOTHESIS values with no callee
verification (no promotion of caller numerics into the machine-readable
contract), pins that the sibling docs carry no BIOS numeric equations
(SCSI/BIOS separation at the value level), and pins that the ledger
document never claims VERIFIED/OBSERVED as achieved status and never
equates raw SCSI ($D8/$D9/$DA/$DD) observations with the BIOS ABI.

Refs #150. Parent #15 is Refs only (this guard does not complete BIOS API
behaviour or game compatibility).
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "research" / "150-cd-play-abi.md"
SPEC = ROOT / "spec" / "api_contracts.json"
UNRESOLVED = ROOT / "docs" / "cdda-unresolved-facts.md"
CORE_OBS = ROOT / "docs" / "cdda-core-observation.md"

ALLOWED_CONTRACT = {"UNKNOWN", "HYPOTHESIS"}
ALLOWED_MAPPING = {"HYPOTHESIS", "UNKNOWN"}
FORBIDDEN_STATUS = {"VERIFIED", "OBSERVED"}

# R2-4/R3-2: explicit allowlist for VERIFIED/OBSERVED mentions. The ledger
# doc currently contains exactly these two disclaimer sentences; any other
# VERIFIED/OBSERVED occurrence on the same line is a positive status claim
# and must fail, even if an allowlisted disclaimer (or an unrelated
# negation) coexists elsewhere on that line. This is plain substring
# matching, not NL semantics: it does not judge Japanese meaning, it only
# removes the allowlisted disclaimer spellings and rejects a line whose
# remainder still mentions VERIFIED/OBSERVED.
ALLOWED_VERIFIED_PHRASES = (
    "VERIFIED の項目はない",
    "VERIFIED/OBSERVED を達成状態として含まない",
)


def _strip_md_decorations(text: str) -> str:
    """Remove bold/code/strike markdown decorations for status search.

    Plain character removal only (no NL semantics): lets `` `VERIFIED` ``,
    ``**VERIFIED**`` and ``~~VERIFIED~~`` evasions still match the plain
    ``VERIFIED``/``OBSERVED`` substring check.
    """
    return text.replace("`", "").replace("*", "").replace("~", "")


def is_allowed_verified_line(line: str) -> bool:
    """True iff a VERIFIED/OBSERVED line carries no affirmative claim.

    R3-2 fail-closed fix: remove every allowlisted disclaimer occurrence
    from the line, then reject the line if the remainder still mentions
    VERIFIED/OBSERVED (after stripping `` `*~ `` decorations). A line that
    pairs an affirmative claim with a genuine disclaimer on the same line
    (e.g. ``CD_PLAY は VERIFIED である。VERIFIED の項目はない。``) is
    therefore rejected. Plain substring matching only, no NL semantics.
    """
    remainder = line
    for phrase in ALLOWED_VERIFIED_PHRASES:
        remainder = remainder.replace(phrase, "")
    normalized = _strip_md_decorations(remainder)
    return ("VERIFIED" not in normalized) and ("OBSERVED" not in normalized)


def line_has_status_cell_claim(line: str) -> bool:
    """True iff a markdown table cell claims VERIFIED/OBSERVED as status.

    Structural check: split a '|' table row into cells, strip `` `*~ ``
    markdown decorations from each cell, and reject a cell that still
    contains VERIFIED/OBSERVED as a substring (so ``**VERIFIED**``,
    ``` ``VERIFIED`` ```, or ``VERIFIED/OBSERVED`` cells are caught). A
    disclaimer sentence is not a table row with a status cell, so the two
    checks are complementary. Plain substring matching only.
    """
    stripped = line.strip()
    if not stripped.startswith("|"):
        return False
    cells = [
        _strip_md_decorations(cell.strip())
        for cell in stripped.strip("|").split("|")
    ]
    return any(
        ("VERIFIED" in cell) or ("OBSERVED" in cell) for cell in cells
    )


def load_cd_play():
    data = json.loads(SPEC.read_text(encoding="utf-8"))
    apis = data.get("apis", [])
    for entry in apis:
        if entry.get("slot") == 6 and entry.get("candidate_name") == "CD_PLAY":
            return entry
    raise AssertionError("CD_PLAY slot 6 not found in spec/api_contracts.json")


class SpecJsonPinsTest(unittest.TestCase):
    def test_cd_play_stays_unverified(self):
        entry = load_cd_play()
        self.assertEqual(entry.get("provenance_status"), "PENDING")
        self.assertEqual(entry.get("implementation_status"), "NOT_STARTED")
        verification = entry.get("verification", {})
        self.assertEqual(verification.get("status"), "NOT_RUN")
        self.assertFalse(verification.get("executed_callee"))

    def test_cd_play_contract_fields_stay_unknown_or_hypothesis(self):
        entry = load_cd_play()
        contract = entry.get("contract", {})
        self.assertTrue(contract, "CD_PLAY contract must exist")
        for field, claim in contract.items():
            status = claim.get("status")
            self.assertIn(
                status,
                ALLOWED_CONTRACT,
                f"contract.{field}.status must stay UNKNOWN/HYPOTHESIS, got {status!r}",
            )
            self.assertNotIn(status, FORBIDDEN_STATUS)

    def test_cd_play_contract_values_stay_unknown_no_numeric_promotion(self):
        # Value-level cross-check: the caller-side numerics pinned in the
        # ledger doc ($00/$40/$80/$C0, 0/1/2 modes) must NOT be promoted
        # into the machine-readable contract. Every contract value stays
        # the literal "UNKNOWN", so no numeric BIOS claim exists here.
        entry = load_cd_play()
        contract = entry.get("contract", {})
        self.assertTrue(contract, "CD_PLAY contract must exist")
        for field, claim in contract.items():
            self.assertEqual(
                claim.get("value"),
                "UNKNOWN",
                f"contract.{field}.value must stay UNKNOWN "
                "(caller numerics are CALLER claims, not contract truth)",
            )

    def test_cd_play_mapping_stays_hypothesis(self):
        entry = load_cd_play()
        self.assertIn(entry.get("mapping_status"), ALLOWED_MAPPING)
        for obs in entry.get("name_observations", []):
            self.assertIn(obs.get("status"), ALLOWED_MAPPING)


class LedgerDocPinsTest(unittest.TestCase):
    def test_doc_disclaims_verified(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("VERIFIED の項目はない", text)

    def test_doc_claims_no_positive_verified_or_observed_status(self):
        lines = DOC.read_text(encoding="utf-8").splitlines()
        for line in lines:
            if "VERIFIED" in line or "OBSERVED" in line:
                # Allowlist check: after removing every allowlisted
                # disclaimer occurrence, the remainder must not mention
                # VERIFIED/OBSERVED. An affirmative claim sharing a line
                # with a genuine disclaimer is still rejected (R3-2
                # fail-closed). No NL semantics are claimed.
                self.assertTrue(
                    is_allowed_verified_line(line),
                    f"positive VERIFIED/OBSERVED claim forbidden: {line!r}",
                )
                # Structural check: no markdown table status cell may be
                # VERIFIED/OBSERVED as achieved status.
                self.assertFalse(
                    line_has_status_cell_claim(line),
                    f"table status cell VERIFIED/OBSERVED forbidden: {line!r}",
                )

    def test_unrelated_negation_does_not_excuse_verified_status(self):
        # R2-4 RED: the previous `ない|含まない|変更しない|未実装`
        # coexistence check passed each of these lines (an unrelated ない
        # appears elsewhere), but none carries an allowlisted disclaimer
        # phrase, so each is an affirmative VERIFIED/OBSERVED claim and
        # must be rejected. One synthetic table-status case is included
        # for the structural check.
        bad_lines = [
            "| foo | VERIFIED | 備考はない |",
            "結果は VERIFIED である。前提観測が未実施のため詳細はない。",
            "OBSERVED と記録するが、当該箇所の変更しない部分はない。",
        ]
        naive = re.compile(r"ない|含まない|変更しない|未実装")
        for bad in bad_lines:
            # Document the false negative: the old coexistence check
            # would have accepted these lines.
            self.assertIsNotNone(
                naive.search(bad),
                f"RED fixture must trigger the old false negative: {bad!r}",
            )
            self.assertFalse(
                is_allowed_verified_line(bad),
                f"affirmative VERIFIED/OBSERVED must be rejected: {bad!r}",
            )
        self.assertTrue(
            line_has_status_cell_claim("| foo | VERIFIED | 備考はない |")
        )
        # The two genuine disclaimer lines in the ledger must still pass.
        for good in (
            "よって VERIFIED の項目はない。既存ドキュメントのステータスは変更しない。",
            "(4) 本書が VERIFIED/OBSERVED を達成状態として含まないこと。",
        ):
            self.assertTrue(is_allowed_verified_line(good))
            self.assertFalse(line_has_status_cell_claim(good))

    def test_affirmative_with_disclaimer_same_line_is_rejected(self):
        # R3-2 RED: the previous `any(phrase in line)` allowlist passed a
        # line that pairs an affirmative VERIFIED/OBSERVED claim with a
        # genuine disclaimer on the same line. The remainder check must
        # reject each of these, while the bare disclaimers still pass.
        # Plain substring matching only, no NL semantics.
        bad_lines = [
            "CD_PLAY は VERIFIED である。VERIFIED の項目はない。",
            "CD_PLAY は OBSERVED である。VERIFIED の項目はない。",
            "CD_PLAY は **VERIFIED** である。VERIFIED の項目はない。",
            "CD_PLAY は `OBSERVED` である。VERIFIED/OBSERVED を達成状態として含まない。",
        ]
        for bad in bad_lines:
            # Document the false negative: the old substring allowlist
            # accepted every line carrying a genuine disclaimer phrase.
            self.assertTrue(
                any(phrase in bad for phrase in ALLOWED_VERIFIED_PHRASES),
                f"RED fixture must trigger the old false negative: {bad!r}",
            )
            self.assertFalse(
                is_allowed_verified_line(bad),
                f"affirmative claim with disclaimer must be rejected: {bad!r}",
            )
        # Bold/code-markdown evasions in table status cells are caught.
        for bad_cell in (
            "| foo | **VERIFIED** | 備考 |",
            "| foo | `OBSERVED` | 備考 |",
            "| foo | VERIFIED/OBSERVED | 備考 |",
        ):
            self.assertTrue(
                line_has_status_cell_claim(bad_cell),
                f"markdown status-cell evasion must be caught: {bad_cell!r}",
            )
            self.assertFalse(
                is_allowed_verified_line(bad_cell),
                f"markdown status-cell claim must be rejected: {bad_cell!r}",
            )

    def test_doc_keeps_evidence_vocabulary(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("CALLER", "HLE", "UNKNOWN", "BLOCKED"):
            self.assertIn(token, text, f"evidence token {token} missing from ledger")

    def test_doc_keeps_scsi_bios_separation(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("## 4. 生SCSIコマンドとBIOS ABIの切り分け", text)
        self.assertIn("ゲストの CD_PLAY 呼出を経由していない", text)
        self.assertIn("対応づけとして主張しない", text)
        for sig in ("$D8", "$D9", "$DA", "$DD"):
            self.assertIn(sig, text)

    def test_doc_keeps_caller_codes_as_caller(self):
        text = DOC.read_text(encoding="utf-8")
        for token in ("_bh", "_dh", "CDPLAY_MUTE", "CDPLAY_REPEAT", "CDPLAY_NORMAL"):
            self.assertIn(token, text)
        # Mode/type codes are caller-side (HuCC) knowledge, not BIOS proof.
        self.assertIn("CALLER", text)


class CallerNumericPinsTest(unittest.TestCase):
    """Concrete value cross-checks for the caller-side (HuCC) spellings.

    These pin the exact code spellings the ledger records as CALLER claims.
    They do NOT verify BIOS truth: the paired spec-JSON and cross-doc tests
    below pin that these numerics are never promoted into verified ABI.
    """

    def test_doc_pins_start_kind_codes(self):
        text = DOC.read_text(encoding="utf-8")
        # §1 start-kind row: `_bh` with all four caller-side codes.
        self.assertIn("`_bh`", text)
        for code in ("`$00`", "`$40`", "`$80`", "`$C0`", "$00/$40/$80/$C0"):
            self.assertIn(code, text, f"start-kind code {code} missing from ledger")
        self.assertIn("CD_SECTOR/MSF/TRACK/CURRPOS", text)

    def test_doc_pins_dh_bit_split(self):
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("`_dh`", text)
        self.assertIn("上位2bit", text)
        self.assertIn("下位6bit", text)
        self.assertIn("CD_PLAYMODE=%00111111", text)

    def test_doc_pins_mode_values_with_endofdisc_caveat(self):
        text = DOC.read_text(encoding="utf-8")
        for spelling in ("0=`CDPLAY_MUTE`", "1=`CDPLAY_REPEAT`", "2=`CDPLAY_NORMAL`"):
            self.assertIn(spelling, text, f"mode spelling {spelling} missing")
        # The HuCC source itself doubts ENDOFDISC; the ledger must keep the
        # caveat so the 0-value overlap (MUTE=0) is never read as BIOS proof.
        self.assertIn("`CDPLAY_ENDOFDISC=0`", text)
        self.assertIn("XXX: really?", text)
        self.assertIn("同値で意味が重なる", text)

    def test_doc_pins_scsi_mode_non_equation(self):
        # §4 must keep the SCSI/BIOS non-equation at the value level:
        # `$D9` modes are listed next to the caller mode names only to say
        # the correspondence is unobserved (BLOCKED), never as an equation.
        text = DOC.read_text(encoding="utf-8")
        self.assertIn("`$D9` mode 0/1/2/3", text)
        self.assertIn("`CDPLAY_MUTE/REPEAT/NORMAL` との対応は未観測", text)


class CrossDocSeparationTest(unittest.TestCase):
    def test_unresolved_facts_keep_abi_unknown(self):
        text = UNRESOLVED.read_text(encoding="utf-8")
        self.assertIn("CD_PLAY", text)
        self.assertIn("UNKNOWN のまま", text)

    def test_core_observation_stays_scsi_only(self):
        text = CORE_OBS.read_text(encoding="utf-8")
        self.assertIn("診断のみ", text)
        self.assertIn("ABI は UNKNOWN", text)

    def test_cross_docs_carry_no_bios_numeric_equations(self):
        # Value-level SCSI/BIOS separation: sibling docs must not carry the
        # caller register/mode numerics as BIOS claims. They name CD_PLAY
        # as an identifier and keep the ABI UNKNOWN; the concrete codes
        # live only in the §150 ledger as CALLER claims.
        for path in (UNRESOLVED, CORE_OBS):
            text = path.read_text(encoding="utf-8")
            for token in ("_bh", "_dh", "CDPLAY_", "CD_PLAYMODE"):
                self.assertNotIn(
                    token,
                    text,
                    f"{path.name} must not carry caller token {token} "
                    "as a BIOS claim (SCSI/BIOS separation)",
                )


if __name__ == "__main__":
    unittest.main()
