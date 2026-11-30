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

    # R3-2 scroll-padding mutants: the mobile 1rem html rule must live on exactly
    # 'html' inside a max-width media query; the base html rule keeps 6rem.
    def test_m02_scroll_unrelated_selector_fail(self):
        """M02: mobile scroll-padding moved to body must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            "  html { scroll-padding-top: 1rem; }",
            "  body { scroll-padding-top: 1rem; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing mobile scroll-padding override", out)

    def test_m03_scroll_unrelated_query_fail(self):
        """M03: mobile html rule under a non-max-width query must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            "@media (max-width: 980px) {",
            "@media (min-width: 1400px) {", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing mobile scroll-padding override", out)

    def test_m04_scroll_mobile_removed_fail(self):
        """M04: mobile html scroll-padding rule removed must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            "  html { scroll-padding-top: 1rem; }\n", "", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing mobile scroll-padding override", out)

    def test_m05_scroll_bad_value_fail(self):
        """M05: mobile html scroll-padding with the wrong value must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            "  html { scroll-padding-top: 1rem; }",
            "  html { scroll-padding-top: 2rem; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing mobile scroll-padding override", out)

    def test_m06_scroll_commented_out_fail(self):
        """M06: mobile html scroll-padding commented out must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            "  html { scroll-padding-top: 1rem; }",
            "  /* html { scroll-padding-top: 1rem; } */", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing mobile scroll-padding override", out)

    # R3-3 focus mutants: disabled outlines must not satisfy the check.
    def test_m07_outline_none_fail(self):
        """M07: outline:none on terminal-inline:focus-visible must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            ".terminal-inline:focus-visible { outline: none; outline-offset: 4px; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing terminal-inline focus style", out)

    def test_m08_outline_zero_fail(self):
        """M08: outline:0 on terminal-inline:focus-visible must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            ".terminal-inline:focus-visible { outline: 0; outline-offset: 4px; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing terminal-inline focus style", out)

    def test_m09_outline_width_zero_fail(self):
        """M09: outline-width:0 alongside a valid outline must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            ".terminal-inline:focus-visible { outline: 3px solid var(--amber); outline-offset: 4px; outline-width: 0; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing terminal-inline focus style", out)

    def test_m10_outline_commented_fail(self):
        """M10: terminal-inline focus rule commented out must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            "/* .terminal-inline:focus-visible { outline: 3px solid var(--amber); outline-offset: 4px; } */", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing terminal-inline focus style", out)

    def test_m11_outline_moved_fail(self):
        """M11: focus outline moved to an unrelated selector must FAIL."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            ".terminal-moved:focus-visible { outline: 3px solid var(--amber); outline-offset: 4px; }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertNotEqual(code, 0, out)
        self.assertIn("missing terminal-inline focus style", out)

    def test_m12_scroll_reformat_pass(self):
        """M12: whitespace-only reformat of the mobile html rule must PASS."""
        css = read(self.root, "site/assets/styles.css").replace(
            "  html { scroll-padding-top: 1rem; }",
            "  html   {\n    scroll-padding-top: 1rem;\n  }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertEqual(code, 0, out)

    def test_m13_outline_reordered_pass(self):
        """M13: reordered focus declarations with the same meaning must PASS."""
        css = read(self.root, "site/assets/styles.css").replace(
            FOCUS_RULE,
            ".terminal-inline:focus-visible { outline-offset: 4px; outline: 3px solid var(--amber); }", 1)
        write(self.root, "site/assets/styles.css", css)
        code, out = run_checker(self.root)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
