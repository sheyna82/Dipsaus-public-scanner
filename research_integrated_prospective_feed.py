"""Paper quote adapter. Never backfill missed observations or submit orders."""
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import pandas_market_calendars as mcal
import yfinance as yf
NY=ZoneInfo("America/New_York")

def session(now):
    if now.tzinfo is None:raise ValueError("Timezone required")
    day=now.astimezone(NY).date()
    s=mcal.get_calendar("NYSE").schedule(start_date=day,end_date=day)
    if s.empty:return None
    return tuple(s.iloc[0][k].to_pydatetime() for k in ("market_open","market_close"))

def quote(symbol,now=None):
    now=now or datetime.now(NY)
    bounds=session(now)
    if not bounds or not bounds[0]<=now<=bounds[1]:raise ValueError("Outside regular session")
    f=yf.Ticker(symbol).history(period="1d",interval="1m",auto_adjust=False,prepost=False)
    observed=datetime.now(NY)
    if observed>bounds[1]:raise ValueError("Session ended during retrieval")
    for t,row in reversed(list(f.iterrows())):
        start=t.to_pydatetime()
        end=start+timedelta(minutes=1)
        if bounds[0]<=start and end<=now and observed-end<=timedelta(minutes=3):
            px=float(row.Close)
            if math.isfinite(px) and px>0:
                return dict(symbol=symbol,price=px,bar_start=start.isoformat(),bar_end=end.isoformat(),observed_at=observed.isoformat(),source="Yahoo Finance 1m unadjusted close",broker_verified=False)
    raise ValueError("No fresh completed regular-session quote")

def fx_quote():
    now=datetime.now(NY)
    f=yf.Ticker("EURUSD=X").history(period="1d",interval="1m",auto_adjust=False)
    observed=datetime.now(NY)
    for t,row in reversed(list(f.iterrows())):
        end=t.to_pydatetime()+timedelta(minutes=1)
        px=float(row.Close)
        if end<=now and observed-end<=timedelta(minutes=3) and math.isfinite(px) and px>0:
            return dict(rate=px,bar_end=end.isoformat(),observed_at=observed.isoformat(),source="Yahoo EURUSD 1m proxy")
    raise ValueError("No fresh FX quote")

def pair(review,fill):
    if review["symbol"]!=fill["symbol"]:raise ValueError("Symbol mismatch")
    t=lambda x:datetime.fromisoformat(x)
    if not t(review["bar_end"])<=t(review["observed_at"])<t(fill["bar_start"])<t(fill["bar_end"])<=t(fill["observed_at"]):
        raise ValueError("Fill must be a distinct later bar after observed review")
    if t(fill["observed_at"])-t(review["observed_at"])>timedelta(minutes=15):raise ValueError("Review expired")
    if t(fill["observed_at"]).astimezone(NY).date()!=t(review["observed_at"]).astimezone(NY).date():raise ValueError("Cross-session pair")
    return dict(review=review["price"],fill=fill["price"],review_at=review["observed_at"],fill_at=fill["observed_at"],review_quote=review,fill_quote=fill)

def selftest():
    a=dict(symbol="TEST",price=100,bar_end="2026-12-04T09:36:00-05:00",observed_at="2026-12-04T09:36:10-05:00")
    b=dict(symbol="TEST",price=101,bar_start="2026-12-04T09:37:00-05:00",bar_end="2026-12-04T09:38:00-05:00",observed_at="2026-12-04T09:38:10-05:00")
    assert pair(a,b)["fill"]==101
    try:pair(a,dict(b,bar_start=a["bar_end"]))
    except ValueError:pass
    else:raise AssertionError("Noncausal pair accepted")
    assert session(datetime.fromisoformat("2026-12-25T10:00:00-05:00")) is None
    print("QUOTE_CAUSALITY_PASS; LIVE_FEED_NOT_VERIFIED")
if __name__=="__main__":selftest()
