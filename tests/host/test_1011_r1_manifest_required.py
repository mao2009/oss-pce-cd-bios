"""R1-07: manifest/provenance required validation for new banks."""
import json, tempfile, unittest, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import requires_cc65  # noqa: E402

class R1ManifestRequired(unittest.TestCase):
    @requires_cc65
    def _build_manifest(self, td):
        from build_multibank_experimental import run_profile
        out = Path(td) / 'mb'
        run_profile(out, 'debug')
        return json.loads((out / 'manifest.json').read_text(encoding='utf-8'))

    def test_missing_bank2_required_input_rejected(self):
        from build_multibank_experimental import verify_multibank_manifest
        with tempfile.TemporaryDirectory() as td:
            m = self._build_manifest(td)
            m["working_tree_dirty"] = False
            # remove a bank2 required input
            k = 'src/bank2/slot_34_bank2.s'
            self.assertIn(k, m['multibank_inputs_sha256'])
            del m['multibank_inputs_sha256'][k]
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(m)
            self.assertIn('missing required input', str(ctx.exception))

    def test_missing_bank3_sha_rejected(self):
        from build_multibank_experimental import verify_multibank_manifest
        with tempfile.TemporaryDirectory() as td:
            m = self._build_manifest(td)
            m["working_tree_dirty"] = False
            m.pop('bank3_sha256', None)
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(m)
            self.assertIn('bank3_sha256', str(ctx.exception))

    def test_digest_mismatch_rejected(self):
        from build_multibank_experimental import verify_multibank_manifest
        with tempfile.TemporaryDirectory() as td:
            m = self._build_manifest(td)
            m["working_tree_dirty"] = False
            k = 'src/bank2/slot_34_bank2.s'
            m['multibank_inputs_sha256'][k] = '0' * 64
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(m)
            self.assertIn('mismatch', str(ctx.exception))

    def test_malformed_bank_sha_type_rejected(self):
        from build_multibank_experimental import verify_multibank_manifest
        with tempfile.TemporaryDirectory() as td:
            m = self._build_manifest(td)
            m["working_tree_dirty"] = False
            m['bank2_sha256'] = 123
            with self.assertRaises(ValueError) as ctx:
                verify_multibank_manifest(m)
            self.assertIn('bank2_sha256', str(ctx.exception))

if __name__ == '__main__':
    unittest.main()
