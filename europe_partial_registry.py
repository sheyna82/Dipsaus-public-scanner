"""Research-only continuity; missing data never means invalidation."""
import json
from pathlib import Path

def reconcile(previous, report):
    stamp = report["generated_utc"]
    registry = {k: dict(v) for k,v in previous.items()}
    for row in report["candidates"]:
        symbol = row["symbol"]
        old = registry.get(symbol)
        if old is None and not row.get("discovery_eligible"):
            continue
        if old and stamp <= old.get("last_scan_utc", old["last_observed_utc"]):
            continue
        registry[symbol] = dict(first_seen_utc=old["first_seen_utc"] if old else stamp,
            last_observed_utc=stamp, last_scan_utc=stamp, observation_count=(old["observation_count"] if old else 0)+1,
            status="WATCH" if row.get("discovery_eligible") else "REASSESS",
            latest=row, trade_ready=False, execution_ready=False,
            phone_notification_eligible=False, order_placement_enabled=False)
    for symbol in report["excluded_symbols"]:
        if symbol in registry and stamp > registry[symbol].get("last_scan_utc", registry[symbol]["last_observed_utc"]):
            registry[symbol]["status"]="DATA_BLOCKED_RETRY"
            registry[symbol]["last_scan_utc"]=stamp
    return registry

def persist(report, path):
    path=Path(path)
    previous=json.loads(path.read_text()) if path.exists() else {}
    registry=reconcile(previous, report)
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
    return registry

def recheck_financial(registry, evidence, *, now, reviewer_pin=None, positions=None):
    """Research only: never convert historical discovery to an entry signal."""
    from eu_entry_net import evaluate_entry
    evidence = evidence if isinstance(evidence, dict) else {}
    for symbol, item in registry.items():
        if item["status"] != "WATCH" or not 0 <= (now - __import__("datetime").datetime.fromisoformat(item["last_observed_utc"])).total_seconds() <= 300:
            item["financial_entry"] = {"status":"DATA_BLOCKED","reason":"CURRENT_DISCOVERY_UNVERIFIED"}
        else:
            item["financial_entry"] = evaluate_entry(symbol, item["latest"].get("currency"),
                evidence.get(symbol), now=now, reviewer_pin=reviewer_pin, positions=positions)
        item["financial_checked_utc"] = now.isoformat()
        item["trade_ready"] = item["execution_ready"] = item["phone_notification_eligible"] = item["order_placement_enabled"] = False
    return registry
