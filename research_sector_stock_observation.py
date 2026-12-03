"""Fixed pilot sample, not market-wide or independently verified sector membership."""
import json
import time
from pathlib import Path
import yfinance as yf
from research_sector_accumulation import screen_stock, adaptive_screen, alternative_setups
SAMPLE={"XLI":["CAT","DE","HON","GE","ETN","UPS","FDX","UNP","CSX","RTX","LMT","NOC","GD","BA","MMM","EMR","PH","ROK","ITW","PCAR"],
"XLC":["META","GOOGL","NFLX","DIS","CMCSA","TMUS","VZ","T","EA","TTWO","CHTR","OMC"],
"XLE":["XOM","CVX","COP","EOG","SLB","HAL","OXY","MPC","VLO","PSX","DVN","FANG","BKR","KMI","WMB"]}
BASELINE_SYMBOLS={s for symbols in SAMPLE.values() for s in symbols}
SAMPLE.update({
"XLK":["NVDA","MSFT","AAPL","AVGO","AMD","CRM","ORCL","ADBE","NOW","MU","AMAT","LRCX"],
"XLF":["JPM","BAC","WFC","C","GS","MS","BLK","SCHW","AXP","V","MA","USB"],
"XLV":["LLY","UNH","JNJ","ABBV","MRK","PFE","AMGN","GILD","TMO","DHR","ISRG","ABT"],
"XLB":["LIN","APD","SHW","FCX","NEM","NUE","STLD","VMC","MLM","DD"],
"XLP":["PG","KO","PEP","COST","WMT","MDLZ","CL","KMB","GIS","KHC"],
"XLY":["AMZN","TSLA","HD","LOW","MCD","SBUX","NKE","BKNG","TJX","GM","F","MAR"],
"XLU":["NEE","DUK","SO","AEP","EXC","SRE","D","XEL","ED","PEG"],
"XLRE":["PLD","AMT","EQIX","WELL","SPG","O","DLR","PSA","AVB","EQR"]})
RETIRED={"EA":{"effective":"2026-08-05","source":"https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2026-545"}}
def main():
    source=json.loads(Path("reports/sector_flow_observation.json").read_text())
    expected=source["expected_session"]
    def fetch(symbol):
        frame=yf.Ticker(symbol).history(period="3mo",interval="1d",auto_adjust=True)
        return [{"date":i.date().isoformat(),"close":float(r.Close),"volume":float(r.Volume)} for i,r in frame.iterrows() if i.date().isoformat()<=expected]
    market=fetch("SPY")
    rows=[]
    for sector,symbols in SAMPLE.items():
        benchmark=fetch(sector)
        for symbol in symbols:
            if symbol in RETIRED and expected>=RETIRED[symbol]["effective"]:
                rows.append({"symbol":symbol,"sector_proxy":sector,"status":"LISTING_RETIRED","listing_evidence":RETIRED[symbol],"trade_ready":False})
                continue
            for attempt in range(2):
                try:
                    data=fetch(symbol)
                    calendar={x["date"] for x in market}
                    extra=[x["date"] for x in data if x["date"] not in calendar]
                    aligned=[x for x in data if x["date"] in calendar]
                    result=screen_stock(aligned,benchmark,market,expected)
                    result["excluded_nonbenchmark_dates"]=extra
                    result["adaptive_discovery"]=adaptive_screen(aligned,result)
                    result["alternative_setups"]=alternative_setups(aligned,result)
                    if result["status"]!="DATA_BLOCKED": break
                    result["diagnostic"]={"stock_bars":len(data),"aligned_bars":len(aligned),"extra_dates":extra,"sector_bars":len(benchmark),"market_bars":len(market),"stock_last":data[-1]["date"] if data else None,"expected":expected,"missing_stock_sessions":sorted(set(x["date"] for x in market[-21:])-set(x["date"] for x in data)),"nonpositive_stock_volume_sessions":[x["date"] for x in data[-21:] if x["volume"]<=0]}
                except Exception as exc: result={"status":"DATA_BLOCKED","error":type(exc).__name__}
                if attempt==0: time.sleep(2)
            rows.append({"symbol":symbol,"sector_proxy":sector,**result,"trade_ready":False})
    for row in rows: row["cohort"]="original_47" if row["symbol"] in BASELINE_SYMBOLS else "expanded_sector_sample"
    report={"session":expected,"scope":"expanded fixed pilot sample; not market-wide","requested":sum(map(len,SAMPLE.values())),"rows":rows,"trade_ready":False}
    report["coverage"]={"observed":sum(r["status"] not in ("DATA_BLOCKED","LISTING_RETIRED") for r in rows),"blocked":sum(r["status"]=="DATA_BLOCKED" for r in rows),"retired":sum(r["status"]=="LISTING_RETIRED" for r in rows)}
    Path("reports/sector_stock_observation.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
    if any(r["status"]=="DATA_BLOCKED" for r in rows): raise SystemExit("PARTIAL_STOCK_COVERAGE")
if __name__=="__main__": main()
