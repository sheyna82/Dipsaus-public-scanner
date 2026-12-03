import json
from pathlib import Path
import numpy as np
import pandas as pd
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    events=json.loads(Path("reports/earnings_coverage.json").read_text())["events"]
    symbols=sorted({s for ss in SAMPLE.values() for s in ss})
    raw=yf.download(symbols+["SPY"],start="2023-10-01",end="2026-12-03",auto_adjust=True,progress=False)
    import time
    for attempt in range(3):
        fx_raw=yf.download(["EURUSD=X"],start="2023-10-01",end="2026-12-03",auto_adjust=True,progress=False,threads=False)
        if not fx_raw.empty and fx_raw["Close"].notna().sum().sum()>700:break
        time.sleep(3*(attempt+1))
    else:raise RuntimeError("FX download failed coverage check")
    raw=pd.concat([raw,fx_raw],axis=1)
    c,o,h,l,v=[raw[x].loc[raw["Close"]["SPY"].notna()].copy() for x in ("Close","Open","High","Low","Volume")]
    coverage={str(y):{"sessions":int(len(g)),"fx_open":int(g["EURUSD=X"].notna().sum()),"fx_close":int(c.loc[g.index,"EURUSD=X"].notna().sum())} for y,g in o.groupby(o.index.year)}
    print("COVERAGE "+json.dumps(coverage))
    if any(x["fx_close"]<.98*x["sessions"] for x in coverage.values()):raise RuntimeError("Insufficient FX coverage")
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
                if not (event or methods["repricing"]):continue
                if i-last.get("union",-100)<15:continue
                last["union"]=i
                price=float(p.iloc[i]); fx=float(fx_close.iloc[i])
                if not np.isfinite(fx) or fx<=0:continue
                past=h[s].iloc[i-60:i+1]
                pivots=past[(past>past.shift(1))&(past>past.shift(-1))].dropna()
                targets=sorted(float(x) for x in pivots if x>price)
                target=targets[0] if targets else price+3*float(atr.iloc[i])
                invalid=float(l[s].iloc[i-5:i+1].min())
                if invalid>=price:continue
                def economics(entry,rate):
                    qty=int(3490*rate/entry)
                    gain=qty*(target*.999-entry)/rate-20
                    risk=qty*(entry-invalid*.999)/rate+20
                    return qty,gain,risk
                qty,gain,risk=economics(price*1.001,fx)
                for model,t,inv in [("pivot",target,invalid),("atr",price+4*float(atr.iloc[i]),price-1.5*float(atr.iloc[i])),("historical",price*(1+float(p.iloc[max(0,i-252):i+1].pct_change(15).dropna().quantile(.8))),price-float(atr.iloc[i])),("hybrid",max(target,price+3*float(atr.iloc[i])),max(invalid,price-1.5*float(atr.iloc[i])))]:
                    if not np.isfinite([t,inv]).all() or inv<=0 or inv>=price or t<=price:continue
                    gain=qty*(t*.999-price*1.001)/fx-20
                    risk=qty*(price*1.001-inv*.999)/fx+20
                    # Past nonoverlapping 15-session paths, normalized by starting close.
                    outcomes=[]; terminal=[]
                    for k in range(i-15,max(-1,i-252),-15):
                        base=float(p.iloc[k])
                        path=p.iloc[k+1:k+16]
                        if len(path)!=15 or path.isna().any() or not np.isfinite(base) or base<=0:continue
                        ret=path/base-1
                        up=np.flatnonzero(ret.to_numpy()>=t/price-1)
                        down=np.flatnonzero(ret.to_numpy()<=inv/price-1)
                        success=len(up)>0 and (len(down)==0 or up[0]<down[0])
                        outcomes.append(int(success))
                        terminal.append(float(ret.iloc[-1]))
                    if len(outcomes)<8:continue
                    probability=(sum(outcomes)+2)/(len(outcomes)+4)
                    rows.append(dict(terminal_ev=qty*price*float(np.mean(terminal))/fx-20,probability=probability,observations=len(outcomes),model=model,s=s,i=i,route="both" if event and methods["repricing"] else "event" if event else "repricing",target=t,invalid=inv,gain=gain,risk=risk,score=gain/risk if risk>0 else -1))
    candidates=pd.DataFrame(rows)
    if candidates.empty:raise RuntimeError("No candidates")
    tr=(h-l).combine(h.sub(c.shift(1)).abs(),np.maximum).combine(l.sub(c.shift(1)).abs(),np.maximum)
    atr_exit=tr.rolling(20,min_periods=20).mean()
    relative={}
    sector_relative={}
    for group,ss in SAMPLE.items():
        for sym in ss:
            peers=[x for x in ss if x!=sym]
            peer5=c[peers].pct_change(5,fill_method=None).median(axis=1)
            relative[sym]=c[sym].pct_change(5,fill_method=None)-peer5
            sector_relative[sym]=peer5-c.SPY.pct_change(5,fill_method=None)
    audit=[]
    for a in candidates[candidates.model=="historical"].itertuples():
        day=a.i+1; sym=a.s
        if day+14>=len(c):continue
        entry=float(o[sym].iloc[day])*1.001;fx=float(fx_entry.iloc[day])
        if not np.isfinite([entry,fx]).all() or min(entry,fx)<=0:continue
        for budget in (2500,3500,4500,5500):
            qty=int((budget-10)*fx/entry)
            gain=qty*(a.target*.999-entry)/fx-20
            risk=qty*(entry-a.invalid*.999)/fx+20
            if qty<1:continue
            reason="accepted"
            if entry<=a.invalid or risk<=0:reason="invalid"
            elif gain<150:reason="potential"
            elif gain/risk<2:reason="risk_reward"
            for hh in (5,10,15):
                path=c[sym].iloc[day:day+hh];rates=fx_close.iloc[day:day+hh]
                if path.count()!=hh or rates.count()!=hh:continue
                pnl=qty*(path*.999/rates-entry/fx)-20
                audit.append(dict(budget=budget,ticker=sym,date=str(c.index[a.i].date()),year=c.index[a.i].year,horizon=hh,reason=reason,route=a.route,gain=gain,risk=risk,net=float(pnl.iloc[-1]),mfe=float(pnl.max()),mae=float(pnl.min())))
    df=pd.DataFrame(audit)
    summary=[]
    for (budget,year,hh,reason),g in df.groupby(["budget","year","horizon","reason"]):
        summary.append(dict(budget=int(budget),year=int(year),horizon=int(hh),reason=reason,n=len(g),mean=float(g.net.mean()),median=float(g.net.median()),wins150=int((g.net>=150).sum()),hit150=int((g.mfe>=150).sum()),mean_mae=float(g.mae.mean())))
    df.to_csv("reports/dipsaus_size_audit.csv",index=False)
    report=dict(summary=summary,coverage=coverage,scope="Counterfactual size sensitivity of all historical-model candidates at EUR2500/3500/4500/5500; open-only gate for all budgets, not directly comparable to previous dual gate. No risk budget cap or portfolio constraints. Same entry and cost proxy, fixed horizons, no portfolio constraints. Reasons mutually exclusive in order invalid, potential, risk reward. Positive outcomes are not evidence of ex ante eligibility. No deployment.")
    Path("reports/dipsaus_size_audit.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__":main()
