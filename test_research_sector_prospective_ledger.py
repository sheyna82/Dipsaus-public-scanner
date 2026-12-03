import unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import research_sector_prospective_ledger as m

class LedgerTest(unittest.TestCase):
    def test_entries_rejections_and_exit(self):
        dates=pd.bdate_range("2026-12-03",periods=18)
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
            (folder/"2026-12-04.json").write_text(json.dumps(dict(captured_at="2026-12-04T17:30:00-05:00",market_up=True,rows=rows)))
            with patch.object(m,"ROOT",root),patch.object(m,"datetime",Clock),patch.object(m.yf,"Ticker",Ticker):
                m.main()
                result=json.loads(path.read_text())
                for p in result["portfolios"].values():
                    self.assertEqual(len(p["closed"]),1)
                    self.assertEqual(p["closed"][0]["symbol"],"GOOD")
                    self.assertEqual(p["closed"][0]["days"],15)
                    self.assertAlmostEqual(p["cash_eur"],49980)
                    self.assertTrue(any(d["symbol"]=="BAD" and d["decision"]=="FINANCIAL" for d in p["decisions"]))
                m.main()
                self.assertEqual(result,json.loads(path.read_text()))
if __name__=="__main__": unittest.main()
