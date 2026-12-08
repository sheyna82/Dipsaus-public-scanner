"""Integration checks for publishing a persistent shadow snapshot and report."""

import shutil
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
