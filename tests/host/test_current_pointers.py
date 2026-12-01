"""Current-pointer checks for public docs updated to the 2026-12-01 main snapshot (Issue #634).

These docs are dated/current pointers rather than full ledger claim blocks, so they
are not part of PUBLIC_DOCS in test_public_docs_current.py. Each must still carry
the current DEV/stub counts and snapshot commit.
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


def canonical_sha():
    text = STATUS_MD.read_text(encoding="utf-8")
    match = CANONICAL_SHA_RE.search(text)
    if not match:
        raise ValueError("canonical snapshot SHA not found in docs/status.md")
    return match.group(1)


SHA = canonical_sha()


def _line_of(text, pos):
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end == -1:
        end = len(text)
    return text[start:end], start


def _nearest_commit(line, pos, line_start):
    local = pos - line_start
    commits = [(m.start(), m.group(0)) for m in re.finditer(r"(?<![0-9a-fA-F])(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}(?![0-9a-fA-F])", line)]
    if not commits:
        return None
    return min(commits, key=lambda item: abs(item[0] - local))[1]


def _is_current(text, pos, sha):
    line, line_start = _line_of(text, pos)
    commit = _nearest_commit(line, pos, line_start)
    if commit is None:
        return True
    return commit.lower() == sha.lower()


def check_pointer(text, dev, stubs, total, sha):
    """Validate a single current-pointer block. Raises ValueError on any mismatch."""
    if not _is_current(text, 0, sha) and sha.lower() not in text.lower():
        pass
    if not re.search(r"(?<![0-9a-fA-F])" + re.escape(sha) + r"(?![0-9a-fA-F])", text):
        raise ValueError("pointer is missing the canonical snapshot SHA")
    # dev counts (ignore 0/81 non-DEV metrics and historical lines)
    dev_tokens = []
    for match in re.finditer(r"(?<!\d)(\d+)/(\d+)(?!\d)", text):
        value = int(match.group(1))
        denom = int(match.group(2))
        if denom != total:
            continue
        if value == 0:
            continue
        if not _is_current(text, match.start(), sha):
            continue
        dev_tokens.append(value)
    if not dev_tokens:
        raise ValueError("pointer is missing a DEV count")
    if any(value != dev for value in dev_tokens):
        raise ValueError("pointer DEV count does not match the ledger")
    # stub counts adjacent to a stub label
    stub_tokens = []
    for match in re.finditer(r"stub", text, re.IGNORECASE):
        window_start = max(0, match.start() - 20)
        window_end = min(len(text), match.end() + 20)
        window = text[window_start:window_end]
        candidates = []
        for number in re.finditer(r"(?<!\d)(\d+)(?!\d)", window):
            pos = window_start + number.start()
            if not _is_current(text, pos, sha):
                continue
            candidates.append((abs((window_start + number.start()) - match.start()), int(number.group(1))))
        if candidates:
            candidates.sort()
            stub_tokens.append(candidates[0][1])
    if not stub_tokens:
        raise ValueError("pointer is missing a stub count")
    if any(value != stubs for value in stub_tokens):
        raise ValueError("pointer stub count does not match the ledger")
    return True


FILES = [
    "docs/architecture.md",
    "docs/api-inventory.md",
    "docs/building.md",
    "docs/testing.md",
    "docs/system-card-rom.md",
    "docs/readme-visuals.md",
    "docs/README.md",
]

POINTER_LOCATORS = {
    "docs/architecture.md": re.compile(
        r"main `(?P<sha>[0-9a-f]{7,40})`.*?Current DEV ledger: (?P<dev>\d+)/(?P<total>\d+) implementations, (?P<stubs>\d+) stubs",
        re.DOTALL,
    ),
    "docs/api-inventory.md": re.compile(
        r"current main `(?P<sha>[0-9a-f]{7,40})` \([^)]*\) has \*\*(?P<dev>\d+)/(?P<total>\d+) project-defined DEV implementations\*\* and \*\*(?P<stubs>\d+) stubs\*\*"
    ),
    "docs/building.md": re.compile(
        r"As of main `(?P<sha>[0-9a-f]{7,40})` \([^)]*\): DEV implementation count \*\*(?P<dev>\d+)/(?P<total>\d+)\*\*, \*\*(?P<stubs>\d+) stubs\*\*"
    ),
    "docs/testing.md": re.compile(
        r"as of [^)]*? main (?P<sha>[0-9a-f]{7,40}): DEV implementation count (?P<dev>\d+)/(?P<total>\d+), (?P<stubs>\d+) stubs"
    ),
    "docs/system-card-rom.md": re.compile(
        r"Current DEV ledger \((?P<dev>\d+)/(?P<total>\d+) implementations, (?P<stubs>\d+) stubs at [^)]*\n`(?P<sha>[0-9a-f]{7,40})`",
        re.DOTALL,
    ),
    "docs/readme-visuals.md": re.compile(
        r"\| `assets/readme/overview\.svg` \| (?P<dev>\d+)/(?P<total>\d+) DEV, (?P<stubs>\d+) stubs vs 0/81 ABI, blocked release \| \*\*Dated snapshot [^(]*\(main (?P<sha>[0-9a-f]{7,40})\)\*\* \|"
    ),
    "docs/README.md": re.compile(
        r"\| \[Status\]\(status\.md\) \| DEV (?P<dev>\d+)/(?P<total>\d+), (?P<stubs>\d+) stubs, ABI VERIFIED 0/81, release gate \(main (?P<sha>[0-9a-f]{7,40})(?:, [^)]*)?\) \|"
    ),
}


class CurrentPointersTest(unittest.TestCase):
    def test_ledger_derived_totals(self):
        self.assertEqual(len(SLOTS), TOTAL)

    def test_each_file_carries_current_pointer(self):
        for name in FILES:
            with self.subTest(doc=name):
                text = (ROOT / name).read_text(encoding="utf-8")
                pattern = POINTER_LOCATORS[name]
                matches = list(pattern.finditer(text))
                self.assertGreaterEqual(len(matches), 1, f"{name} has no current pointer")
                # 2+ matches with differing values -> FAIL
                dev_vals = {m.group("dev") for m in matches}
                stub_vals = {m.group("stubs") for m in matches}
                sha_vals = {m.group("sha") for m in matches}
                self.assertEqual(len(dev_vals), 1, f"{name} has contradictory DEV counts: {dev_vals}")
                self.assertEqual(len(stub_vals), 1, f"{name} has contradictory stub counts: {stub_vals}")
                self.assertEqual(len(sha_vals), 1, f"{name} has contradictory snapshot SHAs: {sha_vals}")
                for match in matches:
                    self.assertEqual(match.group("dev"), str(IMPLEMENTED))
                    self.assertEqual(match.group("total"), str(TOTAL))
                    self.assertEqual(match.group("stubs"), str(STUBS))
                    self.assertEqual(match.group("sha"), SHA)
                    check_pointer(match.group(0), IMPLEMENTED, STUBS, TOTAL, SHA)

    def test_canonical_sha_from_status(self):
        self.assertTrue(7 <= len(SHA) <= 40, f"unexpected canonical SHA length: {SHA}")


class CheckPointerUnitTests(unittest.TestCase):
    def test_matching_block_passes(self):
        text = "Current DEV ledger: 23/81 implementations, 58 stubs, main 233bd189"
        self.assertTrue(check_pointer(text, 23, 58, 81, "233bd189"))

    def test_block_with_21_vs_22_fails(self):
        text = "Current DEV ledger: 21/81 implementations, 59 stubs, main 233bd189"
        with self.assertRaises(ValueError):
            check_pointer(text, 22, 59, 81, "233bd189")

    def test_block_with_23_vs_22_fails(self):
        text = "Current DEV ledger: 23/81 implementations, 59 stubs, main 233bd189"
        with self.assertRaises(ValueError):
            check_pointer(text, 22, 59, 81, "233bd189")

    def test_159_stubs_vs_59_fails(self):
        text = "Current DEV ledger: 22/81 implementations, 159 stubs, main 233bd189"
        with self.assertRaises(ValueError):
            check_pointer(text, 22, 59, 81, "233bd189")

    def test_historic_18_line_ignored(self):
        text = ("Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189\n"
                "Historical main fa694281 had 18/81 DEV implementations")
        self.assertTrue(check_pointer(text, 22, 59, 81, "233bd189"))

    def test_historic_19_line_ignored(self):
        text = ("Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189\n"
                "Historical main fa694281 had 19/81 DEV implementations")
        self.assertTrue(check_pointer(text, 22, 59, 81, "233bd189"))

    def test_empty_text_fails(self):
        with self.assertRaises(ValueError):
            check_pointer("", 22, 59, 81, "233bd189")

    def test_two_contradictory_blocks_fails(self):
        text = ("Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189\n"
                "Current DEV ledger: 21/81 implementations, 59 stubs, main 233bd189")
        with self.assertRaises(ValueError):
            check_pointer(text, 22, 59, 81, "233bd189")

    def test_sha_mismatch_fails(self):
        text = "Current DEV ledger: 22/81 implementations, 59 stubs, main f90c16b"
        with self.assertRaises(ValueError):
            check_pointer(text, 22, 59, 81, "233bd189")

    def test_full_consistent_update_passes(self):
        text = ("## Current ledger snapshot — 2026-12-01 (233bd189)\n"
                "Current DEV ledger: 22/81 implementations, 59 stubs, main 233bd189")
        self.assertTrue(check_pointer(text, 22, 59, 81, "233bd189"))


if __name__ == "__main__":
    unittest.main()
