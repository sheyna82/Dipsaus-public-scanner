"""Integration checks for publishing a persistent shadow snapshot and report."""

import shutil
from datetime import datetime, timezone
from contextlib import redirect_stdout
from io import StringIO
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

    def test_shortlist_appends_below_unchanged_report_and_action(self):
        before = self.store.load()
        now = before.checkpoint["as_of"] + 1800
        count = len(before.ledger.events)
        before.ledger.append(
            "EXIT", "RAW-1:exit:NVDA:1796673600", now,
            book="RAW-1", signal_key="NVDA:1796673600", exit_ts=now,
            outcome="WIN", net=12.34, exit_price=141.18, currency="USD", net_pct=.3545,
        )
        after = self.store.commit(before.revision, before.ledger.events, now)
        diagnostics = dict(regime="CAUTION", freshness="fresh", cache_age_hours=2.0,
                           sectors={"EU": {"Industrials": 2}, "US": {"Energy": 1}},
                           requested=3, unavailable=0)
        run_result = dict(duration_seconds=.42, diagnostics=diagnostics)
        original = publisher.render_report(after, count, run_result)
        diagnostics["shortlist"] = [
            dict(market="EU", sector="Industrials", yahoo_ticker="SU.PA",
                 company_name="Schneider Electric", relative_strength=.07),
            dict(market="US", sector="Energy", yahoo_ticker="XOM",
                 company_name="Exxon Mobil", relative_strength=-.01),
            dict(market="EU", sector="Industrials", yahoo_ticker="SIE.DE"),
        ]
        report = publisher.render_report(after, count, run_result)
        base, section = report.split("\n## Actieve shortlist\n", 1)
        self.assertEqual(base, original)
        self.assertIn("- UITSTAP:", base)
        self.assertIn("### EU", section)
        self.assertIn("**Industrials** · `SU.PA` Schneider Electric (+7.0% RS) · `SIE.DE`", section)
        self.assertIn("### US", section)
        self.assertIn("**Energy** · `XOM` Exxon Mobil (-1.0% RS)", section)
        diagnostics["shortlist"] = None
        self.assertIn("Geen geldige dagcache beschikbaar.", publisher.render_report(after, count, run_result))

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
        self.assertIn("    - cron: '7 8-14 * * 1-5'\n", text)
        self.assertIn("    - cron: '37 14-21 * * 1-5'\n", text)
        dispatch = text.split("  workflow_dispatch:", 1)[1].split("\npermissions:", 1)[0]
        self.assertIn("run_shadow:", dispatch)
        self.assertIn("type: boolean", dispatch)
        self.assertIn("default: true", dispatch)
        issue = text.split("- name: Publish report to GitHub Issues", 1)[1]
        issue = issue.split("- name: Send A-direct mobile notification via ntfy", 1)[0]
        self.assertIn("issue=80", issue)
        self.assertIn('gh issue edit "$issue"', issue)
        self.assertIn('gh issue comment "$issue"', issue)
        self.assertNotIn("@sheyna82", issue)
        self.assertNotIn("\n        if:", issue)

    def test_ntfy_sends_only_for_opening_or_actions(self):
        text = self.workflow.read_text(encoding="utf-8")
        step = text.split("- name: Send A-direct mobile notification via ntfy", 1)[1]
        source = step.split("          python - <<'PY'\n", 1)[1].split("          PY\n", 1)[0]
        code = compile(dedent(source), str(self.workflow), "exec")
        europe, us = "7 8-14 * * 1-5", "37 14-21 * * 1-5"
        cases = (
            ("dispatch outside windows", "workflow_dispatch", None, 17, (0, 0, 0, 0), False),
            ("dispatch EU opening", "workflow_dispatch", None, 8, (0, 0, 0, 0), True),
            ("dispatch US opening", "workflow_dispatch", None, 14, (0, 0, 0, 0), True),
            ("dispatch already reserved", "workflow_dispatch", None, 9, (0, 0, 0, 0), False),
            ("dispatch new entry", "workflow_dispatch", None, 17, (0, 1, 0, 0), True),
            ("Europe opens", "schedule", europe, 8, (0, 0, 0, 0), True),
            ("Europe late opening", "schedule", europe, 10, (0, 0, 0, 0), True),
            ("Europe already reserved", "schedule", europe, 10, (0, 0, 0, 0), False),
            ("US opens", "schedule", us, 14, (0, 0, 0, 0), True),
            ("US late opening", "schedule", us, 16, (0, 0, 0, 0), True),
            ("US opening with EU cron", "schedule", europe, 14, (0, 0, 0, 0), True),
            ("run 38 opening normal", "schedule", europe, 8, (0, 0, 0, 0), True),
            ("run 38 opening mismatched", "schedule", us, 8, (0, 0, 0, 0), True),
            ("run 38 opening empty", "schedule", "", 8, (0, 0, 0, 0), True),
            ("run 38 opening missing", "schedule", None, 8, (0, 0, 0, 0), True),
            ("run 38 opening concurrently claimed", "schedule", None, 8, (0, 0, 0, 0), False),
            ("no events", "schedule", us, 17, (0, 0, 0, 0), False),
            ("duplicate rejection", "schedule", us, 17, (0, 0, 3, 0), False),
            ("new signal and exit", "schedule", europe, 11, (1, 0, 0, 1), False),
            ("new entry", "schedule", europe, 11, (0, 1, 0, 0), True),
        )
        actions = {
            "new entry": "INSTAP: NVDA (RAW-1)",
            "dispatch new entry": "INSTAP: NVDA (RAW-1)",
            "move stop": "STOP NAAR BREAK-EVEN: NVDA (RAW-1)",
            "near exit": "LET OP (NADERT EXIT): NVDA (RAW-1)",
            "exit": "UITSTAP: NVDA (RAW-1)",
        }
        cases += (
            ("move stop", "schedule", europe, 11, (0, 0, 0, 0), True),
            ("near exit", "schedule", europe, 11, (0, 0, 0, 0), True),
            ("exit", "schedule", us, 17, (0, 0, 0, 1), True),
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

                if schedule is None:
                    env.pop("A_DIRECT_SCHEDULE")
                is_run_38 = name.startswith("run 38")
                opening = None
                if "open" in name:
                    opening = "EU" if hour < 11 else "US"
                    header = f"Sessiestart {opening}\n{header}"
                day = "2026-12-10" if is_run_38 else "2026-12-09"
                timestamp = f"{day}T08:34:00Z" if is_run_38 else f"{day}T{hour:02d}:48:00Z"
                reserved = {"2026-12-09:EU"} if "already reserved" in name else set()
                now = datetime.fromisoformat(timestamp)

                def command(args, *, text, timeout=None):
                    if args[0] == "gh":
                        self.assertEqual(event, "schedule")
                        self.assertEqual(args, ["gh", "api", "repos/owner/repo/actions/runs/123",
                                                "--jq", ".created_at"])
                        return timestamp + "\n"
                    self.assertEqual(args, ["git", "rev-parse", "HEAD"])
                    return "test-commit\n"

                with (
                    patch.dict("os.environ", env, clear=True),
                    redirect_stdout(StringIO()) as output,
                    patch("pathlib.Path.read_text", return_value=report),
                    patch("subprocess.check_output", side_effect=command),
                    patch("a_direct_run_support.opening_claims", return_value=reserved),
                    patch("a_direct_run_support.reserve_opening", return_value="concurrently" not in name) as reserve,
                    patch("private_notifications.ntfy_topic", return_value="test-topic") as topic,
                    patch("private_notifications.urllib.request.urlopen") as post,
                    patch("datetime.datetime", wraps=datetime) as clock,
                ):
                    clock.now.return_value = now
                    if should_send:
                        post.return_value.__enter__.return_value.status = 200
                        exec(code, {})
                        post.assert_called_once()
                        request = post.call_args.args[0]
                        self.assertEqual(request.get_header("Priority"), "4" if action else "3")
                        self.assertEqual(
                            request.data.decode("utf-8"),
                            f"{header}\nhttps://github.com/owner/repo/blob/test-commit/reports/a-direct-latest.md"
                            + (f"\n\n{action}" if action else ""),
                        )
                        if opening:
                            reserve.assert_called_once_with(f"{day}:{opening}")
                        else:
                            reserve.assert_not_called()
                    else:
                        with self.assertRaises(SystemExit) as skipped:
                            exec(code, {})
                        self.assertEqual(skipped.exception.code, 0)
                        if "concurrently" in name:
                            reserve.assert_called_once_with(f"{day}:EU")
                        else:
                            reserve.assert_not_called()
                            topic.assert_not_called()
                        post.assert_not_called()
                    if event == "workflow_dispatch":
                        clock.now.assert_called_once_with(timezone.utc)
                    logs = output.getvalue()
                    self.assertIn(f"event={event!r}", logs)
                    self.assertIn(f"schedule={(schedule or '')!r}", logs)
                    self.assertIn(f"actions={int(bool(action))}", logs)
                    self.assertIn("opening_claims_count=", logs)
                    self.assertNotIn("test-topic", logs)
                    if is_run_38:
                        self.assertIn(f"opening_key='{day}:EU'", logs)
                    self.assertIn("ntfy accepted 1/1" if should_send else "ntfy skipped:", logs)


class TestScheduleRecovery(unittest.TestCase):
    def test_existing_cron_expressions(self):
        path = TestShadowNotificationWorkflow.workflow.with_name("a-direct-market-data.yml")
        text = path.read_text(encoding="utf-8")
        self.assertIn("cron: '13 5 * * 0'", text)
        self.assertIn("cron: '13 6 * * 1-5'", text)
        self.assertIn("github.event.schedule == '13 5 * * 0' && 'weekly' || 'daily'", text)
        hourly = TestShadowNotificationWorkflow.workflow.read_text(encoding="utf-8")
        self.assertIn("timeout-minutes: 4", hourly)
        self.assertLess(hourly.index("--ensure-daily-cache"), hourly.index("timeout --signal=KILL 55s"))

    def test_cache_fallback_is_bounded_and_timeout_allows_scan(self):
        import subprocess
        import sys
        from datetime import datetime

        now = datetime.fromisoformat("2026-12-10T09:07:00+01:00").timestamp()
        old = {"generated_at": now - 24 * 3600}
        for cache, should_refresh in ((None, True), (old, True), ({"generated_at": now - 1800, "benchmark_last_dates":
                                      {ticker: "2026-12-09" for ticker in ("SPY", "QQQ", "^VIX", "IMEU.AS")}}, False)):
            with (
                self.subTest(cache=cache),
                patch("a_direct_universe.load_snapshot", return_value=cache),
                patch("subprocess.run", side_effect=subprocess.TimeoutExpired("catch-up", 120)) as refresh,
            ):
                publisher.ensure_daily_cache(Path("/tmp/fixture-cache"), now=now)
                if should_refresh:
                    refresh.assert_called_once_with(
                        [sys.executable, "a_direct_universe.py", "catch-up", "--directory", "/tmp/fixture-cache"],
                        check=True, timeout=120
                    )
                else:
                    refresh.assert_not_called()

    def test_opening_reservation_survives_reload(self):
        from a_direct_run_support import opening_claims, opening_key, reserve_opening

        with TemporaryDirectory() as directory:
            path = Path(directory) / "reservations.json"
            first = opening_key("7 8-14 * * 1-5", "2026-12-09T08:45:00Z")
            late = opening_key("7 8-14 * * 1-5", "2026-12-09T10:59:59Z")
            self.assertEqual(first, late)
            self.assertIsNone(opening_key("7 8-14 * * 1-5", "2026-12-09T11:00:00Z"))
            self.assertIsNone(opening_key("37 14-21 * * 1-5", "2026-12-12T15:00:00Z"))
            with patch("subprocess.run") as git:
                self.assertTrue(reserve_opening(first, path))
                self.assertEqual(git.call_args_list[0].args[0], ["git", "pull", "--rebase", "origin", "main"])
                self.assertEqual(git.call_args.args[0], ["git", "push", "origin", "HEAD:refs/heads/main"])
                self.assertIn(late, opening_claims(path))
                self.assertFalse(reserve_opening(late, path))
                self.assertEqual(git.call_count, 6)

    def test_run_38_timestamp_and_untrusted_cron_variants(self):
        from a_direct_run_support import opening_key

        for timestamp in ("2026-12-10T08:34:00Z", "2026-12-10T08:34:00+00:00", "2026-12-10T08:33:48Z"):
            for cron in ("7 8-14 * * 1-5", "37 14-21 * * 1-5", "   7   8-14 * * 1-5", "", None, "unexpected"):
                with self.subTest(timestamp=timestamp, cron=cron):
                    self.assertEqual(opening_key(cron, timestamp), "2026-12-10:EU")
        self.assertIsNone(opening_key(None, "2026-12-10T08:34:00"))
        self.assertIsNone(opening_key(None, "invalid"))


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
