import json
import unittest
from discovery_provenance import register, merge_ledgers, register_chatgpt_candidate, label

class ProvenancePersistence(unittest.TestCase):
    def test_roundtrip(self):
        us = {}
        register(us, symbol='TEST', group='B', discovered_utc='2025-01-01T10:00:00Z',
                 quote=50, evidence_id='synthetic-report', independent=False)
        prealert = merge_ledgers({}, json.loads(json.dumps(us)))
        self.assertEqual(prealert, us)
        self.assertEqual(merge_ledgers(prealert, us), us)
        self.assertIsNot(prealert, us)

    def test_conflict(self):
        a = {}
        register(a, symbol='TEST', group='B', discovered_utc='2025-01-01T10:00:00Z',
                 quote=50, evidence_id='synthetic-report')
        b = json.loads(json.dumps(a))
        b['TEST']['B']['quote'] = 51
        with self.assertRaises(ValueError):
            merge_ledgers(a, b)
        self.assertEqual(a['TEST']['B']['quote'], 50)

    def test_collaboration(self):
        ledger = register_chatgpt_candidate({}, symbol='TEST',
            discovered_utc='2025-01-01T10:00:00Z', quote=50,
            evidence_id='synthetic-chat', accepted_utc='2025-01-01T10:01:00Z',
            acceptance_evidence_id='synthetic-watch')
        self.assertEqual(label(json.loads(json.dumps(ledger)), 'TEST', 'MANUAL-RECOVERY'),
                         'CHATGPT + DIPSAUS')
        self.assertEqual(label({}, 'TEST', 'MANUAL-RECOVERY'), 'HANDMATIGE VOLGLIJST')

    def test_independent_evidence_roundtrip(self):
        ledger = {}
        for group in ('B', 'C'):
            register(ledger, symbol='TEST', group=group,
                     discovered_utc='2025-01-01T10:00:00Z', quote=50,
                     evidence_id='synthetic-' + group, independent=True)
        register(ledger, symbol='TEST', group='D',
                 discovered_utc='2025-01-01T10:02:00Z', quote=51,
                 evidence_id='synthetic-acceptance',
                 first_exposure_utc='2025-01-01T10:01:00Z',
                 independence_audit_evidence_id='synthetic-audit')
        restored = merge_ledgers({}, json.loads(json.dumps(ledger)))
        self.assertEqual(restored, ledger)
        self.assertEqual(label(restored, 'TEST', 'AUTO-US-DISCOVERY'),
                         'DUBBELE ONTDEKKING')

if __name__ == '__main__':
    unittest.main()
