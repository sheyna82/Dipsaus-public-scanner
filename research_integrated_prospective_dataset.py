"""Historical research only; no prospective enrollment."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
import pandas_market_calendars as mcal
from research_sector_stock_observation import SAMPLE
from research_integrated_prospective_features import features
from research_integrated_prospective_training import label

def routes(stock,peers,market):
    c=stock.Close; r=c.pct_change(fill_method=None)
    residual=r-peers.pct_change(fill_method=None).median(axis=1)
    z=residual/residual.rolling(40).std().shift(1)
    rv=stock.Volume/stock.Volume.rolling(20).median().shift(1)
    event=(z>=2)&(z<=4.8)&(rv>=1.8)&(r>0)
    rotation=(peers.pct_change(5,fill_method=None).median(axis=1)>market.pct_change(5,fill_method=None))&(c.pct_change(5,fill_method=None)>market.pct_change(5,fill_method=None))
    anchor=None;last=-100;out=[]
    for i in range(len(c)):
        if event.iloc[i]:anchor=i
        recent=anchor is not None and 2<=i-anchor<=10
        repricing=False
        if recent:
            v=stock.Volume.iloc[anchor:i+1]
            typical=(stock.High+stock.Low+c).iloc[anchor:i+1]/3
            repricing=bool(v.sum()>0 and c.iloc[i]>(typical*v).sum()/v.sum() and rotation.iloc[i])
        if i>=252 and i-last>=15 and (event.iloc[i] or repricing):
            out.append((i,"event" if event.iloc[i] else "repricing"));last=i
    return out

def main():
    symbols=sorted({s for ss in SAMPLE.values() for s in ss})
    raw=yf.download(symbols+["SPY","EURUSD=X"],start="2023-01-01",end="2026-12-03",auto_adjust=False,progress=False)
    cal=mcal.get_calendar("NYSE").schedule(start_date="2023-01-01",end_date="2026-12-02")
    raw=raw.reindex(cal.index)
    market=raw.Close.SPY;fx=raw.Close["EURUSD=X"].ffill(limit=2)
    if market.notna().mean()<.98 or fx.notna().mean()<.98:raise RuntimeError("Benchmark or FX coverage")
    labels=[];blocked=[];counts={}
    for sector,ss in SAMPLE.items():
        for s in ss:
            try:
                stock=pd.DataFrame({k:raw[k][s] for k in ("Open","High","Low","Close","Volume")})
                peers=raw.Close[[p for p in ss if p!=s]]
                if stock.Close.notna().mean()<.95 or peers.empty:raise ValueError("Coverage")
                for i,route in routes(stock,peers,market):
                    if i+16>=len(stock):continue
                    try:
                        f=features(stock.iloc[:i+1],peers.iloc[:i+1],market.iloc[:i+1],float(fx.iloc[i]))
                        if f['signal_gain']<150 or f['signal_gain']/f['signal_risk']<2:continue
                        row=label(dict(f,index=i,id=f"{s}:{stock.index[i].date()}"),stock,peers,fx,cal)
                        if row:labels.append(dict(row,symbol=s,sector=sector,route=route))
                    except ValueError:continue
                counts[s]=sum(x["symbol"]==s for x in labels)
            except Exception as e:blocked.append(dict(symbol=s,error=str(e)))
    report=dict(labels=labels,counts=counts,blocked=blocked,source="Yahoo unadjusted daily historical proxy; price-event/repricing only, no earnings-calendar route",cutoff="2026-12-02")
    path=Path("reports/integrated_prospective_training.json");path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(dict(labels=len(labels),symbols=len(counts),blocked=blocked,minimum_met=len(labels)>=60)))
    if len(blocked)>.2*len(symbols):raise RuntimeError("Insufficient universe coverage")
if __name__=="__main__":main()
