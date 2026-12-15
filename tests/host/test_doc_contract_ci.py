"""Issue #1239 C-01: the documentation-contract CI helper maps the analyzer exit code explicitly.

The helper (tools/doc_contract_ci.py) exists because the workflow shell cannot
read `$?` or use arrays without tripping the repository artifact guard. These
tests drive it as a real subprocess against a fake analyzer executable and
assert every branch: exit 0, exit 1 with a valid array (informational), exit 1
with invalid/missing JSON (failure), exit 2 (failure) and another code (failure).
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "tools" / "doc_contract_ci.py"
DOC_JSON = [
    {"id": "DOC002", "severity": "error", "message": "duplicate section 'A' | pipe",
     "documentType": "doc", "path": "docs/a.md", "line": 3, "column": None},
    {"id": "DOC009", "severity": "error", "message": "broken anchor",
     "documentType": "doc", "path": "docs/b.md", "line": None, "column": None},
]


class DocContractCiTest(unittest.TestCase):
    def setUp(self):
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.temp = Path(self._temporary.name)
        self.diagnostics = self.temp / "diagnostics.json"
        self.summary = self.temp / "summary.md"
        self.argv_record = self.temp / "argv.json"

    def fake_analyzer(self, exit_code, stdout="", stderr=""):
        """A real executable that behaves like the analyzer for one branch."""
        script = self.temp / "fake-analyzer"
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            f"open({str(self.argv_record)!r}, 'w', encoding='utf-8').write(json.dumps(sys.argv[1:]))\n"
            f"sys.stdout.write({stdout!r})\n"
            f"sys.stderr.write({stderr!r})\n"
            f"sys.exit({exit_code})\n",
            encoding="utf-8")
        script.chmod(0o755)
        return script

    def run_helper(self, *extra, summary=True, analyzer=None):
        environment = dict(os.environ)
        environment.pop("GITHUB_STEP_SUMMARY", None)
        if summary:
            environment["GITHUB_STEP_SUMMARY"] = str(self.summary)
        command = [sys.executable, str(HELPER),
                   "--analyzer", str(analyzer or self.fake_analyzer(0)),
                   "--root", str(ROOT), "--contract", "documentation.contract.json",
                   "--base", "HEAD", "--diagnostics-out", str(self.diagnostics), *extra]
        return subprocess.run(command, capture_output=True, text=True, env=environment, timeout=120)

    def summary_text(self):
        return self.summary.read_text(encoding="utf-8") if self.summary.exists() else ""

    def test_exit_0_is_success(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(0))
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("no diagnostics", completed.stdout)
        self.assertEqual("", self.diagnostics.read_text(encoding="utf-8"))
        self.assertIn("no diagnostics (analyzer exit 0)", self.summary_text())

    def test_exit_1_with_array_is_informational(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(1, json.dumps(DOC_JSON)))
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertIn("2 diagnostic(s)", completed.stdout)
        self.assertIn("informational", completed.stdout)
        self.assertEqual(DOC_JSON, json.loads(self.diagnostics.read_text(encoding="utf-8")))
        summary = self.summary_text()
        self.assertIn("2 diagnostic(s)", summary)
        self.assertIn("DOC002", summary)
        self.assertIn("docs/a.md", summary)
        self.assertIn("pipe", summary)          # the table cell is escaped, not truncated

    def test_exit_1_with_object_is_failure(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(1, json.dumps({"id": "DOC002"})))
        self.assertEqual(2, completed.returncode)
        self.assertIn("without a valid diagnostics JSON array", completed.stderr)
        self.assertIn("execution error", self.summary_text())

    def test_exit_1_with_invalid_json_is_failure(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(1, "not json"))
        self.assertEqual(2, completed.returncode)
        self.assertIn("without a valid diagnostics JSON array", completed.stderr)
        self.assertEqual("not json", self.diagnostics.read_text(encoding="utf-8"))

    def test_exit_1_with_missing_output_is_failure(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(1, ""))
        self.assertEqual(2, completed.returncode)
        self.assertIn("without a valid diagnostics JSON array", completed.stderr)
        self.assertEqual("", self.diagnostics.read_text(encoding="utf-8"))

    def test_exit_2_is_failure(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(2, stderr="error: bad contract\n"))
        self.assertEqual(2, completed.returncode)
        self.assertIn("bad contract", completed.stderr)
        self.assertIn("exit 2", self.summary_text())

    def test_other_exit_code_is_failure(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(3, stderr="boom\n"))
        self.assertEqual(2, completed.returncode)
        self.assertIn("abnormal termination (exit 3)", completed.stderr)
        self.assertIn("abnormal termination (exit 3)", self.summary_text())

    def test_missing_analyzer_is_failure(self):
        completed = self.run_helper(analyzer=self.temp / "no-such-analyzer")
        self.assertEqual(2, completed.returncode)
        self.assertIn("cannot run", completed.stderr)
        self.assertIn("execution error", self.summary_text())

    def test_trusted_contract_is_forwarded_only_when_given(self):
        completed = self.run_helper(analyzer=self.fake_analyzer(0))
        self.assertEqual(0, completed.returncode, completed.stderr)
        plain = json.loads(self.argv_record.read_text(encoding="utf-8"))
        self.assertEqual(["check", "--root", str(ROOT), "--contract", "documentation.contract.json",
                          "--base", "HEAD", "--format", "json"], plain)

        trusted = self.temp / "trusted-contract.json"
        trusted.write_text("{}", encoding="utf-8")
        completed = self.run_helper("--trusted-contract", str(trusted), analyzer=self.fake_analyzer(0))
        self.assertEqual(0, completed.returncode, completed.stderr)
        forwarded = json.loads(self.argv_record.read_text(encoding="utf-8"))
        self.assertEqual(["--trusted-contract", str(trusted)], forwarded[-2:])
        self.assertEqual("json", forwarded[forwarded.index("--format") + 1])

    def test_no_summary_variable_is_not_an_error(self):
        completed = self.run_helper(summary=False, analyzer=self.fake_analyzer(1, json.dumps(DOC_JSON)))
        self.assertEqual(0, completed.returncode, completed.stderr)
        self.assertFalse(self.summary.exists())


if __name__ == "__main__":
    unittest.main()
