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
    group_of={sym:group for group,ss in SAMPLE.items() for sym in ss}
    def quantity(a,entry,fx,policy,idx):
        budget=3500
        if policy!="historical":
            per=(entry-a.invalid*.999)/fx
            if policy=="historical_vol":per=max(per,2*float(atr_exit[a.s].iloc[idx])/fx)
            if not np.isfinite(per) or per<=0:return 0
            return max(0,min(int(5490*fx/entry),int(130/per)))
        return int((budget-10)*fx/entry)
    summary=[]
    for period in ("2024-2025","2026"):
        start=next(i for i,d in enumerate(c.index) if d.year==(2024 if period=="2024-2025" else 2026))
        end=next((i for i,d in enumerate(c.index) if d.year==2026),len(c)) if period=="2024-2025" else len(c)
        for horizon in (15,):
            for policy in ("historical","historical_risk","historical_vol","historical_concentration"):
                cash=50000.; active=[]; equity=[]; profits=[]; rejected=0; capacity=0; hits=0; eligible=0; deployed=[]; risk_used=[]; sizes=[]
                for day in range(start,end):
                    rate=float(fx_close.iloc[day])
                    if not np.isfinite(rate) or rate<=0:raise RuntimeError("Missing valuation FX")
                    for pos in active[:]:
                        if pos["pending"]:
                            px=float(o[pos["s"]].iloc[day]); fr=float(fx_entry.iloc[day])
                            if not np.isfinite([px,fr]).all() or min(px,fr)<=0:raise RuntimeError("Missing exit open")
                            proceeds=pos["qty"]*px*.999/fr-10
                            cash+=proceeds;profits.append(proceeds-pos["cost"]);active.remove(pos)
                    if day+horizon<=end and day>=start+1:
                        batch=candidates[(candidates.i==day-1)&(candidates.model==policy.split("_")[0])].sort_values(["score","s"],ascending=[False,True])
                        if policy.endswith("_terminal"):
                            batch=batch.sort_values(["terminal_ev","s"],ascending=[False,True])
                        if policy.endswith(("_prob","_rank")):
                            batch=batch.assign(ev=batch.probability*batch.gain-(1-batch.probability)*batch.risk).sort_values(["ev","s"],ascending=[False,True])
                        for a in batch.itertuples():
                            if policy.endswith("_prob") and a.probability*a.gain-(1-a.probability)*a.risk<=0:continue
                            signal_entry=float(c[a.s].iloc[day-1])*1.001
                            signal_fx=float(fx_close.iloc[day-1])
                            q=quantity(a,signal_entry,signal_fx,policy,day-1)
                            sg=q*(a.target*.999-signal_entry)/signal_fx-20
                            sr=q*(signal_entry-a.invalid*.999)/signal_fx+20
                            if q<1 or sg<150 or sr<=0 or sg/sr<2:rejected+=1;continue
                            eligible+=1
                            if len(active)>=6 or any(x["s"]==a.s for x in active):capacity+=1;continue
                            entry=float(o[a.s].iloc[day])*1.001; fx=float(fx_entry.iloc[day])
                            if not np.isfinite([entry,fx]).all() or min(entry,fx)<=0:continue
                            qty=quantity(a,entry,fx,policy,day-1)
                            gain=qty*(a.target*.999-entry)/fx-20
                            risk=qty*(entry-a.invalid*.999)/fx+20
                            if (entry<=a.invalid or gain<150 or risk<=0 or gain/risk<2):rejected+=1;continue
                            cost=qty*entry/fx+10
                            if qty<1 or cost>cash:continue
                            if policy=="historical_concentration":
                                if sum(group_of.get(x["s"])==group_of.get(a.s) for x in active)>=2:capacity+=1;continue
                                if sum(x["risk"] for x in active)+risk>600:capacity+=1;continue
                            sizes.append(cost)
                            cash-=cost;active.append(dict(risk=risk,s=a.s,qty=qty,cost=cost,exit=day+horizon-1,target=a.target,invalid=a.invalid,pending=False,entry=entry,trail=-np.inf,peak=entry,entered=day))
                    for pos in active[:]:
                        if day==pos["exit"]:
                            proceeds=pos["qty"]*float(c[pos["s"]].iloc[day])*.999/rate-10
                            cash+=proceeds; profits.append(proceeds-pos["cost"]);active.remove(pos)
                    if False:
                        for pos in active:
                            sym=pos["s"];px=float(c[sym].iloc[day]);vol=float(atr_exit[sym].iloc[day])
                            pos["peak"]=max(pos["peak"],float(h[sym].iloc[day]))
                            if np.isfinite(vol):pos["trail"]=max(pos["trail"],pos["peak"]-3*vol)
                            target_hit=px>=pos["target"]
                            invalid_hit=px<=pos["invalid"]
                            structure=day>pos["entered"] and px<float(l[sym].iloc[day-5:day].min()) and float(c[sym].iloc[day-1])<float(c[sym].iloc[day-2])
                            atr_hit=np.isfinite(vol) and px<=pos["entry"]-2*vol
                            chandelier=px<=pos["trail"]
                            weak=day>pos["entered"] and bool((relative[sym].iloc[day-1:day+1]<-.01).all())
                            sector_weak=day>pos["entered"] and bool((sector_relative[sym].iloc[day-1:day+1]<-.01).all())
                            pos["pending"]=bool({"historical_relative":weak,"historical_sector":sector_weak,"historical_relative_structure":weak and structure}[policy])
                    # Mark remaining positions after close.
                    for pos in active:
                        mark=float(c[pos["s"]].iloc[day])
                        if not np.isfinite(mark):raise RuntimeError("Missing active price")
                    deployed.append(sum(x["cost"] for x in active));risk_used.append(sum(x["risk"] for x in active))
                    equity.append(cash+sum(x["qty"]*float(c[x["s"]].iloc[day])*.999/rate-10 for x in active))
                if active:raise RuntimeError("Unclosed positions")
                eq=np.array([50000.]+equity); dd=float((1-eq/np.maximum.accumulate(eq)).max())
                summary.append(dict(period=period,horizon=horizon,policy=policy,trades=len(profits),net=float(sum(profits)),drawdown=dd,wins=sum(x>0 for x in profits),wins150=sum(x>=150 for x in profits),eligible=eligible,rejected=rejected,capacity=capacity,mean_size=float(np.mean(sizes)) if sizes else 0,capital_days=float(sum(deployed)),peak_deployed=float(max(deployed,default=0)),peak_initial_risk=float(max(risk_used,default=0))))
    report=dict(summary=summary,coverage=coverage,scope="Fixed 15-session exits; fixed EUR3500 vs EUR150 modeled initial risk (including EUR20 fees), volatility floor 2 ATR, and risk sizing with max two same-group positions and EUR600 aggregate initial risk. EUR5500 cap, whole shares, signal-close gate and next-open revalidation. Initial risk is not a guaranteed loss cap; no stop orders. Capital-days measured after close, excludes same-day exits. Groups proxy sectors, not measured correlation. Exploratory thresholds, no deployment.")
    Path("reports/dipsaus_risk_sizing.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__":main()
