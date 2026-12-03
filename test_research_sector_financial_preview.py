import unittest
from research_sector_financial_preview import preview
class PreviewTests(unittest.TestCase):
    def test_pass_without_broker(self):
        r=preview(50,54,49,1.1,10)
        self.assertEqual(r["status"],"PRELIMINARY_BROKER_CHECK_REQUIRED")
        self.assertEqual(r["shares"],76)
        self.assertFalse(r["trade_ready"])
        self.assertFalse(r["broker_verified"])
    def test_profit_gate(self):
        self.assertEqual(preview(50,51,49.9,1.1,10)["status"],"FINANCIAL_REJECTED")
    def test_rr_gate(self):
        self.assertEqual(preview(50,54,46,1.1,10)["status"],"FINANCIAL_REJECTED")
    def test_invalid(self):
        self.assertEqual(preview(50,49,48,1.1,10)["status"],"INVALID_SCENARIO")
    def test_nan(self):
        self.assertEqual(preview(50,54,49,float("nan"),10)["status"],"INVALID_SCENARIO")
if __name__=="__main__": unittest.main()
