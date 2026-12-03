import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    symbols=sorted(set(s for group in SAMPLE.values() for s in group))
    raw=yf.download(symbols+["SPY"],start="2024-01-01",end="2026-12-03",auto_adjust=True,progress=False)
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
            for i in range(160,len(ret)-h,20):
                end=i-h-1
                for s in ret:
                    peers=[p for p in ret if p!=s and groups.get(p)==groups.get(s)]
                    if not peers: continue
                    train=feature[peers].iloc[:end]
                    y=target[s].iloc[:end]
                    corr=train.corrwith(y).dropna()
                    counts=train.notna().mul(y.notna(),axis=0).sum()
                    corr=corr[counts.reindex(corr.index)>=80]
                    leaders=corr[corr>0].nlargest(3)
                    if len(leaders):
                        predictions.loc[ret.index[i:i+20],s]=feature[leaders.index].iloc[i:i+20].mul(leaders,axis=1).sum(axis=1,min_count=len(leaders))/leaders.sum()
            regime=(close["SPY"]>close["SPY"].rolling(50).mean()).astype(int)
            base={"peer_lead_lag":predictions,"industry_peer":peer,"own_momentum":feature,"own_reversal":-feature}
            ic=pd.DataFrame({name:score.rank(axis=1).corrwith(target.rank(axis=1),axis=1) for name,score in base.items()})
            adaptive=feature.copy()*np.nan
            weighted=adaptive.copy()
            equal=adaptive.copy()
            ranks={name:score.rank(axis=1,pct=True) for name,score in base.items()}
            # Momentum and reversal are opposite signals; only positive historical IC receives weight.
            for i in range(260,len(ret)-h):
                end=i-h-1
                hist=ic.iloc[max(0,end-120):end]
                same=hist.loc[regime.reindex(hist.index)==regime.iloc[i]]
                if len(same)<30: continue
                quality=same.mean()
                if quality.notna().any():
                    best=quality.idxmax()
                    if quality[best]>0:
                        adaptive.iloc[i]=base[best].iloc[i]
                        w=quality.clip(lower=0).fillna(0)
                        active=w[w>0]
                        z=pd.DataFrame({name:ranks[name].iloc[i] for name in active.index})
                        weighted.iloc[i]=z.mul(active,axis=1).sum(axis=1,min_count=len(active))/active.sum()
                        equal.iloc[i]=z.mean(axis=1,skipna=False)
            for name,score in (*base.items(),("regime_adaptive",adaptive),("regime_weighted",weighted),("regime_equal_positive",equal)):
                for period in ("2024-2025","2026"):
                    daily=[]
                    for d in ret.index[260:-h]:
                        if (d.year<2026)!=(period=="2024-2025"): continue
                        # Common coverage across models for fair comparison.
                        z=pd.concat([score.loc[d].rename("score"),target.loc[d].rename("y"),predictions.loc[d].rename("coverage"),peer.loc[d].rename("peer"),feature.loc[d].rename("own"),adaptive.loc[d].rename("adaptive"),weighted.loc[d].rename("weighted"),equal.loc[d].rename("equal")],axis=1).dropna()
                        if len(z)<10 or z.score.nunique()<2: continue
                        z=z.sort_values("score"); k=len(z)//5
                        daily.append((z.score.rank().corr(z.y.rank()),z.y.iloc[-k:].mean(),z.y.iloc[:k].mean(),len(z)))
                    if daily:
                        a=np.array(daily)
                        rows.append(dict(horizon=h,lag=lag,model=name,period=period,days=len(a),observations=int(a[:,3].sum()),mean_ic=float(np.nanmean(a[:,0])),top_return=float(a[:,1].mean()),bottom_return=float(a[:,2].mean()),spread=float((a[:,1]-a[:,2]).mean())))
    report=dict(summary=rows,coverage=list(ret.columns),missing=sorted(set(symbols)-set(ret.columns)),scope="Exploratory regime-conditioned selection using prior 120 sessions of purged IC, positive score and minimum 30 regime days; expanding peer training, purged forward labels, signal close to next open entry and horizon close exit; gross returns, overlapping observations, no portfolio or causal claims; 2026 previously inspected.")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/lead_lag_weighted.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
