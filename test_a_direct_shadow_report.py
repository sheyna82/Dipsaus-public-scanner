"""Integration checks for publishing a persistent shadow snapshot and report."""

import shutil
from textwrap import dedent
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import publish_a_direct_shadow as publisher
from research_prospective_a_direct import BOOKS, StateStore

SEED = Path(__file__).with_name("state") / "a-direct-pilot-r6"


class TestShadowReport(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.state = root / "state"
        shutil.copytree(SEED, self.state)
        self.report = root / "reports" / "a-direct-latest.md"
        self.store = StateStore(self.state)

    def test_publishes_next_revision_with_exit(self):
        def simulate_run(*, state_dir, smoke):
            self.assertEqual(state_dir, self.state)
            self.assertFalse(smoke)
            before = self.store.load()
            now = before.checkpoint["as_of"] + 1800
            before.ledger.append(
                "EXIT", "RAW-1:exit:NVDA:1796673600", now,
                book="RAW-1", signal_key="NVDA:1796673600", exit_ts=now,
                outcome="WIN", net=12.34, exit_price=141.18, currency="USD", net_pct=.3545,
            )
            after = self.store.commit(before.revision, before.ledger.events, now)
            return {"revision": after.revision}

        with patch.object(publisher, "run", side_effect=simulate_run):
            self.assertEqual(publisher.publish(self.state, self.report), 7)

        text = self.report.read_text(encoding="utf-8")
        self.assertIn("**Revisie 7**", text)
        self.assertIn("0 afwijzingen en 1 uitstappen", text)
        self.assertIn("UITSTAP: NVDA (RAW-1) · USD 141.18 · take-profit geraakt · gerealiseerd netto € 12,34 (+0.35%)", text)
        self.assertIn("| RAW-1 | € 17.647,13 | MSFT × 8 |", text)
        raw, remaining = text.split("## RAW-1", 1)[1].split("## RAW-2", 1)
        self.assertIn("**Nieuw**", raw)
        self.assertIn("NVDA · WIN · netto € 12,34", raw)
        self.assertNotIn("**Nieuw**", remaining)
        for book in BOOKS:
            self.assertIn(f"## {book}", text)

    def test_reset_preserves_audit_and_next_run_ignores_legacy_signals(self):
        from a_direct_hourly import retained_signals
        from research_prospective_a_direct import INITIAL_CASH, StateConflict

        before = self.store.load()
        old_entry = next(iter(before.portfolios["GEN-1"]["open_positions"].values()))
        old_files = {name: (self.state / name).read_bytes() for name in StateStore.filenames(6)}
        now = before.checkpoint["as_of"] + 1800
        with self.assertRaises(StateConflict):
            publisher.reset_live(5, state_dir=self.state, report_path=self.report, now=now)
        self.assertEqual(publisher.reset_live(6, state_dir=self.state, report_path=self.report, now=now), 7)
        after = self.store.load()
        self.assertEqual(after.ledger.events[:-1], before.ledger.events)
        self.assertEqual(after.ledger.events[-1]["kind"], "RESET")
        self.assertEqual(after.ledger.events[-1]["prev"], before.ledger.head)
        self.assertEqual(after.ledger.active_events, [])
        self.assertEqual({name: (self.state / name).read_bytes() for name in old_files}, old_files)
        self.assertTrue(all(book["cash"] == INITIAL_CASH and not book["open_positions"]
                            for book in after.portfolios.values()))

        def cached_feeds(snapshot, run_time, directory):
            self.assertEqual(list(retained_signals(snapshot.ledger.active_events, snapshot.portfolios)), [])
            return {}, [old_entry["signal"]], [], {}, {}, {
                "regime": "CAUTION", "freshness": "missing", "cache_age_hours": None,
                "sectors": {"EU": {}, "US": {}}, "requested": 0, "unavailable": 0,
            }

        with patch("a_direct_hourly.collect_cached", side_effect=cached_feeds):
            self.assertEqual(publisher.publish(self.state, self.report, cache_dir=self.state), 8)
        text = self.report.read_text(encoding="utf-8")
        self.assertIn("0 actieve logevents", text)
        self.assertNotIn("NVDA", text)
        self.assertNotIn("MSFT", text)
        self.assertEqual(self.store.load().ledger.events, after.ledger.events)

    def test_feed_failure_keeps_previous_report_and_revision(self):
        self.report.parent.mkdir()
        self.report.write_text("Vorige stand\n", encoding="utf-8")
        with patch.object(publisher, "run", side_effect=OSError("Feed unavailable")):
            with self.assertRaisesRegex(OSError, "Feed unavailable"):
                publisher.publish(self.state, self.report)
        self.assertEqual(self.report.read_text(encoding="utf-8"), "Vorige stand\n")
        self.assertEqual(self.store.load().revision, 6)


class TestShadowNotificationWorkflow(unittest.TestCase):
    workflow = Path(__file__).with_name(".github") / "workflows" / "test-prospective-state.yml"

    def test_schedule_and_issue_update(self):
        text = self.workflow.read_text(encoding="utf-8")
        self.assertIn("    - cron: '5 8-14 * * 1-5'\n", text)
        self.assertIn("    - cron: '35 14-21 * * 1-5'\n", text)
        issue = text.split("- name: Publish report to GitHub Issues", 1)[1]
        issue = issue.split("- name: Send A-direct mobile notification via ntfy", 1)[0]
        self.assertIn("issue=80", issue)
        self.assertIn('gh issue edit "$issue"', issue)
        self.assertNotIn("\n        if:", issue)

    def test_ntfy_sends_only_for_manual_opening_or_entry(self):
        text = self.workflow.read_text(encoding="utf-8")
        step = text.split("- name: Send A-direct mobile notification via ntfy", 1)[1]
        source = step.split("          python - <<'PY'\n", 1)[1].split("          PY\n", 1)[0]
        code = compile(dedent(source), str(self.workflow), "exec")
        europe, us = "5 8-14 * * 1-5", "35 14-21 * * 1-5"
        cases = (
            ("manual", "workflow_dispatch", "", 16, (0, 0, 0, 0), True),
            ("Europe opens", "schedule", europe, 8, (0, 0, 0, 0), True),
            ("US opens", "schedule", us, 14, (0, 0, 0, 0), True),
            ("same hour on Europe cron", "schedule", europe, 14, (0, 0, 0, 0), False),
            ("no events", "schedule", us, 15, (0, 0, 0, 0), False),
            ("duplicate rejection", "schedule", us, 15, (0, 0, 3, 0), False),
            ("new signal and exit", "schedule", europe, 9, (1, 0, 0, 1), False),
            ("new entry", "schedule", europe, 9, (0, 1, 0, 0), True),
        )
        actions = {
            "new entry": "INSTAP: NVDA (RAW-1)",
            "near exit": "LET OP (NADERT EXIT): NVDA (RAW-1)",
            "exit": "UITSTAP: NVDA (RAW-1)",
        }
        cases += (
            ("near exit", "schedule", europe, 9, (0, 0, 0, 0), True),
            ("exit", "schedule", us, 15, (0, 0, 0, 1), True),
        )
        for name, event, schedule, hour, counts, should_send in cases:
            with self.subTest(name=name):
                summary = "Deze run voegde {} signalen, {} instappen, {} afwijzingen en {} uitstappen toe.".format(*counts)
                action = actions.get(name)
                header = f"Revisie 10\n{summary}\nGesimuleerde koersen en posities. Controleer je brokergegevens."
                report = f"**Revisie 10**\n{summary}\n"
                if action:
                    report += f"- {action}\n"
                env = dict(GITHUB_EVENT_NAME=event, A_DIRECT_SCHEDULE=schedule, GITHUB_RUN_ID="123",
                           GITHUB_SERVER_URL="https://github.com", GITHUB_REPOSITORY="owner/repo")

                def command(args, *, text):
                    if args[0] == "gh":
                        self.assertEqual(args, ["gh", "api", "repos/owner/repo/actions/runs/123",
                                                "--jq", ".created_at"])
                        return f"2026-12-09T{hour:02d}:48:00Z\n"
                    self.assertEqual(args, ["git", "rev-parse", "HEAD"])
                    return "test-commit\n"

                with (
                    patch.dict("os.environ", env),
                    patch("pathlib.Path.read_text", return_value=report),
                    patch("subprocess.check_output", side_effect=command),
                    patch("private_notifications.ntfy_topic", return_value="test-topic") as topic,
                    patch("private_notifications.send_ntfy") as send,
                ):
                    if should_send:
                        exec(code, {})
                        send.assert_called_once_with(
                            "test-topic", "A-direct shadow",
                            f"{header}\nhttps://github.com/owner/repo/blob/test-commit/reports/a-direct-latest.md"
                            + (f"\n\n{action}" if action else ""),
                        )
                    else:
                        with self.assertRaises(SystemExit) as skipped:
                            exec(code, {})
                        self.assertEqual(skipped.exception.code, 0)
                        topic.assert_not_called()
                        send.assert_not_called()


class TestExitProximity(unittest.TestCase):
    def test_threshold_deduplication_and_final_session(self):
        from datetime import datetime, timezone
        from research_prospective_a_direct import Ledger, flag_near_exits

        class Calendar:
            age = 14

            def sessions_in_range(self, start, end):
                return range(self.age)

            def session_close(self, day):
                return datetime.fromtimestamp(7200, timezone.utc)

        seed_entry = next(iter(StateStore(SEED).load().portfolios["GEN-1"]["open_positions"].values()))
        entry = dict(seed_entry, fill_ts=0)
        calendar = Calendar()
        ledger = Ledger([])
        entries = {entry["signal_key"]: entry}
        bars = [dict(ts=0, day=entry["fill_day"], close=138.90)]
        feeds = {"NVDA": (bars, calendar, "USD")}

        flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 1800)
        self.assertEqual(ledger.events, [])
        bars[0]["close"] = 139.10
        flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 1800)
        self.assertEqual([e["trigger"] for e in ledger.events], ["TARGET"])
        self.assertIn("nadert take-profit USD 141.18", publisher.action_detail(ledger.events[0]))

        with TemporaryDirectory() as directory:
            store = StateStore(directory)
            store.commit(0, ledger.events, 1800)
            ledger = store.load().ledger
            flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 1801)
            self.assertEqual(len(ledger.events), 1)
            bars[0]["close"] = 127
            flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 4600)
            self.assertEqual(len(ledger.events), 1)
            flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 1801)
            calendar.age = 15
            flag_near_exits(ledger, "RAW-1", entries, {}, feeds, 1801)
        self.assertEqual([e["trigger"] for e in ledger.events], ["TARGET", "STOP", "TIME"])

    def test_rich_entry_uses_actual_signal_and_exit_plan(self):
        seed_entry = next(iter(StateStore(SEED).load().portfolios["GEN-1"]["open_positions"].values()))
        text = publisher.action_detail(dict(seed_entry, currency="USD"))
        for expected in ("INSTAP: NVDA (GEN-1)", "29 × USD 129.28", "positiewaarde USD",
                         "sessiedip", "herstel vanaf sessiebodem", "generator ja",
                         "stop-loss USD 126.54", "take-profit USD 141.18", "netto R/R",
                         "handelssessie 15"):
            self.assertIn(expected, text)
