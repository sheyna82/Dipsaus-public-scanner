"""Fixed pilot sample, not market-wide or independently verified sector membership."""
import json
from pathlib import Path
import yfinance as yf
from research_sector_accumulation import screen_stock
SAMPLE={"XLI":["CAT","DE","HON","GE","ETN","UPS","FDX","UNP","CSX","RTX","LMT","NOC","GD","BA","MMM","EMR","PH","ROK","ITW","PCAR"],
"XLC":["META","GOOGL","NFLX","DIS","CMCSA","TMUS","VZ","T","EA","TTWO","CHTR","OMC"],
"XLE":["XOM","CVX","COP","EOG","SLB","HAL","OXY","MPC","VLO","PSX","DVN","FANG","BKR","KMI","WMB"]}
def main():
    source=json.loads(Path("reports/sector_flow_observation.json").read_text())
    expected=source["expected_session"]
    def fetch(symbol):
        frame=yf.Ticker(symbol).history(period="3mo",interval="1d",auto_adjust=True)
        return [{"date":i.date().isoformat(),"close":float(r.Close),"volume":float(r.Volume)} for i,r in frame.iterrows() if i.date().isoformat()<=expected]
    market=fetch("SPY")
    rows=[]
    for sector,symbols in SAMPLE.items():
        benchmark=fetch(sector)
        for symbol in symbols:
            try: result=screen_stock(fetch(symbol),benchmark,market,expected)
            except Exception as exc: result={"status":"DATA_BLOCKED","error":type(exc).__name__}
            rows.append({"symbol":symbol,"sector_proxy":sector,**result,"trade_ready":False})
    report={"session":expected,"scope":"fixed pilot sample; not market-wide","requested":sum(map(len,SAMPLE.values())),"rows":rows,"trade_ready":False}
    Path("reports/sector_stock_observation.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
    if any(r["status"]=="DATA_BLOCKED" for r in rows): raise SystemExit("PARTIAL_STOCK_COVERAGE")
if __name__=="__main__": main()
