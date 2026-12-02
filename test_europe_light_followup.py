import unittest
from datetime import datetime, timezone, timedelta
from europe_light_followup import refresh

class LightFollowupTests(unittest.TestCase):
    def test_rotation_and_fail_closed(self):
        registry={s:{"status":"WATCH","latest":{"currency":"EUR"}} for s in ("A","B","C")}
        def fetch(s,*args):
            if s=="B": raise TimeoutError()
            return {"symbol":s,"currency":"EUR"}, [{"time":(datetime.now(timezone.utc)-timedelta(seconds=90)).isoformat(),"close":10}]
        first=refresh(registry,{},limit=2,fetcher=fetch)
        self.assertEqual(set(first),{"A","B"})
        self.assertEqual(first["A"]["status"],"PROVIDER_FRESH_RESEARCH")
        self.assertEqual(first["B"]["status"],"DATA_BLOCKED")
        second=refresh(registry,first,limit=1,fetcher=fetch)
        self.assertEqual(set(second),set(registry))
        self.assertEqual(second["A"],first["A"])
        for row in second.values():
            for key in ("trade_ready","execution_ready","order_placement_enabled","phone_notification_eligible"):
                self.assertFalse(row[key])
    def test_wrong_currency_and_future_bar(self):
        registry={"A":{"status":"WATCH","latest":{"currency":"EUR"}}}
        for currency,seconds in [("USD",-90),("EUR",90)]:
            def fetch(s,*args):
                return {"symbol":s,"currency":currency}, [{"time":(datetime.now(timezone.utc)+timedelta(seconds=seconds)).isoformat(),"close":10}]
            self.assertEqual(refresh(registry,{},fetcher=fetch)["A"]["status"],"DATA_BLOCKED")
