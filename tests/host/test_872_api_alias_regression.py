"""Issue #872 (parent #865, KIND K-6): API identifier alias + slot-level regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ./rom/ content is read at any point. Only
committed artifacts are read (tools/test_staging_map.json,
spec/api_slots.json, Makefile); the production
CanonicalJsonMapLoader validates them. Alias mutants are in-memory
dict copies never written back.

Source: F-857-4 (PR #857 reviews 6094124363/6094302428, MAJOR/BLOCKER).
Root cause: CanonicalJsonMapLoader alias table admitted bare-hex
spellings colliding with decimal ("10" = decimal-10 vs hex-0x10), and
slot level was not enforced on the --api path.

What this file pins (taxonomy docs/review-finding-taxonomy-865.md §2 K-6):

* (a) exactly one spelling family per numeric domain: decimal-as-decimal
  ("63"), 0x-prefixed ("0x3F") and $-prefixed ("$3F") hex; bare hex
  ("3F") is banned as ambiguous;
* (b) collision pair: "10" resolves to decimal slot 10 only, never to
  slot 0x10 == 16; ambiguous/unknown spellings pass through unchanged
  (fail closed to L3 in select);
* (c) per-slot --api level: the apis table keeps each slot's own level
  from the canonical map (never lowered);
* RED proof: a reintroduced bare-hex/collision alias breaks the
  closed-world alias pin;
* contractual spellings (all documented forms) are never falsely rejected.

Out of scope: map schema/reference integrity
(test_test_staging_map.py), selector end-to-end (test_test_staging_select.py).
"""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAP_PATH = ROOT / "tools" / "test_staging_map.json"

import sys

sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as SEL  # noqa: E402


def load_canonical():
    loader = SEL.CanonicalJsonMapLoader()
    rules, apis = loader.load(str(MAP_PATH), str(ROOT))
    ledger = json.loads(
        (ROOT / "spec" / "api_slots.json").read_text(encoding="utf-8"))
    names = {row["id"]: row["candidate_name"] for row in ledger["slots"]}
    slots = {row["slot"]: row for row in json.loads(
        MAP_PATH.read_text(encoding="utf-8"))["api_slots"]}
    return loader, apis, names, slots


def expected_aliases(names):
    """Closed world of legitimate alias spellings AND targets (K-6 a)."""
    aliases = {}
    for number, name in names.items():
        parts = [name] + [part.strip() for part in name.split("/")]
        spellings = [str(number)]
        for prefix in ("0x", "$"):
            for fmt in ("X", "x", "02X", "02x"):
                spellings.append(f"{prefix}{number:{fmt}}")
        for alias in parts + spellings:
            if alias and alias not in aliases:
                aliases[alias] = name
    return aliases


def assert_alias_world_valid(testcase, aliases, names):
    """The alias table holds exactly the legitimate spellings (no more,
    no retargeted collision). Value-sensitive: re-pointing an existing
    key (e.g. "10" at slot 0x10) breaks the pin just like adding a
    bare-hex key does."""
    testcase.assertEqual(dict(aliases), expected_aliases(names),
                         "alias table differs from the legitimate "
                         "spelling world (bare-hex reintroduced, "
                         "collision retargeted, or contractual "
                         "spelling lost)")


class K6DecimalSpellingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader, cls.apis, cls.names, cls.slots = load_canonical()

    def test_decimal_means_decimal_for_all_slots(self):
        for number in range(81):
            with self.subTest(spelling=str(number)):
                self.assertEqual(self.loader.resolve_api(str(number)),
                                 self.names[number])

    def test_collision_pair_10_is_decimal_10_only(self):
        # F-857-4 pin: "10" is decimal 10 ($0A), never hex 0x10 (16).
        self.assertEqual(self.loader.resolve_api("10"), self.names[10])
        self.assertEqual(self.loader.resolve_api("0x10"), self.names[16])
        self.assertEqual(self.loader.resolve_api("$10"), self.names[16])
        self.assertNotEqual(self.loader.resolve_api("10"),
                            self.loader.resolve_api("0x10"))


class K6ExplicitHexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader, cls.apis, cls.names, cls.slots = load_canonical()

    def test_explicit_hex_forms_resolve(self):
        for number in range(81):
            for spelling in (f"0x{number:X}", f"0x{number:x}",
                             f"${number:X}", f"${number:x}",
                             f"0x{number:02X}", f"${number:02X}"):
                with self.subTest(spelling=spelling):
                    self.assertEqual(self.loader.resolve_api(spelling),
                                     self.names[number])


class K6BareHexBanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader, cls.apis, cls.names, cls.slots = load_canonical()

    def test_no_bare_hex_alias_in_table(self):
        assert_alias_world_valid(self, self.loader._api_aliases, self.names)

    def test_bare_hex_passes_through_unchanged(self):
        # Ambiguous spellings are unknown inputs: pass-through, so select
        # fails them closed to L3. Every bare-hex form holding A-F can
        # never be a decimal spelling.
        probed = set()
        for number in range(81):
            for fmt in ("X", "x"):
                spelling = f"{number:{fmt}}"
                if any(ch in "ABCDEFabcdef" for ch in spelling):
                    probed.add(spelling)
        self.assertTrue(probed, "no bare-hex probe spellings derived")
        for spelling in sorted(probed):
            with self.subTest(spelling=spelling):
                self.assertEqual(self.loader.resolve_api(spelling), spelling)

    def test_bare_hex_reintroduction_mutant_rejected(self):
        # RED proof: re-adding a bare-hex alias (or a "10"->0x10
        # collision) breaks the closed-world pin.
        for mutant_key, mutant_target in (("3F", self.names[0x3F]),
                                          ("10", self.names[0x10])):
            mutant = dict(self.loader._api_aliases)
            mutant[mutant_key] = mutant_target
            with self.subTest(mutant=mutant_key):
                with self.assertRaises(AssertionError):
                    assert_alias_world_valid(self, mutant, self.names)

    def test_unknown_api_passes_through(self):
        for spelling in ("not-an-api", "api999", "", "0x", "$", "0xG1"):
            with self.subTest(spelling=spelling):
                self.assertEqual(self.loader.resolve_api(spelling), spelling)


class K6SlotLevelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loader, cls.apis, cls.names, cls.slots = load_canonical()

    def test_api_table_keeps_each_slot_own_level(self):
        for number in range(81):
            with self.subTest(slot=number):
                name = self.names[number]
                self.assertIn(name, self.apis)
                self.assertEqual(self.apis[name]["level"],
                                 self.slots[number]["level"],
                                 f"slot {number}: --api level lowered")


if __name__ == "__main__":
    unittest.main()
