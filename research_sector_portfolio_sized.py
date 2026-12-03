import json, math, statistics
from pathlib import Path
import yfinance as yf
from research_sector_accumulation import screen_stock, adaptive_screen, alternative_setups

def main():
    origin=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    cutoff=origin["session"]
    from research_sector_stock_observation import SAMPLE
    selected={r["symbol"] for r in origin["rows"]}
    origin["rows"]=[{"symbol":s,"sector_proxy":sector} for sector,symbols in SAMPLE.items() for s in symbols if s not in selected]
    def load(symbol):
        f=yf.Ticker(symbol).history(period="2y",interval="1d",auto_adjust=True)
        return {i.date().isoformat():{"date":i.date().isoformat(),"close":float(r.Close),"volume":float(r.Volume),"open":float(r.Open)} for i,r in f.iterrows() if i.date().isoformat()<=cutoff and all(math.isfinite(float(v)) and float(v)>0 for v in (r.Close,r.Volume,r.Open))}
    market=load("SPY")
    sectors={s:load(s) for s in sorted({r["sector_proxy"] for r in origin["rows"]})}
    results=[]; errors={}
    f=yf.Ticker("EURUSD=X").history(period="2y",interval="1d",auto_adjust=False)
    fx={i.date().isoformat():{"close":float(r.Close)} for i,r in f.iterrows() if math.isfinite(float(r.Close)) and float(r.Close)>0}
    for item in origin["rows"]:
        symbol=item["symbol"]
        try:
            stock=load(symbol); sector=sectors[item["sector_proxy"]]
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
                if not flags["adaptive"]: continue
                typical=adaptive["median_abs_daily_move_pct"]/100
                highs=[rows[j]["close"] for j in range(2,len(rows)-2) if rows[j]["close"]==max(x["close"] for x in rows[j-2:j+3])]
                lows=[rows[j]["close"] for j in range(2,len(rows)-2) if rows[j]["close"]==min(x["close"] for x in rows[j-2:j+3])]
                target=min((v for v in highs if v>entry),default=None)
                invalidation=next((v for v in reversed(lows) if v<entry),None)
                rate=fx.get(dates[i],{}).get("close")
                from research_sector_financial_preview import preview
                p=preview(entry,target,invalidation,rate,20,3500) if target and invalidation and rate else {}
                for strategy in ("fixed15",):
                    h=15
                    triggered=False
                    if strategy!="fixed15":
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
                    exit_price=stock[future[h-1]]["open"] if triggered else stock[future[14]]["close"]
                    results.append({"symbol":symbol,"strategy":strategy,"signal":dates[i],"entry_session":future[0],"exit_session":future[h-1],"days":h,"entry_price":entry,"fx":rate,"marks":{d:stock[d]["close"] for d in future},"exit_price":exit_price,"market_regime":regime,"sector":item["sector_proxy"],"relative_acceleration":100*((rows[-1]["close"]/rows[-6]["close"]-1)-(rows[-6]["close"]/rows[-11]["close"]-1)-(mc[-1]/mc[-6]-1)+(mc[-6]/mc[-11]-1)),"typical_move":typical,"sector_rotation":rotation,"financial":p,"adverse_close_pct":min([0]+[100*(stock[d]["close"]/entry-1) for d in future[:h-1]]+[100*(exit_price/entry-1)]),"net_pct":100*(exit_price/entry-1)-.6})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for period in ("2024-2025","2026"):
        cohort=[r for r in results if (r["signal"]<"2026-01-01")== (period=="2024-2025")]
        for label in ("all","market_up","baseline","relaxed","relative_rank","diversified_rank","risk100","risk150","risk250"):
            cash=50000.; active=[]; trades=[]; skipped=0; peak=50000.; drawdown=0.
            for day in sorted({d for r in cohort for d in r["marks"]}):
                # Closing exits are credited after opening entries.
                candidates=[r for r in cohort if r["entry_session"]==day]
                candidates.sort(key=lambda r:(-r["relative_acceleration"]/max(.1,100*r["typical_move"]),r["symbol"]) if label in ("relative_rank","diversified_rank") else (-r["financial"].get("net_rr",0),r["symbol"]))
                for r in candidates:
                    p=r["financial"]
                    if label in ("market_up","relaxed") and r["market_regime"]!="market_up": continue
                    if label in ("baseline","relaxed") and not (p.get("net_profit_eur",-1)>=(150 if label=="baseline" else 75) and p.get("net_rr",-1)>=(2 if label=="baseline" else 1.25)): continue
                    if len(active)>=6 or cash<3500 or any(a["symbol"]==r["symbol"] for a in active): skipped+=1;continue
                    if label=="diversified_rank" and sum(a["sector"]==r["sector"] for a in active)>=2: skipped+=1;continue
                    rate=r["fx"]
                    if not rate: continue
                    budget=3500
                    if label.startswith("risk"):
                        cap=float(label[4:])
                        # Volatility-based risk proxy, not a guaranteed maximum loss.
                        loss_fraction=max(.03,3*r["typical_move"])
                        budget=min(7500,max(0,(cap-20)/loss_fraction),cash)
                    shares=math.floor((budget-10)*rate/r["entry_price"])
                    if shares<1: continue
                    cost=shares*r["entry_price"]/rate+10
                    cash-=cost;active.append(dict(r,shares=shares,cost=cost))
                for r in list(active):
                    if r["exit_session"]==day:
                        rate=fx.get(day,{}).get("close") or r["fx"]
                        proceeds=r["shares"]*r["exit_price"]/rate-10
                        pnl=proceeds-r["cost"]
                        cash+=proceeds;active.remove(r);trades.append(pnl)
                book=cash+sum(r["shares"]*r["marks"][day]/(fx.get(day,{}).get("close") or r["fx"])-10 for r in active)
                peak=max(peak,book);drawdown=max(drawdown,(peak-book)/peak)
            summary.append({"period":period,"policy":label,"trades":len(trades),"capacity_skips":skipped,"net_pnl_eur":sum(trades),"ending_cash_eur":cash,"daily_mark_drawdown_pct":100*drawdown})
    report={"scope":"portfolio pilot, whole shares, EUR20 assumed roundtrip, prior-session FX entry proxy and exit-day FX close, daily close marks, adjusted stock prices","summary":summary,"errors":errors}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_portfolio_sized.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
