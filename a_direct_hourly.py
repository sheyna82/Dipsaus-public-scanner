"""Read cached daily data and request only the intraday feeds needed for this run."""

from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from datetime import datetime
import threading
import math
from urllib.error import HTTPError, URLError
from urllib.parse import quote

from a_direct_run_support import is_current_daily, prior_session_evidence
from a_direct_universe import DATA, EXCHANGES, fx_symbol, instrument, load_snapshot
from research_prospective_a_direct import BOOKS, BAR_SECONDS, complete_bars, find_signal, prior_fx
from us_momentum_recovery_discovery import CHART, get_json

STALE_AFTER = 26 * 3600
RISK_BUDGET = {"RISK_ON": 3500, "CAUTION": 2625, "RISK_OFF": 1750}
MIN_RR = {"RISK_ON": 2, "CAUTION": 2.15, "RISK_OFF": 2.35}


def legacy_instruments():
    from research_structure_entry_v3 import GROUPS
    from research_a_direct_v5 import SECTORS

    aliases = {"semiconductors": "Technology", "software": "Technology", "consumer": "Consumer Cyclical",
               "communication": "Communication", "finance": "Financial Services", "industrial": "Industrials",
               "energy": "Energy", "health": "Healthcare", "materials": "Basic Materials"}
    return {symbol: instrument(symbol, exchange, symbol, aliases[SECTORS[symbol]])
            for exchange, symbols in GROUPS.items() for symbol in symbols.split()}


def retained_signals(events, portfolios):
    retained = {entry["signal"]["key"]: entry["signal"]
                for book in portfolios.values() for entry in book["open_positions"].values()}
    decided = {(event.get("book"), event.get("signal_key"))
               for event in events if event["kind"] in {"ENTRY", "REJECT"}}
    for event in events:
        if event["kind"] != "SIGNAL":
            continue
        signal = event["signal"]
        key = signal["key"]
        if any((book, key) not in decided and (not required or signal["generator"])
               for book, (required, _, _) in BOOKS.items()):
            retained[key] = signal
    return retained.values()


def adverse_gap(opening, pullback_low, bars, atr):
    if not bars or not atr or atr <= 0:
        return True
    high20 = max(row["high"] for row in bars[-20:])
    return bars[-1]["close"] - opening > 1.5 * atr or high20 - pullback_low > 3 * atr


def fetch_intraday(row):
    return get_json(CHART + quote(row["yahoo_ticker"], safe=""),
                    {"range": "1mo", "interval": "30m", "includePrePost": "false"},
                    timeout=3.5)["chart"]["result"][0]


def fetch_fx(currency):
    try:
        result = get_json(CHART + quote(fx_symbol(currency), safe=""),
                          {"range": "1mo", "interval": "1d"}, timeout=3.5)
        data = result["chart"]["result"][0]
        multiplier = 100 if currency == "GBp" else 1
        return [dict(ts=ts, close=close * multiplier) for ts, close in zip(
            data["timestamp"], data["indicators"]["quote"][0]["close"]
        ) if close and math.isfinite(close) and close > 0]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []


def collect_cached(snapshot, now, directory=DATA, fetch=fetch_intraday):
    import exchange_calendars as xc

    daily = load_snapshot(directory, "daily", now)
    universe = load_snapshot(directory, "universe", now)
    metadata = {**(universe or {}).get("instruments", {}), **(daily or {}).get("instruments", {})}
    shortlist = (daily or {}).get("shortlist", [])
    regime = (daily or {}).get("regime", "CAUTION")
    fresh = is_current_daily(daily, now) and now - daily["generated_at"] <= STALE_AFTER
    fx_rows = dict((daily or {}).get("fx", {}))
    legacy = legacy_instruments()
    aliases = {}
    instruments = {key: metadata[key] for key in shortlist}
    retained = set()
    for signal in retained_signals(snapshot.ledger.active_events, snapshot.portfolios):
        key = signal.get("instrument_key", signal["symbol"])
        info = metadata.get(key) or legacy.get(key)
        if info is None and ":" in key:
            exchange, ticker = key.split(":", 1)
            if exchange in EXCHANGES:
                info = instrument(ticker, exchange, signal["symbol"], signal.get("sector", "UNKNOWN"))
        if info is not None:
            canonical = info["instrument_key"]
            instruments[canonical] = metadata.get(canonical, info)
            aliases[key] = canonical
            retained.add(canonical)
    feeds, signals, coverage = {}, [], []
    gate_counts = Counter()
    active = {}
    calendars = {}
    for key, instrument_info in instruments.items():
        name = EXCHANGES[instrument_info["exchange"]][2]
        if name not in calendars:
            calendars[name] = xc.get_calendar(name)
        calendar = calendars[name]
        currency = instrument_info["currency"]
        feeds[key] = ([], calendar, currency)
        local_day = datetime.fromtimestamp(now, calendar.tz).date().isoformat()
        is_active = calendar.is_session(local_day) and (
            calendar.session_open(local_day).timestamp() <= now
            <= calendar.session_close(local_day).timestamp() + 900
        )
        if is_active or key in retained:
            active[key] = (instrument_info, calendar, local_day, is_active)

    rate_limited = threading.Event()

    def get_bars(item):
        key, (row, calendar, _, _) = item
        if rate_limited.is_set():
            return key, [], "RATE_LIMIT"
        try:
            result = fetch(row)
            meta = result["meta"]
            _, exchanges, _, currency = EXCHANGES[row["exchange"]]
            if (meta["exchangeName"] not in exchanges or meta["currency"] != currency
                    or meta["symbol"] != row["yahoo_ticker"]):
                return key, [], "IDENTITY"
            return key, complete_bars(result, calendar, calendar.tz, now), None
        except HTTPError as exc:
            if exc.code == 429:
                rate_limited.set()
            return key, [], f"HTTP_{exc.code}"
        except (URLError, TimeoutError, KeyError, ValueError, TypeError, IndexError, OSError):
            return key, [], "DATA_UNAVAILABLE"

    ordered = sorted(active.items(), key=lambda item: (item[0] not in retained, item[0]))
    with ThreadPoolExecutor(max_workers=6) as pool:
        needed_fx = {row["currency"] for row, _, _, _ in active.values()} - {"EUR"}
        fx_futures = {currency: pool.submit(fetch_fx, currency) for currency in needed_fx
                      if not fx_rows.get(currency)}
        for currency, future in fx_futures.items():
            fx_rows[currency] = future.result()
        for key, bars, error in pool.map(get_bars, ordered):
            row, calendar, day, session_active = active[key]
            currency = row["currency"]
            feeds[key] = (bars, calendar, currency)
            observed = [b for b in bars if b["day"] == day]
            prior = [b for b in row.get("bars", []) if b["date"] < day]
            evidence = prior_session_evidence(calendar, day, prior)
            record = dict(symbol=key, bars=len(bars), session_bars=len(observed),
                          error=error, daily_expected=evidence["expected"],
                          daily_observed=evidence["observed"])
            coverage.append(record)
            if not session_active:
                reason = "EXIT_MONITOR_ONLY"
            elif key not in shortlist:
                reason = "RETAINED_NOT_SHORTLISTED"
            elif error:
                reason = "INTRADAY_DATA_UNAVAILABLE"
            elif not fresh:
                reason = "DAILY_CACHE_STALE"
            elif evidence["status"] != "OK":
                reason = evidence["status"]
            elif not observed:
                reason = "NO_COMPLETE_INTRADAY_BARS"
            elif adverse_gap(observed[0]["open"], min(b["low"] for b in observed), prior, row["atr"]):
                reason = "ADVERSE_GAP"
            else:
                reasons = []
                signal = find_signal(key, row["exchange"], currency, day, observed, prior,
                                     prior_fx(fx_rows, day, currency), now, False, explain=reasons.append)
                reason = reasons[-1] if reasons else "UNCLASSIFIED"
                if signal:
                    # Preserve the existing simulated signal and book semantics.
                    signal["symbol"] = row["yahoo_ticker"]
                    fields = ("instrument_key", "sector", "market", "exchange", "relative_strength", "rank", "earnings_status")
                    signal.update({field: row[field] for field in fields}, market_regime=regime)
                    signals.append(signal)
            gate_counts[reason] += 1
            record["gate"] = reason
    for alias, canonical in aliases.items():
        feeds[alias] = feeds[canonical]
    diagnostics = dict(
        regime=regime, freshness="fresh" if fresh else "stale" if daily else "missing",
        cache_age_hours=round((now - daily["generated_at"]) / 3600, 1) if daily else None,
        sectors={region: {sector: sum(1 for key in shortlist
                                      if (metadata[key]["market"], metadata[key]["sector"]) == (region, sector))
                          for sector in sorted({metadata[key]["sector"] for key in shortlist
                                                if metadata[key]["market"] == region})}
                 for region in ("EU", "US")},
        shortlist=[
            {field: metadata[key].get(field) for field in
             ("market", "sector", "yahoo_ticker", "company_name", "relative_strength")}
            for key in shortlist
        ] if daily is not None else None,
        requested=len(active), unavailable=sum(row["error"] is not None for row in coverage),
        gate_counts=dict(sorted(gate_counts.items())), daily_session_validation=True,
    )
    return feeds, signals, coverage, fx_rows, metadata, diagnostics
