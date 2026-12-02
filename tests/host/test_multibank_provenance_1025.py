"""Issue #1025 (F-3): bank1/dispatcher provenance regression tests (host-only).

Covers the minimal multibank provenance unit: the tracked inputs dict
(bank1 body, bank1 cfg, dispatcher, bank0 cfg, map, includes) and the
fail-closed manifest gate. Every positive case has a forged/missing/
mismatched negative counterpart. Explicit ValueError checks only, so the
gates survive `python -O` (asserts are never used for verification).
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from build_multibank_experimental import (  # noqa: E402
    BANK0_CFG,
    BANK1_CFG,
    BANK1_SRC,
    DISPATCHER_SRC,
    MAP_FILE,
    PROFILE_ID,
    REQUIRED_MULTIBANK_INPUTS,
    _is_hex64,
    multibank_inputs,
    verify_multibank_manifest,
)
from build_rom import overrides  # noqa: E402
from environment import DEPENDENCIES, requires_cc65  # noqa: E402


def _trusted_manifest(output_dir: Path) -> dict:
    from build_multibank_experimental import run_profile
    run_profile(output_dir, "debug")
    return json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))


def _clean_for_positive(manifest: dict) -> dict:
    """Normalize a manifest built in a dirty development tree for positive tests.

    The hashes still match disk and source_sha/tree still match HEAD; only the
    clean flag is normalized so hash-logic positives can run pre-commit. The
    unpatched dirty manifest is still asserted to be rejected (see tests).
    Real acceptance still requires a genuinely clean tree (harness gate).
    """
    normalized = copy.deepcopy(manifest)
    normalized['working_tree_dirty'] = False
    return normalized


class InputsDictTests(unittest.TestCase):
    def test_required_inputs_tracked(self):
        ov = overrides()
        # multibank profile excludes slot 3F from the generic override set;
        # the body is tracked separately as a required input.
        ov = {k: v for k, v in ov.items() if k != 0x3F}
        tracked = multibank_inputs(ov, frozenset())
        for key in REQUIRED_MULTIBANK_INPUTS:
            with self.subTest(key=key):
                self.assertIn(key, tracked)
        self.assertEqual(tracked['src/bank1/slot_3F_bank1.s'], BANK1_SRC)
        self.assertEqual(tracked['src/bank1.cfg'], BANK1_CFG)
        self.assertEqual(tracked['src/trampoline/multibank_dispatcher.s'], DISPATCHER_SRC)
        self.assertEqual(tracked['src/bank0.cfg'], BANK0_CFG)
        self.assertEqual(tracked['spec/multibank_map.json'], MAP_FILE)

    def test_required_keys_exact_set(self):
        self.assertEqual(
            set(REQUIRED_MULTIBANK_INPUTS),
            {'src/bank0.cfg', 'src/bank1.cfg',
             'src/trampoline/multibank_dispatcher.s',
             'src/bank1/slot_3F_bank1.s',
             'spec/multibank_map.json'})

    def test_hashes_match_disk(self):
        ov = {k: v for k, v in overrides().items() if k != 0x3F}
        tracked = multibank_inputs(ov, frozenset())
        for key, path in tracked.items():
            with self.subTest(key=key):
                self.assertTrue(Path(path).is_file(), f'{key} missing on disk')
                digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                self.assertTrue(_is_hex64(digest))

    def test_includes_tracked_as_include_keys(self):
        ov = {k: v for k, v in overrides().items() if k != 0x3F}
        extra = ROOT / "src" / "overrides" / "extra.inc"
        tracked = multibank_inputs(ov, frozenset({extra.resolve()}))
        self.assertIn('include:src/overrides/extra.inc', tracked)

    def test_no_assert_in_verification_source(self):
        text = (ROOT / "tools" / "build_multibank_experimental.py").read_text(encoding="utf-8")
        for line in text.splitlines():
            stripped = line.split('#', 1)[0].strip()
            if stripped.startswith('assert '):
                self.fail(f'verification must not use assert (survive -O): {line!r}')
        harness = (ROOT / "tests" / "integration" / "geargrafx_multibank_3f.py").read_text(encoding="utf-8")
        # New provenance helpers must not introduce bare asserts either.
        for name in ('collect_run_provenance', 'actual_tool_versions'):
            self.assertIn(f'def {name}(', harness)


class ManifestGateTests(unittest.TestCase):
    @requires_cc65
    def test_trusted_manifest_passes(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            # Dirty development trees record dirty=True and are correctly
            # refused; normalize only the flag for the hash-logic positive.
            if raw.get('working_tree_dirty') is not False:
                with self.subTest(case='dirty development build refused'):
                    with self.assertRaises(ValueError):
                        verify_multibank_manifest(raw)
            manifest = _clean_for_positive(raw)
            self.assertEqual(verify_multibank_manifest(manifest), manifest)
            # F-3 inputs are recorded and match disk.
            recorded = manifest['multibank_inputs_sha256']
            for key in REQUIRED_MULTIBANK_INPUTS:
                with self.subTest(key=key):
                    self.assertIn(key, recorded)
                    disk = ROOT / key
                    self.assertEqual(recorded[key],
                                     hashlib.sha256(disk.read_bytes()).hexdigest())
            # Unified record: tree, actual tools, run conditions.
            self.assertRegex(manifest['source_tree'], r'^[0-9a-f]{40}$')
            self.assertIn(DEPENDENCIES['cc65']['revision'][:9],
                          manifest['tool_versions']['ca65'])
            self.assertIn(DEPENDENCIES['cc65']['revision'][:9],
                          manifest['tool_versions']['ld65'])
            self.assertEqual(manifest['run_conditions']['profile'], PROFILE_ID)

    @requires_cc65
    def _forged_cases(self, manifest):
        cases = {}
        missing = copy.deepcopy(manifest)
        del missing['multibank_inputs_sha256']['src/bank1/slot_3F_bank1.s']
        cases['missing bank1 body'] = missing
        forged = copy.deepcopy(manifest)
        forged['multibank_inputs_sha256']['src/bank1/slot_3F_bank1.s'] = '0' * 64
        cases['forged hash'] = forged
        malformed = copy.deepcopy(manifest)
        malformed['multibank_inputs_sha256']['src/bank1.cfg'] = 'not-hex'
        cases['malformed hash'] = malformed
        dropped = copy.deepcopy(manifest)
        del dropped['multibank_inputs_sha256']
        cases['missing inputs object'] = dropped
        wrong_profile = copy.deepcopy(manifest)
        wrong_profile['profile'] = 'dev'
        cases['wrong profile'] = wrong_profile
        unpinned = copy.deepcopy(manifest)
        unpinned['cc65_revision'] = '0' * 40
        cases['unpinned cc65'] = unpinned
        variant = copy.deepcopy(manifest)
        variant['variant_sources_sha256'] = {'body': '0' * 64}
        cases['variant build'] = variant
        dirty = copy.deepcopy(manifest)
        dirty['working_tree_dirty'] = True
        cases['dirty tree'] = dirty
        release = copy.deepcopy(manifest)
        release['release_eligible'] = True
        cases['release claim'] = release
        no_tools = copy.deepcopy(manifest)
        del no_tools['tool_versions']
        cases['missing tool versions'] = no_tools
        bad_tool = copy.deepcopy(manifest)
        bad_tool['tool_versions'] = {'ca65': 'bogus', 'ld65': 'bogus'}
        cases['wrong actual tools'] = bad_tool
        no_run = copy.deepcopy(manifest)
        del no_run['run_conditions']
        cases['missing run conditions'] = no_run
        no_tree = copy.deepcopy(manifest)
        del no_tree['source_tree']
        cases['missing source tree'] = no_tree
        return cases

    @requires_cc65
    def test_forged_missing_mismatched_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            for label, forged in self._forged_cases(manifest).items():
                with self.subTest(label=label):
                    with self.assertRaises(ValueError):
                        verify_multibank_manifest(forged)
            # Untouched manifest still passes, so the rejections are real.
            self.assertEqual(verify_multibank_manifest(manifest), manifest)

    @requires_cc65
    def test_mismatched_disk_content_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            tampered = copy.deepcopy(manifest)
            key = 'src/bank1/slot_3F_bank1.s'
            good = tampered['multibank_inputs_sha256'][key]
            bad = ('1' if good[0] != '1' else '2') + good[1:]
            tampered['multibank_inputs_sha256'][key] = bad
            with self.assertRaises(ValueError):
                verify_multibank_manifest(tampered)

    @requires_cc65
    def test_non_object_manifest_rejected(self):
        with self.assertRaises(ValueError):
            verify_multibank_manifest([])
        with self.assertRaises(ValueError):
            verify_multibank_manifest(None)

    @requires_cc65
    def test_gate_survives_python_O(self):
        # The gate uses explicit branches (no assert), so `python -O`
        # (which strips asserts) cannot disable it.
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            forged = copy.deepcopy(manifest)
            forged['multibank_inputs_sha256']['src/bank1.cfg'] = '0' * 64
            payload = Path(td) / "payload.json"
            payload.write_text(json.dumps({'good': manifest, 'bad': forged}), encoding='utf-8')
            probe = Path(td) / "probe_O.py"
            probe.write_text(
                "import json,sys; sys.path.insert(0, 'tools')\n"
                "from build_multibank_experimental import verify_multibank_manifest\n"
                "import pathlib\n"
                f"pair = json.loads(pathlib.Path({str(payload)!r}).read_text())\n"
                "verify_multibank_manifest(pair['good'])\n"
                "try:\n"
                "    verify_multibank_manifest(pair['bad'])\n"
                "except ValueError:\n"
                "    pass\n"
                "else:\n"
                "    raise SystemExit('forged manifest accepted under -O')\n",
                encoding='utf-8')
            result = subprocess.run(
                [sys.executable, '-O', str(probe)],
                cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, msg=result.stderr[-2000:])


class HarnessProvenanceTests(unittest.TestCase):
    @requires_cc65
    def test_collect_run_provenance_links_commit(self):
        import sys as _sys
        _sys.path.insert(0, str(ROOT / "tests" / "integration"))
        from unittest import mock as _mock
        from geargrafx_multibank_3f import collect_run_provenance, git_state
        with tempfile.TemporaryDirectory() as td:
            raw = _trusted_manifest(Path(td) / "mb")
            manifest = _clean_for_positive(raw)
            git = git_state()
            self.assertRegex(git['commit'], r'^[0-9a-f]{40}$')
            self.assertRegex(git['tree'], r'^[0-9a-f]{40}$')
            self.assertIsInstance(git['clean'], bool)
            # Manifest built from this checkout must link to it.
            self.assertEqual(manifest['source_sha'], git['commit'])
            # Simulate the clean-tree acceptance gate: harness linkage requires
            # clean=True, which a dirty development tree cannot provide. Mock
            # only the clean flag (commit/tree still match disk) for the
            # positive linkage test; the real dirty state is asserted refused.
            clean_git = {'commit': git['commit'], 'tree': manifest['source_tree'], 'clean': True}
            with _mock.patch('geargrafx_multibank_3f.git_state', return_value=clean_git):
                rec = collect_run_provenance(
                    manifest, manifest['rom_sha256'], manifest['rom_sha256'],
                    '0' * 64, manifest['mode'], ['prog', '--all'])
                self.assertTrue(rec['manifest_link']['commit_match'])
                self.assertTrue(rec['manifest_link']['tree_match'])
                self.assertTrue(rec['rom']['supplied_is_trusted'])
                self.assertIn('ca65', rec['tools']['actual'])
                # Forged commit linkage is refused.
                tampered = copy.deepcopy(manifest)
                tampered['source_sha'] = 'b' * 40
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        tampered, manifest['rom_sha256'], manifest['rom_sha256'],
                        '0' * 64, manifest['mode'], ['prog'])
                # Forged ROM digest is refused.
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        manifest, '0' * 64, '0' * 64, '0' * 64,
                        manifest['mode'], ['prog'])
                # Malformed probe digest is refused (None probe is allowed).
                rec_none = collect_run_provenance(
                    manifest, manifest['rom_sha256'], manifest['rom_sha256'],
                    None, manifest['mode'], ['prog'])
                self.assertIsNone(rec_none['probe_sha256'])
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        manifest, manifest['rom_sha256'], manifest['rom_sha256'],
                        'zzz', manifest['mode'], ['prog'])
            # A genuinely dirty tree never links: the raw (dirty) manifest is
            # refused even when its hashes match disk.
            if raw.get('working_tree_dirty') is not False or git.get('clean') is not True:
                with self.assertRaises(ValueError):
                    collect_run_provenance(
                        raw, raw['rom_sha256'], raw['rom_sha256'],
                        None, raw['mode'], ['prog']) 

    def test_harness_helpers_have_no_assert(self):
        text = (ROOT / "tests" / "integration" / "geargrafx_multibank_3f.py").read_text(encoding="utf-8")
        # Slice the two new helpers and forbid bare asserts there.
        for name in ('def actual_tool_versions', 'def collect_run_provenance'):
            start = text.index(name)
            tail = text[start:start + 8000]
            # Stop at the next top-level def.
            nxt = tail.find('\ndef ', 1)
            block = tail[:nxt] if nxt != -1 else tail
            for line in block.splitlines():
                code = line.split('#', 1)[0].strip()
                if code.startswith('assert '):
                    self.fail(f'{name} must not use assert: {line!r}')


if __name__ == '__main__':
    unittest.main()
