import json
from pathlib import Path
from research_sector_financial_preview import preview
def main():
    source=json.loads(Path("reports/sector_financial_observation.json").read_text())
    rows=[]
    for r in source["rows"]:
        if r["status"]!="HISTORICAL_SCENARIO_ONLY": continue
        for budget in (2000,3500,5000,7500,10000):
            for risk_cap in (100,150,250):
                p=preview(r["entry"],r["resistance"],r["invalidation"],r["fx"],20,budget)
                rows.append({"symbol":r["symbol"],"budget_eur":budget,"hypothetical_loss_cap_eur":risk_cap,"scenario":p,"within_loss_cap":p.get("net_risk_eur",float("inf"))<=risk_cap,"trade_ready":False})
    report={"scope":"historical sensitivity only; loss caps not approved; gap risk excluded; no portfolio allocation","rows":rows}
    Path("reports/sector_position_sensitivity.json").write_text(json.dumps(report,allow_nan=False))
    print(json.dumps(report,allow_nan=False))
if __name__=="__main__": main()
