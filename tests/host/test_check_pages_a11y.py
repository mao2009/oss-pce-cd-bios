"""Regression tests for the structural a11y checks in tools/check_pages.py.

The checker must judge the element and the CSS rule, not whole-file substrings:
an attribute moved to another element must FAIL, while reordered attributes or
reformatted CSS with the same meaning must still PASS.
"""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

EN_TERMINAL = '<div class="terminal-inline" role="region" aria-label="Contributor quick start" tabindex="0">'
JA_TERMINAL = '<div class="terminal-inline" role="region" aria-label="開発者向けクイックスタート" tabindex="0">'
HERO_RULE = ".hero { padding: 7.5rem 0 5.7rem; position: relative; }"
FOCUS_RULE = ".terminal-inline:focus-visible { outline: 3px solid var(--amber); outline-offset: 4px; }"


def copy_tree(tmp_path):
    """Copy the minimum repo layout the checker resolves (site/, tools/, spec/)."""
    for rel in ("site/index.html", "site/ja/index.html", "site/llms.txt",
                "site/sitemap.xml", "site/assets/styles.css", "site/assets/mark.svg",
                "tools/check_pages.py", "spec/dev_implementations.json"):
        src = ROOT / rel
        dst = tmp_path / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dst)
    return tmp_path


def run_checker(root):
    proc = subprocess.run(["python3", "tools/check_pages.py"], cwd=root,
                          capture_output=True, text=True, timeout=120)
    return proc.returncode, (proc.stdout.strip() or proc.stderr.strip())


def read(root, rel):
    return (root / rel).read_text(encoding="utf-8")


def write(root, rel, text):
    (root / rel).write_text(text, encoding="utf-8")


def move_tabindex_elsewhere(text):
    """Keep a tabindex=\"0\" substring in the file but detach it from terminal-inline."""
    text = text.replace(' tabindex="0"', "", 1)
    return text.replace('<div class="share-panel" role="group"',
                        '<div class="share-panel" tabindex="0" role="group"', 1)


def strip_jsonld_name(text, name):
    """Remove one API name from the JSON-LD description block only."""
    start = text.find('<script type="application/ld+json">')
    end = text.find("</script>", start)
    return text[:start] + text[start:end].replace(name + ", ", "", 1) + text[end:]


class CheckPagesA11yTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory(prefix="check-pages-a11y-")
        self.addCleanup(self._tmp.cleanup)
        self.root = copy_tree(Path(self._tmp.name))

    def test_baseline_passes(self):
        code, out = run_checker(self.root)
        self.assertEqual(code, 0, out)

    def test_misplaced_attrs_fail(self):
        """tabindex moved off terminal-inline onto another element must FAIL."""
        for rel in ("site/index.html", "site/ja/index.html"):
            write(self.root, rel, move_tabindex_elsewhere(read(self.root, rel)))
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("terminal-inline keyboard region missing", out)

    def test_reordered_attrs_pass(self):
        """Same attributes in a different order are still the same region: PASS."""
        en = read(self.root, "site/index.html").replace(
            EN_TERMINAL,
            '<div tabindex="0" aria-label="Contributor quick start" role="region" class="terminal-inline">', 1)
        ja = read(self.root, "site/ja/index.html").replace(
            JA_TERMINAL,
            '<div tabindex="0" aria-label="開発者向けクイックスタート" role="region" class="terminal-inline">', 1)
        write(self.root, "site/index.html", en)
        write(self.root, "site/ja/index.html", ja)
        code, out = run_checker(self.root)
        self.assertEqual(code, 0, out)

    def test_hero_reformat_pass(self):
        """Whitespace-only reformat of the .hero rule must still PASS."""
        css = read(self.root, "site/assets/styles.css").replace(
            HERO_RULE,
            ".hero   {\n  padding: 7.5rem 0 5.7rem;\n  position: relative;\n}", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertEqual(code, 0, out)

    def test_hero_overflow_fail(self):
        """A separate .hero rule re-adding overflow clipping must FAIL."""
        css = read(self.root, "site/assets/styles.css")
        write(self.root, "site/assets/styles.css",
              css + "\n.hero { overflow: hidden; }\n")
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("overflow must not clip focus", out)

    def test_jsonld_missing_fail(self):
        """Removing one API name from the JSON-LD description must FAIL."""
        for rel in ("site/index.html", "site/ja/index.html"):
            write(self.root, rel, strip_jsonld_name(read(self.root, rel), "MA_COS"))
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("MA_COS", out)


if __name__ == "__main__":
    unittest.main()
