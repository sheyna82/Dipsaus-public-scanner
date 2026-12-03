import json, math, statistics
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import yfinance as yf
import pandas_market_calendars as mcal
ROOT=Path("research/sector-flow")
def main():
    path=ROOT/"prospective-ledger.json"
    ledger=json.loads(path.read_text())
    signals={p.stem:json.loads(p.read_text()) for p in (ROOT/"prospective-signals").glob("*.json")}
    now=datetime.now(ZoneInfo("America/New_York"))
    today=now.date().isoformat()
    def load(s):
        f=yf.Ticker(s).history(period="6mo",interval="1d",auto_adjust=True)
        return {i.date().isoformat():dict(open=float(r.Open),close=float(r.Close)) for i,r in f.iterrows() if i.date().isoformat()<today or (i.date().isoformat()==today and now.hour>=17)}
    market=load("SPY"); fx=load("EURUSD=X")
    dates=sorted(market)
    if dates:
        schedule=mcal.get_calendar('NYSE').schedule(start_date=dates[0],end_date=today)
        expected=[d.date().isoformat() for d,row in schedule.iterrows() if row['market_close'].to_pydatetime()<=now]
        missing=[d for d in expected if d>=(ledger['last_processed_session'] or '2026-12-04') and d not in market]
        if missing: raise RuntimeError('MARKET_SESSIONS_MISSING '+','.join(missing))
        dates=[d for d in dates if d in expected]
    else: raise RuntimeError('MARKET_EMPTY')
    cache={}
    def bars(s):
        if s not in cache: cache[s]=load(s)
        return cache[s]
    for i,day in enumerate(dates):
        if i==0 or day<"2026-12-04" or day<=(ledger["last_processed_session"] or ""): continue
        prev=dates[i-1]; signal=signals.get(prev)
        rate=signal.get("signal_fx") if signal else fx.get(prev,{}).get("close")
        if not rate or not math.isfinite(rate) or rate<=0: raise RuntimeError("FX_MISSING "+prev)
        for policy,p in ledger["portfolios"].items():
            shadow=p.setdefault("correlation_counterfactuals",[])
            candidates=[]
            if signal:
                if datetime.fromisoformat(signal["captured_at"]).date().isoformat()!=prev: raise RuntimeError("INVALID_CAPTURE")
                for r in signal["rows"]:
                    s=r["symbol"]; reason=None
                    if r["status"]!="ADAPTIVE_WATCH" or not signal["market_up"]: reason="SCREEN_OR_REGIME"
                    else:
                        entry=bars(s).get(day,{}).get("open")
                        if not entry or not math.isfinite(entry) or entry<=0: raise RuntimeError("ENTRY_MISSING "+s)
                        target=min((v for v in r["highs"] if v>entry),default=None)
                        invalidation=next((v for v in reversed(r["lows"]) if v<entry),None)
                        shares=math.floor(3490*rate/entry)
                        profit=shares*(target-entry)/rate-20 if target else 0
                        risk=shares*(entry-invalidation)/rate+20 if invalidation else 0
                        if shares<1 or profit<75 or risk<=0 or profit/risk<1.25: reason="FINANCIAL"
                        else: candidates.append((profit/risk,r,entry,shares))
                    if reason: p["decisions"].append(dict(session=day,signal=prev,symbol=s,decision=reason))
            for rr,r,entry,shares in sorted(candidates,key=lambda x:(-x[0],x[1]["symbol"])):
                s=r["symbol"]; cost=shares*entry/rate+10; reason=None
                if len(p["positions"])>=6 or cost>p["cash_eur"] or any(a["symbol"]==s for a in p["positions"]): reason="CAPACITY"
                if not reason and policy!="fixed":
                    for a in p["positions"]:
                        other=next((z.get("returns",{}) for z in signal["rows"] if z["symbol"]==a["symbol"]),{})
                        market_returns=signal.get("market_returns",{})
                        pairs=sorted(v for v in r["returns"] if v in other and (policy!="down70" or market_returns.get(v,0)<0))
                        x=[r["returns"][v] for v in pairs]; y=[other[v] for v in pairs]
                        if len(x)<20 or statistics.stdev(x)==0 or statistics.stdev(y)==0:
                            p["decisions"].append(dict(session=day,symbol=s,against=a["symbol"],decision="CORRELATION_UNAVAILABLE",observations=len(x)))
                            continue
                        if statistics.correlation(x,y)>=(.6 if policy=="corr60" else .7): reason="CORRELATION"; break
                p["decisions"].append(dict(session=day,signal=prev,symbol=s,decision=reason or "ENTER",rr=rr))
                if reason=="CORRELATION":
                    shadow.append(dict(symbol=s,entry_session=day,entry=entry,shares=shares,cost=cost,days=0,status="OPEN"))
                if not reason:
                    p["cash_eur"]-=cost; p["positions"].append(dict(symbol=s,entry_session=day,entry=entry,shares=shares,cost=cost,days=0))
            close_rate=fx.get(day,{}).get("close")
            if not close_rate or not math.isfinite(close_rate) or close_rate<=0: raise RuntimeError("EXIT_FX_MISSING "+day)
            capital_today=sum(a["cost"] for a in p["positions"])
            equity=p["cash_eur"]
            for a in list(p["positions"]):
                close=bars(a["symbol"]).get(day,{}).get("close")
                if not close or not math.isfinite(close) or close<=0: raise RuntimeError("MARK_MISSING "+a["symbol"])
                a["days"]+=1; value=a["shares"]*close/close_rate-10; equity+=value
                if a["days"]==15:
                    p["cash_eur"]+=value; p["positions"].remove(a); p["closed"].append(dict(a,exit_session=day,exit=close,net_pnl=value-a["cost"]))
            for a in shadow:
                if a["status"]!="OPEN": continue
                close=bars(a["symbol"]).get(day,{}).get("close")
                if not close or not math.isfinite(close) or close<=0: raise RuntimeError("COUNTERFACTUAL_MARK_MISSING "+a["symbol"])
                a["days"]+=1
                if a["days"]==15:
                    a.update(status="CLOSED",exit_session=day,exit=close,net_pnl=a["shares"]*close/close_rate-10-a["cost"])
            p["equity_marks"].append(dict(session=day,equity=equity,capital=capital_today,signal_available=bool(signal)))
        ledger["last_processed_session"]=day
    path.write_text(json.dumps(ledger,indent=2,allow_nan=False))
    print(json.dumps({k:dict(open=len(v["positions"]),closed=len(v["closed"]),cash=v["cash_eur"]) for k,v in ledger["portfolios"].items()}))
if __name__=="__main__": main()
