import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "ex_scrmod.s"
DOC = ROOT / "docs" / "47-ex-scrmod-contract.md"
B1_DOC = ROOT / "docs" / "47-ex-scrmod-b1.md"

# Minimal ordered allowlist for this preservation-only scaffold (R13-01/R13-02).
# Any executable instruction not matching this exact sequence is rejected.
EXPECTED_SEQUENCE = ["php", "pha", "phx", "phy", "ply", "plx", "pla", "plp", "rts"]
ALLOWED_DIRECTIVES = {".setcpu", ".segment", ".export"}


def extract_executable_instructions(text: str):
    """Return ordered executable instruction mnemonics (lowercased).

    Fail-closed: only known directives/labels/empty/comment lines are ignored.
    Any other line is treated as an executable instruction and must be a bare
    mnemonic with no operand (as required by this scaffold).
    """
    instructions = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        if line.endswith(":"):
            # label
            continue
        lower = line.lower()
        if any(lower == d or lower.startswith(d + " ") or lower.startswith(d + "\t") for d in ALLOWED_DIRECTIVES):
            continue
        # Executable instruction candidate: must be a bare mnemonic, no operands.
        parts = line.split(None, 1)
        mnemonic = parts[0].lower()
        if len(parts) != 1:
            raise AssertionError(
                f"unexpected operand/non-bare instruction at line {lineno}: {raw!r}"
            )
        if not re.fullmatch(r"[a-z][a-z0-9]*", mnemonic):
            raise AssertionError(f"unparseable instruction token at line {lineno}: {raw!r}")
        instructions.append(mnemonic)
    return instructions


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
        got = extract_executable_instructions(text)
        self.assertEqual(got, EXPECTED_SEQUENCE)

    def test_contract_docs_present(self):
        self.assertTrue(DOC.exists(), "docs/47-ex-scrmod-contract.md missing")
        self.assertTrue(B1_DOC.exists(), "docs/47-ex-scrmod-b1.md missing")
        doc = DOC.read_text(encoding="utf-8").lower()
        self.assertIn("synthetic", doc)
        # Must not claim verification/promotion.
        self.assertNotIn("genuine abi verified: true", doc)
        self.assertNotIn("release_eligible=true", doc)


if __name__ == "__main__":
    unittest.main()
