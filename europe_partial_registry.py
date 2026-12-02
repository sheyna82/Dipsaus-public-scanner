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
        if old and stamp <= old["last_observed_utc"]:
            continue
        registry[symbol] = dict(first_seen_utc=old["first_seen_utc"] if old else stamp,
            last_observed_utc=stamp, observation_count=(old["observation_count"] if old else 0)+1,
            status="WATCH" if row.get("discovery_eligible") else "REASSESS",
            latest=row, trade_ready=False, execution_ready=False,
            phone_notification_eligible=False, order_placement_enabled=False)
    for symbol in report["excluded_symbols"]:
        if symbol in registry and stamp > registry[symbol]["last_observed_utc"]:
            registry[symbol]["status"]="DATA_BLOCKED_RETRY"
    return registry

def persist(report, path):
    path=Path(path)
    previous=json.loads(path.read_text()) if path.exists() else {}
    registry=reconcile(previous, report)
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)
    return registry
