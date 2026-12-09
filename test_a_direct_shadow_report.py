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
                outcome="WIN", net=12.34,
            )
            after = self.store.commit(before.revision, before.ledger.events, now)
            return {"revision": after.revision}

        with patch.object(publisher, "run", side_effect=simulate_run):
            self.assertEqual(publisher.publish(self.state, self.report), 7)

        text = self.report.read_text(encoding="utf-8")
        self.assertIn("**Revisie 7**", text)
        self.assertIn("0 afwijzingen en 1 uitstappen", text)
        self.assertIn("| RAW-1 | € 17.647,13 | MSFT × 8 |", text)
        raw, remaining = text.split("## RAW-1", 1)[1].split("## RAW-2", 1)
        self.assertIn("**Nieuw**", raw)
        self.assertIn("NVDA · WIN · netto € 12,34", raw)
        self.assertNotIn("**Nieuw**", remaining)
        for book in BOOKS:
            self.assertIn(f"## {book}", text)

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
        for name, event, schedule, hour, counts, should_send in cases:
            with self.subTest(name=name):
                summary = "Deze run voegde {} signalen, {} instappen, {} afwijzingen en {} uitstappen toe.".format(*counts)
                report = f"**Revisie 10**\n{summary}\n"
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
                            f"Revisie 10\n{summary}\nhttps://github.com/owner/repo/blob/test-commit/reports/a-direct-latest.md",
                        )
                    else:
                        with self.assertRaises(SystemExit) as skipped:
                            exec(code, {})
                        self.assertEqual(skipped.exception.code, 0)
                        topic.assert_not_called()
                        send.assert_not_called()
