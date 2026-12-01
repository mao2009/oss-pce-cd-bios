"""Issue #870 (parent #865, KIND K-4): evidence identity regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ./rom/ content is read at any point. Git
fixtures are synthetic temporary repositories outside the checkout;
forbidden-area probes use in-memory ``ChangedInputs`` paths only (no
filesystem ``rom/`` directory is created anywhere). Only the committed
production selector (tools/test_staging_select.py) is imported;
mutants are in-memory objects/dicts never written back to the repository.

Source: F-857-2 (PR #857 reviews 6094124363/6094302428, MAJOR/BLOCKER).
Root cause: ``evidence_fingerprint()`` hashed only
``origin:status:path`` -- the same HEAD / same status / same path with
different bytes reused stale results; map/API/level/env conditions sat
outside the digest; ``unknown``/``manual`` HEADs were matchable, so
refusal never triggered.

What this file pins (taxonomy docs/review-finding-taxonomy-865.md
section 2 K-4):

* (a) the digest covers content + full selection conditions + effective
  env (same path with different bytes is a different fingerprint; each
  condition dimension discriminates);
* (b) unidentifiable inputs (``unknown``/``manual`` HEAD, missing map,
  unknown toolchain, forbidden-area bytes, empty fingerprint) refuse
  reuse fail-closed -- even two identical ``unknown`` fingerprints never
  reuse;
* (c) RED proof: a reintroduced path-only mutant (``origin:status:path``
  without bytes) collides where the production digest differs, and a
  naive ``==`` comparison would reuse ``unknown`` pairs the production
  gate refuses.

Out of scope (covered elsewhere, not duplicated here): map schema /
reference integrity (test_test_staging_map.py), selector end-to-end
behaviour (test_test_staging_select.py), CLI loader wiring (#871),
forbidden-area handling (#867), identifier spellings (#872), rule
shadowing (#868), L3 completeness (#869). This file asserts on the
production fingerprint object model only.
"""
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

import sys as _sys  # noqa: E402 (reorder guard for linters)

_sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as SEL  # noqa: E402


def git(repo, *args):
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True,
                          text=True, timeout=120)
    if proc.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed: {proc.stderr[-2000:]}")
    return proc.stdout


def make_repo(*initial_files):
    repo = Path(tempfile.mkdtemp(prefix="staging-870-"))
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "user.name", "staging-870")
    for rel in initial_files:
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("initial\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "initial")
    git(repo, "tag", "vbase")
    return repo


def write_file(repo, rel, text="changed\n"):
    target = Path(repo) / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


MAP_DIR = Path(tempfile.mkdtemp(prefix="staging-870-maps-"))
MAP_COUNTER = [0]


def write_map(document):
    # Maps live outside the repo under test: a map file inside the repo
    # would itself be an untracked input and force L3 (by design).
    MAP_COUNTER[0] += 1
    path = MAP_DIR / f"impact-map-{MAP_COUNTER[0]}.json"
    path.write_text(json.dumps(document))
    return str(path)


def provisional_doc(reason="k4 fixture rule"):
    return {"format": SEL.PROVISIONAL_FORMAT,
            "rules": [{"pattern": "src/**", "level": "L1",
                       "commands": [{"make": "dev-rom"}],
                       "reason": reason, "api": ""}]}


def good_fingerprint(**overrides):
    """Hand-built identifiable fingerprint (reusable baseline)."""
    base = {"head": "a" * 40, "base": "b" * 40,
            "inputs_sha256": "c" * 64,
            "map_sha256": "d" * 64,
            "map_id": "test-staging-map-v0/v1@" + "e" * 40,
            "selector": SEL.SELECTOR_ID,
            "api": "none", "level": "L1",
            "commands_sha256": "f" * 64,
            "python": "3.12.3",
            "platform": "linux", "toolchain": "{\"cc65\": \"abc\"}",
            "mode": "debug",
            "env": {"MODE": "debug",
                    SEL.REQUIRE_CC65_ENV: "",
                    "TOOLS_DIR_sha256": "unset"}}
    base.update(overrides)
    return base


def path_only_digest(changed):
    """F-857-2 discovery-HEAD mutant: hash origin:status:path only.

    No bytes, no map, no conditions. Same path with different content
    collides here by construction -- the defect this file pins against.
    """
    entries = sorted(f"{origin}:{status}:{path}"
                     for origin, status, path in changed.all_classifiable())
    entries.extend(f"untracked:??:{path}"
                   for path in sorted(changed.untracked))
    return hashlib.sha256("\n".join(entries).encode()).hexdigest()


def assert_refuses(testcase, stored, current):
    """Fail-closed refusal holds in both directions (stored/current swap)."""
    testcase.assertFalse(SEL.evidence_reusable(stored, current))
    testcase.assertFalse(SEL.evidence_reusable(current, stored))


class K4ContentIdentityTest(unittest.TestCase):
    def test_same_path_different_bytes_is_different_digest(self):
        # K-4 (a): content is identity. Same HEAD, same staged status,
        # same path -- different bytes must differ and refuse reuse. The
        # old origin:status:path-only hash called these identical.
        repo = make_repo("f.s")
        map_path = write_map(provisional_doc())
        write_file(repo, "f.s", "version-one\n")
        git(repo, "add", "f.s")
        first = SEL.evidence_fingerprint(
            str(repo), SEL.collect_changes(str(repo), "vbase"),
            map_path=map_path, level="L1",
            commands=[{"make": "check"}])
        self.assertNotEqual(first["inputs_sha256"], "unknown")
        write_file(repo, "f.s", "version-two\n")
        git(repo, "add", "f.s")
        second = SEL.evidence_fingerprint(
            str(repo), SEL.collect_changes(str(repo), "vbase"),
            map_path=map_path, level="L1",
            commands=[{"make": "check"}])
        self.assertEqual(first["head"], second["head"])
        self.assertNotEqual(first["inputs_sha256"],
                            second["inputs_sha256"])
        assert_refuses(self, first, second)

    def test_identical_bytes_match_on_inputs(self):
        repo = make_repo("f.s")
        map_path = write_map(provisional_doc())
        write_file(repo, "f.s", "same\n")
        git(repo, "add", "f.s")
        first = SEL.evidence_fingerprint(
            str(repo), SEL.collect_changes(str(repo), "vbase"),
            map_path=map_path)
        second = SEL.evidence_fingerprint(
            str(repo), SEL.collect_changes(str(repo), "vbase"),
            map_path=map_path)
        self.assertEqual(first["inputs_sha256"], second["inputs_sha256"])
        self.assertNotEqual(first["inputs_sha256"], "unknown")


class K4ConditionCoverageTest(unittest.TestCase):
    def test_each_condition_dimension_refuses_on_change(self):
        # K-4 (a)(c): every covered dimension discriminates. Baseline is
        # an identifiable pair that reuses; mutating exactly one
        # dimension must refuse (both directions).
        stored = good_fingerprint()
        self.assertTrue(SEL.evidence_reusable(stored, good_fingerprint()))
        mutations = [
            {"head": "0" * 40}, {"base": "0" * 40},
            {"inputs_sha256": "0" * 64},
            {"map_sha256": "0" * 64},
            {"map_id": "test-staging-map-v0/v1@" + "0" * 40},
            {"selector": "other-selector"},
            {"api": "MA_MUL8U"}, {"level": "L3"},
            {"commands_sha256": "0" * 64}, {"python": "3.11.0"},
            {"platform": "other"}, {"toolchain": "{\"cc65\": \"zzz\"}"},
            {"mode": "release"},
            {"env": {"MODE": "release",
                     SEL.REQUIRE_CC65_ENV: "",
                     "TOOLS_DIR_sha256": "unset"}},
        ]
        for mutation in mutations:
            with self.subTest(mutation=sorted(mutation)):
                assert_refuses(self, stored,
                               good_fingerprint(**mutation))

    def test_real_map_content_change_refuses(self):
        # Same inputs, different map document -> different map identity
        # and refusal (field-level difference, not just the verdict).
        repo = make_repo("f.s")
        write_file(repo, "f.s", "x\n")
        git(repo, "add", "f.s")
        changed = SEL.collect_changes(str(repo), "vbase")
        first = SEL.evidence_fingerprint(
            str(repo), changed, map_path=write_map(provisional_doc("map-a")),
            level="L1", commands=[{"make": "check"}])
        second = SEL.evidence_fingerprint(
            str(repo), changed, map_path=write_map(provisional_doc("map-b")),
            level="L1", commands=[{"make": "check"}])
        self.assertNotEqual(first["map_sha256"], "unknown")
        self.assertNotEqual(first["map_sha256"], second["map_sha256"])
        assert_refuses(self, first, second)

    def test_real_mode_change_refuses(self):
        repo = make_repo("f.s")
        write_file(repo, "f.s", "x\n")
        git(repo, "add", "f.s")
        changed = SEL.collect_changes(str(repo), "vbase")
        kwargs = {"map_path": write_map(provisional_doc()),
                  "level": "L1", "commands": [{"make": "check"}]}
        first = SEL.evidence_fingerprint(str(repo), changed, **kwargs)
        second = SEL.evidence_fingerprint(str(repo), changed, mode="release",
                                          **kwargs)
        self.assertNotEqual(first["mode"], second["mode"])
        self.assertNotEqual(first["env"], second["env"])
        assert_refuses(self, first, second)


class K4UnidentifiableRefusalTest(unittest.TestCase):
    def test_unknown_and_manual_heads_refuse_even_self(self):
        # K-4 (b): unidentifiable HEADs never establish identity, so even
        # an identical pair refuses (equality of two unknowns is not
        # identity). Covers both evidence paths: the digest marker and
        # the reuse gate.
        for head in ("unknown", "manual"):
            with self.subTest(head=head):
                changed = SEL.ChangedInputs(head=head, base="vbase")
                fingerprint = SEL.evidence_fingerprint(
                    str(make_repo("a.s")), changed,
                    map_path=write_map(provisional_doc()))
                self.assertEqual(fingerprint["inputs_sha256"], "unknown")
                self.assertFalse(SEL.evidence_reusable(fingerprint,
                                                       fingerprint))
                self.assertFalse(SEL.evidence_reusable(
                    fingerprint, copy.deepcopy(fingerprint)))

    def test_unknown_head_pair_refuses_despite_equality(self):
        stored = good_fingerprint(head="unknown")
        current = good_fingerprint(head="unknown")
        self.assertEqual(stored, current)  # naive == would reuse
        assert_refuses(self, stored, current)

    def test_missing_map_refuses_even_self(self):
        repo = make_repo("f.s")
        changed = SEL.collect_changes(str(repo), "vbase")
        fingerprint = SEL.evidence_fingerprint(str(repo), changed)
        self.assertEqual(fingerprint["map_sha256"], "unknown")
        self.assertFalse(SEL.evidence_reusable(fingerprint, fingerprint))

    def test_forbidden_area_bytes_are_never_identified(self):
        # Synthetic in-memory forbidden path only: no filesystem rom/
        # directory is created and no ./rom/ content is read. The byte
        # hash stays unread ("unknown") so reuse is refused fail-closed.
        repo = make_repo("src/a.s")
        changed = SEL.ChangedInputs(head="k4", base="k4",
                                    committed=[("M", "rom/synth-870.bin")])
        fingerprint = SEL.evidence_fingerprint(
            str(repo), changed, map_path=write_map(provisional_doc()))
        self.assertEqual(fingerprint["inputs_sha256"], "unknown")
        self.assertFalse(SEL.evidence_reusable(fingerprint, fingerprint))

    def test_unknown_toolchain_and_empty_refuse(self):
        stored = good_fingerprint(toolchain="unknown")
        # Two identical unknowns are not identity.
        self.assertFalse(SEL.evidence_reusable(stored, stored))
        self.assertFalse(SEL.evidence_reusable({}, {}))


class K4StaleReuseMutantTest(unittest.TestCase):
    def test_path_only_mutant_collides_where_production_differs(self):
        # RED proof for F-857-2: the discovery-HEAD path-only digest
        # collides on same-path/different-bytes while the production
        # content digest differs and refuses reuse.
        repo = make_repo("f.s")
        map_path = write_map(provisional_doc())
        write_file(repo, "f.s", "version-one\n")
        git(repo, "add", "f.s")
        changed_one = SEL.collect_changes(str(repo), "vbase")
        first = SEL.evidence_fingerprint(
            str(repo), changed_one, map_path=map_path)
        write_file(repo, "f.s", "version-two\n")
        git(repo, "add", "f.s")
        changed_two = SEL.collect_changes(str(repo), "vbase")
        second = SEL.evidence_fingerprint(
            str(repo), changed_two, map_path=map_path)
        self.assertEqual(path_only_digest(changed_one),
                         path_only_digest(changed_two),
                         "mutant must reproduce the F-857-2 blindness")
        self.assertNotEqual(first["inputs_sha256"],
                            second["inputs_sha256"])
        assert_refuses(self, first, second)

    def test_dropped_condition_mutant_is_rejected(self):
        # Dropping any condition dimension (here: map + commands) from
        # the comparison must still refuse via the remaining production
        # gate: strip the mutant's comparison down to head+inputs only
        # and show the production pair still refuses on content.
        repo = make_repo("f.s")
        write_file(repo, "f.s", "version-one\n")
        git(repo, "add", "f.s")
        changed = SEL.collect_changes(str(repo), "vbase")
        kwargs = {"map_path": write_map(provisional_doc()),
                  "level": "L1", "commands": [{"make": "check"}]}
        first = SEL.evidence_fingerprint(str(repo), changed, **kwargs)
        write_file(repo, "f.s", "version-two\n")
        git(repo, "add", "f.s")
        changed_after = SEL.collect_changes(str(repo), "vbase")
        second = SEL.evidence_fingerprint(str(repo), changed_after,
                                          **kwargs)
        narrowed_first = {key: first[key]
                          for key in ("head", "inputs_sha256")}
        narrowed_second = {key: second[key]
                           for key in ("head", "inputs_sha256")}
        self.assertNotEqual(narrowed_first, narrowed_second)
        assert_refuses(self, first, second)


if __name__ == "__main__":
    unittest.main()
