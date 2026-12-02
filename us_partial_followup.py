"""Independent research-only monitoring; never creates notification routes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from time import sleep
from us_yahoo_bars import fetch_minute_snapshot, require_current_daily_history
from us_intraday_recovery import intraday_structure

def refresh(registry, previous, *, limit=8, fetcher=fetch_minute_snapshot):
    now = datetime.now(timezone.utc)
    previous = previous if isinstance(previous, dict) else {}
    eligible = []
    for symbol, row in registry.items():
        try:
            require_current_daily_history([{"date": row["candidate"]["last_bar_date"]}], now=now)
            if row["status"] == "WATCH_RESEARCH_ONLY":
                eligible.append(symbol)
        except (ValueError, KeyError, TypeError):
            continue
    selected = sorted(eligible, key=lambda s: (previous.get(s, {}).get("checked_utc", ""), s))[:limit]
    result = {s: previous[s] for s in eligible if s in previous}
    def observe(symbol):
        row = dict(status="DATA_BLOCKED", trade_ready=False, execution_ready=False,
                   phone_notification_eligible=False, order_placement_enabled=False)
        try:
            for attempt in range(2):
                row["attempts"] = attempt + 1
                try:
                    snapshot = fetcher(symbol)
                    break
                except (TimeoutError, URLError) as exc:
                    transient = not isinstance(exc, HTTPError) or exc.code in (408, 429, 500, 502, 503, 504)
                    if attempt or not transient:
                        raise
                    sleep(1)
            if snapshot["symbol"] != symbol:
                raise ValueError("SYMBOL_MISMATCH")
            row["bar"] = snapshot["latest_completed_bar"]
            row["bar_age_seconds"] = snapshot["bar_age_seconds"]
            if snapshot["fresh"] and not snapshot["latest_completed_minute_missing"]:
                row["structure"] = intraday_structure(snapshot["bars"])
                row["status"] = "FRESH_RESEARCH_ONLY"
            else:
                row["status"] = "STALE_PROVIDER"
        except Exception as exc:
            row["reason"] = type(exc).__name__
            row["reason_detail"] = str(exc)[:240] if isinstance(exc, ValueError) else type(exc).__name__
            if isinstance(exc, HTTPError):
                row["http_status"] = exc.code
        row["checked_utc"] = datetime.now(timezone.utc).isoformat()
        return symbol, row
    with ThreadPoolExecutor(max_workers=4) as pool:
        result.update(pool.map(observe, selected))
    return result
