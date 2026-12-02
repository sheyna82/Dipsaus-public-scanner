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
                row.update(status="PROVIDER_FRESH_RESEARCH" if age <= 120 else "PROVIDER_DELAYED_RESEARCH",
                           bar=bar, bar_age_seconds=age)
        except Exception as exc:
            row["reason"] = type(exc).__name__
        row["checked_utc"] = datetime.now(timezone.utc).isoformat()
        return symbol, row
    with ThreadPoolExecutor(max_workers=4) as pool:
        result.update(pool.map(observe, selected))
    return result
