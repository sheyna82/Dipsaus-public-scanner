import unittest
from research_sector_intraday_recheck import assess
class Tests(unittest.TestCase):
    def bars(self):
        return [{"close":100+i*.1,"low":99+i*.1,"high":101+i*.1,"volume":100} for i in range(12)]
    def test_recovery(self): self.assertEqual(assess(self.bars(),102,98),"RECOVERY_PROXY_REVIEW_REQUIRED")
    def test_invalidated(self): self.assertEqual(assess(self.bars(),102,99),"INVALIDATION_BREACHED")
    def test_above(self): self.assertEqual(assess(self.bars(),100,98),"ABOVE_ZONE")
    def test_falling(self):
        b=self.bars();b[-1]["close"]=100
        self.assertEqual(assess(b,102,98),"RECOVERY_UNCONFIRMED")
    def test_volume(self):
        b=self.bars();b[-1]["volume"]=1
        self.assertEqual(assess(b,102,98),"VOLUME_UNCONFIRMED")
    def test_missing(self): self.assertEqual(assess([],102,98),"DATA_BLOCKED")
