import unittest
from datetime import date,timedelta
from research_sector_flow_proxy import compare,sector_report,US

def series():
    return [{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),"close":100+i,"volume":1000} for i in range(21)]

class TestProxy(unittest.TestCase):
    def test_equal(self):
        a=series()
        r=compare(a,a,a[-1]["date"])
        self.assertEqual(r["relative_returns_pp"],{1:0,5:0,10:0,20:0})
        self.assertFalse(r["emerging_strength"])
        self.assertFalse(r["institutional_flow_verified"])
    def test_acceleration(self):
        a=series(); b=series()
        for i in range(16,21): a[i]["close"]+=2*(i-15)
        a[-1]["volume"]=2000
        r=compare(a,b,a[-1]["date"])
        self.assertTrue(r["emerging_strength"])
        self.assertEqual(r["relative_volume"],2)
    def test_stale(self):
        a=series()
        self.assertEqual(compare(a,a,"2026-02-01")["status"],"SESSION_MISMATCH")
    def test_missing(self):
        a=series()
        r=sector_report({},a,a[-1]["date"])
        self.assertEqual(r["coverage"],0)
        self.assertEqual(r["expected"],11)
    def test_invalid(self):
        a=series(); b=series(); a[-1]["volume"]=float("nan")
        self.assertEqual(compare(a,b,b[-1]["date"])["status"],"DATA_BLOCKED")
    def test_duplicate(self):
        a=series(); b=series(); a[-1]["date"]=a[-2]["date"]
        self.assertEqual(compare(a,b,b[-1]["date"])["status"],"DATA_BLOCKED")

if __name__=="__main__": unittest.main()
