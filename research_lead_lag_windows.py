import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def load():
    symbols=sorted(set(s for group in SAMPLE.values() for s in group))
    raw=yf.download(symbols+["SPY"],start="2024-01-01",end="2026-12-03",auto_adjust=True,progress=False)
    return symbols,raw

def study(window,symbols,raw):
    close=raw["Close"].dropna(axis=1,thresh=250)
    op=raw["Open"].reindex_like(close)
    market=close["SPY"].pct_change(fill_method=None)
    ret=close.drop(columns="SPY").pct_change(fill_method=None)
    beta=ret.rolling(60,min_periods=40).cov(market).div(market.rolling(60,min_periods=40).var(),axis=0).shift(1)
    residual=ret-beta.mul(market,axis=0)
    groups={s:g for g,ss in SAMPLE.items() for s in ss}
    rows=[]
    for h in (5,10,15):
        target=close[ret.columns].shift(-h)/op[ret.columns].shift(-1)-1
        for lag in (1,2,3,5,10):
            feature=residual.rolling(lag,min_periods=lag).sum()
            peer=pd.DataFrame(index=ret.index,columns=ret.columns,dtype=float)
            for s in ret:
                peers=[p for p in ret if p!=s and groups.get(p)==groups.get(s)]
                if peers: peer[s]=feature[peers].mean(axis=1)
            predictions=pd.DataFrame(index=ret.index,columns=ret.columns,dtype=float)
            for i in range(330,len(ret)-h,20):
                end=i-h-1
                for s in ret:
                    peers=[p for p in ret if p!=s and groups.get(p)==groups.get(s)]
                    if not peers: continue
                    start=max(0,end-window) if window else 0
                    train=feature[peers].iloc[start:end]
                    y=target[s].iloc[start:end]
                    corr=train.corrwith(y).dropna()
                    counts=train.notna().mul(y.notna(),axis=0).sum()
                    corr=corr[counts.reindex(corr.index)>=(max(40,int(window*.8)) if window else 80)]
                    leaders=corr[corr>0].nlargest(3)
                    if len(leaders):
                        predictions.loc[ret.index[i:i+20],s]=feature[leaders.index].iloc[i:i+20].mul(leaders,axis=1).sum(axis=1,min_count=len(leaders))/leaders.sum()
            for name,score in (("peer_lead_lag",predictions),("industry_peer",peer),("own_momentum",feature),("own_reversal",-feature)):
                for period in ("2024-2025","2026"):
                    daily=[]
                    for d in ret.index[330:-h]:
                        if (d.year<2026)!=(period=="2024-2025"): continue
                        # Common coverage across models for fair comparison.
                        z=pd.concat([score.loc[d].rename("score"),target.loc[d].rename("y"),predictions.loc[d].rename("coverage"),peer.loc[d].rename("peer"),feature.loc[d].rename("own")],axis=1).dropna()
                        if len(z)<10 or z.score.nunique()<2: continue
                        z=z.sort_values("score"); k=len(z)//5
                        daily.append((z.score.rank().corr(z.y.rank()),z.y.iloc[-k:].mean(),z.y.iloc[:k].mean(),len(z)))
                    if daily:
                        a=np.array(daily)
                        rows.append(dict(window=window,horizon=h,lag=lag,model=name,period=period,days=len(a),observations=int(a[:,3].sum()),mean_ic=float(np.nanmean(a[:,0])),top_return=float(a[:,1].mean()),bottom_return=float(a[:,2].mean()),spread=float((a[:,1]-a[:,2]).mean())))
    report=dict(summary=rows,coverage=list(ret.columns),missing=sorted(set(symbols)-set(ret.columns)),scope="Exploratory expanding training, purged forward labels, signal close to next open entry and horizon close exit; gross returns, overlapping observations, no portfolio or causal claims; 2026 previously inspected.")
    return report
if __name__=="__main__":
    symbols,raw=load()
    report={"studies":[study(w,symbols,raw) for w in (60,120,250,None)]}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/lead_lag_windows.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
