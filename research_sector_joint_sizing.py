import json, math
from pathlib import Path
def solve(target, invalidation, fx, cost, budget, profit, rr, risk_cap):
    if not all(math.isfinite(x) and x>0 for x in (target,invalidation,fx,budget,profit,rr,risk_cap)) or target<=invalidation or risk_cap<=cost: return None
    best=None
    for n in range(1,math.floor((budget-cost)*fx/invalidation)+1):
        cap=math.floor(100*min((budget-cost)*fx/n,target-(profit+cost)*fx/n,(target+rr*invalidation-(1+rr)*cost*fx/n)/(1+rr),invalidation+(risk_cap-cost)*fx/n))/100
        if not invalidation<cap<target: continue
        gain=n*(target-cap)/fx-cost
        risk=n*(cap-invalidation)/fx+cost
        if gain+1e-8<profit or risk>risk_cap+1e-8 or gain+1e-8<rr*risk: continue
        if best is None or cap>best["max_entry"]:
            best={"max_entry":cap,"shares":n,"capital_eur":n*cap/fx+cost,"net_profit_eur":gain,"net_risk_eur":risk}
    return best
def main():
    source=json.loads(Path("reports/sector_financial_observation.json").read_text())
    rows=[]
    for r in source["rows"]:
        if r["status"]!="HISTORICAL_SCENARIO_ONLY": continue
        for budget in (2000,3500,5000,7500,10000):
            for risk in (100,150,250):
                for profit in (75,150):
                    z=solve(r["resistance"],r["invalidation"],r["fx"],20,budget,profit,2,risk)
                    rows.append({"symbol":r["symbol"],"budget":budget,"risk_cap":risk,"profit_floor":profit,"zone":z,"trade_ready":False})
    report={"scope":"conditional research; no approved risk caps; gap risk excluded","rows":rows}
    Path("reports/sector_joint_sizing.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
