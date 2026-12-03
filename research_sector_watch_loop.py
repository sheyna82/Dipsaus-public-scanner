import json
import time
from datetime import datetime, timezone
from pathlib import Path
import pandas_market_calendars as mcal
import research_sector_followup as followup
import research_sector_watch_distance as distance

def main():
    now=datetime.now(timezone.utc)
    schedule=mcal.get_calendar("NYSE").schedule(start_date=now.date(),end_date=now.date())
    if schedule.empty:
        print("No NYSE session")
        return
    session=schedule.iloc[0]
    start=time.monotonic()
    history=Path("reports/sector_watch_history.jsonl")
    for i in range(12):
        now=datetime.now(timezone.utc)
        if not session.market_open <= now < session.market_close:
            print("Outside regular session")
            break
        if i:
            followup.main()
            distance.main()
        report=json.loads(Path("reports/sector_watch_distance.json").read_text())
        with history.open("a") as f:
            f.write(json.dumps({"observed_utc":now.isoformat(),"rows":report["rows"]})+"\n")
        if i==11: break
        delay=max(0,start+(i+1)*300-time.monotonic())
        if now.timestamp()+delay>=session.market_close.timestamp(): break
        time.sleep(delay)
if __name__=="__main__": main()
