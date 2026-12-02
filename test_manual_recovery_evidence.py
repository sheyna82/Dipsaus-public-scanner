import unittest
from datetime import datetime, timezone, timedelta
import pandas as pd
from manual_recovery_evidence import evaluate

class ManualRecoveryTests(unittest.TestCase):
    def test_fresh_reclaim_and_stale_rejection(self):
        now=datetime.now(timezone.utc)
        idx=pd.date_range(end=now,periods=20,freq="min")
        close=[100]*8+[90,91,92,93,94,95]+[94,95,96,97,98,99]
        h=pd.DataFrame({"Close":close,"Low":[x-1 for x in close],"High":[x+1 for x in close]},index=idx)
        item={"currency":"USD"}
        row=evaluate("TEST",item,h,now)
        self.assertTrue(row["manual_recovery_evidence"])
        self.assertFalse(row["execution_ready"])
        self.assertFalse(row["prealert_trigger_observed"])
        self.assertFalse(evaluate("TEST",item,h,now+timedelta(minutes=5)).get("manual_recovery_evidence",False))
        h.iloc[-1,h.columns.get_loc("Close")]=94
        self.assertFalse(evaluate("TEST",item,h,now).get("manual_recovery_evidence",False))
