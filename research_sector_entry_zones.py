import json
import math
from pathlib import Path
def ceiling(target, invalidation, fx, cost, budget, profit_floor, rr_floor):
    # Enumerate feasible whole-share quantities and solve both inequalities.
    best=None
    for n in range(1,math.floor((budget-cost)*fx/invalidation)+1):
        cap=min((budget-cost)*fx/n,target-(profit_floor+cost)*fx/n,
                (target+rr_floor*invalidation-(1+rr_floor)*cost*fx/n)/(1+rr_floor))
        cap=math.floor(cap*100)/100
        if cap<=invalidation or cap>=target: continue
        if best is None or cap>best["max_entry"]:
            best={"max_entry":cap,"shares":n,"net_profit":n*(target-cap)/fx-cost,
                  "net_risk":n*(cap-invalidation)/fx+cost}
    return best
def main():
    source=json.loads(Path("reports/sector_financial_observation.json").read_text())
    rows=[]
    for r in source["rows"]:
        if r["status"]!="HISTORICAL_SCENARIO_ONLY": continue
        for p in (75,100,125,150,200):
            for rr in (1.5,2,2.5,3):
                z=ceiling(r["resistance"],r["invalidation"],r["fx"],20,3500,p,rr)
                rows.append({"symbol":r["symbol"],"profit_floor":p,"rr_floor":rr,"zone":z,
                    "reference":r["entry"],"session":r["session"],"trade_ready":False,
                    "requires_fresh_technical_and_broker_review":True})
    report={"scope":"conditional historical levels, not entry recommendations","rows":rows}
    Path("reports/sector_entry_zones.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=="__main__": main()
