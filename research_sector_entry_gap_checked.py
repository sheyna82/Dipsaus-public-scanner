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
    for item in origin["rows"]:
        symbol=item["symbol"]
        try:
            stock=load(symbol); sector=sectors[item["sector_proxy"]]
            if len(stock)<100: raise ValueError("insufficient stock history")
            dates=sorted(market)
            if len(dates)<100: raise ValueError("coverage")
            for i in range(60,len(dates)-20):
                window=dates[i-60:i+1]
                future=dates[i+1:i+21]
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
                flags={"direct":True}
                for delay in range(1,6):
                    d=future[delay-1]
                    previous=dates[i+delay-1]
                    if stock[d]["close"]>stock[previous]["close"] and stock[d]["close"]>rows[-1]["close"]:
                        flags["confirmed"]=True
                        break
                adaptive_delay=None
                typical=adaptive["median_abs_daily_move_pct"]/100
                for j in range(1,6):
                    d=future[j-1]
                    previous=dates[i+j-1]
                    close=stock[d]["close"]
                    if close>stock[previous]["close"] and close<=rows[-1]["close"]*(1+typical):
                        adaptive_delay=j
                        flags["price_sensitive"]=True
                        break
                for strategy,flag in flags.items():
                    if flag:
                        f=future[delay:delay+15] if strategy=="confirmed" else (future[adaptive_delay:adaptive_delay+15] if strategy=="price_sensitive" else future[:15])
                        entry=stock[f[0]]["open"]
                        if strategy=="price_sensitive" and entry>rows[-1]["close"]*(1+typical): continue
                        results.append({"symbol":symbol,"strategy":strategy,"regime":regime,"rotation":rotation,"signal":dates[i],"entry_session":f[0],"exit_session":future[-1],"benchmark_pct":{str(h):100*(market[f[h-1]]["close"]/market[f[0]]["open"]-1)-0.6 for h in (5,10,15)},"returns_pct":{str(h):100*(stock[f[h-1]]["close"]/entry-1)-0.6 for h in (5,10,15)}})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for strategy in ("direct","confirmed","price_sensitive"):
        for h in ("5","10","15"):
            values=[r["returns_pct"][h] for r in results if r["strategy"]==strategy]
            summary.append({"strategy":strategy,"horizon":h,"n":len(values),"mean_net_pct":statistics.mean(values) if values else None,"median_net_pct":statistics.median(values) if values else None,"positive_fraction":sum(v>0 for v in values)/len(values) if values else None})
    independent=[]
    for strategy in ("direct","confirmed","price_sensitive"):
        last={}
        for r in sorted((r for r in results if r["strategy"]==strategy),key=lambda r:r["signal"]):
            if r["signal"]<=last.get(r["symbol"],""): continue
            independent.append(r)
            last[r["symbol"]]=r["exit_session"]
    comparisons=[]
    for strategy in ("direct","confirmed","price_sensitive"):
        for period in ("2024-2025","2026"):
            selected=[r for r in independent if r["strategy"]==strategy and (r["signal"]<"2026-01-01")== (period=="2024-2025")]
            for h in ("5","10","15"):
                v=[r["returns_pct"][h] for r in selected]
                excess=[r["returns_pct"][h]-r["benchmark_pct"][h] for r in selected]
                comparisons.append({"strategy":strategy,"period":period,"horizon":h,"n":len(v),"mean_net_pct":statistics.mean(v) if v else None,"mean_excess_vs_spy_pct":statistics.mean(excess) if excess else None})
    regime_summary=[]
    for strategy in ("direct","confirmed","price_sensitive"):
        for period in ("2024-2025","2026"):
            for regime in ("market_up","market_down"):
                for rotation in ("sector_leading","sector_lagging"):
                    selected=[r for r in independent if r["strategy"]==strategy and r["regime"]==regime and r["rotation"]==rotation and (r["signal"]<"2026-01-01")== (period=="2024-2025")]
                    v=[r["returns_pct"]["15"] for r in selected]
                    e=[r["returns_pct"]["15"]-r["benchmark_pct"]["15"] for r in selected]
                    regime_summary.append({"strategy":strategy,"period":period,"regime":regime,"rotation":rotation,"n":len(v),"mean_net_pct":statistics.mean(v) if v else None,"mean_excess_pct":statistics.mean(e) if e else None})
    paired=[]
    direct={(r["symbol"],r["signal"]):r for r in results if r["strategy"]=="direct"}
    confirmed={(r["symbol"],r["signal"]):r for r in results if r["strategy"]=="confirmed"}
    for period in ("2024-2025","2026"):
        keys=[(r["symbol"],r["signal"]) for r in independent if r["strategy"]=="direct" and (r["signal"]<"2026-01-01")== (period=="2024-2025")]
        for h in ("5","10","15"):
            a=[direct[k]["returns_pct"][h] for k in keys]
            b=[confirmed[k]["returns_pct"][h] if k in confirmed else 0 for k in keys]
            missed=[direct[k]["returns_pct"][h] for k in keys if k not in confirmed]
            paired.append({"period":period,"horizon":h,"opportunities":len(keys),"confirmed":sum(k in confirmed for k in keys),"direct_mean_pct":statistics.mean(a) if a else None,"wait_mean_per_opportunity_pct":statistics.mean(b) if b else None,"missed_profitable":sum(v>0 for v in missed),"avoided_losses":sum(v<0 for v in missed)})
    sensitive={(r["symbol"],r["signal"]):r for r in results if r["strategy"]=="price_sensitive"}
    sensitivity=[]
    for period in ("2024-2025","2026"):
        keys=[(r["symbol"],r["signal"]) for r in independent if r["strategy"]=="direct" and (r["signal"]<"2026-01-01")== (period=="2024-2025")]
        for h in ("5","10","15"):
            v=[sensitive[k]["returns_pct"][h] if k in sensitive else 0 for k in keys]
            sensitivity.append({"period":period,"horizon":h,"opportunities":len(keys),"entered":sum(k in sensitive for k in keys),"mean_per_opportunity_pct":statistics.mean(v) if v else None})
    report={"price_sensitive_comparison":sensitivity,"paired_opportunities":paired,"regime_summary":regime_summary,"nonoverlapping_comparisons":comparisons,"scope":"exploratory retrospective broader cohort excluding original 14; overlapping signals; survivorship and selection bias; adjusted prices; assumed 0.6 percentage point cost; no portfolio or stop simulation","cutoff":cutoff,"summary":summary,"errors":errors,"rows":results}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_entry_gap_checked.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},allow_nan=False))
if __name__=="__main__": main()
