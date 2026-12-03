import json
from pathlib import Path
def main():
    source=json.loads(Path("reports/sector_financial_observation.json").read_text())
    rows=[]
    for p in (75,100,125,150,200):
        for rr in (1.5,2,2.5,3):
            eligible=[]
            for row in source["rows"]:
                for s in row.get("scenarios",[]):
                    if s.get("assumed_roundtrip_cost_eur")==20 and s.get("net_profit_eur",0)>=p and s.get("net_rr",0)>=rr:
                        eligible.append(row["symbol"])
            rows.append({"profit_floor":p,"rr_floor":rr,"eligible":eligible})
    report={"scope":"three historical scenarios; sensitivity only, not realized performance","rows":rows,"production_policy_changed":False}
    Path("reports/sector_policy_sensitivity.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=="__main__": main()
