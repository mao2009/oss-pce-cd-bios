"""Issue #869 (parent #865, KIND K-3): selector L3 fail-closed completeness.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ./rom/ content is read at any point. Only the
committed production selector (tools/test_staging_select.py) is imported;
mutants are in-memory objects never written back to the repository.

Source: F-857-1 (PR #857 reviews 6094124363/6094302428, MAJOR/BLOCKER).
Root cause: the L3 fallback path reused the Selection shape with
``selected=<deduped subset>``, ``partial=False``, ``unselected=[]`` so a
subset success read as full-L3 success, and the fallback's own command set
was not the single mandatory full sequence (missing release-verify
semantics).

What this file pins (taxonomy docs/review-finding-taxonomy-865.md section 2 K-3):

* (a) L3 always emits the single mandatory complete sequence
  (FULL_L3_SEQUENCE, including release verification via verify-build-diff);
* (b) no subset may carry partial=False + empty unselected;
* (c) 0-command classification is L3-never-PASS (never an empty run);
* RED proof: a reintroduced subset-as-full mutant and any dropped
  mandatory command break the full-sequence pin.

Out of scope (covered elsewhere, not duplicated here): map schema /
reference integrity (test_test_staging_map.py), fingerprint identity
(#870), CLI loader wiring (#871), forbidden-area handling (#867),
identifier spellings (#872), rule shadowing (#868), selector end-to-end
behaviour (test_test_staging_select.py). This file asserts on the
production selector object model only, via synthetic ChangedInputs.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys

sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as SEL  # noqa: E402

# The single mandatory local-L3 command set. Every L3 path must emit
# exactly this argv set (partial=False, unselected=[]). verify-build-diff
# is the release-verification member: selecting a build is never reported
# as verification success, and the audit (debug/release diff + --report,
# also run inside `make check`) is the verification.
FULL_L3_ARGV = [["make", entry["make"]] for entry in SEL.FULL_L3_SEQUENCE]

EXPECTED_FULL_L3_MAKES = [
    "build",
    "test",
    "test-real-core",
    "check",
    "verify-build-diff",
    "rom-provenance",
    "dev-integration",
    "dev-release-gate-blocked",
]


def l1_rule(pattern, reason="k3 fixture L1"):
    """Synthetic L1 rule (provisional glob semantics, test-only)."""
    return SEL.MapRule(pattern=pattern, level="L1",
                       commands=[{"make": "dev-rom"}],
                       reason=reason)


def l3_rule(pattern, reason="k3 fixture L3", commands=None):
    """Synthetic L3 rule with a narrow subset (must still emit full L3)."""
    if commands is None:
        commands = [{"make": "check"}]
    return SEL.MapRule(pattern=pattern, level="L1",
                       commands=list(commands),
                       reason=reason)


def narrow_l3_rule(pattern, reason="k3 fixture narrow L3"):
    """Synthetic L3 rule: narrow subset must be discarded for full L3."""
    return SEL.MapRule(pattern=pattern, level="L3",
                       commands=[{"make": "test"}],
                       reason=reason)


def assert_full_l3(testcase, selection, reason_fragment):
    """Mandatory full-L3 semantics (never a partial set displayed as full)."""
    testcase.assertEqual(selection.level, "L3")
    testcase.assertTrue(selection.fallback)
    testcase.assertIn(reason_fragment, selection.fallback_reason)
    testcase.assertFalse(selection.partial,
                         "L3 must never be partial=True")
    testcase.assertEqual(selection.unselected, [],
                         "L3 unselected must be [] (none remainder, "
                         "never a hidden subset)")
    testcase.assertEqual([cmd["argv"] for cmd in selection.selected],
                         FULL_L3_ARGV,
                         "L3 selected must be exactly FULL_L3_SEQUENCE")
    # Every emitted command exports the cc65 fail-closed gate.
    for cmd in selection.selected:
        testcase.assertEqual(cmd.get("env", {}).get(
            SEL.REQUIRE_CC65_ENV), "1")


def select_paths(paths_with_status, rules, fingerprint=None):
    """Classify synthetic tracked paths via the real select()."""
    committed = [(status, path) for status, path in paths_with_status]
    changed = SEL.ChangedInputs(head="k3", base="k3", committed=committed)
    return SEL.select(changed, rules, {}, fingerprint=fingerprint or {},
                      match_mode="max")


class K3SingleSourceTest(unittest.TestCase):
    def test_full_sequence_is_single_mandatory_set(self):
        self.assertEqual([e["make"] for e in SEL.FULL_L3_SEQUENCE],
                         EXPECTED_FULL_L3_MAKES)

    def test_full_sequence_includes_release_verification(self):
        # Release-verify semantics: verify-build-diff (debug/release diff
        # + --report audit, also run inside `make check`) is the
        # verification member. `make release` is BLOCKED by design and is
        # never selected; selecting a build is never verification success.
        makes = [e["make"] for e in SEL.FULL_L3_SEQUENCE]
        self.assertIn("verify-build-diff", makes)
        self.assertNotIn("release", makes)

    def test_l3_helper_emits_exactly_full_sequence(self):
        selection = SEL._l3_selection(["k3 probe"], "k3-probe", {})
        assert_full_l3(self, selection, "k3-probe")


class K3UnknownPathTest(unittest.TestCase):
    def test_unknown_path_selects_full_l3(self):
        rules = [l1_rule("src/known/**")]
        selection = select_paths([("M", "src/unknown/xyz.s")], rules)
        assert_full_l3(self, selection, "unclassified-file")

    def test_empty_unselected_never_hides_unknown(self):
        rules = [l1_rule("src/known/**")]
        selection = select_paths([("M", "src/unknown/xyz.s")], rules)
        self.assertEqual(selection.unselected, [])
        self.assertEqual(len(selection.selected), len(FULL_L3_ARGV))


class K3EmptySetTest(unittest.TestCase):
    def test_empty_change_set_selects_full_l3(self):
        changed = SEL.ChangedInputs(head="k3", base="k3")
        selection = SEL.select(changed, [l1_rule("src/**")], {},
                               fingerprint={}, match_mode="max")
        assert_full_l3(self, selection, "empty-change-set")

    def test_empty_selection_never_passes_empty(self):
        # An empty selection is a 0-test run, never PASS -> full L3.
        changed = SEL.ChangedInputs(head="k3", base="k3")
        self.assertFalse(list(changed.all_classifiable()))
        self.assertFalse(changed.untracked)


class K3MixedL1L3Test(unittest.TestCase):
    def test_mixed_l1_l3_selects_full_l3(self):
        rules = [l1_rule("src/overrides/*.s"),
                 narrow_l3_rule("tools/check.py")]
        selection = select_paths([("M", "src/overrides/slot_3F.s"),
                                  ("M", "tools/check.py")], rules)
        assert_full_l3(self, selection, "map-rule-requires-L3")

    def test_l3_subset_is_discarded_not_emitted(self):
        # The matched L3 subset ([test]) is informational only and is
        # never emitted as the L3 set.
        rules = [narrow_l3_rule("tools/check.py")]
        selection = select_paths([("M", "tools/check.py")], rules)
        assert_full_l3(self, selection, "map-rule-requires-L3")
        self.assertTrue(any("l3-requires-full" in reason
                            for reason in selection.reasons))


class K3ZeroCommandTest(unittest.TestCase):
    def test_zero_command_l1_selects_full_l3(self):
        # K-3 criterion (c): 0-command classification is L3-never-PASS.
        changed = SEL.ChangedInputs(head="k3", base="k3",
                                    committed=[("M", "a.s")])
        rules = [SEL.MapRule(pattern="a.s", level="L1", commands=[],
                             reason="k3 empty fixture rule")]
        selection = SEL.select(changed, rules, {}, fingerprint={},
                               match_mode="max")
        assert_full_l3(self, selection, "empty-selection")
        self.assertTrue(any("empty-selection" in reason
                            for reason in selection.reasons))

    def test_zero_command_l3_selects_full_l3(self):
        changed = SEL.ChangedInputs(head="k3", base="k3",
                                    committed=[("M", "b.s")])
        rules = [SEL.MapRule(pattern="b.s", level="L3", commands=[],
                             reason="k3 empty L3 fixture rule")]
        selection = SEL.select(changed, rules, {}, fingerprint={},
                               match_mode="max")
        assert_full_l3(self, selection, "map-rule-requires-L3")


class K3NoSubsetAsFullTest(unittest.TestCase):
    def test_subset_with_full_display_is_rejected(self):
        # F-857-1 RED proof: the discovery-HEAD defect returned
        # selected=<deduped subset> with partial=False + unselected=[].
        # Such an object must never pass the full-sequence pin.
        subset_argv = FULL_L3_ARGV[:3]
        mutant = SEL.Selection(
            level="L3",
            selected=[{"argv": argv,
                       "env": {SEL.REQUIRE_CC65_ENV: "1"}}
                      for argv in subset_argv],
            unselected=[], reasons=["F-857-1 subset mutant"],
            fallback=True, fallback_reason="map-rule-requires-L3",
            partial=False, fingerprint={})
        with self.assertRaises(AssertionError):
            assert_full_l3(self, mutant, "map-rule-requires-L3")

    def test_dropping_any_mandatory_command_is_rejected(self):
        # Acceptance: dropping any mandatory command is rejected.
        for index in range(len(FULL_L3_ARGV)):
            with self.subTest(dropped=FULL_L3_ARGV[index]):
                mutant_argv = (FULL_L3_ARGV[:index]
                               + FULL_L3_ARGV[index + 1:])
                mutant = SEL.Selection(
                    level="L3",
                    selected=[{"argv": argv,
                               "env": {SEL.REQUIRE_CC65_ENV: "1"}}
                              for argv in mutant_argv],
                    unselected=[], reasons=["k3 drop-mutant"],
                    fallback=True,
                    fallback_reason="map-rule-requires-L3",
                    partial=False, fingerprint={})
                with self.assertRaises(AssertionError):
                    assert_full_l3(self, mutant, "map-rule-requires-L3")

    def test_partial_true_subset_is_not_full_l3(self):
        # A partial (deduped) subset is an L0-L2 shape, never L3-full:
        # it must not satisfy the full pin even though it is honest.
        partial = SEL.Selection(
            level="L1",
            selected=[{"argv": FULL_L3_ARGV[0],
                       "env": {SEL.REQUIRE_CC65_ENV: "1"}}],
            unselected=[{"argv": argv,
                         "env": {SEL.REQUIRE_CC65_ENV: "1"}}
                        for argv in FULL_L3_ARGV[1:]],
            reasons=["k3 partial fixture"], fallback=False,
            fallback_reason="none", partial=True, fingerprint={})
        with self.assertRaises(AssertionError):
            assert_full_l3(self, partial, "map-rule-requires-L3")

    def test_real_l3_never_reports_subset_as_full(self):
        # End-to-end through the real select(): every L3 verdict on
        # synthetic inputs carries the full set, never a subset.
        cases = [
            ([("M", "src/unknown/xyz.s")], [l1_rule("src/known/**")],
             "unclassified-file"),
            ([("M", "a.s")], [SEL.MapRule(
                pattern="a.s", level="L1", commands=[],
                reason="k3 empty")], "empty-selection"),
        ]
        for paths, rules, fragment in cases:
            with self.subTest(fragment=fragment):
                selection = select_paths(paths, rules)
                assert_full_l3(self, selection, fragment)
                self.assertEqual(len(selection.selected),
                                 len(FULL_L3_ARGV))


if __name__ == "__main__":
    unittest.main()
