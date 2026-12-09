"""Build the versioned universe and daily inputs outside the hourly job."""

import csv
import io
import json
import math
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median
from urllib.request import Request, urlopen

from research_prospective_a_direct import atomic_write, encode

DATA = Path("state/a-direct-market-data")
VERSION = 1
BENCHMARKS = {"US": "SPY", "EU": "IMEU.AS"}
SECTORS = (
    "Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy",
    "Financials", "Health Care", "Industrials", "Information Technology", "Materials",
    "Real Estate", "Utilities",
)
SECTOR_ALIASES = dict(zip(
    ("Communication", "Consumer Cyclical", "Consumer Defensive", "Energy", "Financial Services",
     "Healthcare", "Industrials", "Technology", "Basic Materials", "Real Estate", "Utilities"),
    SECTORS,
))
EXCHANGES = {
    # Yahoo suffix, Yahoo exchange codes, calendar, quote currency
    "XNAS": ("", ("NMS", "NGM", "NCM"), "XNYS", "USD"),
    "XNYS": ("", ("NYQ",), "XNYS", "USD"),
    "XASE": ("", ("ASE",), "XNYS", "USD"),
    "ARCX": ("", ("PCX",), "XNYS", "USD"),
    "BATS": ("", ("BTS",), "XNYS", "USD"),
    "XAMS": (".AS", ("AMS",), "XAMS", "EUR"),
    "XETR": (".DE", ("GER",), "XETR", "EUR"),
    "XPAR": (".PA", ("PAR",), "XPAR", "EUR"),
    "XLON": (".L", ("LSE",), "XLON", "GBp"),
    "XSWX": (".SW", ("EBS",), "XSWX", "CHF"),
    "XMIL": (".MI", ("MIL",), "XMIL", "EUR"),
    "XMAD": (".MC", ("MCE",), "XMAD", "EUR"),
    "XBRU": (".BR", ("BRU",), "XBRU", "EUR"),
    "XLIS": (".LS", ("LIS",), "XLIS", "EUR"),
    "XOSL": (".OL", ("OSL",), "XOSL", "NOK"),
    "XSTO": (".ST", ("STO",), "XSTO", "SEK"),
    "XHEL": (".HE", ("HEL",), "XHEL", "EUR"),
    "XCSE": (".CO", ("CPH",), "XCSE", "DKK"),
    "XWBO": (".VI", ("VIE",), "XWBO", "EUR"),
    "XDUB": (".IR", ("ISE",), "XDUB", "EUR"),
    "XWAR": (".WA", ("WSE",), "XWAR", "PLN"),
}
VENUE_NAMES = {
    "London Stock Exchange": "XLON", "SIX Swiss Exchange": "XSWX", "Euronext Paris": "XPAR",
    "Deutsche Boerse Xetra": "XETR", "Xetra": "XETR", "Euronext Amsterdam": "XAMS",
    "Borsa Italiana": "XMIL", "Bolsa De Madrid": "XMAD", "Nyse Euronext - Euronext Brussels": "XBRU",
    "Euronext Brussels": "XBRU", "Euronext Lisbon": "XLIS", "Oslo Bors Asa": "XOSL",
    "Nasdaq Stockholm": "XSTO", "Nasdaq Helsinki": "XHEL",
    "Omx Nordic Exchange Copenhagen A/S": "XCSE", "Nasdaq Copenhagen": "XCSE",
    "Wiener Boerse Ag": "XWBO", "Irish Stock Exchange": "XDUB", "Warsaw Stock Exchange": "XWAR",
}
COUNTRY_EXCHANGE = dict(zip(
    ("United Kingdom", "Switzerland", "France", "Germany", "Netherlands", "Italy", "Spain",
     "Belgium", "Portugal", "Norway", "Sweden", "Finland", "Denmark", "Austria", "Ireland", "Poland"),
    ("XLON", "XSWX", "XPAR", "XETR", "XAMS", "XMIL", "XMAD", "XBRU", "XLIS", "XOSL",
     "XSTO", "XHEL", "XCSE", "XWBO", "XDUB", "XWAR"),
))
SOURCES = {"SP500": "List_of_S%26P_500_companies", "NASDAQ100": "Nasdaq-100",
           "AEX": "AEX_index", "DAX": "DAX"}
STOXX = (
    "https://www.ishares.com/uk/individual/en/products/251931/"
    "ishares-stoxx-europe-600-ucits-etf-de-fund/1467271812596.ajax"
    "?fileType=csv&fileName=EXSA_holdings&dataType=fund"
)


def get_text(url):
    request = Request(url, headers={"User-Agent": "DIPSAUS public market research/2.0"})
    with urlopen(request, timeout=20) as response:
        return response.read().decode("utf-8-sig")


def sector_name(value):
    name = str(value).strip()
    return name if name in SECTORS else SECTOR_ALIASES.get(name, "UNKNOWN")


def instrument(symbol, exchange, name, sector):
    suffix, _, _, currency = EXCHANGES[exchange]
    symbol = symbol.strip().upper().removesuffix(suffix.upper()) if suffix else symbol.strip().upper()
    symbol = symbol.replace(".", "-") if not suffix else symbol.replace(" ", "-")
    return dict(instrument_key=f"{exchange}:{symbol}", yahoo_ticker=symbol + suffix, exchange=exchange,
                market="US" if currency == "USD" else "EU", currency=currency,
                company_name=str(name).strip(), sector=sector_name(sector))


def merge_universes(sources):
    instruments = {}
    for source, rows in sources.items():
        if not rows:
            raise ValueError(f"Empty constituent source: {source}")
        for row in rows:
            key = row["instrument_key"]
            if key not in instruments or instruments[key]["sector"] == "UNKNOWN":
                instruments[key] = dict(row, indices=instruments.get(key, {}).get("indices", []))
            if source not in instruments[key]["indices"]:
                instruments[key]["indices"].append(source)
    return dict(sorted(instruments.items()))


def valid_instrument(key, row):
    exchange = row["exchange"]
    return (
        exchange in EXCHANGES and row["instrument_key"] == key
        and key.startswith(exchange + ":") and bool(key.split(":", 1)[1])
        and row["yahoo_ticker"] == key.split(":", 1)[1] + EXCHANGES[exchange][0]
        and row["currency"] == EXCHANGES[exchange][3]
        and row["market"] == ("US" if row["currency"] == "USD" else "EU")
        and bool(row["company_name"]) and row["sector"] in (*SECTORS, "UNKNOWN")
    )


def valid_bars(bars):
    dates = [date.fromisoformat(bar["date"]) for bar in bars]
    if dates != sorted(set(dates)):
        return False
    return all(
        all(type(bar[key]) in (int, float) and math.isfinite(bar[key])
            for key in ("open", "high", "low", "close", "volume"))
        and 0 < bar["low"] <= min(bar["open"], bar["close"])
        and max(bar["open"], bar["close"]) <= bar["high"] and bar["volume"] >= 0
        for bar in bars
    )


def validate(snapshot, kind):
    if snapshot["schema_version"] != VERSION or snapshot["kind"] != kind:
        raise ValueError("Unsupported market-data schema")
    if type(snapshot["generated_at"]) not in (int, float) or not math.isfinite(snapshot["generated_at"]):
        raise ValueError("Invalid generated_at")
    instruments = snapshot["instruments"]
    if not instruments or any(not valid_instrument(key, row) for key, row in instruments.items()):
        raise ValueError("Invalid instrument metadata")
    if kind == "universe":
        covered = {source for row in instruments.values() for source in row["indices"]}
        if covered != {*SOURCES, "STOXX600"}:
            raise ValueError("Incomplete index coverage")
    else:
        if snapshot["regime"] not in {"RISK_ON", "CAUTION", "RISK_OFF"}:
            raise ValueError("Invalid market regime")
        shortlist = snapshot["shortlist"]
        if len(shortlist) > 44 or len(set(shortlist)) != len(shortlist):
            raise ValueError("Invalid shortlist size")
        for key in shortlist:
            row = instruments[key]
            if (row["sector"] == "UNKNOWN" or row["earnings_status"] not in {"clear", "unknown"}
                    or not math.isfinite(row["rank"]) or row["atr"] <= 0 or len(row["bars"]) < 65):
                raise ValueError("Invalid candidate metrics")
        for row in instruments.values():
            if "bars" in row and (not valid_bars(row["bars"]) or not math.isfinite(row["atr"]) or row["atr"] <= 0):
                raise ValueError("Invalid cached bars or ATR")
        if not isinstance(snapshot["fx"], dict) or any(
            type(rate["close"]) not in (int, float) or not math.isfinite(rate["close"]) or rate["close"] <= 0
            or not math.isfinite(rate["ts"])
            for rates in snapshot["fx"].values() for rate in rates
        ):
            raise ValueError("Invalid FX cache")
    return snapshot


def load_snapshot(directory, kind, now=None):
    for suffix in ("latest", "previous"):
        try:
            snapshot = validate(json.loads((directory / f"{kind}.{suffix}.json").read_bytes()), kind)
            if now is not None and snapshot["generated_at"] > now + 60:
                continue
            return snapshot
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return None


def save_snapshot(directory, snapshot):
    kind = snapshot["kind"]
    validate(snapshot, kind)
    directory.mkdir(parents=True, exist_ok=True)
    prior = load_snapshot(directory, kind)
    if prior:
        atomic_write(directory / f"{kind}.previous.json", encode(prior) + b"\n")
    atomic_write(directory / f"{kind}.latest.json", encode(snapshot) + b"\n")


def listed_us_exchanges():
    root = "https://www.nasdaqtrader.com/dynamic/SymDir/"
    nasdaq = csv.DictReader(io.StringIO(get_text(root + "nasdaqlisted.txt")), delimiter="|")
    other = csv.DictReader(io.StringIO(get_text(root + "otherlisted.txt")), delimiter="|")
    exchanges = {"N": "XNYS", "A": "XASE", "P": "ARCX", "Z": "BATS"}
    return {**{r["ACT Symbol"]: exchanges[r["Exchange"]] for r in other if r["Exchange"] in exchanges},
            **{r["Symbol"]: "XNAS" for r in nasdaq if r["Test Issue"] == "N"}}


def wiki_members(index, listings):
    import pandas as pd

    tables = pd.read_html(io.StringIO(get_text(f"https://en.wikipedia.org/wiki/{SOURCES[index]}")))
    floor = {"SP500": 480, "NASDAQ100": 95, "AEX": 20, "DAX": 35}[index]
    for table in tables:
        table.columns = [str(column[-1] if isinstance(column, tuple) else column) for column in table.columns]
        ticker = next((name for name in ("Symbol", "Ticker", "Ticker symbol") if name in table), None)
        company = next((name for name in ("Security", "Company", "Name") if name in table), None)
        if not ticker or not company or len(table) < floor:
            continue
        rows = []
        for record in table.to_dict("records"):
            symbol = str(record[ticker]).split("[", 1)[0].split(":")[-1].strip()
            exchange = ({"AEX": "XAMS", "DAX": "XETR"}.get(index)
                        or listings.get(symbol) or listings.get(symbol.replace(".", "-")))
            if exchange:
                rows.append(instrument(symbol, exchange, record[company], record.get("GICS Sector", "")))
        if len(rows) >= floor:
            return rows
    raise ValueError(f"No complete constituent table for {index}")


def stoxx_members():
    # The physical index-tracking ETF publishes its security-level holdings.
    lines = get_text(STOXX).splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(("Ticker,", '"Ticker",')))
    output = []
    for row in csv.DictReader(lines[start:]):
        if row.get("Asset Class") != "Equity":
            continue
        exchange = VENUE_NAMES.get(row.get("Exchange")) or COUNTRY_EXCHANGE.get(row.get("Location"))
        if exchange and row.get("Ticker") and row.get("Name"):
            output.append(instrument(row["Ticker"], exchange, row["Name"], row.get("Sector", "")))
    if len(output) < 550:
        raise ValueError("Incomplete STOXX 600 holdings")
    return output


def refresh_universe(directory=DATA):
    import yfinance as yf

    try:
        listings = listed_us_exchanges()
        rows = {index: wiki_members(index, listings) for index in SOURCES}
        rows["STOXX600"] = stoxx_members()
        instruments = merge_universes(rows)
        for row in instruments.values():
            if row["sector"] == "UNKNOWN":
                try:
                    row["sector"] = sector_name(yf.Ticker(row["yahoo_ticker"]).get_info().get("sector"))
                except Exception:
                    # An unclassified instrument stays visible but cannot take sector capacity.
                    continue
        snapshot = dict(schema_version=VERSION, kind="universe", generated_at=time.time(),
                        instruments=instruments)
        save_snapshot(directory, snapshot)
    except Exception as exc:
        prior = load_snapshot(directory, "universe")
        if prior is None:
            raise
        print(f"Universe refresh failed ({type(exc).__name__}); retained previous valid snapshot")
        return prior
    return snapshot


def fx_symbol(currency):
    return "EUR" + ("GBP" if currency == "GBp" else currency) + "=X"


def batch_daily(tickers, download=None, pause=time.sleep, chunk_size=60):
    if download is None:
        from yfinance import download
    result = {}
    tickers = list(dict.fromkeys(tickers))
    for offset in range(0, len(tickers), chunk_size):
        pending = tickers[offset:offset + chunk_size]
        for attempt in range(3):
            try:
                frame = download(pending, period="2y", interval="1d", group_by="ticker",
                                 auto_adjust=False, progress=False, threads=4, timeout=8)
                for ticker in pending:
                    if ticker not in frame.columns.get_level_values(0):
                        continue
                    rows = []
                    for day, bar in frame[ticker].dropna(subset=["Open", "High", "Low", "Close"]).iterrows():
                        values = {k: float(bar[k.title()]) for k in ("open", "high", "low", "close", "volume")}
                        if not math.isfinite(values["volume"]):
                            values["volume"] = 0.0
                        if min(values[k] for k in ("open", "high", "low", "close")) > 0:
                            rows.append(dict(date=day.date().isoformat(), **values))
                    if rows:
                        result[ticker] = rows
                pending = [ticker for ticker in pending if ticker not in result]
                if not pending:
                    break
            except (OSError, ValueError, RuntimeError, KeyError):
                pass
            if attempt < 2:
                pause(2 ** (attempt + 1))
        if offset + chunk_size < len(tickers):
            pause(2)
    return result


def returns(rows, lookback):
    return rows[-1]["close"] / rows[-lookback - 1]["close"] - 1


def trend(rows):
    closes = [row["close"] for row in rows]
    return (len(closes) >= 200 and closes[-1] > sum(closes[-200:]) / 200
            and sum(closes[-50:]) > sum(closes[-60:-10]))


def regime_for(histories):
    vix = histories.get("^VIX", [])
    equity = [histories.get(ticker, []) for ticker in ("SPY", "QQQ", BENCHMARKS["EU"])]
    if not vix or any(len(rows) < 200 for rows in equity):
        return "CAUTION"
    positive = sum(trend(rows) for rows in equity)
    volatility = vix[-1]["close"]
    if volatility >= 30 or positive == 0:
        return "RISK_OFF"
    return "RISK_ON" if positive == 3 and volatility < 22 else "CAUTION"


def earnings_status(row, now):
    import exchange_calendars as xc
    import yfinance as yf

    calendar = xc.get_calendar(EXCHANGES[row["exchange"]][2])
    day = datetime.fromtimestamp(now, calendar.tz).date().isoformat()
    end = calendar.sessions_window(calendar.date_to_session(day, direction="next"), 4)[-1].date()
    try:
        dates = yf.Ticker(row["yahoo_ticker"]).calendar.get("Earnings Date", [])
    except Exception:
        return "unknown"
    if not dates:
        return "unknown"
    try:
        dates = [datetime.fromisoformat(str(value)[:10]).date() for value in dates]
    except (TypeError, ValueError):
        return "unknown"
    start = datetime.fromisoformat(day).date()
    future = [day for day in dates if day >= start]
    if not future:
        return "unknown"
    return "blackout" if min(future) <= end else "clear"


def atr14(bars):
    return sum(max(b["high"] - b["low"], abs(b["high"] - a["close"]), abs(b["low"] - a["close"]))
               for a, b in zip(bars[-15:-1], bars[-14:])) / 14


def rank_candidates(instruments, histories, rates):
    ranked = defaultdict(list)
    for key, row in instruments.items():
        bars = histories.get(row["yahoo_ticker"], [])
        benchmark = histories.get(BENCHMARKS[row["market"]], [])
        if len(bars) < 210 or len(benchmark) < 61 or not trend(bars) or row["sector"] == "UNKNOWN":
            continue
        currency = row["currency"]
        rate = 1 if currency == "EUR" else rates.get(currency)
        if not rate or median(b["close"] * b["volume"] / rate for b in bars[-20:]) < 5_000_000:
            continue
        atr = atr14(bars)
        if not .008 <= atr / bars[-1]["close"] <= .06:
            continue
        relative = sum(returns(bars, days) - returns(benchmark, days) for days in (20, 60)) / 2
        pullbacks = [b["volume"] for a, b in zip(bars[-11:-1], bars[-10:]) if b["close"] < a["close"]]
        base_volume = median(b["volume"] for b in bars[-30:-10])
        contraction = min(1., median(pullbacks) / base_volume) if pullbacks and base_volume else 1.
        rank = relative + .10 * (1 - contraction)
        ranked[row["market"], row["sector"]].append(
            (key, dict(row, rank=rank, relative_strength=relative, atr=atr,
                       pullback_volume_ratio=contraction, bars=bars[-70:]))
        )
    return ranked


def select_shortlist(ranked, now, check_earnings=earnings_status):
    selected = {}
    for bucket in sorted(ranked):
        accepted = 0
        # Bound metadata calls even when many names in one sector are in blackout.
        for key, row in sorted(ranked[bucket], key=lambda item: (-item[1]["rank"], item[0]))[:4]:
            status = check_earnings(row, now)
            if status != "blackout":
                selected[key] = dict(row, earnings_status=status)
                accepted += 1
            if accepted == 2:
                break
    return selected


def refresh_daily(directory=DATA, now=None, download=batch_daily, check_earnings=earnings_status, state_dir=None):
    now = time.time() if now is None else now
    universe = load_snapshot(directory, "universe", now)
    if universe is None:
        raise ValueError("Run the weekly universe builder before preparing the shortlist")
    instruments = universe["instruments"]
    retained = {}
    if state_dir is not None:
        from a_direct_hourly import legacy_instruments, retained_signals
        from research_prospective_a_direct import StateStore

        snapshot = StateStore(state_dir).load()
        prior = (load_snapshot(directory, "daily", now) or {}).get("instruments", {})
        legacy = legacy_instruments()
        for signal in retained_signals(snapshot.ledger.events, snapshot.portfolios):
            key = signal.get("instrument_key", signal["symbol"])
            row = instruments.get(key) or prior.get(key) or legacy.get(key)
            if row:
                retained[row["instrument_key"]] = {
                    field: row[field] for field in
                    ("instrument_key", "yahoo_ticker", "exchange", "market", "currency", "company_name", "sector")
                }
        instruments = {**retained, **instruments}
    currencies = sorted({row["currency"] for row in instruments.values()} - {"EUR"})
    fx_tickers = {currency: fx_symbol(currency) for currency in currencies}
    tickers = [row["yahoo_ticker"] for row in instruments.values()]
    histories = download(tickers + [*BENCHMARKS.values(), "QQQ", "^VIX", *fx_tickers.values()])
    today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    for ticker, bars in histories.items():
        if ticker not in fx_tickers.values():
            histories[ticker] = [bar for bar in bars if bar["date"] < today]
    if (any(not histories.get(ticker) for ticker in (*BENCHMARKS.values(), "QQQ", "^VIX", "EURUSD=X"))
            or sum(bool(histories.get(ticker)) for ticker in tickers) < .85 * len(tickers)):
        raise ValueError("Incomplete daily download; retained previous shortlist")
    fx = {currency: [
        dict(ts=datetime.fromisoformat(bar["date"]).replace(tzinfo=timezone.utc).timestamp(),
             close=bar["close"] * (100 if currency == "GBp" else 1))
        for bar in histories.get(ticker, [])[-35:]
    ] for currency, ticker in fx_tickers.items()}
    ranked = rank_candidates(instruments, histories, {c: rows[-1]["close"] for c, rows in fx.items() if rows})
    selected = select_shortlist(ranked, now, check_earnings)
    for key, row in retained.items():
        bars = histories.get(row["yahoo_ticker"], [])
        if key not in selected and len(bars) >= 65:
            atr = atr14(bars)
            if atr > 0:
                retained[key] = dict(row, bars=bars[-70:], atr=atr,
                                     earnings_status=check_earnings(row, now))
    # Keep metadata for every universe name, including retained positions outside the shortlist.
    snapshot = dict(schema_version=VERSION, kind="daily", generated_at=now, regime=regime_for(histories),
                    shortlist=list(selected), instruments={**instruments, **retained, **selected}, fx=fx)
    save_snapshot(directory, snapshot)
    return snapshot


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", choices=("weekly", "daily"))
    args = parser.parse_args()
    if args.snapshot == "weekly":
        result = refresh_universe()
    else:
        if load_snapshot(DATA, "universe") is None:
            refresh_universe()
        result = refresh_daily(state_dir=Path("state/a-direct-live"))
    print(f"{result['kind']}: {len(result['instruments'])} instruments")
