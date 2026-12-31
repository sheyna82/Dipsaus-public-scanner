"""Build the versioned universe and daily inputs outside the hourly job."""

import csv
import io
import json
import math
import re
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from statistics import median
from urllib.request import Request, urlopen

from research_prospective_a_direct import atomic_write, encode

DATA = Path("state/a-direct-market-data")
VERSION = 1
BENCHMARKS = {"US": "SPY", "EU": "IMEU.AS"}
DAILY_BENCHMARK_VENUES = {"SPY": "XNYS", "QQQ": "XNAS", "^VIX": "XNYS", "IMEU.AS": "XAMS"}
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


BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}
INDEX_FLOORS = {"SP500": 480, "NASDAQ100": 95, "AEX": 20, "DAX": 35, "STOXX600": 550}
INDEX_NAMES = set(INDEX_FLOORS)


def progress(message):
    print(f"[A-direct market data] {message}", flush=True)


def warn(step, exc):
    print(f"[A-direct market data] WARNING {step}: {type(exc).__name__}: {exc}",
          file=sys.stderr, flush=True)


def get_text(url, accept="text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8"):
    progress(f"GET {url}")
    request = Request(url, headers={**BROWSER_HEADERS, "Accept": accept})
    with urlopen(request, timeout=20) as response:
        payload = response.read()
        progress(f"HTTP {response.status} · {len(payload)} bytes · {response.geturl()}")
        return payload.decode("utf-8-sig")


@lru_cache(maxsize=1)
def yahoo_session():
    from curl_cffi.requests import Session

    return Session(impersonate="chrome", headers=BROWSER_HEADERS)


def sector_name(value):
    name = str(value).strip().casefold()
    labels = {sector.casefold(): sector for sector in SECTORS}
    aliases = {source.casefold(): target for source, target in SECTOR_ALIASES.items()}
    return labels.get(name) or aliases.get(name, "UNKNOWN")


def instrument(symbol, exchange, name, sector):
    suffix, _, _, currency = EXCHANGES[exchange]
    symbol = symbol.strip().upper().removesuffix(suffix.upper()) if suffix else symbol.strip().upper()
    symbol = symbol.replace(".", "-").replace(" ", "-")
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
        status = snapshot.get("source_status")
        if status is None:
            if covered != INDEX_NAMES:
                raise ValueError("Incomplete legacy index coverage")
        else:
            if set(status) != INDEX_NAMES or not covered <= INDEX_NAMES | {"BOOTSTRAP"}:
                raise ValueError("Invalid universe source coverage")
            for source, state in status.items():
                if state not in {"live", "previous", "missing"} or ((source in covered) != (state != "missing")):
                    raise ValueError(f"Inconsistent source status: {source}")
            if {row["market"] for row in instruments.values() if row["sector"] != "UNKNOWN"} != {"EU", "US"}:
                raise ValueError("Universe requires classified instruments in both regions")
    else:
        if snapshot["regime"] not in {"RISK_ON", "CAUTION", "RISK_OFF"}:
            raise ValueError("Invalid market regime")
        shortlist = snapshot["shortlist"]
        retry_keys = snapshot.get("daily_retry_keys", [])
        if (not isinstance(retry_keys, list) or not all(isinstance(key, str) and key in instruments
                                                        for key in retry_keys)):
            raise ValueError("Invalid daily retry keys")
        benchmark_dates = snapshot.get("benchmark_last_dates", {})
        if (not isinstance(benchmark_dates, dict) or not set(benchmark_dates) <= set(DAILY_BENCHMARK_VENUES)
                or any(not isinstance(day, str) or date.fromisoformat(day).isoformat() != day
                       for day in benchmark_dates.values())):
            raise ValueError("Invalid benchmark session dates")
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
    exchanges = {"N": "XNYS", "A": "XASE", "P": "ARCX", "Z": "BATS"}
    result = {}
    for filename in ("nasdaqlisted.txt", "otherlisted.txt"):
        try:
            rows = csv.DictReader(io.StringIO(get_text(root + filename, "text/plain,*/*;q=0.8")), delimiter="|")
            for row in rows:
                if filename == "nasdaqlisted.txt" and row.get("Test Issue") == "N":
                    result[row["Symbol"]] = "XNAS"
                elif row.get("Exchange") in exchanges:
                    result[row["ACT Symbol"]] = exchanges[row["Exchange"]]
        except (OSError, ValueError, KeyError) as exc:
            warn(filename, exc)
    progress(f"US listing directory resolved {len(result)} symbols")
    return result


def normalized_label(value):
    value = re.sub(r"\[[^]]*\]", "", str(value)).casefold()
    return re.sub(r"[^a-z0-9]+", "", value)


def column_value(row, *labels):
    return next((row[label] for label in labels if label in row), "")


def source_symbol(value):
    value = str(value).split("[", 1)[0].split(":")[-1].strip().upper()
    return value if re.fullmatch(r"[A-Z0-9][A-Z0-9. /-]{0,15}", value) and value != "NAN" else ""


TICKER_COLUMNS = ("symbol", "ticker", "tickersymbol", "stockticker", "stocksymbol", "tradingsymbol", "yahoofinance")
NAME_COLUMNS = ("security", "company", "companyname", "name", "issuer", "holdingname", "securityname",
                "constituent", "constituents")


def wiki_members(index, listings):
    import pandas as pd

    tables = pd.read_html(io.StringIO(get_text(f"https://en.wikipedia.org/wiki/{SOURCES[index]}")))
    floor = INDEX_FLOORS[index]
    candidate_layouts = []
    implied_exchange = {"NASDAQ100": "XNAS", "AEX": "XAMS", "DAX": "XETR"}.get(index)
    for table in tables:
        labels = [tuple(normalized_label(part) for part in column if part)
                  if isinstance(column, tuple) else (normalized_label(column),) for column in table.columns]
        if len(table) >= floor:
            candidate_layouts.append(f"{len(table)} rows, {list(table.columns)!r}")
        positions = {}
        for position, names in enumerate(labels):
            for name in names:
                positions.setdefault(name, position)
        if (len(table) < floor or not set(TICKER_COLUMNS).intersection(positions)
                or not set(NAME_COLUMNS).intersection(positions)):
            continue
        members = {}
        for values in table.itertuples(index=False, name=None):
            row = {label: values[position] for label, position in positions.items()}
            symbol = source_symbol(column_value(row, *TICKER_COLUMNS))
            name = column_value(row, *NAME_COLUMNS)
            if not symbol or not pd.notna(name) or not str(name).strip():
                continue
            exchange = implied_exchange or listings.get(symbol) or listings.get(symbol.replace(".", "-"))
            if not exchange:
                listing = normalized_label(column_value(row, "exchange", "stockexchange", "listing"))
                exchange = {"nyse": "XNYS", "nasdaq": "XNAS", "nysearca": "ARCX"}.get(listing)
            if exchange:
                member = instrument(symbol, exchange, name, column_value(row, "gicssector", "sector", "icbindustry"))
                members[member["instrument_key"]] = member
        if len(members) >= floor:
            return list(members.values())
        candidate_layouts.append(f"parsed {len(members)} unique supported listings")
    raise ValueError(f"No complete constituent table for {index} (minimum {floor}); "
                     f"candidate layouts: {'; '.join(candidate_layouts) or 'none'}")


def holdings_rows(document):
    if document.lstrip().startswith(("{", "[")):
        data = json.loads(document)
        if isinstance(data, dict):
            for field in ("holdings", "data", "aaData"):
                if isinstance(data.get(field), list):
                    data = data[field]
                    break
        if not isinstance(data, list):
            raise ValueError("Holdings JSON has no recognized row array")
        for row in data:
            if isinstance(row, dict):
                yield {normalized_label(key): value.get("display", value.get("raw", ""))
                       if isinstance(value, dict) else value for key, value in row.items()}
            elif isinstance(row, list) and len(row) >= 13:
                # iShares DataTables AJAX response uses the CSV display-column order.
                values = [value.get("display", value.get("raw", "")) if isinstance(value, dict) else value
                          for value in row]
                columns = ("ticker", "name", "sector", "assetclass", "marketvalue", "weight", "notionalvalue",
                           "quantity", "price", "location", "exchange", "currency", "fxrate")
                yield dict(zip(columns, values))
        return
    lines = document.splitlines()
    for i, line in enumerate(lines):
        for delimiter in (",", ";", "\t"):
            labels = [normalized_label(name) for name in next(csv.reader([line], delimiter=delimiter))]
            if set(TICKER_COLUMNS).intersection(labels) and set(NAME_COLUMNS).intersection(labels):
                for row in csv.DictReader(lines[i:], delimiter=delimiter):
                    yield {normalized_label(key): value for key, value in row.items() if key is not None}
                return
    snippet = " ".join(line.strip() for line in lines[:3])[:150]
    raise ValueError(f"No holdings header in provider response; starts with {snippet!r}")


def parse_stoxx_holdings(document):
    members = {}
    for row in holdings_rows(document):
        asset_class = normalized_label(column_value(row, "assetclass", "assettype", "instrumenttype"))
        if asset_class not in {"equity", "equities", "stock", "stocks"}:
            continue
        exchange = str(column_value(row, "exchange", "stockexchange", "listing") or "").strip()
        location = str(column_value(row, "location", "country", "issuerlocation") or "").strip()
        venue = VENUE_NAMES.get(exchange) or COUNTRY_EXCHANGE.get(location)
        ticker = source_symbol(column_value(row, *TICKER_COLUMNS))
        name = column_value(row, *NAME_COLUMNS)
        if venue and ticker and name:
            member = instrument(ticker, venue, name, column_value(row, "sector", "gicssector", "industry"))
            members[member["instrument_key"]] = member
    return list(members.values())


def stoxx_members():
    # The physical index-tracking ETF publishes its security-level holdings.
    errors = []
    for requested_type in ("csv", "json"):
        try:
            rows = parse_stoxx_holdings(get_text(
                STOXX.replace("fileType=csv", f"fileType={requested_type}"),
                "text/csv,application/json,text/plain,*/*;q=0.8",
            ))
            if len(rows) < INDEX_FLOORS["STOXX600"]:
                raise ValueError(f"Only {len(rows)} supported holdings (minimum {INDEX_FLOORS['STOXX600']})")
            return rows
        except (OSError, ValueError, TypeError, csv.Error) as exc:
            warn(f"STOXX600 {requested_type}", exc)
            errors.append(f"{requested_type}: {type(exc).__name__}: {exc}")
    raise ValueError("STOXX600 refresh failed: " + " | ".join(errors))


# Curated listing identities, explicitly tagged BOOTSTRAP rather than index membership.
BOOTSTRAP = (
    ("META", "XNAS", "Meta Platforms", "Communication Services"),
    ("AMZN", "XNAS", "Amazon", "Consumer Discretionary"),
    ("KO", "XNYS", "Coca-Cola", "Consumer Staples"),
    ("XOM", "XNYS", "Exxon Mobil", "Energy"),
    ("JPM", "XNYS", "JPMorgan Chase", "Financials"),
    ("LLY", "XNYS", "Eli Lilly", "Health Care"),
    ("CAT", "XNYS", "Caterpillar", "Industrials"),
    ("NVDA", "XNAS", "NVIDIA", "Information Technology"),
    ("MSFT", "XNAS", "Microsoft", "Information Technology"),
    ("NEM", "XNYS", "Newmont", "Materials"),
    ("PLD", "XNYS", "Prologis", "Real Estate"),
    ("NEE", "XNYS", "NextEra Energy", "Utilities"),
    ("DTE", "XETR", "Deutsche Telekom", "Communication Services"),
    ("BMW", "XETR", "BMW", "Consumer Discretionary"),
    ("BN", "XPAR", "Danone", "Consumer Staples"),
    ("TTE", "XPAR", "TotalEnergies", "Energy"),
    ("ALV", "XETR", "Allianz", "Financials"),
    ("SAN", "XPAR", "Sanofi", "Health Care"),
    ("SIE", "XETR", "Siemens", "Industrials"),
    ("ASML", "XAMS", "ASML", "Information Technology"),
    ("SAP", "XETR", "SAP", "Information Technology"),
    ("BAS", "XETR", "BASF", "Materials"),
    ("VNA", "XETR", "Vonovia", "Real Estate"),
    ("RWE", "XETR", "RWE", "Utilities"),
)


def refresh_universe(directory=DATA):
    import yfinance as yf

    prior = load_snapshot(directory, "universe")
    progress("Weekly universe refresh started")
    try:
        listings = listed_us_exchanges()
    except Exception as exc:
        warn("US listing directory", exc)
        listings = {}
    sources, status = {}, {}
    for index in INDEX_FLOORS:
        progress(f"Fetching {index} constituents")
        try:
            members = stoxx_members() if index == "STOXX600" else wiki_members(index, listings)
            if not members:
                raise ValueError("Empty provider response")
        except Exception as exc:
            warn(index, exc)
            previous = [row for row in (prior or {}).get("instruments", {}).values() if index in row["indices"]]
            if previous:
                sources[index] = previous
            status[index] = "previous" if previous else "missing"
            progress(f"{index}: {status[index]} ({len(previous)} prior listings)")
        else:
            sources[index] = members
            status[index] = "live"
            progress(f"{index}: parsed {len(members)} listings")

    if prior and "live" not in status.values():
        progress("All sources failed; retaining previous validated universe")
        return prior

    if "missing" in status.values():
        sources["BOOTSTRAP"] = [instrument(*item) for item in BOOTSTRAP]
        progress(f"Adding {len(BOOTSTRAP)} curated bootstrap listings")
    instruments = merge_universes(sources)
    unknown = [row for row in instruments.values() if row["sector"] == "UNKNOWN"]
    progress(f"Sector enrichment: {len(unknown)} unresolved, up to 60 Yahoo metadata lookups")
    consecutive_failures = 0
    for row in unknown[:60]:
        try:
            row["sector"] = sector_name(yf.Ticker(row["yahoo_ticker"], session=yahoo_session()).get_info().get("sector"))
            consecutive_failures = 0
        except Exception as exc:
            warn(f"Yahoo sector {row['yahoo_ticker']}", exc)
            consecutive_failures += 1
            if consecutive_failures == 3:
                progress("Pausing sector enrichment after three consecutive failures")
                break
    snapshot = dict(schema_version=VERSION, kind="universe", generated_at=time.time(),
                    instruments=instruments, source_status=status)
    try:
        save_snapshot(directory, snapshot)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        warn("universe snapshot publication", exc)
        if prior is None:
            raise
        return prior
    progress(f"Saved validated universe: {len(instruments)} unique listings, source status {status}")
    return snapshot


def fx_symbol(currency):
    return "EUR" + ("GBP" if currency == "GBp" else currency) + "=X"


def batch_daily(tickers, download=None, pause=time.sleep, chunk_size=60):
    options = {}
    if download is None:
        from yfinance import download

        options["session"] = yahoo_session()
    result = {}
    tickers = list(dict.fromkeys(tickers))
    progress(f"Downloading Yahoo daily history for {len(tickers)} tickers (batch size {chunk_size})")
    for offset in range(0, len(tickers), chunk_size):
        pending = tickers[offset:offset + chunk_size]
        batch = offset // chunk_size + 1
        for attempt in range(3):
            progress(f"Yahoo daily batch {batch}, attempt {attempt + 1}: {len(pending)} tickers")
            try:
                frame = download(pending, period="2y", interval="1d", group_by="ticker",
                                 auto_adjust=False, progress=False, threads=4, timeout=8, **options)
                for ticker in pending:
                    if ticker not in frame.columns.get_level_values(0):
                        continue
                    rows = []
                    raw = frame[ticker]
                    for day, bar in raw.dropna(subset=["Open", "High", "Low", "Close"]).iterrows():
                        values = {k: float(bar[k.title()]) for k in ("open", "high", "low", "close", "volume")}
                        if not math.isfinite(values["volume"]):
                            values["volume"] = 0.0
                        if min(values[k] for k in ("open", "high", "low", "close")) > 0:
                            rows.append(dict(date=day.date().isoformat(), **values))
                    if rows:
                        result[ticker] = rows
                    # Raw frame may contain union-index dates with missing OHLC.
                    # Log only the affected stage, without treating those dates as valid bars.
                    raw_last = raw.index.max().date().isoformat() if len(raw.index) else None
                    normalized_last = rows[-1]["date"] if rows else None
                    if raw_last != normalized_last:
                        progress(f"Yahoo {ticker}: raw last {raw_last}, normalized last {normalized_last}")
                pending = [ticker for ticker in pending if ticker not in result]
                if not pending:
                    break
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                warn(f"Yahoo daily batch {batch}, attempt {attempt + 1}", exc)
                pending = [ticker for ticker in pending if ticker not in result]
                if not pending:
                    break
            if attempt < 2:
                pause(2 ** (attempt + 1))
        if pending:
            progress(f"Yahoo daily batch {batch}: missing {', '.join(pending)} after retries")
        if offset + chunk_size < len(tickers):
            pause(2)
    progress(f"Yahoo daily download complete: {len(result)}/{len(tickers)} tickers")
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
        dates = yf.Ticker(row["yahoo_ticker"], session=yahoo_session()).calendar.get("Earnings Date", [])
    except Exception as exc:
        warn(f"Yahoo earnings {row['yahoo_ticker']}", exc)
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


def refresh_daily(directory=DATA, now=None, download=batch_daily, check_earnings=earnings_status,
                  state_dir=None, *, catch_up=False, research_observer=None):
    if research_observer is not None and catch_up:
        raise ValueError("The headroom experiment requires a full daily universe")
    now = time.time() if now is None else now
    progress("Daily shortlist refresh started")
    universe = load_snapshot(directory, "universe", now)
    prior_daily = load_snapshot(directory, "daily", now) or {}
    prior = prior_daily.get("instruments", {})
    if catch_up:
        previous_keys = list(dict.fromkeys(prior_daily.get("shortlist", []) + prior_daily.get("daily_retry_keys", [])))
        if previous_keys:
            instruments = {key: prior[key] for key in previous_keys}
        else:
            instruments = {row["instrument_key"]: row for row in (instrument(*item) for item in BOOTSTRAP)}
        # Remove stale daily indicator fields before the shortlist is re-evaluated.
        instruments = {
            key: {field: row[field] for field in
                  ("instrument_key", "yahoo_ticker", "exchange", "market", "currency", "company_name", "sector")}
            for key, row in instruments.items()
        }
        progress(f"Catch-up refresh restricted to {len(instruments)} previous or seed candidates")
    elif universe is None:
        raise ValueError("Run the weekly universe builder before preparing the shortlist")
    else:
        instruments = universe["instruments"]
    retained = {}
    if state_dir is not None:
        from a_direct_hourly import legacy_instruments, retained_signals
        from research_prospective_a_direct import StateStore

        snapshot = StateStore(state_dir).load()
        universe_instruments = (universe or {}).get("instruments", {})
        legacy = legacy_instruments()
        for signal in retained_signals(snapshot.ledger.active_events, snapshot.portfolios):
            key = signal.get("instrument_key", signal["symbol"])
            row = (instruments.get(key) or prior.get(key) or universe_instruments.get(key) or legacy.get(key))
            if row:
                retained[row["instrument_key"]] = {
                    field: row[field] for field in
                    ("instrument_key", "yahoo_ticker", "exchange", "market", "currency", "company_name", "sector")
                }
        instruments = {**retained, **instruments}
    currencies = sorted(({row["currency"] for row in instruments.values()} | {"USD"}) - {"EUR"})
    fx_tickers = {currency: fx_symbol(currency) for currency in currencies}
    tickers = [row["yahoo_ticker"] for row in instruments.values()]
    histories = download(tickers + [*BENCHMARKS.values(), "QQQ", "^VIX", *fx_tickers.values()])
    today = datetime.fromtimestamp(now, timezone.utc).date().isoformat()
    for ticker, bars in histories.items():
        if ticker not in fx_tickers.values():
            histories[ticker] = [bar for bar in bars if bar["date"] < today]
    # Re-request only missing-session candidates/benchmarks. The caller's existing
    # 120-second catch-up timeout bounds the entire recovery, including retries.
    from a_direct_run_support import daily_history_evidence

    venues = {row["yahoo_ticker"]: row["exchange"] for key, row in instruments.items()
              if catch_up or key in prior_daily.get("shortlist", [])
              or key in prior_daily.get("daily_retry_keys", []) or key in retained}
    venues.update(DAILY_BENCHMARK_VENUES)
    gaps = {ticker: daily_history_evidence(venue, now, histories.get(ticker, []))
            for ticker, venue in venues.items()}
    retry = [ticker for ticker, item in gaps.items() if item["status"] == "DAILY_LAST_SESSION_MISSING"]
    if retry:
        for ticker in retry:
            item = gaps[ticker]
            progress(f"Daily session gap {ticker}: expected {item['expected']}, normalized {item['observed']}")
        recovered = download(retry)
        for ticker in retry:
            bars = [bar for bar in recovered.get(ticker, []) if bar["date"] < today]
            item = daily_history_evidence(venues[ticker], now, bars)
            progress(f"Daily session retry {ticker}: expected {item['expected']}, normalized {item['observed']}")
            if item["status"] == "OK" and len(bars) >= min(210, len(histories.get(ticker, []))):
                histories[ticker] = bars
    if catch_up and instruments and not any(
            daily_history_evidence(row["exchange"], now, histories.get(row["yahoo_ticker"], []))["status"] == "OK"
            for row in instruments.values()):
        raise ValueError("No catch-up instrument has the expected daily session; retained previous snapshot")
    missing = [ticker for ticker in (*BENCHMARKS.values(), "QQQ", "^VIX", "EURUSD=X")
               if not histories.get(ticker)]
    covered = sum(bool(histories.get(ticker)) for ticker in tickers)
    progress(f"Daily history coverage: {covered}/{len(tickers)} listings")
    if missing or covered < .85 * len(tickers):
        raise ValueError(f"Incomplete daily download ({covered}/{len(tickers)} listings; "
                         f"missing benchmarks/FX: {missing}); retained previous shortlist")
    fx = {currency: [
        dict(ts=datetime.fromisoformat(bar["date"]).replace(tzinfo=timezone.utc).timestamp(),
             close=bar["close"] * (100 if currency == "GBp" else 1))
        for bar in histories.get(ticker, [])[-35:]
    ] for currency, ticker in fx_tickers.items()}
    ranked = rank_candidates(instruments, histories, {c: rows[-1]["close"] for c, rows in fx.items() if rows})
    progress(f"Liquidity, trend and ATR gates passed by {sum(map(len, ranked.values()))} candidates")
    selected = select_shortlist(ranked, now, check_earnings)
    progress(f"Earnings screening complete: {len(selected)} selected")
    for key, row in retained.items():
        bars = histories.get(row["yahoo_ticker"], [])
        if key not in selected and len(bars) >= 65:
            atr = atr14(bars)
            if atr > 0:
                retained[key] = dict(row, bars=bars[-70:], atr=atr,
                                     earnings_status=check_earnings(row, now))
    # Keep metadata for every universe name, including retained positions outside the shortlist.
    snapshot = dict(schema_version=VERSION, kind="daily", generated_at=now, regime=regime_for(histories),
                    shortlist=list(selected), instruments={**instruments, **retained, **selected}, fx=fx,
                    refresh_mode="catch_up" if catch_up else "daily",
                    daily_retry_keys=sorted(key for key, row in instruments.items()
                                            if row["yahoo_ticker"] in venues
                                            and daily_history_evidence(row["exchange"], now,
                                                histories.get(row["yahoo_ticker"], []))["status"] != "OK"),
                    benchmark_last_dates={ticker: histories[ticker][-1]["date"]
                                          for ticker in DAILY_BENCHMARK_VENUES})
    from a_direct_run_support import daily_cache_gaps

    remaining = daily_cache_gaps(snapshot, now)
    if remaining:
        progress(f"Daily session verification: {len(remaining)} outstanding gaps")
        for key, item in remaining.items():
            progress(f"Daily session gap {key}: expected {item['expected']}, observed {item['observed']}")
    # Never publish a newly stamped cache if no selected candidate has a confirmed
    # prior session, or all benchmark histories are stale. A partial recovery can
    # still be used by the existing per-instrument scanner gate.
    if (selected and all(key in remaining for key in selected)
            or all(ticker in remaining for ticker in DAILY_BENCHMARK_VENUES)):
        raise ValueError("Daily session verification failed; retained previous snapshot")
    if research_observer is not None:
        # Explicit research callers only; use the full histories before they are discarded.
        research_observer(snapshot, instruments, histories, ranked, selected, now, check_earnings)
    save_snapshot(directory, snapshot)
    progress(f"Saved daily snapshot: regime {snapshot['regime']}, {len(selected)} shortlisted listings")
    return snapshot


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", choices=("weekly", "daily", "catch-up"))
    parser.add_argument("--directory", type=Path, default=DATA)
    args = parser.parse_args()
    if args.snapshot == "weekly":
        result = refresh_universe(args.directory)
    else:
        if args.snapshot == "daily" and load_snapshot(args.directory, "universe") is None:
            refresh_universe(args.directory)
        result = refresh_daily(args.directory, state_dir=Path("state/a-direct-live"),
                               catch_up=args.snapshot == "catch-up")
    print(f"{result['kind']}: {len(result['instruments'])} instruments")
