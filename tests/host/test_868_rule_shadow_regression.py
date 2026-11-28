"""Issue #868 (parent #865, KIND K-2): classification rule-shadowing regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ./rom/ content is read at any point. Only the
committed canonical staging map (tools/test_staging_map.json) is read;
mutants are in-memory deep copies that are never written back to the
repository.

Source: F-856-2 (PR #856 reviews 6094124245/6094302201, MAJOR/BLOCKER).
Root cause: first-match-wins evaluation with the general
``host-api-pattern`` (L1 glob ``tests/host/test_api*.py``) listed before
the exact safety rule ``host-guard-contracts`` (L3 exact-list) silently
misclassified three guard files as L1 while CI stayed green.

What this file pins (taxonomy docs/review-finding-taxonomy-865.md §2 K-2):

* (a) exact safety rules precede general patterns (order pin, not just
  outcome pin);
* (b) winning-rule regression pins for every safety-critical path of this
  kind: test_api_commercial_media.py, test_api_halt_classify.py and
  test_api_release_gate.py classify L3 via host-guard-contracts;
* (c) RED proof: an in-memory reorder mutant (general pattern before the
  exact safety rule) misclassifies the trio as L1, and the order guard
  itself rejects the mutant;
* contractual overlap is allowed: trio paths legitimately match several
  entries (exact safety rule, general glob, default glob) and only the
  *shadowing* (wrong winner) is rejected -- the guard never rejects a
  map merely for overlapping coverage.

Out of scope (covered elsewhere, not duplicated here): map schema /
reference integrity (test_test_staging_map.py MapSchemaTest/MapRefsTest),
safety-invariant values (MapSafetyTest), selector end-to-end behaviour
(test_test_staging_select.py). This file asserts on the committed map
document only.
"""
import copy
import fnmatch
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAP_PATH = ROOT / "tools" / "test_staging_map.json"

SAFETY_RULE_ID = "host-guard-contracts"
GENERAL_PATTERN_ID = "host-api-pattern"

# Every safety-critical path of KIND K-2: guard files shadowed by the
# general test_api* glob at discovery HEAD (F-856-2).
SAFETY_TRIO = (
    "tests/host/test_api_commercial_media.py",
    "tests/host/test_api_halt_classify.py",
    "tests/host/test_api_release_gate.py",
)


def load_entries():
    with open(MAP_PATH, encoding="utf-8") as fh:
        document = json.load(fh)
    entries = document.get("entries")
    assert isinstance(entries, list) and entries, "canonical map has no entries"
    return entries


def entry_matches(entry, rel):
    kind = entry["match_type"]
    pattern = entry["match"]
    if kind == "exact":
        return rel == pattern
    if kind == "exact-list":
        return rel in pattern
    if kind == "glob":
        return fnmatch.fnmatch(rel, pattern)
    raise AssertionError(f"unknown match_type: {kind!r}")


def classify(entries, rel):
    """First-match-wins classification mirroring the canonical loader."""
    for entry in entries:
        if entry_matches(entry, rel):
            return entry
    return None


def all_matching(entries, rel):
    """Every entry covering rel (proves contractual overlap exists)."""
    return [entry for entry in entries if entry_matches(entry, rel)]


def assert_safety_precedes_general(testcase, entries):
    """K-2 criterion (a): exact safety rule precedes the general pattern.

    Raises AssertionError on any order violation so the reorder-mutant
    test below can prove this guard goes RED on shadowing maps.
    """
    by_id = {entry["id"]: (index, entry)
             for index, entry in enumerate(entries)}
    testcase.assertIn(SAFETY_RULE_ID, by_id,
                      f"safety rule {SAFETY_RULE_ID!r} missing from map")
    testcase.assertIn(GENERAL_PATTERN_ID, by_id,
                      f"general pattern {GENERAL_PATTERN_ID!r} missing from map")
    safety_index, safety = by_id[SAFETY_RULE_ID]
    general_index, general = by_id[GENERAL_PATTERN_ID]
    testcase.assertEqual(safety["match_type"], "exact-list",
                         f"{SAFETY_RULE_ID} must stay exact-list")
    testcase.assertEqual(general["match_type"], "glob",
                         f"{GENERAL_PATTERN_ID} must stay a general glob")
    testcase.assertLess(
        safety_index, general_index,
        f"shadowing: {SAFETY_RULE_ID} (index {safety_index}) must precede "
        f"{GENERAL_PATTERN_ID} (index {general_index}) under first-match-wins")


def swapped_mutant(entries, first_id, second_id):
    """In-memory reorder mutant: move second_id before first_id."""
    mutant = copy.deepcopy(entries)
    positions = {entry["id"]: index for index, entry in enumerate(mutant)}
    first, second = positions[first_id], positions[second_id]
    mutant[first], mutant[second] = mutant[second], mutant[first]
    return mutant


class K2SafetyPriorityTest(unittest.TestCase):
    def test_exact_safety_rule_precedes_general_pattern(self):
        assert_safety_precedes_general(self, load_entries())


class K2WinningRulePinTest(unittest.TestCase):
    def test_trio_classifies_l3_via_safety_rule(self):
        entries = load_entries()
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                winner = classify(entries, rel)
                self.assertIsNotNone(winner, f"safety path uncovered: {rel}")
                self.assertEqual(
                    winner["id"], SAFETY_RULE_ID,
                    f"{rel} shadowed by {winner['id']} "
                    f"(must first-match {SAFETY_RULE_ID})")
                self.assertEqual(
                    winner["level"], "L3",
                    f"{rel} must stay L3, got {winner['level']}")


class K2ReorderMutantTest(unittest.TestCase):
    def test_reversed_order_mutant_misclassifies_trio(self):
        # RED proof for F-856-2: with the general L1 pattern listed
        # before the exact safety rule (the discovery-HEAD defect), all
        # three safety paths misclassify as L1 via the pattern.
        mutant = swapped_mutant(load_entries(),
                                SAFETY_RULE_ID, GENERAL_PATTERN_ID)
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                winner = classify(mutant, rel)
                self.assertIsNotNone(winner, f"mutant left uncovered: {rel}")
                self.assertNotEqual(
                    winner["id"], SAFETY_RULE_ID,
                    f"mutant failed to shadow {rel}: safety rule still wins")
                self.assertEqual(
                    (winner["id"], winner["level"]),
                    (GENERAL_PATTERN_ID, "L1"),
                    f"mutant must reproduce the F-856-2 verdict "
                    f"(L1 via {GENERAL_PATTERN_ID}), got "
                    f"{winner['id']} at {winner['level']}")

    def test_order_guard_rejects_reversed_mutant(self):
        # K-2 criterion (c): the order guard itself goes RED on any
        # reorder that changes a safety verdict -- it must not pass
        # silently on the shadowing mutant.
        mutant = swapped_mutant(load_entries(),
                                SAFETY_RULE_ID, GENERAL_PATTERN_ID)
        with self.assertRaises(AssertionError):
            assert_safety_precedes_general(self, mutant)


class K2ContractualOverlapTest(unittest.TestCase):
    def test_overlap_is_allowed_but_never_shadows(self):
        # Contractual duplicates: each trio path is legitimately covered
        # by several entries (safety exact-list, general glob, default
        # glob). Overlap alone must never be rejected -- only a wrong
        # winner is a defect.
        entries = load_entries()
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                covering = all_matching(entries, rel)
                self.assertGreaterEqual(
                    len(covering), 2,
                    f"{rel} should keep contractual overlap "
                    f"(exact safety + general/default globs), found "
                    f"{[e['id'] for e in covering]}")
                winner = classify(entries, rel)
                self.assertEqual(winner["id"], SAFETY_RULE_ID,
                                 f"{rel} shadowed by {winner['id']}")
                self.assertEqual(winner["level"], "L3")

    def test_exact_safety_claims_are_unambiguous(self):
        # Exact-list safety claims must not contradict each other: no
        # trio path is claimed by two different exact-list entries, so a
        # future exact rule can be added without creating an ambiguous
        # double-claim (overlap with globs stays permitted).
        entries = load_entries()
        exact_lists = [entry for entry in entries
                       if entry["match_type"] == "exact-list"]
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                claimants = [entry["id"] for entry in exact_lists
                             if rel in entry["match"]]
                self.assertEqual(
                    claimants, [SAFETY_RULE_ID],
                    f"{rel} must be claimed by exactly "
                    f"{SAFETY_RULE_ID}, got {claimants}")


if __name__ == "__main__":
    unittest.main()
