"""Issue #1020 formal multibank migration contract guard (step 1).

Host-only, cc65-independent. Pins the formal contract record
(docs/1020-multibank-formal.md) and the experimental/normal-DEV
separation: the PoC profile stays experimental, existing API entries
keep their addresses, and no ABI/release claim is made.

A failure means the contract record drifted (a role, mapping rule,
dispatcher rule, MPR/stack/return clause, or non-goal invariant was
edited away) or the experimental profile leaked toward normal DEV.
It is NOT evidence of ABI verification, boot, or compatibility.
"""
import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DOC = ROOT / "docs" / "1020-multibank-formal.md"
MAP = ROOT / "spec" / "multibank_map.json"
BUILD_ROM = ROOT / "tools" / "build_rom.py"
DISPATCHER = ROOT / "src" / "trampoline" / "multibank_dispatcher.s"
BODY = ROOT / "src" / "bank1" / "slot_3F_bank1.s"
NORMAL_OVERRIDE = ROOT / "src" / "overrides" / "slot_3F.s"


class Test1020FormalDocExists(unittest.TestCase):
    def test_import_does_not_mutate_environ(self):
        before = dict(os.environ)
        import importlib
        import tests.host.test_1020_multibank_formal as mod  # noqa: F401
        self.assertEqual(dict(os.environ), before)

    def test_doc_exists(self):
        self.assertTrue(DOC.exists(), "docs/1020-multibank-formal.md missing")


class Test1020FormalContractClauses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DOC.read_text(encoding="utf-8")

    def test_bank_roles_defined(self):
        for phrase in ("Bank0", "common", "$E000-$FFFF", "MPR7",
                       "$C000-$DFFF", "MPR6", "bodies only"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_mapping_management_defined(self):
        for phrase in ("spec/multibank_map.json", "multibank-experimental",
                       "$E0BD", "schema_version 1"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_dispatcher_approach_defined(self):
        for phrase in ("trampoline", "MPR7", "exactly one",
                       "$20FE", "jsr"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_mpr_stack_return_contract_defined(self):
        for phrase in ("S >= $0D", "S >= $0B", "S >= $05", "MPR1", "$F8",
                       "T=0", "UNVERIFIED", "SEI", "PLP", "rts"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_non_goal_invariants_pinned(self):
        for phrase in ("256 KiB", "$E800", "ALLOW/DENY",
                       "DEV_CALLABLE 0", "VERIFIED 0/81",
                       "JSR permitted 0/81", "release_eligible",
                       "ABI `UNVERIFIED`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)


class Test1020ReturnStackContracts(unittest.TestCase):
    """R1 (PR #1042 review 6146595737): two return paths + three SP levels."""
    @classmethod
    def setUpClass(cls):
        cls.text = DOC.read_text(encoding="utf-8")

    def test_three_sp_levels_distinguished(self):
        for phrase in ("S >= $0D", "S >= $0B", "S >= $05",
                       "caller needs", "Dispatcher\n  entry needs",
                       "Body entry needs"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_two_return_paths_distinguished(self):
        for phrase in ("two distinct paths",
                       "API body -> Bank0 dispatcher return",
                       "Bank0 dispatcher -> original caller return",
                       "not a\n  bank0 address",
                       "Only the dispatcher->body",
                       "returns to the original caller bank",
                       "MPR6 from the stack before its own `rts`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.text)

    def test_no_blanket_bank0_return_claim(self):
        self.assertNotIn("return address is a logical bank0 address", self.text)

    def test_poc_scoped_not_unconditional(self):
        self.assertIn("current-PoC contract only, not unconditional", self.text)
        self.assertIn("Future APIs must re-prove", self.text)


class Test1020NoAbiPromotionClaim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = DOC.read_text(encoding="utf-8").splitlines()

    def test_verified_only_as_zero_or_unverified(self):
        for i, line in enumerate(self.lines):
            if "VERIFIED" in line:
                with self.subTest(line=i + 1):
                    self.assertTrue(
                        "0/81" in line or "UNVERIFIED" in line,
                        f"line {i + 1} claims VERIFIED outside 0/81/UNVERIFIED: {line!r}")

    def test_release_eligible_only_false(self):
        found = False
        for i, line in enumerate(self.lines):
            if "release_eligible" in line:
                found = True
                with self.subTest(line=i + 1):
                    self.assertIn("false", line)
                    self.assertNotIn("true", line.lower())
        self.assertTrue(found, "doc never pins release_eligible=false")

    def test_no_promotion_to_normal_dev(self):
        # Since #1106 the normal DEV image is itself multibank, so "normal DEV unchanged" is no longer
        # true. The invariant that remains is: this document promotes nothing further, and the
        # experimental profile stays experimental until a sub-issue proves promotion.
        text = "\n".join(self.lines)
        self.assertIn("normal DEV ROM", text)
        self.assertRegex(text, r"promoting any further slot still requires a sub-issue")
        self.assertRegex(text, r"not\*{0,2}\s+promoted to the normal DEV profile|profile` stays `multibank-experimental")
        self.assertNotRegex(text, r"normal DEV.*(?:is|becomes).*multibank-experimental")


class Test1020ExperimentalSeparation(unittest.TestCase):
    def test_map_profile_still_experimental(self):
        d = json.loads(MAP.read_text(encoding="utf-8"))
        self.assertEqual(d["profile"], "multibank-experimental")
        self.assertEqual(d["slots"]["3F"]["bank"], 1)
        self.assertEqual(d["slots"]["3F"]["entry"], "0xE0BD")

    def test_normal_dev_profile_default_untouched(self):
        src = BUILD_ROM.read_text(encoding="utf-8")
        self.assertIn("--profile", src)
        self.assertIn("default='dev'", src)
        self.assertIn("multibank-experimental", src)

    def test_normal_dev_override_still_present(self):
        # The single-bank DEV path (body linked directly) is untouched.
        self.assertTrue(NORMAL_OVERRIDE.exists())
        self.assertTrue(DISPATCHER.exists())
        self.assertTrue(BODY.exists())

    def test_poc_layout_files_intact(self):
        for p in (ROOT / "src" / "bank0.cfg",
                  ROOT / "src" / "bank1.cfg",
                  ROOT / "tools" / "build_multibank_experimental.py",
                  ROOT / "docs" / "1021-multibank-poc.md"):
            with self.subTest(path=str(p)):
                self.assertTrue(p.exists())


if __name__ == "__main__":
    unittest.main()
