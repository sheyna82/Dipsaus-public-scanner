import unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import research_sector_prospective_ledger as m

class LedgerTest(unittest.TestCase):
    def test_entries_rejections_and_exit(self):
        dates=m.mcal.get_calendar("NYSE").schedule(start_date="2026-12-03",end_date="2026-12-30").index
        class Clock:
            @staticmethod
            def now(tz):
                return pd.Timestamp("2026-12-30 18:00",tz=tz).to_pydatetime()
            fromisoformat=staticmethod(__import__("datetime").datetime.fromisoformat)
        class Ticker:
            def __init__(self,s): self.s=s
            def history(self,**kwargs):
                price=1 if self.s=="EURUSD=X" else 100
                return pd.DataFrame({"Open":[price]*len(dates),"Close":[price]*len(dates)},index=dates)
        def portfolio():
            return dict(cash_eur=50000,positions=[],closed=[],decisions=[],pending=[],equity_marks=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); folder=root/"prospective-signals"; folder.mkdir()
            path=root/"prospective-ledger.json"
            path.write_text(json.dumps(dict(last_processed_session=None,portfolios={k:portfolio() for k in ("fixed","corr60","down70")})))
            rows=[dict(symbol="GOOD",status="ADAPTIVE_WATCH",highs=[110],lows=[98],returns={}),dict(symbol="BAD",status="ADAPTIVE_WATCH",highs=[101],lows=[95],returns={})]
            (folder/"2026-12-04.json").write_text(json.dumps(dict(captured_at="2026-12-04T17:30:00-05:00",market_up=True,signal_fx=1.0,rows=rows)))
            with patch.object(m,"ROOT",root),patch.object(m,"datetime",Clock),patch.object(m.yf,"Ticker",Ticker):
                m.main()
                result=json.loads(path.read_text())
                for p in result["portfolios"].values():
                    self.assertEqual(len(p["closed"]),1)
                    self.assertEqual(p["closed"][0]["symbol"],"GOOD")
                    self.assertEqual(p["closed"][0]["days"],15)
                    self.assertAlmostEqual(p["cash_eur"],49980)
                    self.assertAlmostEqual(sum(a["capital"] for a in p["equity_marks"]),15*p["closed"][0]["cost"])
                    self.assertTrue(any(d["symbol"]=="BAD" and d["decision"]=="FINANCIAL" for d in p["decisions"]))
                m.main()
                self.assertEqual(result,json.loads(path.read_text()))
    def test_capacity_and_correlation(self):
        dates=m.mcal.get_calendar("NYSE").schedule(start_date="2026-07-01",end_date="2026-12-07").index
        prices=[100.0]
        for j in range(1,len(dates)):
            prices.append(prices[-1]*(1+(.01 if j%3==0 else -.004 if j%3==1 else -.012)))
        class Clock:
            @staticmethod
            def now(tz): return pd.Timestamp("2026-12-07 18:00",tz=tz).to_pydatetime()
            fromisoformat=staticmethod(__import__("datetime").datetime.fromisoformat)
        class Ticker:
            def __init__(self,s): self.s=s
            def history(self,**kwargs):
                v=[1.0]*len(dates) if self.s=="EURUSD=X" else prices
                return pd.DataFrame({"Open":v,"Close":v},index=dates)
        def portfolio(): return dict(cash_eur=50000,positions=[],closed=[],decisions=[],pending=[],equity_marks=[])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); folder=root/"prospective-signals"; folder.mkdir()
            path=root/"prospective-ledger.json"
            path.write_text(json.dumps(dict(last_processed_session="2026-12-04",portfolios={k:portfolio() for k in ("fixed","corr60","down70")})))
            entry=prices[-1]
            returns={dates[j].date().isoformat():prices[j]/prices[j-1]-1 for j in range(1,len(dates)-1)}
            rows=[dict(symbol="S"+str(j),status="ADAPTIVE_WATCH",highs=[entry*1.1],lows=[entry*.98],returns=returns) for j in range(8)]
            (folder/"2026-12-04.json").write_text(json.dumps(dict(captured_at="2026-12-04T17:30:00-05:00",market_up=True,signal_fx=1.0,market_returns=returns,rows=rows)))
            with patch.object(m,"ROOT",root),patch.object(m,"datetime",Clock),patch.object(m.yf,"Ticker",Ticker):
                m.main()
            p=json.loads(path.read_text())["portfolios"]
            self.assertEqual(len(p["fixed"]["positions"]),6)
            self.assertEqual(sum(d["decision"]=="CAPACITY" for d in p["fixed"]["decisions"]),2)
            for k in ("corr60","down70"):
                self.assertEqual(len(p[k]["positions"]),1)
                self.assertEqual(sum(d["decision"]=="CORRELATION" for d in p[k]["decisions"]),7)
                self.assertEqual(len(p[k]["correlation_counterfactuals"]),7)
                self.assertTrue(all(a["days"]==1 for a in p[k]["correlation_counterfactuals"]))
            for v in p.values():
                self.assertAlmostEqual(v["cash_eur"]+sum(a["cost"] for a in v["positions"]),50000)
if __name__=="__main__": unittest.main()

