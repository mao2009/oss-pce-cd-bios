"""Issue #39: $1D BM_FILES contract ledger guard (docs/39-bm-files-contract.md). Pure stdlib, reads docs and spec only."""
import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / 'docs' / '39-bm-files-contract.md'
CONTRACTS = ROOT / 'spec' / 'api_contracts.json'


class BmFilesContractLedger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = LEDGER.read_text(encoding='utf-8')

    def test_ledger_exists_and_blocked(self):
        self.assertTrue(LEDGER.is_file())
        self.assertIn('BLOCKED_ABI', self.text)
        self.assertIn('release_eligible=false', self.text)

    def test_no_verified_claim(self):
        self.assertNotIn('VERIFIED', self.text.replace('UNVERIFIED', ''))

    def test_no_slot_1d_override(self):
        self.assertFalse((ROOT / 'src' / 'overrides' / 'slot_1D.s').exists())
        self.assertFalse((ROOT / 'src' / 'overrides' / 'slot_1d.s').exists())

    def test_claim_ledger_not_promoted(self):
        data = json.loads(CONTRACTS.read_text(encoding='utf-8'))
        apis = data['apis'] if isinstance(data, dict) and 'apis' in data else data
        slots = [s for s in apis if isinstance(s, dict) and s.get('candidate_name') == 'BM_FILES']
        self.assertTrue(slots, 'BM_FILES slot missing from spec/api_contracts.json')
        self.assertEqual(slots[0]['mapping_status'], 'HYPOTHESIS')
        contract = slots[0]['contract']
        for field in ('arguments', 'returns', 'clobbered', 'preserved', 'stack', 'mpr', 'ram', 'flags', 'irq', 'errors'):
            self.assertIn(field, contract, f'{field} column missing')
            self.assertEqual(contract[field]['status'], 'UNKNOWN', field)

    def test_dev_implementations_not_ready(self):
        data = json.loads((ROOT / 'spec' / 'dev_implementations.json').read_text(encoding='utf-8'))
        slots = data['slots'] if isinstance(data, dict) and 'slots' in data else data
        entry = next(s for s in slots if s.get('id') == 29)
        self.assertEqual(entry['candidate_name'], 'BM_FILES')
        self.assertEqual(entry['state'], 'NOT_READY')
        self.assertIsNone(entry['implementation'])

    def test_no_jsr_gate_for_e057(self):
        gate = json.loads((ROOT / 'spec' / 'reference_jsr_gate.json').read_text(encoding='utf-8'))
        slots = gate.get('slots', {})
        self.assertNotIn('29', slots)
        self.assertNotIn('0xE057', json.dumps(slots))


if __name__ == '__main__':
    unittest.main()
