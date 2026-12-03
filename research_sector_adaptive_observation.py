import json
from pathlib import Path
import yfinance as yf
from research_sector_adaptive_profile import profile
def main():
    source=json.loads(Path("reports/sector_financial_observation.json").read_text())
    rows=[]
    for r in source["rows"]:
        try:
            frame=yf.Ticker(r["symbol"]).history(period="6mo",interval="1d",auto_adjust=True)
            frame=frame[[x.date().isoformat()<=r["session"] for x in frame.index]]
            if frame.empty or frame.index[-1].date().isoformat()!=r["session"]: raise ValueError("session mismatch")
            p=profile([{k:float(x[k.title()]) for k in ("close","high","low","volume")} for _,x in frame.iterrows()])
        except Exception as e: p={"status":"DATA_BLOCKED","error":type(e).__name__}
        rows.append({"symbol":r["symbol"],"session":r.get("session"),**p})
    report={"scope":"descriptive profile; adaptive parameters not validated","rows":rows}
    Path("reports/sector_adaptive_profiles.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
