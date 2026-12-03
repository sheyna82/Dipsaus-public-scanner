import json, math, statistics, hashlib
from pathlib import Path
import yfinance as yf
from research_sector_accumulation import screen_stock, adaptive_screen, alternative_setups

def main():
    origin=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    cutoff=origin["session"]
    from research_sector_stock_observation import SAMPLE
    selected={r["symbol"] for r in origin["rows"]}
    origin["rows"]=[{"symbol":s,"sector_proxy":sector} for sector,symbols in SAMPLE.items() for s in symbols ]
    def load(symbol):
        f=yf.Ticker(symbol).history(start="2024-01-01",end="2026-12-03",interval="1d",auto_adjust=True)
        return {i.date().isoformat():{"date":i.date().isoformat(),"close":float(r.Close),"volume":float(r.Volume),"open":float(r.Open)} for i,r in f.iterrows() if i.date().isoformat()<=cutoff and all(math.isfinite(float(v)) and float(v)>0 for v in (r.Close,r.Volume,r.Open))}
    market=load("SPY")
    sectors={s:load(s) for s in sorted({r["sector_proxy"] for r in origin["rows"]})}
    results=[]; errors={}; histories={}
    f=yf.Ticker("EURUSD=X").history(start="2024-01-01",end="2026-12-03",interval="1d",auto_adjust=False)
    fx={i.date().isoformat():{"close":float(r.Close)} for i,r in f.iterrows() if math.isfinite(float(r.Close)) and float(r.Close)>0}
    for item in origin["rows"]:
        symbol=item["symbol"]
        try:
            stock=load(symbol); histories[symbol]=stock; sector=sectors[item["sector_proxy"]]
            if len(stock)<100: raise ValueError("insufficient stock history")
            dates=sorted(market)
            if len(dates)<100: raise ValueError("coverage")
            for i in range(60,len(dates)-15):
                window=dates[i-60:i+1]
                future=dates[i+1:i+16]
                if not all(d in stock and d in sector for d in window) or not all(d in stock for d in future): continue
                rows=[stock[d] for d in window]
                base=screen_stock(rows,[sector[d] for d in window],[market[d] for d in window],dates[i])
                adaptive=adaptive_screen(rows,base); alt=alternative_setups(rows,base)
                flags={"fixed":base["status"]=="ACCUMULATION_PROXY_WATCH","adaptive":adaptive["status"]=="ADAPTIVE_WATCH","consolidation":alt.get("consolidation_watch"),"trend":alt.get("trend_pullback_watch")}
                entry=stock[future[0]]["open"]
                mc=[market[d]["close"] for d in window]
                sc=[sector[d]["close"] for d in window]
                regime="market_up" if mc[-1]>statistics.mean(mc[-50:]) else "market_down"
                rotation="sector_leading" if sc[-1]/sc[-21]>mc[-1]/mc[-21] else "sector_lagging"
                af=adaptive.get("flags",{})
                if not af.get("liquid"): continue
                c=[r["close"] for r in rows]
                def rel(a,b,n,offset=0):
                    return (a[-1-offset]/a[-1-offset-n])/(b[-1-offset]/b[-1-offset-n])-1
                accel=all(rel(c,b,5)>rel(c,b,5,5) for b in (mc,sc))
                strength=all(rel(c,b,20)>0 for b in (mc,sc))
                recovery=af.get("prior_pullback") and af.get("early_rebound")
                pressure=af.get("positive_pressure")
                methods={"adaptive":flags["adaptive"],"strength":strength,"acceleration":accel,"recovery":recovery,"pressure":pressure,"recovery_pressure":recovery and pressure,"recovery_acceleration":recovery and accel,"combined":recovery and pressure and accel}
                def rotation_score(n):
                    return rel(sc,mc,n)-rel(sc,mc,n,n)
                v=[r["volume"] for r in rows]
                rotation_early=sum(rotation_score(n)>0 for n in (1,2,3,5,10))>=3
                volume_early=sum(statistics.mean(v[-n:])>1.2*statistics.mean(v[-n-20:-n]) for n in (1,2,3,5,10))>=3
                limited=0<=c[-1]/c[-6]-1<=.03
                methods.update({"rotation_early":rotation_early,"volume_early":volume_early,"accumulation_early":volume_early and limited and pressure,"combined_early":rotation_early and volume_early and limited and accel})
                if not any(methods.values()): continue
                typical=adaptive["median_abs_daily_move_pct"]/100
                highs=[rows[j]["close"] for j in range(2,len(rows)-2) if rows[j]["close"]==max(x["close"] for x in rows[j-2:j+3])]
                lows=[rows[j]["close"] for j in range(2,len(rows)-2) if rows[j]["close"]==min(x["close"] for x in rows[j-2:j+3])]
                target=min((v for v in highs if v>entry),default=None)
                invalidation=next((v for v in reversed(lows) if v<entry),None)
                rate=fx.get(dates[i],{}).get("close")
                from research_sector_financial_preview import preview
                p=preview(entry,target,invalidation,rate,20,3500) if target and invalidation and rate else {}
                for strategy in ("fixed5","fixed10","fixed15"):
                    h=int(strategy[5:])
                    triggered=False
                    if not strategy.startswith("fixed"):
                        peak=0.0
                        for k in range(1,15):
                            move=stock[future[k-1]]["close"]/entry-1
                            peak=max(peak,move)
                            target=max(.025,3*typical)
                            loss=max(.015,1.5*typical)
                            take=(strategy=="target_only" and move>=target) or (strategy=="trailing_exit" and peak>=target and peak-move>=max(.01,typical))
                            if strategy=="wide_loss": loss=max(.03,3*typical)
                            if take or (strategy!="target_only" and move<=-loss):
                                h=k+1
                                triggered=True
                                break
                    exit_price=stock[future[h-1]]["open"] if triggered else stock[future[h-1]]["close"]
                    past=[stock[d] for d in sorted(stock) if d<=dates[i]][-252:]
                    samples=[(max(x["close"] for x in past[j:j+h])/past[j]["open"]-1, min(x["close"] for x in past[j:j+h])/past[j]["open"]-1, past[j+h-1]["close"]/past[j]["open"]-1) for j in range(0,len(past)-h+1,h)]
                    if len(samples)<8: continue
                    up=statistics.median(x[0] for x in samples); down=max(.005,-statistics.median(x[1] for x in samples)); expected=statistics.mean(x[2] for x in samples)
                    results.append({"historical_up":up,"historical_down":down,"expected":expected,"methods":methods,"symbol":symbol,"strategy":strategy,"signal":dates[i],"entry_session":future[0],"exit_session":future[h-1],"days":h,"entry_price":entry,"fx":rate,"marks":{d:stock[d]["close"] for d in future[:h]},"exit_price":exit_price,"market_regime":regime,"sector":item["sector_proxy"],"relative_acceleration":100*((rows[-1]["close"]/rows[-6]["close"]-1)-(rows[-6]["close"]/rows[-11]["close"]-1)-(mc[-1]/mc[-6]-1)+(mc[-6]/mc[-11]-1)),"typical_move":typical,"sector_rotation":rotation,"financial":p,"returns":{window[k]:rows[k]["close"]/rows[k-1]["close"]-1 for k in range(1,len(window))},"target":target,"invalidation":invalidation,"adverse_close_pct":min([0]+[100*(stock[d]["close"]/entry-1) for d in future[:h-1]]+[100*(exit_price/entry-1)]),"net_pct":100*(exit_price/entry-1)-.6})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for period in ("2024-2025","2026"):
        cohort=[r for r in results if (r["signal"]<"2026-01-01")== (period=="2024-2025")]
        for horizon in (5,10,15):
          for model in ("support",):
            for policy in ("pressure_150_200","rotation_early_150_200","volume_early_150_200","accumulation_early_150_200","combined_early_150_200"):
              cap=0
              corr_skips=0
              cash=50000.; active=[]; trades=[]; peak=cash; dd=0.; capital_days=0.; skips=0
              for day in sorted({d for r in cohort for d in r["marks"]}):
                  candidates=[]
                  for r in cohort:
                      method=policy.rsplit("_",2)[0]
                      if r["days"]!=horizon or r["entry_session"]!=day or not r["methods"][method]: continue
                      if "_up" in policy and r["market_regime"]!="market_up": continue
                      if "_down" in policy and r["market_regime"]!="market_down": continue
                      if "_leading" in policy and r["sector_rotation"]!="sector_leading": continue
                      if "_lagging" in policy and r["sector_rotation"]!="sector_lagging": continue
                      rate=r["fx"]; target=r["target"]; invalidation=r["invalidation"]
                      if not rate: continue
                      if model=="volatility": target=r["entry_price"]*(1+2*r["typical_move"]*math.sqrt(horizon)); invalidation=r["entry_price"]*(1-r["typical_move"]*math.sqrt(horizon))
                      if model.startswith("historical"): target=r["entry_price"]*(1+r["historical_up"]); invalidation=r["entry_price"]*(1-r["historical_down"])
                      if not target or not invalidation: continue
                      loss=max(.03,3*r["typical_move"],1-invalidation/r["entry_price"])
                      budget=3500 if model!="historical_size" else min(5000,max(1500,130/loss))
                      if "hybrid" in policy:
                          budget=min(5000,max(1500,130/loss))
                      shares=math.floor((budget-10)*rate/r["entry_price"])
                      if shares<1: continue
                      profit=shares*(target-r["entry_price"])/rate-20
                      risk=shares*(r["entry_price"]-invalidation)/rate+20
                      if profit<int(policy.split("_")[-2]) or risk<=0 or profit/risk<int(policy.split("_")[-1])/100: continue
                      candidates.append((r["expected"]*shares*r["entry_price"]/rate-20 if model=="historical_ev" else profit/risk,r,shares))
                  for rr,r,shares in sorted(candidates,key=lambda x:(-x[0],x[1]["symbol"])):
                      if len(active)>=6 or any(a["symbol"]==r["symbol"] for a in active): skips+=1; continue
                      if policy.endswith("corr60"):
                          threshold=int(policy[-2:])/100
                          blocked=False; correlations=[]
                          for a in active:
                              common=sorted(d for d in market if d<day)[-61:]
                              pairs=[(u,v) for u,v in zip(common,common[1:]) if all(d in histories[s] for s in (r["symbol"],a["symbol"]) for d in (u,v))]
                              if policy=="down70": pairs=[(u,v) for u,v in pairs if market[v]["close"]<market[u]["close"]]
                              common=pairs
                              if len(common)<20: continue
                              x=[histories[r["symbol"]][v]["close"]/histories[r["symbol"]][u]["close"]-1 for u,v in common]; y=[histories[a["symbol"]][v]["close"]/histories[a["symbol"]][u]["close"]-1 for u,v in common]
                              if statistics.stdev(x)>0 and statistics.stdev(y)>0:
                                  c=statistics.correlation(x,y); correlations.append((c,a["cost"]))
                                  if policy!="portfolio70" and c>=threshold: blocked=True; break
                          if policy=="portfolio70" and correlations:
                              blocked=sum(c*w for c,w in correlations)/sum(w for c,w in correlations)>=threshold
                          if blocked: corr_skips+=1; continue
                      cost=shares*r["entry_price"]/r["fx"]+10
                      if cost>cash: skips+=1; continue
                      cash-=cost; active.append(dict(r,shares=shares,cost=cost))
                  capital_days+=sum(r["cost"] for r in active)
                  for r in list(active):
                      if r["exit_session"]==day:
                          proceeds=r["shares"]*r["exit_price"]/(fx.get(day,{}).get("close") or r["fx"])-10
                          cash+=proceeds; trades.append(proceeds-r["cost"]); active.remove(r)
                  book=cash+sum(r["shares"]*r["marks"][day]/(fx.get(day,{}).get("close") or r["fx"])-10 for r in active)
                  peak=max(peak,book); dd=max(dd,(peak-book)/peak)
              assert not active
              summary.append(dict(period=period,policy=policy,horizon=horizon,model=model,correlation_skips=corr_skips,trades=len(trades),net_pnl_eur=sum(trades),drawdown_pct=100*dd,capital_days=capital_days,return_per_capital_day_bps=10000*sum(trades)/capital_days if capital_days else None,capacity_skips=skips,worst_trade=min(trades) if trades else None,win_count=sum(t>0 for t in trades),loss_count=sum(t<0 for t in trades),target150_count=sum(t>=150 for t in trades),median_trade=statistics.median(trades) if trades else None,mean_win=statistics.mean(t for t in trades if t>0) if any(t>0 for t in trades) else None,mean_loss=statistics.mean(t for t in trades if t<0) if any(t<0 for t in trades) else None))
    report=dict(summary=summary,errors=errors,source_hash=hashlib.sha256(json.dumps([histories,market,sectors,fx],sort_keys=True).encode()).hexdigest(),scope="Exploratory daily proxy comparison, 5/10/15 sessions, strict financial gates, next-open ranking and fill proxy, no true orderflow or breadth; not a validated lead-time test")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/multiday_rotation.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
