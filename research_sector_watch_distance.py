import json
from pathlib import Path
def main():
    zones=json.loads(Path("reports/sector_entry_zones.json").read_text())["rows"]
    quotes=json.loads(Path("reports/sector_followup.json").read_text())["rows"]
    financial=json.loads(Path("reports/sector_financial_observation.json").read_text())["rows"]
    rows=[]
    for q in quotes:
        f=next((x for x in financial if x["symbol"]==q["symbol"]),{})
        z=next((x["zone"] for x in zones if x["symbol"]==q["symbol"] and x["profit_floor"]==150 and x["rr_floor"]==2),None)
        out={"symbol":q["symbol"],"group":"E","first_observed_utc":q["first_observed_utc"],"trade_ready":False,"notify":False}
        if not z or not q.get("price"): out["status"]="DATA_BLOCKED"
        else:
            price=q["price"]
            cap=z["max_entry"]
            distance=100*(price/cap-1)
            status=("STALE_REFERENCE" if q["status"]!="RECENT_BAR_UNVERIFIED" else
                    "INVALIDATION_BREACHED" if price<=f["invalidation"] else
                    "TECHNICAL_RECHECK_REQUIRED" if price<=cap else
                    "NEAR_ZONE" if distance<=1 else "WATCH")
            out.update(status=status,distance_pct=distance,conditional_ceiling=cap,price=price,bar_timestamp=q["bar_timestamp"],historical_level_session=f["session"],broker_verified=False)
        rows.append(out)
    rows.sort(key=lambda x:abs(x.get("distance_pct",1e9)))
    report={"rows":rows,"scope":"baseline watch distance only; no actionable alerts"}
    Path("reports/sector_watch_distance.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report))
if __name__=="__main__": main()
