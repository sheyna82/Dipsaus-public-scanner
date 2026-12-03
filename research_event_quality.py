import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    symbols=sorted(set(s for g in SAMPLE.values() for s in g))
    raw=yf.download(symbols+["SPY"],start="2024-01-01",end="2026-12-03",auto_adjust=True,progress=False)
    c=raw["Close"]; o=raw["Open"]; v=raw["Volume"]; hi=raw["High"]; lo=raw["Low"]
    r=c.pct_change(fill_method=None)
    records=[]
    for group,ss in SAMPLE.items():
        for s in ss:
            if s not in c or c[s].count()<250: continue
            peers=[p for p in ss if p!=s and p in c]
            if not peers: continue
            residual=r[s]-r[peers].mean(axis=1)
            sigma=residual.rolling(40,min_periods=30).std().shift(1)
            z=residual/sigma.replace(0,np.nan)
            rv=v[s]/v[s].rolling(20,min_periods=20).median().shift(1)
            clv=(c[s]-lo[s])/(hi[s]-lo[s]).replace(0,np.nan)
            event=(z>=2)&(rv>=1.8)&(r[s]>0)&(clv>=.65)
            last=-100
            for i in range(60,len(c)-19):
                if not event.iloc[i] or i-last<15: continue
                last=i
                for mode in ("immediate","second_entry","matched_peer"):
                    j=i
                    ticker=s
                    if mode=="second_entry":
                        # First completed close showing a higher low and recovery after a pullback.
                        j=None
                        for k in range(i+2,i+5):
                            if lo[s].iloc[k]>lo[s].iloc[k-1] and c[s].iloc[k]>hi[s].iloc[k-1] and c[s].iloc[k-1]<c[s].iloc[i] and c[s].iloc[k]>=c[s].iloc[i-1]+.5*(c[s].iloc[i]-c[s].iloc[i-1]):
                                j=k; break
                        if j is None: continue
                    if mode=="matched_peer":
                        eligible=[p for p in peers if pd.notna(r[p].iloc[i]) and pd.notna(o[p].iloc[i+1])]
                        if not eligible: continue
                        ticker=min(eligible,key=lambda p:abs(r[p].iloc[i]-r[peers].iloc[i].mean()))
                    entry=o[ticker].iloc[j+1]
                    if not np.isfinite(entry) or entry<=0: continue
                    for h in (5,10,15):
                        path=c[ticker].iloc[j+1:j+h+1]
                        if path.count()!=h: continue
                        records.append(dict(z=float(z.iloc[i]),rvol=float(rv.iloc[i]),event_return=float(r[s].iloc[i]),close_location=float(clv.iloc[i]),prior_return=float(c[s].iloc[i-1]/c[s].iloc[i-6]-1),ticker=ticker,event_ticker=s,date=str(c.index[i].date()),mode=mode,horizon=h,delay=j-i,ret=float(path.iloc[-1]/entry-1),mfe=float(path.max()/entry-1),mae=float(path.min()/entry-1),hit_5pct=bool(path.max()/entry>=1.05)))
    df=pd.DataFrame(records)
    if df.empty: raise RuntimeError("No eligible events")
    df["period"]=np.where(df.date.str[:4]=="2026","2026","2024-2025")
    summary=[]
    for (period,mode,h),g in df.groupby(["period","mode","horizon"]):
        summary.append(dict(period=period,mode=mode,horizon=int(h),n=len(g),mean_return=float(g.ret.mean()),median_return=float(g.ret.median()),win_rate=float((g.ret>0).mean()),mean_mae=float(g.mae.mean()),hit_5pct=float(g.hit_5pct.mean())))
    features=["z","rvol","event_return","close_location","prior_return"]
    diagnostics=[]
    for h in (5,10,15):
        a=df[(df["mode"])=="immediate"]
        a=a[a.horizon==h]
        train=a[a.period=="2024-2025"]
        test=a[a.period=="2026"]
        for f in features:
            q=train[f].quantile([.25,.75]).tolist()
            for label,subset in (("low",test[test[f]<=q[0]]),("high",test[test[f]>=q[1]])):
                if len(subset):diagnostics.append(dict(horizon=h,feature=f,group=label,n=len(subset),thresholds=q,mean_return=float(subset.ret.mean()),hit_5pct=float(subset.hit_5pct.mean()),mean_mae=float(subset.mae.mean())))
    report=dict(diagnostics=diagnostics,summary=summary,scope="Exploratory OHLCV event proxy, NOT verified news; adjusted price, next open entry, gross overlapping event outcomes, peer comparator not exact matched control; second-entry subset selected by subsequent observable confirmation; no portfolio simulation.")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/event_quality.json").write_text(json.dumps(report,allow_nan=False))
    df.to_csv("reports/event_quality_events.csv",index=False)
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
