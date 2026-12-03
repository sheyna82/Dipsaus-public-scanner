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
                entry=o[s].iloc[k+1]*1.001; fx=fx_entry.iloc[k+1]
                path=p.iloc[k+1:k+h+1]; rates=fx_close.iloc[k+1:k+h+1]
                if not np.isfinite([entry,fx]).all() or min(entry,fx)<=0 or path.count()!=h or rates.count()!=h or (rates<=0).any():break
                qty=int(3490*fx/entry)
                if qty<1:break
                pnl=qty*(path*.999/rates-entry/fx)-20
                outcomes.append((float(pnl.iloc[-1]),float(pnl.min()),bool(pnl.max()>=150)))
            if len(outcomes)!=2:continue
            a,b=outcomes
            rows.append(dict(signal=j,mature=j+2+h,residual=float(residual),vol=float(vol),reaction=float(reaction),prior=float(p.iloc[i-1]/p.iloc[i-6]-1),sector=float((c[peers].iloc[j]/c[peers].iloc[j-5]-1).median()),ticker=s,date=key[1],period="2026" if ts.year==2026 else "2024-2025",horizon=h,consolidation=consolidation,continuation=continuation,rv=rv,immediate=a[0],delayed=b[0],immediate_mae=a[1],delayed_mae=b[1],immediate_hit=a[2],delayed_hit=b[2]))
    df=pd.DataFrame(rows)
    if df.empty:raise RuntimeError("No paired observations")
    summary=[]
    features=["residual","vol","reaction","prior","sector","rv"]
    df=df.replace([np.inf,-np.inf],np.nan).dropna(subset=features)
    for h,g in df.groupby("horizon"):
        g=g.sort_values(["signal","ticker"]).copy()
        predictions=[]
        for row in g.itertuples():
            if c.index[row.signal].year<2025:continue
            train=g[g.mature<row.signal]
            if len(train)<60:continue
            x=train[features].to_numpy(float)
            mu=x.mean(axis=0);sd=x.std(axis=0);sd[sd<1e-8]=1
            X=np.column_stack([np.ones(len(x)),np.clip((x-mu)/sd,-5,5)])
            q=np.r_[1.,np.clip((np.array([getattr(row,f) for f in features])-mu)/sd,-5,5)]
            Y=train[["immediate","delayed"]].to_numpy(float)
            penalty=np.diag([0]+[20]*len(features))
            pred=q@np.linalg.solve(X.T@X+penalty,X.T@Y)
            route=int(np.argmax(pred))
            # Local analogues: standardized distance using only matured observations.
            dist=np.sum((X[:,1:]-q[1:])**2,axis=1)
            near=np.argsort(dist)[:30]
            local=(Y[near].sum(axis=0)+15*Y.mean(axis=0))/(len(near)+15)
            local_route=int(np.argmax(local))
            # Market regime known at reaction close.
            regime=bool(c.SPY.iloc[row.signal]>c.SPY.iloc[max(0,row.signal-49):row.signal+1].mean())
            mask=np.array([bool(c.SPY.iloc[k]>c.SPY.iloc[max(0,k-49):k+1].mean())==regime for k in train.signal])
            reg=Y[mask]
            reg_pred=(reg.sum(axis=0)+30*Y.mean(axis=0))/(len(reg)+30)
            reg_route=int(np.argmax(reg_pred))
            predictions.append(dict(year=c.index[row.signal].year,immediate=row.immediate,wait=row.delayed,wait_confirm=row.delayed if row.consolidation else 0.,adaptive=[row.immediate,row.delayed][route],selective=[row.immediate,row.delayed][route] if pred[route]>0 else 0.,local=[row.immediate,row.delayed][local_route],local_select=[row.immediate,row.delayed][local_route] if local[local_route]>0 else 0.,regime=[row.immediate,row.delayed][reg_route],regime_select=[row.immediate,row.delayed][reg_route] if reg_pred[reg_route]>0 else 0.,route=route,abstain=bool(pred[route]<=0)))
        z=pd.DataFrame(predictions)
        if z.empty:continue
        for year,b in z.groupby("year"):
            for policy in ("immediate","wait","wait_confirm","adaptive","selective","local","local_select","regime","regime_select"):
                vals=b[policy]
                summary.append(dict(year=int(year),horizon=int(h),policy=policy,n=len(b),mean=float(vals.mean()),total=float(vals.sum()),wins150=int((vals>=150).sum()),immediate_choices=int((b.route==0).sum()) if policy in ("adaptive","selective") else None,abstain=int(b.abstain.sum()) if policy=="selective" else None))
    report=dict(coverage=coverage,summary=summary,scope="Exploratory expanding ridge regression versus 30 nearest historical analogues with 15-observation global shrinkage and SPY 50-session regime with 30-observation shrinkage; only matured labels strictly before signal, fixed regularization, common eligible event universe, next-open entry, 10bps each side plus EUR20, fixed horizon from each entry, no portfolio or financial gate, retrospective earnings dates. Wait-confirm abstains unless consolidation observed after two sessions.")
    Path("reports/entry_route_analogues.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__":main()
