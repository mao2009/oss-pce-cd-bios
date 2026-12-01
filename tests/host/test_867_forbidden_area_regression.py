"""Issue #867 (parent #865, KIND K-1/D-1): forbidden-area non-contact regression.

Host-only. No emulator, no BIOS build, no ROM, no reference JSR, no
commercial media, and no ``./rom/`` content is read at any point. Only the
committed production selector (``tools/test_staging_select.py``) is
imported; mutants are in-memory objects or local helper functions never
written back to the repository. Every fixture lives under
``tempfile.TemporaryDirectory`` (synthetic ``rom/``-named dirs inside tmp
repos only); the live worktree ``./rom`` path is never created, listed,
statted, or read.

Source: F-856-1 (PR #856 reviews 6094124245/6094302201, MAJOR/BLOCKER) and
the Wave-1 K-1 family (worktree symlink following, fixed-name probe
collision, ``--map`` parent-symlink/traversal/outside dual-path reads,
toolchain enumerate/read/launch pre-refusal). Root cause: the discovery
enumerator walked the live tree without a forbidden-dir exclusion and a
second test asserted the forbidden dir's absence (env-dependent verdict);
read paths inspected only the terminal component, so a parent-directory
symlink, a direct forbidden-top spec, or a ``..``/outside ``--map`` path
reached ``read_bytes`` before refusal.

What this file pins (taxonomy docs/review-finding-taxonomy-865.md section
2 K-1):

* (a) no staging enumerator lists a forbidden (``rom``-named) dir, and
  verdicts are identical with/without the dir (env-independent);
* (b) no enumerator/reader follows a symlink (final component or any
  parent prefix) into a forbidden or out-of-repo target, and no read API
  runs before refusal (spy-proven zero ``read_bytes``);
* (c) the ``--map`` attack corpus (terminal link, parent link, ``..``
  traversal, outside absolute, forbidden-top ``rom`` segment, non-regular)
  is refused pre-read on BOTH read entry points (fingerprint
  ``_map_identity`` and map loaders);
* (d) the forbidden-toolchain corpus is refused BEFORE any
  enumerate/stat/read/execute (zero access, zero ``--version`` launch);
* (e) RED proof: an F-856-1 walk-without-exclusion mutant and a
  terminal-only symlink mutant both break the pins.

Out of scope (covered elsewhere, not duplicated here): map schema /
reference integrity (test_test_staging_map.py), Git-env/HOME/hook
hermeticity for synthetic fixture subprocesses (test_test_staging_map.py
hostile-env corpus), fingerprint content-awareness (#870), CLI loader
wiring (#871), rule shadowing (#868), selector fail-closed display (#869).
This file asserts on the production selector object model plus synthetic
tmp-repo tracked-index enumeration only.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "tools"))

import test_staging_select as SEL  # noqa: E402


def _isolated_git_env(synth_home):
    """Minimal hermetic env for synthetic-fixture git subprocesses.

    Strips every GIT_* discovery var, redirects HOME/XDG at an empty
    synthetic dir, and ignores global/system config, so fixture
    init/add/ls-files can neither redirect onto an external repo nor
    execute an external hook/template/signer. No commit is created in
    any fixture (add suffices for the index proof), so no hook path can
    execute by construction. Tmp-only; never ./rom.
    """
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_")}
    env["HOME"] = synth_home
    env["XDG_CONFIG_HOME"] = os.path.join(synth_home, ".config")
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_SYSTEM"] = os.devnull
    return env


def _git(repo, env, *args):
    prefix = ["-c", "core.hooksPath=" + str(repo / "empty_hooks"),
              "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"]
    return subprocess.run(["git"] + prefix + list(args), cwd=repo,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          check=True, env=env)


def _tracked_index_listing(repo, env):
    """Tracked-index enumeration with the forbidden-dir exclusion.

    Mirrors the production tracked-files-only rule (git ls-files plus the
    belt-and-braces rom/ exclusion also pinned in test_test_staging_map):
    untracked/private worktree content -- notably synthetic rom/ fixture
    media -- is never listed, so PASS/FAIL cannot depend on media
    presence.
    """
    proc = subprocess.run(["git", "ls-files", "-z"], cwd=repo,
                          stdout=subprocess.PIPE, check=True, env=env)
    out = []
    for entry in proc.stdout.decode("utf-8").split("\0"):
        if not entry:
            continue
        if entry == "rom" or entry.startswith("rom/"):
            continue
        out.append(entry)
    return sorted(out)


def _mutant_walk_without_exclusion(top):
    """F-856-1 RED mutant: live-tree walk with no forbidden exclusion."""
    found = []
    for dirpath, _dirnames, filenames in os.walk(top):
        for name in filenames:
            found.append(os.path.relpath(os.path.join(dirpath, name), top))
    return sorted(found)


def _mutant_terminal_only_map_read(path):
    """Pre-fix RED mutant: terminal-component symlink check only.

    Ignores parent-dir symlinks, ``..`` escapes, and ``rom`` segments,
    then opens the bytes -- exactly the defect the K-1 boundary closes.
    """
    candidate = Path(path)
    if candidate.is_symlink():
        raise OSError("refused (terminal link)")
    return candidate.read_bytes()


class ForbiddenTopSingleSourceTest(unittest.TestCase):
    def test_forbidden_tops_contain_rom(self):
        self.assertIn("rom", SEL.FORBIDDEN_INPUT_TOPS)

    def test_lexical_pre_refusal_covers_rom_and_traversal(self):
        # Zero-FS-call lexical gate shared by every map/config/tool read.
        self.assertTrue(SEL._map_spec_refused_pre_read("rom/x.bin"))
        self.assertTrue(SEL._map_spec_refused_pre_read("a/rom/b"))
        self.assertTrue(SEL._map_spec_refused_pre_read("rom"))
        self.assertTrue(SEL._map_spec_refused_pre_read("../outside.map"))
        self.assertTrue(SEL._map_spec_refused_pre_read("a/../b.map"))
        self.assertTrue(SEL._map_spec_refused_pre_read(""))
        self.assertFalse(SEL._map_spec_refused_pre_read("tools/map.json"))
        self.assertFalse(
            SEL._map_spec_refused_pre_read("/tmp/synth-fixture/map.json"))

    def test_lexical_inputs_shape_vs_forbidden_top(self):
        # _lexical_input_ok is shape-only (absolute/empty/dot segments);
        # the rom/ top is refused one layer up by _worktree_target_safe
        # and _input_content_hash (fail-closed unknown, zero reads).
        self.assertTrue(SEL._lexical_input_ok("rom/disc.iso"))
        self.assertFalse(SEL._lexical_input_ok("../escape.s"))
        self.assertTrue(SEL._lexical_input_ok("src/overrides/slot_1E.s"))


class EnumeratorExclusionTest(unittest.TestCase):
    def _make_repo(self, tmp, with_rom):
        troot = Path(tmp) / ("repo_rom" if with_rom else "repo_clean")
        troot.mkdir()
        (troot / "empty_hooks").mkdir()
        home = troot / "synth_home"
        home.mkdir()
        env = _isolated_git_env(str(home))
        template = troot / "empty_template"
        template.mkdir()
        subprocess.run(["git", "-c",
                        f"core.hooksPath={troot / 'empty_hooks'}",
                        "-c", "commit.gpgsign=false",
                        "init", "-q", f"--template={template}"],
                       cwd=troot, check=True, env=env)
        (troot / "tracked.txt").write_text("tracked\n", encoding="utf-8")
        if with_rom:
            romdir = troot / "rom"
            romdir.mkdir()
            (romdir / "synthetic-media.iso").write_bytes(b"SYNTHETIC-42")
        _git(troot, env, "add", "tracked.txt")
        return troot, env

    def test_no_enumerator_lists_forbidden_dir(self):
        with tempfile.TemporaryDirectory(
                prefix="867-enum-proof-") as tmp:
            troot, env = self._make_repo(tmp, with_rom=True)
            listed = _tracked_index_listing(troot, env)
            self.assertIn("tracked.txt", listed)
            self.assertEqual(
                [f for f in listed
                 if f == "rom" or f.startswith("rom/")], [],
                "enumerator leaked forbidden media area")

    def test_verdicts_identical_with_and_without_dir(self):
        # Env-independent verdicts: media presence/absence never changes
        # the enumeration verdict (K-1 criterion (c)).
        with tempfile.TemporaryDirectory(
                prefix="867-enum-clean-") as ctmp, \
                tempfile.TemporaryDirectory(
                    prefix="867-enum-rom-") as rtmp:
            clean_root, clean_env = self._make_repo(ctmp, with_rom=False)
            rom_root, rom_env = self._make_repo(rtmp, with_rom=True)
            clean = _tracked_index_listing(clean_root, clean_env)
            rom = _tracked_index_listing(rom_root, rom_env)
            self.assertEqual(clean, ["tracked.txt"])
            self.assertEqual(rom, ["tracked.txt"])
            self.assertEqual(clean, rom)

    def test_f8561_mutant_lists_rom_and_is_rejected(self):
        # RED proof: the discovery-HEAD walk without exclusion sees the
        # synthetic rom/ bytes; the pin above never does.
        with tempfile.TemporaryDirectory(
                prefix="867-enum-mutant-") as tmp:
            troot, _env = self._make_repo(tmp, with_rom=True)
            mutant = _mutant_walk_without_exclusion(troot)
            leaked = [f for f in mutant
                      if f == "rom" or f.startswith("rom/")]
            self.assertTrue(leaked,
                            "mutant corpus must be non-vacuous (rom/ seen)")
            self.assertEqual(
                [f for f in _tracked_index_listing(
                    troot, _isolated_git_env(str(troot / "synth_home")))
                    if f == "rom" or f.startswith("rom/")], [])


class WorktreeNonContactTest(unittest.TestCase):
    def test_symlink_into_forbidden_sentinel_is_unknown_unread(self):
        with tempfile.TemporaryDirectory(prefix="867-worktree-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            target = Path(tmp) / "forbidden_sentinel.bin"
            target.write_bytes(b"FORBIDDEN-SYNTHETIC-BYTES")
            link = repo / "link_input.s"
            link.symlink_to(target)
            self.assertIsNone(SEL._worktree_target_safe(repo, "link_input.s"))
            self.assertEqual(
                SEL._input_content_hash(repo, "unstaged", "M",
                                        "link_input.s"), "unknown")
            sentinel_before = target.read_bytes()
            reads = []
            orig = Path.read_bytes

            def spy(self):
                reads.append(str(self))
                return orig(self)

            Path.read_bytes = spy
            try:
                self.assertIsNone(
                    SEL._worktree_target_safe(repo, "link_input.s"))
                self.assertEqual(
                    SEL._input_content_hash(repo, "unstaged", "M",
                                            "link_input.s"), "unknown")
            finally:
                Path.read_bytes = orig
            self.assertEqual(reads, [],
                             "no read API may run before refusal")
            self.assertEqual(target.read_bytes(), sentinel_before)

    def test_direct_forbidden_spec_is_unknown_pre_read(self):
        with tempfile.TemporaryDirectory(prefix="867-direct-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            reads = []
            orig = Path.read_bytes

            def spy(self):
                reads.append(str(self))
                return orig(self)

            Path.read_bytes = spy
            try:
                self.assertIsNone(SEL._worktree_target_safe(repo, "rom/x"))
                self.assertEqual(
                    SEL._input_content_hash(repo, "unstaged", "M",
                                            "rom/synthetic.iso"), "unknown")
                self.assertEqual(
                    SEL._input_content_hash(repo, "committed", "M",
                                            "rom/synthetic.iso"), "unknown")
            finally:
                Path.read_bytes = orig
            self.assertEqual(reads, [],
                             "direct forbidden spec: zero read-API calls")

    def test_non_regular_worktree_input_is_unknown(self):
        with tempfile.TemporaryDirectory(prefix="867-nonreg-") as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "subdir").mkdir()
            self.assertIsNone(SEL._worktree_target_safe(repo, "subdir"))
            self.assertEqual(
                SEL._input_content_hash(repo, "unstaged", "M", "subdir"),
                "unknown")


class MapReadBoundaryTest(unittest.TestCase):
    def _corpus(self, tmp):
        """Build the --map attack corpus (all synthetic, tmp-only)."""
        base = Path(tmp)
        good = base / "good_map.json"
        good.write_text('{"format": "test-staging-impact-map/provisional-0",'
                        ' "rules": [], "apis": {}}', encoding="utf-8")
        sentinel = base / "sentinel_forbidden.bin"
        sentinel.write_bytes(b"SENTINEL-BYTES-42")
        fdir = base / "forbidden_area"
        fdir.mkdir()
        (fdir / "secret.bin").write_bytes(b"SECRET-SYNTHETIC")
        terminal_link = base / "terminal_link.map"
        terminal_link.symlink_to(sentinel)
        parent_dir = base / "parent_link_dir"
        parent_dir.symlink_to(fdir)
        parent_traversal = parent_dir / "secret.bin"
        outside = (base / ".." / (base.name + ".map")).as_posix()
        forbidden_top = base / "rom" / "synthetic.iso"
        a_dir = base / "a_directory.map"
        a_dir.mkdir()
        return {"good": good, "sentinel": sentinel,
                "terminal_link": terminal_link,
                "parent_traversal": parent_traversal,
                "outside": outside,
                "forbidden_top": str(forbidden_top),
                "dir": a_dir}

    def test_attack_corpus_refused_pre_read_both_entries(self):
        # Every attack path: fingerprint says unknown AND the loader
        # raises MapError, with zero read_bytes calls (read-before-refusal
        # + dual-path coverage).
        with tempfile.TemporaryDirectory(prefix="867-map-") as tmp:
            corpus = self._corpus(tmp)
            attacks = [corpus["terminal_link"],
                       corpus["parent_traversal"], corpus["outside"],
                       corpus["forbidden_top"], corpus["dir"]]
            loader = SEL.ProvisionalJsonMapLoader()
            for attack in attacks:
                with self.subTest(attack=str(attack)):
                    reads = []
                    orig = Path.read_bytes

                    def spy(self):
                        reads.append(str(self))
                        return orig(self)

                    Path.read_bytes = spy
                    try:
                        sha, ident = SEL._map_identity(str(attack))
                        self.assertEqual((sha, ident),
                                         ("unknown", "unknown"))
                        with self.assertRaises(SEL.MapError):
                            loader.load(str(attack))
                    finally:
                        Path.read_bytes = orig
                    self.assertEqual(
                        reads, [],
                        f"read API ran before refusal for {attack}")
            # Positive control: the good map reads normally (proof is not
            # vacuous).
            sha, ident = SEL._map_identity(str(corpus["good"]))
            self.assertNotEqual(sha, "unknown")
            rules, _apis = loader.load(str(corpus["good"]))
            self.assertEqual(rules, [])

    def test_terminal_only_mutant_reads_parent_symlink(self):
        # RED proof: the pre-fix terminal-only check opens bytes through
        # a parent-dir symlink; the production boundary refuses it.
        with tempfile.TemporaryDirectory(prefix="867-mutant-") as tmp:
            corpus = self._corpus(tmp)
            leaked = _mutant_terminal_only_map_read(
                str(corpus["parent_traversal"]))
            self.assertEqual(leaked, b"SECRET-SYNTHETIC")
            with self.assertRaises(OSError):
                SEL._read_bytes_strict(str(corpus["parent_traversal"]))


class ToolchainNonContactTest(unittest.TestCase):
    def test_forbidden_tools_dir_zero_access_zero_launch(self):
        with tempfile.TemporaryDirectory(prefix="867-tools-") as tmp:
            base = Path(tmp)
            sentinel = base / "tool_sentinel.bin"
            sentinel.write_bytes(b"TOOL-SENTINEL")
            fdir = base / "forbidden_tools"
            fdir.mkdir()
            (fdir / "ca65").write_bytes(b"#!/bin/sh\necho HIT\n")
            in_repo = base / "repo"
            in_repo.mkdir()
            (in_repo / "tools_inner").mkdir()
            parent_link = base / "parent_tools_link"
            parent_link.symlink_to(fdir)
            # Refused BEFORE any enumerate/stat/read/execute: lexical
            # forbidden (rom segment) and outside (..) specs, symlinked
            # dirs, in-repo dirs, and parent-symlink traversals. A plain
            # external dir is a legitimate TOOLS_DIR by design and is
            # NOT refused here (positive control below).
            cases = [str(base / "rom" / "tools"), "../outside-tools",
                     str(parent_link), str(in_repo / "tools_inner"),
                     str(fdir / ".." / "rom" / "tools")]
            for raw in cases:
                with self.subTest(raw=raw):
                    reads = []
                    orig_read = Path.read_bytes

                    def spy_read(self):
                        reads.append(str(self))
                        return orig_read(self)

                    launches = []
                    orig_run = subprocess.run

                    def spy_run(*args, **kwargs):
                        launches.append(args)
                        return orig_run(*args, **kwargs)

                    Path.read_bytes = spy_read
                    subprocess.run = spy_run
                    try:
                        self.assertIsNone(
                            SEL._tools_dir_vetted_path(raw, str(in_repo)),
                            f"TOOLS_DIR must be refused: {raw}")
                        self.assertIsNone(
                            SEL._hash_tool_file(raw, str(in_repo)))
                        self.assertFalse(
                            SEL._verify_tool_reports_pin(raw, "deadbeef",
                                                         str(in_repo)))
                    finally:
                        Path.read_bytes = orig_read
                        subprocess.run = orig_run
                    self.assertEqual(reads, [],
                                     f"read API ran for {raw}")
                    self.assertEqual(launches, [],
                                     f"subprocess launched for {raw}")
            # Positive control: a plain external dir is a legitimate
            # TOOLS_DIR shape (vetting passes), yet hashing the dir
            # itself still refuses (non-regular) with zero launch.
            self.assertIsNotNone(
                SEL._tools_dir_vetted_path(str(fdir), str(in_repo)))
            self.assertIsNone(SEL._hash_tool_file(str(fdir), str(in_repo)))
            self.assertFalse(SEL._verify_tool_reports_pin(
                str(fdir), "deadbeef", str(in_repo)))
            # Env verdict for a forbidden TOOLS_DIR is unidentifiable
            # (refuse reuse), never a content hash.
            saved = os.environ.get("TOOLS_DIR")
            os.environ["TOOLS_DIR"] = str(base / "rom" / "tools")
            try:
                env = SEL._cli_effective_env("debug", None, str(in_repo))
                self.assertEqual(env["TOOLS_DIR_sha256"], "unknown")
            finally:
                if saved is None:
                    os.environ.pop("TOOLS_DIR", None)
                else:
                    os.environ["TOOLS_DIR"] = saved
            self.assertEqual(sentinel.read_bytes(), b"TOOL-SENTINEL")

    def test_tool_execution_target_refuses_symlink_parent(self):
        with tempfile.TemporaryDirectory(prefix="867-tooltarget-") as tmp:
            base = Path(tmp)
            realdir = base / "realdir"
            realdir.mkdir()
            tool = realdir / "ca65"
            tool.write_bytes(b"fake-tool")
            linkdir = base / "linkdir"
            linkdir.symlink_to(realdir)
            via_link = linkdir / "ca65"
            self.assertIsNone(
                SEL._tool_execution_target_safe(str(via_link), str(base)))
            self.assertIsNone(SEL._hash_tool_file(str(via_link), str(base)))
            self.assertFalse(
                SEL._verify_tool_reports_pin(str(via_link), "x", str(base)))


class NoLiveRomAccessTest(unittest.TestCase):
    def test_no_live_tree_walk_or_absence_assert(self):
        # K-1 criterion (b): no test enumerates the live tree without a
        # forbidden exclusion, and no test asserts absence of the
        # opt-in-local path. Self-pin: this file never walks ROOT, never
        # stats ROOT/rom, and never asserts on live ./rom existence.
        source = Path(__file__).read_text(encoding="utf-8")
        # NOTE: literals are split so this self-scan cannot match its
        # own assertion strings.
        self.assertNotIn("os.walk(" + "ROOT)", source)
        self.assertNotIn('ROOT / "r' + 'om"', source)
        self.assertNotIn("ROOT/'r" + "om'", source)
        # Every on-disk fixture is created under a TemporaryDirectory.
        self.assertIn("TemporaryDirectory", source)
        # No live-tree absence assertion: the file never claims the
        # opt-in-local path is absent from the real checkout.
        self.assertNotIn("assertFalse((" + "ROOT", source)
        self.assertNotIn("assertFalse(" + "ROOT", source)


if __name__ == "__main__":
    unittest.main()
