import unittest
from discovery_provenance import register, label
from private_notifications import notification_origin

class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.ledger = {}
    def add(self, group, independent=True, quote=100):
        return register(self.ledger, symbol='TEST', group=group,
                        discovered_utc='2026-01-01T12:00:00Z', quote=quote,
                        evidence_id='synthetic-'+group, independent=independent)
    def test_manual_not_chatgpt(self):
        self.assertEqual(notification_origin({'symbol':'TEST','watch_type':'MANUAL-RECOVERY'}, {}), 'HANDMATIGE VOLGLIJST')
    def test_collaboration(self):
        self.add('C')
        self.add('D', False)
        self.assertEqual(notification_origin({'symbol':'TEST','watch_type':'MANUAL-RECOVERY'}, {'discovery_provenance':self.ledger}), 'CHATGPT + DIPSAUS')
    def test_independent_overlap(self):
        self.add('C')
        self.add('B')
        self.assertEqual(label(self.ledger,'TEST','AUTO-US-DISCOVERY'),'DIPSAUS AUTO')
        self.add('D', False)
        proof = self.ledger['TEST']['D']
        proof['discovered_utc'] = '2026-01-01T12:02:00+00:00'
        proof['first_exposure_utc'] = '2026-01-01T12:01:00+00:00'
        proof['independence_audit_evidence_id'] = 'synthetic-exposure-audit'
        self.assertEqual(label(self.ledger,'TEST','AUTO-US-DISCOVERY'),'DUBBELE ONTDEKKING')
        proof['first_exposure_utc'] = '2026-01-01T11:59:00+00:00'
        self.assertEqual(label(self.ledger,'TEST','AUTO-US-DISCOVERY'),'DIPSAUS AUTO')
    def test_nonindependent_overlap(self):
        self.add('C')
        self.add('B',False)
        self.assertEqual(label(self.ledger,'TEST','AUTO-US-DISCOVERY'),'DIPSAUS AUTO')
    def test_first_discovery_immutable(self):
        self.add('C')
        with self.assertRaises(ValueError):
            self.add('C',quote=101)
    def test_invalid_quote(self):
        with self.assertRaises(ValueError):
            self.add('C',quote=float('nan'))
