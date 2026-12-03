"""Completed daily observations only; no notifications or execution."""
import json
from datetime import datetime, timezone
from pathlib import Path
import yfinance as yf
import pandas_market_calendars as mcal
from research_sector_flow_proxy import US, sector_report

def main():
    now=datetime.now(timezone.utc)
    calendar=mcal.get_calendar("NYSE")
    schedule=calendar.schedule(start_date=now.date().replace(day=1),end_date=now.date())
    completed=schedule[schedule.market_close < now]
    if completed.empty:
        from datetime import timedelta
        schedule=calendar.schedule(start_date=now.date()-timedelta(days=14),end_date=now.date())
        completed=schedule[schedule.market_close < now]
    expected=completed.index[-1].date().isoformat()
    data={}; errors={}
    for symbol in ["SPY",*US.values()]:
        try:
            frame=yf.Ticker(symbol).history(period="3mo",interval="1d",auto_adjust=True)
            data[symbol]=[{"date":idx.date().isoformat(),"close":float(row.Close),"volume":float(row.Volume)}
                          for idx,row in frame.iterrows() if idx.date().isoformat()<=expected]
        except Exception as exc:
            errors[symbol]=type(exc).__name__
    report=sector_report(data,data.get("SPY"),expected)
    report.update(observed_utc=now.isoformat(),expected_session=expected,source="Yahoo Finance adjusted daily bars via yfinance",errors=errors,independent_source_verified=False)
    path=Path("reports/sector_flow_observation.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
    if report["coverage"]!=report["expected"]:
        raise SystemExit("INCOMPLETE_SECTOR_COVERAGE")
if __name__=="__main__": main()
