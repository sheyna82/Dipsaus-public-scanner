import unittest
from datetime import datetime, timezone, timedelta
from research_assessments import record_assessment
from test_research_net_execution import NetExecutionTests

class AssessmentTests(unittest.TestCase):
    def setUp(self):
        fixture = NetExecutionTests()
        fixture.setUp()
        self.now, self.e = fixture.now, fixture.e
        self.discoveries = {'SYNTHETIC': {g: {'discovered_utc': (self.now-timedelta(minutes=1)).isoformat()} for g in 'ABCD'}}
    def record(self, history, group='A', evidence_id='one', evidence=None, now=None):
        return record_assessment(history, self.discoveries, symbol='SYNTHETIC',
            group=group, evidence_id=evidence_id, evidence=self.e if evidence is None else evidence,
            now=now or self.now, max_risk_eur=150)
    def test_equal_rules(self):
        history = {}
        for g in 'ABCD':
            history = self.record(history, group=g)
        rows = history['SYNTHETIC']
        self.assertTrue(all(rows[g]['one']['result']==rows['A']['one']['result'] for g in 'ABCD'))
    def test_rejection_retained(self):
        bad = dict(self.e, first_meaningful_resistance_usd=103)
        old = self.record({}, evidence=bad)
        new = self.record(old, evidence_id='two', now=self.now+timedelta(seconds=1))
        self.assertEqual(new['SYNTHETIC']['A']['one']['result']['status'], 'MONEY_OR_RISK_BLOCKED')
        self.assertEqual(new['SYNTHETIC']['A']['two']['result']['status'], 'HUMAN_REVIEW_REQUIRED')
        self.assertNotIn('two', old['SYNTHETIC']['A'])
    def test_conflict(self):
        old = self.record({})
        with self.assertRaisesRegex(ValueError, 'ASSESSMENT_CONFLICT'):
            self.record(old, evidence=dict(self.e, first_meaningful_resistance_usd=103))
    def test_missing_discovery(self):
        del self.discoveries['SYNTHETIC']['D']
        with self.assertRaisesRegex(ValueError, 'DISCOVERY_REQUIRED'):
            self.record({}, group='D')
    def test_identity(self):
        with self.assertRaisesRegex(ValueError, 'ASSESSMENT_IDENTITY'):
            self.record({}, evidence=dict(self.e, symbol='OTHER'))
    def test_idempotent(self):
        old = self.record({})
        self.assertEqual(old, self.record(old))
