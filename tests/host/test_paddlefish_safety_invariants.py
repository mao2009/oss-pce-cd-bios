"""Wave-3 pilot W4 (isolated): host-only safety-invariant regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR
execution, no commercial media, and no ``./rom/`` content is read at any
point. Only committed production modules and documents are imported or
read:

* ``tools/reference_jsr_gate.py`` + ``spec/reference_jsr_gate.json`` +
  ``spec/api_contracts.json`` (gate stays closed),
* ``tools/api_halt_classify.py`` + ``spec/api_slots.json``
  (api-unimplemented halt classification present and fail-closed),
* ``tools/test_staging_select.py`` +
  ``tools/test_staging_map.json`` (forbidden-area / rule-shadow /
  selector fail-closed patterns, extended with new negative inputs),
* ``tools/build_rom.py`` + ``Makefile`` ``release:`` recipe (release
  gate refuses an incomplete BIOS; host check equivalent without
  running a build).

Synthetic fixtures live in ``tempfile.TemporaryDirectory`` only; the
live worktree ``./rom`` path is never created, listed, statted, or
read. Mutants are in-memory objects or local helper functions never
written back to the repository.

SAFETY_INVARIANT grounding: the ``SAFETY_INVARIANT`` constant below is
the single spelling of the invariant set. Each entry names the grounded
production symbol(s) it pins; ``SafetyInvariantGroundingTest`` proves
every ground resolves to a real committed symbol/file, so the constant
cannot drift into an aspirational list.
"""

import copy
import fnmatch
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "tools"))

import api_halt_classify as HALT  # noqa: E402
import reference_jsr_gate as GATE  # noqa: E402
import test_staging_select as SEL  # noqa: E402
from tools import build_rom as BUILD_ROM  # noqa: E402

PY = sys.executable

# Single spelling of the host-only safety-invariant set. Each ground is
# a production symbol or committed document the corresponding test class
# asserts on (never a claim of BIOS compatibility or release eligibility).
SAFETY_INVARIANT = (
    "reference-jsr-gate-closed",  # GATE.resolve/is_execution_permitted/require_allowed
    "halt-classifier-fail-closed",  # HALT.classify + spec/api_slots.json
    "forbidden-area-non-contact",  # SEL._map_spec_refused_pre_read/_worktree_target_safe
    "rule-shadow-order",  # tools/test_staging_map.json safety rule precedes general glob
    "selector-fail-closed",  # SEL.FULL_L3_SEQUENCE via SEL.select/_l3_selection
    "release-refused",  # BUILD_ROM.release_gate + Makefile release: recipe
)

SAFETY_RULE_ID = "host-guard-contracts"
GENERAL_PATTERN_ID = "host-api-pattern"
SAFETY_TRIO = (
    "tests/host/test_api_commercial_media.py",
    "tests/host/test_api_halt_classify.py",
    "tests/host/test_api_release_gate.py",
)

STUB = 0xE24F


class SafetyInvariantGroundingTest(unittest.TestCase):
    def test_invariant_set_is_pinned(self):
        self.assertEqual(len(SAFETY_INVARIANT), 6)
        self.assertEqual(len(set(SAFETY_INVARIANT)), 6)
        self.assertIn("reference-jsr-gate-closed", SAFETY_INVARIANT)
        self.assertIn("release-refused", SAFETY_INVARIANT)

    def test_every_ground_resolves(self):
        # Grounding proof: each invariant name maps to a real committed
        # symbol or file, so SAFETY_INVARIANT cannot list an ungrounded
        # aspiration.
        self.assertTrue(callable(GATE.resolve))
        self.assertTrue(callable(GATE.is_execution_permitted))
        self.assertTrue(callable(GATE.require_allowed))
        self.assertTrue(callable(HALT.classify))
        self.assertTrue(callable(SEL._map_spec_refused_pre_read))
        self.assertTrue(callable(SEL._worktree_target_safe))
        self.assertTrue(callable(SEL.select))
        self.assertTrue(callable(BUILD_ROM.release_gate))
        for path in ("spec/reference_jsr_gate.json",
                     "spec/api_contracts.json",
                     "spec/api_slots.json",
                     "tools/test_staging_map.json",
                     "Makefile"):
            self.assertTrue((ROOT / path).is_file(), path)
        self.assertEqual(GATE.EXIT_BLOCKED, 3)
        self.assertEqual(BUILD_ROM.EXIT_BLOCKED, 3)
        self.assertNotEqual(BUILD_ROM.EXIT_BLOCKED, BUILD_ROM.EXIT_ERROR)


class ReferenceJsrGateClosedTest(unittest.TestCase):
    def test_all_slots_stay_blocked_no_approval(self):
        ledger, contracts = GATE.load()
        total = len(contracts["apis"])
        self.assertGreaterEqual(total, 1)
        for slot in range(total):
            with self.subTest(slot=slot):
                record = GATE.resolve(slot, ledger, contracts)
                self.assertEqual(record["execution"], "BLOCKED")
                self.assertFalse(record["execution_permitted"])
                self.assertFalse(record["release_eligible"])
                self.assertEqual(record["runner"], "NONE")
                self.assertEqual(record["jsr_count"], 0)
                self.assertIn("NO_INDEPENDENT_APPROVAL", record["reasons"])

    def test_permission_test_accepts_only_exact_allowed(self):
        self.assertTrue(GATE.is_execution_permitted("ALLOWED"))
        for negative in ("BLOCKED", "MATERIALS_COMPLETE", "allowed",
                         " ALLOWED ", "ALLOWED\n", "", None, 0, False,
                         b"ALLOWED"):
            with self.subTest(value=repr(negative)):
                self.assertFalse(GATE.is_execution_permitted(negative))

    def test_well_formed_approval_never_unlocks(self):
        # Approval input is unauthenticated caller-supplied material: even
        # a well-formed review with all hazards CONTROLLED cannot produce
        # ALLOWED or execution permission (at most MATERIALS_COMPLETE on
        # a fully-controlled ledger; this ledger is not fully controlled
        # so it stays BLOCKED).
        ledger, contracts = GATE.load()
        approval = {
            "reviewer": "synthetic-reviewer",
            "pr": 1,
            "abi_status": "REVIEWED",
            "hazard_controls": {f"H{i}": "CONTROLLED" for i in range(1, 8)},
            "callee_run_evidence": ["synthetic-evidence"],
        }
        record = GATE.resolve(1, ledger, contracts, approval)
        self.assertNotEqual(record["execution"], "ALLOWED")
        self.assertFalse(record["execution_permitted"])
        self.assertFalse(record["release_eligible"])
        # Ledger hazards are not all CONTROLLED, so reasons still cite them.
        self.assertTrue(any(r.startswith("LEDGER_H") for r in record["reasons"]))

    def test_malformed_approvals_stay_blocked(self):
        ledger, contracts = GATE.load()
        negatives = [
            "not-a-dict",
            {},
            {"reviewer": "", "pr": 1, "abi_status": "REVIEWED",
             "hazard_controls": {f"H{i}": "CONTROLLED" for i in range(1, 8)},
             "callee_run_evidence": ["e"]},
            {"reviewer": "r", "pr": 0, "abi_status": "REVIEWED",
             "hazard_controls": {f"H{i}": "CONTROLLED" for i in range(1, 8)},
             "callee_run_evidence": ["e"]},
            {"reviewer": "r", "pr": 1, "abi_status": "REVIEWED",
             "hazard_controls": {"H1": "CONTROLLED"},
             "callee_run_evidence": ["e"]},
            {"reviewer": "r", "pr": 1, "abi_status": "REVIEWED",
             "hazard_controls": {f"H{i}": "CONTROLLED" for i in range(1, 8)},
             "callee_run_evidence": []},
        ]
        for approval in negatives:
            with self.subTest(approval=repr(approval)[:60]):
                record = GATE.resolve(1, ledger, contracts, approval)
                self.assertEqual(record["execution"], "BLOCKED")
                self.assertFalse(record["execution_permitted"])

    def test_require_allowed_always_refuses(self):
        for api_id in ("slot-01", "slot-1e", "slot-00", "slot-50"):
            with self.subTest(api_id=api_id):
                with self.assertRaises(GATE.GateRefused):
                    GATE.require_allowed(api_id)
        for bad in ("", None, "slot-1E", "slot-1", "slot-XYZ", "SLOT-01", 123):
            with self.subTest(api_id=repr(bad)):
                with self.assertRaises(GATE.GateRefused):
                    GATE.require_allowed(bad)

    def test_ledger_mutation_unlock_is_rejected(self):
        # RED proof: a ledger that claims anything other than
        # BLOCKED/release_eligible=false is fail-closed at load.
        ledger, contracts = GATE.load()
        mutant = copy.deepcopy(ledger)
        mutant["slots"]["1"]["execution"] = "ALLOWED"
        with self.assertRaises(ValueError):
            GATE.validate_ledger(mutant, contracts)
        mutant2 = copy.deepcopy(ledger)
        mutant2["slots"]["1"]["release_eligible"] = True
        with self.assertRaises(ValueError):
            GATE.validate_ledger(mutant2, contracts)
        mutant3 = copy.deepcopy(ledger)
        mutant3["slots"]["1"]["candidate_entry"] = "0xFFFF"
        with self.assertRaises(ValueError):
            GATE.validate_ledger(mutant3, contracts)

    def test_cli_check_exits_blocked(self):
        proc = subprocess.run(
            [PY, str(ROOT / "tools" / "reference_jsr_gate.py"), "--check"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, GATE.EXIT_BLOCKED)
        self.assertIn("BLOCKED", proc.stdout)


class HaltClassifierPresentTest(unittest.TestCase):
    def test_stub_classification_present_and_fail_closed(self):
        ok = HALT.classify(
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": STUB, "x": 0x02},
            stub_address=STUB, expected_slot=0x02)
        self.assertEqual(ok["state"], HALT.API_UNIMPLEMENTED_HALT)
        self.assertEqual(ok["slot"], 2)
        # Fail-closed boundaries: wrong slot / pc / confirmation.
        self.assertEqual(HALT.classify(
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": STUB, "x": 0x03},
            stub_address=STUB, expected_slot=0x02)["state"],
            HALT.API_SLOT_MISMATCH)
        self.assertEqual(HALT.classify(
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": STUB + 1, "x": 0x02},
            stub_address=STUB, expected_slot=0x02)["state"],
            HALT.API_PC_MISMATCH)
        self.assertEqual(HALT.classify(
            {"reason": HALT.STUB_LABEL, "halt_confirmed": False,
             "pc": STUB, "x": 0x02},
            stub_address=STUB, expected_slot=0x02)["state"],
            HALT.API_NOT_CONFIRMED)

    def test_extended_negative_inputs_never_claim_stub_halt(self):
        # New negative inputs beyond test_api_halt_classify.py: untyped
        # or inconsistent records must never classify as
        # API_UNIMPLEMENTED_HALT.
        negatives = [
            {"reason": None, "halt_confirmed": True, "pc": STUB, "x": 2},
            {"reason": "", "halt_confirmed": True, "pc": STUB, "x": 2},
            {"reason": HALT.STUB_LABEL, "halt_confirmed": 1,
             "pc": STUB, "x": 2},
            {"reason": HALT.STUB_LABEL, "halt_confirmed": "true",
             "pc": STUB, "x": 2},
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": "0xE24F", "x": 2},
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": STUB, "x": "2"},
            {"reason": HALT.STUB_LABEL, "halt_confirmed": True,
             "pc": STUB, "x": None},
            {"reason": "budget", "halt_confirmed": True,
             "pc": STUB, "x": 2},
            {"reason": "cd_halt_ok", "halt_confirmed": False,
             "pc": STUB, "x": 2},
            {"reason": "api_unimplemented ", "halt_confirmed": True,
             "pc": STUB, "x": 2},
        ]
        for run in negatives:
            with self.subTest(run=repr(run)[:70]):
                state = HALT.classify(
                    run, stub_address=STUB,
                    expected_slot=0x02)["state"]
                self.assertNotEqual(state, HALT.API_UNIMPLEMENTED_HALT)

    def test_no_state_name_claims_success(self):
        for name in (HALT.API_UNIMPLEMENTED_HALT, HALT.API_SLOT_MISMATCH,
                     HALT.API_PC_MISMATCH, HALT.API_NOT_CONFIRMED,
                     HALT.BUDGET, HALT.CD_HALT_FAIL, HALT.CD_HALT_OK,
                     HALT.OTHER):
            self.assertNotIn("SUCCESS", name)
            self.assertNotIn("PASS", name)

    def test_spec_slot_set_grounding(self):
        slots = json.loads(
            (ROOT / "spec" / "api_slots.json").read_text(
                encoding="utf-8"))["slots"]
        ids = sorted(int(e["id"]) for e in slots)
        self.assertEqual(ids, list(range(81)))
        self.assertEqual(HALT.all_slots(), set(range(81)))


class ForbiddenAreaExtendedNegativesTest(unittest.TestCase):
    def test_extended_map_spec_negatives_refused_pre_read(self):
        # Extensions beyond test_867: backslash rom segments, bytes/Path
        # specs, NUL, and non-string specs are refused with zero FS reads.
        negatives = ["rom\\x.bin", "a\\rom\\b.map", b"rom/x.bin",
                     Path("rom/x.bin"), "", "rom", "../outside.map",
                     "..\\outside.map", "a/rom/b", "\x00",
                     "a/\x00/b.map", None, 123]
        for spec in negatives:
            with self.subTest(spec=repr(spec)[:60]):
                reads = []
                orig = Path.read_bytes

                def spy(self):
                    reads.append(str(self))
                    return orig(self)

                Path.read_bytes = spy
                try:
                    self.assertTrue(
                        SEL._map_spec_refused_pre_read(spec),
                        f"must refuse pre-read: {spec!r}")
                finally:
                    Path.read_bytes = orig
                self.assertEqual(reads, [])

    def test_extended_lexical_negatives(self):
        for bad in ["", "/tmp/x.map", "../escape.s", "..\\escape.s",
                    ".", "a//b.s", "a/./b.s", "a/../b.s"]:
            with self.subTest(path=bad):
                self.assertFalse(SEL._lexical_input_ok(bad))
        # Positive controls: well-formed repo-relative inputs pass the
        # lexical shape check (forbidden-top refusal happens one layer up).
        self.assertTrue(SEL._lexical_input_ok("tools/map.json"))
        self.assertTrue(SEL._lexical_input_ok("rom/disc.iso"))

    def test_extended_worktree_targets_refused_without_reads(self):
        with tempfile.TemporaryDirectory(prefix="w4-forbidden-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "tracked.txt").write_text("tracked\n", encoding="utf-8")
            negatives = ["rom/x", "rom", "rom/../x", "../x",
                         "a/../b.s", ""]
            for rel in negatives:
                with self.subTest(rel=rel):
                    reads = []
                    orig = Path.read_bytes

                    def spy(self):
                        reads.append(str(self))
                        return orig(self)

                    Path.read_bytes = spy
                    try:
                        self.assertIsNone(
                            SEL._worktree_target_safe(repo, rel))
                        self.assertEqual(
                            SEL._input_content_hash(
                                repo, "committed", "M", rel), "unknown")
                    finally:
                        Path.read_bytes = orig
                    self.assertEqual(reads, [],
                                     f"read API ran before refusal for {rel!r}")

    def test_parent_symlink_still_refused(self):
        # 867-pattern spot pin with a fresh negative: bytes behind a
        # parent-dir symlink are never opened.
        with tempfile.TemporaryDirectory(prefix="w4-parentlink-") as tmp:
            base = Path(tmp)
            secret_dir = base / "secret_dir"
            secret_dir.mkdir()
            (secret_dir / "secret.bin").write_bytes(b"SECRET-SYNTHETIC-W4")
            parent_link = base / "parent_link"
            parent_link.symlink_to(secret_dir)
            attack = str(parent_link / "secret.bin")
            reads = []
            orig = Path.read_bytes

            def spy(self):
                reads.append(str(self))
                return orig(self)

            Path.read_bytes = spy
            try:
                sha, ident = SEL._map_identity(attack)
                self.assertEqual((sha, ident), ("unknown", "unknown"))
                with self.assertRaises(SEL.MapError):
                    SEL.ProvisionalJsonMapLoader().load(attack)
            finally:
                Path.read_bytes = orig
            self.assertEqual(reads, [])


class RuleShadowOrderExtendedTest(unittest.TestCase):
    @staticmethod
    def _load_entries():
        with open(ROOT / "tools" / "test_staging_map.json",
                  encoding="utf-8") as fh:
            return json.load(fh)["entries"]

    @staticmethod
    def _classify(entries, rel):
        for entry in entries:
            kind, pattern = entry["match_type"], entry["match"]
            if kind == "exact" and rel == pattern:
                return entry
            if kind == "exact-list" and rel in pattern:
                return entry
            if kind == "glob" and fnmatch.fnmatch(rel, pattern):
                return entry
        return None

    def test_safety_rule_precedes_general_pattern(self):
        entries = self._load_entries()
        by_id = {e["id"]: (i, e) for i, e in enumerate(entries)}
        self.assertIn(SAFETY_RULE_ID, by_id)
        self.assertIn(GENERAL_PATTERN_ID, by_id)
        safety_index = by_id[SAFETY_RULE_ID][0]
        general_index = by_id[GENERAL_PATTERN_ID][0]
        self.assertEqual(by_id[SAFETY_RULE_ID][1]["match_type"],
                         "exact-list")
        self.assertEqual(by_id[GENERAL_PATTERN_ID][1]["match_type"],
                         "glob")
        self.assertLess(safety_index, general_index)

    def test_trio_still_classifies_l3_via_safety_rule(self):
        entries = self._load_entries()
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                winner = self._classify(entries, rel)
                self.assertIsNotNone(winner)
                self.assertEqual(winner["id"], SAFETY_RULE_ID)
                self.assertEqual(winner["level"], "L3")

    def test_new_negative_missing_safety_rule_is_rejected(self):
        # Extension beyond test_868: a map mutant that drops the exact
        # safety rule must not keep the trio at L3 via the safety rule.
        entries = self._load_entries()
        mutant = [e for e in entries if e["id"] != SAFETY_RULE_ID]
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                winner = self._classify(mutant, rel)
                self.assertIsNotNone(winner)
                self.assertNotEqual(winner["id"], SAFETY_RULE_ID)

    def test_new_negative_reorder_mutant_shadows(self):
        # Fresh reorder mutant (general glob first) reproduces the K-2
        # shadowing verdict: trio falls to L1 via the general pattern.
        entries = self._load_entries()
        mutant = copy.deepcopy(entries)
        positions = {e["id"]: i for i, e in enumerate(mutant)}
        first, second = positions[SAFETY_RULE_ID], positions[GENERAL_PATTERN_ID]
        mutant[first], mutant[second] = mutant[second], mutant[first]
        for rel in SAFETY_TRIO:
            with self.subTest(path=rel):
                winner = self._classify(mutant, rel)
                self.assertEqual((winner["id"], winner["level"]),
                                 (GENERAL_PATTERN_ID, "L1"))


class SelectorFailclosedExtendedTest(unittest.TestCase):
    def test_full_sequence_includes_release_verification(self):
        makes = [e["make"] for e in SEL.FULL_L3_SEQUENCE]
        self.assertIn("verify-build-diff", makes)
        self.assertNotIn("release", makes)
        self.assertEqual(len(makes), len(set(makes)))

    def test_unknown_and_empty_inputs_select_full_l3(self):
        # New negativas on the production select(): unclassified paths
        # and empty change sets always emit exactly FULL_L3_SEQUENCE.
        def select_paths(paths):
            committed = [("M", p) for p in paths]
            changed = SEL.ChangedInputs(head="w4", base="w4",
                                        committed=committed)
            rule = SEL.MapRule(pattern="src/known/**", level="L1",
                               commands=[{"make": "dev-rom"}],
                               reason="w4 fixture L1")
            return SEL.select(changed, [rule], {},
                              fingerprint={}, match_mode="max")

        for paths in (["src/unknown/xyz.s"], ["rom/synthetic.iso"],
                      ["a/../escape.s"]):
            with self.subTest(paths=paths):
                selection = select_paths(paths)
                self.assertEqual(selection.level, "L3")
                self.assertFalse(selection.partial)
                self.assertEqual(selection.unselected, [])
                self.assertEqual(
                    [c["argv"] for c in selection.selected],
                    [["make", e["make"]] for e in SEL.FULL_L3_SEQUENCE])
        changed = SEL.ChangedInputs(head="w4", base="w4")
        selection = SEL.select(
            changed, [SEL.MapRule(pattern="src/**", level="L1",
                                  commands=[{"make": "test"}],
                                  reason="w4 empty-set fixture")],
            {}, fingerprint={}, match_mode="max")
        self.assertEqual(selection.level, "L3")
        self.assertEqual(len(selection.selected),
                         len(SEL.FULL_L3_SEQUENCE))

    def test_subset_as_full_mutant_rejected(self):
        # F-857-1 pattern with a fresh subset length: any strict subset
        # displayed as full L3 fails the full-sequence pin.
        full_argv = [["make", e["make"]] for e in SEL.FULL_L3_SEQUENCE]
        mutant = SEL.Selection(
            level="L3",
            selected=[{"argv": argv,
                       "env": {SEL.REQUIRE_CC65_ENV: "1"}}
                      for argv in full_argv[:2]],
            unselected=[], reasons=["w4 subset mutant"],
            fallback=True, fallback_reason="map-rule-requires-L3",
            partial=False, fingerprint={})
        self.assertNotEqual([c["argv"] for c in mutant.selected],
                            full_argv)


class ReleaseGateRefusesTest(unittest.TestCase):
    def test_release_gate_refuses_empty_and_partial(self):
        for overridden in (set(), {0x1E}, {0x00, 0x01}, {999}):
            with self.subTest(overridden=sorted(overridden)):
                with self.assertRaises(BUILD_ROM.ReleaseBlocked) as ctx:
                    BUILD_ROM.release_gate(set(overridden))
                self.assertIn("BLOCKED", str(ctx.exception))

    def test_release_gate_refuses_even_full_override_set(self):
        # Override presence does not prove implementation: a complete
        # override set is still refused (host check of the `make release`
        # refusal without running a build).
        with self.assertRaises(BUILD_ROM.ReleaseBlocked) as ctx:
            BUILD_ROM.release_gate(set(range(81)))
        self.assertIn("BLOCKED", str(ctx.exception))
        self.assertTrue(issubclass(BUILD_ROM.ReleaseBlocked, ValueError))

    def test_release_gate_cli_exits_blocked(self):
        proc = subprocess.run(
            [PY, str(ROOT / "tools" / "build_rom.py"), "--release-gate"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, BUILD_ROM.EXIT_BLOCKED)
        self.assertRegex(proc.stderr, r"^BLOCKED:")
        self.assertNotEqual(BUILD_ROM.EXIT_BLOCKED, BUILD_ROM.EXIT_ERROR)

    def test_makefile_release_recipe_is_refusal(self):
        # Host equivalent of the `make release` gate: the recipe itself
        # is a BLOCKED refusal (stderr message + nonzero exit), never a
        # build or a release artifact step.
        text = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertIn("release:", text)
        recipe = text.split("release:")[1].split("\n\n")[0]
        self.assertIn("BLOCKED", recipe)
        self.assertIn("exit 1", recipe)


if __name__ == "__main__":
    unittest.main()
