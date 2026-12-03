import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    events=json.loads(Path("reports/earnings_coverage.json").read_text())["events"]
    symbols=sorted(set(e["ticker"] for e in events))
    raw=yf.download(symbols+["SPY"],start="2023-10-01",end="2026-12-03",auto_adjust=True,progress=False)
    c,o,v=raw["Close"],raw["Open"],raw["Volume"]
    groups={s:g for g,ss in SAMPLE.items() for s in ss}
    rows=[]; seen=set(); skipped=0
    for e in events:
        s=e["ticker"]; ts=pd.Timestamp(e["reported_timestamp"]).tz_convert("America/New_York")
        key=(s,str(ts.date()))
        if key in seen:continue
        seen.add(key)
        # Conservative two-session window regardless of vendor clock precision.
        i=c.index.searchsorted(pd.Timestamp(ts.date()))
        if i<40 or i+20>=len(c) or s not in c:skipped+=1;continue
        peers=[p for p in symbols if p!=s and groups.get(p)==groups.get(s) and p in c]
        if not peers:continue
        j=i+1
        reaction=c[s].iloc[j]/c[s].iloc[i-1]-1
        peer=(c[peers].iloc[j]/c[peers].iloc[i-1]-1).median()
        residual=reaction-peer
        rv=v[s].iloc[i:j+1].mean()/v[s].iloc[i-20:i].median()
        if not np.isfinite([reaction,residual,rv]).all():skipped+=1;continue
        label="positive" if residual>=.02 else "negative" if residual<=-.02 else "muted"
        for delay in (0,2):
            k=j+delay
            change=c[s].iloc[k]/c[s].iloc[j]-1
            if not np.isfinite(change):continue
            state="strengthening" if change>=.01 else "weakening" if change<=-.01 else "flat"
            entry=o[s].iloc[k+1]
            if not np.isfinite(entry) or entry<=0:continue
            for h in (5,10,15):
                path=c[s].iloc[k+1:k+h+1]
                if path.count()!=h:continue
                ret=float(path.iloc[-1]/entry-1)
                rows.append(dict(ticker=s,date=key[1],period="2026" if ts.year==2026 else "2024-2025",reaction=label,delay=delay,state=state,horizon=h,relative_volume=float(rv),ret=ret,hit5=bool(path.max()/entry>=1.05),mae=float(path.min()/entry-1),net_proxy=3500*ret-20))
    df=pd.DataFrame(rows)
    if df.empty:raise RuntimeError("No aligned earnings observations")
    summary=[]
    for keys,g in df.groupby(["period","reaction","delay","state","horizon"]):
        summary.append(dict(zip(["period","reaction","delay","state","horizon"],keys))|dict(n=len(g),mean_return=float(g.ret.mean()),median_return=float(g.ret.median()),hit5=float(g.hit5.mean()),mean_mae=float(g.mae.mean()),net_proxy=float(g.net_proxy.mean())))
    report=dict(summary=summary,unique_events=len(seen),aligned_events=int(df[["ticker","date"]].drop_duplicates().shape[0]),skipped=skipped,scope="Retrospective vendor dates; conservative two-session reaction window, signal close then next open; adjusted USD returns, EUR3500 constant-FX fractional proxy minus EUR20, not actual net portfolio; overlapping events; no verified surprise or causality.")
    Path("reports/earnings_reaction.json").write_text(json.dumps(report,default=lambda x:x.item(),allow_nan=False))
    df.to_csv("reports/earnings_reaction.csv",index=False)
    print(json.dumps(report,default=lambda x:x.item(),allow_nan=False))
if __name__=="__main__":main()
