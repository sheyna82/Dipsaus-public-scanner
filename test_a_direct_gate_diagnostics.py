"""Offline regression for daily session evidence and pre-signal gate reasons."""
from datetime import datetime
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from a_direct_run_support import daily_cache_gaps, daily_history_evidence, prior_session_evidence
from research_prospective_a_direct import find_signal, BAR_SECONDS


class Calendar:
    def is_session(self, day):
        return day == "2026-12-28"

    def previous_session(self, day):
        # Christmas/session closure, then a weekend: previous session was Thursday.
        return datetime(2026, 12, 24)


class TestSessionEvidence(unittest.TestCase):
    def test_snapshot_stamped_today_does_not_make_old_bar_fresh(self):
        bars = [{"date": "2026-12-23"}, {"date": "2026-12-28"}]
        evidence = prior_session_evidence(Calendar(), "2026-12-28", bars)
        self.assertEqual(evidence, dict(status="DAILY_LAST_SESSION_MISSING",
                                        expected="2026-12-24", observed="2026-12-23"))

    def test_previous_actual_session_passes(self):
        bars = [{"date": "2026-12-24"}, {"date": "2026-12-28"}]
        self.assertEqual(prior_session_evidence(Calendar(), "2026-12-28", bars)["status"], "OK")

    def test_unknown_calendar_fails_closed(self):
        self.assertEqual(prior_session_evidence(Calendar(), "2026-12-25", [])["status"], "CALENDAR_UNVERIFIED")

    def test_no_bars_and_stale_intraday_and_missing_history_distinguished(self):
        reasons = []
        args = ("ABC", "XAMS", "EUR", "2026-12-28")
        self.assertIsNone(find_signal(*args, [], [], None, 10000, False, explain=reasons.append))
        self.assertIsNone(find_signal(*args, [{"ts": 100}], [], None, 10000, False, explain=reasons.append))
        self.assertIsNone(find_signal(*args, [{"ts": 10000-BAR_SECONDS}], [], None, 10000, False, explain=reasons.append))
        self.assertEqual(reasons, ["NO_COMPLETE_INTRADAY_BARS", "INTRADAY_STALE", "DAILY_HISTORY_INSUFFICIENT"])


    def test_december_31_same_day_snapshot_detects_stale_eu_and_us(self):
        from a_direct_universe import DAILY_BENCHMARK_VENUES
        from publish_a_direct_shadow import ensure_daily_cache
        now = datetime.fromisoformat("2026-12-31T09:07:00+01:00").timestamp()
        rows = {key: dict(exchange=venue, bars=[{"date": "2026-12-29"}])
                for key, venue in (("XAMS:AD", "XAMS"), ("XNAS:APP", "XNAS"))}
        cache = dict(generated_at=now - 3600, instruments=rows, shortlist=list(rows),
                     benchmark_last_dates={ticker: "2026-12-30" for ticker in DAILY_BENCHMARK_VENUES})
        gaps = daily_cache_gaps(cache, now)
        self.assertEqual(set(gaps), set(rows))
        self.assertTrue(all(item["expected"] == "2026-12-30" for item in gaps.values()))
        with patch("a_direct_universe.load_snapshot", return_value=cache), patch("subprocess.run") as call:
            ensure_daily_cache(Path("unused"), now=now)
            call.assert_called_once()
            self.assertEqual(call.call_args.kwargs["timeout"], 120)
        for row in rows.values():
            row["bars"].append({"date": "2026-12-30"})
        self.assertEqual(daily_cache_gaps(cache, now), {})
        with patch("a_direct_universe.load_snapshot", return_value=cache), patch("subprocess.run") as call:
            ensure_daily_cache(Path("unused"), now=now)
            call.assert_not_called()

    def test_closed_venue_uses_previous_actual_session(self):
        now = datetime.fromisoformat("2026-12-28T10:00:00+01:00").timestamp()
        evidence = daily_history_evidence("XLON", now, [{"date": "2026-12-24"}, {"date": "2026-12-28"}])
        self.assertEqual(evidence, dict(status="OK", expected="2026-12-24", observed="2026-12-24"))

    def test_catch_up_retries_only_stale_ticker_and_preserves_when_unrecovered(self):
        from datetime import date, timedelta
        import a_direct_universe as u
        now = datetime.fromisoformat("2026-12-31T09:07:00+01:00").timestamp()
        def history(last):
            return [dict(date=(last - timedelta(days=219-i)).isoformat(), open=100+i*.2,
                         close=100+i*.2, low=99+i*.2, high=101+i*.2, volume=200_000.) for i in range(220)]
        stale, fresh = history(date(2026, 12, 29)), history(date(2026, 12, 30))
        rows = {row["instrument_key"]: dict(row, atr=2., rank=1., earnings_status="unknown",
                                           bars=stale[-70:]) for row in
                [u.instrument("AD", "XAMS", "Ahold", "Consumer Staples"),
                 u.instrument("APP", "XNAS", "AppLovin", "Technology")]}
        def initial():
            return {**{ticker: fresh for ticker in u.DAILY_BENCHMARK_VENUES},
                    "AD.AS": stale, "APP": fresh, "EURUSD=X": [{"date": "2026-12-30", "close": 1.1}]}
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            old = dict(schema_version=1, kind="daily", generated_at=now-3600, regime="CAUTION",
                       instruments=rows, shortlist=list(rows), fx={})
            u.save_snapshot(directory, old)
            calls = []
            def download(tickers):
                calls.append(list(tickers))
                return initial() if len(calls) == 1 else {"AD.AS": fresh}
            updated = u.refresh_daily(directory, now, download=download, catch_up=True,
                                      check_earnings=lambda *_: "unknown")
            self.assertEqual(calls[1], ["AD.AS"])
            self.assertEqual(daily_cache_gaps(updated, now), {})
            self.assertEqual(set(updated["shortlist"]), set(rows))
            before = (directory / "daily.latest.json").read_bytes()
            def stale_download(tickers):
                return {ticker: stale for ticker in tickers}
            with self.assertRaisesRegex(ValueError, "No catch-up instrument"):
                u.refresh_daily(directory, now, download=stale_download, catch_up=True,
                                check_earnings=lambda *_: "unknown")
            self.assertEqual((directory / "daily.latest.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
