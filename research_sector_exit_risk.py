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
                for strategy in ("fixed15","loss_only","target_only","wide_loss","trailing_exit"):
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
                    results.append({"symbol":symbol,"strategy":strategy,"signal":dates[i],"entry_session":future[0],"exit_session":future[h-1],"days":h,"adverse_close_pct":min([0]+[100*(stock[d]["close"]/entry-1) for d in future[:h-1]]+[100*(exit_price/entry-1)]),"net_pct":100*(exit_price/entry-1)-.6})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for period in ("2024-2025","2026"):
        direct=sorted([r for r in results if r["strategy"]=="fixed15" and (r["signal"]<"2026-01-01")== (period=="2024-2025")],key=lambda r:r["signal"])
        last={}; keys=set()
        for r in direct:
            if r["signal"]<=last.get(r["symbol"],""): continue
            keys.add((r["symbol"],r["signal"]));last[r["symbol"]]=r["exit_session"]
        for strategy in ("fixed15","loss_only","target_only","wide_loss","trailing_exit"):
            v=[r for r in results if r["strategy"]==strategy and (r["symbol"],r["signal"]) in keys]
            summary.append({"period":period,"strategy":strategy,"n":len(v),"mean_net_pct":statistics.mean(r["net_pct"] for r in v) if v else None,"mean_days":statistics.mean(r["days"] for r in v) if v else None,"net_pct_per_capital_day":sum(r["net_pct"] for r in v)/sum(r["days"] for r in v) if v else None,"positive_fraction":sum(r["net_pct"]>0 for r in v)/len(v) if v else None,"worst_net_pct":min(r["net_pct"] for r in v) if v else None,"mean_winner_pct":statistics.mean([r["net_pct"] for r in v if r["net_pct"]>0]) if any(r["net_pct"]>0 for r in v) else None,"mean_loser_pct":statistics.mean([r["net_pct"] for r in v if r["net_pct"]<0]) if any(r["net_pct"]<0 for r in v) else None,"worst_decile_mean_pct":statistics.mean(sorted(r["net_pct"] for r in v)[:max(1,len(v)//10)]) if v else None,"mean_adverse_close_pct":statistics.mean(r["adverse_close_pct"] for r in v) if v else None})
    report={"scope":"exploratory matched daily-close exit signals, next open execution, assumed 0.6% costs, no automated orders","summary":summary,"errors":errors,"rows":results}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_exit_risk.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},allow_nan=False))
if __name__=="__main__": main()
