"""Descriptive prospective metrics; no premature winner declaration."""
from research_integrated_prospective_ledger import validate
def report(state):
    validate(state)
    result={}
    sessions=len(state.get("sessions",{}))
    for k,p in state["portfolios"].items():
        closed=p["closed"];positions=p["positions"]
        net=sum(x["net"] for x in closed)
        days=sum(x.get("capital_days",0) for x in closed)
        marks=[x.get("mark") for x in positions.values()]
        equity=p["cash"]+sum(x["value"] for x in marks) if all(x is not None for x in marks) else None
        result[k]=dict(closed=len(closed),open=len(positions),net=net,cash=p["cash"],equity=equity,win150=sum(x["net"]>=150 for x in closed),capital_days=days,net_per_capital_day=net/days if days>0 else None,financial_rejections=sum(x["reason"]=="FINANCIAL" for x in p["decisions"]),capacity_rejections=sum(x["reason"]=="CAPACITY" for x in p["decisions"]),fallbacks=sum(x.get("fallback",False) for x in p["decisions"]))
    return dict(sessions=sessions,portfolios=result,D=dict(total=len(state["D"]),recovered=sum(x["status"]=="RECOVERED_ELIGIBLE" for x in state["D"])),minimum_comparison_sample_met=sessions>=60 and all(x["closed"]>=50 for x in result.values()))
