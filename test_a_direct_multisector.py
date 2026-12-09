"""Deterministic coverage for cached, cross-market A-direct runs."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import a_direct_hourly as hourly
import a_direct_universe as universe
import publish_a_direct_shadow as publisher
import research_prospective_a_direct as engine
from test_prospective_state import DAY, FX, NOW, bar, feed, signal

SEED = Path(__file__).with_name("state") / "a-direct-pilot-r6"


def history(count=220, step=.2):
    start = date(2026, 1, 1)
    return [dict(date=(start + timedelta(days=index)).isoformat(), open=close, low=close-1,
                 high=close+1, close=close, volume=200_000.)
            for index in range(count) for close in (100 + index * step,)]


def candidate(ticker, exchange, sector="Technology", **details):
    row = universe.instrument(ticker, exchange, ticker, sector)
    return dict(row, atr=3., rank=1., relative_strength=.1, earnings_status="unknown",
                bars=history(70), **details)


def snapshot(kind, instruments, **fields):
    return dict(schema_version=1, kind=kind, generated_at=NOW - 3600, instruments=instruments, **fields)


class UniverseTests(unittest.TestCase):
    def test_deduplication_by_listing_and_gics(self):
        us = universe.instrument("ABC", "XNAS", "ABC US", "Technology")
        eu = universe.instrument("ABC.AS", "XAMS", "ABC EU", "Industrials")
        rows = universe.merge_universes({"SP500": [us], "NASDAQ100": [us], "AEX": [eu]})
        self.assertEqual(list(rows), ["XAMS:ABC", "XNAS:ABC"])
        self.assertEqual(rows["XNAS:ABC"]["indices"], ["SP500", "NASDAQ100"])
        self.assertEqual(rows["XAMS:ABC"]["yahoo_ticker"], "ABC.AS")
        self.assertEqual(set(map(universe.sector_name, universe.SECTOR_ALIASES)), set(universe.SECTORS))
        self.assertEqual(len(universe.SECTORS), 11)

    def test_batched_yahoo_retries_only_missing_tickers(self):
        import pandas as pd

        names = [f"A{i}" for i in range(61)]
        sizes = []

        def download(tickers, **options):
            sizes.append(len(tickers))
            self.assertEqual(options["threads"], 4)
            names_returned = tickers[:-1] if len(tickers) > 1 else tickers
            row = pd.DataFrame([[3, 4, 2, 3, 100]], index=pd.to_datetime(["2026-11-27"]),
                               columns=["Open", "High", "Low", "Close", "Volume"])
            return pd.concat({ticker: row for ticker in names_returned}, axis=1)

        result = universe.batch_daily(names, download=download, pause=lambda _: None)
        self.assertEqual(list(result), names)
        self.assertEqual(sizes, [60, 1, 1])

    def test_regime_and_regional_rank_with_earnings_blackout(self):
        bull = history()
        bear = history(step=-.2)
        eu = universe.BENCHMARKS["EU"]
        benchmarks = {"SPY": bull, "QQQ": bull, eu: bull, "^VIX": [{"close": 19}]}
        self.assertEqual(universe.regime_for(benchmarks), "RISK_ON")
        self.assertEqual(universe.regime_for(dict(benchmarks, QQQ=bear)), "CAUTION")
        self.assertEqual(universe.regime_for({**benchmarks, "^VIX": [{"close": 31}]}), "RISK_OFF")
        instruments = {}
        histories = dict(benchmarks)
        for exchange in ("XAMS", "XNAS"):
            for index in range(3):
                row = universe.instrument(f"C{index}", exchange, "Equity", "Technology")
                instruments[row["instrument_key"]] = row
                histories[row["yahoo_ticker"]] = history(step=.22 + .02 * index)
        ranked = universe.rank_candidates(instruments, histories, {"USD": 1.1})
        shortlist = universe.select_shortlist(
            ranked, NOW, lambda row, _: "blackout" if row["yahoo_ticker"].startswith("C2") else "unknown"
        )
        self.assertEqual(list(shortlist), ["XAMS:C1", "XAMS:C0", "XNAS:C1", "XNAS:C0"])
        self.assertTrue(all(row["earnings_status"] == "unknown" for row in shortlist.values()))

    def test_daily_refresh_persists_valid_fx_and_candidates(self):
        rows = [universe.instrument("ABC", "XNAS", "ABC US", "Technology"),
                universe.instrument("ABC", "XAMS", "ABC EU", "Industrials")]
        rows[0]["indices"] = ["SP500", "NASDAQ100"]
        rows[1]["indices"] = ["STOXX600", "AEX", "DAX"]
        instruments = {row["instrument_key"]: row for row in rows}
        histories = {ticker: history() for ticker in ("SPY", "QQQ", universe.BENCHMARKS["EU"], "ABC", "ABC.AS")}
        histories["^VIX"] = [dict(date="2026-11-27", close=18)]
        histories["EURUSD=X"] = [dict(date="2026-11-27", close=1.1)]
        with TemporaryDirectory() as directory:
            directory = Path(directory)
            universe.save_snapshot(directory, snapshot("universe", instruments))
            result = universe.refresh_daily(directory, NOW, download=lambda _: histories,
                                           check_earnings=lambda row, _: "unknown")
            self.assertEqual(result["regime"], "RISK_ON")
            self.assertEqual(set(result["shortlist"]), set(instruments))
            self.assertEqual(result["fx"]["USD"][0]["close"], 1.1)
            self.assertEqual(universe.load_snapshot(directory, "daily", NOW), result)

    def test_invalid_daily_uses_previous_and_flags_stale(self):
        row = candidate("ABC", "XNAS")
        with TemporaryDirectory() as directory:
            directory = Path(directory)
            prior = snapshot("daily", {"XNAS:ABC": row}, shortlist=["XNAS:ABC"],
                             regime="CAUTION", fx={"USD": FX})
            prior["generated_at"] = NOW - 27 * 3600
            universe.save_snapshot(directory, prior)
            universe.save_snapshot(directory, dict(prior, generated_at=NOW))
            (directory / "daily.latest.json").write_text("bad snapshot")
            self.assertEqual(universe.load_snapshot(directory, "daily", NOW), prior)
            state = engine.StateStore(directory / "books").load()
            _, _, _, _, _, diagnostics = hourly.collect_cached(state, NOW, directory, fetch=lambda row: {})
            self.assertEqual(diagnostics["freshness"], "stale")

    def test_weekly_source_failure_retains_previous(self):
        row = candidate("ABC", "XNAS")
        row["indices"] = [*universe.SOURCES, "STOXX600"]
        previous = snapshot("universe", {"XNAS:ABC": row})
        with TemporaryDirectory() as directory:
            directory = Path(directory)
            universe.save_snapshot(directory, previous)
            with patch.object(universe, "listed_us_exchanges", side_effect=OSError("test outage")):
                self.assertEqual(universe.refresh_universe(directory), previous)

    def test_gap_and_deep_pullback(self):
        bars = [dict(high=104, close=100)] * 20
        self.assertTrue(hourly.adverse_gap(96.9, 100, bars, 2))
        self.assertTrue(hourly.adverse_gap(100, 97.9, bars, 2))
        self.assertFalse(hourly.adverse_gap(97, 98, bars, 2))


class PortfolioTests(unittest.TestCase):
    def test_exit_precedes_ranked_entry_and_sector_cap(self):
        ledger = engine.Ledger([])
        old = signal("NVDA", timestamp=NOW-3600)
        ledger.append("ENTRY", "old", NOW-3600, book="RAW-1", signal_key=old["key"], signal=old,
                      fill_ts=NOW-3600, fill_day=DAY, quantity=30, cost=3000, entry=100)
        fresh = {}
        feeds = {"NVDA": feed([bar(NOW-3600, high=120)])}
        for symbol, rank in (("AMD", .1), ("AVGO", .2)):
            row = candidate(symbol, "XNAS")
            row.update(rank=rank, bars=[dict(high=101, low=99, close=100) for _ in range(20)])
            # Guard consumes only cache bars strictly preceding the fill session.
            for point in row["bars"]:
                point["date"] = "2026-11-27"
            key = row["instrument_key"]
            fresh[key] = row
            item = signal(symbol, rr=10 if symbol == "AMD" else 3)
            item.update(instrument_key=key)
            ledger.append("SIGNAL", item["key"], NOW, signal=item)
            feeds[key] = feed()
        engine.advance_book(ledger, "RAW-1", feeds, {"USD": FX}, NOW, market_data=fresh,
                            diagnostics={"regime": "CAUTION", "freshness": "fresh"})
        actions = [e for e in ledger.events[3:] if e.get("book") == "RAW-1"]
        self.assertEqual([e["kind"] for e in actions], ["EXIT", "ENTRY", "REJECT"])
        entry = actions[1]
        self.assertEqual(entry["signal"]["symbol"], "AVGO")
        self.assertEqual(entry["sector"], "Information Technology")
        self.assertEqual(entry["market_regime"], "CAUTION")
        self.assertEqual(entry["earnings_status"], "unknown")
        self.assertLess(entry["cost"], 2625)
        self.assertEqual(actions[2]["reason"], "SECTOR_CAP")

    def test_break_even_dedup_and_dutch_rendering(self):
        entry = next(iter(engine.StateStore(SEED).load().portfolios["GEN-1"]["open_positions"].values()))
        entry = dict(entry, fill_ts=NOW-1800, fill_day=DAY)
        key = entry["signal_key"]
        bars = [bar(high=entry["entry"] + (entry["entry"] - entry["signal"]["stop"]) - .01, close=131)]
        feeds = {"NVDA": feed(bars)}
        ledger = engine.Ledger([])
        engine.flag_near_exits(ledger, "GEN-1", {key: entry}, {}, feeds, NOW, break_even=True)
        self.assertFalse(ledger.events)
        bars[0]["high"] += .02
        engine.flag_near_exits(ledger, "GEN-1", {key: entry}, {}, feeds, NOW, break_even=True)
        with TemporaryDirectory() as directory:
            store = engine.StateStore(directory)
            store.commit(0, ledger.events, NOW)
            reloaded = store.load().ledger
            engine.flag_near_exits(reloaded, "GEN-1", {key: entry}, {}, feeds, NOW+1, break_even=True)
        self.assertEqual([event["kind"] for event in reloaded.events], ["MOVE_STOP_BE"])
        event = reloaded.events[0]
        self.assertEqual(event["new_stop"], entry["entry"])
        self.assertIn("STOP NAAR BREAK-EVEN: NVDA (GEN-1)", publisher.action_detail(event))
        self.assertIn("USD 129.28", publisher.action_detail(event))

    def test_hourly_budget_with_44_cached_names_and_legacy_positions(self):
        import exchange_calendars as xc

        now = datetime(2026, 12, 9, 15, 5, tzinfo=timezone.utc).timestamp()
        instruments = {}
        for exchange in ("XAMS", "XNAS"):
            for index, sector in enumerate(universe.SECTORS):
                for slot in range(2):
                    row = candidate(f"T{index}{slot}", exchange, sector)
                    instruments[row["instrument_key"]] = row
        snapshot_data = dict(snapshot("daily", instruments, shortlist=list(instruments),
                                      regime="RISK_ON", fx={"USD": FX}), generated_at=now - 3600)
        seen = []

        def fetch(row):
            seen.append(row["yahoo_ticker"])
            time.sleep(.015)  # Simulated provider latency, no network.
            _, codes, name, currency = universe.EXCHANGES[row["exchange"]]
            calendar = xc.get_calendar(name)
            opened = int(calendar.session_open("2026-12-09").timestamp())
            price = {"NVDA": 132, "MSFT": 455}.get(row["yahoo_ticker"], 100)
            values = dict(open=price, high=price+1, low=price-1, close=price, volume=10)
            return dict(timestamp=[opened], meta=dict(exchangeName=codes[0],
                        currency=currency, symbol=row["yahoo_ticker"]),
                        indicators={"quote": [{k: [v] for k, v in values.items()}]})

        with TemporaryDirectory() as directory:
            root = Path(directory)
            state = root / "state"
            shutil.copytree(SEED, state)
            universe.save_snapshot(root, snapshot_data)
            original = hourly.collect_cached
            timings = []
            for offset in range(3):
                with patch.object(hourly, "collect_cached", side_effect=lambda s, t, d: original(s, t, d, fetch=fetch)):
                    started = time.monotonic()
                    result = engine.run(state_dir=state, cache_dir=root, now=now + offset)
                    timings.append(time.monotonic() - started)
            self.assertEqual(result["revision"], 9)
            # Archived v2 file contents are never rewritten during migration.
            self.assertEqual((state/"validation.r6.jsonl").read_bytes(),
                             (SEED/"validation.r6.jsonl").read_bytes())
            self.assertEqual(engine.StateStore(state).load().portfolios["GEN-1"]["open_positions"].keys(),
                             engine.StateStore(SEED).load().portfolios["GEN-1"]["open_positions"].keys())
        self.assertEqual(set(seen) & {"NVDA", "MSFT"}, {"NVDA", "MSFT"})
        self.assertEqual(len(set(seen)), 46)
        self.assertLess(max(timings), 10)
        print("Cached hourly timing with 44 candidates + 2 legacy positions:",
              ", ".join(f"{elapsed:.3f}s" for elapsed in timings))
