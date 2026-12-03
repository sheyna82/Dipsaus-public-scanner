import json, math, statistics, sys
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import yfinance as yf
import pandas_market_calendars as mcal
from research_sector_stock_observation import SAMPLE, RETIRED
from research_sector_accumulation import screen_stock, adaptive_screen

def main():
    now=datetime.now(ZoneInfo("America/New_York"))
    session=now.date().isoformat()
    dry="--dry-run" in sys.argv
    if dry:
        schedule=mcal.get_calendar("NYSE").schedule(start_date=(now.date()-__import__("datetime").timedelta(days=10)).isoformat(),end_date=session)
        session=[d.date().isoformat() for d,r in schedule.iterrows() if r["market_close"].to_pydatetime()<=now][-1]
    if not dry and (session<"2026-12-04" or now.weekday()>=5 or now.hour<17):
        print("NO_ELIGIBLE_SESSION"); return
    schedule=mcal.get_calendar("NYSE").schedule(start_date=session,end_date=session)
    if schedule.empty:
        print("EXCHANGE_CLOSED"); return
    if now < schedule.iloc[0]["market_close"].to_pydatetime():
        print("SESSION_NOT_CLOSED"); return
    root=Path("research/sector-flow/prospective-signals")
    root.mkdir(parents=True,exist_ok=True)
    path=root/(session+".json")
    if not dry and path.exists(): print("ALREADY_CAPTURED"); return
    def load(s):
        f=yf.Ticker(s).history(period="6mo",interval="1d",auto_adjust=True)
        return [{"date":i.date().isoformat(),"close":float(r.Close),"volume":float(r.Volume)} for i,r in f.iterrows() if i.date().isoformat()<=session and all(math.isfinite(float(v)) and float(v)>0 for v in (r.Close,r.Volume))]
    market=load("SPY")
    if len(market)<61 or market[-1]["date"]!=session: raise RuntimeError("BENCHMARK_STALE")
    market=market[-61:]
    dates=[r["date"] for r in market]
    def align(rows):
        by={r["date"]:r for r in rows}
        missing=[d for d in dates if d not in by]
        if missing: raise ValueError("MISSING_SESSIONS "+",".join(missing))
        return [by[d] for d in dates]
    rows=[]
    for sector,symbols in SAMPLE.items():
        try: benchmark=align(load(sector))
        except Exception: benchmark=None
        for symbol in symbols:
            if symbol in RETIRED and session>=RETIRED[symbol]["effective"]:
                rows.append(dict(symbol=symbol,sector=sector,status="LISTING_RETIRED")); continue
            try:
                raw=load(symbol)
                stock=align(raw)
                if benchmark is None: raise ValueError("sector coverage")
                base=screen_stock(stock,benchmark,market,session)
                adaptive=adaptive_screen(stock,base)
                closes=[r["close"] for r in stock]
                highs=[closes[j] for j in range(2,len(closes)-2) if closes[j]==max(closes[j-2:j+3])]
                lows=[closes[j] for j in range(2,len(closes)-2) if closes[j]==min(closes[j-2:j+3])]
                relative20=(closes[-1]/closes[-21])/(market[-1]["close"]/market[-21]["close"])-1
                relative_sector20=(closes[-1]/closes[-21])/(benchmark[-1]["close"]/benchmark[-21]["close"])-1
                horizons={str(n):dict(market=(closes[-1]/closes[-1-n])/(market[-1]["close"]/market[-1-n]["close"])-1,sector=(closes[-1]/closes[-1-n])/(benchmark[-1]["close"]/benchmark[-1-n]["close"])-1) for n in (3,5,10,20,60)}
                acceleration={k:horizons["5"][k]-((closes[-6]/closes[-11])/((market if k=="market" else benchmark)[-6]["close"]/(market if k=="market" else benchmark)[-11]["close"])-1) for k in ("market","sector")}
                rows.append(dict(symbol=symbol,sector=sector,horizons=horizons,relative_acceleration5=acceleration,relative20=relative20,relative_sector20=relative_sector20,status=adaptive["status"],highs=highs,lows=lows,returns={dates[j]:closes[j]/closes[j-1]-1 for j in range(1,len(dates))},signal_close=closes[-1]))
            except Exception as e: rows.append(dict(symbol=symbol,sector=sector,status="DATA_BLOCKED",reason=str(e)))
    blocked=sum(r["status"]=="DATA_BLOCKED" for r in rows)
    eligible=sum(r["status"]!="LISTING_RETIRED" for r in rows)
    if not eligible or blocked/eligible>0.20: raise RuntimeError(f"INSUFFICIENT_COVERAGE {blocked}/{eligible}")
    fx=yf.Ticker("EURUSD=X").history(period="5d",interval="1d",auto_adjust=True)
    fx_rows=[(i.date().isoformat(),float(r.Close)) for i,r in fx.iterrows() if i.date().isoformat()<=session and math.isfinite(float(r.Close)) and float(r.Close)>0]
    if not fx_rows or fx_rows[-1][0]!=session: raise RuntimeError("SIGNAL_FX_STALE")
    report=dict(signal_fx=fx_rows[-1][1],coverage=dict(blocked=blocked,eligible=eligible),session=session,captured_at=datetime.now(ZoneInfo("America/New_York")).isoformat(),market_up=market[-1]["close"]>statistics.mean(r["close"] for r in market[-50:]),market_returns={dates[j]:market[j]["close"]/market[j-1]["close"]-1 for j in range(1,len(dates))},rows=rows,trade_ready=False)
    if not dry: path.write_text(json.dumps(report,indent=2,allow_nan=False))
    else: print(json.dumps(dict(dry_run=True,coverage=report["coverage"],signal_fx=report["signal_fx"],market_up=report["market_up"],blocked_rows=[r for r in rows if r["status"]=="DATA_BLOCKED"],watch=[r for r in rows if r["status"]=="ADAPTIVE_WATCH"])))
    print(json.dumps(dict(session=session,rows=len(rows),watch=sum(r["status"]=="ADAPTIVE_WATCH" for r in rows))))
if __name__=="__main__": main()
