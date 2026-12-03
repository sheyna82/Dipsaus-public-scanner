"""Current candidate discovery; dry-run does not enroll historical signals."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import pandas as pd
import yfinance as yf
import pandas_market_calendars as mcal
from research_sector_stock_observation import SAMPLE,RETIRED
from research_integrated_prospective_dataset import routes
from research_integrated_prospective_features import features
NY=ZoneInfo("America/New_York")
def discover(dry=False):
    now=datetime.now(NY)
    cal=mcal.get_calendar("NYSE").schedule(start_date=now.date()-timedelta(days=550),end_date=now.date())
    cal=cal[cal.market_close<=now]
    day=cal.index[-1].date()
    if not dry and (day!=now.date() or str(day)<"2026-12-04"):raise ValueError("No current eligible closed session")
    symbols=sorted({s for ss in SAMPLE.values() for s in ss if s not in RETIRED or str(day)<RETIRED[s]["effective"]})
    raw=yf.download(symbols+["SPY","EURUSD=X"],start=str(cal.index[0].date()),end=str(day+timedelta(days=1)),auto_adjust=False,progress=False)
    raw=raw.reindex(cal.index)
    market=raw.Close.SPY;fx=float(raw.Close["EURUSD=X"].iloc[-1])
    if not pd.notna(fx) or fx<=0 or market.tail(253).isna().any():raise ValueError("Benchmark or FX coverage")
    candidates=[];blocked=[]
    for sector,ss in SAMPLE.items():
        for s in ss:
            if s not in symbols:continue
            try:
                stock=pd.DataFrame({k:raw[k][s] for k in ("Open","High","Low","Close","Volume")})
                peers=raw.Close[[p for p in ss if p!=s and p in symbols]]
                if stock.tail(253).isna().any().any() or peers.empty:raise ValueError("Coverage")
                found=routes(stock,peers,market)
                if not found or found[-1][0]!=len(stock)-1:continue
                f=features(stock,peers,market,fx)
                candidates.append(dict(f,id=f"{s}:{day}",symbol=s,sector=sector,route=found[-1][1],source="integrated scanner",signal_session=str(day)))
            except Exception as e:blocked.append(dict(symbol=s,error=str(e)))
    if len(blocked)>.2*len(symbols):raise ValueError(f"Coverage {len(blocked)}/{len(symbols)}")
    captured=datetime.now(NY).isoformat()
    for c in candidates:c["signal_at"]=captured
    return dict(session=str(day),captured_at=captured,candidates=candidates,blocked=blocked,universe=len(symbols),dry=dry)
if __name__=="__main__":
    import json
    print(json.dumps(discover(dry=True),allow_nan=False))
