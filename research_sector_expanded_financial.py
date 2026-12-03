import json
from pathlib import Path
import yfinance as yf
from research_sector_financial_preview import preview
def main():
    origin=json.loads(Path("reports/sector_stock_observation.json").read_text())
    session=origin["session"]
    def bars(symbol):
        f=yf.Ticker(symbol).history(period="3mo",interval="1d",auto_adjust=False)
        return f.loc[[i.date().isoformat()<=session for i in f.index]]
    fx=bars("EURUSD=X")
    rate=float(fx.Close.iloc[-1])
    fx_date=fx.index[-1].date().isoformat()
    rows=[]
    for item in origin["rows"]:
        setups=[]
        if item["status"]=="ACCUMULATION_PROXY_WATCH": setups.append("fixed_recovery")
        if item.get("adaptive_discovery",{}).get("status")=="ADAPTIVE_WATCH": setups.append("adaptive_recovery")
        for key in ("consolidation_watch","trend_pullback_watch"):
            if item.get("alternative_setups",{}).get(key): setups.append(key)
        if not setups: continue
        symbol=item["symbol"]
        out={"symbol":symbol,"setups":setups,"trade_ready":False,"broker_verified":False}
        try:
            f=bars(symbol).tail(40)
            if len(f)<30 or f.index[-1].date().isoformat()!=session or fx_date!=session: raise ValueError("coverage")
            entry=float(f.Close.iloc[-1])
            highs=[float(f.High.iloc[i]) for i in range(2,len(f)-2) if f.High.iloc[i]>=max(f.High.iloc[i-2:i+3]) and f.High.iloc[i]>entry]
            lows=[float(f.Low.iloc[i]) for i in range(max(2,len(f)-20),len(f)-2) if f.Low.iloc[i]<=min(f.Low.iloc[i-2:i+3]) and f.Low.iloc[i]<entry]
            if not highs or not lows: raise ValueError("missing_pivot")
            resistance=min(highs)
            invalidation=lows[-1]
            out.update(entry=entry,resistance=resistance,invalidation=invalidation,session=session,fx=rate,fx_date=fx_date,level_method="historical daily pivots; not verified supply",scenarios=[preview(entry,resistance,invalidation,rate,c) for c in (10,20,35)],status="HISTORICAL_SCENARIO_ONLY")
        except Exception as exc: out.update(status="DATA_BLOCKED",error=str(exc))
        rows.append(out)
    report={"rows":rows,"trade_ready":False,"notify":False}
    Path("reports/sector_expanded_financial.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
