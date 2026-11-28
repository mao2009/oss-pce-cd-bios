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
    return loader, rules, apis, names, slots


FULL_L3_ARGV = [["make", entry["make"]]
                for entry in SEL.FULL_L3_SEQUENCE]


def assert_full_l3(testcase, selection, reason_fragment):
    """Mandatory full-L3 semantics (never a partial set)."""
    testcase.assertEqual(selection.level, "L3")
    testcase.assertTrue(selection.fallback)
    testcase.assertIn(reason_fragment, selection.fallback_reason)
    testcase.assertFalse(selection.partial)
    testcase.assertEqual(selection.unselected, [])
    testcase.assertEqual([cmd["argv"] for cmd in selection.selected],
                         FULL_L3_ARGV)


def select_paths(rules, apis, paths, api):
    changed = SEL.ChangedInputs(
        head="k6", base="k6",
        committed=[("M", path) for path in paths])
    return SEL.select(changed, rules, apis, api=api, fingerprint={})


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
        cls.loader, cls.rules, cls.apis, cls.names, cls.slots = load_canonical()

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
        cls.loader, cls.rules, cls.apis, cls.names, cls.slots = load_canonical()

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
        cls.loader, cls.rules, cls.apis, cls.names, cls.slots = load_canonical()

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
        cls.loader, cls.rules, cls.apis, cls.names, cls.slots = load_canonical()

    def test_api_table_keeps_each_slot_own_level(self):
        for number in range(81):
            with self.subTest(slot=number):
                name = self.names[number]
                self.assertIn(name, self.apis)
                self.assertEqual(self.apis[name]["level"],
                                 self.slots[number]["level"],
                                 f"slot {number}: --api level lowered")


class K6RealSelectorTest(unittest.TestCase):
    # K-6 (b)(c) connected to the real selector (C-1): unknown/bare-hex
    # through resolve_api into SEL.select must fall back to the full
    # mandatory L3; every slot's own level must floor the real selection.
    # Synthetic ChangedInputs only; the real canonical rules/apis/loader
    # are used, no repo state, no commercial media.
    PROBE_PATH = "tests/synth/k6-floor-probe.txt"

    @classmethod
    def setUpClass(cls):
        cls.loader, cls.rules, cls.apis, cls.names, cls.slots = \
            load_canonical()
        cls.l1_slots = sorted(
            number for number in range(81)
            if cls.slots[number]["level"] == "L1")
        cls.l3_slots = sorted(
            number for number in range(81)
            if cls.slots[number]["level"] == "L3")
        cls.any_l1_path = cls.slots[cls.l1_slots[0]]["dev_source"]

    def test_unknown_and_bare_hex_select_full_l3(self):
        for spelling in ("zz-unknown-xyz", "3F", "A", "0xG1"):
            with self.subTest(spelling=spelling):
                resolved = self.loader.resolve_api(spelling)
                self.assertEqual(resolved, spelling)
                selection = select_paths(self.rules, self.apis,
                                         [self.any_l1_path], resolved)
                assert_full_l3(self, selection, "api-not-in-map")

    def test_l1_slots_select_exact_level(self):
        for number in self.l1_slots:
            with self.subTest(slot=number):
                name = self.names[number]
                path = self.slots[number]["dev_source"]
                self.assertTrue(path)
                selection = select_paths(self.rules, self.apis, [path],
                                         name)
                self.assertEqual(selection.level, "L1")
                self.assertFalse(selection.fallback)
                self.assertTrue(selection.partial)

    def test_l3_slots_enforce_floor_in_real_selection(self):
        for number in self.l3_slots:
            with self.subTest(slot=number):
                name = self.names[number]
                probe_rule = SEL.MapRule(
                    pattern=self.PROBE_PATH, level="L1",
                    commands=[{"make": "dev-rom"}],
                    reason="k6 floor probe (test-only, never committed)",
                    api=name, literal=True)
                selection = select_paths([probe_rule] + self.rules,
                                         self.apis, [self.PROBE_PATH],
                                         name)
                assert_full_l3(self, selection, "api-slot-requires-L3")

    def test_slot_floor_ignore_mutant_goes_red(self):
        # RED: lowering an L3 slot's level in the apis table (floor
        # ignored) must break the full-L3 pin for that slot.
        import copy
        for number in self.l3_slots[:5]:
            with self.subTest(slot=number):
                name = self.names[number]
                mutant_apis = copy.deepcopy(self.apis)
                mutant_apis[name]["level"] = "L1"
                probe_rule = SEL.MapRule(
                    pattern=self.PROBE_PATH, level="L1",
                    commands=[{"make": "dev-rom"}],
                    reason="k6 floor probe (test-only, never committed)",
                    api=name, literal=True)
                selection = select_paths([probe_rule] + self.rules,
                                         mutant_apis, [self.PROBE_PATH],
                                         name)
                with self.assertRaises(AssertionError):
                    assert_full_l3(self, selection, "api-slot-requires-L3")
                self.assertEqual(selection.level, "L1")

    def test_unknown_to_l1_mutant_goes_red(self):
        # RED: leaking an unknown/bare-hex spelling to an L1 slot name
        # must break the full-L3 pin (the leak selects L1).
        import copy
        leaked = [("zz-unknown-xyz", self.l1_slots[0]),
                  ("3F", self.l1_slots[1])]
        for spelling, slot in leaked:
            with self.subTest(spelling=spelling):
                aliases = dict(self.loader._api_aliases)
                aliases[spelling] = self.names[slot]
                resolved = aliases.get(spelling, spelling)
                selection = select_paths(
                    self.rules, self.apis,
                    [self.slots[slot]["dev_source"]], resolved)
                with self.assertRaises(AssertionError):
                    assert_full_l3(self, selection, "api-not-in-map")


if __name__ == "__main__":
    unittest.main()
