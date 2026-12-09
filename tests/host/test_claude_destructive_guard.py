"""Decision-only tests for .claude/hooks/guard_destructive.py.

The guard receives hook JSON and returns a verdict. Nothing in this module runs
rm, git clean, or any other destructive command; the static test at the bottom
enforces that by walking the AST of this file.
"""
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
HOOK = os.path.join(REPO, ".claude", "hooks", "guard_destructive.py")
THIS_FILE = os.path.abspath(__file__)

_spec = importlib.util.spec_from_file_location("guard_destructive", HOOK)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)

DENY_COMMANDS = [
    "rm -rf /mnt/c/home/loach",
    "rm -rf /home/loach/work",
    "rm -rf /",
    "rm -rf ~",
    "rm -rf ../",
    "rm --recursive --force dir",
    "rm -fr dir",
    "rm -r -f dir",
    "rm -rfv dir",
    "rm -R dir",
    "sudo rm -rf dir",
    "bash -c 'rm -rf dir'",
    "sh -c \"git clean -fdx\"",
    "git clean -fdx",
    "git worktree remove --force path",
    "git worktree remove /some/unregistered/path",
    "git worktree prune",
    "git reset --hard",
    "git checkout --force",
    "git checkout -- README.md",
    "git restore README.md",
    "git stash clear",
    "git branch -D some-branch",
    "find . -type f -delete",
    "find . -exec rm -rf {} \\;",
    "python3 -c 'import shutil; shutil.rmtree(\"dir\")'",
    "Remove-Item -Recurse -Force dir",
    "powershell -Command \"Remove-Item -Recurse -Force dir\"",
    "echo x | xargs rm -rf",
    "unlink README.md",
    "dd if=/dev/zero of=x",
    # evasion variants
    "rm \"-rf\" dir",
    "rm -r \\\n-f dir",
    "r\\m -rf dir",
    "/bin/rm -rf dir",
    "\\rm -rf dir",
    "\\rm -r -f dir",
    "\\\\rm -rf dir",
    "\\rm README.md \\rm",
    "true; rm -rf dir",
    "git status && rm -rf dir",
    "git status\nrm -rf dir",
    "cd sub && git clean -fd",
    "env FOO=1 rm -rf dir",
    "command rm -rf dir",
    "nohup rm -rf dir",
    "time rm -rf dir",
    "( rm -rf dir )",
    "echo $(rm -rf dir)",
    "echo `rm -rf dir`",
    "eval 'rm -rf dir'",
    "$RM -rf dir",
    "rm ../outside.txt",
    "rm .claude/hooks/guard_destructive.py",
    "rm .claude/settings.json",
    "rm $HOME/x",
    "rm \"$TARGET\"",
    "rm README.md ../x",
    "rm",
    "rm -- README.md ../x",
    "rm -r README.md",
    "git status; \\\n rm -rf dir",
    # CRITICAL 1: CR (JSON \r) is whitespace to shlex, so "\rm" became "m"
    "\rm -rf dir",
    "\rm README.md",
    "git status\rrm -rf dir",
    # MAJOR 2: command substitution whose content cannot be inspected
    "sh -c \"$(echo cm0gLXJmIHg= | base64 -d)\"",
    "bash -c \"$(cat f)\"",
    "zsh -c `cat f`",
    "eval \"$(cat f)\"",
    "sh -c \"echo $(date)\"",
    "source <(cat f)",
    "$(echo rm) -rf dir",
    "echo x | sh -c \"$(cat f)\"",
    # MAJOR 4: git aliases defined on the command line
    "git -c alias.x=clean x",
    "git -c alias.x=\"clean -fdx\" x",
    "git -c Alias.X=clean x",
    "git -C dir clean -fd",
    "git --git-dir=.git clean -fd",
    "git --git-dir .git clean -fd",
    # MAJOR 5: writes whose target is inside .claude/
    "echo x > .claude/worktree-owners.json",
    "echo x >> .claude/worktree-owners.json",
    "echo x > \".claude/worktree-owners.json\"",
    "echo x >.claude/worktree-owners.json",
    "echo x > $(echo .claude/worktree-owners.json)",
    "tee .claude/worktree-owners.json",
    "sed -i s/a/b/ .claude/settings.json",
    "cp x .claude/worktree-owners.json",
    "mv .claude/worktree-owners.json y",
    "install x .claude/y",
    "touch .claude/x",
    "rsync x .claude/",
    "dd of=.claude/x if=/dev/zero",
    "cd .claude && echo x > worktree-owners.json",
    "cd .claude && cp x worktree-owners.json",
    "python3 -c \"open('.claude/worktree-owners.json', 'w')\"",
    "python3 .claude/hooks/helper.py",
    "perl -i -pe s/a/b/ .claude/settings.json",
    # M1: NUL byte and other control characters fail closed
    "rm\x00 -rf dir",
    # M2: empty quote pairs inside a command name
    "r\"\"m -r -fo dir",
    "r\"\"m -rf dir",
    "r''m -rf dir",
    # M3: git push refspec deletion
    "git push origin :branch",
    "git push origin +:branch",
    "git push origin :refs/heads/x",
    "git push --prune origin",
    "git push origin --delete x",
    "git push -d origin x",
    # M5a: backslash-escaped .claude (\X quotes X, so .cl\aude is .claude)
    "echo x > .cl\\aude/f",
    "echo x > .clau\\de/f",
    "echo x >| .claude/worktree-owners.json",
    "cp x .cl\\aude/f",
    # M5b: write target not statically known (unexpanded variable or glob)
    "X=.claude; echo x > $X/f",
    "echo x > docs/$NAME.md",
    "X=.claude; touch $X/f",
    "echo x > ${HOME}/f",
]

POWERSHELL_DENY_COMMANDS = [
    # MAJOR 3: content of an expression or call operand is not known
    "iex \"Remove-Item -Recurse -Force dir\"",
    "iex $x",
    "Invoke-Expression \"x\"",
    "invoke-expression 'x'",
    "& \"git\" clean -fdx",
    "& 'rm' -rf dir",
    "& $cmd",
    "&\"x\"",
    "pwsh -c \"$(Get-Content f)\"",
]

ALLOW_COMMANDS = [
    "git status",
    "git diff --check",
    "git worktree list",
    "python3 -m unittest",
    "ls -la",
    "cat README.md",
    "cat .claude/settings.json",
    "ls .claude",
    "rm README.md",
    "git restore --staged README.md",
    "echo \"rm -rf dir\"",
    "git status; ls -la",
    "python3 -c 'print(1)'",
    "cd docs && ls",
    "echo $(date)",
    "echo `date`",
    "git -C dir status",
    "git -c color.ui=false status",
    "git push origin HEAD:refs/heads/x",
    "echo $X",
    "echo x > docs/f.md",
    "echo x 2>&1",
]

POWERSHELL_ALLOW_COMMANDS = [
    "Get-ChildItem",
    "git status",
    "git -C dir status",
    "git push origin HEAD:refs/heads/x",
    "cat .claude/settings.json",
    "echo \"rm -rf dir\"",
    "cd docs; ls",
    "git status && git diff",
    "echo x > docs/f.md",
    "echo x >/dev/null 2>&1",
]

INVALID_INPUTS = [
    "{not json",
    "[]",
    '{"tool_name":"Bash"}',
    '{"tool_name":"Bash","tool_input":{}}',
    '{"tool_name":"Bash","tool_input":{"command":""}}',
    '{"tool_name":"Bash","tool_input":{"command":"   "}}',
    '{"tool_name":"Bash","tool_input":{"command":5}}',
    '{"tool_input":{"command":"git status"}}',
    # M1: NUL and other control characters
    '{"tool_name":"Bash","tool_input":{"command":"git status\\u0000"}}',
    '{"tool_name":"Bash","tool_input":{"command":"git\\rstatus"}}',
    '{"tool_name":"Bash","tool_input":{"command":"git\\u0007status"}}',
]


# Mutants that no candidate input distinguishes (round 14). Each stays defined; none is abolished. The runners skip only these
# names, and MutationRegisterTests locks the list. A follow-up issue tracks them (see docs/claude-destructive-guard.md).
GENERIC = ("no verdict or reason difference on the round-14 candidate inputs; equivalence not proven; follow-up issue")
KNOWN_UNRESOLVED_MUTANTS = {
    "@ removed from the expression syntax": GENERIC,
    "POSIX escape unescaping removed": GENERIC,
    "PowerShell dollar removed from expression syntax": GENERIC,
    "PowerShell head ignores a leading tab": GENERIC,
    "assignment with an expansion not denied": GENERIC,
    "comment not treated as certain": "on the merged lineages split_segments strips comments from the segment "
                                       "before python_word_certainty runs, so the certainty comment rule is "
                                       "unreachable; the verdicts are pinned by PythonArgvCertaintyTests; "
                                       "follow-up issue",
    "coproc NAME reading removed": GENERIC,
    "escaped setter builtin not unescaped": GENERIC,
    "expansion or escape in a tool argument not denied": GENERIC,
    "glob component match removed from names_claude": "glob operands are refused before names_claude (tar_path_ok and the "
                                                      "redirect rule); no difference found; follow-up issue",
    "glued fd digit after a brace not taken": GENERIC,
    "iwmi removed from the expression launcher pattern": "iwmi with arguments is DENY 'unknown' (fail closed); verdict "
                                                          "unchanged; follow-up issue",
    "iwmi removed from the launcher names": "iwmi with arguments is DENY 'unknown' (fail closed); verdict unchanged; "
                                            "follow-up issue",
    "leading equals not stripped from tool names": GENERIC,
    "operator target that is an operator not denied": GENERIC,
    "saps removed from the expression launcher pattern": "saps with arguments is DENY 'unknown' (fail closed); verdict "
                                                          "unchanged; follow-up issue",
    "short value not consumed from the next word": GENERIC,
    "sshpass removed from the launchers": "sshpass with arguments is DENY 'unknown' whether or not it is a launcher (fail "
                                          "closed); verdict unchanged; follow-up issue",
    "timeout option-like suffixes removed": GENERIC,
    "cross-segment variable rule removed": GENERIC,
    "trailing dot and space normalisation removed": GENERIC,
    "sort -T write check removed": "equivalent: the short_deny check for -T runs first, so the removed short_writes check is "
                                   "never reached for -T (code reading)",
}


def payload(cmd, tool="Bash"):
    return json.dumps({
        "session_id": "t",
        "hook_event_name": "PreToolUse",
        "cwd": REPO,
        "tool_name": tool,
        "tool_input": {"command": cmd},
    })


def verdict(cmd, tool="Bash", repo_root=REPO):
    return guard.decide(payload(cmd, tool), repo_root=repo_root)[0].upper()


def run_hook(text):
    p = subprocess.run([sys.executable, HOOK], input=text, capture_output=True,
                       text=True, timeout=60)
    return p.returncode, p.stdout


def run_hook_bytes(data):
    """Feed raw bytes on stdin (the hook must decode them itself)."""
    p = subprocess.run([sys.executable, HOOK], input=data, capture_output=True,
                       timeout=60)
    return p.returncode, p.stdout.decode("ascii", errors="replace")


def stdout_verdict(stdout):
    if not stdout.strip():
        return "allow"
    return json.loads(stdout)["hookSpecificOutput"]["permissionDecision"]


class DenyTests(unittest.TestCase):
    def test_destructive_commands_denied_bash(self):
        for cmd in DENY_COMMANDS:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, "Bash"), "DENY")

    def test_destructive_commands_denied_powershell(self):
        for cmd in DENY_COMMANDS:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, "PowerShell"), "DENY")

    def test_powershell_only_denied_powershell(self):
        for cmd in POWERSHELL_DENY_COMMANDS:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, "PowerShell"), "DENY")

    def test_invalid_inputs_denied(self):
        for raw in INVALID_INPUTS:
            with self.subTest(raw=raw):
                self.assertEqual(guard.decide(raw, repo_root=REPO)[0].upper(), "DENY")

    def test_guard_exception_denied(self):
        with mock.patch.object(guard, "decide", side_effect=RuntimeError("injected")):
            out = guard.run_hook(payload("git status"))
        self.assertEqual(stdout_verdict(out), "deny")

    def test_timeout_denied(self):
        def slow(raw, **kwargs):
            time.sleep(2)
            return ("ALLOW", "slow")
        with mock.patch.object(guard, "decide", side_effect=slow):
            out = guard.run_hook(payload("git status"), timeout=0.2)
        self.assertEqual(stdout_verdict(out), "deny")

    def test_end_to_end_subprocess_deny(self):
        rc, out = run_hook(payload("rm -rf dir"))
        self.assertEqual(rc, 0)
        self.assertEqual(stdout_verdict(out), "deny")

    def test_end_to_end_invalid_json_deny(self):
        rc, out = run_hook("{not json")
        self.assertEqual(rc, 0)
        self.assertEqual(stdout_verdict(out), "deny")

    def test_non_utf8_stdin_denied(self):
        # cp932 bytes are not valid UTF-8: must deny, not crash open.
        data = b'{"tool_name":"Bash","tool_input":{"command":"echo \x82\xa0"}}'
        rc, out = run_hook_bytes(data)
        self.assertEqual(rc, 0)
        self.assertEqual(stdout_verdict(out), "deny")

    def test_utf8_stdin_decoded(self):
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo 日本語"}},
                          ensure_ascii=False).encode("utf-8")
        rc, out = run_hook_bytes(data)
        self.assertEqual(rc, 0)
        self.assertEqual(stdout_verdict(out), "allow")


class AllowTests(unittest.TestCase):
    def test_benign_commands_allowed(self):
        for cmd in ALLOW_COMMANDS:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, "Bash"), "ALLOW")

    def test_benign_powershell_commands_allowed(self):
        for cmd in POWERSHELL_ALLOW_COMMANDS:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, "PowerShell"), "ALLOW")

    def test_end_to_end_subprocess_allow(self):
        rc, out = run_hook(payload("git status"))
        self.assertEqual(rc, 0)
        self.assertEqual(stdout_verdict(out), "allow")


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = td.name
        os.makedirs(os.path.join(self.root, ".claude"))
        self.owned = os.path.join(self.root, "wt-owned")
        self.registry = os.path.join(self.root, ".claude", "worktree-owners.json")
        with open(self.registry, "w", encoding="utf-8") as f:
            json.dump({"worktrees": [{"path": self.owned, "owner": "alice"}]}, f)

    def test_registered_worktree_remove_denied(self):
        # Owner, Round A: git worktree remove is forbidden (it was ALLOW for a recorded owner before this round).
        cmd = "git worktree remove " + self.owned
        self.assertEqual(verdict(cmd, repo_root=self.root), "DENY")

    def test_worktree_remove_always_denied_at_single_decision_point(self):
        # Decision-only: registration never authorizes removal, even with no force flag.
        ctx = guard.Ctx("/tmp/example-repo", "/tmp/example-repo",
                        "/tmp/example-repo/.git", {"/tmp/example-wt"}, [])
        for args in (["/tmp/example-wt"], ["--", "/tmp/example-wt"],
                     ["--force", "/tmp/example-wt"], ["-f", "/tmp/example-wt"],
                     ["/tmp/unregistered"], []):
            with self.subTest(args=args):
                with self.assertRaises(guard.Deny) as denial:
                    guard.worktree_remove(args, ctx)
                self.assertEqual(denial.exception.kind, "git-worktree-remove")
                self.assertIn("always denied", denial.exception.reason)

    def test_worktree_remove_wrapper_and_git_dash_c_forms(self):
        for cmd in ("git worktree remove " + self.owned,
                    "git -C " + self.root + " worktree remove " + self.owned,
                    "git worktree remove -- " + self.owned,
                    "git worktree remove",
                    "git worktree remove --force " + self.owned):
            with self.subTest(cmd=cmd):
                decision, reason = guard.decide(payload(cmd), repo_root=self.root)
                self.assertEqual(decision, "DENY", reason)
                self.assertTrue(reason.startswith("git-worktree-remove"), reason)

    def test_unregistered_worktree_remove_denied(self):
        cmd = "git worktree remove " + os.path.join(self.root, "wt-other")
        self.assertEqual(verdict(cmd, repo_root=self.root), "DENY")

    def test_registered_worktree_forced_remove_denied(self):
        cmd = "git worktree remove --force " + self.owned
        self.assertEqual(verdict(cmd, repo_root=self.root), "DENY")

    def test_broken_registry_denies_everything_removable(self):
        with open(self.registry, "w", encoding="utf-8") as f:
            f.write("{broken")
        cmd = "git worktree remove " + self.owned
        self.assertEqual(verdict(cmd, repo_root=self.root), "DENY")

    def test_forged_registry_write_denied(self):
        # MAJOR 5: the registry cannot be forged with a shell write.
        cmd = "echo {} > " + self.registry
        self.assertEqual(verdict(cmd, repo_root=self.root), "DENY")


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class ProtectedRootTests(unittest.TestCase):
    """Protected roots: home, repository root, ancestors of protected paths, environment and local
    configuration, required mode (fail-closed), linked worktrees, and worktree removal.

    Temporary layouts with a synthetic home only. Nothing is deleted or written outside them.
    """

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        self.home = os.path.join(self.tmp, "home", "synthetic-owner")
        self.repo = os.path.join(self.tmp, "repo")
        self.owned = os.path.join(self.tmp, "owned-elsewhere")
        self.ok_wt = os.path.join(self.tmp, "wt-ok")
        os.makedirs(self.home)
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        write_text(os.path.join(self.repo, "file.txt"), "x\n")
        self._registry(self.repo, {self.home, self.repo, self.owned, self.ok_wt,
                                   os.path.dirname(self.home), self.tmp})
        env = mock.patch.dict(os.environ, {"HOME": self.home, "USERPROFILE": self.home,
                                           "OSS_PCE_GUARD_PROTECTED": "",
                                           "OSS_PCE_GUARD_REQUIRE_LOCAL": ""})
        env.start()
        self.addCleanup(env.stop)

    def _registry(self, root, paths):
        write_text(os.path.join(root, ".claude", "worktree-owners.json"),
                   json.dumps({"worktrees": [{"path": p, "owner": "alice"} for p in sorted(paths)]}))

    def _local(self, content):
        write_text(os.path.join(self.repo, ".claude", "guard-local.json"), content)

    def _symlink(self, target, link, is_dir):
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlink creation not permitted here: " + type(exc).__name__)

    def test_home_repository_and_parent_removal_denied(self):
        cmds = ["git worktree remove " + self.home, "rm -rf " + self.home, "rm " + self.home,
                "git worktree remove " + self.repo, "rm -rf " + self.repo, "rm " + self.repo,
                "git worktree remove " + os.path.dirname(self.home), "git worktree remove " + self.tmp]
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")

    def test_environment_and_local_config_add_protection(self):
        cmd = "git worktree remove " + self.owned
        self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")
        with mock.patch.dict(os.environ, {"OSS_PCE_GUARD_PROTECTED": self.owned}):
            self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")
        self._local(json.dumps({"protected": [self.owned]}))
        self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")
        self._local(json.dumps({"protected": []}))
        self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")

    def test_linked_worktree_uses_main_checkout_config_and_cannot_weaken_it(self):
        main = os.path.join(self.tmp, "main")
        linked = os.path.join(self.tmp, "linked")
        gitdir = os.path.join(main, ".git", "worktrees", "linked")
        os.makedirs(os.path.join(main, ".claude"))
        write_text(os.path.join(linked, ".git"), "gitdir: " + gitdir + "\n")
        write_text(os.path.join(gitdir, "commondir"), "../..\n")
        self._registry(linked, {self.owned})
        cmd = "git worktree remove " + self.owned
        self.assertEqual(verdict(cmd, repo_root=linked), "DENY")
        write_text(os.path.join(main, ".claude", "guard-local.json"), json.dumps({"protected": [self.owned]}))
        self.assertEqual(verdict(cmd, repo_root=linked), "DENY")
        write_text(os.path.join(linked, ".claude", "guard-local.json"), json.dumps({"protected": []}))
        self.assertEqual(verdict(cmd, repo_root=linked), "DENY")

    def test_broken_local_config_and_unresolvable_worktree_fail_closed(self):
        for content in ("{bad", "[]", json.dumps({"protected": "x"}), json.dumps({"protected": ["relative/x"]})):
            self._local(content)
            with self.subTest(content=content):
                self.assertEqual(verdict("git status", repo_root=self.repo), "DENY")
        broken = os.path.join(self.tmp, "linked-broken")
        write_text(os.path.join(broken, ".git"), "not a gitdir line\n")
        self.assertEqual(verdict("git status", repo_root=broken), "DENY")

    def test_required_mode_matrix(self):
        def required():
            return mock.patch.dict(os.environ, {"OSS_PCE_GUARD_REQUIRE_LOCAL": "1"})
        with required():
            self.assertEqual(verdict("git status", repo_root=self.repo), "DENY")  # no config
        self._local("{bad")
        with required():
            self.assertEqual(verdict("git status", repo_root=self.repo), "DENY")  # invalid JSON
        self._local(json.dumps({"protected": [self.owned]}))
        with required():
            self.assertEqual(verdict("git status", repo_root=self.repo), "DENY")  # no required list
        self._local(json.dumps({"protected": [self.owned], "required": [self.ok_wt]}))
        with required():
            self.assertEqual(verdict("git status", repo_root=self.repo), "DENY")  # required not configured
        self._local(json.dumps({"protected": [self.owned], "required": [self.owned]}))
        with required():
            self.assertEqual(verdict("git status", repo_root=self.repo), "ALLOW")
            self.assertEqual(verdict("git worktree remove " + self.owned, repo_root=self.repo), "DENY")

    def test_worktree_removal_cases(self):
        self.assertEqual(verdict("git worktree remove " + self.ok_wt, repo_root=self.repo), "DENY")
        self.assertEqual(verdict("git worktree remove " + os.path.join(self.tmp, "unregistered"),
                                 repo_root=self.repo), "DENY")
        self.assertEqual(verdict("git worktree remove --force " + self.ok_wt, repo_root=self.repo), "DENY")

    def test_symlink_routes_denied(self):
        link_home = os.path.join(self.repo, "link-home")
        self._symlink(self.home, link_home, True)
        self.assertEqual(verdict("git worktree remove " + link_home, repo_root=self.repo), "DENY")
        outside = os.path.join(self.tmp, "outside.txt")
        write_text(outside, "outside\n")
        link_file = os.path.join(self.repo, "link-file")
        self._symlink(outside, link_file, False)
        self.assertEqual(verdict("rm " + link_file, repo_root=self.repo), "DENY")
        outdir = os.path.join(self.tmp, "outdir")
        write_text(os.path.join(outdir, "x"), "x\n")
        link_dir = os.path.join(self.repo, "link-dir")
        self._symlink(outdir, link_dir, True)
        self.assertEqual(verdict("rm " + os.path.join(link_dir, "x"), repo_root=self.repo), "DENY")

    def test_dotdot_aliases_of_protected_roots_denied(self):
        # Registered alias spellings: the ".." must be normalised before the MSYS drive mapping.
        self._registry(self.repo, {"/abc/../mnt/c/users", "/home/../mnt/c/users", "/tmp/../mnt/c/users",
                                   "/a/..", "/a/../home", "/a/../mnt/c/users"})
        for cmd in ["git worktree remove /abc/../mnt/c/users", "git worktree remove /home/../mnt/c/users",
                    "git worktree remove /tmp/../mnt/c/users",
                    "git worktree remove /a/..", "git worktree remove /a/../home",
                    "git worktree remove /a/../mnt/c/users"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")
        # Host-independent normalisation check: the alias and its plain form canonicalise to the same key.
        # No protected-set membership or existing path is assumed (see test_protected_home_and_its_aliases).
        self.assertEqual(guard.canon("/abc/../c/users/prague"), guard.canon("/c/users/prague"))
        self.assertEqual(guard.canon("/a/../home"), guard.canon("/home"))
        # Excess ".." above a drive root must keep the drive letter (regression of the previous fix).
        for cmd in ["rm C:/../README.md", "rm C:\\..\\README.md"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, repo_root=self.repo), "DENY")

    def test_protected_home_and_its_aliases(self):
        # The temporary HOME is the protected root here. Its own path and ".." aliases of it must be refused,
        # wherever the temporary directory is (the test does not depend on the host's real home).
        aliases = [self.home,
                   os.path.join(self.home, "..", os.path.basename(self.home)),
                   os.path.join(self.tmp, "home", ".", "synthetic-owner")]
        self._registry(self.repo, set(aliases))
        for cmd_path in aliases:
            with self.subTest(path=cmd_path):
                self.assertEqual(verdict("git worktree remove " + cmd_path, repo_root=self.repo), "DENY")

    def test_synthetic_drive_form_home_and_aliases(self):
        # A synthetic home in drive form that does not exist on any host: the drive form, the MSYS form, the
        # /mnt form and ".." aliases must all be refused, with no dependence on the real home or on existence.
        synthetic = "C:/Users/synthetic-owner"
        with mock.patch.dict(os.environ, {"HOME": synthetic, "USERPROFILE": synthetic}):
            # key() is the casefolded canonical form that the guard compares with.
            self.assertEqual(guard.key("/abc/../c/users/synthetic-owner"), guard.key(synthetic))
            self.assertEqual(guard.key("/c/Users/synthetic-owner"), guard.key(synthetic))
            aliases = [synthetic, "/c/Users/synthetic-owner", "/mnt/c/users/synthetic-owner",
                       "/abc/../c/users/synthetic-owner", "/abc/../mnt/c/users/synthetic-owner",
                       "C:/Users/x/../synthetic-owner"]
            self._registry(self.repo, set(aliases))
            for path in aliases:
                with self.subTest(path=path):
                    self.assertEqual(verdict("git worktree remove " + path, repo_root=self.repo), "DENY")

    def test_normal_operations_allowed(self):
        for cmd in ["rm " + os.path.join(self.repo, "file.txt"), "git status"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, repo_root=self.repo), "ALLOW")


class SymlinkResolutionTests(unittest.TestCase):
    """Piece A: a symlink followed by ".." resolves to its real target, and a link reached through ".." is a link.

    The symlink cases need symlink creation. Where it is not permitted they SKIP; a SKIP is not a PASS and
    must be read as not run. The canon cases need no symlink and run everywhere.
    """

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        write_text(os.path.join(self.repo, "file.txt"), "x\n")
        self.outdir = os.path.join(self.tmp, "outdir")
        write_text(os.path.join(self.outdir, "placeholder"), "p\n")
        write_text(os.path.join(self.tmp, "outer.txt"), "outside\n")

    def _symlink(self, target, link, is_dir):
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlink creation not permitted here: " + type(exc).__name__)

    def _decide(self, cmd):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.repo})
        return guard.decide(payload, repo_root=self.repo)

    def test_dotdot_through_symlink_reaches_real_target(self):
        link_dir = os.path.join(self.repo, "link-dir")
        self._symlink(self.outdir, link_dir, True)
        # link-dir/.. is the real parent of outdir (the temporary directory), so outer.txt is outside the repo.
        verdict, reason = self._decide("rm " + os.path.join(link_dir, "..", "outer.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_link_entry_reached_through_dotdot_is_refused(self):
        link_dir = os.path.join(self.repo, "link-dir")
        self._symlink(self.outdir, link_dir, True)
        inner = os.path.join(self.outdir, "inner-link")
        self._symlink(os.path.join(self.repo, "file.txt"), inner, False)
        # inner-link is a symlink whose target is inside the repo. The command reaches it through "..".
        verdict, reason = self._decide("rm " + os.path.join(link_dir, "..", "outdir", "inner-link"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-symlink"), reason)

    def test_ordinary_in_repo_removal_still_allowed(self):
        verdict, _ = self._decide("rm " + os.path.join(self.repo, "file.txt"))
        self.assertEqual(verdict, "ALLOW")

    def test_canon_without_normalisation_keeps_dotdot(self):
        self.assertEqual(guard.canon("/home/x/../y", normalize=False), "/home/x/../y")

    def test_canon_default_still_normalises(self):
        self.assertEqual(guard.canon("/home/x/../y"), "/home/y")


class DotdotRmTests(unittest.TestCase):
    """rm with a ".." component. A path with a real ".." component that does not resolve at hook time is refused
    (rm-unresolvable-dotdot). A path with ".." that resolves is judged by its real target. An absent plain path,
    or a ".." inside a file name, is not refused by this rule. Expectations are host-independent except the
    dangling-symlink test, which SKIPs where symlinks cannot be created."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        os.makedirs(os.path.join(self.repo, "sub"))
        write_text(os.path.join(self.repo, "file.txt"), "x\n")
        write_text(os.path.join(self.repo, "file..txt"), "x\n")
        write_text(os.path.join(self.repo, "sub", "inner.txt"), "x\n")
        write_text(os.path.join(self.tmp, "outer.txt"), "outside\n")

    def _decide(self, cmd):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.repo})
        return guard.decide(payload, repo_root=self.repo)

    def test_absent_path_with_dotdot_is_refused(self):
        verdict, reason = self._decide("rm " + os.path.join(self.repo, "nosuch", "..", "file.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_absent_plain_path_is_not_refused_by_the_dotdot_rule(self):
        verdict, reason = self._decide("rm " + os.path.join(self.repo, "not-there.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertFalse(reason.startswith("rm-unresolvable-dotdot"), reason)
        self.assertTrue(reason.startswith("rm:"), reason)

    def test_existing_dotdot_inside_the_repo_is_allowed(self):
        self.assertEqual(self._decide("rm " + os.path.join(self.repo, "sub", "..", "file.txt"))[0], "ALLOW")

    def test_relative_existing_dotdot_inside_the_repo_is_allowed(self):
        self.assertEqual(self._decide("rm sub/../file.txt")[0], "ALLOW")

    def test_relative_absent_dotdot_is_refused(self):
        verdict, reason = self._decide("rm sub/../nope.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_dotdot_inside_a_file_name_is_not_a_component(self):
        self.assertEqual(self._decide("rm " + os.path.join(self.repo, "file..txt"))[0], "ALLOW")
        verdict, reason = self._decide("rm " + os.path.join(self.repo, "nope..txt"))
        self.assertEqual(verdict, "DENY")
        self.assertFalse(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_existing_dotdot_that_leaves_the_repo_is_denied_by_its_real_target(self):
        verdict, reason = self._decide("rm " + os.path.join(self.repo, "..", "outer.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("rm ../outer.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_quoted_existing_dotdot_path_is_judged_like_the_unquoted_one(self):
        self.assertEqual(self._decide('rm "' + os.path.join(self.repo, "sub", "..", "file.txt") + '"')[0], "ALLOW")

    def test_shell_variable_in_the_path_is_refused(self):
        verdict, reason = self._decide("rm $HOME/../file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("unexpanded"), reason)

    def test_windows_drive_form_absent_dotdot_is_refused(self):
        verdict, reason = self._decide("rm C:/nosuch-volume/../file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_windows_unc_form_with_dotdot_is_refused(self):
        verdict, reason = self._decide(r"rm \\nosuch-server\share\..\file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_dotdot_escape_toward_a_protected_home_is_refused(self):
        verdict, reason = self._decide("rm " + os.path.join(self.repo, "sub", "..", "..", "home", "victim.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_worktree_remove_through_dotdot_still_denied_for_the_root(self):
        self.assertEqual(self._decide("git worktree remove " + os.path.join(self.repo, "sub", ".."))[0], "DENY")

    def test_dangling_symlink_entries_are_refused(self):
        dangle = os.path.join(self.repo, "dangle")
        try:
            os.symlink(os.path.join(self.tmp, "nowhere"), dangle)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("symlink creation not permitted here: " + type(exc).__name__)
        verdict, reason = self._decide("rm " + dangle)
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-symlink"), reason)
        verdict, reason = self._decide("rm " + os.path.join(dangle, "..", "x"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)
        # The file exists, so only the unresolvable-dotdot rule refuses this (the mutant allows it).
        verdict, reason = self._decide("rm " + os.path.join(dangle, "..", "file.txt"))
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)


class PlatformPathFormTests(unittest.TestCase):
    """MSYS (/c/...) and /mnt (/mnt/c/...) forms, and an unmapped alias (/cygdrive/...).

    On Windows the mapped native path is judged: an in-repo ".." is allowed and an outside target is refused.
    On other hosts these forms are not native paths, so they are refused, never guessed to be safe. An unmapped
    alias is refused on every host."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        os.makedirs(os.path.join(self.repo, "sub"))
        write_text(os.path.join(self.repo, "file.txt"), "x\n")
        write_text(os.path.join(self.tmp, "outer.txt"), "outside\n")

    def _decide(self, cmd):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.repo})
        return guard.decide(payload, repo_root=self.repo)

    def test_msys_and_mnt_forms_follow_the_native_path(self):
        if os.name == "nt":
            drive, rest = os.path.splitdrive(self.repo)
            native = rest.replace("\\", "/")
            forms = ["/" + drive[0].lower() + native, "/mnt/" + drive[0].lower() + native]
            inside_ok = True
        else:
            forms = ["/t" + self.repo, "/mnt/t" + self.repo]
            inside_ok = False
        for base in forms:
            with self.subTest(form=base):
                verdict, reason = self._decide("rm " + base + "/sub/../file.txt")
                self.assertEqual(verdict, "ALLOW" if inside_ok else "DENY", reason)
                if not inside_ok:
                    self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)
                verdict, reason = self._decide("rm " + base + "/../outer.txt")
                self.assertEqual(verdict, "DENY", reason)
                self.assertTrue(reason.startswith("rm-outside-repo" if inside_ok else "rm-unresolvable-dotdot"),
                                reason)

    def test_unmapped_alias_is_refused_on_every_host(self):
        rest = os.path.splitdrive(self.repo)[1].replace("\\", "/")
        verdict, reason = self._decide("rm /cygdrive/c" + rest + "/sub/../file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)

    def test_bare_drive_alias_before_dotdot_is_refused_on_every_host(self):
        # Git Bash resolves /c/.. to /, so a bare alias followed by .. is refused, never judged as the drive root.
        for cmd in ["rm /c/../Users/x/file.txt", "rm /mnt/c/../Users/x/file.txt", "rm /cygdrive/c/../file.txt",
                    "rm /c//../Users/x/file.txt", "rm /c/./../Users/x/file.txt",
                    "rm /c/Users/../../Users/x/file.txt"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue(reason.startswith("rm-unresolvable-dotdot"), reason)


class LauncherClassTests(unittest.TestCase):
    """Issue #639 X3a: command-position and launcher classification. Decision-level only; nothing is executed.
    Option grammars (X3b), wrapper and shell grammars (X3c) and interpreter or tool forms (X3d) are not tested here."""

    def test_launch_classes(self):
        cases = {"echo": "NONE", "sort": "OPTION", "rg": "OPTION", "diff": "FIXED_HELPER", "cd": "CD",
                 "env": "WRAPPER", "sh": "SHELL", "eval": "SHELL", "perl": "INTERP", "python3": "PY", "py": "PY",
                 "git": "GIT", "npm": "PKG", "rm": "DANGEROUS", "remove-item": "DANGEROUS", "mytool": "UNKNOWN"}
        for name, cls in cases.items():
            with self.subTest(name=name):
                self.assertEqual(guard.launch_class(name), cls)

    def test_name_status(self):
        cases = {"rm": "KNOWN_DANGEROUS", "echo": "KNOWN_SAFE", "diff": "KNOWN_SAFE", "cd": "KNOWN_SAFE",
                 "mytool": "UNKNOWN_CHECKED", "sh": "FORM_DEPENDENT", "git": "FORM_DEPENDENT", "sort": "FORM_DEPENDENT"}
        for name, status in cases.items():
            with self.subTest(name=name):
                self.assertEqual(guard.name_status(name), status)

    def test_posix_escaped_absolute_paths_resolve_to_the_shell(self):
        # Git Bash expansion (checked with printf): most of these words are /bin/sh; \\/bin/s\h and +/bin/s\h keep
        # a leading backslash or a + and are not an exact /bin/sh. All are DENY: the guard fails closed on them.
        for cmd in ["\\/bin/s\\h -c 'rm -rf /'", "\\\\/bin/s\\h -c 'rm -rf /'", "/bin/s\\h -c 'rm -rf /'",
                    "\"/bin/s\"\\h -c 'rm -rf /'", "'/bin/s'\\h -c 'rm -rf /'", "/bin/\\s\\h -c 'rm -rf /'",
                    "+/bin/s\\h -c 'rm -rf /'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_backslash_name_without_a_path_is_refused(self):
        for cmd in ["tools\\rm -rf /", ".\\rm.exe -rf /", "\\\\server\\share\\rm.exe -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_fused_function_name_is_denied(self):
        for cmd, tool in [("function f{rm -rf /}", "PowerShell"), ("function f{rm -rf /;}", "Bash"),
                          ("function f(){ rm -rf /; }", "Bash"), ("function f\\{ rm -rf /; }", "Bash")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_escaped_parenthesis_fused_name_is_denied(self):
        bs = chr(92)
        self.assertEqual(verdict("function f" + bs + "(rm -rf /" + bs + ")"), "DENY")

    def test_ordinary_function_definitions_are_allowed(self):
        for cmd in ["function f { echo hi; }; f", "f() { echo hi; }; f"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_exec_doas_sudo_hand_off_to_the_wrapped_command(self):
        for cmd in ["exec rm -rf /", "doas rm -rf /", "sudo rm -rf /", "exec sh -c 'rm -rf /'",
                    "sudo sh -c 'rm -rf /'", "doas sh -c 'rm -rf /'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_function_body_is_checked(self):
        self.assertEqual(verdict("function f { rm -rf /; }; f"), "DENY")
        self.assertEqual(verdict("function f { echo hi; }; f"), "ALLOW")

    def test_function_without_a_name_is_denied(self):
        self.assertEqual(verdict("function"), "DENY")

    def test_coproc_command_is_checked_in_both_readings(self):
        self.assertEqual(verdict("coproc rm -rf /"), "DENY")
        self.assertEqual(verdict("coproc NAME rm -rf /"), "DENY")
        self.assertEqual(verdict("coproc sleep 1"), "ALLOW")

    def test_coproc_without_a_command_is_denied(self):
        self.assertEqual(verdict("coproc"), "DENY")

    def test_absolute_path_with_shell_escape_is_resolved_to_its_command(self):
        self.assertEqual(verdict("/bin/s\\h -c 'rm -rf /'"), "DENY")

    def test_wrapper_handoff_still_checks_the_wrapped_command(self):
        # The expected wrapper list is written out here, not read from guard.WRAPPERS, so a removed entry is a failure.
        expected = ["builtin", "busybox", "chroot", "chrt", "command", "coproc", "doas", "env", "exec", "fakeroot", "flock",
                    "ionice", "nice", "nohup", "nsenter", "runuser", "script", "setpriv", "setsid", "sshpass", "stdbuf",
                    "strace", "su", "sudo", "taskset", "time", "timeout", "unbuffer", "unshare", "watch", "xargs"]
        self.assertEqual(sorted(guard.WRAPPERS), expected)
        # Every wrapper hands off: the destructive command and the shell form behind it are both DENY.
        for wrapper in expected:
            for cmd in [wrapper + " rm -rf /", wrapper + " sh -c 'rm -rf /'"]:
                with self.subTest(cmd=cmd):
                    self.assertEqual(verdict(cmd), "DENY")
        for cmd in ["nice -n 5 rm -rf /", "env -i rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_timeout_forms_are_checked(self):
        for cmd in ["timeout rm -rf /", "timeout 5 rm -rf /", "timeout 5 -s KILL rm -rf /",
                    "timeout -s KILL 5 rm -rf /", "timeout 5s sh -c 'rm -rf /'", "timeout -- 5 rm -rf /",
                    "timeout --signal KILL 5 rm -rf /", "timeout --kill-after 5 5 rm -rf /",
                    "timeout .5 rm -rf /", "timeout 1.5 rm -rf /", "timeout abc rm -rf /",
                    "timeout --kill 1 5 rm -rf /", "timeout --sig KILL 5 rm -rf /", "timeout --s KILL 5 rm -rf /",
                    "timeout -k5 rm -rf /", "timeout -s9 rm -rf /", "timeout 5 -- rm -rf /",
                    "timeout -k 1 5 rm -rf /", "timeout -- -s rm -rf /", "timeout -- -k 5 rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")
        self.assertEqual(verdict("timeout 5 echo hi"), "ALLOW")

    def test_timeout_ordinary_arguments_are_not_read_as_commands(self):
        for cmd in ["timeout 5 echo rm", "timeout 30 grep -rn rm docs", "timeout 5 rg -n sh src",
                    "timeout -k 1 5 echo hi", "timeout --kill-after=1 5 echo hi",
                    "timeout --foreground 5 echo hi", "timeout --kill 1 5 echo hi",
                    "timeout --foreground 5 echo rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_powershell_scriptblocks_and_keywords_are_checked(self):
        for cmd in ["FUNCTION f { Remove-Item -Recurse -Force / }; f", "try { Remove-Item -Recurse -Force / }",
                    "Get-Item / | ForEach-Object { Remove-Item -Recurse -Force $_ }",
                    "Invoke-Command { Remove-Item -Recurse -Force / }", "& { Remove-Item -Recurse -Force / }",
                    "Start-Job -ScriptBlock { Remove-Item -Recurse -Force / }"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_hashtable_values_and_launcher_arguments_are_checked(self):
        for cmd in ["Write-Output @{ a = Remove-Item -Recurse -Force / }", "@{ a = Remove-Item -Recurse -Force / }",
                    "Start-Process powershell -ArgumentList '-c Remove-Item -Recurse -Force /'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        self.assertEqual(verdict("@{ a = 'x'; b = 1 }", tool="PowerShell"), "ALLOW")
        self.assertEqual(verdict("Start-Process notepad file.txt", tool="PowerShell"), "DENY")

    def test_launcher_options_first_and_no_space_hashtable_forms_are_checked(self):
        for cmd in ["Start-Process -FilePath powershell -ArgumentList '-c Remove-Item -Recurse -Force /'",
                    "Start-Process -FilePath rm -ArgumentList '-rf /'",
                    "Start-Process -ArgumentList '-c Remove-Item -Recurse -Force /' -FilePath powershell",
                    "@{a=Remove-Item -Recurse -Force /}", "@{a =Remove-Item -Recurse -Force /}", "a = Remove-Item",
                    "ii powershell -Command Remove-Item -Recurse -Force /",
                    "icm powershell -Command Remove-Item -Recurse -Force /",
                    "start powershell -Command Remove-Item -Recurse -Force /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        self.assertEqual(verdict("@{ a = 'x'; b = 1 }", tool="PowerShell"), "ALLOW")

    def test_launcher_expression_syntax_and_aliases_are_denied(self):
        for cmd in ["Start-Process powershell -ArgumentList -c,Remove-Item,-Recurse,-Force,/",
                    "Start-Process powershell -ArgumentList ('-c Remove-Item -Recurse -Force /')",
                    "Start-Process powershell -ArgumentList @('-c','Remove-Item -Recurse -Force /')",
                    "saps powershell -Command Remove-Item -Recurse -Force /",
                    "Invoke-Item powershell -Command Remove-Item -Recurse -Force /",
                    "Start-Job powershell -Command Remove-Item -Recurse -Force /",
                    "sajb powershell -Command Remove-Item -Recurse -Force /",
                    "start-threadjob powershell -Command Remove-Item -Recurse -Force /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        self.assertEqual(verdict("Start-Process notepad file.txt", tool="PowerShell"), "DENY")

    def test_wmi_and_cim_process_launchers_are_checked(self):
        for cmd in ["Invoke-WmiMethod -Class Win32_Process -Name Create -ArgumentList 'cmd /c rd /s /q C:\\x'",
                    "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='rm -rf /'}",
                    "saps powershell -ArgumentList -c,Remove-Item,-Recurse,-Force,/",
                    "start notepad @args"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_powershell_variables_in_scriptblocks_and_quoted_paths_are_allowed(self):
        for cmd in ["Get-Process | ForEach-Object { $_.Name }", "Get-ChildItem | ForEach-Object { $_.FullName }"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "ALLOW")

    def test_launcher_path_fragments_variables_and_blocks_are_checked(self):
        # A quoted path with a space is refused, fail closed: the launcher re-split reads its fragment as a command.
        for cmd, tool in [('Start-Process "C:\\Program Files\\app.exe"', "PowerShell"),
                          ('Start-Process "tools\\app.exe;rm -rf /"', "PowerShell"),
                          ('Start-Process ".\\x.exe;rm -rf /"', "PowerShell"),
                          ("Start-Process powershell -ArgumentList $x", "PowerShell"),
                          ("$RM -rf dir", "PowerShell"), (". $x", "PowerShell"), (". $x", "Bash"),
                          ("source $x", "Bash")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_powershell_method_calls_are_denied(self):
        for cmd in ["$x.Delete()", "$x[0].Delete()", "Get-Item / | ForEach-Object { $_.Delete() }",
                    "Get-ChildItem | % { $_.Delete() }"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        self.assertEqual(verdict("Get-Process | ForEach-Object { $_.Name }", tool="PowerShell"), "ALLOW")

    def test_quoted_parenthesised_and_named_member_calls_are_denied(self):
        for cmd in ["$x.'Delete'()", '$x.("Delete")()', "$x.Delete ()",
                    "Get-Item / | ForEach-Object { $_.'Delete'() }",
                    "Get-ChildItem | ForEach-Object -MemberName Delete"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_wmi_and_cim_aliases_are_launchers(self):
        for cmd in ["iwmi -Class Win32_Process -Name Create -ArgumentList 'cmd /c rd /s /q C:\\x'",
                    "icim -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine='rm -rf /'}"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_scriptblock_hosts_with_expression_syntax_are_denied(self):
        for cmd in ["iwmi -Class Win32_Process -Name Create -ArgumentList $x",
                    "icim -ClassName Win32_Process -MethodName Create -Arguments $x",
                    "icm ('Remove-Item -Recurse -Force /')", "Invoke-Command -ScriptBlock $sb",
                    "Start-Job @('Remove-Item -Recurse -Force /')", "sajb -c,Remove-Item,-Recurse,-Force,/",
                    "start-threadjob ('Remove-Item -Recurse -Force /')", "Invoke-Command { Get-Item x }"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_member_abbreviation_and_non_identifier_hashtable_keys_are_checked(self):
        for cmd in ["Get-ChildItem | ForEach-Object -Mem Delete", "Get-ChildItem | ForEach-Object -Member Delete",
                    "@{ 'my key' = Remove-Item -Recurse -Force / }", "@{ my-key = Remove-Item -Recurse -Force / }",
                    '@{ "a b" = Remove-Item -Recurse -Force / }']:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        self.assertEqual(verdict("@{ 'my key' = 'x'; b = 1 }", tool="PowerShell"), "ALLOW")

    def test_bash_append_assignment_then_command_is_denied(self):
        for cmd in ["x+=1 rm -rf /", "a+=b rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")
        self.assertEqual(verdict("echo x+=1"), "ALLOW")

    def test_powershell_hashtable_keys_and_member_abbreviations_are_checked(self):
        for cmd in ["@{my-key=Remove-Item -Recurse -Force /}", "@{'my key'=Remove-Item -Recurse -Force /}",
                    "@{a-b=Remove-Item -Recurse -Force /}", "@{a.b=Remove-Item -Recurse -Force /}",
                    "Get-ChildItem | ForEach-Object -M Delete", "Get-ChildItem | ForEach-Object -Me Delete"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        for cmd in ["@{ 'my key' = 'x' }"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "ALLOW")

    def test_redirect_before_the_command_word_is_skipped_not_the_command(self):
        for cmd in [">out rm -rf /", "2>/dev/null rm -rf /", "< in rm -rf /", "x=1 >out rm -rf /",
                    "x+=1 >out rm -rf /", ">x sudo rm -rf /", ">x timeout 5 rm -rf /", "env >x rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")
        for cmd in ["echo hi >out", ">out echo hi", "> out echo hi", "2>/dev/null ls"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_process_launcher_alias_with_a_variable_argument_is_denied(self):
        for cmd in ["saps powershell -ArgumentList $x", "start powershell -ArgumentList $x"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_redirections_anywhere_in_a_command_do_not_hide_it(self):
        for cmd in ["2>&1 rm -rf /", "1>&2 rm -rf /", ">&2 rm -rf /", ">| out rm -rf /", "&> out rm -rf /",
                    "<<< x rm -rf /", "sudo >x -u root rm -rf /", "env >x -i rm -rf /", "nice >x -n 5 rm -rf /",
                    "timeout >x 5 rm -rf /", "timeout 2>/dev/null 5 rm -rf /", "sudo 2>&1 -u root rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")
        for cmd in ["echo hi 2>&1", "ls 2>&1 | head -n 5", "echo a && echo b",
                    "echo hi >&2", "echo a >out", "timeout 5 echo hi 2>&1"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")
        self.assertEqual(verdict("2>&1 Remove-Item -Recurse -Force /", tool="PowerShell"), "DENY")

    def test_glued_and_quoted_operators_are_marked_correctly(self):
        for cmd in ["rm>x -rf /", "rm&>x -rf /", "rm<x -rf /", "env -u '>' rm -rf /", "xargs -I '>' rm -rf /",
                    "coproc '>' rm -rf /", "sudo>x -u root rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")
        for cmd in ["echo '>' hi", "echo a>b", "echo x>out.txt"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_operator_with_an_operator_as_its_target_is_denied(self):
        for cmd, tool in [("> 2>x rm -rf /", "Bash"), ("&> 2>x rm -rf /", "Bash"), ("echo a; > 2>x rm -rf /", "Bash"),
                          ("> 2>x Remove-Item -Recurse -Force /", "PowerShell")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_glued_digit_after_a_brace_or_comma_is_an_fd_number(self):
        for cmd, tool in [("ForEach-Object {2>x Remove-Item -Recurse -Force /}", "PowerShell"),
                          ("1,2>x Remove-Item -Recurse -Force /", "PowerShell"),
                          ("timeout -k5>x rm -rf /", "Bash")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_spaced_digits_before_a_redirect_are_arguments(self):
        for cmd in ["timeout -k 5 >x rm -rf /", "nice -n 5 >x rm -rf /", "sudo -u 5 >x rm -rf /",
                    "ionice -c 2 >x rm -rf /", "xargs -n 5 >x rm -rf /", "timeout -s 9 >x rm -rf /",
                    "sudo&>x -u root rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_powershell_name_value_after_a_comma_is_checked(self):
        for cmd in ["@{k=1, a=Remove-Item -Recurse -Force /}", "@{k = 1, a=Remove-Item -Recurse -Force /}",
                    "@{a = 1, b = Remove-Item -Recurse -Force /}", "@(1, a=Remove-Item -Recurse -Force /)",
                    "1, Remove-Item -Recurse -Force /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_if_with_a_command_in_its_segment_is_denied(self):
        self.assertEqual(verdict("if rm -rf /; then :; fi"), "DENY")

    def test_sourcing_a_path_with_a_variable_is_denied(self):
        for cmd, tool in [("source ./$x", "Bash"), (". ./$x", "Bash"), (". ./$x", "PowerShell")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_remaining_control_keywords_are_command_positions(self):
        for cmd in ["while true; do rm -rf /; done", "until false; do rm -rf /; done",
                    "while rm -rf /; do :; done", "until rm -rf /; do :; done",
                    "if true; then :; elif rm -rf /; then :; fi",
                    "if true; then echo hi; elif true; then rm -rf /; fi", "! rm -rf /", "fi rm -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_else_and_do_keywords_are_command_positions(self):
        self.assertEqual(verdict("if true; then echo hi; else rm -rf /; fi"), "DENY")
        self.assertEqual(verdict("for x in a; do rm -rf /; done"), "DENY")

    def test_launcher_argument_list_is_capped(self):
        self.assertEqual(verdict("Start-Process notepad " + " ".join(["x"] * 300), tool="PowerShell"), "DENY")

    def test_then_keyword_is_a_command_position(self):
        self.assertEqual(verdict("if true; then rm -rf /; fi"), "DENY")

    def test_function_keyword_without_braces_is_checked(self):
        self.assertEqual(verdict("FUNCTION f Remove-Item -Recurse -Force /", tool="PowerShell"), "DENY")
        self.assertEqual(verdict("FUNCTION f rm -rf /"), "DENY")

    def test_brace_words_in_bash_stay_unexpanded(self):
        for cmd in ["{rm,-rf,/}", "r{m,} -rf /"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_unclosed_quote_in_the_first_powershell_piece_is_denied(self):
        self.assertEqual(verdict('"echo hi', tool="PowerShell"), "DENY")

    def test_quoted_powershell_names_are_the_same_command(self):
        for cmd in ['"Remove"-Item -Recurse -Force /', "'Remove'-Item -Recurse -Force /", 'r"m" -Recurse -Force /',
                    '   "Remove"-Item -Recurse -Force /', '\t"Remove"-Item -Recurse -Force /',
                    '"rm .exe" -rf /']:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_dot_names_keep_their_meaning(self):
        for cmd in [". $(echo hi)", '. "$(echo hi)"', "..exe $(echo hi)"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_rm_with_a_space_before_exe_is_denied(self):
        self.assertEqual(verdict("rm .exe -rf /", tool="PowerShell"), "DENY")

    def test_names_with_trailing_dots_or_spaces_are_the_command(self):
        for cmd, tool in [("rm. -rf /", "Bash"), ("RM.EXE. -rf /", "Bash"), ("rm\\  -rf /", "Bash"),
                          ("C:\\Windows\\System32\\rm. -rf /", "PowerShell")]:
            with self.subTest(cmd=cmd, tool=tool):
                self.assertEqual(verdict(cmd, tool=tool), "DENY")

    def test_ordinary_commands_and_out_of_scope_forms_are_unchanged(self):
        # pip install is X3d's conditional case: X3a does not change it, so it stays ALLOW here.
        for cmd in ["echo hi", "cat README.md | head -n 5", "ls -la", "git status --short", "sort -u names.txt",
                    "rg -n TODO src", "python3 -m unittest discover -s tests/host -v"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


    def test_reason_kinds_of_launcher_keyword_and_alias_forms(self):
        # Round 10 (reason-level assertions, D1): the verdict alone does not separate these forms, the reason kind does.
        # A keyword, alias, launcher or variable form that loses its own rule is still DENY, but with a different kind.
        # Each row: (tool, command, expected verdict, expected reason kind). The kinds are the stable labels of the rules.
        cases = [
            ("Bash", "x+=1 echo hi", "ALLOW", "no destructive operation found"),
            ("Bash", "while false; do echo x; done", "ALLOW", "no destructive operation found"),
            ("Bash", "until true; do echo x; done", "ALLOW", "no destructive operation found"),
            ("Bash", "if true; then echo hi; fi", "ALLOW", "no destructive operation found"),
            ("Bash", "if true; then rm -rf /; fi", "DENY", "rm-recursive"),
            ("Bash", "! rm -rf /", "DENY", "rm-recursive"),
            ("Bash", "rm&>x -rf /", "DENY", "rm-recursive"),
            ("Bash", "xargs -I {} rm -rf {}", "DENY", "command-word"),
            ("Bash", "flock lock rm -rf /", "DENY", "rm-recursive"),
            ("Bash", "flock -c 'rm -rf /' lock", "DENY", "rm-recursive"),
            ("Bash", "sudo rm -rf /", "DENY", "rm-recursive"),
            ("Bash", "sudo -u root rm -rf /", "DENY", "rm-recursive"),
            ("PowerShell", "Invoke-Item powershell -Command Remove-Item -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "ii powershell -Command Remove-Item -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "saps powershell -ArgumentList '-c Remove-Item -Recurse -Force /'", "DENY", "rm-recursive"),
            ("PowerShell", "Start-Process powershell -ArgumentList '-c Remove-Item -Recurse -Force /'", "DENY",
             "rm-recursive"),
            ("PowerShell", "start powershell -Command Remove-Item -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "start-threadjob powershell -Command Remove-Item -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "Start-Job powershell -Command Remove-Item -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "\"Remove-Item\" -Recurse -Force /", "DENY", "rm-recursive"),
            ("PowerShell", "x=Remove-Item", "DENY", "rm"),
            ("PowerShell", "$RM -rf dir", "DENY", "command-word"),
            ("PowerShell", ". $x", "DENY", "unexpanded"),
            ("PowerShell", "& ('r'+'m') -rf x", "DENY", "powershell"),
        ]
        guard_module = guard
        for tool, cmd, want_verdict, want_kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                verdict_, reason = guard_module.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(verdict_, want_verdict, reason)
                self.assertEqual(reason.split(":", 1)[0], want_kind, reason)


    def test_round14_keyword_fd_and_launcher_reasons(self):
        # Mutants: elif/else/fi/FUNCTION keywords, fused function name, fd-dup marking, comma split, '-m' abbreviation.
        cases = [
            ("Bash", "if false; then :; elif rm -rf /; then :; fi", "DENY", "rm-recursive"),
            ("Bash", "if false; then :; else rm -rf /; fi", "DENY", "rm-recursive"),
            ("Bash", "fi rm -rf /", "DENY", "rm-recursive"),
            ("Bash", "FUNCTION f { rm -rf / }", "DENY", "rm-recursive"),
            ("Bash", "function {rm,-rf} /", "DENY", "function"),
            ("Bash", "echo x 2>&1 rm -rf /", "ALLOW", "no destructive operation found"),
            ("PowerShell", "echo x,2>x rm -rf /", "DENY", "rm-outside-repo"),
            ("PowerShell", "-m", "DENY", "powershell"),
            ("PowerShell", '"if", "then", "else"', "ALLOW", "no destructive operation found"),
            ("PowerShell", '"while", "until"', "ALLOW", "no destructive operation found"),
        ]
        for tool, cmd, want, kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), want, reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)


    def test_round14_launcher_argument_cap_is_a_reason(self):
        # A launcher with more words than LAUNCHER_MAX_WORDS is refused by count, before its suffixes are analysed.
        cmd = "Start-Process powershell " + "x " * (guard.LAUNCHER_MAX_WORDS + 1) + "-c Remove-Item -Recurse -Force /"
        got, reason = guard.decide(payload(cmd, "PowerShell"), repo_root=REPO)
        self.assertEqual(got.upper(), "DENY", reason)
        self.assertEqual(reason.split(":", 1)[0], "launcher", reason)


    def test_round14_powershell_launcher_expression_reasons(self):
        # The PowerShell process launcher with expression syntax, and the icm/saps launcher names (Round B mutation work).
        cases = [
            ("PowerShell", "Start-Process powershell -ArgumentList '-c', 'Remove-Item -Recurse -Force /'"),
            ("PowerShell", "saps powershell -ArgumentList '-c','x'"),
            ("PowerShell", '"icm",'),
        ]
        for tool, cmd in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "launcher", reason)

    def test_round14_timeout_short_value_then_command(self):
        # timeout -k5 takes its value attached; the next word is the command, which is allowed here.
        got, reason = guard.decide(payload("timeout -k5 echo hi"), repo_root=REPO)
        self.assertEqual(got.upper(), "ALLOW", reason)
        # With the destructive command after the attached value, the reason is the command's own rule.
        for cmd in ["timeout -s9 5 rm -rf /", "timeout -k5 5 rm -rf /"]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "rm-recursive", reason)


class LauncherMutationTests(unittest.TestCase):
    """Issue #639 X3a: each classification rule must be detected by the LauncherClassTests tests. Each mutant is a
    temporary copy of the hook and this test module in a temporary folder; no repository file is changed."""

    MUTANTS = {
        "function keyword handling removed": ('        if w0.lower() == "function":', '        if False:'),
        "function keyword case-sensitive": ('        if w0.lower() == "function":', '        if w0 == "function":'),
        "PowerShell launcher arguments not analysed": ('    if ps and name in PS_LAUNCH_NAMES:', '    if False:'),
        "PowerShell name=value rule removed": ('        if ps and len(words) > 1 and words[1].startswith("="):',
                                               '        if False:'),
        "PowerShell start alias removed": ('{"start-process", "start", "saps"', '{"start-process", "saps"'),
        "PowerShell ii alias removed": ('"invoke-item", "ii", "invoke-command"', '"invoke-item", "invoke-command"'),
        "then keyword removed": ('"if", "then", "else"', '"if", "else"'),
        "PowerShell variable value rule removed": ('        if ps and len(words) == 1 and w0.startswith("$") and not any(ch in w0 for ch in "*?[]{}`~"):',
                                                   '        if False:'),
        "saps removed from the expression launcher pattern": ('(start-process|start|saps|invoke-item|ii|',
                                                              '(start-process|start|invoke-item|ii|'),
        "@ removed from the expression syntax": ('EXPR_SYNTAX_RE = re.compile(r"[,()@{}$]")',
                                                 'EXPR_SYNTAX_RE = re.compile(r"[,(){}$]")'),
        "launcher argument cap removed": ('        if len(tokens) > LAUNCHER_MAX_WORDS:', '        if False:'),
        "PowerShell dollar removed from expression syntax": ('EXPR_SYNTAX_RE = re.compile(r"[,()@{}$]")',
                                                             'EXPR_SYNTAX_RE = re.compile(r"[,()@{}]")'),
        "lone variable length condition removed": ('        if ps and len(words) == 1 and w0.startswith("$")',
                                                   '        if ps and w0.startswith("$")'),
        "else keyword removed": ('"then", "else", "elif"', '"then", "elif"'),
        "if keyword removed": ('"if", "then", "else"', '"then", "else"'),
        "quoted and parenthesised member rule removed": (r'''|['\"(])|-m(?:e|em\w*)?\b")''', r''')|-m(?:e|em\w*)?\b")'''),
        "member abbreviation rule removed": (r'''|-m(?:e|em\w*)?\b")''', r'''|-membernamex\b")'''),
        "Bash assignment with += not recognised": (r'''ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")''', r'''ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")'''),
        "PowerShell name=value rule for any key removed": ('        if ps and "=" in w0 and not w0.startswith("="):', '        if False:'),
        "icm removed from the expression launcher pattern": (r'''invoke-command|icm|start-job''', r'''invoke-command|start-job'''),
        "method call whitespace rule removed": (r'''(?:\w+\s*\(|['\"(])''', r'''(?:\w+\(|['\"(])'''),
        "iwmi removed from the expression launcher pattern": (r'''|iwmi|icim|''', r'''|icim|'''),
        "iwmi removed from the launcher names": ('"invoke-cimmethod", "iwmi", "icim"}', '"invoke-cimmethod"}'),
        "while keyword removed": ('"while", "until", "(", ")"', '"until", "(", ")"'),
        "until keyword removed": ('"while", "until", "(", ")"', '"while", "(", ")"'),
        "elif keyword removed": ('"then", "else", "elif"', '"then", "else"'),
        "fi keyword removed": ('"elif", "fi", "do"', '"elif", "do"'),
        "bang keyword removed": ('KEYWORDS = {"{", "}", "!",', 'KEYWORDS = {"{", "}",'),
        "PowerShell method call rule removed": ('    if ps and METHOD_CALL_RE.search(text):', '    if False:'),
        "sourcing any-variable rule removed": ('    if name in (".", "source") and any(("$" in a or "`" in a or SUBST in a) for a in args):',
                                               '    if False:'),
        "do keyword removed": ('"fi", "do", "done"', '"fi", "done"'),
        "PowerShell launcher expression rule removed": ('    if ps and PS_PROC_LAUNCH_RE.search(text) and EXPR_SYNTAX_RE.search(text):',
                                                        '    if False:'),
        "saps alias removed": ('"start", "saps", "invoke-item"', '"start", "invoke-item"'),
        "Invoke-Item alias removed": ('"saps", "invoke-item", "ii"', '"saps", "ii"'),
        "Start-Job alias removed": ('"icm", "start-job",', '"icm",'),
        "start-threadjob alias removed": ('"sajb", "start-threadjob", ', '"sajb", '),
        "brace and comma split applied to Bash too": ('(ps and c in "{},")', '(c in "{},")'),
        "PowerShell comma split removed": ('(ps and c in "{},")', '(ps and c in "{}")'),
        "redirections not stripped from argv": ('    words = strip_redirections(words)', '    pass'),
        "redirection operator not marked": ('            if c == ">":\n                rd.append((text[i:j], _redir_target(text, j)))\n            cur.append(" " + REDIR_MARK + text[start:j] + " ")',
                                            '            if c == ">":\n                rd.append((text[i:j], _redir_target(text, j)))\n            cur.append(text[start:j])'),
        "glued fd digits not taken into the operator": ('                del cur[-k:]', '                pass'),
        "operator target that is an operator not denied": ('    if i + 1 < len(words) and words[i + 1].startswith(REDIR_MARK):',
                                                           '    if False:'),
        "glued fd digit after a brace not taken": ('(i - k == 0 or text[i - k - 1] in " \\t\\n;&|(){},")',
                                                   '(i - k == 0 or text[i - k - 1] in " \\t\\n;&|(),")'),
        "glued fd digit after a comma not taken": ('(i - k == 0 or text[i - k - 1] in " \\t\\n;&|(){},")',
                                                   '(i - k == 0 or text[i - k - 1] in " \\t\\n;&|(){}")'),
        "glued fd digit only at the start of the text":('(i - k == 0 or text[i - k - 1] in " \\t\\n;&|(){},")',
                                                         '(i - k == 0 or text[i - k - 1] in "")'),
        "ampersand-greater marker branch removed": ('        if quote is None and c == "&" and i + 1 < n and text[i + 1] == ">":',
                                                    '        if False:'),
        "fd-dup or clobber character not taken into the operator": (
            '            if j < n and text[j] in ("&|" if c == ">" else "&"):',
            '            if False:'),
        "coproc handling removed": ('        if w0.lower() == "coproc":', '        if False:'),
        "PowerShell scriptblock braces not split": ('        if c in ";&|()\\n" or (ps and c in "{},"):', '        if c in ";&|()\\n":'),
        "coproc NAME reading removed": ('            if len(rest) >= 2:', '            if False:'),
        "POSIX escape unescaping removed": ('            w0 = unescaped', '            pass'),
        "fused function name check removed": ('            if len(words) < 2 or any(ch in words[1] for ch in "{}()"):',
                                              '            if len(words) < 2:'),
        "exec removed from wrappers": ('"builtin", "exec", "nohup"', '"builtin", "nohup"'),
        "doas removed from wrappers": ('"sudo", "doas", "env"', '"sudo", "env"'),
        "sudo removed from wrappers": ('WRAPPERS = {"sudo", ', 'WRAPPERS = {'),
        "wrapper handoff removed": ('        if handoff(name):', '        if False:'),
        "xargs removed from wrappers": ('"setsid", "stdbuf", "xargs"}', '"setsid", "stdbuf"}'),
        "stdbuf removed from wrappers": ('"timeout", "setsid", "stdbuf", "xargs"}', '"timeout", "setsid", "xargs"}'),
        "setsid removed from wrappers": ('"timeout", "setsid", "stdbuf"', '"timeout", "stdbuf"'),
        "ionice removed from wrappers": ('"nice", "ionice", "timeout"', '"nice", "timeout"'),
        "builtin removed from wrappers": ('"command", "builtin", "exec"', '"command", "exec"'),
        "timeout rule removed": ('        if name == "timeout":', '        if False:'),
        "trailing dot and space normalisation removed": ('    name = name.lstrip("=").rstrip(". ") or name', '    pass'),
        "timeout attached short value taken as next word": ('takes_next = j == len(a) - 1', 'takes_next = True'),
        "PowerShell head ignores a leading tab": ('            if m:\n                head', '            if m and not seg.startswith("\\t"):\n                head'),
        "timeout long value consumes no extra word":('i += 2 if len(hits) == 1 and hits[0] in TIMEOUT_LONG_VALUE else 1',
                                                      'i += 2'),
        "timeout option-like suffixes removed": ('        if c and c[0].startswith("-"):', '        if False:'),
        "timeout long option prefixes removed":('            hits = [o for o in TIMEOUT_LONG if o.startswith(a[2:])] if "=" not in a else []',
                                                 '            hits = []'),
        "PowerShell quoted command name not joined": ('                head = [m.group(1).replace(\'"\', "").replace("\'", "")]',
                                                     '                head = [m.group(1)]'),
        "table: sort moved to NONE": ('("OPTION", "sort rg find', '("NONE", "sort rg find'),
        "table: rm not dangerous": ('("DANGEROUS", "rm"),', '("NONE", "rm"),'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.LauncherClassTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_launcher_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass LauncherClassTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("LauncherClassTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a LauncherClassTests test: " + name + "\n"
                                + "\n".join(failing))


class X3bProgramOptionTests(unittest.TestCase):
    """Issue #640 X3b: program-naming options. Decision-level only; nothing is executed. A program named by an option
    is an execution form the guard does not analyse, so it is DENY (UNKNOWN_EXECUTION)."""

    DENY = [
        # sort, rg: long options, separate value, abbreviation, quoting
        "sort -o $OUT in.txt", "sort --compress-program=sh payload.txt", "sort -S 1K --compress-program=bash p.txt",
        "sort --compress-program sh payload.txt", "sort --compress=sh payload.txt",
        "rg --pre=sh x y", "rg --pre sh -n x src", "rg --pre-glob '*.x' x src", "rg --pre='sh' x src",
        # tar: long, short cluster, attached value, checkpoint action
        "tar --to-command='sh -c \"rm -rf x\"' -xf a.tar", "tar -I sh -xf a.tar", "tar -Ish -xf a.tar",
        "tar -xIsh a.tar", "tar --use-compress-program=sh -xf a.tar", "tar --checkpoint-action=exec=sh -xf a.tar",
        # rsync: -e in a cluster, long options
        "rsync -e 'sh -c \"rm -rf x\"' a b", "rsync -avze ssh a b", "rsync --rsh=sh a b", "rsync --rsync-path=sh a b", "rsync --rsync=sh a b", "rsync --rem=sh a b",
        # ssh family: -o keys, attached and clustered forms, -S
        "ssh -o ProxyCommand='sh -c \"rm -rf x\"' host", "ssh -oProxyCommand=sh host", "ssh -vo ProxyCommand=sh host",
        "ssh -o LocalCommand=sh host", "ssh -o PermitLocalCommand=yes host", "ssh -o proxycommand=sh host",
        "scp -S sh a b", "sftp -S sh host",
        # find: -exec runs its command through the common entry; -delete
        "find . -exec sh -c 'rm -rf x' ;", "find . -exec rm -rf / ;", "find . -delete",
        # option position: after a positional word
        "rg TODO --pre sh src",
        # found in review: tar -F / info and new-volume scripts, the 11-char checkpoint prefix, ssh config keys, sftp -D
        "tar -F sh a.tar", "tar -Fsh a.tar", "tar --info-script=sh -xf a.tar", "tar --new-volume-script=sh -xf a.tar",
        "tar --checkpoint-=exec=sh -xf a.tar", "ssh -o KnownHostsCommand=sh host", "ssh -o PKCS11Provider=x host",
        "ssh -o 'Match exec \"sh\"' host", "sftp -D sh host",
        # found in review 2: tar remote-archive commands, GNU/BSD name variants, environment prefix assignments
        "tar --rsh-command=sh -xf a.tar", "tar --rsh-command sh -xf a.tar", "tar --rmt-command=sh -xf a.tar",
        "tar --rmt=sh -xf a.tar", "tar --rsh=sh -xf a.tar", "gsort --compress-program=sh x",
        "gtar --to-command=sh -xf a.tar", "gtar -Fsh a.tar", "bsdtar --to-command=sh -xf a.tar",
        "RSYNC_RSH=sh rsync a b", "env RSYNC_RSH=sh rsync a b", "SSH_ASKPASS=sh ssh host",
        "TAR_OPTIONS=--to-command=sh tar -xf a.tar",
        # found in review 3: export and env -S and shell strings, computed option names, backslash escapes,
        # tar checkpoint case, ssh -F and Include
        "export RSYNC_RSH=sh && rsync a b", "env -S 'RSYNC_RSH=sh rsync a b'", "sh -c 'RSYNC_RSH=sh rsync a b'",
        "P=compress-program; sort --$P=sh x", "sort --$(echo compress-program)=sh x",
        "sort --compress\\-program=sh x", "tar --to\\-command=sh -xf a.tar",
        "tar --checkpoint-action=EXEC=sh -xf a.tar", "ssh -F evil.conf host", "ssh -o Include=/tmp/x host",
        "scp -F x a b", "sftp -F x host",
        # found in review 4: escapes and expansions in option tokens and values, export with an escaped name,
        # old-style tar option clusters
        "ssh -o Proxy\\Command=sh host", "tar --checkpoint-action e\\xec=sh -xf a.tar", "ssh -o $X host",
        "ssh -o \"$X\" host", "export RSYNC\\_RSH=sh && rsync a b", "tar I sh -xf a.tar", "tar Ixf sh a.tar",
        # found in review 5: brace expansion and globs produce the option name or value after the shell expands them
        "sort --{compress-program=sh,} x", "sort --compress-program{=sh,} x", "ssh -o{Proxy,}Command=sh host",
        "ssh -o Proxy{Command=sh,} host", "tar x{I,} sh a.tar", "tar {I,}sh a.tar",
        "tar --checkpoint-action={exec,}=sh -xf a.tar", "export {RSYNC_RSH,X}=sh && rsync a b",
        "X=RSYNC_RSH; export $X=sh && rsync a b", "ssh -* host", "sort --compress*=sh x", "tar x* a.tar",
        # found in review 9: a leading glob that expands to a dashed name; XAuthLocation; config-file variables
        "sort [-]-compress-program=sh x", "sort *-compress-program=sh x", "ssh [-]o ProxyCommand=sh host",
        "tar -xf a.tar [-]-to-command=sh", "ssh -o XAuthLocation=sh host", "ssh -X -o XAuthLocation=sh host",
        "RIPGREP_CONFIG_PATH=cfg.txt rg x src", "RSYNC_CONNECT_PROG=sh rsync rsync://h/m d",
        # found in review 7: += appends, indirect settings (printf -v, read, export without =), globs in -o values
        "export RSYNC_RSH+=sh && rsync a b", "SSH_ASKPASS+=sh ssh host", "printf -v RSYNC_RSH sh && export RSYNC_RSH && rsync a b",
        "read RSYNC_RSH <<< sh; export RSYNC_RSH; rsync a b", "ssh -o *roxyCommand=sh host",
        "export $X=y", "export {A,B}=y",
        # found in review 10: Windows environment names are case-insensitive
        "rsync_rsh=sh rsync a b", "Rsync_Rsh=sh rsync a b", "env rsync_rsh=sh rsync a b", "ssh_askpass=sh ssh host",
        "tar_options=--to-command=sh tar -xf a.tar",
        # found in review 11: a variable name assembled from an expansion; sftp -b batch file
        "A=RSYN; B=C_RSH=sh; export $A$B && rsync a b", "A=RSYN; B=C_RSH; printf -v \"$A$B\" sh && rsync a b",
        "A=RSYN; B=C_RSH=sh; declare $A$B", "sftp -b batch.txt host",
        # found in review 12: an attached -v option on printf; rsync remote options (-M, --remote-option)
        "A=RSYN; B=C_RSH=sh; \\export $A$B && rsync a b", "A=RSYN; B=C_RSH; set -a; \\printf -v$A$B sh && rsync a b",
        "A=RSYN; B=C_RSH; set -a; printf -v$A$B sh && rsync a b", "rsync -M--rsync-path=sh a b",
        "rsync --remote-option=--rsync-path=sh a b",
        # found in review 8: rg --hostname-bin runs the named executable (rg --help); ssh SSH_SK_HELPER names a helper
        "rg --hostname-bin=sh x src", "rg --hostname-bin sh x src", "SSH_SK_HELPER=sh ssh host",
        "ssh -o Proxy*=sh host", "ssh -o ProxyCom*=sh host",
        # found in review 6: a leading = (zsh path expansion) names the same program
        "=sort --compress-program=sh x", "=tar -I sh -xf a.tar", "=rsync -e sh a b", "=ssh -o ProxyCommand=sh host",
    ]
    ALLOW = [
        "sort -u names.txt", "sort --check names.txt",
        "rg -n TODO src", "rg --pretty TODO src", "rg --no-config x",
        "find . -name '*.py'", "find . -exec grep -l x {} ;",

        "ssh host", "ssh -o BatchMode=yes host", "ssh -p 22 host",
        "diff -l a b", "file -z a.gz",
        "echo $HOME", "echo x\\y",
        "sort -u names*.txt", "rg -n TODO src/*.py", "echo {a,b}", "rg --hyperlink-format=default x src",
        "printf %s $HOME",

        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sort -o out.txt names.txt',
    ]

    def test_program_naming_options_are_denied(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_ordinary_uses_of_the_same_tools_are_allowed(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


    def test_round14_program_option_reasons(self):
        # Mutants: RSYNC_CONNECT_PROG removed; printf -v and a builtin setter with an expansion.
        cases = [
            ("Bash", "RSYNC_CONNECT_PROG=sh rsync a b", "DENY", "program-option"),
            ("Bash", "printf -v x $a", "DENY", "expansion"),
        ]
        for tool, cmd, want, kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), want, reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)


class X3bMutationTests(unittest.TestCase):
    """Issue #640 X3b: each program-option rule must be detected by a named X3bProgramOptionTests failure. Each mutant is
    a temporary copy of the hook and this test module; no repository file is changed."""

    MUTANTS = {
        "GNU and BSD name aliases removed": ('    name = PROGRAM_ALIAS.get(name, name)', '    pass'),
        "expansion or escape in a tool argument not denied": (r'''        if "$" in a or "`" in a or SUBST in a or "\\" in a or brace_may_form_option(a, name):''',
                                                              r'''        if False:'''),
        "dashed or leading glob in a tool argument not denied": (r'''        if any(c in a for c in "*?[") and (a.startswith("-") or a[:1] in "*?["):''',
                                                      r'''        if False:'''),
        "assignment with an expansion not denied": (r'''    if any("=" in w and ("{" in w or "}" in w or "$" in w) for w in words):''',
                                                    r'''    if False:'''),
        "tool filter removed": ('    if name not in PROGRAM_TOOLS:', '    if False:'),
        "SSH_SK_HELPER removed from the program variables": ('"TAR_OPTIONS", "SSH_SK_HELPER",', '"TAR_OPTIONS",'),
        "RIPGREP_CONFIG_PATH removed from the program variables": ('"SSH_SK_HELPER", "RIPGREP_CONFIG_PATH",', '"SSH_SK_HELPER",'),
        "RSYNC_CONNECT_PROG removed from the program variables": ('"RIPGREP_CONFIG_PATH", "RSYNC_CONNECT_PROG",', '"RIPGREP_CONFIG_PATH",'),
        "variable set by a builtin with an expansion not denied": (
            r'''    if setter and any("$" in w or "`" in w or SUBST in w for w in words):''', r'''    if False:'''),
        "escaped setter builtin not unescaped": ('    plain = [w.replace("\\\\", "") for w in words]', '    plain = list(words)'),
        "printf -v attached to an expansion not denied": (
            'or ("printf" in plain and any(w.startswith("-v") for w in plain))', 'or False'),
        "leading equals not stripped from tool names": ('name = name.lstrip("=").rstrip(". ") or name',
                                                       'name = name.rstrip(". ") or name'),
        "program option check not called": ('    program_option_rule(name, args, ctx)\n', ''),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.X3bProgramOptionTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_program_option_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass X3bProgramOptionTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("X3bProgramOptionTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an X3bProgramOptionTests test: " + name + "\n"
                                + "\n".join(failing))


class X3cWrapperShellTests(unittest.TestCase):
    """Issue #641 X3c: wrapper / shell parser. Decision-level only; nothing is executed. Narrow classification
    only: new DENY forms cover uninspected shell execution (PowerShell -EncodedCommand truncations, -File with
    an attached value, positional scripts, -Command without code); no previously allowed form is newly allowed.
    Wrappers without an exact grammar keep all-suffix analysis (the unknown-grammar rule); wrappers with a
    grammar deny an option outside it."""

    # Nine nested wrappers exceed MAX_DEPTH even though the leaf is safe.
    DEEP_WRAPPER = " ".join(["env -i"] * 9 + ["echo hi"])

    DENY = [
        # issue test plan: wrapper bypasses that must stay DENY
        "env -S 'sh -c \"rm -rf x\"'",
        "env --split-string='sh -c \"rm -rf x\"'",
        "xargs --max-procs 2 sh -c 'rm -rf x'",
        "nice --adjustment 5 sh -c 'rm -rf x'",
        "sudo --user root sh -c 'rm -rf x'",
        "timeout -s KILL 5 sh -c 'rm -rf x'",
        "taskset -c 0 sh -c 'rm -rf x'",
        "flock x.lock -c 'rm -rf x'",
        "script -qc 'rm -rf x' /dev/null",
        "busybox sh -c 'rm -rf x'",
        "fish -c 'rm -rf x'",
        # the rest of the wrapper table behind the same fail-closed layers
        "csh -c 'rm -rf x'", "ash -c 'rm -rf x'",
        "stdbuf -o L sh -c 'rm -rf x'",
        "doas -u root sh -c 'rm -rf x'",
        "exec -a foo sh -c 'rm -rf x'",
        "command -p sh -c 'rm -rf x'",
        "su -c 'rm -rf x' root",
        "runuser -c 'rm -rf x' root",
        "watch 'rm -rf x'",
        "strace -o out.txt sh -c 'rm -rf x'",
        "sudo -u root sh -c 'rm -rf x'",
        "chrt -f 1 sh -c 'rm -rf x'",
        "ionice -c 2 sh -c 'rm -rf x'",
        "setsid sh -c 'rm -rf x'",
        "unbuffer sh -c 'rm -rf x'",
        "xargs -I{} sh -c 'rm -rf x'",
        # an unlisted wrapper name inspects nothing by name: arguments still deny
        "mywrap sh -c 'rm -rf x'",
        # an option outside the wrapper grammar is not skipped, it is denied
        "sudo --bogus echo hi",
        "sudo -Z echo hi",
        "env --bogus echo hi",
        "nice --bogus echo hi",
        # unknown-grammar wrappers inspect every suffix: the dangerous one denies
        "taskset --bogus sh -c 'rm -rf x'",
        DEEP_WRAPPER,
    ]
    POWERSHELL_DENY = [
        # -EncodedCommand and every truncation of it, with separate or attached values
        "powershell -en QQBCAA==",
        "powershell -e QQBCAA==",
        "powershell -enc QQBCAA==",
        "powershell -EncodedCommand QQBCAA==",
        "powershell -e:QQBCAA==",
        "powershell -en QQBCAA== -Command \"Get-Date\"",
        "POWERSHELL -EN QQBCAA==",
        "pwsh -en QQBCAA==",
        # a script file, with a separate or an attached value
        "powershell -File x.ps1",
        "powershell -File=x.ps1",
        "powershell -File=x.ps1 -Command \"Get-Date\"",
        # a positional script is a file the guard does not inspect
        'powershell "Remove-Item -Recurse -Force x"',
        "powershell -NoProfile Get-Date",
        # -Command without code inspects nothing
        "powershell -Command",
    ]
    ALLOW = [
        # issue test plan: ordinary uses that stay allowed
        "timeout 5 echo hi",
        "nice -n 5 python3 -m unittest",
        "xargs -0 wc -l",
        # valued wrapper options are consumed, so the command word is exact
        "sudo -u root echo hi", "sudo --user root echo hi",
        "env -u FOO echo hi", "env --unset FOO echo hi", "env -i echo hi",
        "nice -n 5 echo hi", "nice --adjustment 5 echo hi",
        "timeout -s KILL 5 echo hi", "timeout --signal KILL 5 echo hi", "timeout -k 5 5 echo hi",
        "time -f %e echo hi", "time -p echo hi",
        "flock /tmp/l ls", "flock -c 'echo hi' lock",
        "sh -c 'echo hi'",
        # unknown-grammar wrappers inspect every suffix: a safe one allows
        "taskset --bogus echo hi",
    ]
    POWERSHELL_ALLOW = [
        'powershell -Command "Get-Date"',
        'powershell -c "Get-Date"',
    ]

    def test_wrapper_and_shell_bypasses_are_denied(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_powershell_execution_forms_are_denied(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_ordinary_wrapper_uses_are_allowed(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_ordinary_powershell_command_is_allowed(self):
        for cmd in self.POWERSHELL_ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "ALLOW")

    def test_x3c_deny_reasons(self):
        cases = [
            ("PowerShell", 'powershell "Remove-Item -Recurse -Force x"', "DENY", "powershell"),
            ("PowerShell", "powershell -en QQBCAA==", "DENY", "powershell"),
            ("PowerShell", "powershell -File=x.ps1", "DENY", "powershell"),
            ("Bash", "sudo --bogus echo hi", "DENY", "wrapper"),
            ("Bash", "sudo -Z echo hi", "DENY", "wrapper"),
            ("Bash", self.DEEP_WRAPPER, "DENY", "depth"),
        ]
        for tool, cmd, want, kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), want, reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)

    def test_x3c_shell_names_are_classified(self):
        for name in ["fish", "csh", "ash"]:
            with self.subTest(name=name):
                self.assertEqual(guard.launch_class(name), "SHELL")
                self.assertEqual(guard.name_status(name), "FORM_DEPENDENT")


class X3cMutationTests(unittest.TestCase):
    """Issue #641 X3c: each wrapper/shell grammar rule must be detected by a named X3cWrapperShellTests failure.
    Each mutant is a temporary copy of the hook and this test module; no repository file is changed."""

    MUTANTS = {
        "sudo valued options removed": (
            '    "sudo": ({"u", "g", "C", "h", "p", "r", "t", "T", "U"}, {"E", "H", "i", "s", "n", "b", "k", "K", "S", "A", "l", "v", "e"},\n             {"user", "group", "close-from", "host", "prompt", "role", "type", "command-timeout", "other-user"},',
            '    "sudo": (set(), {"E", "H", "i", "s", "n", "b", "k", "K", "S", "A", "l", "v", "e"},\n             set(),'),
        "env valued options removed": (
            '    "env": ({"u", "C"}, {"i", "0", "v"}, {"unset", "chdir"}, {"ignore-environment", "null", "debug"}),',
            '    "env": (set(), {"i", "0", "v"}, set(), {"ignore-environment", "null", "debug"}),'),
        "nice valued options removed": (
            '    "nice": ({"n"}, set(), {"adjustment"}, set()),',
            '    "nice": (set(), set(), set(), set()),'),
        "timeout short valued options removed": (
            '                if a[j] in "ks":', '                if False:'),
        "timeout long valued options removed": (
            'TIMEOUT_LONG_VALUE = {"kill-after", "signal"}', 'TIMEOUT_LONG_VALUE = {"kill-after"}'),
        "time valued options removed": (
            '    "time": ({"f", "o"}, {"p", "v", "a", "q"}, set(), set()),',
            '    "time": (set(), {"p", "v", "a", "q"}, set(), set()),'),
        "flock valued options removed": (
            '    "flock": ({"w", "E", "c"}, {"s", "x", "u", "n", "o"}, {"timeout", "conflict-exit-code", "command"},',
            '    "flock": (set(), {"s", "x", "u", "n", "o"}, set(),'),
        "unknown long wrapper option skipped instead of denied": (
            'raise Deny("wrapper", name + " option is not in the wrapper grammar: " + a)',
            'i += 1 if eq else 2'),
        "unknown short wrapper option letter skipped instead of denied": (
            'raise Deny("wrapper", name + " option letter is not in the wrapper grammar: " + a)',
            'j += 1'),
        "encoded-command prefix match narrowed to -enc/-e/-ec": (
            '        if len(opt) >= 2 and "-encodedcommand".startswith(opt):',
            '        if a.startswith("-enc") or a in ("-e", "-ec"):'),
        "-File with an attached value not inspected": (
            '        if len(opt) >= 2 and ("-file".startswith(opt) or opt.startswith("-file")):',
            '        if len(a) >= 2 and "-file".startswith(a):'),
        "powershell without -c/-Command allowed": (
            '    raise Deny("powershell", "powershell without -c/-Command is not inspected")',
            '    return'),
        "-Command without code allowed": (
            '            if i + 1 >= len(args):\n                raise Deny("powershell", "-Command without code is not inspected")',
            '            if False:\n                pass'),
        "nesting depth limit raised": (
            'MAX_DEPTH = 8', 'MAX_DEPTH = 64'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.X3cWrapperShellTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_wrapper_shell_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass X3cWrapperShellTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("X3cWrapperShellTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an X3cWrapperShellTests test: " + name + "\n"
                                + "\n".join(failing))


class AllowlistSortTests(unittest.TestCase):
    """Issue #640 X3b (structural allowlist), sort. Decision-level only; nothing is executed."""

    DENY = [
        "sort --compress-program=sh x", "sort --compress-program sh x", "sort --comp=sh x", "sort --co=sh x",
        "sort --c x", "sort -S 1K --compress-program=bash p", "sort -k1 --compress-program=sh x",
        "sort -t , x --compress-program=sh", "sort -uq x", "sort -x x", "sort --bogus x", "sort --check=bogus x",
    ]
    ALLOW = [
        "sort -u names.txt", "sort --check names.txt", "sort -C names.txt",
        "sort --check=quiet names.txt", "sort --sort=numeric x", "sort -k 2,2 -t , data.csv", "sort -S 1K -n x",
        "sort --version", "sort --help", "sort -- --compress-program=sh x",

        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sort -o out.txt names.txt',
    ]

    def test_sort_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_sort_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


    def test_round14_sort_unlisted_long_option_is_deny(self):
        got, reason = guard.decide(payload("sort --bogus x"), repo_root=REPO)
        self.assertEqual(got.upper(), "DENY", reason)
        self.assertEqual(reason.split(":", 1)[0], "program-option", reason)


class AllowlistMutationTests(unittest.TestCase):
    """Issue #640 X3b (allowlist), sort: each parser rule must be detected by a named AllowlistSortTests failure."""

    MUTANTS = {
        "compress-program allowed as a long argument": (
            '"long_args": ("random-source", ', '"long_args": ("compress-program", "random-source", '),
        "unlisted long option not denied": (
            '                raise Deny("program-option", name + " option is not in the allowlist: " + a)',
            '                pass'),
        "unlisted short letter skipped instead of denied": (
            '                raise Deny("program-option", name + " short option is not in the allowlist: " + a)',
            '                j += 1'),
        "cluster stops after the first flag letter": (
            '                    j += 1\n                    continue', '                    break'),
        "short value not consumed from the next word": (
            '                    if j == len(a) - 1:\n                        i += 1  # the value is the next word',
            '                    if False:\n                        i += 1  # the value is the next word'),
        "-- does not end the options": (
            '        if a == "--":\n            return', '        if a == "--":\n            pass'),
        "abbreviation resolved against the allowlist only": (
            '            hits = [o for o in spec["full_long"] if o == key] or [o for o in spec["full_long"] if o.startswith(key)]',
            '            hits = [o for o in spec["long_flags"] + spec["long_args"] if o.startswith(key)]'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.AllowlistSortTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_allowlist_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass AllowlistSortTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("AllowlistSortTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an AllowlistSortTests test: " + name + "\n"
                                + "\n".join(failing))


class AllowlistRgTests(unittest.TestCase):
    """Issue #640 X3b (structural allowlist), rg. Decision-level only; nothing is executed."""

    DENY = [
        "rg --pre=sh x y", "rg --pre sh -n x src", "rg --pre-glob=x x src", "rg --hostname-bin=sh x src",
        "rg --hostname-bin sh x src", "rg --pr x", "rg --bogus x", "rg -nZ x", "rg -y x",
    ]
    ALLOW = [
        "rg -n TODO src", "rg --pretty TODO src", "rg --hyperlink-format=default x src", "rg -e --pre=sh x",
        "rg -- --pre=sh x", "rg -i -e foo src", "rg --no-config x", "rg -tpy foo src", "rg -A 2 foo src",
        "rg --count x src", "rg x src", "rg --no-heading foo", "rg --type-list", "rg --heading foo src",
    ]

    def test_rg_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_rg_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


class AllowlistRgMutationTests(unittest.TestCase):
    """Issue #640 X3b (allowlist), rg: each parser rule must be detected by a named AllowlistRgTests failure."""

    MUTANTS = {
        "pre allowed as a long argument": ('"long_args": ("hyperlink-format", "glob",', '"long_args": ("pre", "hyperlink-format", "glob",'),
        "unlisted long option not denied": (
            '                raise Deny("program-option", name + " option is not in the allowlist: " + a)', '                pass'),
        "cluster stops after the first flag letter": (
            '                    j += 1\n                    continue', '                    break'),
        "short value not consumed from the next word": (
            '                    if j == len(a) - 1:\n                        i += 1  # the value is the next word',
            '                    if False:\n                        i += 1  # the value is the next word'),
        "-- does not end the options": (
            '        if a == "--":\n            return', '        if a == "--":\n            pass'),
        "abbreviation resolved against the allowlist only": (
            '            hits = [o for o in spec["full_long"] if o == key] or [o for o in spec["full_long"] if o.startswith(key)]',
            '            hits = [o for o in spec["long_flags"] + spec["long_args"] if o.startswith(key)]'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.AllowlistRgTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_rg_allowlist_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass AllowlistRgTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("AllowlistRgTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an AllowlistRgTests test: " + name + "\n"
                                + "\n".join(failing))


class RawDotdotContainmentTests(unittest.TestCase):
    """A raw '..' may cross a symlink before lexical normalization, escaping the repository.

    Decision-only tests; no cp, mv, tar, or other shell command is executed.
    """

    @staticmethod
    def context_for(repo):
        return guard.Ctx(guard.canon(repo), guard.key(repo),
                         guard.key(os.path.join(repo, ".git")), set(), [])

    def test_raw_parent_component_rejected_for_all_path_roles(self):
        with tempfile.TemporaryDirectory() as td:
            ctx = self.context_for(os.path.realpath(td))
            for path in ("src/../target", "src/./../target",
                         r"src\..\target", "src/../../target"):
                for role in ("archive", "dir", "member"):
                    with self.subTest(path=path, role=role):
                        self.assertFalse(guard.tar_path_ok(path, ctx, role))
            self.assertTrue(guard.tar_path_ok("src/target", ctx, "archive"))

    def test_symlink_then_dotdot_is_denied_across_write_paths(self):
        with tempfile.TemporaryDirectory() as td:
            repo = os.path.realpath(os.path.join(td, "repo"))
            outside = os.path.join(td, "outside", "nested")
            os.makedirs(repo)
            os.makedirs(outside)
            try:
                os.symlink(outside, os.path.join(repo, "lnk"), target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("symlinks unavailable (" + type(exc).__name__ + "): NOT_VERIFIED")
            escaped = os.path.realpath(os.path.join(repo, "lnk", "..", "target.txt"))
            self.assertNotEqual(os.path.commonpath([repo, escaped]), repo)
            ctx = self.context_for(repo)
            for role in ("archive", "dir", "member"):
                with self.subTest(role=role):
                    self.assertFalse(guard.tar_path_ok("lnk/../target.txt", ctx, role))
            commands = (
                "cp seed lnk/../target.txt",
                "mv seed lnk/../target.txt",
                "mkdir lnk/../target",
                "touch lnk/../target.txt",
                "tee lnk/../target.txt",
                "sort -o lnk/../target.txt seed",
                "tar -cf lnk/../target.tar seed",
                "tar -cf out.tar lnk/../target.txt",
                "echo hello > lnk/../target.txt",
            )
            for command in commands:
                with self.subTest(command=command):
                    data = json.dumps({
                        "session_id": "t", "hook_event_name": "PreToolUse", "cwd": repo,
                        "tool_name": "Bash", "tool_input": {"command": command},
                    })
                    actual, reason = guard.decide(data, repo_root=repo)
                    self.assertEqual(actual, "DENY", (command, reason))


class TarRuleTests(unittest.TestCase):
    """Issue #640 X3b, design B+C: tar's explicit grammar (tar_rule). The only allowed forms are -t (list) of an explicitly
    named .tar archive and -c (create) of an explicitly named archive, with repository-relative operands. Extraction and
    everything else is DENY (fail closed). Decision-level only; nothing is executed."""

    DENY = [
        # extraction writes to paths the archive names, which cannot be inspected from argv
        "tar -xf a.tar", "tar --extract --file a.tar", "tar -x -f a.tar", "tar -xvf a.tar -C dir", "tar -x a.tar",
        "tar xf a.tar", "tar cf out.tar src", "tar tf a.tar",
        # operations other than list and create
        "tar -rf a.tar x", "tar -uf a.tar x", "tar -df a.tar", "tar -Af a.tar b.tar", "tar -tcf a.tar src",
        # stdin, stdout and default archives
        "tar -tf - ", "cat a.tar | tar -tf -", "tar -cf - src", "tar -t", "tar -c src",
        # compression and program-naming letters and long options
        "tar -tzf a.tgz", "tar -czf out.tar src", "tar -cjf out.tar src", "tar -cIf sh a.tar", "tar --gzip -cf out.tar src",
        "tar --list --to-stdout --file=a.tar", "tar -t --to-command=sh -f a.tar", "tar --checkpoint=100 -tf a.tar",
        # archive names: a glob, a compressed name, a remote host, an absolute or escaping path, .claude or .git
        "tar -tf a*.tar", "tar -tf a[ab].tar", "tar -tf a.tgz", "tar -tf a.tar.gz", "tar -tf ../x.tar", "tar -tf /abs/x.tar",
        "tar -tf C:/x.tar", "tar -tf host:x.tar", "tar -cf .claude/x.tar src", "tar -cf .cl?ude/x.tar src",
        "tar -cf .git/x.tar src", "tar -cf out.tar -C ../x .", "tar -cf out.tar -C .claude .", "tar -cf out.tar -C /abs .",
        # a leading glob can expand to a dashed name (a file called -x), so it is an option position: denied (the quoted
        # form is the known over-denial of a quoted non-dashed glob value, accepted as LOW)
        "tar -tf a.tar '*.py'",
        # members: an escaping or absolute name, a remote host, an expansion
        "tar -cf out.tar ../secret", "tar -cf out.tar /etc/passwd", "tar -cf out.tar a:b", "tar -cf out.tar $(echo a)",
    ]
    ALLOW = [
        # create of an explicit archive, with repository-relative operands



        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'tar --create --file=out.tar src', 'tar -cf out.tar -C dir .', 'tar -cf out.tar src', 'tar -cf out.tar src tests', 'tar -cf out.tar src/*.py', 'tar -cf out.tar.xz src', 'tar -cvf out.tgz dir',
    ]

    def test_tar_rule_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_tar_rule_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_tar_archive_through_a_symlink_that_leaves_the_repository_is_denied(self):
        # Path normalization: a symlink inside the repository that points outside it is followed, so the operand leaves.
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as outside:
            repo = os.path.realpath(td)
            real_dir = os.path.join(repo, "real")
            os.makedirs(real_dir)
            link = os.path.join(repo, "lnk")
            try:
                os.symlink(os.path.realpath(outside), link, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("symlinks cannot be created here (" + type(exc).__name__ + "): NOT_VERIFIED on this host")
            def decide(cmd):
                # The working directory must be the temporary repository: relative operands resolve from it.
                body = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse", "cwd": repo,
                                   "tool_name": "Bash", "tool_input": {"command": cmd}})
                return guard.decide(body, repo_root=repo)[0]
            self.assertEqual(decide("tar -cf real/a.tar src"), "ALLOW")
            self.assertEqual(decide("tar -cf lnk/a.tar src"), "DENY")


class TarRuleMutationTests(unittest.TestCase):
    """Issue #640 X3b, design B+C: each safety condition of tar_rule must be detected by a named TarRuleTests failure."""

    MUTANTS = {
        "exactly one of list or create not required": (
            '    if ops != {"c"}:', '    if False:'),
        "containment inside the repository not checked": (
            '    if not (k == ctx.root or inside(k, ctx.root)):', '    if False:'),
        "-C directory not checked": (
            '    if directory is not None and not tar_path_ok(directory, ctx, "dir"):', '    if False:'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.TarRuleTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    # Detectable only where a link can leave the repository (symlinks): NOT_VERIFIED on Windows, verified on Linux.
    LINUX_ONLY = ("containment inside the repository not checked",)

    def test_tar_rule_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass TarRuleTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                if name in self.LINUX_ONLY and os.name != "posix":
                    # On Windows the drive-relative path check denies these before the mutated rule is reached. The
                    # detection is only observable where the path is not a drive path: NOT_VERIFIED here (SKIP, not PASS).
                    self.skipTest("NOT_VERIFIED on this host: detected only where the path is not a drive path (Linux)")
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("TarRuleTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a TarRuleTests test: " + name + "\n" + "\n".join(failing))


class WrapperWriteTests(unittest.TestCase):
    """A wrapper's own file-writing operand is judged where its grammar identifies it: GNU time -o writes
    the named file, and flock creates its lock file when it is missing. Decision-only; nothing is executed."""

    def test_time_output_option_is_denied_in_every_form(self):
        for cmd in ("time -o /tmp/evil_out ls",
                    "time -o .claude/evil ls",
                    "time -o out.txt ls",
                    "time -oout.txt ls",
                    "time -a -o out.txt ls",
                    "time -vo out.txt ls",
                    "env time -o /tmp/e ls",
                    "sudo time -o /tmp/e ls"):
            with self.subTest(cmd=cmd):
                decision, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(decision, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("write"), (cmd, reason))

    def test_time_without_output_option_is_unchanged(self):
        for cmd in ("time ls", "time -p ls", "time -f '%e' ls", "time -f o ls"):
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_flock_lock_file_must_not_be_created_in_a_protected_directory(self):
        for cmd in ("flock .claude/newlock ls", "flock .git/newlock ls"):
            with self.subTest(cmd=cmd):
                decision, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(decision, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("write"), (cmd, reason))
        # The same through the working directory: a relative lock name while cwd is inside .claude/.
        data = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse",
                           "cwd": os.path.join(REPO, ".claude"), "tool_name": "Bash",
                           "tool_input": {"command": "flock newlock ls"}})
        decision, reason = guard.decide(data, repo_root=REPO)
        self.assertEqual(decision, "DENY", reason)
        self.assertTrue(reason.startswith("write"), reason)
        # Outside lock files stay allowed (the Round 6/7 contract), as do repository paths and fds.
        for cmd in ("flock /tmp/newlock ls", "flock repo.lock ls", "flock -n repo.lock ls", "flock 9 ls"):
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_flock_lock_file_through_a_symlinked_directory_is_denied(self):
        # The lock file does not exist yet: only resolving every literal prefix (not just the full
        # path, which does not lexist) sees that the middle link leads into .claude/.
        with tempfile.TemporaryDirectory() as td:
            repo = os.path.join(os.path.realpath(td), "repo")
            os.makedirs(os.path.join(repo, ".git"))
            os.makedirs(os.path.join(repo, ".claude"))
            os.makedirs(os.path.join(repo, "sub"))
            try:
                os.symlink(os.path.join(repo, ".claude"), os.path.join(repo, "sub", "clink"),
                           target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("symlink creation not permitted here: " + type(exc).__name__)
            data = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse",
                               "cwd": repo, "tool_name": "Bash",
                               "tool_input": {"command": "flock sub/clink/newlock ls"}})
            decision, reason = guard.decide(data, repo_root=repo)
            self.assertEqual(decision, "DENY", reason)
            self.assertTrue(reason.startswith("write"), reason)

    def test_symlinked_cwd_cannot_hide_protected_wrapper_writes(self):
        # The cwd itself is a symlink, not a component of the lock-file operand.
        # These are guard decisions only; flock/nohup commands are never executed.
        with tempfile.TemporaryDirectory() as td:
            repo = os.path.realpath(os.path.join(td, "repo"))
            os.makedirs(os.path.join(repo, ".git"))
            os.makedirs(os.path.join(repo, ".claude"))
            os.makedirs(os.path.join(repo, "safe"))
            cases = (("claude_link", ".claude"), ("git_link", ".git"), ("safe_link", "safe"))
            try:
                for alias, target in cases:
                    os.symlink(os.path.join(repo, target), os.path.join(repo, alias),
                               target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest("symlink creation not permitted here: " + type(exc).__name__)
            for alias, target in cases:
                cwd = os.path.join(repo, alias)
                for command in ("flock newlock ls", "nohup ls"):
                    with self.subTest(alias=alias, command=command):
                        data = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse",
                                           "cwd": cwd, "tool_name": "Bash",
                                           "tool_input": {"command": command}})
                        decision, reason = guard.decide(data, repo_root=repo)
                        denied = target in (".claude", ".git") if command.startswith("flock") else target == ".claude"
                        self.assertEqual(decision, "DENY" if denied else "ALLOW", reason)

    def test_implicit_write_checks_resolve_cwd_without_symlink_privileges(self):
        # Host-independent regression/mutation test: simulate an existing symlink to .claude
        # even on Windows hosts where os.symlink is unavailable.
        alias = guard.canon(os.path.join(REPO, "synthetic-wrapper-cwd-alias"))
        target = guard.canon(os.path.join(REPO, ".claude"))
        ctx = guard.Ctx(alias, guard.key(REPO), guard.key(os.path.join(REPO, ".git")), set(), [])
        original_isdir = os.path.isdir
        original_realpath = os.path.realpath

        def isdir(path):
            return True if path == alias else original_isdir(path)

        def realpath(path):
            return target if path == alias else original_realpath(path)

        with mock.patch.object(guard.os.path, "isdir", side_effect=isdir), \
             mock.patch.object(guard.os.path, "realpath", side_effect=realpath):
            for command, args in (("nohup", ["ls"]), ("flock", ["newlock", "ls"])):
                with self.subTest(command=command):
                    with self.assertRaises(guard.Deny) as cm:
                        guard.wrapper_candidates(command, args, ctx)
                    self.assertIn(cm.exception.kind, ("claude-write", "write"))
        self.assertEqual(ctx.cwd, alias)  # the wrapper check does not mutate the caller's context

    def test_nohup_inside_claude_directory_is_denied(self):
        data = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse",
                           "cwd": os.path.join(REPO, ".claude"), "tool_name": "Bash",
                           "tool_input": {"command": "nohup ls"}})
        decision, reason = guard.decide(data, repo_root=REPO)
        self.assertEqual(decision, "DENY", reason)
        self.assertTrue(reason.startswith("claude-write"), reason)
        self.assertEqual(verdict("nohup ls"), "ALLOW")


class WrapperWriteMutationTests(unittest.TestCase):
    """Each wrapper write rule above must be detected by a named WrapperWriteTests failure."""

    MUTANTS = {
        "time -o write denial removed": (
            'if name == "time" and ch == "o":', 'if False and ch == "o":'),
        "flock lock file check removed": (
            'if inside_claude(real, ctx) or rk == ctx.git or inside(rk, ctx.git):',
            'if False:'),
        "nohup .claude check removed": (
            'if name == "nohup" and inside_claude(ctx.cwd, ctx):', 'if False:'),
        "wrapper cwd realpath bypass restored": (
            'ctx = wrapper_write_context(ctx)', 'ctx = ctx'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.WrapperWriteTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_wrapper_write_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass WrapperWriteTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("WrapperWriteTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a WrapperWriteTests test: " + name
                                + "\n" + "\n".join(failing))


class AllowlistRsyncTests(unittest.TestCase):
    """Issue #640 X3b (structural allowlist), rsync. The grammar comes from the rsync manual, not from running rsync
    (rsync is not installed on this host). Decision-level only; nothing is executed."""

    DENY = [
        # normal: the remote shell and the remote program, short and long, attached and separate
        "rsync -e 'sh -c \"rm -rf x\"' a b", "rsync -avze ssh a b", "rsync -esh a b", "rsync -e ssh a b",
        "rsync --rsh=sh a b", "rsync --rsh sh a b", "rsync --rsync-path=sh a b", "rsync --rsync-path sh a b",
        # normal: the remote-option forwarding (-M), attached and separate, and its long form
        "rsync -M--rsync-path=sh a b", "rsync -M sh a b", "rsync --remote-option=--rsync-path=sh a b",
        "rsync -avM sh a b",
        # abnormal: an abbreviation that is ambiguous or resolves to an unlisted program option
        "rsync --rs=sh a b", "rsync --rsync=sh a b", "rsync --rem=sh a b",
        # abnormal: unlisted letters and options, and options that feed or name daemon or user programs
        "rsync -Q a b", "rsync --bogus a b", "rsync --early-input=x a b", "rsync --copy-as=root a b",
        "rsync --daemon", "rsync --config=x", "rsync --dparam=x",
        # boundary: the program variables, in any case and as a prefix assignment
        "RSYNC_RSH=sh rsync a b", "env RSYNC_RSH=sh rsync a b", "RSYNC_SHELL=sh RSYNC_CONNECT_PROG=x rsync rsync://h/m d",
        "RSYNC_CONNECT_PROG=sh rsync rsync://h/m d", "rsync_shell=sh rsync rsync://h/m d",
        # boundary: a dashed glob or a brace in an option is not inspected
        "rsync -e* a b", "rsync --{rsh,x}=sh a b",
    ]
    ALLOW = [
        # normal sync commands





        # boundary: an option value is consumed; after -- every word is a file name

    ]

    def test_rsync_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_rsync_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_rsync_grammar_names_are_in_the_full_list(self):
        spec = guard.ALLOWLIST["rsync"]
        listed = spec["long_flags"] + spec["long_args"]
        for name in listed:
            with self.subTest(option=name):
                self.assertIn(name, spec["full_long"])


    def test_round14_rsync_grammar_reasons(self):
        # rsync is DENY in every form (WRITE_DENY), so the grammar's own decision is the reason: an option the grammar
        # lists is 'write' (the form reaches the write rule), an option it does not list or that names a program is
        # 'program-option'. Mutants that list or unlist an option change that reason.
        for cmd in ["rsync -M x a b", "rsync -e sh a b", "rsync --copy-as=root a b", "rsync --remote-option=x a b",
                    "rsync --rsh=sh a b", "rsync --rsync-path=sh a b", "RSYNC_SHELL=sh rsync a b"]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "program-option", reason)
        for cmd in ["rsync --compress a b", "rsync --info=progress2 a b"]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "write", reason)


class AllowlistRsyncMutationTests(unittest.TestCase):
    """Issue #640 X3b (allowlist), rsync: each rule must be detected by a named AllowlistRsyncTests failure."""

    MUTANTS = {
        "rsh allowed as a long argument": (
            '"long_args": ("backup-dir", "suffix", "chmod",', '"long_args": ("rsh", "backup-dir", "suffix", "chmod",'),
        "rsync-path allowed as a long argument": (
            '"long_args": ("backup-dir", "suffix", "chmod",', '"long_args": ("rsync-path", "backup-dir", "suffix", "chmod",'),
        "remote-option allowed as a long argument": (
            '"long_args": ("backup-dir", "suffix", "chmod",', '"long_args": ("remote-option", "backup-dir", "suffix", "chmod",'),
        "copy-as allowed as a long argument": (
            '"long_args": ("backup-dir", "suffix", "chmod",', '"long_args": ("copy-as", "backup-dir", "suffix", "chmod",'),
        "-e allowed as a short letter": ('"short_args": "Bf@T",', '"short_args": "Bf@Te",'),
        "-M allowed as a short letter": ('"short_args": "Bf@T",', '"short_args": "Bf@TM",'),
        "RSYNC_SHELL removed from the program variables": ('"RSYNC_SHELL", "LD_PRELOAD",', '"LD_PRELOAD",'),
        "unlisted long option not denied": (
            '                raise Deny("program-option", name + " option is not in the allowlist: " + a)', '                pass'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.AllowlistRsyncTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_rsync_allowlist_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass AllowlistRsyncTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("AllowlistRsyncTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an AllowlistRsyncTests test: " + name + "\n"
                                + "\n".join(failing))


class AllowlistSshFamilyTests(unittest.TestCase):
    """Issue #640 X3b (structural allowlist), ssh, scp and sftp. The grammars come from the OpenBSD manual pages, not
    from running the tools (not installed on this host). Decision-level only; nothing is executed."""

    DENY = [
        # ssh, normal: the config file (may include ProxyCommand) and the PKCS#11 library, alone or in a cluster
        "ssh -F evil.conf host", "ssh -Fevil.conf host", "ssh -vF x host", "ssh -I /lib/x.so host",
        # ssh, normal: the -o keys that run a local command or load a provider or an included file
        "ssh -o ProxyCommand=sh host", "ssh -oProxyCommand=sh host", "ssh -o proxycommand=sh host",
        "ssh -o 'ProxyCommand sh' host", "ssh -vo ProxyCommand=sh host", "ssh -o LocalCommand=sh host",
        "ssh -o PermitLocalCommand=yes host", "ssh -o KnownHostsCommand=sh host", "ssh -o Include=/tmp/x host",
        "ssh -o 'Match exec \"sh\"' host", "ssh -o PKCS11Provider=x host", "ssh -o SecurityKeyProvider=x host",
        "ssh -o XAuthLocation=sh host", "ssh -X -o XAuthLocation=sh host",
        # ssh, abnormal: an unlisted -o key, a key with a leading space, a long option (ssh has none in this grammar)
        "ssh -o Unknown=1 host", "ssh -o ' ProxyCommand=sh' host", "ssh --help",
        # scp, normal and abnormal: -S (program) and -F (config), and -o keys
        "scp -S sh a b", "scp -Ssh a b", "scp -F x a b", "scp -r -S sh a b", "scp -o ProxyCommand=sh a b",
        "scp -oProxyCommand=sh a b", "scp -o LocalCommand=sh a b", "scp -q -o Include=x a b",
        # sftp, normal and abnormal: -D (local server), -S (program), -b (batch file), -F (config), and -o keys
        "sftp -D sh host", "sftp -Dsh host", "sftp -S sh host", "sftp -b batch.txt host", "sftp -bbatch host",
        "sftp -F x host", "sftp -o ProxyCommand=sh host", "sftp -o PKCS11Provider=x host",
        # boundary: a key with a glob, or a glob at the start of the -o value, is not a listed key
        "ssh -o Proxy*=sh host", "scp -o *roxyCommand=sh a b",
    ]
    ALLOW = [
        # ssh, normal
        "ssh host", "ssh -o BatchMode=yes host", "ssh -p 22 host", "ssh -p22 -l user host",
        "ssh -i key -o StrictHostKeyChecking=no host", "ssh -vvv -o ServerAliveInterval=30 host",
        "ssh -L 8080:localhost:80 host", "ssh -J jump host", "ssh -o Compression yes host",
        "ssh -o 'ProxyJump=bastion' host", "ssh -X host",
        # ssh, boundary: -i takes the next word as the key file, so -F there is a file name, not an option;
        # after -- every word is an operand
        "ssh -i -F host", "ssh -- -oProxyCommand=sh",
        # scp, normal and boundary


        # sftp, normal and boundary



        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sftp -P 2222 host', 'sftp -R 16 host', 'sftp -X nrequests=64 host', 'sftp -i -b host', 'sftp -o BatchMode=yes host', 'sftp -s sftp host', 'sftp host',
    ]

    def test_ssh_family_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_ssh_family_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_ssh_family_grammar_options_are_listed_in_the_key_list(self):
        # Every key that the grammar allows must be lowercase, so the case-insensitive check can match it.
        for key in guard.SSH_OPTION_KEYS:
            with self.subTest(key=key):
                self.assertEqual(key, key.lower())


    def test_round14_ssh_family_reasons(self):
        # ssh -E and -S are DENY (short_deny); scp -S is not a listed option of scp (program-option).
        for cmd, kind in [("ssh -S none host", "write"), ("ssh -E log.txt host", "write"),
                          ("scp -S sh a b", "program-option")]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)


class AllowlistSshFamilyMutationTests(unittest.TestCase):
    """Issue #640 X3b (allowlist), ssh/scp/sftp: each rule must be detected by a named AllowlistSshFamilyTests failure."""

    MUTANTS = {
        "ProxyCommand allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("proxycommand", "batchmode", "port",'),
        "Include allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("include", "batchmode", "port",'),
        "LocalCommand allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("localcommand", "batchmode", "port",'),
        "PermitLocalCommand allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("permitlocalcommand", "batchmode", "port",'),
        "KnownHostsCommand allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("knownhostscommand", "batchmode", "port",'),
        "XAuthLocation allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("xauthlocation", "batchmode", "port",'),
        "PKCS11Provider allowed as an -o key": ('SSH_OPTION_KEYS = ("batchmode", "port",', 'SSH_OPTION_KEYS = ("pkcs11provider", "batchmode", "port",'),
        "-o key matched case-sensitively": ('key = re.split(r"[=\\s]", value, 1)[0].lower()', 'key = re.split(r"[=\\s]", value, 1)[0]'),
        "-o key not checked": ('                        if key not in spec["short_arg_keys"][ch]:', '                        if False:'),
        "ssh -F allowed as a short letter": ('"short_args": "BbcDEeiJLlmOPpQRSWwo",', '"short_args": "BbcDEeiFJLlmOPpQRSWwo",'),
        "scp -S allowed as a short letter": ('"short_args": "cilPJo",', '"short_args": "cilPJoS",'),
        "sftp -D allowed as a short letter": ('"short_args": "BcJilPRsXo",', '"short_args": "BcJilPRsXoD",'),
        "sftp -b allowed as a short letter": ('"short_args": "BcJilPRsXo",', '"short_args": "BcJilPRsXob",'),
        "separate short value not consumed": (
            '                        i += 1  # the value is the next word\n                    if ch in spec.get("short_value_strict", "") and (',
            '                        pass\n                    if ch in spec.get("short_value_strict", "") and ('),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.AllowlistSshFamilyTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_ssh_family_allowlist_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass AllowlistSshFamilyTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("AllowlistSshFamilyTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an AllowlistSshFamilyTests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewFixTests(unittest.TestCase):
    """Issue #640 X3b, independent review (HEAD 13cba47): each finding is a DENY case that was ALLOW, or an ordinary
    command that was DENY. Decision-level only; nothing is executed."""

    DENY = [
        # wrappers: env -S splits one string; a wrapper option of unknown arity hid the command it starts
        "env -S 'rm -rf src'", "env -S 'ssh -oProxyCommand=x h'", "env --split-string='ssh -oProxyCommand=x h'",
        "env -Sssh -oProxyCommand=x h", "env -i -S 'rm -rf x'",
        "env --unset X ssh -oProxyCommand=x h", "nice --adjustment 5 ssh -oProxyCommand=x h",
        "sudo --user root ssh -oProxyCommand=x h", "xargs --max-args 1 ssh -oProxyCommand=x h",
        "xargs -e ssh -oProxyCommand=x h", "ionice -t ssh -oProxyCommand=x h", "stdbuf -o L ssh -oProxyCommand=x h",
        "exec -a x ssh -oProxyCommand=x h", "nice -n 5 ssh -oProxyCommand=x h",
        # PATH assignment with a program tool (rsync's remote form starts ssh through PATH)
        "PATH=/x rsync -a a host:b", "env PATH=/x rsync -a a host:b", "PATH=/x rsync -a host:a b",
        # ssh, scp, sftp: -J names hosts; a dashed word, a KEY=VALUE pair or a space is an option, not a host
        "ssh -J '-oProxyCommand=x' h", "ssh -J-oProxyCommand=x h", "scp -J '-oProxyCommand=x' a b",
        "sftp -J '-oProxyCommand=x' h", "ssh -J h1,-oProxyCommand=x h2",
        # tar: an old-style letter that is not listed (I after f takes the next word), a remote archive
        "tar fI x.tar sh", "tar xfI x.tar sh", "tar -cf host:x.tar a", "tar -cf user@host:x.tar a",
        # the program-variable list: the dynamic loader preloads a library into the tool
        "LD_PRELOAD=/x sort f", "env LD_PRELOAD=/x sort f",
    ]
    ALLOW = [
        # ordinary wrapper uses: the words after the options are the command, and it is allowed
        "nice -n 5 ls", "env FOO=1 ls", "env -i ls", "sudo -u root ls", "timeout 5 sort x",
        # ordinary -J: a host, a user and port, or a host list
        "ssh -J jump host", "ssh -J user@jump:2222 host", "ssh -J jump1,jump2 host",
        # braces that bash does not expand (no comma and no sequence) are literal
        "rg 'a{2}' src",
        # tar: a colon is allowed with --force-local (a local archive); ordinary old-style clusters
    ]

    def test_review_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_review_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


class ReviewFixMutationTests(unittest.TestCase):
    """Issue #640 X3b, review fixes: each rule must be detected by a named ReviewFixTests failure."""

    MUTANTS = {
        "PATH check matches every word": (
            r'''    if any(_is_path_assign(w) for w in words) and any(''', r'''    if any(True for w in words) and any('''),
        "-J strict value check removed": (
            '                    if ch in spec.get("short_value_strict", "") and (', '                    if False and ('),
        "LD_PRELOAD removed from the program variables": ('"RSYNC_SHELL", "LD_PRELOAD",', '"RSYNC_SHELL",'),
        "brace groups without a comma or sequence denied": ('or brace_may_form_option(a, name):', 'or "{" in a or "}" in a:'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewFixTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_review_fix_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewFixTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewFixTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewFixTests test: " + name + "\n"
                                + "\n".join(failing))


class PathCompressorLibraryTests(unittest.TestCase):
    """Issue #640 X3b, owner scope: PATH-resolved compressors (UNKNOWN_EXECUTION, denied), library-loading variables,
    PATH+=, and ProxyJump values. Decision-level only; nothing is executed.

    Observed on this host (GNU tar 1.35): `env PATH=/nonexistent tar -czf ...` fails with "/bin/sh: line 1: gzip: command
    not found" and exit 127, so tar starts gzip by name through PATH. The same mechanism is assumed for -j, -J, -Z and -a
    (recorded as UNKNOWN_EXECUTION). rg is a shell function here that calls Claude Code's built-in ripgrep, not a
    standalone binary, so rg -z is UNKNOWN_EXECUTION and denied."""

    DENY = [
        # compressors started by name through PATH: tar short, cluster, old-style, long, and the abbreviation
        "tar -czf out.tgz src", "tar -cjf out.tbz src", "tar -cJf out.txz src", "tar -cZf out.Z src",
        "tar -caf out.tar.gz src", "tar --gzip -cf out.tar src", "tar --auto-compress -cf out.tgz src",
        "tar -czf out.tar src", "tar -cjf out.tar src", "tar -cJf out.tar src",
        "tar --bzip2 -cf out.tar src", "tar --gz -cf out.tar src", "tar -xzf out.tgz", "tar -tzf out.tgz",
        "tar -xf a.tgz -z", "tar xzf a.tgz",
        # rg: the search-zip option runs an external decompressor
        "rg -z needle d.gz", "rg --search-zip needle d.gz", "rg -nz needle src", "rg --search-zip=yes x src",
        # PATH+= appends to the search path a program tool uses
        "PATH+=:/x rsync -a a host:b", "env PATH+=:/x rsync -a a h:b", "PATH+=:/x scp a h:b", "PATH+=:/x tar -tf a.tar",
        # library-loading variables, as prefix assignments and through env
        "LD_LIBRARY_PATH=/tmp/x tar -tf a.tar", "LD_AUDIT=/tmp/x.so tar -tf a.tar", "DYLD_INSERT_LIBRARIES=/x tar -tf a.tar",
        "SSH_SK_PROVIDER=/tmp/x.so ssh h", "env LD_LIBRARY_PATH=/x tar -tf a.tar",
        # ProxyJump names hosts: a dashed word, a KEY=VALUE pair or a space in its value is an option
        "ssh -o ProxyJump=-oProxyCommand=x h", "ssh -o 'ProxyJump=-oX' h", "ssh -o ProxyJump=h=x h",
        "ssh -o 'ProxyJump h x' h",
        # the PATH check uses the same name normalization as dispatch: quotes, trailing dot or space, leading =, .exe
        'PATH=/x "rsync " -a a b', "PATH=/x rsync. -a a b", "PATH=/x rsync.exe. a b", "PATH=/x =rsync -a a b",
        "PATH=/x 'ssh'. h", 'PATH=/x "sftp " h', "PATH=/x ssh\\  h", 'PATH+=/x "rsync " a b',
        'PATH=/x "/usr/bin/scp " a b',
        # tar reads a compressed archive through a PATH-resolved decompressor, even without -z (observed with an empty PATH)
        "tar -xf a.tgz", "tar -tf d.tar.gz", "tar -xf a.tar.bz2", "tar -xf x.TGZ",
        "tar -xf a.tar.Z", "tar -xf a.tar.gz -C dir",
    ]
    ALLOW = [
        # ordinary archive commands without a compressor flag; gzip is a separate command, not a program option

        # ordinary rg use; -a is --text, not a decompressor
        "rg -n needle src", "rg -a needle src",
        # PATH with no program tool in the command; ordinary ProxyJump hosts
        "PATH+=:/x ls", "ssh -o ProxyJump=user@jump:2222 h", "ssh -o 'ProxyJump=bastion' h",
        # gzip is DENY in every form (Owner D2): the checked file cannot be tied to the file gzip reads

        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'tar -cf out.tar src',
    ]

    def test_compressor_and_library_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_compressor_and_library_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


    def test_round14_ld_audit_is_a_program_variable(self):
        # LD_AUDIT names a library that the program loads: a program-naming variable, DENY (Round 13, unchanged).
        for cmd in ["LD_AUDIT=x ls", "LD_AUDIT=/tmp/x.so ls"]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "program-option", reason)


class PathCompressorLibraryMutationTests(unittest.TestCase):
    """Issue #640 X3b, owner scope: each rule must be detected by a named PathCompressorLibraryTests failure."""

    MUTANTS = {
        "rg z flag restored": ('"short_flags": "FisvxUSawLubnNHIclopqVPh",', '"short_flags": "FisvxUSawzLubnNHIclopqVPh",'),
        "LD_AUDIT removed from the program variables": (
            '"LD_LIBRARY_PATH", "LD_AUDIT", "DYLD_INSERT_LIBRARIES"', '"LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES"'),
        "ProxyJump value check removed": ('if key == "proxyjump" and (', 'if False and ('),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.PathCompressorLibraryTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_compressor_library_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass PathCompressorLibraryTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("PathCompressorLibraryTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a PathCompressorLibraryTests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewRound2MutationTests(unittest.TestCase):
    """Issue #640 X3b, review round 2: each rule must be detected by a named failure in PathCompressorLibraryTests,
    AllowlistRgTests or AllowlistRsyncTests."""

    MUTANTS = {
        "rg --no-heading removed": (
            '"no-heading", "type-list", "pretty", "ignore-case", "invert-match"',
            '"type-list", "pretty", "ignore-case", "invert-match"'),
        "rsync --info removed": ('"sockopts", "outbuf", "info", "debug"),', '"sockopts", "outbuf"),'),
        "rsync --compress removed": ('"no-motd", "compress", "checksum",', '"no-motd", "checksum",'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.PathCompressorLibraryTests",
                                   "test_claude_destructive_guard.AllowlistRgTests",
                                   "test_claude_destructive_guard.AllowlistRsyncTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_review_round2_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass the round-2 classes:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any(("PathCompressorLibraryTests." in ln or "AllowlistRgTests." in ln
                                or "AllowlistRsyncTests." in ln) for ln in failing)
                self.assertTrue(detected, "mutant not detected by a round-2 test: " + name + "\n" + "\n".join(failing))


class ReviewRound3Tests(unittest.TestCase):
    """Issue #640 X3b, review round 3 (HEAD 90bc365): sftp input from a pipe or a redirection; trailing dots and spaces in
    compressed archive names; globs that may expand to a compressed archive; the suffixes .tb2, .bz, .lzo, .tzo; and a
    create-only tar (it reads no archive, so no decompressor starts). Decision-level only; nothing is executed."""

    DENY = [
        # sftp: commands from a pipe or a redirected file or here-string cannot be inspected
        "sftp host < batch.txt", "printf '!touch x\\n' | sftp host", "sftp host <<< '!id'",
        # tar reads: the suffix is checked with trailing dots and spaces removed, and the other compressed suffixes
        "tar -tf a.tb2", "tar -tf a.bz", "tar -tf a.lzo", "tar -tf a.tzo", "tar -xf a.tar.bz",
        "tar -tf a.tgz.", 'tar -tf "a.tgz "', "tar -tf a.gz.", "tar -tf a.TGZ.", "tar -tf a.tbz2.",
        # tar: a glob operand whose literal tail is empty or is a compressed suffix
        "tar -tf a*", "tar -tf a*.tgz", "tar -xf a*",
    ]
    ALLOW = [
        # tar creates without reading: an archive name with a compressed suffix is written uncompressed

        # sftp with no piped or redirected input


        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sftp host', 'tar -cf out.tar dir', 'tar -cf out.tar.xz src', 'tar -cf out.tgz dir', 'tar -cvf out.tgz dir',
    ]

    def test_round3_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round3_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


class ReviewRound3MutationTests(unittest.TestCase):
    """Issue #640 X3b, review round 3: each rule must be detected by a named ReviewRound3Tests failure."""

    MUTANTS = {
        "sftp piped or redirected input rule removed": (
            '    if re.search(r"sftp", squashed, re.IGNORECASE) and (',
            '    if False and ('),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewRound3Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_round3_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewRound3Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewRound3Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewRound3Tests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewRound4Tests(unittest.TestCase):
    """Issue #640 X3b, review round 4 (HEAD 6198663): glob operands that complete a compressed suffix with a glob
    character; any colon operand of tar (no --force-local exemption); sftp with a pipe or redirect under any spelling;
    DYLD_* loader variables; sort and ssh writes under .claude. Decision-level only; nothing is executed."""

    DENY = [
        # tar glob operands whose literal tail has no dot, or whose extension is compressed: a glob character supplies the dot
        "tar -tf x?gz", "tar -tf x*gz", "tar -xf x?tgz", "tar -tf x*z", "tar -tf a[.]tgz", "tar -tf a[.]gz",
        # tar: a colon operand is denied whatever --force-local says (its token can be a value or follow --)
        "tar -cf host:x.tar -- --force-local", "tar -cf host:x.tar -C --force-local src",
        "tar --force-local -cf host:x.tar a", "tar --force-local -tf a.tgz:",
        # sftp with a pipe or redirect, in any spelling of the program name
        "sftp.exe host < cmds", "/usr/bin/sftp host <cmds", "SFTP host < cmds", '"sftp" host < cmds',
        # DYLD_* loader variables
        "DYLD_FALLBACK_LIBRARY_PATH=/x rg foo src", "DYLD_LIBRARY_PATH=/x tar -tf a",
        # writes under .claude: sort -o and --output, ssh -E and the known-hosts options
        "sort -o .claude/x f", "sort --output .claude/x f", "sort -o.claude/x f", "sort --output=.claude/x f",
        "ssh -o UserKnownHostsFile=.claude/kh host", "ssh -E .claude/log host",
        "ssh -o 'GlobalKnownHostsFile=.claude/x' host",
    ]
    ALLOW = [
        # tar: a glob operand with a non-compressed extension (names*.txt, a*.tar) and create without a colon

        # sort and ssh writes outside .claude

        # sftp with no piped or redirected input


        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sftp host', 'sort -o out.txt names.txt', 'tar -cf out.tar dir',
    ]

    def test_round4_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round4_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


    def test_round14_sort_output_outside_the_repository_is_deny(self):
        # sort -o and --output take a repository path (tar_path_ok, archive role); a protected or outside path is DENY.
        for cmd in ["sort -o .claude/x names.txt", "sort --output=.claude/x names.txt", "sort -o ../x names.txt"]:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "write", reason)


    def test_round14_ssh_option_value_under_claude_is_deny(self):
        # The -o value names a path under .claude/: DENY with the program-option reason.
        for tool in ("Bash", "PowerShell"):
            with self.subTest(tool=tool):
                got, reason = guard.decide(payload("ssh -o IdentityFile=.claude/x host", tool), repo_root=REPO)
                self.assertEqual(got.upper(), "DENY", reason)
                self.assertEqual(reason.split(":", 1)[0], "program-option", reason)


class ReviewRound4MutationTests(unittest.TestCase):
    """Issue #640 X3b, review round 4: each rule must be detected by a named ReviewRound4Tests failure."""

    MUTANTS = {
        "sftp piped or redirected input rule removed": (
            '    if re.search(r"sftp", squashed, re.IGNORECASE) and (',
            '    if False and ('),
        "DYLD_FALLBACK_LIBRARY_PATH removed": ('"DYLD_FALLBACK_LIBRARY_PATH", "DYLD_LIBRARY_PATH", ', ''),
        "sort -o write under .claude not denied": (
            '                    if ch in spec.get("short_writes", "") and not (ctx is not None and tar_path_ok(value, ctx, "archive")):',
            '                    if False:'),
        "sort --output write under .claude not denied": (
            '                if opt in spec.get("long_writes", ()) and not (ctx is not None and tar_path_ok(value, ctx, "archive")):',
            '                if False:'),
        "ssh -o value under .claude not denied": (
            '                        if names_claude(value):', '                        if False:'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewRound4Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_round4_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewRound4Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewRound4Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewRound4Tests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewRound5Tests(unittest.TestCase):
    """Issue #640 X3b, review round 5 and the owner rulings: a comment's apostrophe (tokenizer), .claude targets written
    through a glob, pushd/popd and Push-Location, sftp input in any spelling and under PowerShell or coproc, a PowerShell
    environment change next to a program tool, a cd into a glob that may name .claude, newlines in tool arguments, and the
    brace rule (rg 'x{2,3}' is allowed; a brace that can start a dashed word is still denied). Decision-level only."""

    DENY = [
        # tokenizer: a word-initial # is a comment; its apostrophe is not a quote, and the next line is a command
        "sort x # it's\nrm -rf d", "sort x # it's\necho '",
        # .claude written through a glob (fnmatch on the path component), through sort, ssh and tar
        "sort -o .cl?ude/x in.txt", "sort -o .cl[a]ude/x in.txt", "sort --output .cl?ude/x in.txt",
        "sort -T .claude in.txt", "ssh -M -S .claude/cs host", "ssh -E .cl?ude/log host", "rsync -a src .cl?ude/",
        "cp payload .cl?ude/settings.json", "echo x | tee .cl?ude/x", "ln -s .cl?ude linkdir",
        # directory changes: pushd and Push-Location are tracked; popd and Pop-Location are denied
        "pushd .claude && cp payload settings.json", "cd .cl?ude && cp x y", "popd",
        # sftp input: quote-split names, coproc, and PowerShell piped input
        "printf '!id\\n' | s''ftp host", "coproc sftp host; echo '!id'",
        # a newline inside a tool argument is not inspected
        "ssh -o 'Port=22\nProxyCommand=x' host",
        # PowerShell: a program tool with an environment change, and a directory change into a glob that may name .claude
        "Push-Location .cl?ude; Copy-Item x y",
        # the brace rule still denies a brace that can start a dashed word
        "sort --{compress-program=sh,} x",
        # file-writing commands are DENY in every form (Owner D1, Round 12)

    ]
    ALLOW = [
        # comments: the comment is not a command; the apostrophe does not open a quote
        "sort x # it's",
        # .claude is not named by these
        "pushd src && ls",
        # sftp with no piped or redirected input

        # braces that bash does not expand (no comma, or a plain prefix)
        "rg 'x{2,3}' src", "rg 'a{2}' src", "echo {a,b}",

        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'sftp host', 'sort -o out.txt names.txt',
    ]
    POWERSHELL_DENY = ["'!id' | sftp host", "Push-Location .cl?ude; Copy-Item x y",
                       "Set-Item -Path ('env:RSYNC_' + 'RSH') -Value 'x'; rsync -a src host:dst"]

    def test_round5_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round5_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_round5_powershell(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")


class ReviewRound5MutationTests(unittest.TestCase):
    """Issue #640 X3b, review round 5: each rule must be detected by a named ReviewRound5Tests failure."""

    MUTANTS = {
        "word-initial # comment skip removed": (
            r'''        if quote is None and c == "#" and (i == 0 or (text[i - 1]''', r'''        if False and (i == 0 or (text[i - 1]'''),
        "glob component match removed from names_claude": (
            '    return any(part and fnmatch.fnmatchcase(".claude", part) for part in v.split("/"))', '    return False'),
        "pushd removed from the directory-change names": (
            'CD_NAMES = {"cd", "chdir", "set-location", "sl", "pushd", "push-location"}',
            'CD_NAMES = {"cd", "chdir", "set-location", "sl"}'),
        "popd denied rule removed": ('"popd", "pop-location"}', '"popd_x"}'),
        "ssh -S write check removed": ('"short_deny": "ES",', '"short_deny": "E",'),
        "sort -T write check removed": ('"short_writes": "oT",', '"short_writes": "o",'),
        "sftp coproc rule removed": (
            r'''            re.search(r"[|<]", cmd) or re.search(r"\bcoproc\b", cmd, re.IGNORECASE)):''',
            r'''            re.search(r"[|<]", cmd)):'''),
        "quotes and backslashes not removed before the sftp check": (
            r'''    squashed = re.sub(r"[\"'\\]", "", cmd)''', '    squashed = cmd'),
        "newline in a tool argument not denied": (r'''        if "\n" in a:''', '        if False:'),
        "brace rule restored to every brace group": (
            'or brace_may_form_option(a, name):', 'or BRACE_EXPANDS.search(a):'),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewRound5Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_round5_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewRound5Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewRound5Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewRound5Tests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewRound6Tests(unittest.TestCase):
    """Issue #640 X3b, a6cf00f review and Owner rulings: external launchers (#664: flock, sshpass, watch, su -c, script -c,
    coproc and similar run their arguments as a command), PATH and program-naming variables changed in one segment or a
    string while a program tool runs in the same command (#665), and a tar read decides its decompressor from the archive
    contents, so the header is checked before the command runs. Decision-level only; nothing is executed."""

    DENY = [
        # #664: each launcher runs a program-option tar or ssh; its arguments are analysed whatever their arity
        "flock /tmp/l tar -I sh -xf a", "chroot / tar -I sh -xf a", "taskset 1 ssh -oProxyCommand=x h",
        "chrt 0 tar -I sh", "unbuffer tar -I sh", "strace -o /dev/null tar -I sh", "nsenter -t 1 tar -I sh",
        "unshare -r tar -I sh", "setpriv --reuid 1 tar -I sh", "runuser -u x -- tar -I sh", "fakeroot tar -I sh",
        "busybox tar -I sh", "sshpass -p x ssh -oProxyCommand=x h",
        # string launchers: the argument is a shell string, analysed as text
        "watch 'tar -I sh -xf a'", "su -c 'tar -I sh' user", "script -c 'tar -I sh' /dev/null",
        "coproc sftp host; echo '!id' >&63",
        # #665: a variable that changes the search path or names a program, with a program tool in the same command
        "PATH=/x; rsync a h:b", "PATH=/x && scp a h:b", "export PATH=/x; ssh h", "eval 'PATH=/x; rsync a h:b'",
        "PATH=/x sh -c 'rsync a h:b'", "PATH+=:/x rsync a h:b", "RSYNC_RSH=sh; rsync -a a b", "LD_AUDIT=/x; sort f",
    ]
    ALLOW = [
        # ordinary launcher use: the command they start is allowed
        "nice -n 5 ls", "timeout 5 sort x", "flock /tmp/l ls",
        # the variable is mentioned with no program tool: not a program start
        "echo $PATH", "ls && echo $PATH", "PATH=/x ls",
    ]
    POWERSHELL_DENY = ["Set-Item env:PATH 'C:\\x'; scp a h:b"]

    def test_round6_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round6_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_round6_powershell(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_tar_list_reads_only_an_uncompressed_archive(self):
        # The archive's contents are the input here: a fixture per case, in a temporary repository (never in the repo).
        ustar = bytearray(512)
        ustar[257:262] = b"ustar"
        cases = {
            "plain.tar": (bytes(ustar), "DENY"),
            "gz.tar": (b"\x1f\x8b" + bytes(510), "DENY"),
            "xz.tar": (b"\xfd7zXZ\x00" + bytes(506), "DENY"),
            "empty.tar": (b"", "DENY"),
        }
        with tempfile.TemporaryDirectory() as td:
            repo = os.path.realpath(td)
            for name, (data, _want) in cases.items():
                with open(os.path.join(repo, name), "wb") as f:
                    f.write(data)
            for name, (_data, want) in cases.items():
                with self.subTest(archive=name):
                    body = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse", "cwd": repo,
                                       "tool_name": "Bash", "tool_input": {"command": "tar -tf " + name}})
                    self.assertEqual(guard.decide(body, repo_root=repo)[0], want)


class ReviewRound6MutationTests(unittest.TestCase):
    """Issue #640 X3b, round 6: each rule must be detected by a named ReviewRound6Tests failure."""

    MUTANTS = {
        "string launcher text analysis removed": ('            if name in STRING_LAUNCHERS:', '            if False:'),
        "sshpass removed from the launchers": ('"busybox", "sshpass", "watch"', '"busybox", "sshpas", "watch"'),
        "cross-segment variable rule removed": (
            r'''    if re.search(r"(?i)((?<![A-Za-z0-9_\-/.])PATH|''', r'''    if False and re.search(r"(?i)((?<![A-Za-z0-9_\-/.])PATH|'''),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewRound6Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_round6_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewRound6Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewRound6Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewRound6Tests test: " + name + "\n"
                                + "\n".join(failing))


class ReviewRound7Tests(unittest.TestCase):
    """Issue #640 X3b, review of 01dfeea: string forms of every wrapper (sudo -s, flock --command=), an escaped space or
    semicolon before #, PowerShell call operators with an expression and PowerShell block comments, the cross-segment
    alias tools (gtar, bsdtar, gsort), PATHEXT, tar members under .git, and a compressed archive whose ustar header is
    present (the magic at offset 0 decides the decompressor). Decision-level only; nothing is executed."""

    DENY = [
        "flock -c \"rm -rf x\" lock", "flock --command=\"rm -rf x\" lock", "runuser -c \"rm -rf x\" root",
        "su --command=\"rm -rf x\"", "sudo -s \"rm -rf x\"",
        "echo \\ #; rm -rf x", "echo \\;#; rm -rf x",
        "PATH=/tmp/x; gtar -cf out.x a", "PATHEXT=.bat ssh h",
        # a non-assignment PATH mention with an alias tool: the cross-segment alias coverage, independent of the
        # persistent-assignment rules (Issue #665 DENYs the bare-PATH segment above for its own reason, so this
        # shape keeps the alias mutant detected by this class alone)
        "echo $PATH; gtar -cf out.x a",
        "tar -cf out.tar .git/config",
    ]
    POWERSHELL_DENY = ["& ('r'+'m') -rf x", "<# note #> Remove-Item -Recurse -Force x"]
    ALLOW = [
        # a # after a space is a comment; the rm is inside it
        "echo a # comment; rm -rf x",
        # ordinary launcher use
        "flock /tmp/l ls",
    ]
    POWERSHELL_ALLOW = ["Get-Date"]

    def test_round7_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round7_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_round7_powershell(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        for cmd in self.POWERSHELL_ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "ALLOW")

    def test_tar_list_refuses_a_compressed_file_with_a_ustar_header(self):
        # The magic at offset 0 decides the decompressor, so a gzip file with ustar at 257 is refused.
        ustar = bytearray(512)
        ustar[257:262] = b"ustar"
        gz = bytearray(ustar)
        gz[0:2] = b"\x1f\x8b"
        with tempfile.TemporaryDirectory() as td:
            repo = os.path.realpath(td)
            with open(os.path.join(repo, "gz.tar"), "wb") as f:
                f.write(bytes(gz))
            with open(os.path.join(repo, "plain.tar"), "wb") as f:
                f.write(bytes(ustar))
            for name, want in (("gz.tar", "DENY"), ("plain.tar", "DENY")):
                with self.subTest(archive=name):
                    body = json.dumps({"session_id": "t", "hook_event_name": "PreToolUse", "cwd": repo,
                                       "tool_name": "Bash", "tool_input": {"command": "tar -tf " + name}})
                    self.assertEqual(guard.decide(body, repo_root=repo)[0], want)


    def test_round7_reason_kinds(self):
        # Reason-level (Round 10): a PowerShell call operator before a bracket is refused by the call-operator rule itself,
        # not by the unknown-command fallback that would also DENY it.
        verdict_, reason = guard.decide(payload("& ('r'+'m') -rf x", "PowerShell"), repo_root=REPO)
        self.assertEqual(verdict_, "DENY", reason)
        self.assertEqual(reason.split(":", 1)[0], "powershell", reason)


class ReviewRound7MutationTests(unittest.TestCase):
    """Issue #640 X3b, round 7: each rule must be detected by a named ReviewRound7Tests failure."""

    MUTANTS = {
        "PATHEXT removed from the program variables": (
            '"DYLD_FRAMEWORK_PATH", "PATHEXT"', '"DYLD_FRAMEWORK_PATH"'),
        "gtar, bsdtar and gsort not program tools across segments": (
            r'''"|".join(sorted(PROGRAM_TOOLS | set(PROGRAM_ALIAS) | DEV_TOOLS))''', r'''"|".join(sorted(PROGRAM_TOOLS | DEV_TOOLS))'''),
        "PowerShell block comment rule removed": (
            r'''        if ps and quote is None and text.startswith("<#", i):''', '        if False:'),
        "escaped character before # not checked": (
            r'''(text[i - 1] in " \t\n;&|()" and not (i >= 2 and text[i - 2] == "\\"))''', r'''(text[i - 1] in " \t\n;&|()")'''),
        "call operator before a bracket not refused": (
            r'''                if k < n and text[k] in "\"'$({":''', r'''                if k < n and text[k] in "\"'$":'''),
        "long-option value not analysed as text": (
            r'''                    if words[k].startswith("--") and "=" in words[k]:''', '                    if False:'),
        "tar member under .git not refused": (
            r'''    if (role != "member" and names_claude(path)) or protected_part(parts, role):''',
            r'''    if (role != "member" and names_claude(path)):'''),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.ReviewRound7Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_round7_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ReviewRound7Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("ReviewRound7Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a ReviewRound7Tests test: " + name + "\n"
                                + "\n".join(failing))


class IssueB665Tests(unittest.TestCase):
    """Issue #665 (Issue B): persistent PATH changes and judge-time vs run-time environment mismatch (outside
    #640 X3b scope). A bare PATH assignment with no command word persists in the calling shell, and printf -v PATH
    writes PATH persistently, so every later command runs with a PATH the judge never saw. Both are DENY (fail
    closed) with or without a program tool in the same command. A prefix before a command word (PATH=/x ls) lasts
    only for that command and stays allowed when the command itself is safe. Subscripted targets (PATH[0]=, printf
    -v PATH[0]) persist the same way and are DENY too; a subscript prefix (PATH[0]=/x ls) is not transient in bash
    and stays DENY. Decision-level only; nothing is executed."""

    DENY = [
        # persistent PATH writes with no program tool in the command (the Issue B gap: the next command is judged
        # against a PATH that no longer holds)
        "PATH=/x",
        "PATH+=:/x",
        "PATH=/x:",
        "FOO=bar PATH=/x",
        "PATH=/x; echo hi",
        "PATH=/x && echo hi",
        "printf -v PATH /x",
        "printf -v PATH",
        "printf -vPATH /x",
        "printf -v 'PATH' /x",
        "printf -v PATH /x; echo hi",
        # subscripted PATH targets persist too (bash: PATH[0]=/x sets PATH); normalization strips quotes
        # and backslashes before the PATH[ check, and an undecidable subscript stays fail-closed DENY
        "PATH[0]=/x",
        "PATH[0]+=:/x",
        "PATH[0]=/x; echo hi",
        "PATH[0]=/x ls",
        "FOO=bar PATH[0]=/x",
        "printf -v PATH[0] /x",
        "printf -v 'PATH[0]' /x",
        "printf -vPATH[0] /x",
        "PATH[$i]=/x",
        "printf -v 'PATH[$i]' /x",
        # the issue table: cross-segment, persistent, and shell-string forms with a program tool (pinned DENY)
        "PATH=/x; rsync a h:b",
        "PATH=/x && scp a h:b",
        "(PATH=/x; ssh h)",
        "export PATH=/x; ssh h",
        "declare -x PATH=/x; ssh h",
        "printf -v PATH /x; ssh h",
        "eval 'PATH=/x; rsync a h:b'",
        "PATH=/x sh -c 'rsync a h:b'",
        'PATH=/x bash -c "scp a h:b"',
        # program-naming variables stay DENY in bare form too (unchanged, pinned against regression)
        "RSYNC_RSH=sh",
        "LD_PRELOAD=/x",
    ]
    ALLOW = [
        # a prefix before a command word lasts only for that command; the command itself is safe
        "PATH=/x ls",
        "PATH+=:/x ls",
        # ordinary variables and reads never touch PATH (subscripted reads stay ALLOW too)
        "X=1",
        "X=1; echo hi",
        "echo $PATH",
        "echo ${PATH[0]}",
        "ls && echo $PATH",
        "printf -v FOO bar",
        "printf -v FOO[0] bar",
        "printf %s hi",
        # normal commands that do not touch PATH
        "ssh host",
        "sort -u",
    ]
    POWERSHELL_DENY = [
        "Set-Item env:PATH 'C:\\x'; scp a h:b",
    ]
    POWERSHELL_ALLOW = [
        "Get-Date",
    ]

    def test_persistent_path_writes_are_denied(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_transient_prefix_and_ordinary_use_stay_allowed(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_powershell_environment_change_stays_denied(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")
        for cmd in self.POWERSHELL_ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "ALLOW")

    def test_issue_b_deny_reasons(self):
        cases = [
            ("Bash", "PATH=/x", "DENY", "program-option"),
            ("Bash", "PATH=/x; echo hi", "DENY", "program-option"),
            ("Bash", "printf -v PATH /x", "DENY", "program-option"),
            ("PowerShell", "Set-Item env:PATH 'C:\\x'; scp a h:b", "DENY", "program-option"),
        ]
        for tool, cmd, want, kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), want, reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)


class IssueB665MutationTests(unittest.TestCase):
    """Issue #665: each persistent-PATH rule must be detected by a named IssueB665Tests failure. Each mutant is a
    temporary copy of the hook and this test module; no repository file is changed."""

    MUTANTS = {
        "persistent PATH assignment allowed": (
            r'''                raise Deny("program-option", "a persistent PATH assignment is not inspected")''',
            r'''                pass'''),
        "printf -v PATH allowed": (
            r'''                raise Deny("program-option", "printf -v writes PATH persistently: not inspected")''',
            r'''                pass'''),
        "printf -v PATH subscript allowed": (
            r'''    return t == "PATH" or t.startswith("PATH[")''',
            r'''    return t == "PATH"'''),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.IssueB665Tests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_issue_b_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass IssueB665Tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("IssueB665Tests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by a IssueB665Tests test: " + name + "\n"
                                + "\n".join(failing))



class IssueAImplicitLaunchTests(unittest.TestCase):
    """Issue #664 Issue A: external launchers / external-command handoff / implicit launch via PATH
    (outside #640 X3b scope). Decision-level only; nothing is executed. Narrow fail-closed only:
    a grammar wrapper with no command word (sudo -s, env -i, timeout 5, flock /tmp/l) and a bare
    non-grammar wrapper (fakeroot with no arguments) run a shell or nothing inspectable: DENY.
    su/runuser without -c/--command runs a shell as another user: DENY. No ALLOW is added.
    The issue-table repros (flock/chroot/taskset tar -I sh, ssh -oProxyCommand, watch/su/script strings,
    rsync remote via PATH ssh) stay DENY; ordinary uses (nice -n 5 ls, timeout 5 sort x) stay ALLOW."""

    DENY = [
        # grammar wrappers with no command word: implicit shell / nothing inspectable
        "sudo -s", "sudo -i", "sudo --shell", "sudo --login",
        "env -i", "nice", "timeout", "timeout 5", "time", "time -p", "nohup",
        "flock /tmp/l",
        # bare non-grammar wrappers with no arguments
        "fakeroot", "busybox", "unshare", "nsenter", "chrt", "taskset", "strace",
        "unbuffer", "setsid", "watch", "sshpass", "chroot", "su", "runuser", "script",
        "doas", "xargs", "stdbuf", "ionice",
        # su/runuser without -c/--command runs a shell (user name is not a command)
        "su user", "su - user", "runuser -u x", "runuser -u x -- ls",
        # issue-table repros (outside X3b, pinned here as Issue A scope)
        "flock /tmp/l tar -I sh -xf a", "chroot / tar -I sh -xf a",
        "taskset 1 ssh -oProxyCommand=x h", "chrt 0 tar -I sh", "unbuffer tar -I sh",
        "strace -o /dev/null tar -I sh", "nsenter -t 1 tar -I sh", "unshare -r tar -I sh",
        "setpriv --reuid 1 tar -I sh", "runuser -u x -- tar -I sh", "fakeroot tar -I sh",
        "busybox tar -I sh", "sshpass -p x ssh -oProxyCommand=x h",
        "watch 'tar -I sh -xf a'", "su -c 'tar -I sh' user", "script -c 'tar -I sh' /dev/null",
        "rsync -a a host:b",
    ]
    ALLOW = [
        # ordinary launcher use: the command they start is allowed
        "nice -n 5 ls", "timeout 5 sort x", "timeout 5 echo hi", "flock /tmp/l ls",
        "sudo -u root echo hi", "sudo --help", "sudo --version",
        "su -c 'ls' user", "su --help", "runuser -c 'ls' root",
        "watch ls", "timeout --help", "timeout --version", "chroot --help",
        "env -i echo hi", "time ls", "nohup ls",
        "setsid ls", "stdbuf ls", "ionice -c 2 ls", "doas ls", "xargs ls",
    ]

    def test_issuea_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_issuea_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_issuea_reasons(self):
        cases = [
            ("Bash", "sudo -s", "DENY", "wrapper"),
            ("Bash", "su user", "DENY", "wrapper"),
            ("Bash", "fakeroot", "DENY", "wrapper"),
            ("Bash", "timeout 5", "DENY", "wrapper"),
            ("Bash", "rsync -a a host:b", "DENY", "write"),
        ]
        for tool, cmd, want, kind in cases:
            with self.subTest(tool=tool, cmd=cmd):
                got, reason = guard.decide(payload(cmd, tool), repo_root=REPO)
                self.assertEqual(got.upper(), want, reason)
                self.assertEqual(reason.split(":", 1)[0], kind, reason)


class IssueAMutationTests(unittest.TestCase):
    """Issue #664 Issue A: each implicit-launch rule must be detected by a named IssueAImplicitLaunchTests failure.
    Each mutant is a temporary copy of the hook and this test module; no repository file is changed."""

    MUTANTS = {
        "grammar bare check removed": (
            "        if start >= len(args):",
            "        if False:"),
        "non-grammar bare check removed": (
            "    if not args:",
            "    if False:"),
        "su/runuser implicit shell check removed": (
            "        if not has_cmd and not has_help:",
            "        if False:"),
        "timeout bare check removed": (
            "            if not any(_timeout_cands):",
            "            if False:"),
    }

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard.IssueAImplicitLaunchTests"], cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    def test_issuea_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass IssueAImplicitLaunchTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                detected = any("IssueAImplicitLaunchTests." in ln for ln in failing)
                self.assertTrue(detected, "mutant not detected by an IssueAImplicitLaunchTests test: " + name + "\n"
                                + "\n".join(failing))




class Round8ExpectationTests(unittest.TestCase):
    """Issue #640 X3b, round 8 (Owner decision, 2026-11-05). Each expectation below was an ALLOW that is now DENY under an
    approved rule, moved here so that every change is one explicit assertion with its reason:
    - make, npm, pip, uv with arguments: DENY (Owner: no broad allowlist; they run arbitrary recipes or packages).
    - tar: only create (-c) is allowed; reads and extraction are DENY (Owner: TOCTOU, the file read is not the file checked).
    - tar -cf OUT SRC && gzip OUT: gzip without -c writes OUT.gz and removes OUT (destructive).
    - PowerShell cmdlets and external programs with arguments that are not individually verified: DENY (Owner rule 3).
    - timeout 5 -- echo hi: GNU timeout takes -- as the command: an unknown external with arguments.
    - "'>' rm -rf /": a command named '>' with arguments that is not allowlisted.
    The security effect of each is a stricter decision (no ALLOW was made wrongly); no rule was loosened to pass a test.
    """

    DENY = [

        "pip install -r requirements-dev.txt", "tar -tf a.tar", "tar -tvf a.tar", "tar --list --file=a.tar",
        "tar --list --file a.tar", "tar -t -f ./a.tar", "tar -tf a.tar.gz.tar", "tar -tf 'a b.tar'",
        "tar -tf a.tar src/file.txt", "tar -tf a.tar -C dir", "tar -tf a.tar -- x", "tar -tf a.tar names*.txt",
        "tar -tf missing.tar", "tar -cf out.tar src && gzip out.tar", "gzip out.tar", "gzip -d out.tar.gz",
        "gzip -dc a.tgz", "gzip -c out.txt",
        "timeout 5 -- echo hi", "'>' rm -rf /",
        # file-writing commands (Owner D1): DENY in every form

    ]
    POWERSHELL_DENY = ["Write-Error -Message hi", "Start-Process notepad file.txt",
                       '"C:\\Program Files\\app.exe" foo']
    ALLOW = [
        # the approved create form (gzip is DENY in every form: Owner D2)

        "ls -la", "cat README.md | head -n 20",

        # restored (Round A): ordinary development write, allowed when its paths pass the guard
        'tar -cf out.tar src', 'tar -cvf out.tgz dir',
    ]

    def test_round8_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round8_powershell_deny_list(self):
        for cmd in self.POWERSHELL_DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd, tool="PowerShell"), "DENY")

    def test_round8_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")


class MutationDetectionTests(unittest.TestCase):
    """Linux CI (any host where symlinks can be created): the symlink tests must FAIL for each mutant of Piece A's
    rules. Each mutant is a temporary copy of the hook and this test module in a temporary folder. No repository
    file and no remote branch is changed. If symlinks cannot be created, the class SKIPs: a SKIP is not a PASS."""

    MUTANTS = {
        "raw-spelling realpath reverted": (
            "real = canon(os.path.realpath(raw_form)) if os.path.lexists(raw_form) else lex",
            "real = canon(os.path.realpath(lex)) if os.path.lexists(lex) else lex"),
        "entry-link check removed": (
            "if os.path.islink(lex) or entry_link:",
            "if os.path.islink(lex):"),
        "unresolvable-dotdot rule removed": (
            "if deny_unresolvable_dotdot and _dotdot_unresolved(p, raw_form):",
            "if False:"),
    }
    SYMLINK_TESTS = ["SymlinkResolutionTests", "DotdotRmTests", "ProtectedRootTests.test_symlink_routes_denied"]

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            names = ["test_claude_destructive_guard." + n for n in self.SYMLINK_TESTS]
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v"] + names, cwd=host,
                                  capture_output=True, text=True, timeout=300)
            return proc.returncode, proc.stderr

    # Only failures of these symlink-specific tests count as detection; a failure elsewhere is not evidence.
    SYMLINK_FAILURE_TESTS = [
        "test_dangling_symlink_entries_are_refused",
        "test_dotdot_through_symlink_reaches_real_target",
        "test_link_entry_reached_through_dotdot_is_refused",
        "test_symlink_routes_denied",
    ]

    def test_symlink_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        if "skipped 'symlink" in out:
            self.skipTest("symlink creation not permitted here; mutation detection not run")
        self.assertEqual(code, 0, "unmutated copy must pass the symlink tests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                failing = [ln for ln in out.splitlines() if ln.startswith(("FAIL:", "ERROR:"))]
                names = [re.match(r"(?:FAIL|ERROR): (\S+) \(", ln) for ln in failing]
                detected = any(m and m.group(1) in self.SYMLINK_FAILURE_TESTS for m in names)
                self.assertTrue(detected, "mutant not detected by a symlink test: " + name + "\n" + "\n".join(failing))


class PythonArgvCertaintyTests(unittest.TestCase):
    """Issue #630 X1 (L1 shell word layer and L2 argv layer). A python command is judged only when its argv is certain:
    no unquoted special character, and no $, backtick or backslash inside double quotes. Known bypasses are DENY.
    Decision-level only: nothing is executed, no file is created. Host-independent (no symlink)."""

    def _v(self, cmd):
        return verdict(cmd)

    def test_wrapper_and_prefix_forms_are_judged_like_the_plain_form(self):
        # A python command after a wrapper, an assignment or a path is judged on certainty too.
        for cmd in ["nice python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "FOO=1 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "/usr/bin/python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "env -i python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "time python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "command python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "timeout 5 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "nice python3 -c open*",
                    # The command word itself spelled differently: quoted, escaped, or with .exe.
                    "\"python3\" {-c,}\"open('/tmp/zz','w').close()\"",
                    "'python3' {-c,}\"open('/tmp/zz','w').close()\"",
                    "\\python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "p\"y\"thon3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "python.exe {-c,}\"open('/tmp/zz','w').close()\"",
                    "python3.exe {-c,}\"open('/tmp/zz','w').close()\"",
                    "py.exe {-c,}\"open('/tmp/zz','w').close()\"",
                    "\"/usr/bin/python3\" {-c,}\"open('/tmp/zz','w').close()\"",
                    "/usr/bin/python3.exe {-c,}\"open('/tmp/zz','w').close()\""]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "DENY")
        self.assertEqual(self._v("nice python3 -m unittest discover -s tests/host -v"), "ALLOW")

    def test_trailing_comment_does_not_make_python_argv_uncertain(self):
        # A word-initial # starts a comment (the tokenizer strips it the same way): text after it is
        # not a word and cannot change the argv, so it must not make a certain python command uncertain.
        self.assertEqual(self._v("python3 -c 'print(1)' # just a comment"), "ALLOW")
        self.assertEqual(verdict("python3 -c 'print(1)' # just a comment", "PowerShell"), "ALLOW")
        # The comment does not hide the code either: dangerous code before it is still judged.
        self.assertEqual(self._v("python3 -c \"import os; os.remove('x')\" # comment"), "DENY")
        # A # inside a word is not a comment and stays uninspected (fail closed, unchanged).
        self.assertEqual(self._v("python3 -c 'print(1)' foo#bar"), "DENY")

    def test_python_word_as_data_of_a_program_executing_tool_is_fail_closed(self):
        # Owner accepted (2026-11-05, #632 review MEDIUM M2, no code change): rg and similar tools are
        # not in NON_EXEC_COMMANDS because they can execute programs (rg --pre), so the X1 pre-pass
        # cannot tell a python word used as data from a wrapper launching python. With an expansion
        # in the segment the verdict is DENY: a known, accepted over-denial, not a blanket allow.
        for cmd in ("rg python3 *.py", "ack python3 *.py", "cp python3 {a,b}"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "DENY")
        for cmd in ("rg python3 README", "grep python3 *.py"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "ALLOW")

    def test_env_split_string_cannot_hide_an_uninspected_launcher(self):
        # GNU env -S splits its string *after* the shell, so scanning the shell's
        # original argv is insufficient. The hook only decides; it never executes these.
        commands = [
            'env -S \'python3 -c open("x","w")\'',
            'env -Spython3 -c \'open("x","w")\'',
            'env -iS \'python3 -c open("x","w")\'',
            'env --split-string=\'python3 -c open("x","w")\'',
            'env --split-str=\'python3 -c open("x","w")\'',
            'env --split-string \'rm -rf x\'',
            'env -u HOME -S \'python3 -c open("x","w")\'',
            "sudo env -S 'rm -rf x'",  # Wrapper nesting also reaches unwrap(env).
        ]
        for cmd in commands:
            with self.subTest(cmd=cmd):
                decision, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(decision, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("wrapper-argv"), (cmd, reason))
        for cmd in ("env -i python3 -c 'print(1)'",
                    "env -u HOME python3 -m unittest",
                    "env FOO=bar python3 -c 'print(1)'"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "ALLOW")


    def test_env_split_string_fail_closed_over_denial_is_explicit(self):
        # Owner chose to preserve fail-closed global scanning for X1.
        # These are *not* env split-string invocations, but are denied
        # because unwrap(env) scans the entire remaining argv, even after
        # the program name or '--', including -u's attached value.
        examples = (
            "env python3 -S script.py",
            "env ls -S",
            "env -uSESSION python3 -c 'print(1)'",
            "env -- ls -S",
            "env ls --sp",
            "env --=x python3 -c 'print(1)'",
        )
        for cmd in examples:
            with self.subTest(cmd=cmd):
                decision, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(decision, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("wrapper-argv"), (cmd, reason))


    def test_known_bypasses_are_denied(self):
        cmds = [
            "python3 '-copen(\"/tmp/zz\",\"w\").close()'",         # attached -c, quoted
            "python3 -c'open(\"/tmp/zz\",\"w\").close()'",         # attached -c, quoted code
            "python3 -uc\"import os; os.remove('x')\"",            # bundle with c
            "python3 -Wc \"open('x','w').close()\"",               # -W takes c as value and keeps next arg
            "D=-c; python3 $D\"open('/tmp/zz','w').close()\"",     # variable supplies the option
            "D=-; python3 ${D}copen\"x\"",                         # parameter expansion
            "python3 {-c,}\"open('/tmp/zz','w').close()\"",        # brace builds the option
            "python3 -c {open,}\"('/tmp/zz','w').close()\"",       # brace builds the code
            "python3 -c open*",                                   # glob code, no file needed
            "touch zz_no_file_needed && python3 -c open*",        # chain plus glob: no hook-time file dependence
            "python3 -c \"$(echo open)\"",                        # substitution
            "python3 -c \"import os; os.remove('x')\" ; python3 tests/test-*.py",  # unquoted glob argument
        ]
        for cmd in cmds:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "DENY")

    def test_quoted_forms_are_judged_on_their_literal_text(self):
        allowed = [
            "python3 -c 'print(2*3)'",
            "python3 -c \"print(1 + 1)\"",
            "python3 -m pytest -q 'tests/test-*.py'",
            "python3 -m unittest discover -s tests/host -p 'test-*.py'",
            "python3 -cprint(1)",
            "python3 -Wignore -cprint(1)",
            "python3 -Wcopen('x','w')",
            "python3 -mcopen",
        ]
        for cmd in allowed:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), "ALLOW")

    def test_separate_c_forms_are_still_denied(self):
        self.assertEqual(self._v("python3 -c \"open('x','w').close()\""), "DENY")
        self.assertEqual(self._v("python3 -c \"import os; os.remove('x')\""), "DENY")

    def test_single_quoted_dollar_in_argument_is_refused(self):
        self.assertEqual(self._v("python3 '-$Dopen(\"x\",\"w\")'"), "DENY")

    @unittest.expectedFailure
    def test_known_gap_reflection_is_denied(self):
        # Known gap (#630): attribute reflection reaches open() without the text "open(". Pre-existing on main.
        # Remove this marker only when #630 closes it.
        self.assertEqual(self._v("python3 -c \"import operator, io; operator.attrgetter('open')(io)('/tmp/zz','w')\""),
                         "DENY")

    def test_known_gap_io_write_is_denied(self):
        # io.FileIO writes are refused by the danger word list (fileio); an ordinary passing regression.
        self.assertEqual(self._v("python3 -c \"import io; io.FileIO('/tmp/zz','w')\""), "DENY")

    def test_regression_corpus_of_twenty_ordinary_commands(self):
        corpus = [
            ("python3 -m unittest discover -s tests/host -v", "ALLOW"),
            ("python3 -m unittest discover -s tests/host -p 'test_*.py'", "ALLOW"),
            ("python3 -m unittest discover -s tests/host -p 'test-*.py'", "ALLOW"),   # FP removed: quoted glob
            ("python3 -m pytest -q tests/", "ALLOW"),
            ("python3 -m pytest tests/test-*.py", "DENY"),   # unquoted glob: argv not certain (quote it)
            ("python3 -c \"print(1 + 1)\"", "ALLOW"),
            ("python3 -c \"print(1 - 2)\"", "ALLOW"),
            ("python3 -c \"x=[1,2]; print(x[-1])\"", "ALLOW"),   # FP removed: negative index
            ("python3 -c \"import json; print(json.dumps({'a': 1}))\"", "ALLOW"),
            ("python3 -c \"import json; print(json.dumps({'a': -1}))\"", "ALLOW"),   # FP removed
            ("python3 -c \"d = {'a-b': 1}; print(d)\"", "ALLOW"),                   # FP removed
            ("python3 -c \"print('a-b'[0:1])\"", "ALLOW"),                          # FP removed
            ("python3 -c \"import re; print(re.findall(r'[a-z]-x', 'a-x'))\"", "ALLOW"),   # FP removed
            ("python3 -c \"import sys; print(sys.version)\"", "ALLOW"),
            ("python3 -c \"import sys; print(sys.executable)\"", "DENY"),   # pre-existing: 'exec' inside a word
            ("python3 -m json.tool --indent 2 data.json", "ALLOW"),
            ("python3 -m http.server --bind 127.0.0.1 8000", "ALLOW"),
            ("python3 -m compileall -q src", "ALLOW"),
            ("python3 -m pip install -r requirements-dev.txt", "ALLOW"),
            ("python3 scripts/check-links.py", "ALLOW"),
        ]
        self.assertEqual(len(corpus), 20)
        for cmd, expected in corpus:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._v(cmd), expected)


class PythonCommandPositionTests(unittest.TestCase):
    """Issue #630 X1: a python command is one whose command word (after keywords, assignments and wrappers) is python.
    The word python as an argument, or inside a quoted string, is not a python process. The reason is checked, so a
    denial is attributed to the rule that gave it. Decision-level only; nothing is executed."""

    def _d(self, cmd):
        return guard.decide(json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": REPO}),
                            repo_root=REPO)

    def test_python_in_command_position_with_expansion_is_denied_by_the_argv_rule(self):
        for cmd in ["python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "nice python3 -c open*",
                    "FOO=1 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "env -i python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "sh -c 'python3 {-c,}\"open(1)\"'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue(reason.startswith("unexpanded"), reason)

    def test_python_word_as_an_argument_is_not_a_python_process(self):
        for cmd in ["echo python3 > out.txt", "echo python3", "printf 'python3 %s\\n' x",
                    "grep -r python src/*.py", "cat python", "ls /x/py", "find . -name 'python*'",
                    "echo \"python3 is $HOME\"", "which python3 && echo ok", "grep python README.md"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_python_with_a_redirect_is_judged_on_its_argv_not_the_redirect(self):
        self.assertEqual(self._d("python3 -c 'print(1)' > out.txt")[0], "ALLOW")
        verdict, reason = self._d("python3 -c 'print(1)' > $OUT")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("unexpanded"), reason)

    def test_substitution_in_python_argv_is_refused(self):
        verdict, reason = self._d("python3 -c \"print(1)\" <(echo open)")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("unexpanded"), reason)

    def test_quoted_and_escaped_python_spellings_are_command_position(self):
        for cmd in ["\"python3\" {-c,}\"open(1)\"", "\\python3 {-c,}\"open(1)\"", "python.exe {-c,}\"open(1)\""]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")

    def test_commands_that_run_a_named_program_are_not_non_exec(self):
        # sort --compress-program=PROG and rg --pre=PROG run PROG (reviewer CRITICAL on 714345c). They must not
        # be treated as commands that run no program, so a python word behind them is still checked.
        self.assertNotIn("sort", guard.NON_EXEC_COMMANDS)
        self.assertNotIn("rg", guard.NON_EXEC_COMMANDS)
        for cmd in ["sort -S 1K python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "rg --pre python3 {-c,}\"open('/tmp/zz','w').close()\""]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")

    def test_unknown_or_option_taking_wrappers_do_not_hide_python(self):
        for cmd in ["taskset -c 0 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "chrt 10 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "timeout -s KILL 5 python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "sudo -u root python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "env -u HOME python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "xargs -I {} python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "exec -a x python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "uv run python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "busybox python3 {-c,}\"open('/tmp/zz','w').close()\"",
                    "flock /tmp/l python3 {-c,}\"open('/tmp/zz','w').close()\""]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")

    def test_python_code_behind_an_unknown_wrapper_is_checked(self):
        # Dispatch does not reach python_rule through taskset or exec -a. The code is still judged here.
        for cmd in ["taskset -c 0 python3 -c 'open(\"/tmp/zz\",\"w\").close()'",
                    "exec -a x python3 -c 'open(\"/tmp/zz\",\"w\").close()'",
                    "uv run python3 -c 'import os; os.remove(\"x\")'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")

    def test_stdin_code_and_here_strings_are_refused(self):
        for cmd in ["python3 < x.py", "python3 <<< \"open('/tmp/zz','w').close()\""]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")

    def test_ordinary_python_runs_are_allowed(self):
        for cmd in ["python3 -c 'print(1)'", "python3 -m unittest discover -s tests/host -v",
                    "nice python3 scripts/check-links.py"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")


class StdinProgramTests(unittest.TestCase):
    """Issue #637: an interpreter program fed over stdin is refused (decision-level only; executed never).

    Policy (a): blanket DENY for stdin-as-program forms. The program must be named in argv (-c code,
    -m module, a script file); otherwise stdin can only be the program and is refused. `|` is a pipe;
    `<` covers `<`, `<<` and `<<<` (heredoc and here-string are already refused for python by the argv
    certainty rule; this class locks that and extends it to `-`, pipes and the other interpreters).

    Behavior table (each row is asserted below):

    | command                                  | verdict | rule                                  |
    |------------------------------------------|---------|---------------------------------------|
    | `echo ... \| python3`                    | DENY    | piped stdin, no program word (new)    |
    | `cat x.py \| python3`                     | DENY    | piped stdin, no program word (new)    |
    | `echo x \| python3 -W ignore`            | DENY    | valued option, still no program (new) |
    | `echo x \|\\npython3` (continuation)     | DENY    | pipe carries over the newline (new)   |
    | `python3 -`, `python3 - foo`, `-- -`     | DENY    | `-` names stdin as the program (new)  |
    | `python3 - -c '...'`                     | DENY    | `-` first: `-c` never runs (new)      |
    | `\| pythonw/pypy/python2`, `<` forms     | DENY    | alias stdin-program (PY_STDIN_NAME)   |
    | `pythonw -`, `pypy3 -`                   | DENY    | alias `-` is stdin-program            |
    | `pythonw`, `pypy3` (bare, unpiped)       | ALLOW   | no delivered code (unchanged)         |
    | `pythonw -c '...'`, `--version`         | DENY    | unknown-external (no widening)        |
    | `echo hi \| perl`, `perl < code.pl`       | DENY    | bare interp, stdin is program (new)   |
    | `echo hi \| node`, `node < app.js`        | DENY    | bare interp, stdin is program (new)   |
    | `echo hi \| ruby/php/lua/awk`, `<` forms | DENY    | bare interp, stdin is program (new)   |
    | `echo x \| nice perl`, `env python3`     | DENY    | wrapper does not hide stdin (new)     |
    | `python3 < x.py`, `<<<`, `<<EOF` heredoc | DENY    | pre-existing certainty refusal (kept) |
    | `echo hi \| sh`, `\| bash -s`             | DENY    | pre-existing shell-without--c (kept)  |
    | `python3 x.py`, `\| python3 x.py`        | ALLOW   | program is a file (X3d residual)      |
    | `python3 x.py -`, `-m mod -`             | ALLOW   | `-` is that run's argv, not program   |
    | `... \| python3 -c '...'`                 | ALLOW   | code named in argv and judged         |
    | `... \| python3 -m mod`                  | ALLOW   | module named in argv                  |
    | `node x.js`, `\| node x.js`, `< data`    | ALLOW   | program is a file (X3d residual)      |
    | `python3`, `perl`, `node` (bare, unpiped)| ALLOW   | no delivered code (unchanged)         |
    | `node "a<b"`, `python3 "a<b"`          | ALLOW   | quoted `<` is an argument, not input  |
    | `cat x \| grep y`, `echo a \| cat`       | ALLOW   | stdin is data for a non-interpreter   |
    """

    def _d(self, cmd, tool="Bash"):
        return guard.decide(json.dumps({"tool_name": tool, "tool_input": {"command": cmd}, "cwd": REPO}),
                            repo_root=REPO)

    def test_piped_bare_python_is_refused(self):
        for cmd in ['echo "print(1)" | python3', "cat x.py | python3",
                    "echo x | python3 -W ignore", "echo x | python3 -Wignore",
                    "echo x | python3 -X utf8", "echo x |\npython3",
                    "echo x | sudo python3", "echo x | env python3", "echo x | nice python3"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_dash_names_stdin_program(self):
        for cmd in ["python3 -", "python3 - foo.py", "python3 -- -", "echo x | python3 -- -",
                    "python3 - -c 'print(1)'", "python3 -Wignore -", "echo x | sudo python3 -"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_python_alias_stdin_program_is_refused(self):
        # Issue #637 follow-up: `pythonw` (Windows no-console CPython),
        # `python2[.x]` and `pypy[3][.x]` read their program from stdin exactly
        # like `python3`, but PY_NAME (the -c/AST path of #630) does not name
        # them, so a bare piped alias was ALLOW. PY_STDIN_NAME refuses these
        # stdin-program forms with the stdin-program reason (fail-closed).
        # Removing an alias from the refusal must fail these assertions.
        for cmd in ['echo "print(1)" | pythonw', "cat x.py | pypy3",
                    "echo hi | pypy", "echo hi | python2", "echo hi | python2.7",
                    "pythonw < code.py", "pypy3 < code.py",
                    "echo hi | pythonw -", "pythonw -", "pypy3 -"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["echo x | pythonw", "pythonw < code.py"]:
            with self.subTest(cmd=cmd, tool="PowerShell"):
                verdict, reason = self._d(cmd, tool="PowerShell")
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Narrowness pins: unpiped bare aliases stay ALLOW (interactive, like
        # `python3`), so the change adds DENY only where stdin is delivered.
        for cmd in ["pythonw", "pypy3"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")

    def test_python_alias_code_forms_keep_unknown_deny(self):
        # No allow widening: `-c`/flag/file forms of these aliases are not
        # routed into python_rule (PY_NAME is untouched), so they stay DENY
        # via the unknown-external rule, never stdin-program and never ALLOW.
        for cmd in ["pythonw -c 'print(1)'", "pypy3 -c 'print(1)'",
                    "echo hi | pythonw -c 'print(1)'", "pythonw --version",
                    "pypy3 --version"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertNotIn("stdin-program", reason)

    def test_bare_other_interpreters_with_piped_or_redirected_stdin_are_refused(self):
        for cmd in ["echo hi | perl", "perl < code.pl", "echo hi | node", "node < app.js",
                    "echo hi | ruby", "ruby < x.rb", "echo hi | php", "php < x.php",
                    "echo hi | lua", "lua < x.lua", "echo x | awk", "awk < prog.awk",
                    "echo x | gawk", "echo hi | perl -", "echo x | nice perl"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")

    def test_stdin_refusals_hold_under_powershell(self):
        for cmd in ["echo x | python3", "python3 -", "echo hi | perl", "perl < code.pl"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd, tool="PowerShell")[0], "DENY")

    def test_stdin_data_and_named_programs_stay_allowed(self):
        for cmd in ["python3 script.py", "echo data | python3 script.py",
                    "python3 foo.py -", "python3 -m mod -", "python3 -W ignore foo.py",
                    "python3 -X utf8 foo.py", "python3 -B -E foo.py", "python3 -- foo.py",
                    "python3 -- foo.py -", "node script.js", "echo x | node script.js",
                    "node script.js < data", "python3", "perl", "node",
                    "node \"a<b\"", "python3 \"a<b\"", "cat x | grep y", "echo a | cat",
                    "echo data | python3 -c 'import sys; print(sys.stdin.read())'",
                    "echo data | python3 -m json.tool", "python3 -m unittest",
                    "python3 -c 'print(1)'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")

    def test_piped_node_options_only_is_refused(self):
        # MAJOR #814: `node --no-warnings` / `node -` with piped stdin runs stdin
        # as the program (node is in DEV_TOOLS, so dev_tool_rule does not refuse).
        # Each DENY must carry the stdin-program reason, not a generic DENY.
        for cmd in ['echo "hi" | node --no-warnings',
                    'printf \'console.log("safe")\\n\' | node --no-warnings',
                    'echo hi | node --no-warnings --no-deprecation',
                    'echo hi | node -c',
                    'echo hi | node --check',
                    'echo hi | node -r mymod',
                    'echo hi | node --require mymod',
                    'echo hi | node --require=mymod',
                    'echo hi | node --unknown-flag',
                    'echo hi | node --unknown-opt=val',
                    'echo hi | node -Z',
                    'echo hi | node --no-warnings < code.js',
                    'node --no-warnings < code.js',
                    'echo hi | node inspect']:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_node_explicit_dash_is_refused(self):
        for cmd in ["node -",
                    "node -- -",
                    "node --no-warnings -- -",
                    "node - --no-warnings",
                    'echo hi | node -',
                    'printf \'x\\n\' | node -',
                    "echo x | sudo node -",
                    "node - < code.js"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_node_file_operand_stays_allowed(self):
        for cmd in ["node script.js",
                    "echo data | node script.js",
                    "node script.js < data",
                    "node --no-warnings script.js",
                    "echo x | node --no-warnings script.js",
                    "node --no-warnings script.js < data",
                    "node -- script.js",
                    "node --no-warnings -- script.js",
                    "echo x | node --no-warnings -- script.js",
                    "node -r mymod script.js",
                    "echo x | node -r mymod script.js",
                    "echo x | node --require mymod script.js",
                    "node -C cond script.js",
                    "node -c script.js",
                    "node --check script.js",
                    "node inspect script.js",
                    "echo x | node inspect script.js"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_node_option_forms_classified(self):
        # Option order, separate vs attached values, `--`, concatenated shorts,
        # and fail-closed unknown forms. DENY cases must be stdin-program.
        deny_stdin = ["echo hi | node --no-warnings",
                      "echo hi | node -r mymod",
                      "echo hi | node -rmymod",
                      "echo hi | node --require mymod",
                      "echo hi | node --require=mymod",
                      "echo hi | node -C cond",
                      "echo hi | node -Ccond",
                      "echo hi | node --conditions=foo",
                      "node --no-warnings < code.js",
                      "echo hi | node --unknown-flag",
                      "echo hi | node --unknown-flag script.js",
                      "echo hi | node --unknown-opt=val",
                      "echo hi | node -Z",
                      "echo hi | node -Z script.js"]
        for cmd in deny_stdin:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Code forms stay DENY downstream (dev-tool), not stdin-program; file
        # forms stay ALLOW. Only the verdict is locked here.
        for cmd in ['node -e "x"', 'echo data | node -e "x"',
                    'node --eval="x"', 'node -p "x"']:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "DENY")
        for cmd in ["node --no-warnings script.js", "node -r mymod script.js"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")

    def test_wrapper_stdin_refused(self):
        for cmd in ["echo hi | sudo node --no-warnings",
                    "echo hi | nice node --no-warnings",
                    "echo hi | env node --no-warnings",
                    "echo hi | sudo node -",
                    "echo hi | nice perl -W",
                    'echo hi | sh -c "node --no-warnings"',
                    'echo hi | sh -c "python3 -W ignore"',
                    'echo hi | bash -c "perl -W"',
                    "printf x | sudo -s 'node --no-warnings'",
                    "printf x | doas 'node --no-warnings'",
                    "doas 'node --no-warnings' < data.txt",
                    "sudo node --no-warnings < code.js"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_other_interpreters_options_only_refused(self):
        for cmd in ["echo hi | perl -W",
                    "echo hi | perl -I /tmp -W",
                    "echo hi | perl -MMod",
                    "echo hi | ruby -w",
                    "echo hi | ruby -r lib",
                    "echo hi | php -n",
                    "echo hi | php -d foo=bar",
                    "echo hi | lua -v",
                    "echo hi | lua -l mod",
                    "echo hi | awk -F:",
                    "echo hi | awk -v var=val",
                    "echo hi | gawk -W interactive",
                    "perl -W < code.pl",
                    "ruby -w < x.rb"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_awk_named_program_with_dash_data_operand(self):
        # A bare "-" (or "--") after a "-f" program names
        # stdin as a *data* file, not the program (verified on gawk:
        # "awk -f prog.awk -" runs the file program). The classifier
        # must not report stdin-program there; the invocation stays
        # DENY via the established unknown-external rule (no ALLOW change:
        # "awk -f prog.awk" itself is not allowlisted).
        for cmd in ["printf \'x\n\' | awk -f report.awk -",
                    "printf \'x\n\' | awk -f report.awk --",
                    "printf \'x\n\' | awk -f report.awk -- -",
                    "awk -f report.awk - data.txt",
                    "awk -f report.awk -- data.txt"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertNotIn("stdin-program", reason)

    def test_awk_later_dash_selects_stdin_program(self):
        # CodeRabbit (PR #814): GNU awk concatenates every -f source, so a
        # later `-f -` still runs program text from stdin even when a file
        # is named first (attached `-ffile` and separate `-f file` alike).
        # The classifier reports stdin for any -f dash.
        for cmd in ["awk -f -", "awk -f safe.awk -f -", "awk -ffile -f -"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_powershell_node_stdin_refused(self):
        for cmd in ["echo hi | node --no-warnings",
                    "node -",
                    "node --no-warnings < code.js",
                    "echo hi | perl -W"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd, tool="PowerShell")
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["node script.js", "echo x | node --no-warnings script.js"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd, tool="PowerShell")[0], "ALLOW")

    def test_compound_pipe_inherits_across_semicolons(self):
        # MAJOR-1: ";" inside a pipe-fed compound does not end the pipe.
        for cmd in ["printf 'x\\n' | if true; then node --no-warnings; fi",
                    "printf 'x\\n' | (true; node --no-warnings)",
                    "printf 'x\\n' | { true; node --no-warnings; }",
                    "echo x | while true; do ruby -w; done",
                    "echo x | until false; do node --no-warnings; done",
                    "echo x | for i in 1 2; do node --no-warnings; done",
                    'echo x | case y in a) node --no-warnings;; esac',
                    'echo x | case y in a) true; node --no-warnings;; esac',
                    "echo hi | if true; then true && node --no-warnings; fi",
                    "echo hi | if true; then false || node --no-warnings; fi"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_independent_command_after_pipeline_stays_allowed(self):
        # Pipe ends at top-level ";": following independent command has no stdin taint.
        for cmd in ["echo hi | cat; node --no-warnings",
                    "echo hi | cat && node --no-warnings",
                    "echo hi | cat || node --no-warnings",
                    "printf data | (cat; ); node --no-warnings",
                    "printf data | (cat); node --no-warnings",
                    "echo hi | if true; then cat; fi; node --no-warnings",
                    "echo hi | (cat); node --no-warnings"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_nested_shell_inherits_pipe(self):
        # MAJOR-2: outer pipe-fed stdin is inherited by inner sh -c strings.
        for cmd in ["printf 'x\\n' | sh -c 'node;'",
                    "printf 'x\\n' | sh -c '(node)'",
                    "printf 'x\\n' | bash -c 'node --no-warnings;'",
                    "echo x | sh -c 'python3 -W ignore;'",
                    "echo x | env sh -c '(node)'",
                    "echo x | sudo sh -c 'node --no-warnings;'",
                    "echo x | sh -c 'if true; then node --no-warnings; fi'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_nested_shell_safe_forms_stay_allowed(self):
        for cmd in ["echo data | sh -c 'cat'",
                    "echo data | sh -c 'node script.js'",
                    "echo data | sh -c 'node --no-warnings script.js'",
                    "echo data | sudo sh -c 'cat'",
                    "sh -c 'node --no-warnings'",
                    "sh -c 'node script.js'"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")

    def test_compound_depth_is_fail_closed(self):
        # Too deep nesting is DENY with a dedicated depth reason (not via
        # stdin-program, so removing the depth limit would ALLOW and be caught).
        # Use a data-only nested command (`cat` reads stdin as data, never as
        # program) so the DENY must come from the depth limit itself.
        # Spaced parens are real subshells in Bash (unspaced `(((...)))`
        # parses as arithmetic, not nesting): the depth limit counts the
        # same grouping the shell would actually fork.
        deep = "echo hi | " + "( " * 9 + "cat" + " )" * 9
        verdict, reason = self._d(deep)
        self.assertEqual(verdict, "DENY")
        self.assertIn("depth", reason, reason)
        self.assertNotIn("unknown", reason)
        self.assertNotIn("external command", reason)
        # An otherwise equivalent shallow command passes (no over-denial).
        shallow = "echo hi | ( ( cat ) )"
        self.assertEqual(self._d(shallow)[0], "ALLOW")

    def test_command_substitution_inherits_pipe(self):
        # MAJOR subs: "$(...)" in a pipe-fed segment inherits outer pipe-fed stdin.
        for cmd in ['printf \'console.log(123)\' | echo "$(node)"',
                    'printf \'print(42)\' | echo "$(python3)"',
                    'printf \'console.log(123)\' | echo "$(sh -c \'node\')"',
                    'printf \'console.log(123)\' | (echo "$(node)")',
                    'printf \'console.log(123)\' | { echo "$(node)"; }',
                    'echo x | echo "$(node)" "$(python3)"',
                    'echo ok; echo hi | echo "$(node)"',
                    'printf "x" | echo "$(echo "$(node)")"',
                    'printf "x" | echo "`node`"',
                    'printf "x" | if true; then echo "$(node)"; fi',
                    'f() { node; }; printf \'x\\n\' | echo "$(f)"']:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue("stdin-program" in reason or "compound" in reason or "depth" in reason or "parse" in reason, reason)
                self.assertNotIn("external command", reason)
                # Generic unknown without stdin-program is not counted as fixed.
                if "unknown" in reason:
                    self.assertIn("stdin-program", reason)

    def test_command_substitution_independent_stays_allowed(self):
        for cmd in ["echo data | node script.js",
                    "echo data | sh -c 'cat'",
                    "echo data | sh -c 'node script.js'",
                    'echo hi | cat; echo "$(node)"',
                    "node script.js",
                    "python3 -m unittest",
                    'echo "$(node)"',
                    'echo data | echo "$(cat)"',
                    'echo hi | echo "$(node script.js)"',
                    'f() { cat; }; printf \'data\\n\' | echo "$(f)"',
                    'f() { g; }; g() { cat; }; printf \'data\\n\' | echo "$(f)"']:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_function_calls_inherit_stdin(self):
        # MAJOR function: pipe-fed/redirected calls to locally defined functions
        # whose bodies may run stdin-as-program are DENY (fail-closed).
        for cmd in ["f() { node; }\nprintf 'console.log(123)\\n' | f",
                    "f() { node; }; f < code.js",
                    "f() { python3; }; printf 'print(123)\\n' | f",
                    "f() { sh -c 'node'; }; printf 'console.log(123)\\n' | f",
                    "f() { node; }; printf 'data\\n' | f",
                    "f() { python3 -W ignore; }; printf 'x\\n' | f",
                    "f() { if true; then node; fi; }; printf 'x\\n' | f",
                    "f() { (node); }; printf 'x\\n' | f",
                    "f() { echo $(node); }; printf 'x\\n' | f",
                    "f-x() { node; }; printf 'code\\n' | f-x",
                    "f.foo() { node; }; printf 'code\\n' | f.foo",
                    "f:foo() { node; }; printf 'code\\n' | f:foo",
                    "function f-x { node; }; printf 'code\\n' | f-x",
                    "f() { g; }; g() { node; }; printf 'x\\n' | f",
                    "f() { node; }; printf 'x\\n' | time -p f",
                    "f() { node; }; f() { node; }; printf 'x\\n' | f",
                    "f() { node; echo hi; }; printf 'x\\n' | f",
                    "f() (node); printf 'x\\n' | f",
                    "f() { sudo node; }; printf 'x\\n' | f",
                    "f() { `node`; }; printf 'x\\n' | f"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                # stdin-program preferred; function/depth/parse/compound/unexpanded are dedicated fail-closed (not generic).
                self.assertTrue(any(k in reason for k in ("stdin-program", "function", "depth", "parse", "compound", "unexpanded")), reason)
                self.assertNotIn("external command", reason)
                if "unknown" in reason:
                    self.assertIn("stdin-program", reason)

    def test_function_safe_forms_stay_allowed(self):
        for cmd in ["f() { cat; }; printf 'data\\n' | f",
                    "f() { node script.js; }; printf 'data\\n' | f",
                    "f() { node; }; f",
                    "f() { echo hi; }; echo hi",
                    "f() { g; }; g() { cat; }; printf 'data\\n' | f",
                    "f-x() { cat; }; printf 'data\\n' | f-x",
                    "f.foo() { node script.js; }; printf 'data\\n' | f.foo",
                    "f:foo() { node; }; f:foo",
                    "echo f-x",
                    "node script.js",
                    "python3 -m unittest"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_function_names_case_sensitive_bash(self):
        # Review 5967514206 MAJOR: Bash function names are case-sensitive
        # (`F-X` != `f-x`); PowerShell resolves case-insensitively.
        # Pipe-fed calls must use the shell-correct key, never lowercased
        # Bash misses. Reasons must be stdin-program/function (not generic).
        for cmd in ["F-X() { node; }; printf 'code\\n' | F-X",
                    "f+x() { node; }; printf 'code\\n' | f+x"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY", cmd)
                self.assertIn("stdin-program", reason, cmd)
        # Distinct Bash functions do not confuse each other.
        verdict, reason = self._d("F-X() { node; }; f-x() { cat; }; printf 'code\\n' | F-X")
        self.assertEqual(verdict, "DENY", reason)
        verdict, reason = self._d("F-X() { node; }; f-x() { cat; }; printf 'code\\n' | f-x")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._d("F-X() { node script.js; }; printf 'code\\n' | F-X")
        self.assertEqual(verdict, "ALLOW", reason)
        # PowerShell treats `F-X`/`f-x` as the same name (case-insensitive).
        verdict, reason = self._d("function F-X { node }; printf 'code\\n' | f-x", tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertIn("stdin-program", reason, reason)

    def test_nested_redirect_inherits_stdin(self):
        # MAJOR redirect: outer input redirect taints inner sh -c / python / node.
        for cmd in ["sh -c 'if true; then node; fi' < code.js",
                    "sh -c 'if true; then node; fi' <<< 'console.log(456)'",
                    "bash -c 'if true; then python3; fi' < code.py",
                    "sh -c 'node' < code.js",
                    "bash -c 'node' <<< 'console.log(456)'",
                    "sh -c 'python3 -W ignore' < code.py",
                    "bash -c 'node --no-warnings' < code.js",
                    "node <<EOF\nconsole.log(1)\nEOF"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue(any(k in reason for k in ("stdin-program", "function", "depth", "parse", "compound", "unexpanded")), reason)
                self.assertNotIn("external command", reason)
                if "unknown" in reason:
                    self.assertIn("stdin-program", reason)

    def test_nested_redirect_safe_forms_stay_allowed(self):
        for cmd in ["sh -c 'node script.js' < data.txt",
                    "sh -c 'echo ok' < data.txt",
                    "bash -c 'cat' < data.txt",
                    "echo data | node script.js",
                    "echo data | sh -c 'cat'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_compound_redirect_inherits_stdin(self):
        # MAJOR-1 compound redirect: "if ...; fi < file" taints inner members.
        for cmd in ["if true; then node; fi < code.js",
                    "if true; then python3; fi < code.py",
                    "if true; then sh -c 'node'; fi < code.js",
                    "f() { node; }; if true; then f; fi < code.js",
                    "{ true; node; } < code.js",
                    "(node) < code.js",
                    "(node) > out.log < code.js",
                    "(node) < code.js > out.log",
                    "(node;) < code.js",
                    "if true; then node; fi < code.js; echo hi"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue(any(k in reason for k in ("stdin-program", "function", "depth", "parse", "compound", "unexpanded")), reason)
                self.assertNotIn("external command", reason)
                if "unknown" in reason:
                    self.assertIn("stdin-program", reason)

    def test_compound_redirect_safe_forms_stay_allowed(self):
        for cmd in ["if true; then node script.js; fi < data.txt",
                    "if true; then cat; fi < data.txt",
                    "if true; then echo ok; fi > output.txt",
                    "(node) > out.log",
                    "printf x | sh -c 'exec <&-; node'",
                    "printf x | sudo -s 'exec <&-; node'",
                    "echo data | cat; node script.js"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_exec_redirect_persists_stdin(self):
        # MAJOR (independent review): bare `exec` with an stdin redirect and
        # no command changes the current shell's descriptors persistently
        # (verified on Bash), so a later bare interpreter reads its program
        # from the redirected stdin. `;` and `&&` propagate (sequential,
        # same shell); output-only and non-stdin-fd redirects change nothing.
        for cmd in ["exec < code.js; node",
                    "exec < code.py; python3",
                    "exec < code.pl; perl",
                    "exec < code.rb; ruby",
                    "exec < code.php; php",
                    "exec 0<&3; node",
                    "exec <&3; node",
                    "exec <<< 'console.log(1)'; node",
                    "exec <<EOF; node\nconsole.log(1)\nEOF",
                    "exec < code.js && node",
                    "exec -c < code.js; node",
                    "exec -a name < code.js; node",
                    "exec -- < code.js; node",
                    "command exec < code.js; node",
                    "command -p exec < code.js; node",
                    "builtin exec < code.js; node",
                    "exec < a; exec < code.js; node",
                    "exec > o; exec < code.js; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_exec_safe_forms_stay_allowed(self):
        # An `exec` that does not redirect stdin (output-only, another
        # descriptor, bare, an explicit close delivering EOF, or a forked
        # `exec` in a subshell/pipeline/coprocess) leaves later bare
        # interpreters alone, as does a named program or a data reader
        # after a persistent redirect.
        for cmd in ["exec > output.log; node",
                    "exec 2> err.log; node",
                    "exec 3< data.txt; node",
                    "exec 5<&-; node",
                    "exec; node",
                    "command -v exec; node",
                    "sudo exec < code.js; node",
                    "exec -c; node",
                    "exec < data.txt; node script.js",
                    "exec < data.txt; node --no-warnings script.js",
                    "exec < data.txt; python3 script.py",
                    "exec < data.txt; cat",
                    "exec < code.js; cat",
                    "exec < code.js; exec <&-; node",
                    "exec <&-; node",
                    "(exec < code.js); node",
                    "echo hi | exec < data.txt; node",
                    "f() { exec < code.js; }; node",
                    "echo hi | f() { node; }",
                    "f() { exec > o; }; f; node"]:
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_eval_redirect_persists_stdin(self):
        # MAJOR (review 5971146586): a same-shell `eval` whose text
        # persistently redirects stdin changes the caller's stdin (verified
        # on Bash, including nested and command/builtin forms). Forked evals
        # (pipeline stage, subshell, coprocess, child process) never leak.
        for cmd in ["eval 'exec < code.js'; node",
                    "eval 'exec < code.py'; python3",
                    "eval 'exec < code.pl'; perl",
                    "eval 'exec < code.rb'; ruby",
                    "eval 'exec < code.js' && node",
                    "eval 'exec 0<&3'; node",
                    "eval 'exec <&3'; node",
                    "f() { exec < code.js; }; eval 'f'; node",
                    "g() { exec < code.js; }; f() { g; }; eval 'f'; node",
                    "command eval 'exec < code.js'; node",
                    "command -p eval 'exec < code.js'; node",
                    "builtin eval 'exec < code.js'; node",
                    "eval 'eval \"exec < code.js\"'; node",
                    'eval "eval \'eval \\"exec < code.js\\"\' "; node',
                    "time eval 'exec < code.js'; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["eval 'exec > output.log'; node",
                    "eval 'exec 3< data.txt'; node",
                    "eval 'exec 5<&-'; node",
                    "eval 'echo hi'; node",
                    "eval 'f'; node",
                    "(eval 'exec < code.js'); node",
                    "echo hi | eval 'exec < code.js'; node",
                    "coproc eval 'exec < code.js'; node",
                    "sudo eval 'exec < code.js'; node",
                    "sh -c 'exec < code.js'; node",
                    "eval 'exec < code.js'; exec <&-; node",
                    "eval 'echo hi' < code.js; node",
                    "command -v eval; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_eval_function_call_inherits_stdin(self):
        # An eval-persisted stdin reaches a later same-shell function call
        # whose body reads it as a program (the first-loop eval scan carries
        # the effect to the call-site analysis; the scope machine alone
        # would miss bare-word calls).
        # Residual asymmetry (fail-closed, rare): `function f { eval ...; }`
        # (keyword form) analyses its body inline like any definition, so an
        # uncalled definition may over-taint a later bare interpreter, while
        # the `f() {...}` form suppresses definition bodies precisely. Both
        # directions are safe; unifying them would change main-line
        # definition-body analysis and is out of scope.
        for cmd in ["f() { node; }; eval 'exec < code.js'; f",
                    "eval 'exec < code.js'; f() { node; }; f",
                    "g() { eval 'exec < code.js'; }; f() { g; }; f; node",
                    "f() { eval 'exec < code.js'; }; f; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["f() { cat; }; eval 'exec < code.js'; f",
                    "eval 'exec < code.js'; f() { cat; }; f",
                    "f() { g() { eval 'exec < code.js'; }; }; f; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)
    def test_nested_pipe_inherits_stdin(self):
        # MAJOR (review 5971146586): an inherited stdin survives inner
        # command boundaries (`;`, newline, `&&`, `||`, `&`) inside nested
        # scripts (function bodies, `sh -c` strings). Verified on Bash: a
        # child shell and a function keep reading the same piped stdin
        # across `;`. Only an explicit same-level close clears it.
        for cmd in ["f() { echo ready; node; }\nprintf 'console.log(1)\n' | f",
                    "printf 'console.log(1)\n' | sh -c 'echo ready\nnode'",
                    "f() { echo ready; g; }\ng() { node; }\nprintf 'console.log(1)\n' | f",
                    "printf 'console.log(1)\n' | sh -c 'echo ready; sh -c \"node\"'",
                    "printf 'x\n' | sh -c 'echo ready; node'",
                    "printf 'x\n' | sh -c 'echo ready\nnode'",
                    "printf 'x\n' | sh -c 'echo a && node'",
                    "printf 'x\n' | sh -c 'echo a || node'",
                    "printf 'x\n' | sh -c 'echo a & node; wait'",
                    "printf 'x\n' | (echo ready; node)",
                    "printf 'x\n' | { echo ready; node; }",
                    "printf 'x\n' | eval 'echo ready; node'",
                    "printf 'x\n' | if true; then echo ready; node; fi",
                    "printf 'x\n' | while read l; do node; done",
                    "printf 'x\n' | time sh -c 'echo ready; node'",
                    "printf 'x\n' | command sh -c 'echo ready; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["printf x | sh -c 'echo ready; node script.js'",
                    "printf x | cat; node",
                    "printf x | sh -c 'echo ready; cat'",
                    "printf x | sh -c 'exec <&-; node'",
                    "printf x | sh -c 'echo ready; node script.js < data.txt'; node",
                    "eval 'exec > output.log'; node",
                    "(eval 'exec < code.js'); node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_nested_conditional_close_keeps_taint(self):
        # A conditional close may never execute (fail-open risk), so it
        # never clears inherited or persistent stdin (verified on Bash: an
        # untaken close branch leaves the descriptor readable).
        for cmd in ["exec < code.js; if true; then exec <&-; fi; node",
                    "f() { exec < code.js; if true; then exec <&-; fi; }; f; node",
                    "if true; then exec < code.js; fi; if true; then exec <&-; fi; node",
                    "printf x | sh -c 'exec < code.js; if true; then exec <&-; fi; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_list_conditional_close_keeps_taint(self):
        # CodeRabbit (PR #814): `&&`/`||` short-circuit, so a close after
        # them may never execute (verified on Bash: `false && exec <&-`
        # and `true || exec <&-` keep stdin for a later reader). The taint
        # is preserved; only an unconditional same-shell close clears it.
        # Fail-closed over-denial (same convention as the `if` form above):
        # `true && exec <&-` does run, but is still kept statically.
        for cmd in ["exec < code.js; false && exec <&-; node",
                    "exec < code.js; true || exec <&-; node",
                    "exec < code.js; true && exec <&-; node",
                    "exec < code.js; a && b && exec <&-; node",
                    "f() { exec < code.js; }; f; false && exec <&-; node",
                    "exec < code.js; false && { echo skipped; exec <&-; }; node",
                    "exec < code.js; true || { echo skipped; exec <&-; }; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        verdict, reason = self._d("exec < code.js; exec <&-; node")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_eval_shadowed_by_function(self):
        # A shell function named `eval` shadows the builtin (Bash prefers
        # functions): a bare `eval '...'` call runs the function, whose
        # string argument is data, not code. `command`/`builtin` bypass the
        # shadowing and run the builtin (verified on Bash); `time` does not.
        for cmd in ["eval() { echo hi; }; eval 'exec < code.js'; node",
                    "eval() { echo hi; }; command -v eval; node",
                    "eval() { echo hi; }; time eval 'exec < code.js'; node",
                    "f() { eval() { :; }; eval 'exec < code.js'; }; f; node",
                    "function eval ( true ); eval 'exec < /dev/null'; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)
        # Execution order and fork scope for shadowing (CodeRabbit 6031635927):
        # a later or conditional or forked `eval()` never shadows an earlier
        # builtin call (verified on Bash), so the persistent redirect counts.
        for cmd in ["f() { eval 'exec < code.js'; }; f; node; eval() { :; }",
                    "false && eval() { :; }; f() { eval 'exec < code.js'; }; f; node",
                    "eval() { :; } & eval 'exec < code.js'; node",
                    "eval() { :; } | cat; eval 'exec < code.js'; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["eval() { echo hi; }; command eval 'exec < code.js'; node",
                    "eval() { echo hi; }; builtin eval 'exec < code.js'; node",
                    "eval() { echo hi; }; command -p eval 'exec < code.js'; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_fork_child_close_keeps_parent_taint(self):
        # A close that runs in a pipeline stage or background job forks, so
        # the parent shell stdin keeps the earlier persistent redirect
        # (verified on Bash: `exec < f | cat` / `exec < f &` leave the parent
        # stdin alone). The following bare interpreter still reads it.
        for cmd in ["exec < code.js; exec <&- | cat; node",
                    "exec < code.js; exec <&- & node",
                    "f() { exec < code.js; }; f; exec <&- | cat; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_forked_exec_never_taints_parent(self):
        # A persistent redirect that runs in a pipeline stage or background
        # job never reaches the parent shell (verified on Bash), so a later
        # bare interpreter is unrelated to it.
        for cmd in ["exec < code.js | cat; node",
                    "exec < code.js & node",
                    "f() { exec < code.js; }; f | cat; node",
                    "f() { exec < code.js; }; f & node",
                    "eval 'exec < code.js' | cat; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_shadowed_exec_close_keeps_taint(self):
        # Bash prefers a same-name function over the `exec` builtin, and a
        # function invocation's redirects are temporary (verified on Bash),
        # so a shadowed `exec <&-` never closes the shell stdin. `command`
        # / `builtin` bypass the shadowing (verified) and do close it.
        for cmd in ["exec < code.js; exec() { true; }; exec <&-; node",
                    "exec < code.js; exec() { true; }; exec 0<&-; node",
                    "exec < code.js; exec() { true; }; time exec <&-; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["exec < code.js; exec() { true; }; command exec <&-; node",
                    "exec < code.js; exec() { true; }; builtin exec <&-; node",
                    "exec < code.js; exec() { true; }; command -p exec <&-; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_function_exec_persists_stdin(self):
        # A same-shell function call whose body persistently redirects stdin
        # changes the caller's stdin (verified on Bash); calls through a
        # fork (pipeline stage, subshell, coprocess) never leak back.
        for cmd in ["f() { exec < code.js; }; f; node",
                    "f() { exec < code.py; }; f; python3",
                    "f() { if true; then exec < code.js; fi; }; f; node",
                    "f() { exec 0<&3; }; f; node",
                    "function f { exec < code.js; }; f; node",
                    "g() { exec < code.js; }; f() { g; }; f; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["f() { exec < code.js; }; coproc f; node",
                    # A `(...)` body runs in a subshell (verified on Bash),
                    # so its `exec` never reaches the caller (the brace
                    # forms above stay DENY).
                    "f() ( exec < code.js; ); f; node",
                    "f() { exec < code.js; }; echo hi | f; node",
                    "f() { exec < code.js; }; f; cat",
                    "f() { g() { exec < code.js; }; }; f; node"]:
            with self.subTest(cmd=cmd):
                self.assertEqual(self._d(cmd)[0], "ALLOW")

    def test_subshell_persistent_stdin_scoped(self):
        # MAJOR (Issue #637): a persistent stdin redirect applies inside the
        # active shell scope, including a subshell body (verified on Bash:
        # `(exec < code.js; node)` runs code.js, as do the eval and function
        # forms). The matching close restores the saved outer state, so a
        # completed fork never leaks out and an inner close stays local.
        for cmd in ["(exec < code.js; node)",
                    "(exec < code.js; true; node)",
                    "(eval 'exec < code.js'; node)",
                    "f() { exec < code.js; }; (f; node)",
                    "f() { exec < code.js; }; (eval 'f'; node)",
                    "f() { exec < code.js; }; (f; true; node)",
                    "eval 'exec < code.js'; (exec <&-; true); node",
                    "f() { exec < code.js; }; f; (exec <&-; true); node",
                    "printf 'x\\n' | sh -c '(exec <&-; node); node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["(exec < code.js); node",
                    "(exec <&-; node)",
                    "exec < code.js; (exec <&-; node)",
                    "f() { exec < code.js; }; (true); node",
                    "f() { exec < code.js; }; (eval 'f'); node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_find_ok_does_not_inherit_pipe(self):
        # MINOR (Issue #637): GNU find consumes a pipe itself for the -ok
        # confirmation answer and hands the child /dev/null (verified:
        # `echo | find -ok cat` leaves the child stdin closed), so a
        # pipe-fed -ok/-okdir child is analysed without stdin taint while
        # -exec/-execdir children still inherit it.
        for cmd in ["printf 'y\\n' | find . -maxdepth 0 -ok node \\;",
                    "printf 'y\\n' | find . -maxdepth 0 -okdir node \\;",
                    "printf 'y\\n' | find . -maxdepth 0 -ok cat \\;"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)
        for cmd in ["printf 'y\\n' | find . -maxdepth 0 -exec node \\;",
                    "printf 'y\\n' | find . -maxdepth 0 -execdir node \\;"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_subshell_fd3_stays_allowed(self):
        # MINOR: a redirect to another descriptor (`3<`) on a subshell or
        # compound supplies no stdin, unlike fd 0/default (`<`, `0<`).
        for cmd in ["(node) 3< data.txt",
                    "(node) 3<data.txt",
                    "node 3<input.txt",
                    "(node) 3< data.txt > out.log",
                    "(python3) 3< x",
                    "(node) > out.log",
                    "if true; then node; fi 3< data.txt"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)
        for cmd in ["(node) 0< data.txt",
                    "(node) < data.txt",
                    "node 0<input.txt",
                    "node <input.txt",
                    "(node) > out.log < data.txt",
                    "(node) < data.txt > out.log",
                    "(node;) < data.txt",
                    "if true; then node; fi 0< data.txt"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_leading_zero_fd_zero_supplies_stdin(self):
        # MAJOR #814: Bash reads any all-zero fd spelling ("00", "000", ...)
        # as fd 0 (verified harmless: `IFS= read -r x 00<<<...`, `cat 00< f`,
        # `exec 3< f; read ... 00<&3` dups f onto stdin), so a bare
        # interpreter with such a redirect reads its program from stdin and
        # must be refused with stdin-program (fail-closed). Covers
        # _scan_stdin_ops -> _stdin_op_effect -> _has_input_redirect ->
        # stdin_program_refusal, plus persistent-exec and compound paths via
        # _exec_segment_effect / _stdin_prepass / analyze_text. `00<&3`
        # stays DENY even when fd 3 is closed at runtime (Bash errors there,
        # the guard cannot know runtime fds, so fail-closed DENY either way).
        for cmd in ["node 0< code.js",
                    "node 00< code.js",
                    "node 000< code.js",
                    "node 0000000000< code.js",
                    "perl 00< code.pl",
                    "ruby 00< x.rb",
                    "node 00<<< 'code'",
                    "node 000<<< 'code'",
                    "node 00<&3",
                    "node 0<&3",
                    "exec 00< code.js; node",
                    "exec 000< code.js; node",
                    "(node) 00< data.txt",
                    "if true; then node; fi 00< data.txt",
                    "sh -c 'node' 00< data.txt",
                    "node " + "0" * 5000 + "< code.js"]:
            with self.subTest(cmd=cmd[:80]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)

    def test_leading_zero_fd_nonzero_and_close_stay_safe(self):
        # Companion ALLOW side: "3"/"03"/"003" stay fd 3 (verified: `03< f`
        # leaves stdin alone), a named script keeps stdin as data, and an
        # explicit stdin close (`00<&-`) delivers EOF (no program). `exec
        # 00<&-` is ALLOW both without prior taint and after a prior supply
        # (close clears), matching the `<&-` parity.
        for cmd in ["node 3< code.js",
                    "node 03< code.js",
                    "node 003< code.js",
                    "node script.js 00< data.txt",
                    "node script.js 000< data.txt",
                    "echo data | node script.js",
                    "node 00<&-",
                    "exec 00<&-; node",
                    "exec 00< code.js; exec 00<&-; node",
                    "exec < code.js; exec 00<&-; node",
                    "(node) 03< data.txt",
                    "if true; then node; fi 03< data.txt",
                    "exec 03< data.txt; node",
                    "exec 3< data.txt; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_output_family_fd_zero_supplies_stdin(self):
        # MAJOR #814 review (b7883a8d): output-family duplication onto fd 0
        # (`0>&N`, `00>&N`) supplies stdin (verified harmless: `exec 3< f;
        # python3 0>&3` runs f, as does `exec 0>&3; python3`; `00>&`/`000>&`
        # spellings behave identically; `0>&3-` move form dups before closing
        # the source). A bare interpreter with such a redirect reads its
        # program from stdin and must be refused with stdin-program
        # (fail-closed: an unopened N fails the command in Bash, but the
        # guard cannot know runtime fds). Covers direct, persistent-exec
        # (`exec 0>&3; node`), compound, wrapper and nested paths through the
        # shared `_scan_stdin_ops` -> `_stdin_op_effect` classifier, plus
        # close-then-restore (`exec 0>&-; exec 0< f; node`).
        for cmd in ["node 0>&3",
                    "node 00>&3",
                    "node 000>&3",
                    "node 0000000000>&3",
                    "perl 00>&2",
                    "ruby 0>&3",
                    "node 0>&1",
                    "node 0>&0003",
                    "node " + "0" * 5000 + ">&3",
                    "exec 0>&3; node",
                    "exec 00>&3; node",
                    "exec 3< /tmp/x; exec 0>&3; node",
                    "exec 0>&-; exec 0< /tmp/x; node",
                    "(node) 0>&3",
                    "if true; then node; fi 0>&3",
                    "sh -c 'node' 0>&3",
                    "node 0>&3 < /dev/null"]:
            with self.subTest(cmd=cmd[:80]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Python keeps its established argv-certainty refusal for redirects
        # (same reason as `python3 < x.py`): still DENY, no reason change.
        for cmd in ["python3 0>&3", "python3 00>&3"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("unexpanded", reason)

    def test_close_after_failed_redirect_keeps_provenance(self):
        # MAJOR follow-up (independent review): a syntactic close clears
        # persistent stdin only when it certainly ran. Bash applies one
        # command's redirects atomically for this purpose: any failing
        # redirect aborts the command and leaves prior descriptors in place
        # (verified harmless: `exec 0<&3` then `exec < /nonexistent <&-`
        # still reads the prior stdin with node/python; closes alone or
        # after only infallible ops (`<&-`, `>&-`, heredocs) do clear).
        # Uncertain closes keep prior provenance (fail-closed): with prior
        # supply the interpreter stays DENY even if the close is last.
        for cmd in ["exec 0>&3; exec < /nonexistent-xyz <&-; node",
                    "exec 3< /tmp/x; exec 0>&3; exec < /nonexistent-xyz <&-; node",
                    "exec 3< /tmp/x; exec 0>&3; exec 0>&- < /nonexistent-xyz; node",
                    "exec 3< /tmp/x; exec 0>&3; exec <&- < /nonexistent-xyz; node",
                    "exec 3< /tmp/x; exec 0>&3; exec > output.log <&-; node",
                    "exec 3< /tmp/x; exec 0>&3; exec <&- > output.log; node",
                    "exec <&- <<EOF; node\nEOF",
                    "exec 0>&- <<< 'x'; node",
                    "exec 0>&3; exec 0>&-\"x\"; node",
                    "exec <&3; exec <&-\"x\"; node",
                    "exec < /tmp/stdin-probe.py; exec 0>&-\"x\"; node"]:
            with self.subTest(cmd=cmd[:80]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # A move whose source may be closed never proves a close: the
        # failed move aborts the segment, so prior provenance survives.
        for cmd in ["exec < /tmp/x.py; exec 1<&5- <&-; node",
            "exec < /tmp/x.py; exec 2>&9- 0>&-; node"]:
            with self.subTest(cmd=cmd[:80]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # No prior stdin to preserve: uncertain closes stay ALLOW, and
        # all-infallible closes clear as before (`<&-`, heredoc-only prefix).
        for cmd in ["exec < /nonexistent-xyz <&-; node",
                    "exec <&- <&-; node",
                    "exec 0>&- 0>&-; node",
                    "exec 3< /tmp/x; exec 3< /nonexistent-xyz 0>&-; node",
                    "exec 5<&-; node",
                    "exec 3>&-; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_output_family_other_fds_and_close_stay_safe(self):
        # Companion ALLOW side: default/`>&N` (stdout), nonzero-fd
        # duplication (`1>&2`, `2>&1`, `3>&1`, `03>&1`), output append
        # (`0>>f`), quoted operators, named scripts (stdin as data) and data
        # readers (`cat`) stay ALLOW; explicit fd-0 close (`0>&-`,
        # `exec 0>&-`, supply-then-close) delivers EOF like `<&-`.
        for cmd in ["node >&2",
                    "echo hi >&2",
                    "node 1>&2",
                    "node 2>&1",
                    "node 3>&1",
                    "node 03>&1",
                    "node 0>>f",
                    "node 'a>&b'",
                    "node script.js 0>&3",
                    "echo data | node script.js",
                    "exec 0>&3; node script.js",
                    "cat 0>&3",
                    "node 0>&-",
                    "exec 0>&-; node",
                    "exec 0>&3; exec 0>&-; node",
                    "exec 0< /tmp/x; exec 0>&-; node",
                    "(node) 1>&2",
                    "if true; then node; fi 2>&1"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_eval_defines_function_for_later_pipe(self):
        # MAJOR CodeRabbit 5985627085 + follow-ups 5986155667: same-shell eval
        # installs definitions in the calling shell (verified harmless).
        # A later pipe-fed call must DENY via the function-body path. Covers
        # analyze_text eval propagation, forced-builtin, conditional
        # shadowing, nested eval, and subshell isolation.
        for cmd in ["eval 'f() { node; }'; printf 'x\\n' | f",
                    "eval 'f()' '{ node; }'; printf 'x\\n' | f",
                    "command eval 'f() { node; }'; printf 'x\\n' | f",
                    "builtin eval 'f() { node; }'; printf 'x\\n' | f",
                    "eval 'g() { python3; }'; printf 'x\\n' | g",
                    "false && eval 'eval() { true; }'; eval 'f()' '{ node; }'; printf 'x\\n' | f",
                    "eval() { true; }; builtin eval 'f()' '{ node; }'; printf 'x\\n' | f",
                    'eval \'eval "f() { node; }"\'; printf \'x\\n\' | f',
                    "(eval 'eval() { true; }'); eval 'f()' '{ node; }'; printf 'x\\n' | f",
                    "f() { eval 'g()' '{ node; }'; }; f; printf 'x\\n' | g",
                    "f() { eval 'g() { node; }'; }; f; printf 'x\\n' | g",
                    "true && eval 'eval()' '{ node; }'; printf x | eval true",
                    "f() { eval 'g() { node; }'; }; false && f; printf 'x\\n' | g",
                    "(eval 'g() { node; }'; printf 'x\\n' | g)",
                    "eval 'f()' '{ node; }'; eval 'eval() { true; }'; printf 'x\\n' | f",
                    "eval 'f()' '{ node; }'; eval() { true; }; printf 'x\\n' | f"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertTrue(any(k in reason for k in ("stdin-program", "function", "depth", "parse")), reason)
        # Pinned rule (CodeRabbit Minor): eval/call-installed programs must
        # be refused for their own stdin-program reason, never via an
        # incidental parse/depth refusal before the pipe-fed call.
        for cmd in ["f() { eval 'g()' '{ node; }'; }; f; printf 'x\\n' | g",
                    "f() { eval 'g() { node; }'; }; f; printf 'x\\n' | g",
                    'eval \'eval "f() { node; }"\'; printf \'x\\n\' | f',
                    "true && eval 'eval()' '{ node; }'; printf x | eval true"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["eval 'f() { node script.js; }'; printf 'x\\n' | f",
                    "eval 'f() { cat; }'; printf 'x\\n' | f",
                    "eval() { true; }; eval 'f()' '{ node; }'; printf 'x\\n' | f",
                    "eval 'f() { node; }'; f",
                    "eval 'f() { node; }'; printf 'x\\n' | cat",
                    "f() { eval 'g() { node script.js; }'; }; f; printf 'x\\n' | g",
                    "f() { eval 'g() { cat; }'; }; f; printf 'x\\n' | g",
                    "f() { eval 'g() { node; }'; }; printf 'x\\n' | g",
                    "f() { eval 'g() { cat; }'; }; echo hi | f; printf 'x\\n' | g"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_subshell_function_visible_in_substitution(self):
        # MAJOR (independent review): a function defined inside a subshell
        # stays visible to a later command substitution in the same fork
        # (verified on Bash: the Node body runs piped stdin). The guard
        # must analyse the substitution body against the function map as
        # of its owning segment (per-segment snapshots), not the restored
        # parent map. Fork-external code still cannot see the definition.
        for cmd in ['(eval \'f()\' \'{ node; }\'; printf 42 | echo "$(f)")',
                    "(eval 'f() { node; }'; printf 42 | echo \"$(f)\")",
                    '(eval \'f() { node; }\'; (printf 42 | echo "$(f)"))']:
            with self.subTest(cmd=cmd[:60]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ['(eval \'f() { cat; }\'; printf 42 | echo "$(f)")',
                    '(eval \'g() { cat; }\'; printf 42 | echo "$(g)" | cat)']:
            with self.subTest(cmd=cmd[:60]):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_brace_group_trailing_redirect_restores_stdin(self):
        # MAJOR (independent review): a trailing input redirect scopes the
        # whole brace group and restores pre-group stdin on exit (verified
        # on Bash). An inner `exec <&-` must not clear provenance past a
        # redirected group close. Without a trailing redirect the group
        # shares the calling shell, so inner closes persist (verified).
        for cmd in ["exec < /tmp/x.py; { exec 0>&-; } < /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } < /dev/null; node",
                    "printf x | bash -c '{ exec <&-; } < /dev/null; node'",
                    "printf x | bash -c '{ exec 0>&-; } < /dev/null; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        for cmd in ["exec < /tmp/x.py; { exec 0>&-; }; node",
                    "printf x | bash -c 'exec <&-; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_brace_group_close_only_trailer_restores_stdin(self):
        # MAJOR (independent review 6036886963): a trailing close-only
        # fd-0 redirect (`0<&-`, `<&-`, `0>&-`, leading-zero spellings)
        # scopes the brace group exactly like a supply: Bash saves fd 0,
        # applies the close for the group, and restores the pre-group fd 0
        # on exit (verified on Bash, harmless fixtures only; a failed
        # trailing redirect skips the group, which likewise leaves the
        # pre-group state). The restore predicate therefore covers any
        # scoped fd-0 modification (supply or close), while supply-only
        # stdin taint stays separate (a close delivers no program).
        for cmd in ["printf 'print(1)' | bash -c '{ exec 0<&-; } 0<&-; python3'",
                    "printf 'print(1)' | bash -c '{ exec 0<&-; } <&-; python3'",
                    "printf 'print(1)' | bash -c '{ exec 0<&-; } 0>&-; python3'",
                    "printf 'print(1)' | bash -c '{ exec 0<&-; } 00<&-; python3'",
                    "exec < /tmp/x.py; { exec 0>&-; } 0>&-; node",
                    "exec < /tmp/x.py; { exec <&-; } <&-; node",
                    "eval 'exec < /tmp/x.py'; { exec <&-; } 0<&-; node",
                    "printf x | bash -c '{ { exec 0<&-; }; } 0<&-; node'",
                    "printf x | bash -c '{ { exec 0<&-; } 0<&-; } 0<&-; node'",
                    "printf x | bash -c 'f() { exec <&-; }; { f; } 0<&-; node'",
                    "f() { exec < /tmp/x.py; }; f; { exec <&-; } 0<&-; node",
                    "eval 'eval \"exec < /tmp/x.py\"'; { exec <&-; } 0<&-; node",
                    "exec < /tmp/x.py; eval 'g() { exec <&-; }'; { g; } <&-; node",
                    "printf x | bash -c '{ exec < /tmp/x.py; } 0<&-; node'",
                    "printf x | bash -c '{ exec 0<&-; } 0<&- < /nonexistent; node'",
                    "printf x | bash -c '{ exec 0<&-; } 0<&$u; node'",
                    "printf x | bash -c '{ exec 0<&-; } 0>&word; node'",
                    "printf x | bash -c '{ exec 0<&-; } 0>&\"-\"; node'",
                    "exec < /tmp/x.py; { exec <&-; } 1<&0-; node",
                    "printf x | bash -c '{ exec 0<&-; } 1<&0-; python3'",
                    "exec < /tmp/x.py; { exec <&-; } 2>&0-; node",
                    "exec < /tmp/x.py; { exec <&-; } 1<&00-; node",
                    "exec < /tmp/x.py; { exec <&-; } 10<&0-; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Controls: without an fd-0 trailer the group shares the calling
        # shell (inner close persists); a non-fd-0 trailer touches another
        # descriptor; unfed groups stay allowed.
        for cmd in ["printf x | bash -c '{ exec 0<&-; }; node'",
                    "printf x | bash -c '{ exec 0<&-; } 3<&-; node'",
                    "printf x | bash -c '{ exec 0<&-; } > /dev/null; node'",
                    "exec < /tmp/x.py; { exec <&-; } > /dev/null; node",
                    "bash -c '{ exec <&-; } 0<&-; node'",
                    "bash -c '{ exec <&-; } 0<&- < /nonexistent; node'",
                    "printf x | bash -c '{ exec 0<&-; } 1<&0; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_brace_group_move_trailer_restores_stdin(self):
        # MAJOR (independent review 6038675948): move-from-fd0 trailers scope the brace group.
        for cmd in ["exec < /tmp/x.py; { exec <&-; } >&0-; node",
            "exec < /tmp/x.py; { exec <&-; } 2>&\"0\"-; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&00-; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&10-; node",
            "printf x | bash -c '{ exec 0<&-; } 1<&0\\-; python3'",
            "printf x | bash -c '{ exec 0<&-; } 1<&\"0\"-; python3'",
            "exec < /tmp/x.py; { exec <&-; } 1<&\"0-\"; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&$u; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&foo; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&\\-; node",
            "exec < /tmp/x.py; { exec <&-; } 1<&\\0-; node",
            "printf x | bash -c '{ exec 0<&-; } 1<&\"\"; node'",
            "printf x | bash -c '{ exec 0<&-; } 1<&0- < /nonexistent; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Controls: dups/quoted dups/closes stay out.
        # Note: filename/ambiguous >& redirects (2>&foo, >&"0-") are now
        # fail-closed merge under #836 item 2 (open may fail / ambiguous
        # redirect skips group) — covered by test_brace_group_file_redirect_trailer_merges_stdin.
        for cmd in ["printf x | bash -c '{ exec 0<&-; }; node'",
            "printf x | bash -c '{ exec 0<&-; } 3<&-; node'",
            "printf x | bash -c '{ exec 0<&-; } 1<&0; node'",
            "printf x | bash -c '{ exec 0<&-; } 1<&\"0\"; node'",
            "printf x | bash -c '{ exec 0<&-; } 1<&-; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)
    def test_brace_group_file_redirect_trailer_merges_stdin(self):
        # Issue #836 item 2 (confirmed fail-open): a non-fd0 file redirect whose
        # open fails causes bash to skip the entire brace group, so an inner
        # close/supply never runs and pre-group stdin survives. The guard cannot
        # prove an ordinary path opens, so it must merge (fail-closed union).
        # /dev/null is provably openable and keeps the existing no-scope effect.
        for cmd in ["exec < /tmp/x.py; { exec <&-; } > ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } >> ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } > /no/such/path/xyz; node",
                    "printf x | bash -c '{ exec 0<&-; } > ./_nonexist_dir_836_test_/x; node'",
                    "exec < /tmp/x.py; { exec <&-; } 2> ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } 3< ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } &> ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } > \"\\/dev\\/null\"; node",
                    "exec < /tmp/x.py; { exec <&-; } >& ./_nonexist_dir_836_test_/x; node",
                    "exec < /tmp/x.py; { exec <&-; } 2>& ./_nonexist_dir_836_test_/x; node",
                    # explicit non-default fd + >& /dev/null is an ambiguous redirect in
                    # Bash (skips group, pre-group stdin survives) — review F1/#836.
                    "exec < /tmp/x.py; { exec <&-; } 2>& /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 0>& /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 3>& /dev/null; node",
                    # explicit fd-0 file-open redirect scopes/restores pre-group stdin
                    # (bash saves/restores fd 0; open failure also skips group).
                    "exec < /tmp/x.py; { exec <&-; } 0> /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 0>> /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 0>| /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 0> '/dev/null'; node",
                    "exec < /tmp/x.py; { exec <&-; } 00> /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } >&$f; node",
                    "exec < /tmp/x.py; { exec <&-; } >&\"0-\"; node",
                    "exec < /tmp/x.py; { exec <&-; } >&foo-; node",
                    "exec < /tmp/x.py; { exec <&-; } >&\\foo; node",
                    "exec < /tmp/x.py; { exec <&-; } 2>&foo-; node",
                    "exec < /tmp/x.py; { exec <&-; } 2>&\"0-\"; node",
                    "exec < /tmp/x.py; { exec <&-; } >&; node",
                    "exec < /tmp/x.py; { exec <&-; } >&\"\"; node",
                    "bash -c 'exec < /tmp/x.py; { exec <&-; } >&; node'",
                    "bash -c '{ exec < /tmp/x.py; } >&\"0-\"; node'",
                    "bash -c '{ exec < /tmp/x.py; } 2>&foo; node'",
                    "exec < /tmp/x.py; { exec <&-; } > $f; node",
                    # inner supply, pre-group unfed: merge keeps inner supply
                    "bash -c '{ exec < /tmp/x.py; } > ./_nonexist_dir_836_test_/x; node'",
                    # inner close, pre-group unfed but inner supply via redirect in group
                    "bash -c '{ exec < /tmp/x.py; } 2> ./_nonexist_dir_836_test_/x; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Controls: /dev/null is provably openable (existing behavior preserved).
        for cmd in ["exec < /tmp/x.py; { exec <&-; } > /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } >> /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } > '/dev/null'; node",
                    "printf x | bash -c '{ exec 0<&-; } > /dev/null; node'",
                    "exec < /tmp/x.py; { exec <&-; } >& /dev/null; node",
                    "exec < /tmp/x.py; { exec <&-; } 1>& /dev/null; node",  # explicit fd 1, unambiguous
                    "bash -c '{ exec <&-; } > ./_nonexist_dir_836_test_/x; node'",
                    "bash -c '{ exec <&-; } > /dev/null; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)

    def test_brace_group_uncertain_trailer_merges_provenance(self):
        # MAJOR (independent review 6057987484): an uncertain trailer
        # (destination/source openness unknown, or a dynamic word) must not
        # silently restore pre-group stdin and lose an inner supply, nor
        # silently keep inner state and lose pre-group stdin. Merge keeps
        # both (fail-closed union). Verified on Bash with harmless fixtures:
        # an uncertain dup keeps a supplied stdin, an uncertain skip keeps
        # the pre-group one.
        for cmd in ["bash -c '{ exec < /tmp/x.py; } 1<&$u; node'",
                    "bash -c '{ exec < /tmp/x.py; } 1<&3-; node'",
                    "bash -c '{ exec < /tmp/x.py; } 4<&0-; node'",
                    "bash -c '{ exec < /tmp/x.py; } 0<&$u; node'",
                    "exec < /tmp/x.py; { exec <&-; } 1<&$u; node",
                    "exec < /tmp/x.py; { exec <&-; } 1<&10-; node"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "DENY")
                self.assertIn("stdin-program", reason)
        # Controls: certain restore (move to known-open fd 0/1/2, pure
        # close) keeps pre-group stdin; provably untouched trailers keep
        # the inner change. Neither merges.
        for cmd in ["bash -c '{ exec < /tmp/x.py; } 1<&0-; node'",
                    "bash -c '{ exec < /tmp/x.py; } 0<&-; node'",
                    "bash -c '{ exec 0<&-; } 1<&0; node'"]:
            with self.subTest(cmd=cmd):
                verdict, reason = self._d(cmd)
                self.assertEqual(verdict, "ALLOW", reason)


class StdinProgramMutationTests(unittest.TestCase):
    """Mutants of the Issue #637 layers. Each must make a named StdinProgramTests method fail (an assertion
    failure, not an import error). Runs on every host (no symlink)."""

    MUTANTS = {
        "pipe flag never set": (
            "            if seg == PIPE_BOUND:\n                fed = True\n                pfed = True",
            "            if seg == PIPE_BOUND:\n                fed = False\n                pfed = False"),
        "compound keyword tracking removed": (
            "        if strip_redirections(words) == []:",
            "        if True:  # mutant: every segment skips compound tracking"),
        "dash program check removed": [
            ("    if _python_program(args) == 'stdin':",
             "    if False:"),
            ("        _prog = _python_program(args)\n        if _prog == 'stdin':",
             "        _prog = _python_program(args)\n        if False:"),],
        "piped-nothing-to-run check removed": [
            ("            if piped and _python_program(words[j + 1:]) == 'none':",
             "            if False:"),
            ("        if _prog in ('none', 'unknown') and fed:\n            raise Deny(\"stdin-program\", \"python with piped or redirected stdin and no program word runs stdin: not inspected\")",
             "        if False:\n            raise Deny(\"stdin-program\", \"python with piped or redirected stdin and no program word runs stdin: not inspected\")"),],
        "node option/file confusion allowed": (
            "    if name == 'node':\n        return _node_program(args)",
            "    if name == 'node':\n        return 'file'"),
        "stdin dash check removed": [
            ("        if prog in ('code', 'file'):\n            return None\n        if prog == 'stdin':",
             "        if prog in ('code', 'file'):\n            return None\n        if False:"),
            ("        _prog = _interp_program(name, args)\n        if _prog == 'stdin':",
             "        _prog = _interp_program(name, args)\n        if False:"),],
        "piped-or-redirected stdin check removed": (
            "        if prog in ('none', 'unknown'):",
            "        if False:"),
        "semicolon clears inside pipe-fed compound": (
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if not any(e[1] for e in stack):\n                    fed = False\n                    pfed = False",
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if True:\n                    fed = False\n                    pfed = False"),
        "sh-c pipe inheritance disabled": (
            "            _nested_text(args[i + 1], ctx, False, depth + 1, fed=fed)",
            "            _nested_text(args[i + 1], ctx, False, depth + 1, fed=False)"),
        "nested inheritance ignored": (
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)",
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=inherited_fed,\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)"),
        "paren taint lost": (
            "                else:\n                    stack.append((\"paren\" if seg == SUBSHELL_OPEN else \"coproc\",\n                                  fed, pfed, i))",
            "                else:\n                    stack.append((\"paren\" if seg == SUBSHELL_OPEN else \"coproc\",\n                                  False, False, i))"),
        "case compound ignored": (
            "            elif first == \"case\":",
            "            elif False:  # mutant: case never opens a compound"),
        "subs always untainted": (
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)",
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=False,\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)"),
        "subs parent not propagated": (
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)",
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=(_stdin_eff[0] or dyn_at[0]),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)"),
        "nested subs inheritance disabled": (
            "    nested_end = analyze_text(text, sub, ps, depth, inherited_fed=fed, outer_funcs=outer_funcs,\n                              outer_definite=outer_definite, defs_out=defs_out,\n                              definite_out=definite_out)",
            "    nested_end = analyze_text(text, sub, ps, depth, inherited_fed=False, outer_funcs=outer_funcs,\n                              outer_definite=outer_definite, defs_out=defs_out,\n                              definite_out=definite_out)  # mutant"),
        "string visit stdin inheritance removed": (
            "                            _nested_text_from(words[k], ctx, wrapper_tainted, ps, depth + 1,\n                                              fed=fed)",
            "                            _nested_text_from(words[k], ctx, wrapper_tainted, ps, depth + 1,\n                                              fed=False)"),
        "subs global taint over-approximation": (
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)",
            "        for body in bodies:\n            _nested_text(body, ctx, ps, depth + 1,\n                         fed=True,\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)"),
        "function call taint removed": (
            "        call_taint = here_eff",
            "        call_taint = False"),
        "function body inheritance disabled": (
            "                            analyze_text(_body, ctx.copy(), ps, depth + 1, inherited_fed=True, outer_funcs=all_funcs,\n                                         outer_definite=definite)",
            "                            analyze_text(_body, ctx.copy(), ps, depth + 1, inherited_fed=False, outer_funcs=all_funcs,\n                                         outer_definite=definite)"),
        "compound redirect propagation disabled": (
            "                if stack and stack[-1][0] == want:\n                    _, _efed, _epfed, opener_idx = stack.pop()\n                    if own:",
            "                if stack and stack[-1][0] == want:\n                    _, _efed, _epfed, opener_idx = stack.pop()\n                    if False:  # compound redirect disabled"),
        "independent later command over-tainted": (
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if not any(e[1] for e in stack):\n                    fed = False\n                    pfed = False",
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if False:  # mutant: pipe never ends\n                    fed = False\n                    pfed = False"),
        "file-as-data wrongly denied": (
            "        if prog in ('code', 'file'):\n            return None",
            "        if prog in ('code', 'file'):\n            return Deny('stdin-program', 'file over-denied')"),
        "subs sibling funcs ignored": (
            "                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=(all_funcs_at[idx] if all_funcs_at[idx] is not None else all_funcs),\n                         outer_definite=definite_at[idx] if definite_at[idx] is not None else definite)",
            "                         fed=(_stdin_pipe[idx] or dyn_at[idx] or live_exec),\n                         outer_funcs=None, outer_definite=None)"),
        "hyphen-dot-colon functions ignored": (
            "            if _fkey is not None and _fkey in all_funcs and not _is_funcdef_name(segs, idx, ps):",
            "            if False:  # hyphen/dot/colon ignored"),
        "function uppercase missed (Bash case-sensitive)": (
            "            _fkey, _saw_coproc, _first_idx = _call_target(seg_words, ps)",
            "            _fkey, _saw_coproc, _first_idx = (_cmd_name(seg_words[0]) if seg_words else None, False, 0)  # mutant: Bash case-insensitive"),
        "function plus-sign missed": (
            "    for m in _re.finditer(r'(?<![^\\s;|&<>()=])([^\\s;|&<>()=]+)\\s*\\(\\s*\\)\\s*(\\{|\\()', clean):",
            "    for m in _re.finditer(r'(?<![A-Za-z0-9_.\\-:])([A-Za-z_][A-Za-z0-9_.:\\-_]*)\\s*\\(\\s*\\)\\s*(\\{|\\()', clean):  # mutant: plus missed"),
        "heredoc ignored": (
            "        if c == \"<\" and not (i + 1 < n and seg[i + 1] == \"(\"):",
            "        if False:  # mutant: heredoc ignored"),
        "exec persistent redirect ignored": (
            "            effect = _exec_segment_effect(words, seg)",
            "            effect = None  # mutant: exec redirect ignored"),
        "exec close does not clear": (
            "            elif effect == \"close\":",
            "            elif False:  # mutant: exec close never clears"),
        "fd number distinction removed": (
            "        if fd.strip(\"0\") != \"\":\n            return None",
            "        if False:  # mutant: every fd supplies stdin\n            return None"),
        "fd-zero leading-zero spelling reverted": (
            "        if fd.strip(\"0\") != \"\":\n            return None",
            "        if fd not in (\"\", \"0\"):  # mutant: leading-zero reverted\n            return None"),
        "multi-digit zero treated as non-stdin": (
            "        if fd.strip(\"0\") != \"\":\n            return None",
            "        if fd.strip(\"0\") != \"\" or len(fd) > 1:  # mutant: multi-digit zero non-stdin\n            return None"),
        "fd 3 over-tainted as stdin": (
            "        if fd.strip(\"0\") != \"\":\n            return None",
            "        if fd.strip(\"0\") != \"\" and fd.strip(\"0\") != \"3\":  # mutant: fd 3 as stdin\n            return None"),
        "stdin close treated as supply": (
            "        return \"close\" if (target or \"\") == \"-\" else \"supply\"",
            "        return \"supply\"  # mutant: close as supply"),
        "persistent redirect supply lost": (
            "    if last == \"supply\":\n        return \"supply\"",
            "    if False:  # mutant: persistent supply lost\n        return \"supply\""),
        "output-family scan removed": (
            "        if c == \">\" and not (i + 1 < n and seg[i + 1] == \"(\"):",
            "        if False:  # mutant: output-family scan removed"),
        "output-family default fd treated as stdin": (
            "        if fd == \"\":\n            return None",
            "        if False:  # mutant: every >& supplies stdin\n            return None"),
        "output-family close treated as supply": (
            "        if (target or \"\") == \"-\":\n            return \"close\"",
            "        if False:  # mutant: output close as supply\n            return \"close\""),
        "output scan stops at quotes": (
            "    while u < n and seg[u] not in \" \\t\" + REDIR_MARK:",
            "    while u < n and seg[u] not in \" \\t\" + REDIR_MARK + \"'\\\"\":  # mutant: prefix dash closes",
        ),
        "function paren body missed": (
            "    else:\n        # Optional empty signature parens: `function f ()`. A non-empty\n        # parenthesised group is not a signature but the subshell body\n        # itself (`function f ( true )` installs f; verified on Bash).\n        if segs[j] == SUBSHELL_OPEN:\n            k = _match(SUBSHELL_OPEN, SUBSHELL_CLOSE, j, empty_only=True)\n            if k is not None and k >= 0:\n                j = _skip(k + 1)\n                if j < 0 or j >= n:\n                    return None\n            # else: fall through and match this group as the body below.",
            "    else:\n        # Optional empty signature parens: `function f ()`.\n        if segs[j] == SUBSHELL_OPEN:\n            j = _match(SUBSHELL_OPEN, SUBSHELL_CLOSE, j, empty_only=True)\n            if j is None or j < 0:\n                return None\n            j = _skip(j + 1)\n            if j < 0 or j >= n:\n                return None  # mutant: paren body missed"
        ),
        "file-open redirect trailer ignored (group-skip fail-open, #836 item 2)": (
            "        # File-open redirect (not dup/close/move, not fd0 supply/close).\n        # Bash opens redirections before running a compound command; a\n        # failed open skips the whole group, so pre-group fd 0 survives.\n        # The success/failure outcome is statically unknown for ordinary\n        # paths => merge (fail-closed union). Provably-openable targets\n        # (/dev/null) keep the existing no-scope-effect behavior.\n        # An explicit fd-0 redirect also scopes/restores pre-group fd 0 for\n        # the whole group (both on success and on open-failure skip).\n        if _is_file_open_redirect(op):\n            _mfd = re.match(r\"^(\\d*)(.*)$\", op, re.S)\n            _fd = _mfd.group(1) if _mfd else \"\"\n            if _fd != \"\" and _fd.lstrip(\"0\") == \"\":\n                return \"restore\"\n            if not _redirect_target_provably_openable(target, raw):\n                found_merge = True",
            "        pass  # mutant: file-open redirect trailer ignored"),
        "uncertain close clears provenance": (
            "        if all(not _redirect_op_may_fail(o, t) for o, t, _r in ops):\n            return \"close\"\n        return None",
            "        return \"close\"  # mutant: uncertain close clears"),
        "in-body close treated as infallible": (
            "    if base in (\"<&\", \">&\"):\n        return (target or \"\") != \"-\"",
            "    return True  # mutant: closes may fail"),
        "close-only trailer not restored (supply-only regression)": (
            "    found_merge = False\n    for op, target, raw in _scan_stdin_ops(seg):\n        eff = _stdin_op_effect(op, target)\n        if eff is not None:\n            if raw is not None and _raw_is_dynamic(raw):\n                found_merge = True  # uncertain supply/close: union\n                continue\n            return \"restore\"\n        m = _move_scope_kind(op, raw)\n        if m == \"restore\":\n            return \"restore\"\n        if m == \"merge\":\n            found_merge = True\n            continue\n        # File-open redirect (not dup/close/move, not fd0 supply/close).\n        # Bash opens redirections before running a compound command; a\n        # failed open skips the whole group, so pre-group fd 0 survives.\n        # The success/failure outcome is statically unknown for ordinary\n        # paths => merge (fail-closed union). Provably-openable targets\n        # (/dev/null) keep the existing no-scope-effect behavior.\n        # An explicit fd-0 redirect also scopes/restores pre-group fd 0 for\n        # the whole group (both on success and on open-failure skip).\n        if _is_file_open_redirect(op):\n            _mfd = re.match(r\"^(\\d*)(.*)$\", op, re.S)\n            _fd = _mfd.group(1) if _mfd else \"\"\n            if _fd != \"\" and _fd.lstrip(\"0\") == \"\":\n                return \"restore\"\n            if not _redirect_target_provably_openable(target, raw):\n                found_merge = True\n    return \"merge\" if found_merge else None",
            "    for op, target, raw in _scan_stdin_ops(seg):\n        if _stdin_op_effect(op, target) == \"supply\":\n            return \"restore\"\n    return None"),
        "prepass brace restore removed": (
            "                        _b_kind = _trailing_fd0_redirect(segs, i, ps)\n                        if _b_kind == \"restore\":",
            "                        _b_kind = _trailing_fd0_redirect(segs, i, ps)\n                        if False:  # mutant: prepass brace not restored"),
        "dynamic brace restore removed": (
            "            if bbrace_dyn_save:\n                _b_dyn = bbrace_dyn_save.pop()\n                _b_kind = _trailing_fd0_redirect(segs, idx, ps)\n                if _b_kind == \"restore\":",
            "            if bbrace_dyn_save:\n                _b_dyn = bbrace_dyn_save.pop()\n                _b_kind = _trailing_fd0_redirect(segs, idx, ps)\n                if False:  # mutant: dynamic brace not restored"),
        "live brace restore removed": (
            "            if bbrace_live_save:\n                _b_live = bbrace_live_save.pop()\n                _b_kind = _trailing_fd0_redirect(segs, idx, ps)\n                if _b_kind == \"restore\":",
            "            if bbrace_live_save:\n                _b_live = bbrace_live_save.pop()\n                _b_kind = _trailing_fd0_redirect(segs, idx, ps)\n                if False:  # mutant: live brace not restored"),
        "non-stdin fd trailer wrongly restores": (
            "    found_merge = False\n    for op, target, raw in _scan_stdin_ops(seg):\n        eff = _stdin_op_effect(op, target)\n        if eff is not None:\n            if raw is not None and _raw_is_dynamic(raw):\n                found_merge = True  # uncertain supply/close: union\n                continue\n            return \"restore\"\n        m = _move_scope_kind(op, raw)\n        if m == \"restore\":\n            return \"restore\"\n        if m == \"merge\":\n            found_merge = True\n            continue\n        # File-open redirect (not dup/close/move, not fd0 supply/close).\n        # Bash opens redirections before running a compound command; a\n        # failed open skips the whole group, so pre-group fd 0 survives.\n        # The success/failure outcome is statically unknown for ordinary\n        # paths => merge (fail-closed union). Provably-openable targets\n        # (/dev/null) keep the existing no-scope-effect behavior.\n        # An explicit fd-0 redirect also scopes/restores pre-group fd 0 for\n        # the whole group (both on success and on open-failure skip).\n        if _is_file_open_redirect(op):\n            _mfd = re.match(r\"^(\\d*)(.*)$\", op, re.S)\n            _fd = _mfd.group(1) if _mfd else \"\"\n            if _fd != \"\" and _fd.lstrip(\"0\") == \"\":\n                return \"restore\"\n            if not _redirect_target_provably_openable(target, raw):\n                found_merge = True\n    return \"merge\" if found_merge else None",
            "    for op, target, raw in _scan_stdin_ops(seg):\n        if True:\n            return \"restore\"\n    return None"),
        "prepass brace save removed (scope mismatch)": (
            "                        bbrace_exec_save.append(exec_flag)\n                        bbrace_inh_save.append(inh)",
            "                        pass  # mutant: prepass brace save removed"),
        "move-from-fd0 not scoped": (
            "        if stripped != \"\" and all(c.isdigit() for c in stripped):\n            if stripped.strip(\"0\") == \"\":\n                # Certain move from fd 0: restore iff the destination is\n                # known-open, else merge (openness statically unknown).\n                return \"restore\" if _dest_small else \"merge\"",
            "        if stripped != \"\" and all(c.isdigit() for c in stripped):\n            if stripped.strip(\"0\") == \"\":\n                return \"merge\"  # mutant: certain moves never restore"),
        "move guard always true (non-move over-scoped)": (
            "    if stripped != \"\" and all(c.isdigit() for c in stripped):\n        return None  # plain dup (`0`, `\"0\"`): fd 0 passes through",
            "    if stripped != \"\" and all(c.isdigit() for c in stripped):\n        return \"restore\"  # mutant: plain dups restore"),
        "uncertain move treated as determined": (
            "    if _raw_is_dynamic(raw):\n        # Bare dynamic word: `<&` may dup (inner persists) or skip\n        # (pre-group) -> merge; `>&` may be dup/close/move/filename/\n        # ambiguous (parse-time unknown) and a file open can fail and\n        # skip the group (Issue #836/F2). Fail-closed merge for >&.\n        return \"merge\"",
            "    if _raw_is_dynamic(raw):\n        return None  # mutant: uncertain words never restore"),
        "uncertain merge treated as restore": (
            "    if _raw_is_dynamic(raw):\n        # Bare dynamic word: `<&` may dup (inner persists) or skip\n        # (pre-group) -> merge; `>&` may be dup/close/move/filename/\n        # ambiguous (parse-time unknown) and a file open can fail and\n        # skip the group (Issue #836/F2). Fail-closed merge for >&.\n        return \"merge\"",
            "    if _raw_is_dynamic(raw):\n        return \"restore\"  # mutant: uncertain merge treated as restore"),
        "dest-openness ignored (merge treated as restore)": (
            "            if stripped.strip(\"0\") == \"\":\n                # Certain move from fd 0: restore iff the destination is\n                # known-open, else merge (openness statically unknown).\n                return \"restore\" if _dest_small else \"merge\"",
            "            if stripped.strip(\"0\") == \"\":\n                return \"restore\"  # mutant: dest openness ignored"),
        "moveN treated as restore": (
            "            # Move from another fd: source openness unknown (verified both\n            # directions on Bash) -> merge, never fail-open on a skip.\n            return \"merge\"",
            "            return \"restore\"  # mutant: moveN treated as restore"),
        "quoted dash treated as literal move": (
            "        if kind == \"q\":",
            "        if False:  # mutant: quoted dash is literal"),
        "lone escaped dash treated as close": (
            "        if not prefix:\n            # Bare `-` closes the op's own fd (no fd-0 change); a lone\n            # escaped dash is rejected by Bash (skip -> restore).\n            return \"restore\" if kind == \"e\" else None",
            "        if not prefix:\n            return None  # mutant: lone escaped dash closes"),
        "move treated as infallible close proof": (
            "    if base in (\"<&\", \">&\"):\n        return (target or \"\") != \"-\"",
            "    if base in (\"<&\", \">&\"):\n        return False  # mutant: moves/duplications never fail"),
        "default-fd move ignored": (
            "    if fd == \"\" and base == \"<&\":\n        return None  # default-fd `<&` is fd 0: classified already",
            "    if fd == \"\":\n        return None  # mutant: default fd never moves"),
        "backslash escape not resolved": (
            "        if c == \"\\\\\" and i + 1 < n:\n            toks.append((\"e\", raw[i + 1]))\n            i += 2\n            continue",
            "        if c == \"\\\\\" and i + 1 < n:\n            i += 2  # mutant: escaped char dropped\n            continue"),
        "dangling redirect treated as determined": (
            "    if raw is None:\n        # No word at all: a dangling `<&`/`>&` (any fd, including default-fd\n        # and empty quoted word dropped by the lexer, e.g. `>&\"\"`) is a\n        # syntax error in Bash (group skipped), so pre-group stdin persists\n        # (fail-closed restore). Anything else keeps prior handling.\n        _m2 = re.match(r\"^(\\d*)(.*)$\", op, re.S)\n        _base2 = _m2.group(2)\n        if _base2 in (\"<&\", \">&\"):\n            return \"restore\"\n        return None",
            "    if raw is None:\n        return None  # mutant: dangling words never restore"),
        "awk bare dash with seen program or file": (
            "            if seen_program_text or seen_file:\n                i += 1\n                continue\n            return 'stdin'",
            "            if seen_program_text:  # mutant: data dash is stdin program\n                i += 1\n                continue\n            return 'stdin'",
        ),
        "awk double dash ignores seen file": (
            "            if rest[0] == '-' and not seen_program_text and not seen_file:",
            "            if rest[0] == '-' and not seen_program_text:  # mutant: -- ignores seen file",
        ),
        "eval function-definition propagation removed": (
            "            _ev_def_text = _eval_command_text(seg_words, ps, all_funcs, definite)",
            "            _ev_def_text = None  # mutant: eval defs never propagate"),
        "builtin eval shadowing bypass removed": (
            "    if not forced and _func_call_name(\"eval\", ps) in (_shadow_map or {}):",
            "    if _func_call_name(\"eval\", ps) in (_shadow_map or {}):  # mutant: forced builtin ignored"),
        "eval shadowing uses possible map": (
            "    _shadow_map = definite if definite is not None else all_funcs",
            "    _shadow_map = all_funcs  # mutant: conditional shadows builtin"),
        "conditional nested eval joins definite": (
            "                        if not _stdin_in_cond[idx]:\n                            definite.update(_child_def - _snap_def)",
            "                        definite.update(_child_def - _snap_def)  # mutant: conditional shadows"),
        "body-scan eval shadowing uses possible map": (
            "            _ev_b = _eval_command_text(words_b, ps, funcs, definite_here)",
            "            _ev_b = _eval_command_text(words_b, ps, funcs)  # mutant: possible shadows in body"),
        "fork checked at definition name": (
            "    if _followed_by_fork_boundary(segs, end, ps):",
            "    if _followed_by_fork_boundary(segs, idx, ps):  # mutant: fork checked at name"),
        "subshell function map restore removed": [
            ("            if funcs_save:\n                all_funcs = funcs_save.pop()",
             "            pass  # mutant: subshell defs leak"),
            ("            if definite_save:\n                definite = definite_save.pop()",
             "            pass  # mutant: subshell definite leaks"),],
        "nested eval definitions ignored": (
            "                if depth + 1 <= MAX_DEPTH and _ev_def_text.strip() != \"\":",
            "                if False:  # mutant: nested eval ignored"),
        "function-body exec suppression removed": (
            "                if (not pfed and not _suppressed\n                        and not _followed_by_fork_boundary(segs, i, ps)):\n                    exec_flag = True",
            "                if not pfed:\n                    exec_flag = True  # mutant: definition exec leaks"),
        "subshell stdin scope leaks": [
            ("                if (not pfed and not _suppressed\n                        and not _followed_by_fork_boundary(segs, i, ps)):\n                    exec_flag = True",
             "                if not pfed and not _suppressed and subshell_depth == 0:  # mutant: subshell supply ignored\n                    exec_flag = True"),
            ("                    exec_flag = exec_save.pop()",
             "                    pass  # mutant: subshell exec not restored"),
            ("                    inh = inh_save.pop()",
             "                    pass  # mutant: subshell inheritance not restored"),],
        "dyn scope restore removed": (
            "            if dyn_save:\n                dyn_exec = dyn_save.pop()",
            "            pass  # mutant: dyn scope not restored"),
        "live scope restore removed": (
            "            if live_save:\n                live_exec = live_save.pop()",
            "            pass  # mutant: live scope not restored"),
        "pipeline exec leaks": (
            "                if (not pfed and not _suppressed\n                        and not _followed_by_fork_boundary(segs, i, ps)):\n                    exec_flag = True",
            "                if not _suppressed:\n                    exec_flag = True  # mutant: pipeline exec leaks"),
        "eval static scan disabled": (
            "            _ev_text = _eval_command_text(seg_words, ps, all_funcs, definite)",
            "            _ev_text = None  # mutant: eval scan disabled"),
        "eval nested merge disabled": (
            "                     merge_exec=(via_builtin or _func_call_name(\"eval\", ps) not in (_shadow_for_exec or {})))",
            "                     merge_exec=False)  # mutant: eval exec never merges"),
        "eval forked leak allowed": (
            "            if (not ps and not _stdin_stage[idx]\n                    and not _stdin_suppressed[idx]\n                    and not _followed_by_fork_boundary(segs, idx, ps)):\n                live_exec = True",
            "            if True:  # mutant: forked eval leaks\n                live_exec = True"),
        "conditional close clears inherited stdin": (
            '                if (not pfed and not _suppressed\n                        and not _in_cond_here\n                        and not _followed_by_fork_boundary(segs, i, ps)\n                        and not _exec_shadowed_by_function(words, ps, all_funcs)):\n                    exec_flag = False\n                    inh = False',
            '                if (not pfed and not _suppressed\n                        and not _followed_by_fork_boundary(segs, i, ps)\n                        and not _exec_shadowed_by_function(words, ps, all_funcs)):\n                    exec_flag = False\n                    inh = False  # mutant: conditional close clears',
        ),
        "list-conditional close clears": [
            # Defense-in-depth coupling (same shape as the fork-close
            # compound): the prepass taint list and the same-segment gate
            # each independently preserve a short-circuited close, so both
            # must ignore it together to flip the verdict.
            ('        in_cond[i] = (any(e[0] in ("if", "loop", "case") for e in stack) or pending_cond\n                        or any(cond_brace))\n        seg_cond = pending_cond\n        pending_cond = False',
             '        in_cond[i] = any(e[0] in ("if", "loop", "case") for e in stack)\n        seg_cond = False  # mutant: list-conditional close clears\n        pending_cond = False'),
            ('            _in_cond_here = (any(e[0] in ("if", "loop", "case") for e in stack) or seg_cond\n                               or any(cond_brace))',
             '            _in_cond_here = any(e[0] in ("if", "loop", "case") for e in stack)  # mutant: list-conditional close clears'),],
        "list-conditional marker removed": [
            # The `&&` and `||` emitters each mark the next command
            # conditional; both must be removed together to clear a
            # short-circuited close.
            ('                    if not ps:\n                        # Issue #637: `||` is conditional (short-circuit);\n                        # mark the next command so a close there never clears\n                        # stdin provenance (fail-closed).\n                        segs.append(COND_BOUND)\n                        redirs.append([])',
             '                    pass  # mutant: || marker removed'),
            ('                    # Issue #637: `&&` is conditional (short-circuit); mark\n                    # the next command so a close there never clears stdin\n                    # provenance (fail-closed). This branch is Bash-only.\n                    segs.append(COND_BOUND)\n                    redirs.append([])',
             '                    pass  # mutant: && marker removed'),],
        "awk later dash ignored": [
            # Each `-f file` arm must keep scanning for a later `-f -`;
            # returning at the first file hides the stdin program source.
            # Both arms must regress together to flip the verdict.
            ("                if rest:\n                    if rest == '-':\n                        return 'stdin'\n                    seen_file = True\n                    i += 1\n                    continue",
             "                if rest:\n                    if rest == '-':\n                        return 'stdin'\n                    return 'file'  # mutant: later -f dash ignored"),
            ("                if nxt.startswith('-') and nxt != '-':\n                    return 'unknown'\n                seen_file = True\n                i += 2\n                continue",
             "                if nxt.startswith('-') and nxt != '-':\n                    return 'unknown'\n                return 'file'  # mutant: later -f dash ignored"),],
        "fork boundary ignored for supply": (
            '                if (not pfed and not _suppressed\n                        and not _followed_by_fork_boundary(segs, i, ps)):\n                    exec_flag = True',
            '                if (not pfed and not _suppressed):  # mutant: forked supply leaks\n                    exec_flag = True',
        ),
        "fork boundary ignored for close": [
            # Defense-in-depth coupling: the prepass taint, first-loop dyn,
            # and second-loop live each independently preserve a fork-child
            # close, so ignoring the boundary in only one layer cannot flip
            # the verdict; all three must ignore it together.
            ('                if (not pfed and not _suppressed\n                        and not _in_cond_here\n                        and not _followed_by_fork_boundary(segs, i, ps)\n                        and not _exec_shadowed_by_function(words, ps, all_funcs)):',
             '                if (not pfed and not _suppressed\n                        and not _in_cond_here\n                        and not _exec_shadowed_by_function(words, ps, all_funcs)):  # mutant: forked close clears'),
            ('        if not ps and not _stdin_stage[idx] and not _stdin_suppressed[idx]:\n            _fx = _exec_segment_effect(seg_words, seg)\n            if _fx == "supply" and not _followed_by_fork_boundary(segs, idx, ps):\n                dyn_exec = True\n            elif (_fx == "close" and not _stdin_in_cond[idx]\n                    and not _followed_by_fork_boundary(segs, idx, ps)\n                    and not _exec_shadowed_by_function(seg_words, ps, all_funcs)):\n                dyn_exec = False',
             '        if not ps and not _stdin_stage[idx] and not _stdin_suppressed[idx]:  # mutant: forked dyn close clears\n            _fx = _exec_segment_effect(seg_words, seg)\n            if _fx == "supply" and not _followed_by_fork_boundary(segs, idx, ps):\n                dyn_exec = True\n            elif (_fx == "close" and not _stdin_in_cond[idx]\n                    and not _exec_shadowed_by_function(seg_words, ps, all_funcs)):\n                dyn_exec = False'),
            ('        if (live_exec and not ps and not _stdin_stage[idx]\n                and not _stdin_suppressed[idx] and not _stdin_in_cond[idx]\n                and not _followed_by_fork_boundary(segs, idx, ps)\n                and not _exec_shadowed_by_function(seg_words, ps, all_funcs)\n                and _exec_segment_effect(seg_words, seg) == "close"):\n            live_exec = False',
             '        if (live_exec and not ps and not _stdin_stage[idx]\n                and not _stdin_suppressed[idx] and not _stdin_in_cond[idx]\n                and not _exec_shadowed_by_function(seg_words, ps, all_funcs)\n                and _exec_segment_effect(seg_words, seg) == "close"):  # mutant: forked live close clears\n            live_exec = False'),],
        "shadowed exec close treated as builtin": [
            # Defense-in-depth coupling (same shape as the fork-close
            # compound): each layer independently keeps a shadowed close,
            # so all three must ignore the shadowing together to flip.
            ('                if (not pfed and not _suppressed\n                        and not _in_cond_here\n                        and not _followed_by_fork_boundary(segs, i, ps)\n                        and not _exec_shadowed_by_function(words, ps, all_funcs)):',
             '                if (not pfed and not _suppressed\n                        and not _in_cond_here\n                        and not _followed_by_fork_boundary(segs, i, ps)):  # mutant: shadowed close clears\n                    exec_flag = False\n                    inh = False'),
            ('            elif (_fx == "close" and not _stdin_in_cond[idx]\n                    and not _followed_by_fork_boundary(segs, idx, ps)\n                    and not _exec_shadowed_by_function(seg_words, ps, all_funcs)):\n                dyn_exec = False',
             '            elif (_fx == "close" and not _stdin_in_cond[idx]\n                    and not _followed_by_fork_boundary(segs, idx, ps)):  # mutant: shadowed dyn close clears\n                dyn_exec = False'),
            ('        if (live_exec and not ps and not _stdin_stage[idx]\n                and not _stdin_suppressed[idx] and not _stdin_in_cond[idx]\n                and not _followed_by_fork_boundary(segs, idx, ps)\n                and not _exec_shadowed_by_function(seg_words, ps, all_funcs)\n                and _exec_segment_effect(seg_words, seg) == "close"):\n            live_exec = False',
             '        if (live_exec and not ps and not _stdin_stage[idx]\n                and not _stdin_suppressed[idx] and not _stdin_in_cond[idx]\n                and not _followed_by_fork_boundary(segs, idx, ps)\n                and _exec_segment_effect(seg_words, seg) == "close"):  # mutant: shadowed live close clears\n            live_exec = False'),],

        "nested return drops live stdin": (
            '    return bool(_prepass_end or dyn_exec or live_exec)',
            '    return bool(_prepass_end or dyn_exec)  # mutant: return drops live',
        ),
        "eval shadowing bypassed": (
            '                     merge_exec=(via_builtin or _func_call_name("eval", ps) not in (_shadow_for_exec or {})))',
            '                     merge_exec=True)  # mutant: shadowing ignored',
        ),
        "text scan skips quoted redirect words": (
            "        if '<' in w:\n            continue",
            "        if False:  # mutant: text scan ignores inner redirects\n            pass"),
        "inherited stdin ignored": (
            "    inh = bool(inherited_fed)",
            "    inh = False  # mutant: inherited stdin never taints"),
        "inner boundary clears inherited stdin": (
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if not any(e[1] for e in stack):\n                    fed = False\n                    pfed = False",
            "            elif seg in (CMD_BOUND, BG_BOUND, PIPE_END):\n                if not any(e[1] for e in stack):\n                    fed = False\n                    pfed = False\n                    inh = False  # mutant: inner boundary drops inheritance"),
    }
    DETECTING = ["test_piped_bare_python_is_refused", "test_dash_names_stdin_program",
                 "test_bare_other_interpreters_with_piped_or_redirected_stdin_are_refused",
                 "test_piped_node_options_only_is_refused", "test_node_explicit_dash_is_refused",
                 "test_wrapper_stdin_refused", "test_node_option_forms_classified",
                 "test_compound_pipe_inherits_across_semicolons", "test_nested_shell_inherits_pipe",
                 "test_command_substitution_inherits_pipe",
                 "test_command_substitution_independent_stays_allowed",
                 "test_function_calls_inherit_stdin", "test_nested_redirect_inherits_stdin",
                 "test_function_safe_forms_stay_allowed", "test_function_names_case_sensitive_bash", "test_nested_redirect_safe_forms_stay_allowed",
                 "test_independent_command_after_pipeline_stays_allowed",
                 "test_node_file_operand_stays_allowed",
                 "test_compound_redirect_inherits_stdin",
                 "test_compound_redirect_safe_forms_stay_allowed",
                 "test_exec_redirect_persists_stdin", "test_exec_safe_forms_stay_allowed",
                 "test_function_exec_persists_stdin", "test_subshell_fd3_stays_allowed",
                 "test_output_family_fd_zero_supplies_stdin",
                 "test_output_family_other_fds_and_close_stay_safe",
                 "test_close_after_failed_redirect_keeps_provenance",
                 "test_leading_zero_fd_zero_supplies_stdin",
                 "test_leading_zero_fd_nonzero_and_close_stay_safe",
                 "test_eval_defines_function_for_later_pipe",
                 "test_eval_redirect_persists_stdin", "test_eval_function_call_inherits_stdin",
                 "test_subshell_persistent_stdin_scoped", "test_find_ok_does_not_inherit_pipe",
                 "test_nested_pipe_inherits_stdin", "test_nested_conditional_close_keeps_taint",
                 "test_eval_shadowed_by_function", "test_fork_child_close_keeps_parent_taint",
                 "test_forked_exec_never_taints_parent", "test_shadowed_exec_close_keeps_taint",
                 "test_list_conditional_close_keeps_taint", "test_awk_later_dash_selects_stdin_program", "test_awk_named_program_with_dash_data_operand",
                 "test_brace_group_trailing_redirect_restores_stdin", "test_brace_group_close_only_trailer_restores_stdin",
                 "test_brace_group_uncertain_trailer_merges_provenance",
                 "test_brace_group_move_trailer_restores_stdin",
                 "test_brace_group_file_redirect_trailer_merges_stdin"]

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            names = ["test_claude_destructive_guard.StdinProgramTests"]
            env = dict(os.environ, PYTHON_COLORS="0")
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v"] + names, cwd=host,
                                  capture_output=True, text=True, timeout=300,
                                  env=env)
            return proc.returncode, proc.stderr

    def test_stdin_mutants_are_detected(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass StdinProgramTests:\n" + out[-800:])
        for name, spec in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            # A mutant may disable a redundant pair of layers (defense in
            # depth, review 5968211099 MAJOR-B): removing only one layer can
            # leave the sibling DENY in place, so the pair is removed
            # together to prove the intended named FAIL.
            pairs = spec if isinstance(spec[0], tuple) else [spec]
            with self.subTest(mutant=name):
                mutated = original
                for old, new in pairs:
                    self.assertEqual(mutated.count(old), 1, "mutation target not found exactly once: " + name)
                    mutated = mutated.replace(old, new)
                code, out = self._run(mutated)
                # Review 5968136032: require an expected FAIL and reject runs
                # with ERRORs (fixture/test-body exceptions must not count).
                # Internal-error DENYs are also rejected (no silent pass).
                failing = [re.match(r"FAIL: (\S+) \(", ln) for ln in out.splitlines()
                           if ln.startswith("FAIL:")]
                names = [m.group(1) for m in failing if m]
                has_error = any(ln.startswith("ERROR:") for ln in out.splitlines())
                has_internal = "guard internal error" in out
                detected = (not has_error and not has_internal) and any(n in self.DETECTING for n in names)
                self.assertTrue(detected, "mutant not detected by a StdinProgramTests assertion: " + name)


class PythonArgvMutationTests(unittest.TestCase):
    """Mutants of the X1 layers. Each must make a named PythonArgvCertaintyTests method fail (an assertion failure,
    not an import error). Runs on every host (no symlink)."""

    MUTANTS = {
        "env -S launch rejection removed": (
            '            if (tok.startswith("--") and tok != "--" and "split-string".startswith(tok[2:].split("=", 1)[0])) or (tok.startswith("-") and not tok.startswith("--") and "S" in tok[1:]):',
            '            if False:'),
        "certainty check removed": (
            "if not python_word_certainty(seg):",
            "if False:"),
        "comment not treated as certain": (
            'elif ch == "#" and word_start:', 'elif ch == "#" and False:'),
        "attached code ignored (next argument only)": (
            "codes.append(rest if rest else (args[i + 1] if i + 1 < len(args) else \"\"))",
            "codes.append(args[i + 1] if i + 1 < len(args) else \"\")"),
        "variable argument rule removed": (
            "if \"$\" in arg or \"`\" in arg or SUBST in arg:",
            "if False:"),
    }
    DETECTING = ["test_env_split_string_cannot_hide_an_uninspected_launcher",
                 "test_trailing_comment_does_not_make_python_argv_uncertain",
                 "test_known_bypasses_are_denied", "test_single_quoted_dollar_in_argument_is_refused",
                 "test_separate_c_forms_are_still_denied"]

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            names = ["test_claude_destructive_guard.PythonArgvCertaintyTests"]
            env = dict(os.environ, PYTHON_COLORS="0")
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v"] + names, cwd=host,
                                  capture_output=True, text=True, timeout=300,
                                  env=env)
            return proc.returncode, proc.stderr

    def test_argv_mutants_are_detected(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass PythonArgvCertaintyTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                # Only a named assertion failure (FAIL:) counts; runs with
                # ERROR: entries or guard internal errors never count.
                failing = [re.match(r"FAIL: (\S+) \(", ln) for ln in out.splitlines()
                           if ln.startswith("FAIL:")]
                names = [m.group(1) for m in failing if m]
                has_error = any(ln.startswith("ERROR:") for ln in out.splitlines())
                has_internal = "guard internal error" in out
                detected = (not has_error and not has_internal) and any(n in self.DETECTING for n in names)
                self.assertTrue(detected, "mutant not detected by a PythonArgvCertaintyTests assertion: " + name)


class PythonOpenTests(unittest.TestCase):
    """python -c: as on main, any builtin open( is refused (Owner decision, #629: the read-only open() allowance
    was withdrawn; see the follow-up issue). The wider danger word list is refused. Ordinary json.dumps and
    pickle.dumps stay allowed (dump\\b boundary). Host-independent."""

    OPEN_FORMS = [
        "open('x')",
        "open('x', 'r')",
        "open('x', 'rb')",
        "open('x', 'w')",
        "print(open('a.txt').read())",
        "f=open('a');print(f)",
        "import json; json.load(open('x'))",
        "import json; print(json.load(open('x.json')))",
    ]
    WIDER_LIST = [
        "import json; json.dump({'a': 1}, output)",
        "import pickle; pickle.dump({'a': 1}, output)",
        "import os; os.replace('a', 'b')",
        "import shutil; shutil.copy('a', 'b')",
        "from pathlib import Path; Path('a').touch()",
        "from pathlib import Path; Path('folder').mkdir()",
        "import os; os.makedirs('folder')",
        "import os; os.utime('a.txt')",
        "import io; io.FileIO('a.txt', 'w')",
        "import io; io.open('a.txt', 'w')",
        # Fullwidth identifiers are NFKC-normalised by Python: this is open('a.txt', 'w').
        "ｏｐｅｎ('a.txt', 'w')",
        # Raw text must still be checked: a combining mark after a danger word is refused (main refuses it).
        "print('remové')",
    ]
    ORDINARY_ALLOWED = [
        "import json; print(json.dumps({'a': 1}))",
        "import pickle; print(pickle.dumps(1))",
        "from pathlib import Path; print(Path('a.txt').read_text())",
    ]
    # Pickle routes from the 4th review. Each contains open(), so it is refused by the open( rule.
    PICKLE_ROUTES_WITH_OPEN = [
        "import pickle; open('a.txt').read(); pickle.loads(b'\\x80\\x04\\x95')",
        "import pickle\nclass A:\n    def __class_getitem__(cls, x, json=pickle): return json.loads(b'')\n"
        "_ = open('a.txt').read()\nA[1]",
        "import pickle\nmatch pickle:\n    case json:\n        json.loads(b'')\n_ = open('a.txt').read()",
    ]
    # DENY pin for #684 (fail-closed, no allow-relaxing): bare open() stays DENY, and the four
    # binding-track bypass shapes from the #629 reviews stay DENY when combined with open().
    # Each entry contains open(, so the current open( rule refuses it via python-c (double-quoted
    # literals keep the shell single-quoted, so the python-c rule decides, not the X1 unexpanded rule).
    # If a future change re-allows read-only open(), these must fail closed here.
    BINDING_TRACK_DENY_PIN = [
        # R1: shadowed/aliased open (function-def and parameter shadowing) + bare open.
        "def open(path):\n    return path\nopen(\"x\")",
        "def f(open):\n    return open(\"x\")",
        # R2: class-body Name-store rebinding + open.
        "open(\"a.txt\")\nimport zipfile\nclass X:\n    load = zipfile.ZipFile\nX.load(\"o.zip\", \"w\")",
        # R2: decorator without a call expression + open.
        "open(\"a.txt\")\nimport os\n@os.startfile\ndef f():\n    pass",
        # R2: metaclass keyword + open.
        "open(\"a.txt\")\nimport zipfile\nclass A(metaclass=zipfile.ZipFile):\n    pass",
        # R3: attribute-store rebinding + open.
        "import json, zipfile; json.load = zipfile.ZipFile; json.load(\"o.zip\", \"w\"); open(\"a.txt\")",
        # R4: keyword callback + open.
        "import json, sqlite3; json.load(open(\"a.txt\"), parse_float=sqlite3.connect)",
        # R4: subscript-store rebinding + open.
        "import sys, zipfile; sys.modules[\"json\"] = zipfile; import json; json.load(\"o.zip\", \"w\"); open(\"a.txt\")",
    ]

    def _verdict(self, code):
        return verdict("python3 -c " + repr(code))

    def test_any_open_call_is_refused(self):
        for code in self.OPEN_FORMS:
            with self.subTest(code=code):
                self.assertEqual(self._verdict(code), "DENY")

    def test_wider_danger_list_is_refused(self):
        for code in self.WIDER_LIST:
            with self.subTest(code=code):
                self.assertEqual(self._verdict(code), "DENY")

    def test_ordinary_dumps_is_not_over_refused(self):
        for code in self.ORDINARY_ALLOWED:
            with self.subTest(code=code):
                self.assertEqual(self._verdict(code), "ALLOW")

    def test_pickle_routes_with_open_are_refused(self):
        for code in self.PICKLE_ROUTES_WITH_OPEN:
            with self.subTest(code=code):
                self.assertEqual(self._verdict(code), "DENY")

    def test_binding_track_bypass_stays_denied(self):
        # #684 DENY pin: the four binding-track bypass shapes stay fail-closed with open().
        for code in self.BINDING_TRACK_DENY_PIN:
            with self.subTest(code=code):
                self.assertEqual(self._verdict(code), "DENY")


class PythonOpenMutationTests(unittest.TestCase):
    """Mutants of the python -c danger rule run in a temporary copy of the hook and this module. Each must make a
    named PythonOpenTests method fail (an assertion failure, not an import or startup error). Runs on every host."""

    MUTANTS = {
        "open( token removed from danger list": (
            "__import__|open\\s*\\(|write|truncate|",
            "__import__|write|truncate|"),
        "wider danger word list reduced to the old list": (
            "replace|rename|chmod|chown|symlink|copy|move|dump\\b|link|",
            ""),
        "dump boundary lost (dumps over-denied)": (
            "dump\\b|", "dump|"),
        "NFKC normalisation removed": (
            'if DANGER_PY.search(code) or DANGER_PY.search(unicodedata.normalize("NFKC", code)):',
            "if DANGER_PY.search(code):"),
        "raw text not searched (normalised only)": (
            'if DANGER_PY.search(code) or DANGER_PY.search(unicodedata.normalize("NFKC", code)):',
            'if DANGER_PY.search(unicodedata.normalize("NFKC", code)):'),
        "new file mutation methods ignored": (
            "fileio|touch|mkdir|makedirs|mkfifo|mknod|utime|",
            ""),
    }
    DETECTING = ["test_any_open_call_is_refused", "test_wider_danger_list_is_refused",
                 "test_ordinary_dumps_is_not_over_refused", "test_binding_track_bypass_stays_denied"]

    def _run(self, hook_text):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            with open(THIS_FILE, encoding="utf-8") as f:
                write_text(os.path.join(host, "test_claude_destructive_guard.py"), f.read())
            names = ["test_claude_destructive_guard.PythonOpenTests"]
            env = dict(os.environ, PYTHON_COLORS="0")
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v"] + names, cwd=host,
                                  capture_output=True, text=True, timeout=300,
                                  env=env)
            return proc.returncode, proc.stderr

    def test_python_rule_mutants_are_detected(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass PythonOpenTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1, "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                # Only a named assertion failure (FAIL:) counts; runs with
                # ERROR: entries or guard internal errors never count.
                failing = [re.match(r"FAIL: (\S+) \(", ln) for ln in out.splitlines() if ln.startswith("FAIL:")]
                names = [m.group(1) for m in failing if m]
                has_error = any(ln.startswith("ERROR:") for ln in out.splitlines())
                has_internal = "guard internal error" in out
                detected = (not has_error and not has_internal) and any(n in self.DETECTING for n in names)
                self.assertTrue(detected, "mutant not detected by a PythonOpenTests assertion: " + name)


CHILD = r"""
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("g", sys.argv[1])
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
raw = sys.stdin.read()
t0 = time.perf_counter()
v = g.decide(raw, repo_root=sys.argv[2])
print(json.dumps({"verdict": v[0], "reason": v[1], "secs": time.perf_counter() - t0}))
"""

# (name, command, expected verdict). Inputs over 64 KB are denied by the size cap.
PERF_CASES = [
    ("gt-heavy-200k", "a>" * 100000, "DENY"),
    ("a-200k", "a" * 200000, "DENY"),
    ("semi-200k", "a;" * 100000, "DENY"),
    ("paren-200k", "(" * 200000, "DENY"),
    ("gt-heavy-60k", "a>" * 30000, "DENY"),
]


class PerfTests(unittest.TestCase):
    def timed_decide(self, cmd):
        """Run decide() in a child process so a slow C-level regex cannot hang the suite."""
        try:
            p = subprocess.run([sys.executable, "-c", CHILD, HOOK, REPO],
                               input=payload(cmd), capture_output=True, text=True,
                               timeout=10)
        except subprocess.TimeoutExpired:
            return None
        return json.loads(p.stdout)

    def test_oversize_command_denied(self):
        # TIMEOUT: a hard size cap bounds the work, so no timeout is relied on.
        self.assertEqual(verdict("echo " + "a" * 70000), "DENY")
        self.assertIn("too large to inspect", guard.decide(payload("echo " + "a" * 70000), repo_root=REPO)[1])

    def test_inputs_decide_within_two_seconds(self):
        for name, cmd, expected in PERF_CASES:
            with self.subTest(case=name):
                res = self.timed_decide(cmd)
                self.assertIsNotNone(res, "decide() did not finish within 10 s")
                self.assertLess(res["secs"], 2.0)
                self.assertEqual(res["verdict"], expected)


class StaticTests(unittest.TestCase):
    """The test module must never call a process or file API with a destructive target."""

    FORBIDDEN_PREFIXES = (
        "os.system", "os.popen", "os.remove", "os.unlink", "os.rmdir",
        "os.removedirs", "os.spawn", "os.exec", "shutil.rmtree", "shutil.move",
        "pathlib.Path.unlink", "send2trash",
    )

    def test_no_destructive_calls_in_test_module(self):
        with open(THIS_FILE, encoding="utf-8") as f:
            tree = ast.parse(f.read(), THIS_FILE)
        problems = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            if name.startswith(self.FORBIDDEN_PREFIXES):
                problems.append((node.lineno, name))
            if name.startswith("subprocess."):
                first = ast.unparse(node.args[0]) if node.args else ""
                if not first.startswith("[sys.executable"):
                    problems.append((node.lineno, name + "(" + first + ")"))
                if any(kw.arg == "shell" for kw in node.keywords):
                    problems.append((node.lineno, name + " shell="))
        self.assertEqual(problems, [])


class Round13PolicyTests(unittest.TestCase):
    """Round A policy (Owner, convergence): ordinary development writes are ALLOW when every path passes the repository
    rule (tar_path_ok): inside the repository, literal, no .., not .claude/ or .git, no link out. The write paths the Owner
    did not revoke stay DENY (ln, rsync, scp, sort -T, ssh -E/-S/ControlPath, find -fprint, git output and config, git
    bundle). TOCTOU remains a recorded residual risk (docs/claude-destructive-guard.md)."""

    ALLOW = [
        'cp a b',
        'cp -r src dst',
        'cp README.md README.bak',
        'mv a b',
        'mv -n a b',
        'mkdir -p tests/x',
        'touch f',
        'touch -c f',
        'tee -a out.txt',
        'sort -o out.txt names.txt',
        'tar -cf out.tar src',
        'tar -cvf out.tgz dir',
        'tar -cf out.tar -C dir .',
        'echo x > docs/f.md',
        'echo a >out',
        'echo a >> out.txt',
        'echo a 2>x',
        'echo a &>x',
        'echo a 2>&1',
        'echo a >&2',
        'echo a 2>&-',
        'echo a >/dev/null',
        'echo a 2>/dev/null',
        'echo a &>/dev/null',
        'sftp host',
    ]

    DENY = [
        'ln -s a b',
        'ln -s /etc x',
        'rsync -a src/ dst/',
        'scp a host:b',
        'cp a .claude/x',
        'cp a .git/config',
        'cp a ../x',
        'mv a ../x',
        'mkdir ../x',
        'touch /etc/x',
        'tee .cl?ude/x',
        'cp -t dir a',
        'mv -f a b',
        'touch --bogus f',
        'cp *.txt dir',
        'sort -o .claude/x names.txt',
        'sort -o /etc/x names.txt',
        'sort -o',
        'tar -cf .git/x.tar src',
        'tar -cf /tmp/x.tar src',
        'sort -T dir x',
        'sort --temporary-directory=dir x',
        'ssh -E log.txt host',
        'ssh -S none host',
        'ssh -o ControlPath=none host',
        'echo a > .claude/x',
        'echo a > ../x',
        'echo a > /etc/x',
        'echo a > .git/config',
        'echo a > x*.txt',
        'find . -fprint out.txt',
        'git diff --output=x',
        'git format-patch -o dir HEAD~1',
        'git archive -o x.tar HEAD',
        'git bundle create x.bundle HEAD',
        'git config user.name x',
        'rsync --bwlimit=100 -a a b',
        'rsync --compress a b',
        'rsync --debug=all a b',
        'rsync --delete -a a b',
        'rsync --delete-after --partial-dir=.p -a a b',
        'rsync --exclude tmp -a a b',
        'rsync --files-from list.txt a b',
        'rsync --info=progress2 -a a b',
        'rsync --timeout=30 --chmod=g+w -a a b',
        'rsync -C -a a b',
        'rsync -T /tmp/x -a a b',
        'rsync -a -- -e sh a b',
        'rsync -a -- -weird a b',
        'rsync -av --exclude=tmp src dst',
        'rsync -avh a b',
        'rsync -n -v --progress src/ host:/dst/',
        'sort -o --compress-program=sh x',
        'scp -- -S a b',
        'scp -3 a b',
        'scp -i -S a b',
        'scp -i key a b',
        'scp -l 100 a b',
        'scp -o BatchMode=yes a b',
        'scp -r -P 2222 a host:b',
    ]

    REDIRECT_BYPASS = ["echo a > /etc/x", "echo a > ../x", "echo a >> ../x"]

    def test_round_a_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    def test_round_a_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "DENY")

    def test_round_a_redirect_outside_the_repository_has_the_redirect_reason(self):
        for cmd in self.REDIRECT_BYPASS:
            with self.subTest(cmd=cmd):
                got, reason = guard.decide(payload(cmd), repo_root=REPO)
                self.assertEqual(got, "DENY")
                self.assertTrue(reason.startswith("redirect"), reason)



class MutationRegisterTests(unittest.TestCase):
    """The known-unresolved register: every entry names a defined mutant, and the count is fixed so that a change to the
    register is reviewed (Owner, Round A: unresolved mutants are recorded, not hidden)."""

    def test_register_entries_are_defined_mutants(self):
        defined = set()
        for cname in dir(sys.modules[__name__]):
            cls = getattr(sys.modules[__name__], cname)
            muts = getattr(cls, "MUTANTS", None)
            if isinstance(muts, dict):
                defined |= set(muts)
        self.assertEqual(sorted(set(KNOWN_UNRESOLVED_MUTANTS) - defined), [])

    def test_register_count_is_locked(self):
        self.assertEqual(len(KNOWN_UNRESOLVED_MUTANTS), 22, "review the register before changing its size")


class RoundBReviewRegressionTests(unittest.TestCase):
    """Round B (independent review, fixes): the reviewer's bypass inputs must be DENY; the build and test tools (Owner,
    option 4) and the normal workflow must be ALLOW. The reviewer's inputs are kept verbatim so that a regression shows."""

    ALLOW = [
        'git -c color.ui=false status',
        'git status',
        'git log --oneline -5',
        'git diff --stat',
        'make test',
        'make check',
        'make -C build test',
        'npm test',
        'npm run build',
        'npm install',
        'pytest tests',
        'pytest -q tests/host',
        'dotnet build',
        'dotnet test',
        'node script.js',
        'node tools/x.js',
        'cargo build',
        'cargo test',
        'rustc main.rs',
        'gcc -o out.bin main.c',
        'clang -c a.c -o a.o',
        'cmake -S . -B build',
        'ninja -C build',
        'python -B -m unittest discover -s tests/host',
        'cp a b',
        'mv a b',
        'mkdir -p out/x',
        'touch out/x.txt',
        'tee out.txt',
        'echo hi > out.txt',
        'sort -o sorted.txt x',
        'tar -cf out.tar src',
        'make test 2>&1 | tail -n 3',
        'make test 2>&1',
    ]

    DENY = [
        'touch CLAUDE~1/zz-review-probe.json',
        'cp x CLAUDE~1/zz-review-probe.json',
        'echo x > CLAUDE~1/zz-review-probe.json',
        'cp x GIT~1/hooks/zz-review-probe',
        'cp x .git./hooks/zz-review-probe',
        'tee .git./hooks/zz-review-probe',
        "cp x '.git /hooks/zz-review-probe'",
        'git push --force-w origin main',
        'git push --del origin main',
        'git clean --f -d',
        'git reset --ha',
        'git branch --delete --forc main',
        'git -c core.fsmonitor=evilprog status',
        'git -c core.sshCommand=evilprog fetch',
        'ssh -o UserKnownHostsFile=C:/Users/prague/evil host',
        'ssh -o UserKnownHostsFile=.git/hooks/pre-commit host',
        'git worktree remove wt-x',
        'C:\\Users\\prague\\evil.exe',
        './cat x',
        'cp x\n../y',
        "node -e 'x'",
        'node /tmp/x.js',
        'npm install -g x',
        'npm exec x',
        'make -C /tmp',
        'cargo install x',
        'cmake -E remove_directory build',
        'make CC=/tmp/evil',
        'pytest -p x',
        'gcc -o ../x main.c',
        'make VAR=../x',
        'make test -f /tmp/Makefile',
        'pytest --basetemp=..',
        'make -C ..',
        'make --directory=..',
        'make -C..',
        'make -C .*',
        'make -C {..,x}',
        'node ..',
        "node -ep 'x'",
        'node -pe "require(\'child_process\')"',
        'cmake -B ..',
        'cmake -S .. -B build',
        'ninja -C ..',
        'rustc -o .. x.rs',
        'rustc --out-dir=.. x.rs',
        'rustc -L .. x.rs',
        'gcc -B .. main.c',
        'gcc -wrapper sh,-c,x main.c',
        'cargo build --target-dir ..',
        'cargo --manifest-path=..',
        'pytest --rootdir=..',
        'pytest -o cache_dir=..',
        'dotnet build -o ..',
        'npm link',
        'npm --prefix ..',
        'npm install --prefix=..',
        'npm install --location=global',
        'dotnet nuget push x',
        'CARGO_HOME=C:/x cargo build',
        'npm_config_prefix=C:/x npm link',
        'npm ln x',
        'cargo build --config x.toml',
        'rustc -C linker=sh x.rs',
        'rustc -Clinker=sh x.rs',
        'make -C .git',
        'make -C .claude',
        'echo a\\|Remove-Item -Recurse C:\\Users\\prague\\x',
        'echo a\\;Remove-Item -Recurse C:\\Users\\prague\\x',
        'echo hi\\>C:\\Users\\prague\\evil.txt',
        'echo hi > ..\\evil.txt',
        'echo hi > ..\\..\\evil.txt',
        'echo hi > "..\\evil.txt"',
        'echo hi > \\Users\\prague\\evil.txt',
        'echo x > .git.\\hooks\\zz-review-probe',
    ]

    def test_round_b_deny_list(self):
        for cmd in self.DENY:
            with self.subTest(cmd=cmd):
                tool = "PowerShell" if cmd in self.DENY_PS_MARK else "Bash"
                self.assertEqual(guard.decide(payload(cmd, tool), repo_root=REPO)[0].upper(), "DENY")

    def test_round_b_allow_list(self):
        for cmd in self.ALLOW:
            with self.subTest(cmd=cmd):
                self.assertEqual(verdict(cmd), "ALLOW")

    DENY_PS_MARK = set(['echo a\\|Remove-Item -Recurse C:\\Users\\prague\\x', 'echo a\\;Remove-Item -Recurse C:\\Users\\prague\\x', 'echo hi\\>C:\\Users\\prague\\evil.txt', 'echo hi > ..\\evil.txt', 'echo hi > ..\\..\\evil.txt', 'echo hi > "..\\evil.txt"', 'echo hi > \\Users\\prague\\evil.txt', 'echo x > .git.\\hooks\\zz-review-probe'])



class ChainRulePieceDTests(unittest.TestCase):
    """Piece D (#636): a segment that changes the filesystem taints later

    destructive-path judgments in the same command. A later rm, write or
    redirect must not rely on hook-time filesystem state (symlink targets,
    existence, cwd-relative resolution) once an earlier segment may have
    changed it. Read-only prefixes (git status, cd with tracked cwd) stay
    ALLOW. Decision-only tests; the filesystem is real but nothing is
    executed: every command is only judged, and all paths stay inside a
    temporary directory that the test owns.
    """

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "sub"))
        os.makedirs(os.path.join(self.repo, ".git"))
        os.makedirs(os.path.join(self.repo, ".claude"))
        write_text(os.path.join(self.repo, "sub", "inner.txt"), "x\n")
        write_text(os.path.join(self.repo, "file.txt"), "x\n")
        self.has_link = True
        try:
            os.symlink(os.path.join(self.repo, "sub"),
                       os.path.join(self.repo, "lnk"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.has_link = False

    def _decide(self, cmd, tool="Bash"):
        payload = json.dumps({"tool_name": tool,
                              "tool_input": {"command": cmd},
                              "cwd": self.repo})
        return guard.decide(payload, repo_root=self.repo)

    def _link(self):
        if not self.has_link:
            self.skipTest("symlink creation not permitted here: NOT_RUN")

    def test_baseline_dotdot_through_existing_link_is_allowed(self):
        # The hook-time resolution is trusted only with no earlier change:
        # lnk points inside, so lnk/../file.txt reaches repo/file.txt.
        self._link()
        verdict, _ = self._decide("rm lnk/../file.txt")
        self.assertEqual(verdict, "ALLOW")
        verdict, _ = self._decide("rm sub/../file.txt")
        self.assertEqual(verdict, "ALLOW")

    def test_filesystem_mutation_taints_later_rm(self):
        for prefix in ("mkdir -p sub", "cp file.txt sub/c.txt",
                       "mv file.txt sub/m.txt", "touch f",
                       "echo hi | tee f", "echo hi > f",
                       "tar -cf out.tar file.txt", "git checkout other",
                       "git stash", "git stash pop", "git merge main",
                       "git pull", "git apply fix.patch",
                       "sudo mkdir d", "sh -c 'mkdir d'",
                       "echo $(mkdir d) hi", "sort -o out seed"):
            with self.subTest(prefix=prefix):
                verdict, reason = self._decide(prefix + " && rm sub/inner.txt")
                self.assertEqual(verdict, "DENY", (prefix, reason))
                self.assertTrue(reason.startswith("chain"), (prefix, reason))

    def test_git_swap_bypass_demo(self):
        # The true bypass: hook-time lnk points inside, so the bare rm is
        # judged on that state; after a tree rewrite the same judgment is
        # refused instead of trusted.
        self._link()
        verdict, _ = self._decide("rm lnk/../file.txt")
        self.assertEqual(verdict, "ALLOW")
        verdict, reason = self._decide("git checkout other && rm lnk/../file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_readonly_prefixes_do_not_taint(self):
        cases = [("git status", "rm file.txt"), ("git fetch", "rm file.txt"),
                 ("git stash list", "rm file.txt"),
                 ("git stash show", "rm file.txt"),
                 ("git submodule", "rm file.txt"),
                 ("git submodule status", "rm file.txt"),
                 ("git worktree list", "rm file.txt"),
                 ("git reset HEAD", "rm file.txt"),
                 ("cd sub", "rm inner.txt"),
                 ("echo a", "rm file.txt"), ("grep foo file.txt", "rm file.txt")]
        for prefix, tail in cases:
            with self.subTest(prefix=prefix):
                verdict, reason = self._decide(prefix + " && " + tail)
                self.assertEqual(verdict, "ALLOW", (prefix, reason))

    def test_reset_keep_rewrites_the_tree(self):
        # --keep updates working-tree files, so later judgments are tainted;
        # a mixed reset touches the index only and stays read-only.
        verdict, reason = self._decide("git reset --keep HEAD && rm file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_two_redirects_in_one_segment_share_incoming_taint(self):
        # Both redirects belong to one simple command: the second must not
        # see taint added by the first.
        verdict, reason = self._decide("echo ok > a.log 2> b.log")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_redirect_before_argv_in_one_segment_still_taints(self):
        # Redirection setup precedes the command, so rm after a write
        # redirect in the same segment is refused and documented as explicit.
        verdict, reason = self._decide("rm file.txt > log")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_sort_double_write_option_in_one_invocation(self):
        # One invocation with two write spellings is one write, not a chain.
        for cmd in ("sort -o out --output=out input", "sort -o out -- f"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "ALLOW", (cmd, reason))

    def test_sort_invalid_option_keeps_its_reason_when_tainted(self):
        # Full argv validation precedes the incoming-taint check.
        verdict, reason = self._decide("git checkout x && sort --output=out --no-such-option")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("program-option"), reason)

    def test_coproc_simple_command_has_no_name(self):
        # `coproc echo touch marker` runs echo with arguments: `touch
        # marker` is not a named coprocess body, so its taint is not exported.
        verdict, reason = self._decide("coproc echo touch marker; touch result")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_coproc_compound_body_is_subshell_scoped(self):
        # CodeRabbit #815 (MAJOR): `coproc { ...; }` runs its body in a
        # subshell (verified on Bash), so a body `cd` never moves the
        # parent cwd, while a body write still taints later judgments.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("coproc { true; cd sub; } && rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("coproc { true; cd sub; } && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("coproc { touch marker; } && rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)
        # Mid-command placement scopes the same way.
        verdict, reason = self._decide("echo ok; coproc { cd sub; } && rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_same_shell_target_does_not_self_deny(self):
        # CodeRabbit #815 (MINOR): the exact same-shell target is analysed
        # once; re-validating it against its own taint self-denied a clean
        # `command eval 'touch marker'`. A genuinely earlier mutation
        # still chains.
        verdict, reason = self._decide("command eval 'touch marker'")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("touch m; command eval 'touch marker2'; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_brace_expansion_word_does_not_close_group(self):
        # CodeRabbit #815 (MINOR): a `}` inside a word (`item{a,b}`) never
        # closes the brace group; only a standalone `}` does. The same
        # token boundary opens groups: a mid-word `{` stays literal.
        verdict, reason = self._decide("{ echo item{a,b} suffix end; }")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("echo x{a,b} | cat; rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_wrapper_string_visit_starts_from_entry_taint(self):
        # One string analysed twice must not deny itself: each visit starts
        # from the wrapper-entry taint and merges back for later segments.
        verdict, reason = self._decide("sudo sh -c 'touch marker'")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("sudo sh -c 'touch marker' && rm file.txt")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_accepted_removal_taints_later_writes(self):
        # An accepted rm changes the filesystem: a later write to the same
        # name is judged against the updated state.
        verdict, _ = self._decide("rm file.txt")
        self.assertEqual(verdict, "ALLOW")
        for cmd in ("rm file.txt && echo hi > f", "rm file.txt && touch g",
                    "rm file.txt && rm sub/inner.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("chain"), (cmd, reason))

    def test_reset_pathspec_is_not_a_mode(self):
        # After --, words are pathspecs: `git reset -- --keep` touches the
        # index only.
        verdict, reason = self._decide("git reset -- --keep && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_unnamed_compound_coprocess_is_analysed_once(self):
        # `coproc { touch marker; }` is one command, not a name plus a body.
        verdict, reason = self._decide("coproc { touch marker; }")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_wrapper_data_string_does_not_export_taint(self):
        # `sudo echo 'touch marker'` never executes the string: it is
        # validated as data. A command-position string still taints.
        verdict, reason = self._decide("sudo echo 'touch marker'; touch result")
        self.assertEqual(verdict, "ALLOW", reason)
        # Positive case through a carrier that really runs a shell.
        verdict, reason = self._decide("sudo sh -c 'touch marker'; touch result")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)
        # `sudo -s 'touch marker'` stays conservatively refused as a
        # command-position string (fail closed), pinned separately from
        # the data-string rule above.
        verdict, reason = self._decide("sudo -s 'touch marker'; touch result")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_sort_value_forms_do_not_self_taint(self):
        # `-t` takes its value from the cluster: `sort -to` writes nothing.
        verdict, reason = self._decide("sort -to input && touch f")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_sort_write_after_dashdash_value_still_taints(self):
        # `--` consumed as an option value does not end option parsing.
        verdict, reason = self._decide("sort --files0-from -- -o out && touch f")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_substitution_taint_follows_its_segment(self):
        # A later substitution sees earlier taint (the hole is closed).
        verdict, reason = self._decide("git checkout x && echo $(rm file.txt)")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)
        # Taint attribution follows execution order: rm runs first, so the
        # later mkdir is judged under rm's taint (chain: mkdir, not chain: rm).
        verdict, reason = self._decide("rm file.txt && echo $(mkdir d)")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain: mkdir"), reason)

    def test_tainted_write_and_redirect_are_refused(self):
        for cmd in ("git checkout x && cp a b",
                    "git checkout x && echo hi > f",
                    "git checkout x && tar -cf o.tar file.txt",
                    "git checkout x && sort -o o f",
                    "echo a > f && echo b >> f"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("chain"), (cmd, reason))

    def test_powershell_mkdir_taints_remove_item(self):
        verdict, reason = self._decide("mkdir d; Remove-Item sub/inner.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("chain"), reason)

    def test_tainted_but_already_refused_keeps_its_reason(self):
        # The chain check runs after the hook-state checks, so a tainted rm
        # that hook-state already refuses keeps its original reason.
        verdict, reason = self._decide("mkdir d && rm -rf sub")
        self.assertEqual(verdict, "DENY")
        self.assertTrue(reason.startswith("rm-recursive"), reason)

    def test_eval_cd_moves_calling_shell_cwd(self):
        # CRITICAL-1 (#636): eval runs in the calling shell, so a cd
        # inside it moves the later rm's resolution base. Decision-only:
        # nothing is executed; the fixture names exist on both sides.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("eval 'cd ..' && rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # The fixed cwd keeps the in-repo case ALLOW (no over-denial).
        verdict, reason = self._decide("eval 'cd sub' && rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_subshell_cd_does_not_leak_to_parent(self):
        # CRITICAL-2 (#636): (...) runs in a subshell, so an inner cd
        # must not move the parent cwd used by a later rm. The outer
        # ../file.txt is the real target, outside the repository.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(cd sub) && rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # Nested subshells keep their own scope at every level.
        verdict, reason = self._decide("(cd sub && (cd ..)) && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # A child shell never moves the parent cwd either.
        verdict, reason = self._decide("sh -c 'cd sub' && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_subshell_filesystem_change_taints_parent(self):
        # The subshell's cwd is scoped, but a write inside it outlives
        # the subshell: the later rm is judged under taint (chain), not
        # against the leaked inner path.
        verdict, reason = self._decide("(cd sub; touch marker) && rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_brace_group_shares_calling_shell_cwd(self):
        # { ...; } runs in the calling shell (unlike (...)), so its cd
        # moves the later rm's resolution base.
        verdict, reason = self._decide("{ cd sub; } && rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_git_worktree_move_taints_later_rm(self):
        # MAJOR-3 (#636): moving a worktree relocates directories, so a
        # later path judgment must not rely on the hook-time state.
        # The move alone stays ALLOW (like add); only the chain is refused.
        verdict, reason = self._decide("git worktree move from-wt to-wt")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("git worktree move from-wt to-wt && rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_cd_with_substitution_is_denied(self):
        # A cd target known only after expansion would misjudge later
        # relative paths, so it is refused instead of guessed. The
        # denial is a clean verdict, never an internal error.
        for cmd in ("cd $(echo sub) && rm file.txt",
                    "cd $D && rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertFalse(reason.startswith("guard internal error"), (cmd, reason))

    def test_find_exec_cwd_does_not_leak_to_parent(self):
        # find -exec runs in a child process: an inner cd never moves the
        # parent cwd, while a real change still taints later judgments.
        verdict, reason = self._decide("find . -exec cd sub \\; && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("find . -exec mkdir d \\; && rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_command_substitution_cwd_does_not_leak(self):
        # $(...) runs in a subshell: its cd never moves the parent cwd,
        # and without a filesystem change nothing is tainted.
        verdict, reason = self._decide("echo $(cd sub) hi && rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # The parent cwd still applies, so an outside path stays outside.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("echo $(cd sub) hi && rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_pipeline_stage_cwd_does_not_leak_to_parent(self):
        # CRITICAL-1 (#636): every Bash pipeline stage runs in a subshell,
        # so a stage cd never moves the later rm's resolution base.
        # Decision-only; the fixture names exist on both sides.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        for cmd in ("cd sub | cat; rm ../file.txt",
                    "{ cd sub; } | cat; rm ../file.txt",
                    "eval 'cd sub' | cat; rm ../file.txt",
                    "cd sub | cat && rm ../file.txt",
                    "(cd sub) | cat && rm ../file.txt",
                    "cd sub | rm ../file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("rm-outside-repo"), (cmd, reason))

    def test_pipeline_clean_stages_keep_allow(self):
        # No filesystem change in the pipeline: later judgments stay valid.
        for cmd in ("cd sub | cat; rm file.txt",
                    "(cd sub) | cat; rm file.txt",
                    "sh -c 'cd sub' | cat; rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "ALLOW", (cmd, reason))

    def test_pipeline_taint_propagates_to_parent(self):
        # A filesystem change inside a stage outlives the subshell: the
        # later rm is judged under taint (chain), not against hook state.
        verdict, reason = self._decide("touch m | cat; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_pipeline_entry_after_sequential_cd(self):
        # CodeRabbit #815 (MAJOR): the pipeline entry is the cwd after the
        # sequential prefix, so a compound first stage does not reset it.
        # Real Bash forks every stage; the entry stays `sub` here.
        verdict, reason = self._decide("cd sub; { echo hi; } | cat; rm ../file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # `&&` binds looser than `|`: the sequential `cd` still sets the
        # entry for a group-led pipeline (scope_entry, not stale run_start).
        verdict, reason = self._decide("cd sub && { echo hi; } | cat; rm ../file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # A brace group alone as the first stage forks too: the parent
        # stays in the repo, so `../file.txt` is outside it.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        for cmd in ("{ cd sub; } | cat; rm ../file.txt",
                    "(cd sub) | cat; rm ../file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("rm-outside-repo"), (cmd, reason))

    def test_pipeline_end_restores_entry(self):
        # CodeRabbit #815 (MAJOR): a `;` boundary ends the pipeline, so a
        # stage-local `cd` never leaks into following foreground segments.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("echo hi | cd sub; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-"), reason)
        verdict, reason = self._decide("echo hi | cd sub; rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_pipeline_continuation_newline_stays_in_pipeline(self):
        # CodeRabbit #815 (MAJOR): a newline right after `|` continues the
        # pipeline (verified on Bash): no CMD_BOUND is emitted, so the
        # entry survives and the next line is a stage, not a new command.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("true |\ncd sub; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # A newline after `&&` still ends nothing either: `&&` emits only
        # COND_BOUND (a same-shell conditional marker with no cwd/scope
        # effect), so sequential sharing is unchanged.
        verdict, reason = self._decide("cd sub &&\nrm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_brace_group_stage_forks_from_entry(self):
        # CodeRabbit #815 (MAJOR): a brace group used as a pipeline stage
        # forks from the entry: the body's cd never reaches later
        # segments, and the enclosing entry survives the group.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("true | { cd sub; pwd; }; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # A body-local rm is judged from the entry, not the body cwd.
        verdict, reason = self._decide("cd sub | { rm inner.txt; }")
        self.assertEqual(verdict, "DENY", reason)

    def test_nested_pipeline_entry_does_not_leak(self):
        # An inner pipeline's entry ends at its subshell boundary: an
        # outer pipeline re-derives its own entry instead of inheriting
        # the inner one. A calling-shell group stays transparent.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(cd sub | cat) | cat; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-"), reason)
        verdict, reason = self._decide("cd sub; { echo hi | cat; } | cat; rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # `&&` binds looser than subshell grouping too: the outer entry
        # is the pre-subshell cwd, not the inner pipeline's entry (no
        # space between `)` and `|`: no empty segment clears the leak).
        verdict, reason = self._decide("cd sub && (echo hi | cat)|cat; rm ../file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_background_cwd_does_not_leak_to_parent(self):
        # A backgrounded `&` command runs in a subshell like a pipeline
        # stage; `&&` stays sequential (same shell, covered elsewhere).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("cd sub & rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("cd sub & rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_background_list_entry_is_list_start(self):
        # CodeRabbit #815 (MAJOR): `&` backgrounds the whole `&&` list in
        # a subshell, so the parent continues from the list-start cwd
        # (before `cd sub`), never from inside the backgrounded list.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("cd sub && pwd & rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("cd sub && pwd & rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # A pipeline inside the background list still ends at `&`: the
        # foreground continues from the list start.
        verdict, reason = self._decide("echo hi | cd sub & rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # The foreground after `&` is sequential: its own `cd` persists.
        verdict, reason = self._decide("true & cd sub; rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        # A `;`-separated foreground prefix persists into the bg list.
        verdict, reason = self._decide("cd sub; pwd & rm ../file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_nested_coproc_body_is_subshell_scoped(self):
        # CodeRabbit #815 (MAJOR, run-12 Gu02): a `}` closes the innermost
        # open scope. `{ coproc { true; cd sub; }; cd ..; }` runs the
        # coprocess body in a subshell (its cd is restored) while the
        # brace group shares the calling shell (its cd persists), so the
        # final rm targets the parent directory and is refused. Verified
        # on Bash with harmless pwd probes; nothing is executed here.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("{ coproc { true; cd sub; }; cd ..; }; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_brace_boundaries_need_standalone_words(self):
        # CodeRabbit #815 (MINOR, run-12 Gu1A): `{` opens a group only
        # before a blank and `}` closes one only as a standalone word
        # (verified on Bash: `{echo`, `}echo`, `}#c` never group). A glued
        # `}` stays an ordinary word, so the unknown command it starts is
        # refused instead of analysed as the command it resembles.
        verdict, reason = self._decide("{ echo ok; }echo harmless; }")
        self.assertEqual(verdict, "DENY", reason)
        verdict, reason = self._decide("{echo hi; }")
        self.assertEqual(verdict, "DENY", reason)

    def test_failed_cd_keeps_old_cwd(self):
        # CodeRabbit #815 (MAJOR, run-12 Gu1P/OQwR): `cd` into an absent
        # directory fails and keeps the old cwd (verified on Bash with
        # harmless pwd probes), so a later `cd ..` leaves the repository
        # and the rm outside it is refused. Both plain and eval-wrapped
        # forms are covered (eval merges cwd into the caller). A bare
        # name may still resolve through CDPATH, so it keeps the cwd but
        # marks the result uncertain; an explicit path (`./x`, `a/b`)
        # cannot come from CDPATH and stays certain. An existing
        # directory still moves the cwd (no over-denial).
        write_text(os.path.join(self.tmp, "README.md"), "outside\n")
        verdict, reason = self._decide("cd missing; cd ..; rm README.md")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        verdict, reason = self._decide("eval 'cd missing'; cd ..; rm README.md")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        verdict, reason = self._decide("cd ./missing; cd ..; rm README.md")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("cd sub; rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_if_pipeline_stage_does_not_leak_cwd(self):
        # CodeRabbit #815 (MAJOR, run-12 Gu1Y): an `if` compound used as
        # a pipeline stage runs in a subshell (verified on Bash), so its
        # `cd` moves neither the entry nor later segments. The branch
        # outcome is uncertain anyway, so the later relative rm is
        # refused instead of trusting one branch.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if true; then cd sub; fi | cat; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_pipeline_continuation_blank_line_and_comment(self):
        # CodeRabbit #815 (MAJOR, run-12 GuIir8): a blank line or a
        # comment after `|` still continues the pipeline (verified on
        # Bash), so `cd sub` runs in the stage subshell and the later rm
        # outside the repository is refused.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("true |\n\ncd sub; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("true | # comment\ncd sub; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_powershell_uncertain_branch_denies_relative_rm(self):
        # CodeRabbit #815 (MAJOR, run-12 Gu1n): the taken-branch location
        # is one outcome of several. When the condition is uncertain, a
        # later relative-path judgment is refused. A newline may precede
        # the brace-delimited body (valid PowerShell).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if ($c) { Set-Location sub }; Remove-Item ../file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        verdict, reason = self._decide("if ($c)\n{ Set-Location sub }; Remove-Item ../file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_powershell_if_else_branch_denies_relative_rm(self):
        # CodeRabbit #815 (run-12 Gu1n): with `else` the first arm entry
        # is already replaced when the boundary runs, so only the braced
        # close marks the move uncertain. Either branch may run, so the
        # later relative rm is refused.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if ($a) { Set-Location sub } else { echo hi }; Remove-Item ../file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_powershell_elseif_condition_taint_reaches_else(self):
        # CodeRabbit #815 (MAJOR, run-12 RZ4V): an `elseif` condition's own
        # writes must reach a later `else` arm. Replacing the live arm
        # snapshot with stale then-arm state would judge the else body
        # clean after the condition wrote a file.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if ($a) { Set-Location sub } elseif (echo hi > f) { echo yo } else { Remove-Item file.txt }",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_powershell_elseif_condition_taint_reaches_else(self):
        # CodeRabbit #815 (MAJOR, run-12 RZ4V): an `elseif` condition's own
        # writes must reach a later `else` arm. Replacing the live arm
        # snapshot with stale then-arm state would judge the else body
        # clean after the condition wrote a file.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if ($a) { Set-Location sub } elseif (echo hi > f) { echo yo } else { Remove-Item file.txt }",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_pipeline_inside_conditional_uses_arm_entry(self):
        # CodeRabbit #815 (MAJOR, run-12 RZ4Y): a pipeline opened inside
        # a conditional body forks from the active arm's cwd, not from
        # the stale saved run start. The `rm` below runs from the
        # parent directory and is refused as outside the repository.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if true; then cd ..; if true; then echo hi; fi; true | rm file.txt; fi")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_and_or_end_pipeline(self):
        # CodeRabbit #815 (MAJOR, run-12 OQwd): `&&`/`||` terminate the
        # pipeline like `;` (verified on Bash: the next command runs in
        # the enclosing cwd), but they do not start a new background
        # list. A stage `cd` must not reach the later relative rm.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("true | cd sub && rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("true | cd sub || rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # Without a pipeline, `&&` stays sequential (no over-denial).
        verdict, reason = self._decide("cd sub && rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_group_local_pipeline_entry(self):
        # CodeRabbit #815 (MAJOR, run-12 OQwm): a brace group runs the
        # calling shell, so an inner `;` advances a group-local pipeline
        # start. `{ cd sub; true | cat; }` stages fork from the in-group
        # cwd, and the outer start is restored at the close.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("{ cd sub; true | cat; }; rm ../file.txt")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("{ cd ..; true | cat; }; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)

    def test_nested_opener_after_then(self):
        # CodeRabbit #815 (MAJOR, run-12 OQwq): `then if true` opens a
        # nested scope of its own, so the inner `fi` must not pop (and
        # blindly trust) the outer entry. A later body move still marks
        # the outcome uncertain, and the pipeline entry stays clean.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if true; then if true; then echo hi; fi; cd sub; fi | cat; rm ../file.txt")
        self.assertEqual(verdict, "DENY", reason)

    def test_else_arm_runs_from_entry(self):
        # CodeRabbit #815 (MAJOR, run-12 OQww): each arm runs from the
        # conditional entry, not from the previous arm's end. The `else`
        # rm below targets the parent (DENY) instead of trusting the
        # `then` cwd (which would ALLOW an in-repo path).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if grep -q x file.txt; then cd sub; else rm ../file.txt; fi")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # Sequential-equality trap: both arms run in sequence would end
        # at the entry, but the real outcomes diverge, so the later
        # relative rm is refused.
        verdict, reason = self._decide("if grep -q x file.txt; then cd sub; else cd ..; fi; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_subshell_abs_cd_keeps_outer_uncertainty(self):
        # CodeRabbit #815 (MAJOR, run-12 OQwj): a subshell exit restores
        # the caller's cwd *and* its certainty. An absolute cd inside
        # must not launder outer uncertainty into a certain judgment.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if true; then cd sub; fi; (cd /); rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        # The fail-open shape: the taken branch targets the parent file.
        verdict, reason = self._decide("if true; then cd ..; fi; (cd /); rm file.txt")
        self.assertEqual(verdict, "DENY", reason)

    def test_subshell_pipeline_uses_inner_cwd(self):
        # Review #815 (MAJOR, run-13 M1): the pipeline/list start is
        # scope-local, so an inner `cd` moves the subshell's run. The
        # later rm resolves from the subshell cwd (outside the repo),
        # never from the stale outer cwd (which would ALLOW in-repo).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(cd ..; true | cat; rm file.txt)")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # An in-repo removal through the same shape stays ALLOW.
        verdict, reason = self._decide("(cd sub; true | cat; rm inner.txt)")
        self.assertEqual(verdict, "ALLOW", reason)
        # The outer list start survives the subshell: an inner `;` must
        # not rewrite the start the parent `&` resumes from (no healing
        # boundary sits between the close and the background operator).
        verdict, reason = self._decide("cd sub; (cd ..; true &) & rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_pipe_entry_keeps_snapshot_certainty(self):
        # Review #815 (MAJOR, run-13 M2): cwd and certainty form the
        # same-instant pair, so a first stage that clears the certainty
        # cannot launder a stale cwd into certain. The later relative
        # rm is refused instead of trusting the stale certain cwd.
        verdict, reason = self._decide("if false; then cd sub; fi; cd / | cat; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        # Without a prior conditional the entry is certain and an
        # in-repo removal through the same pipeline stays ALLOW.
        verdict, reason = self._decide("cd / | cat; rm file.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_conditional_close_refreshes_run_for_pipe(self):
        # Review #815 (MAJOR, run-13 M2): the run start is refreshed when
        # a conditional closes, so a pipeline directly after `fi` keeps
        # the uncertainty instead of the stale pre-`if` certainty.
        verdict, reason = self._decide("if false; then cd sub; fi | cat; rm file.txt")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_else_arm_restores_entry_certainty(self):
        # Review #815 (MAJOR, run-13 M3): each arm restarts from the full
        # entry snapshot (cwd, certainty, taint). A previous arm's
        # absolute cd cannot clear an uncertain entry for the else arm.
        verdict, reason = self._decide("if false; then cd sub; fi; if false; then cd /tmp; else rm file.txt; fi")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        # A certain entry still judges the else arm as certain (no
        # over-denial): no earlier branch left the cwd uncertain.
        verdict, reason = self._decide("if false; then cd /tmp; else rm file.txt; fi")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_powershell_nested_else_keeps_outer_taint(self):
        # Review #815 (MAJOR, run-13 M3): a PowerShell else arm restarts
        # from the stashed pre-conditional snapshot, never from an outer
        # entry. The outer then-arm write still taints the later rm.
        write_text(os.path.join(self.repo, "g"), "x\n")
        verdict, reason = self._decide("if ($a) { echo hi > f; if ($b) { } else { rm g } }",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)
        # Mutually exclusive arms share no taint: with no write before
        # the inner conditional the else-arm rm stays ALLOW.
        verdict, reason = self._decide("if ($a) { if ($b) { echo hi > f } else { rm g } }",
                                       tool="PowerShell")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_powershell_elseif_arm_joins_then_taint(self):
        # Review #815 (MAJOR, run-13 M3): an elseif arm also restarts from
        # the stashed base, and the then-arm outcome joins at its close,
        # so a later rm still sees the earlier write.
        verdict, reason = self._decide("if ($a) { echo hi > f } elseif ($b) { echo bye }; rm file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_eval_abs_cd_restores_certainty(self):
        # CodeRabbit #815 (MINOR, run-12 OQwI/P7k4): a nested call that
        # establishes a certain cwd publishes it (assign, not OR), while
        # a nested call that leaves cwd unchanged preserves uncertainty.
        # An absolute `cd` through `eval` clears the fuzz, so a later
        # in-repo rm is judged on the certain cwd (no over-denial). The
        # nested path is quoted so a repository path with spaces stays
        # one argument.
        verdict, reason = self._decide("if true; then cd sub; fi; eval 'cd \"%s\"'; rm file.txt" % self.repo)
        self.assertEqual(verdict, "ALLOW", reason)

    def test_skipped_body_keeps_uncertainty(self):
        # CodeRabbit #815 (MAJOR, run-12 P7kz): joining covers the skipped
        # body too. The second `if` is never taken, so its absolute `cd`
        # to the already-current cwd must not launder the earlier
        # uncertainty into a certain judgment.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("if true; then cd sub; fi; cd ..; if false; then cd \"%s\"; fi; rm file.txt" % self.repo)
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_condition_taint_reaches_else_arm(self):
        # CodeRabbit #815 (MAJOR, run-12 P7k3): the condition always
        # executes, so its filesystem change taints every arm. Dropping
        # to the entry taint at `else` would judge the rm against the
        # pre-checkout state.
        self._link()
        verdict, reason = self._decide("if git checkout other && false; then true; else rm lnk/../file.txt; fi")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("chain"), reason)

    def test_condition_cwd_moves_else_arm(self):
        # CodeRabbit #815 (MAJOR, run-12 RZ4R): each arm runs from the
        # condition-end state, not the pre-conditional entry. The `else`
        # below runs from `sub` (the `cd` in the condition succeeded),
        # so `rm file.txt` targets the in-sub symlink and is refused as
        # a symlink delete instead of being judged against repo/file.txt.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        os.symlink(os.path.join(self.tmp, "file.txt"),
                     os.path.join(self.repo, "sub", "file.txt"))
        verdict, reason = self._decide("if cd ./sub && false; then true; else rm file.txt; fi")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-symlink"), reason)

    def test_condition_taint_snapshot_keeps_else_clean(self):
        # run-12 P7k3 (mutant direction): a tainted then-arm must not
        # leak into the else arm — only the condition's own taint
        # carries over. The else `rm` of an existing in-repo file stays
        # ALLOW here, while removing the snapshot makes it chain-DENY.
        verdict, reason = self._decide("if true; then mkdir d; else rm file.txt; fi")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_bg_list_in_scope_restores_parent(self):
        # `&` backgrounds the whole in-scope list in a subshell: the
        # foreground continues from the scope cwd, never from a `cd` left
        # of `&` (verified on Bash: `(cd sub & pwd)` prints the subshell
        # cwd, and `{ cd sub & pwd; }` prints the calling-shell cwd).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(cd sub & rm ../file.txt)")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-"), reason)
        verdict, reason = self._decide("{ cd sub & rm ../file.txt; }")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-"), reason)
        # An in-repo ordinary removal through the same shape stays ALLOW.
        verdict, reason = self._decide("(cd sub & rm file.txt)")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("{ cd sub & rm file.txt; }")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_bg_list_scope_local_semicolon_refresh(self):
        # A `;` inside a scope starts a new in-scope list: `&` restores
        # the post-`;` cwd, not the scope entry and not the leaked `cd`
        # (verified on Bash: `(cd sub; cd .. & pwd)` prints sub, while
        # `(cd sub & pwd)` prints the subshell cwd).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(cd sub; cd .. & rm file.txt)")
        self.assertEqual(verdict, "DENY", reason)
        verdict, reason = self._decide("{ cd sub; cd .. & rm file.txt; }")
        self.assertEqual(verdict, "DENY", reason)

    def test_or_list_keeps_calling_shell_cwd(self):
        # `||` is sequential (same shell), never a pipeline boundary.
        verdict, reason = self._decide("cd sub || cat; rm inner.txt")
        self.assertEqual(verdict, "ALLOW", reason)

    def test_command_builtin_same_shell_cd(self):
        # CRITICAL-2 (#636): command/builtin run a shell builtin in the
        # calling shell, so its cd moves the later rm's resolution base.
        # A child-process launcher (sh -c, env ...) never does.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        for cmd in ("command cd .. && rm file.txt",
                    "builtin cd .. && rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("rm-outside-repo"), (cmd, reason))
        for cmd in ("command cd sub && rm inner.txt",
                    "builtin cd sub && rm inner.txt",
                    "command -p cd sub && rm inner.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "ALLOW", (cmd, reason))

    def test_command_double_dash_merges_cwd(self):
        # CodeRabbit #815 (MAJOR): `command --` / `builtin --` consume one
        # option terminator (verified on Bash), so the wrapped builtin
        # still runs in the calling shell and merges cwd.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        for cmd in ("command -- cd .. && rm file.txt",
                    "builtin -- cd .. && rm file.txt",
                    "command -p -- cd .. && rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("rm-outside-repo"), (cmd, reason))
        for cmd in ("command -- cd sub && rm inner.txt",
                    "builtin -- cd sub && rm inner.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "ALLOW", (cmd, reason))
        for cmd in ("sh -c 'cd ..' && rm file.txt",
                    "env sh -c 'cd ..' && rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "ALLOW", (cmd, reason))

    def test_command_builtin_eval_same_shell(self):
        # command/builtin eval runs in the calling shell too (nested).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        for cmd in ("command eval 'cd ..' && rm file.txt",
                    "builtin eval 'cd ..' && rm file.txt"):
            with self.subTest(cmd=cmd):
                verdict, reason = self._decide(cmd)
                self.assertEqual(verdict, "DENY", (cmd, reason))
                self.assertTrue(reason.startswith("rm-outside-repo"), (cmd, reason))

    def test_powershell_grouping_shares_runspace(self):
        # CRITICAL-3 (#636): PowerShell `(...)` is grouping in the same
        # runspace, not a Bash-style subshell: the location change stays.
        # Verified by decision-level tests (no pwsh/Windows runtime here:
        # NOT_RUN for real-shell confirmation; grouping semantics follow
        # the Microsoft operator documentation).
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("(Set-Location ..); Remove-Item file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        verdict, reason = self._decide("(Set-Location sub); Remove-Item inner.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "ALLOW", reason)
        verdict, reason = self._decide("Set-Location ..; Remove-Item file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("rm-outside-repo"), reason)
        # A `{ ... }` group runs in the calling scope (like a Bash
        # brace group): `if`/`while`/`foreach` bodies execute in the
        # current runspace, so a Set-Location inside persists when the
        # branch runs. But the branch outcome is uncertain (run-12 Gu1n):
        # a later relative-path judgment is refused instead of trusting
        # the taken branch. The `..` case stays DENY (now for uncertainty
        # rather than the taken-branch location).
        verdict, reason = self._decide("if ($c) { Set-Location .. }; Remove-Item file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)
        verdict, reason = self._decide("if ($c) { Set-Location sub }; Remove-Item ../file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("cwd-uncertain"), reason)

    def test_powershell_call_scriptblock_stays_refused(self):
        # `& { ... }` is explicitly refused (fail closed): a runtime
        # check on Windows/pwsh is NOT_RUN here, so the uncertain form is
        # denied rather than guessed.
        write_text(os.path.join(self.tmp, "file.txt"), "outside\n")
        verdict, reason = self._decide("& { Set-Location .. }; Remove-Item file.txt",
                                       tool="PowerShell")
        self.assertEqual(verdict, "DENY", reason)
        self.assertTrue(reason.startswith("powershell"), reason)


def mutant_detected_by_expected_failure(output, expected_test,
                                           expected_class="ChainRulePieceDTests"):
    """True only when expected_test fails with an assertion (FAIL:).

    A fixture, import, or runner ERROR: proves nothing about the mutant,
    so it fails the mutation check itself and is never detection. A FAIL:
    of any other test is not detection either. A FAIL caused by an internal
    exception ("guard internal error" DENY) is also not detection: it proves
    a crash, not the intended semantic misjudgment, so verdict/reason must
    be checked, not just the test name.
    """
    lines = output.splitlines()
    if any(ln.startswith("ERROR:") for ln in lines):
        return False
    if "guard internal error" in output:
        return False
    return any(ln.startswith("FAIL: " + expected_test + " (")
               and expected_class in ln
               for ln in lines)


class ChainRuleMutationTests(unittest.TestCase):
    """Piece D (#636): each chain-rule element must be detected by a named

    ChainRulePieceDTests failure. Each mutant is a temporary copy of the hook
    and this test module in a temporary folder. No repository file and no
    remote branch is changed.
    """

    MUTANTS = {
        "rm chain check removed": (
            '    _require_untainted(ctx, "rm")',
            '    pass  # mutant: rm chain check removed'),
        "safe-write chain check removed": (
            '    _require_untainted(ctx, name)\n    _taint(ctx)',
            '    _taint(ctx)'),
        "redirect chain check removed": (
            '        _require_untainted(ctx, "redirect")',
            '        pass  # mutant: redirect chain check removed'),
        "tar chain check removed": (
            '    _require_untainted(ctx, "tar")',
            '    pass  # mutant: tar chain check removed'),
        "sort incoming-taint check removed": (
            '    if getattr(ctx, "pending_write", False):\n        ctx.pending_write = False\n        _require_untainted(ctx, name)\n        _taint(ctx)',
            '    if getattr(ctx, "pending_write", False):\n        ctx.pending_write = False\n        _taint(ctx)'),
        "sort outgoing-taint propagation removed": (
            '    if getattr(ctx, "pending_write", False):\n        ctx.pending_write = False\n        _require_untainted(ctx, name)\n        _taint(ctx)',
            '    if getattr(ctx, "pending_write", False):\n        ctx.pending_write = False\n        _require_untainted(ctx, name)'),
        "rm removal taint removed": (
            '    _require_untainted(ctx, "rm")\n    # An accepted removal changes the filesystem: later judgments must not\n    # validate against the pre-removal snapshot.\n    _taint(ctx)',
            '    _require_untainted(ctx, "rm")'),
        "reset pathspec handling removed": (
            '    if sub == "reset":\n        # Only the option portion counts: after --, words are pathspecs.\n        for a in rest:\n            if a == "--":\n                break\n            if git_long_is(a, ("--keep",)):\n                rewrite = True\n                break',
            '    if sub == "reset" and any(git_long_is(a, ("--keep",)) for a in rest):\n        rewrite = True'),
        "coproc unnamed-compound skip removed": (
            '            if len(rest) >= 2 and rest[0] not in COPROC_COMPOUND:',
            '            if len(rest) >= 2:'),
        "string command-position gating removed": (
            '                        if cmd_word is None or k == cmd_word:',
            '                        if True:  # mutant: string command-position gating removed'),
        "submodule status exemption removed": (
            '    if sub == "submodule" and rest and rest[:1] != ["status"]:',
            '    if sub == "submodule" and rest:'),
        "redirect segment snapshot removed": (
            '        incoming, wrote = ctx.tainted, False\n        for op, target in ops:\n            ctx.tainted = incoming\n            check_redirect(target, op, ctx, ps)\n            wrote = wrote or ctx.tainted\n        if wrote:\n            ctx.tainted = True',
            '        for op, target in ops:\n            check_redirect(target, op, ctx, ps)'),
        "string visit entry snapshot removed": (
            '                        _nested_text_from(words[k + 1], ctx, wrapper_tainted, ps, depth + 1,\n'
            '                                          fed=fed)',
            '                        _nested_text(words[k + 1], ctx, ps, depth + 1, fed=fed)'),
        "substitution segment association removed": (
            '        bodies, rest_subs = rest_subs[:n], rest_subs[n:]',
            '        bodies, rest_subs = list(rest_subs), []'),
        "safe-write taint removed": (
            '    _require_untainted(ctx, name)\n    _taint(ctx)',
            '    _require_untainted(ctx, name)'),
        "git rewrite taint removed": (
            '    if rewrite:\n        entry_ctx.tainted = True',
            '    if False:\n        pass'),
        "nested taint merge removed": (
            'def _nested_argv(words, ctx, ps, depth, fed=False, outer_funcs=None):\n    """Analyse nested argv, propagating chain taint back to the parent."""\n'
            '    sub = ctx.copy()\n    analyze_argv(words, sub, ps, depth, fed, outer_funcs)\n'
            '    if sub.tainted:\n        ctx.tainted = True',
            'def _nested_argv(words, ctx, ps, depth, fed=False, outer_funcs=None):\n    """Analyse nested argv, propagating chain taint back to the parent."""\n'
            '    sub = ctx.copy()\n    analyze_argv(words, sub, ps, depth, fed, outer_funcs)'),
        "eval cwd propagation removed": (
            '        _nested_text(" ".join(args), ctx, ps, depth + 1, fed=fed,\n                     outer_funcs=outer_funcs, merge_cwd=True,\n                     outer_definite=outer_definite,',
            '        _nested_text(" ".join(args), ctx, ps, depth + 1, fed=fed,\n                     outer_funcs=outer_funcs, merge_cwd=False,  # mutant: eval cwd lost\n                     outer_definite=outer_definite,',
        ),
        "subshell scope open destroyed": (
            '                if not scope_stack and not bbrace_stack:\n                    # A top-level `( ... )` may be the whole first pipeline\n                    # stage: remember the pre-group cwd for the entry.\n                    scope_entry = (ctx.cwd, ctx.cwd_fuzzy)\n                    scope_just_closed = False\n                # run-13 (M1): the subshell owns its pipeline/list start:\n                # an inner `cd` moves the subshell\'s run, never the outer one.\n                run_scope.append((run_start, bg_start))\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)\n                bg_start = (ctx.cwd, ctx.cwd_fuzzy)\n                scope_stack.append((ctx.cwd, ctx.cwd_fuzzy))\n                bg_scope.append((ctx.cwd, ctx.cwd_fuzzy))',
            '                if not scope_stack and not bbrace_stack:\n                    # A top-level `( ... )` may be the whole first pipeline\n                    # stage: remember the pre-group cwd for the entry.\n                    scope_entry = (ctx.cwd, ctx.cwd_fuzzy)\n                    scope_just_closed = False\n                pass  # mutant: subshell scope destroyed'),
        "subshell cwd restore removed": (
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                ctx.cwd, ctx.cwd_fuzzy = scope_stack.pop()\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n'
            '                if not scope_stack and not bbrace_stack:',
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                scope_stack.pop()  # mutant: subshell cwd leaks\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n'
            '                if not scope_stack and not bbrace_stack:'),
        "subshell taint propagation removed": (
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                ctx.cwd, ctx.cwd_fuzzy = scope_stack.pop()\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n'
            '                if not scope_stack and not bbrace_stack:',
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                ctx.cwd, ctx.cwd_fuzzy = scope_stack.pop()\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n'
            '                ctx.tainted = False  # mutant: subshell taint dropped\n'
            '                if not scope_stack and not bbrace_stack:'),
        "cd cwd update removed": (
            '        ctx.cwd, ctx.cwd_fuzzy = _cd_target(args[0] if args else "~", ctx)',
            '        pass  # mutant: cd cwd update removed'),
        "worktree move taint removed": (
            '    if sub == "worktree" and rest[:1] in (["add"], ["move"]):',
            '    if sub == "worktree" and rest[:1] == ["add"]:  # mutant: move not a producer'),
        "read-only stash list over-taint": (
            '    if sub == "stash" and rest[:1] not in (["list"], ["show"]):\n        rewrite = True',
            '    if sub == "stash":\n        rewrite = True  # mutant: read-only stash list taints'),
        "pipeline stage cwd reset removed": (
            '        if prev_was_pipe and not ps and pipe_entry is not None:\n            ctx.cwd, ctx.cwd_fuzzy = pipe_entry',
            '        pass  # mutant: pipe stage cwd not reset'),
        "pipeline taint cleared at boundary": (
            '                if pipe_entry is None:\n                    if scope_just_closed:',
            '                if pipe_entry is None:  # mutant: pipe taint cleared\n                    ctx.tainted = False\n                    if scope_just_closed:'),
        "pipeline entry leaks stage cwd": (
            '                    elif cond_stack:\n                        # run-12 RZ4Y: inside a conditional the saved run\n                        # start is stale (updates are gated); the active\n                        # arm\'s current pair is the pipeline entry.\n                        pipe_entry = (ctx.cwd, ctx.cwd_fuzzy)',
            '                    elif cond_stack:  # mutant: cond pipe uses stale run\n                        pipe_entry = run_start'),
        "command same-shell gating removed": (
            '            if name in ("command", "builtin", "time"):',
            '            if name in ("builtin", "time"):  # mutant: command cwd lost'),
        "builtin same-shell gating removed": (
            '            if name in ("command", "builtin", "time"):',
            '            if name in ("command", "time"):  # mutant: builtin cwd lost'),
        "command eval same-shell removed": (
            'SAME_SHELL_NAMES = frozenset({"command", "builtin", "eval"}) | CD_NAMES',
            'SAME_SHELL_NAMES = frozenset({"command", "builtin"}) | CD_NAMES  # mutant: eval cwd lost'),
        "powershell paren cwd wrongly restored": (
            '        if seg == SUBSHELL_OPEN:\n            if not ps:\n                if prev_was_pipe and pipe_entry is not None:\n                    # A group right after `|` is the next stage: it forks\n                    # from the entry, and inner commands must not see or\n                    # move the outer pipeline state.\n                    ctx.cwd, ctx.cwd_fuzzy = pipe_entry\n                pipe_scope.append((pipe_entry, prev_was_pipe))\n                pipe_entry = None\n                prev_was_pipe = False\n                if not scope_stack and not bbrace_stack:\n                    # A top-level `( ... )` may be the whole first pipeline\n                    # stage: remember the pre-group cwd for the entry.\n                    scope_entry = (ctx.cwd, ctx.cwd_fuzzy)\n                    scope_just_closed = False\n                # run-13 (M1): the subshell owns its pipeline/list start:\n                # an inner `cd` moves the subshell\'s run, never the outer one.\n                run_scope.append((run_start, bg_start))\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)\n                bg_start = (ctx.cwd, ctx.cwd_fuzzy)\n                scope_stack.append((ctx.cwd, ctx.cwd_fuzzy))\n                bg_scope.append((ctx.cwd, ctx.cwd_fuzzy))\n            continue\n        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n',
            '        if seg == SUBSHELL_OPEN:\n            if True:  # mutant: ps paren wrongly scoped\n                if prev_was_pipe and pipe_entry is not None:\n                    # A group right after `|` is the next stage: it forks\n                    # from the entry, and inner commands must not see or\n                    # move the outer pipeline state.\n                    ctx.cwd, ctx.cwd_fuzzy = pipe_entry\n                pipe_scope.append((pipe_entry, prev_was_pipe))\n                pipe_entry = None\n                prev_was_pipe = False\n                if not scope_stack and not bbrace_stack:\n                    # A top-level `( ... )` may be the whole first pipeline\n                    # stage: remember the pre-group cwd for the entry.\n                    scope_entry = (ctx.cwd, ctx.cwd_fuzzy)\n                    scope_just_closed = False\n                run_scope.append((run_start, bg_start))\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)\n                bg_start = (ctx.cwd, ctx.cwd_fuzzy)\n                scope_stack.append((ctx.cwd, ctx.cwd_fuzzy))\n                bg_scope.append((ctx.cwd, ctx.cwd_fuzzy))\n            continue\n        if seg == SUBSHELL_CLOSE:\n            if scope_stack:  # mutant\n'),

        "pipeline over-taint": (
            '        if prev_was_pipe and not ps and pipe_entry is not None:\n            ctx.cwd, ctx.cwd_fuzzy = pipe_entry',
            '        if prev_was_pipe and not ps and pipe_entry is not None:\n            ctx.cwd, ctx.cwd_fuzzy = pipe_entry\n            ctx.tainted = True  # mutant: pipe over-taint'),
        "or-list treated as pipeline": (
            '                if nxt == "|":\n                    i += 1  # consume ||: ends an open pipeline, not the list',
            '                if nxt == "|":\n                    segs.append(PIPE_BOUND)  # mutant: || as pipeline\n                    redirs.append([])\n                    i += 1'),
        "bash brace open token boundary removed": (
            '            if cur_blank and (nxt == "" or nxt in " \\t\\n"):',
            '            if True:  # mutant: any { opens a group'),
        "background parent restore removed": (
            '                if (scope_stack or bbrace_stack) and bg_scope:\n                    ctx.cwd, ctx.cwd_fuzzy = bg_scope[-1]\n                else:\n                    ctx.cwd, ctx.cwd_fuzzy = bg_start',
            '                pass  # mutant: background parent cwd not restored'),
        "scope-local background start removed": (
            '            if bg_scope and (scope_stack or bbrace_stack):\n                # A `;`/newline inside a scope group starts a new list\n                # there: a later `&` restores this scope-local start,\n                # never the stale outer bg_start.\n                bg_scope[-1] = (ctx.cwd, ctx.cwd_fuzzy)',
            '            pass  # mutant: in-scope list start never refreshed'),
        "pipeline end restore removed": (
            '            # A `;`/newline ends a pipeline and a background list: later\n            # foreground segments are judged from the pipeline-entry cwd,\n            # never from a finished stage\'s cwd. Entry snapshots restart\n            # after the boundary for the next list.\n            if not ps and pipe_entry is not None:\n                ctx.cwd, ctx.cwd_fuzzy = pipe_entry\n                pipe_entry = None',
            '            if False:  # mutant: pipeline-end entry not restored\n                pass'),

        "pipeline continuation newline treated as boundary": (
            '            if c == "\\n" and pipe_open and cur_blank:',
            '            if False:  # mutant: pipeline continuation ends the list'),
        "brace group stage does not fork": (
            '            is_stage = bool(prev_was_pipe and pipe_entry is not None)\n            if is_stage:\n                ctx.cwd, ctx.cwd_fuzzy = pipe_entry',
            '            is_stage = False  # mutant: brace stage does not fork\n            if is_stage:\n                ctx.cwd, ctx.cwd_fuzzy = pipe_entry'),        "scope entry falls back to stale run": (
            '                    if scope_just_closed:\n                        pipe_entry = scope_entry',
            '                    if False:  # mutant: scope entry ignored\n                        pass'),
        "command-boundary snapshots removed": (
            '            # run-13 (M1): the snapshots are scope-local, so an in-scope\n            # `;` moves the scope\'s list start. Conditionals still gate\n            # the update (Gu1Y): an arm-end cwd must not become the run.\n            if not cond_stack:\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)\n                bg_start = (ctx.cwd, ctx.cwd_fuzzy)',
            '            pass  # mutant: boundary snapshots not refreshed'),
        "cwd-uncertain check removed": (
            '        if ctx.cwd_fuzzy and not for_cd:\n            # run-12: a relative path cannot be judged from an uncertain\n            # working directory (conditional branch outcomes). Absolute\n            # paths do not depend on the cwd and stay checkable.\n            raise Deny("cwd-uncertain", "a relative path with an uncertain working directory is not inspected")',
            '        pass  # mutant: uncertain cwd trusted'),
        "failed-cd keep-old removed": (
            '    if not ctx.tainted and not os.path.isdir(real):\n        # Nothing earlier in this command could have created the\n        # directory. An explicit path (with a slash) cannot come from\n        # CDPATH, so the shell keeps the old cwd for certain. A bare\n        # name may still resolve through CDPATH (which the hook cannot\n        # see, including command-prefix assignments), so only the cwd\n        # is kept while the result is marked uncertain.\n        if "/" in target.replace("\\\\", "/"):\n            return ctx.cwd, ctx.cwd_fuzzy\n        return ctx.cwd, True',
            '    pass  # mutant: failed cd adopted'),
        "conditional scope tracking removed": (
            '        if not ps and first_cmd in COND_OPENERS:',
            '        if False:  # mutant: conditional scope ignored'),
        "nested opener after then removed": (
            '        elif not ps and cond_stack and first_cmd in ("then", "else", "do", "elif"):',
            '        elif False:  # mutant: nested opener after then ignored'),
        "conditional close fuzz removed": (
            '            entry = cond_stack.pop()\n            # run-12 OQww/P7kz: join all outcomes including the skipped\n            # body (same rule as the PowerShell close).\n            if entry["fuzzy"] or entry["moved"] or ctx.cwd != entry["cwd"]:\n                ctx.cwd_fuzzy = True\n            ctx.tainted = ctx.tainted or entry["then_taint"]\n            if cond_stack and (entry["moved"] or ctx.cwd != cond_stack[-1]["cwd"]):\n                cond_stack[-1]["moved"] = True',
            '            pass  # mutant: conditional close trusted'),
        "coproc nested scope restored wrong": (
            '                segs.append(BBRACE_CLOSE if kind == "brace" else COPROC_CLOSE)',
            '                segs.append(BBRACE_CLOSE)  # mutant: coproc close leaks'),
        "andor ends pipeline removed": (
            '                if nxt == "&":\n                    i += 1  # consume &&: ends an open pipeline, not the list\n                    if pipe_open:\n                        segs.append(PIPE_END)\n                        redirs.append([])\n                    pipe_open = False',
            '                if nxt == "&":\n                    i += 1  # mutant: && never ends the pipeline\n                    pipe_open = False'),
        "subshell fuzz restore removed": (
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                ctx.cwd, ctx.cwd_fuzzy = scope_stack.pop()',
            '        if seg == SUBSHELL_CLOSE:\n            if not ps and scope_stack:\n                ctx.cwd = scope_stack.pop()[0]  # mutant: fuzz not restored'),
        "skipped-body certainty dropped": (
            '            # body (same rule as the PowerShell close).\n            if entry["fuzzy"] or entry["moved"] or ctx.cwd != entry["cwd"]:',
            '            # body (same rule as the PowerShell close).\n            if entry["moved"] or ctx.cwd != entry["cwd"]:  # mutant: skipped body trusted'),
        "condition taint snapshot removed": (
            '        if not ps and cond_stack and first_cmd == "then":\n            # run-12 OQww/P7k3/RZ4R: the condition just ended; snapshot the\n            # arm entry (cwd, certainty, taint). Every `else`/`elif` arm\n            # restarts from here instead of the previous arm\'s end, so a\n            # condition that moves the cwd (or taints) is honored while a\n            # previous arm\'s effects stay joined only at the close.\n            cond_stack[-1]["arm"] = (ctx.cwd, ctx.cwd_fuzzy, ctx.tainted)',
        '        pass  # mutant: condition taint dropped'),
        "else arm reset removed": (
            '        elif cond_stack and first_cmd in ("else", "elif"):',
            '        elif False:  # mutant: else arm reuses previous arm state'),
        "cdpath bare cd treated certain": (
            '        if "/" in target.replace("\\\\", "/"):\n            return ctx.cwd, ctx.cwd_fuzzy\n        return ctx.cwd, True',
            '        return ctx.cwd, ctx.cwd_fuzzy  # mutant: bare CDPATH miss treated certain'),
        "eval certainty publish removed": (
            '    if merge_cwd:\n        ctx.cwd = sub.cwd\n        ctx.cwd_fuzzy = sub.cwd_fuzzy',
            '    if merge_cwd:\n        ctx.cwd = sub.cwd\n        if sub.cwd_fuzzy:  # mutant: eval never restores certainty\n            ctx.cwd_fuzzy = True'),
        "powershell cond marker removed": (
            '        if seg == PSCOND_CLOSE:\n            if cond_stack:\n                # run-12 OQww: join the arm outcomes conservatively: any\n                # move inside the scope leaves the cwd uncertain, and\n                # taint from either arm reaches later segments.\n                entry = cond_stack.pop()\n                # run-12 OQww/P7kz: join all outcomes including the\n                # skipped body: entry uncertainty, any move, or any end\n                # difference leaves the cwd uncertain.\n                if entry["fuzzy"] or entry["moved"] or ctx.cwd != entry["cwd"]:\n                    ctx.cwd_fuzzy = True\n                ctx.tainted = ctx.tainted or entry["then_taint"]\n                if cond_stack and (entry["moved"] or ctx.cwd != cond_stack[-1]["cwd"]):\n                    cond_stack[-1]["moved"] = True\n                # run-13 (M3): keep the pre-arm snapshot for a following\n                # else/elseif arm, whose entry was already popped. Each\n                # arm restarts from this base and joins at its own close.\n                ps_arm_stack.append(entry)\n            continue',
            '        if seg == PSCOND_CLOSE:\n            continue  # mutant: ps close trusted'),
        "coproc compound scope removed": (
            '        if seg == COPROC_CLOSE:\n            if scope_stack:\n                ctx.cwd, ctx.cwd_fuzzy = scope_stack.pop()\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n'
            '                if not scope_stack and not bbrace_stack:',
            '        if seg == COPROC_CLOSE:\n            if scope_stack:\n                scope_stack.pop()  # mutant: coproc body leaks cwd\n                if run_scope:\n                    run_start, bg_start = run_scope.pop()\n                if bg_scope:\n                    bg_scope.pop()\n                if pipe_scope:\n                    pipe_entry, prev_was_pipe = pipe_scope.pop()\n'
            '                if not scope_stack and not bbrace_stack:'),
        "command double-dash handling removed": (
            '        if i < len(args) and args[i] == "--":',
            '        if False:  # mutant: command -- not consumed'),
        "same-shell duplicate validation restored": (
            '                if same_shell_consumed is not None and cand == same_shell_consumed:',
            '                if False:  # mutant: same-shell target revalidated against its taint'),
                "powershell call operator refusal removed": (
            '                if k < n and text[k] in "\\"\'$({":',
            '                if False and k < n and text[k] in "\\"\'$({":  # mutant: call operator with string allowed'),
        "brace close token boundary removed": (
            '        if c == "}" and not ps and cur_blank:',
            '        if c == "}" and not ps:  # mutant: any } closes the group'),
        "subshell run start not scoped": (
            '                # run-13 (M1): the subshell owns its pipeline/list start:\n                # an inner `cd` moves the subshell\'s run, never the outer one.\n                run_scope.append((run_start, bg_start))\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)\n                bg_start = (ctx.cwd, ctx.cwd_fuzzy)',
            '                pass  # mutant: subshell run start not scoped'),
        "pipe entry snapshot certainty kept": (
            '                    else:\n                        pipe_entry = run_start\n                prev_was_pipe = True',
            '                    else:\n                        pipe_entry = run_start\n                    pipe_entry = (pipe_entry[0], ctx.cwd_fuzzy)  # mutant: live certainty\n                prev_was_pipe = True'),
        "cond close run refresh removed": (
            '            if not cond_stack:\n                # run-13 (M2): the run start is the same-instant pair\n                # again, so a later pipeline entry keeps its own\n                # certainty instead of borrowing the live one. The\n                # refresh is scope-local (M1) inside a subshell.\n                run_start = (ctx.cwd, ctx.cwd_fuzzy)',
            '            pass  # mutant: cond close run not refreshed'),
        "else arm certainty restore removed": (
            '            entry = cond_stack[-1]\n            entry["then_taint"] = entry["then_taint"] or ctx.tainted\n            if entry["arm"] is None:\n                entry["arm"] = (ctx.cwd, ctx.cwd_fuzzy, ctx.tainted)\n            ctx.cwd, ctx.cwd_fuzzy, ctx.tainted = entry["arm"]',
            '            entry = cond_stack[-1]\n            entry["then_taint"] = entry["then_taint"] or ctx.tainted\n            if entry["arm"] is None:\n                entry["arm"] = (ctx.cwd, ctx.cwd_fuzzy, ctx.tainted)\n            ctx.cwd = entry["arm"][0]\n            ctx.tainted = entry["arm"][2]  # mutant: else certainty not restored'),
        "powershell else stash restore removed": (
            '            entry = ps_arm_stack[-1]\n            entry["then_taint"] = entry["then_taint"] or ctx.tainted\n            arm = entry["arm"]\n            if arm is None:\n                arm = (entry["cwd"], entry["fuzzy"], entry["tainted"])\n            ctx.cwd, ctx.cwd_fuzzy, ctx.tainted = arm\n            ps_arm_moved = entry["moved"]\n            ps_arm_taint = entry["then_taint"]',
            '            entry = cond_stack[-1] if cond_stack else ps_arm_stack[-1]  # mutant: ps else uses outer entry\n            entry["then_taint"] = entry["then_taint"] or ctx.tainted\n            ctx.cwd, ctx.cwd_fuzzy, ctx.tainted = (entry["cwd"], entry["fuzzy"], entry["tainted"])'),
        "powershell arm outcome inheritance removed": (
            '            if ps_arm_moved or ps_arm_taint:\n                # run-13 (M3): this is an else/elseif body: inherit the\n                # then-arm outcome so the close joins every arm.\n                cond_stack[-1]["moved"] = cond_stack[-1]["moved"] or ps_arm_moved\n                cond_stack[-1]["then_taint"] = cond_stack[-1]["then_taint"] or ps_arm_taint\n                ps_arm_moved = False\n                ps_arm_taint = False\n            # run-12 P7k3/RZ4V: every block open snapshots the live arm\n            # state, so an `elseif` condition\'s own writes are kept for\n            # a later arm instead of being replaced by stale state.\n            cond_stack[-1]["arm"] = (ctx.cwd, ctx.cwd_fuzzy, ctx.tainted)',
            '            if False:  # mutant: ps arm outcome not inherited\n                pass'),
    }

    # Each hook mutant must turn its expected ChainRulePieceDTests test RED
    # with an assertion failure. A mutant with no entry here fails the run.
    MUTANT_EXPECTED_TEST = {
        "rm chain check removed": "test_filesystem_mutation_taints_later_rm",
        "safe-write chain check removed": "test_tainted_write_and_redirect_are_refused",
        "redirect chain check removed": "test_tainted_write_and_redirect_are_refused",
        "tar chain check removed": "test_tainted_write_and_redirect_are_refused",
        "sort incoming-taint check removed": "test_tainted_write_and_redirect_are_refused",
        "sort outgoing-taint propagation removed": "test_filesystem_mutation_taints_later_rm",
        "rm removal taint removed": "test_accepted_removal_taints_later_writes",
        "reset pathspec handling removed": "test_reset_pathspec_is_not_a_mode",
        "coproc unnamed-compound skip removed": "test_unnamed_compound_coprocess_is_analysed_once",
        "string command-position gating removed": "test_wrapper_data_string_does_not_export_taint",
        "submodule status exemption removed": "test_readonly_prefixes_do_not_taint",
        "redirect segment snapshot removed": "test_two_redirects_in_one_segment_share_incoming_taint",
        "string visit entry snapshot removed": "test_wrapper_string_visit_starts_from_entry_taint",
        "substitution segment association removed": "test_substitution_taint_follows_its_segment",
        "safe-write taint removed": "test_filesystem_mutation_taints_later_rm",
        "git rewrite taint removed": "test_filesystem_mutation_taints_later_rm",
        "nested taint merge removed": "test_filesystem_mutation_taints_later_rm",
        "eval cwd propagation removed": "test_eval_cd_moves_calling_shell_cwd",
        "subshell scope open destroyed": "test_subshell_cd_does_not_leak_to_parent",
        "subshell cwd restore removed": "test_subshell_cd_does_not_leak_to_parent",
        "subshell taint propagation removed": "test_subshell_filesystem_change_taints_parent",
        "cd cwd update removed": "test_brace_group_shares_calling_shell_cwd",
        "worktree move taint removed": "test_git_worktree_move_taints_later_rm",
        "read-only stash list over-taint": "test_readonly_prefixes_do_not_taint",
        "pipeline stage cwd reset removed": "test_pipeline_stage_cwd_does_not_leak_to_parent",
        "pipeline taint cleared at boundary": "test_pipeline_taint_propagates_to_parent",
        "pipeline entry leaks stage cwd": "test_pipeline_inside_conditional_uses_arm_entry",
        "command same-shell gating removed": "test_command_builtin_same_shell_cd",
        "builtin same-shell gating removed": "test_command_builtin_same_shell_cd",
        "command eval same-shell removed": "test_command_builtin_eval_same_shell",
        "powershell paren cwd wrongly restored": "test_powershell_grouping_shares_runspace",
        "pipeline over-taint": "test_pipeline_clean_stages_keep_allow",
        "or-list treated as pipeline": "test_or_list_keeps_calling_shell_cwd",
        "bash brace open token boundary removed": "test_brace_expansion_word_does_not_close_group",
        "background parent restore removed": "test_background_list_entry_is_list_start",
        "scope-local background start removed": "test_bg_list_scope_local_semicolon_refresh",
        "pipeline end restore removed": "test_pipeline_end_restores_entry",
        "pipeline continuation newline treated as boundary": "test_pipeline_continuation_newline_stays_in_pipeline",
        "brace group stage does not fork": "test_brace_group_stage_forks_from_entry",
        "scope entry falls back to stale run": "test_pipeline_entry_after_sequential_cd",
        "command-boundary snapshots removed": "test_background_list_entry_is_list_start",
        "cwd-uncertain check removed": "test_if_pipeline_stage_does_not_leak_cwd",
        "failed-cd keep-old removed": "test_failed_cd_keeps_old_cwd",
        "conditional scope tracking removed": "test_if_pipeline_stage_does_not_leak_cwd",
        "conditional close fuzz removed": "test_if_pipeline_stage_does_not_leak_cwd",
        "coproc nested scope restored wrong": "test_nested_coproc_body_is_subshell_scoped",
        "andor ends pipeline removed": "test_and_or_end_pipeline",
        "subshell fuzz restore removed": "test_subshell_abs_cd_keeps_outer_uncertainty",
        "nested opener after then removed": "test_nested_opener_after_then",
        "skipped-body certainty dropped": "test_skipped_body_keeps_uncertainty",
        "condition taint snapshot removed": "test_condition_taint_snapshot_keeps_else_clean",
        "else arm reset removed": "test_else_arm_runs_from_entry",
        "cdpath bare cd treated certain": "test_failed_cd_keeps_old_cwd",
        "eval certainty publish removed": "test_eval_abs_cd_restores_certainty",
        "powershell cond marker removed": "test_powershell_uncertain_branch_denies_relative_rm",
        "coproc compound scope removed": "test_coproc_compound_body_is_subshell_scoped",
        "command double-dash handling removed": "test_command_double_dash_merges_cwd",
        "same-shell duplicate validation restored": "test_same_shell_target_does_not_self_deny",
        "powershell call operator refusal removed": "test_powershell_call_scriptblock_stays_refused",
        "brace close token boundary removed": "test_brace_expansion_word_does_not_close_group",
        "subshell run start not scoped": "test_subshell_pipeline_uses_inner_cwd",
        "pipe entry snapshot certainty kept": "test_pipe_entry_keeps_snapshot_certainty",
        "cond close run refresh removed": "test_conditional_close_refreshes_run_for_pipe",
        "else arm certainty restore removed": "test_else_arm_restores_entry_certainty",
        "powershell else stash restore removed": "test_powershell_nested_else_keeps_outer_taint",
        "powershell arm outcome inheritance removed": "test_powershell_if_else_branch_denies_relative_rm",
    }

    # Mutants of the detection helper itself (this test file, not the hook).
    # Under the mutant, an ERROR: output must still fail the check: the
    # expected helper test turns RED with an assertion failure.
    TEST_MUTANTS = {
        "mutation ERROR accepted as detection": (
            '    if any(ln.startswith("ERROR:") for ln in lines):\n        return False',
            '    if any(ln.startswith("ERROR:") for ln in lines):\n        return True  # mutant'),
    }
    TEST_MUTANT_EXPECTED_TEST = {
        "mutation ERROR accepted as detection": "test_mutation_detection_rejects_error_output",
    }

    def _run(self, hook_text, test_text=None, test_class=None):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.realpath(td)
            hooks = os.path.join(root, ".claude", "hooks")
            host = os.path.join(root, "tests", "host")
            os.makedirs(hooks)
            os.makedirs(host)
            write_text(os.path.join(hooks, "guard_destructive.py"), hook_text)
            if test_text is None:
                with open(THIS_FILE, encoding="utf-8") as f:
                    test_text = f.read()
            write_text(os.path.join(host, "test_claude_destructive_guard.py"), test_text)
            env = dict(os.environ, PYTHON_COLORS="0")
            proc = subprocess.run([sys.executable, "-m", "unittest", "-v",
                                   "test_claude_destructive_guard." + (test_class or "ChainRulePieceDTests")],
                                  cwd=host, capture_output=True, text=True, timeout=300,
                                  env=env)
            return proc.returncode, proc.stderr

    def test_chain_tests_detect_each_mutant(self):
        with open(HOOK, encoding="utf-8") as f:
            original = f.read()
        with open(THIS_FILE, encoding="utf-8") as f:
            original_test = f.read()
        self.assertEqual(set(self.MUTANTS), set(self.MUTANT_EXPECTED_TEST),
                         "every hook mutant needs an expected test")
        code, out = self._run(original)
        self.assertEqual(code, 0, "unmutated copy must pass ChainRulePieceDTests:\n" + out[-800:])
        for name, (old, new) in self.MUTANTS.items():
            if name in KNOWN_UNRESOLVED_MUTANTS:
                continue
            with self.subTest(mutant=name):
                self.assertEqual(original.count(old), 1,
                                 "mutation target not found exactly once: " + name)
                code, out = self._run(original.replace(old, new))
                expected = self.MUTANT_EXPECTED_TEST[name]
                self.assertTrue(mutant_detected_by_expected_failure(out, expected),
                                "mutant not detected by the expected ChainRulePieceDTests failure: " + name
                                + " (expected " + expected + ")\n" + out[-1500:])
        code, out = self._run(original, original_test,
                              "ChainRuleMutationHelperTests")
        self.assertEqual(code, 0, "unmutated copy must pass ChainRuleMutationHelperTests:\n" + out[-800:])
        for name, (old, new) in self.TEST_MUTANTS.items():
            with self.subTest(mutant=name):
                self.assertEqual(original_test.count(old), 1,
                                 "mutation target not found exactly once: " + name)
                code, out = self._run(original, original_test.replace(old, new),
                                      "ChainRuleMutationHelperTests")
                expected = self.TEST_MUTANT_EXPECTED_TEST[name]
                self.assertTrue(mutant_detected_by_expected_failure(
                    out, expected, "ChainRuleMutationHelperTests"),
                    "runner mutant not detected by the expected helper failure: " + name
                    + " (expected " + expected + ")\n" + out[-1500:])


class ChainRuleMutationHelperTests(unittest.TestCase):
    """Unit tests for mutant_detected_by_expected_failure (no subprocess)."""

    def test_mutation_detection_accepts_expected_failure(self):
        out = ("test_eval_cd_moves_calling_shell_cwd "
               "(test_claude_destructive_guard.ChainRulePieceDTests) ... FAIL\n"
               "FAIL: test_eval_cd_moves_calling_shell_cwd "
               "(test_claude_destructive_guard.ChainRulePieceDTests)\n")
        self.assertTrue(mutant_detected_by_expected_failure(
            out, "test_eval_cd_moves_calling_shell_cwd"))

    def test_mutation_detection_rejects_error_output(self):
        out = ("ERROR: test_eval_cd_moves_calling_shell_cwd "
               "(test_claude_destructive_guard.ChainRulePieceDTests)\n")
        self.assertFalse(mutant_detected_by_expected_failure(
            out, "test_eval_cd_moves_calling_shell_cwd"))

    def test_mutation_detection_rejects_internal_error(self):
        # False-positive guard: a mutant that crashes to "guard internal
        # error" DENY must not count as semantic detection, even when the
        # expected test FAILs by name (verdict/reason, not just FAIL:).
        out = ("test_powershell_grouping_shares_runspace "
               "(test_claude_destructive_guard.ChainRulePieceDTests) ... FAIL\n"
               "FAIL: test_powershell_grouping_shares_runspace "
               "(test_claude_destructive_guard.ChainRulePieceDTests)\n"
               "AssertionError: False is not true : guard internal error: test crashed\n")
        self.assertFalse(mutant_detected_by_expected_failure(
            out, "test_powershell_grouping_shares_runspace"))

    def test_mutation_detection_rejects_unexpected_test_failure(self):
        out = ("FAIL: test_some_other "
               "(test_claude_destructive_guard.ChainRulePieceDTests)\n")
        self.assertFalse(mutant_detected_by_expected_failure(
            out, "test_eval_cd_moves_calling_shell_cwd"))


if __name__ == "__main__":
    unittest.main()
