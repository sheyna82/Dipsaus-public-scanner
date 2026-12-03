import json, math, statistics
from itertools import combinations
from pathlib import Path
import yfinance as yf

def correlation(a,b):
    dates=sorted(set(a)&set(b))[-60:]
    if len(dates)<40: return {"status":"INSUFFICIENT_OVERLAP","sessions":len(dates)}
    x=[a[d] for d in dates]; y=[b[d] for d in dates]
    if not all(math.isfinite(v) for v in x+y) or not statistics.stdev(x) or not statistics.stdev(y):
        return {"status":"INVALID_RETURNS","sessions":len(dates)}
    return {"status":"OBSERVED","sessions":len(dates),"correlation":statistics.correlation(x,y),"first_session":dates[0],"last_session":dates[-1]}

def main():
    origin=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    session=origin["session"]
    market=yf.Ticker("SPY").history(period="6mo",interval="1d",auto_adjust=True)
    dates=[i.date().isoformat() for i in market.index if i.date().isoformat()<=session][-61:]
    if len(dates)<61 or dates[-1]!=session: raise ValueError("benchmark coverage")
    series={}; errors={}
    for item in origin["rows"]:
        symbol=item["symbol"]
        try:
            f=yf.Ticker(symbol).history(period="6mo",interval="1d",auto_adjust=True)
            closes={i.date().isoformat():float(r.Close) for i,r in f.iterrows()}
            series[symbol]={b:closes[b]/closes[a]-1 for a,b in zip(dates,dates[1:]) if a in closes and b in closes and all(math.isfinite(closes[d]) and closes[d]>0 for d in (a,b))}
        except Exception as e: errors[symbol]=type(e).__name__
    rows=[]
    for a,b in combinations(origin["rows"],2):
        x,y=a["symbol"],b["symbol"]
        rows.append({"a":x,"b":y,"same_sector":a["sector_proxy"]==b["sector_proxy"],**correlation(series.get(x,{}),series.get(y,{}))})
    report={"session":session,"scope":"historical candidate correlation only; not actual portfolio exposure or future risk","rows":rows,"errors":errors,"trade_ready":False}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_portfolio_correlation.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
