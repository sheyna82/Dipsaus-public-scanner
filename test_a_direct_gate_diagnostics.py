"""Offline regression for daily session evidence and pre-signal gate reasons."""
from datetime import datetime
import unittest
from a_direct_run_support import prior_session_evidence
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


if __name__ == "__main__":
    unittest.main()
