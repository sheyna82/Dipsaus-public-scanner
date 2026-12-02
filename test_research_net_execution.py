import unittest
from datetime import datetime, timezone
from us_execution_gate import REQUIRED, evaluate_trade

class NetExecutionTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 1, 15, tzinfo=timezone.utc)
        self.e = dict.fromkeys(REQUIRED, True)
        self.e.update(symbol='SYNTHETIC', quote_utc=self.now.isoformat(),
            fx_utc=self.now.isoformat(), ask_usd=100, bid_usd=99.9,
            eur_per_usd=1, invalidation_usd=98,
            first_meaningful_resistance_usd=106, realistic_target_usd=120,
            entry_cost_eur=5, exit_cost_eur=5,
            entry_slippage_usd=.1, exit_slippage_usd=.1)
    def evaluate(self):
        return evaluate_trade(self.e, now=self.now, max_risk_eur=150)
    def test_net_pass(self):
        r = self.evaluate()
        self.assertEqual(r['status'], 'HUMAN_REVIEW_REQUIRED')
        self.assertEqual(r['whole_shares'], 34)
        self.assertAlmostEqual(r['first_resistance_net_eur'], 187.2)
        self.assertFalse(r['trade_ready'])
    def test_gross_pass_net_fail(self):
        self.e['first_meaningful_resistance_usd'] = 104.5
        r = self.evaluate()
        self.assertGreaterEqual(r['first_resistance_gross_eur'], 150)
        self.assertFalse(r['checks']['first_resistance_net_at_least_150_eur'])
    def test_far_target_cannot_rescue(self):
        self.e['first_meaningful_resistance_usd'] = 103
        self.assertEqual(self.evaluate()['status'], 'MONEY_OR_RISK_BLOCKED')
    def test_net_rr_fail(self):
        self.e['invalidation_usd'] = 96
        r = self.evaluate()
        self.assertTrue(r['checks']['first_resistance_net_at_least_150_eur'])
        self.assertFalse(r['checks']['first_resistance_net_rr_at_least_2'])
    def test_missing_cost(self):
        del self.e['exit_cost_eur']
        self.assertEqual(self.evaluate()['status'], 'DATA_BLOCKED')
    def test_unverified_cost(self):
        self.e['costs_verified'] = False
        self.assertEqual(self.evaluate()['status'], 'REVIEW_BLOCKED')
    def test_negative_cost(self):
        self.e['exit_cost_eur'] = -1
        self.assertEqual(self.evaluate()['status'], 'INVALID_EVIDENCE')
