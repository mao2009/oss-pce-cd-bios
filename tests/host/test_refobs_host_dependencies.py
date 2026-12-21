"""Host-only test for the pinned host Python dependencies (Issue #1305 / F5).

No network, no package install: it parses ``requirements-host.txt`` and asserts
the exact pins and that every requirement is hash-locked under
``--require-hashes``. A silent version bump or a dropped hash fails here.
"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ROOT / "requirements-host.txt"
AUDIT = ROOT / "docs" / "host-dependencies-audit.md"

EXPECTED_PINS = {
    "cryptography": "41.0.7",
    "cffi": "1.17.1",
    "pycparser": "2.22",
    "PyYAML": "6.0.1",
}

_SPEC = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9._-]*)\Z")
_HASH = re.compile(r"--hash=sha256:([0-9a-f]{64})\Z")


def parse_requirements(text):
    """Return ``(require_hashes, {name: (version, [hashes])})``.

    Supports the subset the file uses: comment/blank lines, the global
    ``--require-hashes`` option, and backslash-continued ``name==version``
    entries with ``--hash=sha256:...`` options.
    """
    require_hashes = False
    entries = {}
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if pending:
            line = pending + " " + line
            pending = ""
        if line.endswith("\\"):
            pending = line[:-1].strip()
            continue
        if line == "--require-hashes":
            require_hashes = True
            continue
        tokens = line.split()
        match = _SPEC.fullmatch(tokens[0])
        if match is None:
            raise AssertionError("unpinned or malformed requirement: %r" % tokens[0])
        name, version = match.groups()
        hashes = []
        for token in tokens[1:]:
            hash_match = _HASH.fullmatch(token)
            if hash_match is None:
                raise AssertionError("non-hash option on %s: %r" % (name, token))
            hashes.append(hash_match.group(1))
        if name in entries:
            raise AssertionError("duplicate requirement: %s" % name)
        entries[name] = (version, hashes)
    if pending:
        raise AssertionError("dangling line continuation")
    return require_hashes, entries


class HostDependencyPinTests(unittest.TestCase):
    def setUp(self):
        self.text = REQUIREMENTS.read_text(encoding="utf-8")
        self.require_hashes, self.entries = parse_requirements(self.text)

    def test_require_hashes_is_enabled(self):
        self.assertTrue(self.require_hashes)
        self.assertIn("--require-hashes", self.text.splitlines())

    def test_exact_pins(self):
        self.assertEqual(
            {name: version for name, (version, _) in self.entries.items()},
            EXPECTED_PINS,
        )

    def test_every_requirement_has_at_least_one_sha256_hash(self):
        for name, (_, hashes) in self.entries.items():
            with self.subTest(name=name):
                self.assertTrue(hashes)
                self.assertEqual(len(set(hashes)), len(hashes))

    def test_parser_rejects_an_unpinned_requirement(self):
        with self.assertRaises(AssertionError):
            parse_requirements("cryptography>=41\n")

    def test_parser_rejects_a_missing_hash_option(self):
        with self.assertRaises(AssertionError):
            parse_requirements("cryptography==41.0.7 --index-url https://example\n")

    def test_audit_record_covers_every_pin(self):
        self.assertTrue(AUDIT.is_file())
        audit = AUDIT.read_text(encoding="utf-8")
        self.assertIn("--require-hashes", audit)
        for name, version in EXPECTED_PINS.items():
            with self.subTest(name=name):
                self.assertIn(name, audit)
                self.assertIn(version, audit)


if __name__ == "__main__":
    unittest.main()
