import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    events=json.loads(Path("reports/earnings_coverage.json").read_text())["events"]
    symbols=sorted({s for ss in SAMPLE.values() for s in ss})
    raw=yf.download(symbols+["SPY","EURUSD=X"],start="2023-10-01",end="2026-12-03",auto_adjust=True,progress=False)
    c,o,h,l,v=[raw[x].loc[raw["Close"]["SPY"].notna()].copy() for x in ("Close","Open","High","Low","Volume")]
    coverage={str(y):{"sessions":int(len(g)),"fx_open":int(g["EURUSD=X"].notna().sum()),"fx_close":int(c.loc[g.index,"EURUSD=X"].notna().sum())} for y,g in o.groupby(o.index.year)}
    print("COVERAGE "+json.dumps(coverage))
    # Use last known FX close for entry, same-session FX close for exit; never backfill.
    fx_close=c["EURUSD=X"].ffill(limit=2)
    fx_entry=fx_close.shift(1)
    r=c.pct_change(fill_method=None)
    rows=[]
    for group,ss in SAMPLE.items():
        for s in ss:
            p=c[s]; peers=[x for x in ss if x!=s]
            peer=r[peers].median(axis=1)
            residual=r[s]-peer
            z=residual/residual.rolling(40).std().shift(1)
            rv=v[s]/v[s].rolling(20).median().shift(1)
            strength=p.pct_change(5)-c.SPY.pct_change(5)
            sector=c[peers].pct_change(5).median(axis=1)-c.SPY.pct_change(5)
            tr=pd.concat([h[s]-l[s],(h[s]-p.shift()).abs(),(l[s]-p.shift()).abs()],axis=1).max(axis=1)
            atr=tr.rolling(20).mean().shift(1)
            compression=tr.rolling(3).mean()<.75*tr.rolling(10).mean().shift(3)
            dry=v[s].rolling(3).mean()<v[s].rolling(10).mean().shift(3)
            dates=set()
            for e in events:
                if e["ticker"]==s:
                    d=pd.Timestamp(e["reported_timestamp"]).tz_convert("America/New_York").date()
                    dates.add(c.index.searchsorted(pd.Timestamp(d))+1)
            anchor=None; last={}
            for i in range(60,len(c)-16):
                if c.index[i].year<2024:continue
                if not np.isfinite([p.iloc[i],atr.iloc[i],rv.iloc[i],z.iloc[i],strength.iloc[i],sector.iloc[i]]).all() or atr.iloc[i]<=0:continue
                event=2<=z.iloc[i]<=4.8 and rv.iloc[i]>=1.8 and r[s].iloc[i]>0
                if event or i in dates:anchor=i
                recent=anchor is not None and 2<=i-anchor<=10
                avwap=False
                if recent:
                    vv=v[s].iloc[anchor:i+1]
                    typical=(h[s]+l[s]+p).iloc[anchor:i+1]/3
                    avwap=vv.sum()>0 and p.iloc[i]>float((typical*vv).sum()/vv.sum())
                rotation=sector.iloc[i]>0 and strength.iloc[i]>0
                contraction=bool(compression.iloc[i] and dry.iloc[i])
                breakout=p.iloc[i]>h[s].iloc[i-3:i].max()
                accumulation=rotation and contraction and p.iloc[i]>p.iloc[i-5] and p.iloc[i]/p.iloc[i-5]-1<.03
                methods={"event":event,"rotation":rotation and breakout,"accumulation":accumulation and breakout,"repricing":recent and avwap and rotation,"compression":recent and avwap and contraction,"combined":recent and avwap and rotation and contraction}
                for method,ok in methods.items():
                    if not ok or i-last.get(method,-100)<15:continue
                    last[method]=i
                    entry=o[s].iloc[i+1]*1.001
                    fx=fx_entry.iloc[i+1]
                    if not np.isfinite([entry,fx]).all() or min(entry,fx)<=0:continue
                    qty=int(3490*fx/entry)
                    if qty<1:continue
                    for horizon in (5,10,15):
                        path=p.iloc[i+1:i+horizon+1]; rates=fx_close.iloc[i+1:i+horizon+1]
                        if path.count()!=horizon or rates.count()!=horizon or (rates<=0).any():continue
                        pnl=qty*(path*.999/rates-entry/fx)-20
                        rows.append(dict(ticker=s,date=str(c.index[i].date()),period="2026" if c.index[i].year==2026 else "2024-2025",method=method,horizon=horizon,pnl=float(pnl.iloc[-1]),hit=bool(pnl.max()>=150),mae=float(pnl.min())))
    df=pd.DataFrame(rows)
    if df.empty:raise RuntimeError("No signals")
    summary=[]
    for keys,g in df.groupby(["period","method","horizon"]):
        summary.append(dict(zip(["period","method","horizon"],keys))|dict(n=len(g),mean=float(g.pnl.mean()),median=float(g.pnl.median()),hit=float(g.hit.mean()),mae=float(g.mae.mean())))
    report=dict(coverage=coverage,summary=summary,scope="Exploratory daily proxies, adjusted prices, approximate FX, EUR20 plus 10bps each side, overlapping trades, no portfolio or RR gate, no verified news surprise or true orderflow/VWAP. Thresholds chosen after prior exploratory results.")
    Path("reports/dipsaus_integrated_calendar.json").write_text(json.dumps(report,allow_nan=False))
    df.to_csv("reports/dipsaus_integrated_calendar.csv",index=False)
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__":main()
