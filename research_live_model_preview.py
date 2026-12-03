import json, math, statistics as st
from datetime import datetime, timezone
from pathlib import Path
import yfinance as yf
import pandas_market_calendars as cal
from research_sector_stock_observation import SAMPLE
from research_sector_accumulation import screen_stock, adaptive_screen

def main():
    now=datetime.now(timezone.utc)
    schedule=cal.get_calendar("NYSE").schedule(start_date=now.date(),end_date=now.date())
    if schedule.empty or not schedule.iloc[0].market_open <= now < schedule.iloc[0].market_close:
        raise SystemExit("Outside regular NYSE session")
    session=schedule.index[0].date().isoformat()
    symbols=sorted({s for ss in SAMPLE.values() for s in ss}|set(SAMPLE)|{"SPY","EURUSD=X"})
    daily=yf.download(symbols,period="2y",interval="1d",auto_adjust=True,progress=False,threads=True)
    live=yf.download(symbols,period="1d",interval="5m",auto_adjust=True,progress=False,threads=True)
    def history(s):
        f=daily.xs(s,axis=1,level=1).dropna(subset=["Close","Open","Volume"])
        return [dict(date=i.date().isoformat(),close=float(r.Close),open=float(r.Open),volume=float(r.Volume)) for i,r in f.iterrows() if i.date().isoformat()<session and r.Close>0 and r.Open>0]
    def quote(s):
        f=live.xs(s,axis=1,level=1).dropna(subset=["Close"])
        i=f.index[-1]; age=(now-i.to_pydatetime()).total_seconds()/60
        if not 5<=age<=25 or i.to_pydatetime()<schedule.iloc[0].market_open: raise ValueError("stale or incomplete quote")
        return float(f.iloc[-1].Close),i.isoformat()
    market=history("SPY"); mp,mt=quote("SPY"); fx,ft=quote("EURUSD=X")
    rows=[]; errors={}
    for sector,stocks in SAMPLE.items():
        try:
            sh=history(sector); sp,ts=quote(sector)
            if mp<=st.mean(x["close"] for x in market[-50:]): continue
            rotation=(sp/sh[-1]["close"])/(mp/market[-1]["close"])-1
        except Exception as e:
            errors[sector]=str(e); continue
        for s in stocks:
            try:
                hist=history(s); price,t=quote(s)
                maps=[{x["date"]:x for x in a} for a in (hist,sh,market)]
                dates=sorted(set.intersection(*(set(m) for m in maps)))[-61:]
                if len(dates)<61: raise ValueError("insufficient aligned history")
                a,b,c=[[m[d] for d in dates] for m in maps]
                ad=adaptive_screen(a,screen_stock(a,b,c,dates[-1]))
                if not ad.get("flags",{}).get("liquid") or not ad.get("flags",{}).get("positive_pressure"): continue
                typical=ad["median_abs_daily_move_pct"]/100
                shares=math.floor(3490*fx/price)
                if shares<1: continue
                highs=[a[j]["close"] for j in range(2,len(a)-2) if a[j]["close"]==max(x["close"] for x in a[j-2:j+3])]
                lows=[a[j]["close"] for j in range(2,len(a)-2) if a[j]["close"]==min(x["close"] for x in a[j-2:j+3])]
                for h in (5,10,15):
                    past=hist[-252:]
                    samples=[(max(x["close"] for x in past[j:j+h])/past[j]["open"]-1,min(x["close"] for x in past[j:j+h])/past[j]["open"]-1,past[j+h-1]["close"]/past[j]["open"]-1) for j in range(0,len(past)-h+1,h)]
                    if len(samples)<8: continue
                    models={"support":(min((v for v in highs if v>price),default=None),next((v for v in reversed(lows) if v<price),None)),"volatility":(price*(1+2*typical*math.sqrt(h)),price*(1-typical*math.sqrt(h))),"historical":(price*(1+st.median(x[0] for x in samples)),price*(1-max(.005,-st.median(x[1] for x in samples))))}
                    for model,(target,invalid) in models.items():
                        if not target or not invalid or not 0<invalid<price<target: continue
                        profit=shares*(target-price)/fx-20; risk=shares*(price-invalid)/fx+20
                        rows.append(dict(symbol=s,sector=sector,rotation=rotation,price=price,quote_time=t,horizon=h,model=model,target=target,invalidation=invalid,shares=shares,net_potential=profit,risk=risk,rr=profit/risk,original_gate=profit>=150 and profit/risk>=2,experimental_gate=profit>=75 and profit/risk>=1.25,expected_eur=st.mean(x[2] for x in samples)*shares*price/fx-20,historical_target_frequency=sum(x[0]>=target/price-1 for x in samples)/len(samples),sample_count=len(samples)))
            except Exception as e: errors[s]=str(e)
    report=dict(session=session,observed_at=now.isoformat(),market_quote_time=mt,fx_quote_time=ft,rows=rows,errors=errors,scope="Research only; prior completed daily pressure, delayed intraday price proxy, no broker verification or orders; historical target frequency unconditional")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/live_model_preview.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(dict(count=len(rows),original=sum(r["original_gate"] for r in rows),experimental=sum(r["experimental_gate"] for r in rows),errors=errors)))
if __name__=="__main__": main()
