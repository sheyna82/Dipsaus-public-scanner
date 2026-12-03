import json, math, statistics
from pathlib import Path
import yfinance as yf
from research_sector_accumulation import screen_stock, adaptive_screen, alternative_setups

def main():
    origin=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    cutoff=origin["session"]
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
                for strategy,flag in flags.items():
                    if flag:
                        results.append({"symbol":symbol,"strategy":strategy,"signal":dates[i],"entry_session":future[0],"returns_pct":{str(h):100*(stock[future[h-1]]["close"]/entry-1)-0.6 for h in (5,10,15)}})
        except Exception as e: errors[symbol]=str(e)
    summary=[]
    for strategy in ("fixed","adaptive","consolidation","trend"):
        for h in ("5","10","15"):
            values=[r["returns_pct"][h] for r in results if r["strategy"]==strategy]
            summary.append({"strategy":strategy,"horizon":h,"n":len(values),"mean_net_pct":statistics.mean(values) if values else None,"median_net_pct":statistics.median(values) if values else None,"positive_fraction":sum(v>0 for v in values)/len(values) if values else None})
    report={"scope":"exploratory retrospective selected cohort; overlapping signals; survivorship and selection bias; adjusted prices; assumed 0.6 percentage point cost; no portfolio or stop simulation","cutoff":cutoff,"summary":summary,"errors":errors,"rows":results}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_forward_outcomes.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},allow_nan=False))
if __name__=="__main__": main()
