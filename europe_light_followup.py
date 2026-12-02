"""Bounded provider-only follow-up; never authorizes an entry."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from europe_intraday_confirmation import fetch

def refresh(registry, previous, *, limit=8, fetcher=fetch):
    previous = previous if isinstance(previous, dict) else {}
    eligible = [s for s, row in registry.items() if row.get("status") in
                ("WATCH", "REASSESS", "DATA_BLOCKED_RETRY")]
    selected = sorted(eligible, key=lambda s: (previous.get(s, {}).get("checked_utc", ""), s))[:limit]
    result = {s: dict(previous[s]) for s in eligible if s in previous}
    def observe(symbol):
        row = dict(status="DATA_BLOCKED", research_only=True, trade_ready=False,
                   execution_ready=False, order_placement_enabled=False,
                   phone_notification_eligible=False)
        try:
            meta, bars = fetcher(symbol, "1m", "1d")
            now = datetime.now(timezone.utc)
            if meta.get("symbol") != symbol or meta.get("currency") != registry[symbol]["latest"].get("currency"):
                raise ValueError("IDENTITY_MISMATCH")
            completed = [(datetime.fromisoformat(b["time"]), b) for b in bars]
            completed = [(t,b) for t,b in completed if t.tzinfo is not None and 60 <= (now-t).total_seconds() <= 1200]
            if completed:
                stamp, bar = max(completed, key=lambda pair: pair[0])
                age = (now-stamp).total_seconds()
                recent = sorted([(t,b) for t,b in completed if t<=stamp], key=lambda pair: pair[0])[-6:]
                contiguous = len(recent)>=4 and all((recent[j][0]-recent[j-1][0]).total_seconds()==60 for j in range(1,len(recent)))
                if contiguous and all(all(k in b for k in ("low","high","close")) for _,b in recent):
                    prior = [b for _,b in recent[:-1]]
                    higher_low = bar["low"] > prior[-1]["low"]
                    reclaim = bar["close"] > max(b["high"] for b in prior[-3:])
                    row["structure_observation"] = {"higher_low":higher_low,"range_reclaim":reclaim,
                        "status":"RECOVERY_OBSERVED" if higher_low and reclaim else "WATCH",
                        "bar_utc":stamp.isoformat(),"research_only":True}
                row.update(status="PROVIDER_FRESH_RESEARCH" if age <= 120 else "PROVIDER_DELAYED_RESEARCH",
                           bar=bar, bar_age_seconds=age)
        except Exception as exc:
            row["reason"] = type(exc).__name__
        row["checked_utc"] = datetime.now(timezone.utc).isoformat()
        return symbol, row
    with ThreadPoolExecutor(max_workers=4) as pool:
        result.update(pool.map(observe, selected))
    return result

def review_observations(registry, observations, evidence, *, now, reviewer_pin=None, positions=None):
    """Current provider structure is attention only; financial inputs remain independently attested."""
    from eu_entry_net import evaluate_entry
    evidence = evidence if isinstance(evidence, dict) else {}
    for symbol, item in registry.items():
        obs = observations.get(symbol, {})
        structure = obs.get("structure_observation", {})
        try:
            age = (now-datetime.fromisoformat(structure["bar_utc"])).total_seconds()
        except (KeyError, TypeError, ValueError):
            age = -1
        if item["status"] == "WATCH" and obs.get("status") == "PROVIDER_FRESH_RESEARCH" and 60 <= age <= 120 and structure.get("status") == "RECOVERY_OBSERVED":
            financial = evaluate_entry(symbol,item["latest"].get("currency"),evidence.get(symbol),
                                       now=now,reviewer_pin=reviewer_pin,positions=positions)
        else:
            financial = {"status":"DATA_BLOCKED","reason":"CURRENT_PROVIDER_STRUCTURE_UNVERIFIED"}
        item["light_financial_review"] = financial
        item["light_financial_checked_utc"] = now.isoformat()
        item["trade_ready"] = item["execution_ready"] = item["phone_notification_eligible"] = item["order_placement_enabled"] = False
    return registry
