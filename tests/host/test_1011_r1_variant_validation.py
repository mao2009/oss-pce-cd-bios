"""R1-05 variant_sources validation tests."""
import tempfile, unittest, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from environment import requires_cc65  # noqa: E402

class R1VariantValidation(unittest.TestCase):
    @requires_cc65
    def test_reject_undefined_slot(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                run_profile(Path(td)/'o', 'debug', variant_sources={'slots': {'99': {'body': 'nop'}}})
            self.assertIn('undefined slot', str(ctx.exception))

    @requires_cc65
    def test_reject_bad_slot_key(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                run_profile(Path(td)/'o', 'debug', variant_sources={'slots': {'ZZ': {'body': 'nop'}}})

    @requires_cc65
    def test_reject_bad_body_type(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                run_profile(Path(td)/'o', 'debug', variant_sources={'slots': {'3F': {'body': 123}}})
            self.assertIn('must be a string', str(ctx.exception))

    @requires_cc65
    def test_reject_unexpected_keys(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                run_profile(Path(td)/'o', 'debug', variant_sources={'slots': {'3F': {'evil': 'x'}}})
            self.assertIn('unexpected keys', str(ctx.exception))

    @requires_cc65
    def test_reject_non_mapping_variant_sources(self):
        from build_multibank_experimental import run_profile
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as ctx:
                run_profile(Path(td)/'o', 'debug', variant_sources=42)
            self.assertIn('must be an object', str(ctx.exception))

if __name__ == '__main__':
    unittest.main()
