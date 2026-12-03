"""Group D: observational only; never alters A-C portfolios."""
import math
from datetime import datetime
from research_integrated_prospective_monitor import held_sessions
from research_integrated_prospective_feed import pair

def review(row,bars,observed_at):
    if row["status"] not in ("WATCH_PENDING","RECOVERY_WATCH"):return row["status"]
    n=held_sessions(row["rejected_at"],observed_at)
    if n>5:
        row["status"]="EXPIRED";return row["status"]
    if len(bars)<4 or bars.index[-1].date()!=datetime.fromisoformat(observed_at).date():raise ValueError("Missing current daily bar")
    higher_low=bars.Low.iloc[-1]>bars.Low.iloc[-2]
    reclaim=bars.Close.iloc[-1]>bars.High.iloc[-2]
    row.setdefault("checks",{})[observed_at[:10]]=dict(at=observed_at,higher_low=bool(higher_low),reclaim=bool(reclaim),sessions=n)
    if higher_low and reclaim:
        row["status"]="RECOVERY_WATCH";row["recovery_at"]=observed_at
    return row["status"]

def revalidate(row,review_quote,fill_quote,fx):
    if row["status"]!="RECOVERY_WATCH":raise ValueError("No recovery signal")
    q=pair(review_quote,fill_quote)
    if review_quote["symbol"]!=row["symbol"] or datetime.fromisoformat(review_quote["bar_start"])<=datetime.fromisoformat(row["recovery_at"]):raise ValueError("Noncausal recovery")
    if held_sessions(row["rejected_at"],q["fill_at"])>=5:
        row["status"]="EXPIRED";return False
    if not math.isfinite(fx) or fx<=0:raise ValueError("Invalid FX")
    def econ(price):
        px=price*1.001;qty=math.floor(3490*fx/px)
        gain=qty*(row["target"]*.999-px)/fx-20
        risk=qty*(px-row["invalid"]*.999)/fx+20
        return dict(qty=qty,gain=gain,risk=risk,eligible=qty>0 and price>row["invalid"] and gain>=150 and risk>0 and gain/risk>=2)
    a,b=econ(q["review"]),econ(q["fill"])
    eligible=a["eligible"] and b["eligible"]
    row.setdefault("revalidations",[]).append(dict(quotes=q,fx=fx,review=a,fill=b,eligible=eligible))
    if eligible:row["status"]="RECOVERED_ELIGIBLE"
    return eligible
