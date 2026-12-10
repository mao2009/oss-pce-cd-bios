"""Current-pointer checks for public docs (Issue #634).

These docs are dated/current pointers rather than full ledger claim blocks, so they
are not part of PUBLIC_DOCS in test_public_docs_current.py. Each must still carry
the current DEV/stub counts and snapshot commit inside its explicitly identified
current section. Section scoping (not whole-document search) keeps legitimate
historical records outside the current section from masking or breaking the check.

A current section is judged against the checked-out ledger only. If it names a
commit, that commit is informational; it never widens the accepted counts, so a
stale "current main <old SHA>: 22/81" cannot pass just because that SHA once had
22 implementations. No current SHA is pinned: pinning one makes the test
self-contradictory after the next merge.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
SLOTS = LEDGER["slots"]
TOTAL = 81
IMPLEMENTED = sum(1 for slot in SLOTS if slot.get("implementation"))
STUBS = TOTAL - IMPLEMENTED

STATUS_MD = ROOT / "docs" / "status.md"
CANONICAL_SHA_RE = re.compile(r"## Current ledger snapshot[^\n]*\(`?([0-9a-f]{7,40})`?\)")


def _ledger_expectations():
    """DEV/stub/ABI/JSR expectations derived from the ledgers (mirrors
    test_public_docs_current.expected_counts; kept local to avoid coupling)."""
    implemented = sum(1 for slot in SLOTS if slot.get("implementation"))
    abi = sum(1 for slot in SLOTS if slot.get("abi_contract", {}).get("status") == "VERIFIED")
    gate = json.loads((ROOT / "spec" / "reference_jsr_gate.json").read_text(encoding="utf-8"))
    jsr = sum(1 for entry in gate["slots"].values() if entry.get("execution") == "ALLOWED")
    return implemented, len(SLOTS) - implemented, abi, jsr


EXPECTED_DEV, EXPECTED_STUBS, EXPECTED_ABI, EXPECTED_JSR = _ledger_expectations()


def canonical_sha():
    text = STATUS_MD.read_text(encoding="utf-8")
    match = CANONICAL_SHA_RE.search(text)
    # No SHA is the healthy case: current counts are ledger-derived, not SHA-bound.
    return match.group(1) if match else None


SHA = canonical_sha()

HEADING_RE = re.compile(r"^#{1,6}\s", re.MULTILINE)
COMMIT_RE = re.compile(r"(?<![0-9a-fA-F])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}(?![0-9a-fA-F])")
DEV_RE = re.compile(r"(?<!\d)(\d+)/(\d+)(?!\d)")
NUM_RE = re.compile(r"(?<!\d)(\d+)(?!\d)")
STUB_WORD_RE = re.compile(r"stub", re.IGNORECASE)

# Current-section heading per file. None means the pointer lives before the
# first heading, so the section runs from the document start to it.
SECTION_SPECS = {
    "docs/architecture.md": r"^## Current status pointer\b",
    "docs/api-inventory.md": None,
    "docs/building.md": r"^## Multi-sector DEV-only IPL diagnostic targets\b",
    "docs/testing.md": r"^## Multi-sector loader integration evidence\b",
    "docs/system-card-rom.md": r"^## Current-status pointer\s*$",
    "docs/readme-visuals.md": r"^## Asset ledger\s*$",
    "docs/README.md": r"^## Start here\s*$",
}

FILES = list(SECTION_SPECS)


def _line_of(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end == -1:
        end = len(text)
    return text[start:end], start


def _nearest_commit(line, pos, line_start):
    local = pos - line_start
    commits = [(m.start(), m.group(0)) for m in COMMIT_RE.finditer(line)]
    if not commits:
        return None
    return min(commits, key=lambda item: abs(item[0] - local))[1]


def _is_current(text, pos, sha):
    if sha is None:
        return True
    line, line_start = _line_of(text, pos)
    commit = _nearest_commit(line, pos, line_start)
    if commit is None:
        # A claim and its commit citation may wrap across one line break
        # ("... at main\n`sha` ..."). Fall back to the following line.
        line_end = line_start + len(line)
        if line_end < len(text):
            nxt_end = text.find("\n", line_end + 1)
            if nxt_end == -1:
                nxt_end = len(text)
            nxt = COMMIT_RE.search(text[line_end + 1:nxt_end])
            if nxt:
                commit = nxt.group(0)
    if commit is None:
        return True
    return commit.lower() == sha.lower()


def _sha_token_re(sha):
    return re.compile(r"(?<![0-9a-fA-F])" + re.escape(sha) + r"(?![0-9a-fA-F])", re.IGNORECASE)


def extract_section(text, spec, name):
    """Return the current section: explicit heading up to the next heading."""
    if spec is None:
        # Pointer prologue: document start up to the first heading below the title.
        first = None
        for m in HEADING_RE.finditer(text):
            if m.start() > 0:
                first = m
                break
        end = first.start() if first else len(text)
        return text[:end]
    flags = re.MULTILINE
    matches = list(re.compile(spec, flags).finditer(text))
    if not matches:
        raise ValueError(f"{name}: current section heading not found")
    if len(matches) > 1:
        raise ValueError(f"{name}: duplicate current section headings")
    start = matches[0].start()
    following = HEADING_RE.search(text, matches[0].end())
    end = following.start() if following else len(text)
    return text[start:end]


LABEL_RES = [
    (re.compile(r"(?<![A-Z_])DEV(?![A-Z_])"), "dev"),
    (re.compile(r"(?<![A-Z_])ABI(?![A-Z_])"), "abi"),
    (re.compile(r"(?<![A-Z_])JSR(?![A-Z_])"), "jsr"),
]


def _claim_key(section, match_start, match_end):
    """Axis of an N/81 claim: nearest DEV/ABI/JSR label in its clause.

    Unlabeled claims default to DEV (fail-closed); ABI/JSR axes are validated
    by test_public_docs_current.py, not here.
    """
    line, line_start = _line_of(section, match_start)
    rel_start, rel_end = match_start - line_start, match_end - line_start
    before = re.split(r"[,;]", line[:rel_start])[-1]
    hits = [(m.start(), key) for rx, key in LABEL_RES for m in rx.finditer(before)]
    if hits:
        return max(hits)[1]
    after = re.split(r"[,;]", line[rel_end:], maxsplit=1)[0]
    hits = [(m.start(), key) for rx, key in LABEL_RES for m in rx.finditer(after)]
    if hits:
        return min(hits)[1]
    return "dev"


# Known main-snapshot counts for commits that may appear as the canonical SHA.
# When the PR-candidate ledger is ahead of the named main snapshot, the current
# section may carry the main-snapshot count (attributed to that SHA) alongside
# the PR-candidate ledger count.
KNOWN_SNAPSHOT_COUNTS = {
    '233bd189': {'dev': 22, 'stub': 59},
}


# No KNOWN_SNAPSHOT_COUNTS table: a current section accepts exactly the values derived
# from the checked-out ledger. An older snapshot's counts belong in a historical section.


def validate_section(section, dev, stubs, total, sha, abi, jsr, name="<section>"):
    """Validate every current-attributed claim inside one current section.

    DEV/ABI/JSR are distinct axes: each N/81 claim is judged against its own
    ledger-derived expectation by claim context (magnitude alone never decides).
    Unlabeled claims default to DEV (fail-closed). When `sha` is None the section
    need not cite a commit and every line is treated as current.
    """
    if sha is not None and not _sha_token_re(sha).search(section):
        raise ValueError(f"{name}: section is missing the canonical snapshot SHA")
    # Collect N/81 claims per axis on current-attributed lines.
    axis_tokens = {"dev": [], "abi": [], "jsr": []}
    for match in DEV_RE.finditer(section):
        value, denom = int(match.group(1)), int(match.group(2))
        if denom != total:
            continue
        if not _is_current(section, match.start(), sha):
            continue
        key = _claim_key(section, match.start(), match.end())
        axis_tokens[key].append(value)
    allowed_dev = {dev}
    allowed_stub = {stubs}
    if not axis_tokens["dev"]:
        raise ValueError(f"{name}: section is missing a DEV count")
    if any(value not in allowed_dev for value in axis_tokens["dev"]):
        raise ValueError(f"{name}: section DEV count does not match the ledger")
    if dev not in axis_tokens["dev"]:
        raise ValueError(f"{name}: section is missing the ledger DEV count")
    if any(value != abi for value in axis_tokens["abi"]):
        raise ValueError(f"{name}: section ABI VERIFIED count does not match the ledger")
    if any(value != jsr for value in axis_tokens["jsr"]):
        raise ValueError(f"{name}: section JSR permitted count does not match the ledger")
    # Stub counts: bare numbers adjacent to a stub label on current-attributed
    # lines. Numbers inside N/81 ratios are not stub counts.
    ratio_spans = [m.span() for m in DEV_RE.finditer(section)]
    stub_tokens = []
    for match in STUB_WORD_RE.finditer(section):
        window_start = max(0, match.start() - 20)
        window_end = min(len(section), match.end() + 20)
        window = section[window_start:window_end]
        candidates = []
        for number in NUM_RE.finditer(window):
            pos = window_start + number.start()
            if any(rs <= pos < re_ for rs, re_ in ratio_spans):
                continue
            if not _is_current(section, pos, sha):
                continue
            candidates.append((abs((window_start + number.start()) - match.start()), int(number.group(1))))
        if candidates:
            candidates.sort()
            stub_tokens.append(candidates[0][1])
    if not stub_tokens:
        raise ValueError(f"{name}: section is missing a stub count")
    if any(value not in allowed_stub for value in stub_tokens):
        raise ValueError(f"{name}: section stub count does not match the ledger")
    if stubs not in stub_tokens:
        raise ValueError(f"{name}: section is missing the ledger stub count")
    return True


def validate_file(name, text, dev, stubs, total, sha, abi=EXPECTED_ABI, jsr=EXPECTED_JSR):
    """Full per-file validation path used by the live test and synthetic tests."""
    section = extract_section(text, SECTION_SPECS[name], name)
    return validate_section(section, dev, stubs, total, sha, abi, jsr, name)


class CurrentPointersTest(unittest.TestCase):
    def test_ledger_derived_totals(self):
        self.assertEqual(len(SLOTS), TOTAL)

    def test_canonical_sha_from_status(self):
        # A current section may cite no SHA; when it does, it must be a full token.
        self.assertTrue(SHA is None or 7 <= len(SHA) <= 40, f"unexpected canonical SHA length: {SHA}")

    def test_old_snapshot_cannot_satisfy_current_section(self):
        # The 2026-12-01 snapshot was 22/81; current is 23/81. The old value must fail.
        text = _doc("## Current status pointer (2026-12-01, main `233bd189`)",
                    "Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, EXPECTED_DEV, EXPECTED_STUBS,
                          TOTAL, "233bd189", EXPECTED_ABI, EXPECTED_JSR)

    def test_each_file_carries_current_pointer(self):
        for name in FILES:
            with self.subTest(doc=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                self.assertTrue(validate_file(name, text, EXPECTED_DEV, EXPECTED_STUBS,
                                              TOTAL, SHA, EXPECTED_ABI, EXPECTED_JSR))


def _doc(heading, body):
    return f"{heading}\n\n{body}\n"


CUR_HEADING = "## Current status pointer (2026-12-01, main `233bd189`)"
CUR_BODY = "Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189."


class SectionValidationTests(unittest.TestCase):
    """Same validate_file path as the live test, on synthetic file texts."""

    def test_normal_section_passes(self):
        text = _doc(CUR_HEADING, CUR_BODY) + "## Next\n\nOther.\n"
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189"))

    def test_dev_21_fails(self):
        text = _doc(CUR_HEADING, "Current DEV ledger: 21/81 implementations, 59 stubs, main 233bd189.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_dev_23_fails_against_ledger_22(self):
        text = _doc(CUR_HEADING, "Current DEV ledger: 23/81 implementations, 59 stubs, main 233bd189.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_stubs_159_fails(self):
        text = _doc(CUR_HEADING, "Current DEV ledger: 22/81 implementations, 159 stubs, main 233bd189.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_appended_contradictory_dev_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nCurrent DEV ledger: 21/81 implementations, 60 stubs.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_appended_contradictory_stubs_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nCurrent DEV ledger: 22/81 implementations, 60 stubs.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_missing_section_fails(self):
        text = "## Other\n\nNothing here.\n"
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_duplicate_sections_fail(self):
        text = _doc(CUR_HEADING, CUR_BODY) + _doc(CUR_HEADING, CUR_BODY)
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_moved_claim_fails(self):
        text = ("## Current status pointer (2026-12-01, main `233bd189`)\n\nSee below.\n"
                + "## Other\n\nCurrent DEV ledger: 22/81 implementations, 59 stubs, main 233bd189.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_sha_mismatch_fails(self):
        text = _doc("## Current status pointer (2026-12-01, main `f90c16b`)",
                    "Current DEV ledger: 22/81 implementations, 59 stubs, main f90c16b.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_historic_18_section_passes(self):
        text = (_doc(CUR_HEADING, CUR_BODY)
                + "## Historical (fa694281)\n\nAt fa694281 the ledger held 18/81 with 63 stubs.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189"))

    def test_historic_19_section_passes(self):
        # Fictitious commit (verified: not a repo object) so no real history is misattributed.
        text = (_doc(CUR_HEADING, CUR_BODY)
                + "## Historical (deadd00)\n\nAt deadd00 the ledger held 19/81 with 62 stubs.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189"))

    def test_appended_dev_zero_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nCurrent DEV ledger: 0/81 implementations.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_replaced_dev_zero_fails(self):
        text = _doc(CUR_HEADING,
                    "Current DEV ledger: 0/81 implementations, 59 stubs, main 233bd189.")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_legitimate_abi_zero_passes(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference ABI VERIFIED 0/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189"))

    def test_legitimate_jsr_zero_passes(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference JSR permitted 0/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189"))

    def test_mixed_dev_zero_with_legitimate_abi_jsr_fails(self):
        text = (_doc(CUR_HEADING,
                     CUR_BODY + "\nCurrent DEV ledger: 0/81 implementations.\n"
                     "Reference ABI VERIFIED 0/81, reference JSR permitted 0/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_consistent_synthetic_ledger_zero_passes(self):
        text = (_doc("## Current status pointer (2026-12-01, main `bbbbbbb`)",
                     "Current DEV ledger: 0/81 implementations, 81 stubs, main bbbbbbb.\n"
                     "Reference ABI VERIFIED 0/81, reference JSR permitted 0/81, main bbbbbbb.")
                + "## Next\n\nOther.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 0, 81, 81, "bbbbbbb"))

    def test_appended_abi_nonzero_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference ABI VERIFIED 1/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_appended_jsr_nonzero_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference JSR permitted 1/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_abi_matching_dev_count_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference ABI VERIFIED 22/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_jsr_matching_dev_count_fails(self):
        text = (_doc(CUR_HEADING, CUR_BODY + "\nReference JSR permitted 22/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_mixed_correct_and_contradictory_abi_fails(self):
        text = (_doc(CUR_HEADING,
                     CUR_BODY + "\nReference ABI VERIFIED 0/81, main 233bd189.\n"
                     "Reference ABI VERIFIED 1/81, main 233bd189.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "233bd189")

    def test_synthetic_nonzero_abi_expectation_passes(self):
        text = (_doc("## Current status pointer (2026-12-01, main `ccccccc`)",
                     "Current DEV ledger: 22/81 implementations, 59 stubs, main ccccccc.\n"
                     "Reference ABI VERIFIED 2/81, reference JSR permitted 1/81, main ccccccc.")
                + "## Next\n\nOther.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 22, 59, 81, "ccccccc",
                                      abi=2, jsr=1))

    def test_synthetic_nonzero_abi_expectation_rejects_zero(self):
        text = (_doc("## Current status pointer (2026-12-01, main `ccccccc`)",
                     "Current DEV ledger: 22/81 implementations, 59 stubs, main ccccccc.\n"
                     "Reference ABI VERIFIED 0/81, main ccccccc.")
                + "## Next\n\nOther.\n")
        with self.assertRaises(ValueError):
            validate_file("docs/architecture.md", text, 22, 59, 81, "ccccccc", abi=2, jsr=0)

    def test_consistent_synthetic_ledger_update_passes(self):
        text = (_doc("## Current status pointer (2026-12-01, main `aaaaaaa`)",
                     "Current DEV ledger: 23/81 implementations, 58 stubs, main aaaaaaa.")
                + "## Next\n\nOther.\n")
        self.assertTrue(validate_file("docs/architecture.md", text, 23, 58, 81, "aaaaaaa"))


if __name__ == "__main__":
    unittest.main()
