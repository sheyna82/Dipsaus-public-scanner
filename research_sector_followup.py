import json
from pathlib import Path
from datetime import datetime, timezone
import yfinance as yf
def main():
    origin=json.loads(Path("research/sector-flow/observations/2026-12-03T085835Z.json").read_text())
    expanded=json.loads(Path("research/sector-flow/observations/expanded-47080096604.json").read_text())
    registered={item["symbol"]:(item,expanded) for item in expanded["rows"]}
    registered.update({item["symbol"]:(item,origin) for item in origin["rows"] if item["status"]=="ACCUMULATION_PROXY_WATCH"})
    rows=[]
    for item,record in registered.values():
        symbol=item["symbol"]
        out={"symbol":symbol,"group":"E","first_observed_utc":record.get("first_observed_utc"),"source_run":record["source_run"],"trade_ready":False,"notify":False}
        try:
            frame=yf.Ticker(symbol).history(period="5d",interval="5m",auto_adjust=False,prepost=False)
            frame=frame.dropna(subset=["Close"])
            if frame.empty: raise ValueError("empty")
            stamp=frame.index[-1].to_pydatetime()
            age=(datetime.now(timezone.utc)-stamp).total_seconds()
            out.update(price=float(frame.Close.iloc[-1]),bar_timestamp=stamp.isoformat(),age_seconds=age,status="RECENT_BAR_UNVERIFIED" if 0<=age<=900 else "STALE_BAR",source="Yahoo Finance",broker_verified=False)
        except Exception as exc: out.update(status="DATA_BLOCKED",error=type(exc).__name__)
        rows.append(out)
    report={"observed_utc":datetime.now(timezone.utc).isoformat(),"rows":rows,"trade_ready":False}
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sector_followup.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
