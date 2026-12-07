"""Deterministic acceptance checks for prospective A-direct state and replay."""

import json
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import research_prospective_a_direct as engine

DAY = "2026-11-30"
NOW = int(datetime(2026, 11, 30, 21, tzinfo=timezone.utc).timestamp())
FX = [{"ts": NOW - 86400, "close": 1.1}]


def signal(symbol, generator=True, rr=4, timestamp=NOW - 1800):
    return dict(key=f"{symbol}:{timestamp}", symbol=symbol, session=DAY,
                signal_ts=timestamp, price=100, target=120, stop=97,
                generator=generator, financial={"net_rr": rr})


def bar(timestamp=NOW - 1800, **changes):
    return dict(dict(ts=timestamp, day=DAY, open=100, low=99, high=101, close=100, volume=100),
                **changes)


class Session:
    def session_open(self, day):
        return datetime.fromtimestamp(NOW - 3600, timezone.utc)

    def session_close(self, day):
        return datetime.fromtimestamp(NOW, timezone.utc)

    def is_session(self, day):
        return day == DAY

    def sessions_in_range(self, start, end):
        return range(1)


def feed(rows=None, currency="USD", calendar=None):
    return ([bar()] if rows is None else rows, calendar or Session(), currency)


class Acceptance(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = engine.StateStore(self.root / "state")
        self.ledger = engine.Ledger([])

    def record(self, *signals):
        for item in signals:
            self.ledger.append("SIGNAL", item["key"], NOW, signal=item)

    def advance(self, book, feeds, fx=FX):
        engine.advance_book(self.ledger, book, feeds, fx, NOW)
        return [event for event in self.ledger.events if event.get("book") == book]

    def test_01_PERSISTENT_RECOVERY(self):
        self.record(signal("NVDA"))
        self.advance("RAW-1", {"NVDA": feed()})
        first = self.store.commit(0, self.ledger.events, NOW)
        original = (self.store.directory / "manifest.json").read_bytes()
        self.record(signal("AMD"))
        write = engine.atomic_write

        def crash_before_manifest(path, data):
            if path.name == "manifest.json":
                raise OSError("simulated crash before manifest publication")
            write(path, data)

        with patch.object(engine, "atomic_write", side_effect=crash_before_manifest):
            with self.assertRaisesRegex(OSError, "simulated crash"):
                self.store.commit(1, self.ledger.events, NOW + 1)
        self.assertEqual((self.store.directory / "manifest.json").read_bytes(), original)
        self.assertTrue(all((self.store.directory / name).is_file()
                            for name in engine.StateStore.filenames(2)))
        reopened = engine.StateStore(self.store.directory)
        recovered = reopened.load()
        self.assertEqual(recovered.revision, 1)
        self.assertEqual(recovered.ledger.events, first.ledger.events)
        self.assertEqual(recovered.portfolios, first.portfolios)
        self.assertEqual(recovered.checkpoint, first.checkpoint)
        self.assertEqual(reopened.commit(1, self.ledger.events, NOW + 1).revision, 2)
        self.assertEqual(reopened.load().ledger.events, self.ledger.events)

    def test_02_OPTIMISTIC_LOCKING(self):
        other = engine.StateStore(self.store.directory)
        stale = other.load()
        self.record(signal("NVDA"))
        with patch.object(engine.fcntl, "flock", wraps=engine.fcntl.flock) as lock:
            self.store.commit(0, self.ledger.events, NOW)
            lock.assert_called_once()
            self.assertEqual(lock.call_args.args[1], engine.fcntl.LOCK_EX)
        with self.assertRaises(engine.StateConflict):
            other.commit(stale.revision, stale.ledger.events, NOW)
        self.assertEqual(other.load().ledger.events, self.ledger.events)
        with self.assertRaises(engine.StateConflict):
            other.commit(1, self.ledger.events, NOW - 1)

    def test_03_LEDGER_INTEGRITY(self):
        self.record(signal("NVDA"))
        self.store.commit(0, self.ledger.events, NOW)
        validation = self.store.directory / "validation.r1.jsonl"
        altered = validation.read_bytes().replace(b"NVDA", b"FAKE")
        validation.write_bytes(altered)
        with self.assertRaisesRegex(engine.InvalidState, "Checksum mismatch"):
            self.store.load()
        manifest_path = self.store.directory / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["sha256"][validation.name] = engine.checksum(altered)
        manifest_path.write_bytes(engine.encode(manifest))
        with self.assertRaisesRegex(engine.InvalidState, "Invalid validation chain"):
            self.store.load()

    def test_04_LEGACY_MIGRATION(self):
        self.record(signal("NVDA"))
        self.store.directory.mkdir()
        legacy = self.store.directory / "validation.jsonl"
        original = engine.encode(self.ledger.events[0]) + b"\n"
        legacy.write_bytes(original)
        legacy_state = self.store.load()
        self.assertEqual(legacy_state.revision, 0)
        self.store.commit(0, legacy_state.ledger.events, NOW)
        self.assertEqual(self.store.load().ledger.events, self.ledger.events)
        self.assertEqual(legacy.read_bytes(), original)

    def test_05_IDEMPOTENT_REPLAY(self):
        item = signal("NVDA")
        self.record(item, item)
        self.advance("RAW-1", {"NVDA": feed()})
        self.store.commit(0, self.ledger.events, NOW)
        self.ledger = self.store.load().ledger
        before = self.ledger.events[:]
        self.record(item)
        self.advance("RAW-1", {"NVDA": feed()})
        self.assertEqual(self.ledger.events, before)
        self.assertEqual([event["kind"] for event in before], ["SIGNAL", "ENTRY"])

    def test_06_SIX_BOOKS_AND_GENERATOR_GATE(self):
        self.record(signal("NVDA", False), signal("AMZN"))
        feeds = {symbol: feed() for symbol in ("NVDA", "AMZN")}
        for book in engine.BOOKS:
            result = self.advance(book, feeds)
            selected = [event["signal"]["symbol"] for event in result]
            self.assertEqual(set(selected), {"AMZN"} if book.startswith("GEN") else {"NVDA", "AMZN"})
        snapshot = self.store.commit(0, self.ledger.events, NOW)
        self.assertEqual(set(snapshot.portfolios), {"RAW-1", "RAW-2", "GEN-1", "GEN-2", "MIX-1", "MIX-2"})
        self.assertEqual(engine.INITIAL_CASH, 21000.0)
        self.assertTrue(all(not event["trade_ready"] and not event["broker_verified"]
                            for event in snapshot.ledger.events))

    def test_07_MIX_PRIORITY_AND_SECTOR_CAP(self):
        self.record(signal("NVDA", False, 6), signal("AMD", True, 5), signal("AVGO", True, 4))
        feeds = {symbol: feed() for symbol in ("NVDA", "AMD", "AVGO")}
        raw = self.advance("RAW-2", feeds)
        mix = self.advance("MIX-2", feeds)
        self.assertEqual([event["signal"]["symbol"] for event in raw[:2]], ["NVDA", "AMD"])
        self.assertEqual([event["signal"]["symbol"] for event in mix[:2]], ["AMD", "AVGO"])
        self.assertEqual(raw[-1]["reason"], "SECTOR_CAP")
        self.assertEqual(mix[-1]["reason"], "SECTOR_CAP")

    def test_08_PORTFOLIO_CAPACITY_AND_DUPLICATES(self):
        symbols = ["NVDA", "AMD", "AMZN", "MSFT", "META", "CAT", "IBM"]
        self.record(*(signal(symbol, rr=12 - index) for index, symbol in enumerate(symbols)))
        self.record(signal("NVDA", timestamp=NOW - 3600, rr=8))
        events = self.advance("RAW-1", {symbol: feed() for symbol in symbols})
        state = engine.portfolios_for(self.ledger.events)["RAW-1"]
        self.assertEqual(len(state["open_positions"]), 6)
        self.assertEqual([event["reason"] for event in events if event["kind"] == "REJECT"],
                         ["DUPLICATE", "CAPACITY"])
        self.assertAlmostEqual(state["cash"], 21000.0 - sum(
            event["cost"] for event in state["open_positions"].values()))

    def test_09_NEXT_BAR_RECHECK_AND_FX(self):
        self.record(signal("NVDA"))
        self.assertEqual(self.advance("RAW-1", {"NVDA": feed([bar(NOW - 3600)])}), [])
        same_day_fx = [{"ts": NOW, "close": 1.1}]
        self.assertEqual(self.advance("RAW-1", {"NVDA": feed()}, same_day_fx), [])
        events = self.advance("RAW-1", {"NVDA": feed([bar(open=121, high=123)])})
        self.assertEqual([(event["kind"], event["reason"]) for event in events],
                         [("REJECT", "SKIPPED_RECHECK_FAIL")])

    def test_10_EXIT_ACCOUNTING(self):
        class FifteenthSession(Session):
            def sessions_in_range(self, start, end):
                return range(15)

        cases = (
            ("NVDA", "LOSS", 97, bar(low=96, high=121), Session()),
            ("AMD", "WIN", 121, bar(open=121, high=122), Session()),
            ("AVGO", "TIMEOUT", 101, bar(close=101), FifteenthSession()),
        )
        for symbol, _, _, _, _ in cases:
            self.record(signal(symbol, timestamp=NOW - 3600))
        feeds = {symbol: feed([bar(NOW - 3600), exit_bar], calendar=calendar)
                 for symbol, _, _, exit_bar, calendar in cases}
        events = self.advance("RAW-1", feeds)
        entries = {event["signal"]["symbol"]: event for event in events if event["kind"] == "ENTRY"}
        exits = {event["signal_key"]: event for event in events if event["kind"] == "EXIT"}
        for symbol, outcome, price, _, _ in cases:
            entry = entries[symbol]
            exit_event = exits[entry["signal_key"]]
            self.assertEqual(exit_event["outcome"], outcome)
            self.assertAlmostEqual(exit_event["net"],
                                   engine.amount(price, entry["quantity"], "USD", FX[0], False) - entry["cost"])
        state = engine.portfolios_for(self.ledger.events)["RAW-1"]
        self.assertEqual(state["open_positions"], {})
        self.assertAlmostEqual(state["cash"], 21000.0 + sum(event["net"] for event in exits.values()))

    def test_11_COMPLETE_SESSION_BARS(self):
        def quotes(*times):
            fields = {"open": 100, "high": 101, "low": 99, "close": 100, "volume": 10}
            return {"timestamp": list(times), "indicators": {
                "quote": [{key: [value] * len(times) for key, value in fields.items()}],
            }}

        zone = timezone.utc
        first, second = NOW - 3600, NOW - 1800
        self.assertEqual(len(engine.complete_bars(quotes(first, second), Session(), zone, NOW)), 2)
        self.assertEqual(engine.complete_bars(quotes(second), Session(), zone, NOW), [])
        self.assertEqual(engine.complete_bars(quotes(first, first, second), Session(), zone, NOW), [])
        self.assertEqual(len(engine.complete_bars(quotes(first, second), Session(), zone, second)), 1)

    def test_12_SMOKE_ISOLATION(self):
        import exchange_calendars as xc
        import research_cooperative_market_report as market
        from research_structure_entry_v3 import GROUPS

        self.record(signal("NVDA"))
        self.advance("RAW-1", {"NVDA": feed()})
        self.store.commit(0, self.ledger.events, NOW)
        self.store.commit(1, self.ledger.events, NOW + 1)
        default = self.store.directory
        before = {path.name: path.read_bytes() for path in default.iterdir()}
        ticks = {}
        for venue, symbols in GROUPS.items():
            suffix, exchanges, currency, *_ = market.VENUES[venue]
            calendar = xc.get_calendar("XNYS" if venue == "XNAS" else venue)
            for symbol in symbols.split():
                ticker = symbol + suffix
                ticks[ticker] = (calendar, dict(symbol=ticker, currency=currency, exchangeName=exchanges[0]))

        def daily(ticker, zone):
            date = datetime.fromisoformat(DAY).date()
            history = [dict(date=(date - timedelta(days=offset)).isoformat(), open=103,
                            high=120, low=99, close=103, volume=1000)
                       for offset in range(70, 0, -1)]
            return ticks[ticker][1], history

        def intraday(url, params):
            ticker = market.urllib.parse.unquote(url.removeprefix(market.CHART))
            calendar, meta = ticks[ticker]
            times = list(range(int(calendar.session_open(DAY).timestamp()),
                               int(calendar.session_close(DAY).timestamp()), 1800))
            fields = dict(open=100, high=101, low=99, close=100, volume=100)
            return {"chart": {"result": [dict(meta=meta, timestamp=times, indicators={
                "quote": [{key: [value] * len(times) for key, value in fields.items()}],
            })]}}

        with (
            patch.object(engine, "DEFAULT_STATE_DIR", default),
            patch.object(market, "chart", return_value=FX) as fx,
            patch.object(market, "daily", side_effect=daily) as daily_calls,
            patch.object(market, "get_json", side_effect=intraday) as intraday_calls,
            patch.object(engine, "atomic_write", wraps=engine.atomic_write) as writes,
        ):
            result = engine.run(now=NOW, smoke=True)

        fx.assert_called_once_with("EURUSD=X", "6mo", "1d")
        self.assertEqual(daily_calls.call_count, 24)
        self.assertEqual(intraday_calls.call_count, 24)
        self.assertEqual({call.args[0] for call in daily_calls.call_args_list}, set(ticks))
        self.assertEqual({call.args[0] for call in intraday_calls.call_args_list},
                         {market.CHART + market.urllib.parse.quote(ticker) for ticker in ticks})
        self.assertEqual(len(result["coverage"]), 24)
        self.assertTrue(all(item["bars"] > 0 for item in result["coverage"]))
        self.assertEqual(set(result["summary"]), set(engine.BOOKS))
        self.assertEqual(result["events"], 25)
        self.assertEqual(result["revision"], 1)
        self.assertFalse(result["trade_ready"])
        self.assertFalse(result["broker_verified"])
        destinations = [call.args[0] for call in writes.call_args_list]
        self.assertEqual([path.name for path in destinations],
                         [*engine.StateStore.filenames(1), "manifest.json"])
        self.assertTrue(all(default not in path.parents for path in destinations))
        self.assertTrue(all(not path.parent.exists() for path in destinations))
        self.assertEqual({path.name: path.read_bytes() for path in default.iterdir()}, before)
        self.assertEqual(self.store.load().revision, 2)


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Acceptance)
    passed = 0
    for test in suite:
        name = test.id().rsplit(".", 1)[-1].removeprefix("test_")
        result = unittest.TestResult()
        test.run(result)
        if result.wasSuccessful():
            print(f"{name} PASS")
            passed += 1
        else:
            print(f"{name} FAIL")
            for _, traceback in result.failures + result.errors:
                print(traceback, end="")
    print(f"{passed}/12 PASS")
    if passed == 12 and suite.countTestCases() == 12:
        print("A_DIRECT_PROSPECTIVE_STATE_ACCEPTANCE_PASS")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
