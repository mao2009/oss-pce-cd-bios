import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "ex_scrmod.s"
DOC = ROOT / "docs" / "47-ex-scrmod-contract.md"
B1_DOC = ROOT / "docs" / "47-ex-scrmod-b1.md"

# Complete ordered allowlist for the fixed B1 preservation-only scaffold.
# Includes directives, export, entry label position, and executable sequence.
EXPECTED_LINES = [
    '.setcpu "huc6280"',
    '.segment "BOOT"',
    ".export ex_scrmod_entry",
    "ex_scrmod_entry:",
    "php",
    "pha",
    "phx",
    "phy",
    "ply",
    "plx",
    "pla",
    "plp",
    "rts",
]


def normalize_scaffold_lines(text: str):
    """Return normalized non-empty, non-comment scaffold lines.

    Normalization is intentionally minimal (comment strip + trim + collapse
    whitespace). It must not accept semantically different assembler input.
    """
    out = []
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        line = re.sub(r"\s+", " ", line)
        out.append(line)
    return out


def validate_scaffold_text(text: str):
    got = normalize_scaffold_lines(text)
    if got != EXPECTED_LINES:
        raise AssertionError(f"scaffold mismatch: {got}")


class ExScrmodScaffoldGuardTests(unittest.TestCase):
    def test_scaffold_source_exists_and_is_fail_closed_experimental(self):
        self.assertTrue(SRC.exists(), "src/ex_scrmod.s missing")
        text = SRC.read_text(encoding="utf-8")
        # Safety/non-promotion markers
        for needle in [
            "EXPERIMENTAL",
            "NOT a compatible System Card BIOS",
            "NOT the genuine EX_SCRMOD ABI",
            "NOT release eligible",
            "NOT DEV_CALLABLE",
            "SIMULATED",
            "NO VDC/MMIO writes",
        ]:
            self.assertIn(needle, text)
        lower = text.lower()
        for bad in ["genuine abi verified: true", "release_eligible=true", "production adoption claimed"]:
            self.assertNotIn(bad, lower)

    def test_scaffold_exact_ordered_allowlist_sequence(self):
        text = SRC.read_text(encoding="utf-8")
        validate_scaffold_text(text)

    def test_contract_docs_present(self):
        self.assertTrue(DOC.exists(), "docs/47-ex-scrmod-contract.md missing")
        self.assertTrue(B1_DOC.exists(), "docs/47-ex-scrmod-b1.md missing")
        doc = DOC.read_text(encoding="utf-8").lower()
        self.assertIn("synthetic", doc)
        # Must not claim verification/promotion.
        self.assertNotIn("genuine abi verified: true", doc)
        self.assertNotIn("release_eligible=true", doc)

    def test_mutations_rejected_and_normalized_comments_whitespace_accepted(self):
        base = SRC.read_text(encoding="utf-8")
        # sanity
        validate_scaffold_text(base)

        accepted = [
            base.replace("    php", "    php   "),  # whitespace
            base.replace("    php", "    php ; comment"),  # comment
            base.replace(".export ex_scrmod_entry", ".export   ex_scrmod_entry"),
        ]
        for i, text in enumerate(accepted):
            with self.subTest(accepted=i):
                validate_scaffold_text(text)

        mutations = {
            "entry_moved_after_php": base.replace(
                "ex_scrmod_entry:\n    php", "    php\nex_scrmod_entry:", 1
            ),
            "entry_missing": base.replace("ex_scrmod_entry:\n", "", 1),
            "entry_duplicated": base.replace(
                "ex_scrmod_entry:\n", "ex_scrmod_entry:\nex_scrmod_entry:\n", 1
            ),
            "entry_renamed": base.replace("ex_scrmod_entry:", "other_entry:", 1),
            "segment_changed": base.replace('.segment "BOOT"', '.segment "CODE"', 1),
            "segment_inserted_mid_body": re.sub(r"(?m)^(    pla\b.*\n)", r'\1.segment "BOOT"\n', base, count=1),
            "export_target_changed": base.replace(".export ex_scrmod_entry", ".export other_entry", 1),
            "cpu_changed": base.replace('.setcpu "huc6280"', '.setcpu "6502"', 1),
            "directive_missing_export": base.replace(".export ex_scrmod_entry\n", "", 1),
            "directive_duplicated_setcpu": base.replace(
                '.setcpu "huc6280"\n', '.setcpu "huc6280"\n.setcpu "huc6280"\n', 1
            ),
            "unknown_directive_added": base.replace(
                ".export ex_scrmod_entry\n", ".export ex_scrmod_entry\n.import foo\n", 1
            ),
            "ply_plx_swapped": re.sub(
                r"(?m)^(    ply\b.*\n)(    plx\b.*\n)", r"\2\1", base, count=1
            ),
            "save_missing_phx": re.sub(r"(?m)^    phx\b.*\n", "", base, count=1),
            "restore_missing_pla": re.sub(r"(?m)^    pla\b.*\n", "", base, count=1),
            "duplicate_instruction_phy": re.sub(r"(?m)^(    phy\b.*\n)", r"\1\1", base, count=1),
            "rts_missing": base.replace("    rts\n", "", 1),
            "stx_mixed_in": base.replace("    rts\n", "    stx $0000\n    rts\n", 1),
            "stz_mixed_in": base.replace("    rts\n", "    stz $0000\n    rts\n", 1),
            "tam_mixed_in": base.replace("    rts\n", "    tam #$01\n    rts\n", 1),
            "tma_mixed_in": base.replace("    rts\n", "    tma #$01\n    rts\n", 1),
            "branch_mixed_in": base.replace("    rts\n", "    bne ex_scrmod_entry\n    rts\n", 1),
            "jsr_mixed_in": base.replace("    rts\n", "    jsr $1234\n    rts\n", 1),
            "comment_disguise_rts": base.replace("    rts\n", "    ; rts\n", 1),
        }
        for name, text in mutations.items():
            with self.subTest(mutation=name):
                with self.assertRaises(AssertionError):
                    validate_scaffold_text(text)


if __name__ == "__main__":
    unittest.main()
