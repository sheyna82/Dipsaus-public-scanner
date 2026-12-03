import json
from pathlib import Path
import yfinance as yf
from research_sector_financial_preview import preview
def main():
    origin=json.loads(Path("research/sector-flow/observations/2026-12-03T085835Z.json").read_text())
    session=origin["session"]
    def bars(symbol):
        f=yf.Ticker(symbol).history(period="3mo",interval="1d",auto_adjust=False)
        return f.loc[[i.date().isoformat()<=session for i in f.index]]
    fx=bars("EURUSD=X")
    rate=float(fx.Close.iloc[-1])
    fx_date=fx.index[-1].date().isoformat()
    expanded=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    if expanded["session"]!=session: raise ValueError("cohort session mismatch")
    registered={item["symbol"]:item for item in expanded["rows"]}
    registered.update({item["symbol"]:item for item in origin["rows"] if item["status"]=="ACCUMULATION_PROXY_WATCH"})
    rows=[]
    for item in registered.values():
        symbol=item["symbol"]
        out={"symbol":symbol,"session":session,"trade_ready":False,"broker_verified":False}
        try:
            f=bars(symbol).tail(40)
            if len(f)<30 or f.index[-1].date().isoformat()!=session or fx_date!=session: raise ValueError("coverage")
            entry=float(f.Close.iloc[-1])
            out.update(entry=entry,fx=rate,fx_date=fx_date)
            highs=[float(f.High.iloc[i]) for i in range(2,len(f)-2) if f.High.iloc[i]>=max(f.High.iloc[i-2:i+3]) and f.High.iloc[i]>entry]
            lows=[float(f.Low.iloc[i]) for i in range(max(2,len(f)-20),len(f)-2) if f.Low.iloc[i]<=min(f.Low.iloc[i-2:i+3]) and f.Low.iloc[i]<entry]
            if not highs or not lows: raise ValueError("missing_pivot")
            resistance=min(highs)
            invalidation=lows[-1]
            out.update(entry=entry,resistance=resistance,invalidation=invalidation,session=session,fx=rate,fx_date=fx_date,level_method="historical daily pivots; not verified supply",scenarios=[preview(entry,resistance,invalidation,rate,c) for c in (10,20,35)],status="HISTORICAL_SCENARIO_ONLY")
        except Exception as exc: out.update(status="DATA_BLOCKED",error=str(exc))
        rows.append(out)
    report={"rows":rows,"trade_ready":False,"notify":False}
    Path("reports/sector_financial_observation.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
