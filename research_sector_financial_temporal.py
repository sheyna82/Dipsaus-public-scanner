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
                    results.append({"symbol":symbol,"strategy":strategy,"signal":dates[i],"entry_session":future[0],"exit_session":future[h-1],"days":h,"market_regime":regime,"sector_rotation":rotation,"financial":p,"adverse_close_pct":min([0]+[100*(stock[d]["close"]/entry-1) for d in future[:h-1]]+[100*(exit_price/entry-1)]),"net_pct":100*(exit_price/entry-1)-.6})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for period in ("2024-2025","2026"):
        last={}; cohort=[]
        for r in sorted(results,key=lambda r:r["signal"]):
            if (r["signal"]<"2026-01-01")!=(period=="2024-2025"): continue
            if r["signal"]<=last.get(r["symbol"],""): continue
            cohort.append(r);last[r["symbol"]]=r["exit_session"]
        for label in ("all","market_up","financial","combined"):
            v=[r for r in cohort if (label not in ("market_up","combined") or r["market_regime"]=="market_up") and (label not in ("financial","combined") or r["financial"].get("status")=="PRELIMINARY_BROKER_CHECK_REQUIRED")]
            summary.append({"period":period,"filter":label,"opportunities":len(cohort),"selected":len(v),"mean_net_pct":statistics.mean(r["net_pct"] for r in v) if v else None,"mean_per_opportunity_pct":sum(r["net_pct"] for r in v)/len(cohort) if cohort else None})
        for profit in (75,100,125,150,200):
            for rr in (1.25,1.5,2,2.5,3):
                for up in (False,True):
                    v=[r for r in cohort if (not up or r["market_regime"]=="market_up") and r["financial"].get("net_profit_eur",-1)>=profit and r["financial"].get("net_rr",-1)>=rr]
                    summary.append({"period":period,"profit_floor":profit,"rr_floor":rr,"market_up_only":up,"opportunities":len(cohort),"selected":len(v),"mean_net_pct":statistics.mean(r["net_pct"] for r in v) if v else None,"mean_per_opportunity_pct":sum(r["net_pct"] for r in v)/len(cohort) if cohort else None})
    development=[r for r in summary if r.get("profit_floor") and r["period"]=="2024-2025" and r["selected"]>=20]
    chosen=max(development,key=lambda r:r["mean_per_opportunity_pct"]) if development else None
    evaluation=next((r for r in summary if chosen and r["period"]=="2026" and all(r.get(k)==chosen[k] for k in ("profit_floor","rr_floor","market_up_only"))),None)
    report={"development_choice":chosen,"later_period_check":evaluation,"scope":"historical adjusted close pivots, prior session FX, assumed EUR20 financial screen and 0.6% outcome costs; exploratory only","summary":summary,"errors":errors}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_financial_temporal.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
