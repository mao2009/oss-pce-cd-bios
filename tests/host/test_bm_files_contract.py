"""Issue #39: $1D BM_FILES contract ledger guard (docs/39-bm-files-contract.md). Pure stdlib, reads docs and spec only."""
import json
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / 'docs' / '39-bm-files-contract.md'
CONTRACTS = ROOT / 'spec' / 'api_contracts.json'
sys.path.insert(0, str(ROOT))
from tools import reference_jsr_gate as gate  # noqa: E402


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

    def test_dev_slot_1d_override_present_but_not_promoted(self):
        # Round 64: project-defined BM_FILES_DEV_V1 override exists, but the
        # genuine ABI stays UNKNOWN and the ledger stays NOT_READY.
        self.assertTrue((ROOT / 'src' / 'overrides' / 'slot_1D.s').is_file())
        ledger = json.loads((ROOT / 'spec' / 'dev_implementations.json').read_text())
        entry = [s for s in ledger['slots'] if s.get('candidate_name') == 'BM_FILES'][0]
        self.assertEqual(entry['state'], 'NOT_READY')
        self.assertEqual(entry['abi_contract']['status'], 'UNKNOWN')
        self.assertIsNotNone(entry['implementation'])
        self.assertIsNone(entry['approval']['approved_by'])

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
        # Round 64: DEV implementation present, still NOT_READY / UNKNOWN ABI
        self.assertIsNotNone(entry['implementation'])
        self.assertEqual(entry['abi_contract']['status'], 'UNKNOWN')

    def test_no_jsr_gate_for_e057(self):
        gate_json = json.loads((ROOT / 'spec' / 'reference_jsr_gate.json').read_text(encoding='utf-8'))
        slots = gate_json.get('slots', {})
        # A slot row may exist only as a BLOCKED record; it never permits execution.
        for slot in ('1', '2', '29', '74'):
            if slot in slots:
                self.assertEqual(slots[slot]['execution'], 'BLOCKED')
                self.assertFalse(slots[slot]['release_eligible'])
        self.assertNotIn('"ALLOWED"', json.dumps(slots))
        # Canonical gate must deny slot-1d (BM_FILES, id 29, candidate 0xE057).
        with self.assertRaises(gate.GateRefused) as ctx:
            gate.require_allowed('slot-1d')
        self.assertIn('BLOCKED', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
