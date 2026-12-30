"""Prospective A-direct shadow research for six independent simulated books."""

import fcntl
import hashlib
import json
import math
import os
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zoneinfo import ZoneInfo

BOOKS = {
    "RAW-1": (False, False, False),
    "RAW-2": (False, False, True),
    "GEN-1": (True, False, False),
    "GEN-2": (True, False, True),
    "MIX-1": (False, True, False),
    "MIX-2": (False, True, True),
}
INITIAL_CASH = 21000.0
TRADE_READY = False
BROKER_VERIFIED = False
DEFAULT_STATE_DIR = Path("research/prospective-v5")
SCHEMA_VERSION = 2
MAX_HOLDING_SESSIONS = 15
NEAR_EXIT_FRACTION = .015
NEAR_EXIT_MAX_BAR_AGE = 45 * 60
BAR_SECONDS = 1800
POSITION_BUDGET = 3500


class StateConflict(RuntimeError):
    """The state changed while this run was computing its update."""


class InvalidState(ValueError):
    """Committed state failed integrity checks."""


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def checksum(data):
    return hashlib.sha256(data).hexdigest()


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data):
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def latest_reset_index(events):
    return next((index for index in range(len(events) - 1, -1, -1)
                 if events[index]["kind"] == "RESET"), -1)


class Ledger:
    def __init__(self, events):
        self.events = list(events)
        self.ids = set()
        previous = "GENESIS"
        for event in self.events:
            payload = {key: value for key, value in event.items() if key != "hash"}
            if (
                event["id"] in self.ids
                or event["prev"] != previous
                or event["hash"] != checksum(encode(payload))
                or event["trade_ready"] is not TRADE_READY
                or event["broker_verified"] is not BROKER_VERIFIED
            ):
                raise InvalidState("Invalid validation chain")
            self.ids.add(event["id"])
            previous = event["hash"]

    def append(self, kind, key, now, **data):
        if key in self.ids:
            return
        event = dict(
            id=key, kind=kind, prev=self.head,
            recorded_at=datetime.fromtimestamp(now, timezone.utc).isoformat(),
            trade_ready=TRADE_READY, broker_verified=BROKER_VERIFIED, **data,
        )
        event["hash"] = checksum(encode(event))
        self.events.append(event)
        self.ids.add(key)
        return event

    @property
    def active_events(self):
        return self.events[latest_reset_index(self.events) + 1:]

    @property
    def reset_time(self):
        index = latest_reset_index(self.events)
        if index != -1:
            return datetime.fromisoformat(self.events[index]["recorded_at"]).timestamp()

    @property
    def head(self):
        return self.events[-1]["hash"] if self.events else "GENESIS"


def book_state(entries, exits):
    active = {key: entry for key, entry in entries.items() if key not in exits}
    net = sum(event["net"] for event in exits.values())
    closed = len(exits)
    return dict(
        cash=INITIAL_CASH + net - sum(event["cost"] for event in active.values()),
        open_positions=active, closed=closed, net=net,
        winrate=sum(event["net"] > 0 for event in exits.values()) / closed if closed else None,
        expectancy=net / closed if closed else None,
    )


def portfolios_for(events):
    entries = defaultdict(dict)
    exits = defaultdict(dict)
    for event in events[latest_reset_index(events) + 1:]:
        if event["kind"] == "ENTRY":
            entries[event["book"]][event["signal_key"]] = event
        elif event["kind"] == "EXIT":
            exits[event["book"]][event["signal_key"]] = event
    return {book: book_state(entries[book], exits[book]) for book in BOOKS}


@dataclass
class Snapshot:
    revision: int
    ledger: Ledger
    portfolios: dict
    checkpoint: dict


class StateStore:
    """Publish immutable snapshots using a single atomic manifest pointer."""

    def __init__(self, directory):
        self.directory = Path(directory)

    @staticmethod
    def filenames(revision):
        return (
            f"validation.r{revision}.jsonl",
            f"portfolios.r{revision}.json",
            f"checkpoint.r{revision}.json",
        )

    def load(self):
        manifest_path = self.directory / "manifest.json"
        try:
            raw_manifest = manifest_path.read_bytes()
        except FileNotFoundError:
            legacy = self.directory / "validation.jsonl"
            lines = legacy.read_bytes().splitlines() if legacy.exists() else []
            ledger = Ledger(json.loads(line) for line in lines)
            return Snapshot(0, ledger, portfolios_for(ledger.events), {})
        try:
            manifest = json.loads(raw_manifest)
            revision = manifest["revision"]
            if manifest["schema_version"] != SCHEMA_VERSION or type(revision) is not int or revision < 1:
                raise InvalidState("Unsupported manifest schema or revision")
            payloads = []
            for name in self.filenames(revision):
                data = (self.directory / name).read_bytes()
                if checksum(data) != manifest["sha256"][name]:
                    raise InvalidState(f"Checksum mismatch for {name}")
                payloads.append(data)
            validation, portfolios, checkpoint = payloads
            ledger = Ledger(json.loads(line) for line in validation.splitlines())
            checkpoint = json.loads(checkpoint)
            portfolios = json.loads(portfolios)
            if checkpoint != self.checkpoint(revision, ledger, checkpoint["as_of"]):
                raise InvalidState("Checkpoint does not match the validation ledger")
            if portfolios != portfolios_for(ledger.events):
                raise InvalidState("Portfolios do not match the validation ledger")
            return Snapshot(revision, ledger, portfolios, checkpoint)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, InvalidState):
                raise
            raise InvalidState("Unreadable committed snapshot") from exc

    def reset(self, expected_revision, as_of):
        """Start all books afresh while retaining the hash-linked audit ledger."""
        current = self.load()
        if current.revision != expected_revision:
            raise StateConflict(f"Expected revision {expected_revision}, found {current.revision}")
        current.ledger.append("RESET", f"portfolio-reset:r{expected_revision + 1}", as_of,
                              previous_revision=expected_revision, initial_cash=INITIAL_CASH)
        return self.commit(expected_revision, current.ledger.events, as_of)

    @staticmethod
    def checkpoint(revision, ledger, as_of):
        if type(as_of) not in (int, float) or not math.isfinite(as_of):
            raise InvalidState("Invalid checkpoint time")
        return dict(
            schema_version=SCHEMA_VERSION, revision=revision, as_of=as_of,
            event_count=len(ledger.events), validation_head=ledger.head,
        )

    def commit(self, expected_revision, events, as_of):
        ledger = Ledger(events)
        portfolios = portfolios_for(ledger.events)
        self.directory.mkdir(parents=True, exist_ok=True)
        sync_directory(self.directory.parent)
        with (self.directory / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            current = self.load()
            if current.revision != expected_revision:
                raise StateConflict(f"Expected revision {expected_revision}, found {current.revision}")
            if ledger.events[:len(current.ledger.events)] != current.ledger.events:
                raise StateConflict("Validation history changed")
            if as_of < current.checkpoint.get("as_of", as_of):
                raise StateConflict("Run precedes the committed checkpoint")

            revision = current.revision + 1
            checkpoint = self.checkpoint(revision, ledger, as_of)
            payloads = (
                b"".join(encode(event) + b"\n" for event in ledger.events),
                encode(portfolios) + b"\n",
                encode(checkpoint) + b"\n",
            )
            hashes = {}
            for name, data in zip(self.filenames(revision), payloads):
                atomic_write(self.directory / name, data)
                hashes[name] = checksum(data)
            sync_directory(self.directory)
            manifest = dict(schema_version=SCHEMA_VERSION, revision=revision, sha256=hashes)
            atomic_write(self.directory / "manifest.json", encode(manifest) + b"\n")
            sync_directory(self.directory)
        return Snapshot(revision, ledger, portfolios, checkpoint)


def prior_fx(rows, day, currency):
    if currency == "EUR":
        return None
    rates = rows.get(currency, []) if isinstance(rows, dict) else rows if currency == "USD" else []
    return next((row for row in reversed(rates)
                 if datetime.fromtimestamp(row["ts"], timezone.utc).date().isoformat() < day), None)


def amount(price, quantity, currency, fx, buy):
    sign = 1 if buy else -1
    rate = 1 / fx["close"] if currency != "EUR" else 1
    buffer = .0025 if currency != "EUR" else 0
    fee = 2 if currency == "USD" else 3.9
    return quantity * price * rate * (1 + sign * .001) * (1 + sign * buffer) + sign * fee


def feed_key(signal):
    return signal.get("instrument_key", signal["symbol"])


def complete_bars(result, calendar, zone, now):
    quotes = result["indicators"]["quote"][0]
    groups = defaultdict(list)
    for index, timestamp in enumerate(result["timestamp"]):
        day = datetime.fromtimestamp(timestamp, zone).date().isoformat()
        if timestamp + BAR_SECONDS > now or not calendar.is_session(day):
            continue
        opened = int(calendar.session_open(day).timestamp())
        closed = int(calendar.session_close(day).timestamp())
        if not opened <= timestamp < closed or (timestamp - opened) % BAR_SECONDS:
            continue
        values = {key: quotes[key][index] for key in ("open", "high", "low", "close", "volume")}
        if not all(type(v) in (float, int) and math.isfinite(v) for v in values.values()):
            continue
        if not 0 < values["low"] <= min(values["open"], values["close"]):
            continue
        if max(values["open"], values["close"]) > values["high"] or values["volume"] < 0:
            continue
        groups[day].append(dict(ts=timestamp, day=day, **values))
    good = []
    for day, bars in sorted(groups.items()):
        bars.sort(key=lambda bar: bar["ts"])
        opened = int(calendar.session_open(day).timestamp())
        closed = int(calendar.session_close(day).timestamp())
        end = min(closed, opened + max(0, int((now - opened) // BAR_SECONDS)) * BAR_SECONDS)
        if [bar["ts"] for bar in bars] == list(range(opened, end, BAR_SECONDS)):
            good.extend(bars)
    return good


def find_signal(symbol, venue, currency, day, observed, daily, fx, now, smoke, *, explain=None):
    def reject(reason):
        if explain is not None:
            explain(reason)
        return None

    if not observed:
        return reject("NO_COMPLETE_INTRADAY_BARS")
    last = observed[-1]
    signal_ts = last["ts"] + BAR_SECONDS
    if not smoke and now - signal_ts > 900:
        return reject("INTRADAY_STALE")
    prior = sorted((bar for bar in daily if bar["date"] < day), key=lambda bar: bar["date"])
    if len(prior) < 65:
        return reject("DAILY_HISTORY_INSUFFICIENT")
    if currency != "EUR" and fx is None:
        return reject("FX_MISSING")
    import research_cooperative_market_report as market
    from research_structure_entry_v3 import financial
    from us_recovery_map import recovery_map
    price = last["close"]
    low = min(bar["low"] for bar in observed)
    high = max(bar["high"] for bar in observed)
    partial = dict(date=day, open=observed[0]["open"], high=high, low=low,
                   close=price, volume=sum(bar["volume"] for bar in observed))
    history = prior + [partial]
    recovery = recovery_map(history)
    stop = recovery["recent_10d_low_invalidation_reference_usd"]
    references = [recovery["first_friction_reference_usd"],
                  *(zone["low_usd"] for zone in recovery["historical_overhead_pivot_zones"])]
    levels = [value for value in references if value is not None and value > price]
    if not levels or stop is None or not 0 < stop < price:
        return reject("STRUCTURAL_LEVELS_MISSING")
    context = dict(symbol=symbol, venue=venue, currency=currency, session=day,
                   price=price, day_high=high, day_low=low, intraday_structure={"quality": False})
    target = market.structural_shadow_v2(history, price, min(levels), stop, currency, fx, context)["target"]
    assessment = financial(context, price, target, stop, fx)
    if assessment["financial_pass"]:
        if explain is not None:
            explain("SIGNAL")
        drop = low / prior[-1]["close"] - 1
        rebound = price / low - 1
        return dict(key=f"{symbol}:{signal_ts}", symbol=symbol, session=day, signal_ts=signal_ts,
                    price=price, target=target, stop=stop, drop=drop, rebound=rebound,
                    generator=drop <= -.01 and rebound >= .008, financial=assessment)
    return reject("FINANCIAL_BLOCK")


def collect_feeds(now, smoke):
    import exchange_calendars as xc
    import research_cooperative_market_report as market
    from research_structure_entry_v3 import GROUPS

    fx_rows = sorted(
        (row for row in market.chart("EURUSD=X", "6mo", "1d")
         if math.isfinite(row["close"]) and row["close"] > 0),
        key=lambda row: row["ts"],
    )
    feeds, signals, coverage = {}, [], []
    for venue, symbols in GROUPS.items():
        suffix, exchanges, currency, tz, *_ = market.VENUES[venue]
        zone = ZoneInfo(tz)
        calendar = xc.get_calendar("XNYS" if venue == "XNAS" else venue)
        today = datetime.fromtimestamp(now, zone).date().isoformat()
        for symbol in symbols.split():
            ticker = symbol + suffix
            meta, daily = market.daily(ticker, zone)
            result = market.get_json(
                market.CHART + market.urllib.parse.quote(ticker),
                {"range": "60d", "interval": "30m", "includePrePost": "false"},
            )["chart"]["result"][0]
            for identity in (meta, result["meta"]):
                if (identity["symbol"] != ticker or identity["currency"] != currency
                        or identity["exchangeName"] not in exchanges):
                    raise ValueError(f"Feed identity mismatch for {ticker}")
            bars = complete_bars(result, calendar, zone, now)
            feeds[symbol] = (bars, calendar, currency)
            coverage.append(dict(symbol=symbol, bars=len(bars)))
            day = bars[-1]["day"] if smoke and bars else today
            observed = [bar for bar in bars if bar["day"] == day]
            signal = find_signal(symbol, venue, currency, day, observed, daily,
                                 prior_fx(fx_rows, day, currency), now, smoke)
            if signal:
                signals.append(signal)
    return feeds, signals, coverage, fx_rows


def position_context(entry):
    return {field: entry.get(field) for field in
            ("sector", "market", "exchange", "market_regime", "relative_strength", "earnings_status")}


def close_positions(ledger, book, entries, exits, feeds, fx_rows, cutoff, now):
    for key, entry in entries.items():
        if key in exits:
            continue
        signal = entry["signal"]
        bars, calendar, currency = feeds[feed_key(signal)]
        for bar in bars:
            end = bar["ts"] + BAR_SECONDS
            if bar["ts"] < entry["fill_ts"] or end > cutoff:
                continue
            fx = prior_fx(fx_rows, bar["day"], currency)
            if currency != "EUR" and fx is None:
                break
            loss = bar["low"] <= signal["stop"]
            win = bar["high"] >= signal["target"]
            if bar["open"] <= signal["stop"] or bar["open"] >= signal["target"]:
                loss = bar["open"] <= signal["stop"]
                win = not loss
            age = len(calendar.sessions_in_range(entry["fill_day"], bar["day"]))
            timeout = age >= MAX_HOLDING_SESSIONS and end == calendar.session_close(bar["day"]).timestamp()
            if loss:
                outcome, price = "LOSS", min(bar["open"], signal["stop"])
            elif win:
                outcome, price = "WIN", max(bar["open"], signal["target"])
            elif timeout:
                outcome, price = "TIMEOUT", bar["close"]
            else:
                continue
            net = amount(price, entry["quantity"], currency, fx, buy=False) - entry["cost"]
            exits[key] = ledger.append("EXIT", f"{book}:exit:{key}", now, book=book,
                                       signal_key=key, exit_ts=end, net=net, outcome=outcome,
                                       exit_price=price, currency=currency, symbol=signal["symbol"],
                                       net_pct=100 * net / entry["cost"], **position_context(entry))
            break


def flag_near_exits(ledger, book, entries, exits, feeds, now, break_even=False):
    for key, entry in entries.items():
        if key in exits:
            continue
        signal = entry["signal"]
        bars, calendar, currency = feeds[feed_key(signal)]
        bar = next((bar for bar in reversed(bars) if bar["ts"] + BAR_SECONDS <= now), None)
        if bar is None or bar["ts"] < entry["fill_ts"]:
            continue
        observed_at = bar["ts"] + BAR_SECONDS
        if now - observed_at > NEAR_EXIT_MAX_BAR_AGE:
            continue
        price = bar["close"]
        if not signal["stop"] < price < signal["target"]:
            continue
        if break_even and bar["high"] >= entry["entry"] + (entry["entry"] - signal["stop"]):
            ledger.append(
                "MOVE_STOP_BE", f"{book}:move_stop_be:{key}", now,
                book=book, signal_key=key, symbol=signal["symbol"], price=price,
                currency=currency, new_stop=entry["entry"], observed_at=observed_at,
                **position_context(entry),
            )
        for trigger, level in (("TARGET", signal["target"]), ("STOP", signal["stop"])):
            gap = abs(level - price)
            if gap <= level * NEAR_EXIT_FRACTION:
                ledger.append(
                    "NEAR_EXIT", f"{book}:near_exit:{trigger}:{key}", now,
                    book=book, signal_key=key, symbol=signal["symbol"], trigger=trigger,
                    price=price, currency=currency, level=level, distance_pct=100 * gap / price,
                    observed_at=observed_at, **position_context(entry),
                )
        age = len(calendar.sessions_in_range(entry["fill_day"], bar["day"]))
        closes_at = calendar.session_close(bar["day"]).timestamp()
        if age >= MAX_HOLDING_SESSIONS and now < closes_at:
            ledger.append(
                "NEAR_EXIT", f"{book}:near_exit:TIME:{key}", now,
                book=book, signal_key=key, symbol=signal["symbol"], trigger="TIME",
                price=price, currency=currency, closes_at=closes_at, observed_at=observed_at,
                **position_context(entry),
            )


def advance_book(ledger, book, feeds, fx_rows, now, *, market_data=None, diagnostics=None):
    from research_a_direct_v5 import SECTORS
    from research_structure_entry_v3 import financial

    dynamic = market_data is not None
    if dynamic:
        from a_direct_hourly import MIN_RR, RISK_BUDGET, adverse_gap, legacy_instruments
        from a_direct_universe import atr14

        legacy = legacy_instruments()

        def metadata(signal):
            key = feed_key(signal)
            row = legacy.get(key, {})
            return market_data.get(row.get("instrument_key", key), row)

        def sector_of(entry):
            return entry.get("sector") or metadata(entry["signal"]).get("sector", "UNKNOWN")

        regime = diagnostics["regime"]

    required, priority, cap = BOOKS[book]
    events = ledger.active_events
    history = [event for event in events if event.get("book") == book]
    entries = {event["signal_key"]: event for event in history if event["kind"] == "ENTRY"}
    exits = {event["signal_key"]: event for event in history if event["kind"] == "EXIT"}
    if dynamic:
        # Keep legacy ledger hashes intact. Resolve missing metadata only in the working copy.
        for key, entry in entries.items():
            row = metadata(entry["signal"])
            entries[key] = {
                "sector": row.get("sector", "UNKNOWN"), "market": row.get("market"),
                "exchange": row.get("exchange"), "relative_strength": row.get("relative_strength"),
                "market_regime": "UNKNOWN", "earnings_status": row.get("earnings_status", "unknown"),
                **entry,
            }
    decided = {event["signal_key"] for event in history if event["kind"] in ("ENTRY", "REJECT")}
    pending = []
    for event in events:
        if event["kind"] != "SIGNAL":
            continue
        signal = event["signal"]
        if signal["key"] in decided or (required and not signal["generator"]):
            continue
        bars, _, currency = feeds.get(feed_key(signal), ([], None, None))
        bar = next((bar for bar in bars if bar["ts"] >= signal["signal_ts"]), None)
        if bar:
            pending.append((signal, bar, currency))
    pending.sort(key=lambda item: (
        item[1]["ts"],
        -item[0].get("rank", metadata(item[0]).get("rank", 0)) if dynamic else 0,
        priority and not item[0]["generator"],
        -item[0]["financial"]["net_rr"], item[0]["symbol"], item[0]["key"],
    ))
    for signal, bar, currency in pending:
        timestamp, price = bar["ts"], bar["open"]
        close_positions(ledger, book, entries, exits, feeds, fx_rows, timestamp, now)
        key = signal["key"]
        fx = prior_fx(fx_rows, bar["day"], currency)
        if currency != "EUR" and fx is None:
            continue
        position_fields = {}
        if dynamic:
            row = metadata(signal)
            daily = [point for point in row.get("bars", []) if point["date"] < bar["day"]]
            symbol_bars = feeds[feed_key(signal)][0]
            session = [point for point in symbol_bars if point["day"] == bar["day"] and point["ts"] <= timestamp]
            # Exits use the last valid data. Fresh indicators are required to take new risk.
            if diagnostics["freshness"] != "fresh" or len(daily) < 15 or row.get("earnings_status") == "blackout":
                continue
            if diagnostics.get("daily_session_validation"):
                from a_direct_run_support import prior_session_evidence
                calendar = feeds[feed_key(signal)][1]
                if prior_session_evidence(calendar, bar["day"], daily)["status"] != "OK":
                    continue
            observed_low = min([price, *(point["low"] for point in session if point["ts"] < timestamp)])
            if adverse_gap(session[0]["open"], observed_low, daily, atr14(daily)):
                ledger.append("REJECT", f"{book}:reject:{key}", now, book=book,
                              signal_key=key, reason="ADVERSE_GAP")
                continue
            position_fields = {field: row.get(field) for field in ("market", "exchange", "relative_strength")}
            position_fields.update(
                sector=row.get("sector", "UNKNOWN"), market_regime=regime,
                earnings_status=row.get("earnings_status", "unknown"),
            )
        assessment = {"financial_pass": False}
        if signal["stop"] < price < signal["target"]:
            context = dict(currency=currency, intraday_structure={"quality": False})
            if dynamic:
                context["position_budget_eur"] = RISK_BUDGET[regime]
            assessment = financial(context, price, signal["target"], signal["stop"], fx)
            if dynamic:
                assessment["financial_pass"] &= assessment["net_rr"] >= MIN_RR[regime]
        state = book_state(entries, exits)
        open_entries = state["open_positions"].values()
        active = [event["signal"]["symbol"] for event in open_entries]
        duplicate = (
            any(metadata(event["signal"]).get("instrument_key", feed_key(event["signal"]))
                == metadata(signal).get("instrument_key", feed_key(signal)) for event in open_entries)
            if dynamic else signal["symbol"] in active
        )
        if not assessment["financial_pass"]:
            reason = "SKIPPED_RECHECK_FAIL"
        elif duplicate:
            reason = "DUPLICATE"
        elif dynamic and any(sector_of(event) == position_fields["sector"] for event in open_entries):
            reason = "SECTOR_CAP"
        elif not dynamic and cap and sum(SECTORS[symbol] == SECTORS[signal["symbol"]] for symbol in active) >= 2:
            reason = "SECTOR_CAP"
        elif len(active) >= 6 or state["cash"] < (RISK_BUDGET[regime] if dynamic else POSITION_BUDGET):
            reason = "CAPACITY"
        else:
            quantity = assessment["quantity"]
            cost = amount(price, quantity, currency, fx, buy=True)
            entries[key] = ledger.append(
                "ENTRY", f"{book}:entry:{key}", now, book=book, signal_key=key, signal=signal,
                fill_ts=timestamp, fill_day=bar["day"], quantity=quantity, cost=cost,
                entry=price, currency=currency, recheck=assessment, **position_fields,
            )
            continue
        ledger.append("REJECT", f"{book}:reject:{key}", now, book=book, signal_key=key, reason=reason)
    close_positions(ledger, book, entries, exits, feeds, fx_rows, now, now)
    flag_near_exits(ledger, book, entries, exits, feeds, now, break_even=dynamic)


def run(*, state_dir=None, smoke=False, now=None, cache_dir=None):
    """Collect observations, advance all books and publish one complete revision."""
    if now is None:
        now = datetime.now(timezone.utc).timestamp()
    if smoke:
        with TemporaryDirectory(prefix="prospective-smoke-") as directory:
            return run_shadow(StateStore(directory), now, smoke=True)
    return run_shadow(StateStore(DEFAULT_STATE_DIR if state_dir is None else state_dir), now, smoke=False, cache_dir=cache_dir)


def run_shadow(store, now, smoke, cache_dir=None):
    from time import monotonic

    started = monotonic()
    current = store.load()
    ledger = current.ledger
    market_data = diagnostics = None
    if cache_dir is None:
        feeds, signals, coverage, fx_rows = collect_feeds(now, smoke)
    else:
        from a_direct_hourly import collect_cached

        feeds, signals, coverage, fx_rows, market_data, diagnostics = collect_cached(current, now, cache_dir)
    if smoke:
        if len(feeds) != 24 or any(not bars for bars, _, _ in feeds.values()):
            raise ValueError("Smoke run requires all 24 feeds")
        ledger.append("SMOKE_TEST", "smoke-test", now, synthetic=True)
    reset_time = ledger.reset_time
    for signal in signals:
        # A previous bar observed again after a reset must not restart the old book.
        if reset_time is None or signal["signal_ts"] > reset_time:
            ledger.append("SIGNAL", signal["key"], now, signal=signal)
    for book in BOOKS:
        advance_book(ledger, book, feeds, fx_rows, now, market_data=market_data, diagnostics=diagnostics)
    snapshot = store.commit(current.revision, ledger.events, now)
    return dict(
        summary={book: {key: state[key] for key in ("closed", "net", "winrate", "expectancy")}
                 for book, state in snapshot.portfolios.items()},
        coverage=coverage, diagnostics=diagnostics, duration_seconds=round(monotonic() - started, 3),
        events=len(snapshot.ledger.events), revision=snapshot.revision,
        trade_ready=TRADE_READY, broker_verified=BROKER_VERIFIED,
    )


def main():
    from a_direct_universe import DATA

    smoke = os.getenv("PROSPECTIVE_SMOKE") == "1"
    result = run(smoke=smoke, cache_dir=DATA)
    atomic_write(Path("prospective-summary.json"), encode(result) + b"\n")
    print("PROSPECTIVE_MANUAL_SHADOW_REPORT", json.dumps(result["summary"]))


if __name__ == "__main__":
    main()
