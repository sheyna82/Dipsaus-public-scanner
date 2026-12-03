import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    events=json.loads(Path("reports/earnings_coverage.json").read_text())["events"]
    symbols=sorted({e["ticker"] for e in events})
    raw=yf.download(symbols+["EURUSD=X","SPY"],start="2023-10-01",end="2026-12-03",auto_adjust=True,progress=False)
    c,o,v=[raw[x].loc[raw["Close"]["SPY"].notna()].copy() for x in ("Close","Open","Volume")]
    coverage={str(y):{"sessions":len(g),"fx_close":int(g["EURUSD=X"].notna().sum())} for y,g in c.groupby(c.index.year)}
    fx_close=c["EURUSD=X"].ffill(limit=2)
    fx_entry=fx_close.shift(1)
    groups={s:g for g,ss in SAMPLE.items() for s in ss}
    rows=[]; seen=set()
    for e in events:
        s=e["ticker"]; ts=pd.Timestamp(e["reported_timestamp"]).tz_convert("America/New_York")
        key=(s,str(ts.date()))
        if key in seen:continue
        seen.add(key)
        i=c.index.searchsorted(pd.Timestamp(ts.date())); j=i+1
        if i<40 or j+18>=len(c):continue
        peers=[p for p in symbols if p!=s and groups.get(p)==groups.get(s)]
        if not peers:continue
        p=c[s]; base=p.iloc[i-1]; reaction=p.iloc[j]/base-1
        residual=reaction-(c[peers].iloc[j]/c[peers].iloc[i-1]-1).median()
        vol=p.iloc[i-40:i].pct_change().std()
        rv=v[s].iloc[i:j+1].mean()/v[s].iloc[i-20:i].median()
        change=p.iloc[j+2]/p.iloc[j]-1
        retention=(p.iloc[j+1:j+3].min()-base)/(p.iloc[j]-base) if reaction>0 else np.nan
        if not np.isfinite([residual,vol,rv,change,reaction]).all() or vol<=0:continue
        if residual<max(.02,vol) or reaction<=0:continue
        consolidation=abs(change)<=vol and retention>=.5
        continuation=change>vol and retention>=.5
        for h in (5,10,15):
            outcomes=[]
            for k in (j,j+2):
                entry=o[s].iloc[k+1]; fx=fx_entry.iloc[k+1]
                path=p.iloc[k+1:k+h+1]; rates=fx_close.iloc[k+1:k+h+1]
                if not np.isfinite([entry,fx]).all() or min(entry,fx)<=0 or path.count()!=h or rates.count()!=h or (rates<=0).any():break
                qty=int(3490*fx/entry)
                if qty<1:break
                pnl=qty*(path/rates-entry/fx)-20
                outcomes.append((float(pnl.iloc[-1]),float(pnl.min()),bool(pnl.max()>=150)))
            if len(outcomes)!=2:continue
            a,b=outcomes
            rows.append(dict(ticker=s,date=key[1],period="2026" if ts.year==2026 else "2024-2025",horizon=h,consolidation=consolidation,continuation=continuation,rv=rv,immediate=a[0],delayed=b[0],immediate_mae=a[1],delayed_mae=b[1],immediate_hit=a[2],delayed_hit=b[2]))
    df=pd.DataFrame(rows)
    if df.empty:raise RuntimeError("No paired observations")
    summary=[]
    for (period,h),g in df.groupby(["period","horizon"]):
        for policy in ("all","consolidation","continuation"):
            a=g if policy=="all" else g[g[policy]]
            if a.empty:continue
            delta=a.delayed-a.immediate
            # Calendar-month cluster bootstrap of paired differences.
            clusters=[x.to_numpy() for _,x in delta.groupby(a.date.str[:7])]
            rng=np.random.default_rng(42)
            boot=[np.concatenate([clusters[k] for k in rng.integers(0,len(clusters),len(clusters))]).mean() for _ in range(1000)]
            summary.append(dict(period=period,horizon=int(h),policy=policy,n=len(a),eligible=len(g),coverage=len(a)/len(g),immediate_mean=float(a.immediate.mean()),delayed_mean=float(a.delayed.mean()),paired_delta=float(delta.mean()),delta_ci=np.quantile(boot,[.025,.975]).tolist(),delayed_per_eligible=float(a.delayed.sum()/len(g)),immediate_hit=float(a.immediate_hit.mean()),delayed_hit=float(a.delayed_hit.mean()),immediate_mae=float(a.immediate_mae.mean()),delayed_mae=float(a.delayed_mae.mean())))
    report=dict(coverage=coverage,summary=summary,scope="Exploratory paired event comparison; delayed subset is known only at delayed signal, immediate subset is diagnostic not executable selection. Adjusted prices, approximate FX and EUR20 costs, no spread/slippage or portfolio constraints. No verified news surprise. Month-cluster intervals exploratory.")
    Path("reports/earnings_paired_calendar.json").write_text(json.dumps(report,allow_nan=False))
    df.to_csv("reports/earnings_paired_calendar.csv",index=False)
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__":main()
