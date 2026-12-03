import json,time
from pathlib import Path
import yfinance as yf
from research_sector_stock_observation import SAMPLE

def main():
    events=[]; coverage=[]; errors=[]
    for s in sorted(set(x for g in SAMPLE.values() for x in g)):
        try:
            d=yf.Ticker(s).get_earnings_dates(limit=40)
            if d is None or d.empty:
                coverage.append([s,0]);continue
            n=0
            for ts,row in d.iterrows():
                if ts.tzinfo is None or not ("2024-01-01"<=str(ts.date())<"2026-12-03"):continue
                events.append(dict(ticker=s,reported_timestamp=ts.isoformat()))
                n+=1
            coverage.append([s,n])
        except Exception as e:errors.append([s,str(e)])
        time.sleep(.5)
    report=dict(events=events,coverage=coverage,errors=errors,scope="Retrospective vendor earnings timestamps, not verified first publication; coverage audit only, no consensus or surprise used.")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/earnings_coverage.json").write_text(json.dumps(report))
    print(json.dumps(dict(events=len(events),coverage=coverage,errors=errors)))
    if not events:raise RuntimeError("No historical earnings dates retrieved")
if __name__=="__main__":main()
