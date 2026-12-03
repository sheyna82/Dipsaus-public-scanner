"""Daily monitoring primitives for frozen paper portfolios."""
from datetime import datetime
from zoneinfo import ZoneInfo
import math
import pandas_market_calendars as mcal
from research_integrated_prospective_model import relative_structure
from research_integrated_prospective_cycle import exit_signal
NY=ZoneInfo("America/New_York")
def held_sessions(entry_at,observed_at):
    a=datetime.fromisoformat(entry_at);b=datetime.fromisoformat(observed_at)
    if a.tzinfo is None or b.tzinfo is None or b<a:raise ValueError("Invalid holding interval")
    schedule=mcal.get_calendar("NYSE").schedule(start_date=a.astimezone(NY).date(),end_date=b.astimezone(NY).date())
    return sum(t.to_pydatetime()<=b for t in schedule.market_close)
def monitor(state,policy,symbol,stock,peers,observed_at,fx):
    p=state["portfolios"][policy]["positions"][symbol]
    now=datetime.fromisoformat(observed_at)
    if now.tzinfo is None:raise ValueError("Timezone required")
    day=now.astimezone(NY).date()
    schedule=mcal.get_calendar("NYSE").schedule(start_date=day,end_date=day)
    if schedule.empty or now<schedule.iloc[0].market_close.to_pydatetime():raise ValueError("Session incomplete")
    if stock.empty or stock.index[-1].date()!=day:raise ValueError("Stale daily bar")
    price=float(stock.Close.iloc[-1])
    if not all(math.isfinite(x) and x>0 for x in (price,fx)):raise ValueError("Invalid valuation")
    n=held_sessions(p["entry_at"],observed_at)
    mark=p["qty"]*price*.999/fx-10
    p["mark"]=dict(at=observed_at,price=price,fx=fx,value=mark,held_sessions=n)
    if "exit_signal" in p:return "EXIT_PENDING"
    if n>=p["horizon"]:
        exit_signal(state,policy,symbol,observed_at,"HORIZON")
        return "HORIZON"
    if p["dynamic"] and n>=2 and relative_structure(stock,peers):
        exit_signal(state,policy,symbol,observed_at,"RELATIVE_STRUCTURE")
        return "RELATIVE_STRUCTURE"
    return "HOLD"
def selftest():
    assert held_sessions("2026-12-24T10:00:00-05:00","2026-12-28T16:30:00-05:00")==2
    assert held_sessions("2026-12-24T10:00:00-05:00","2026-12-24T12:00:00-05:00")==0
    assert held_sessions("2026-12-24T10:00:00-05:00","2026-12-24T13:01:00-05:00")==1
    print("HOLDING_CALENDAR_PASS")
if __name__=="__main__":selftest()
