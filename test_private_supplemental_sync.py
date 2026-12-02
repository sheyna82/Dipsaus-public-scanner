import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from safe_runner import sync_private_supplemental_watchlist


class SupplementalSyncTests(unittest.TestCase):
    def test_merge_and_reject_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'watch.json'
            target.write_text(json.dumps({'candidates': {'OLD': {'currency': 'EUR'}}}))
            store = Mock()
            source = {'candidates': {'NEW': {'currency': 'USD', 'automatic_order': False}}}
            store.request.return_value = {'encoding': 'base64', 'content': base64.b64encode(json.dumps(source).encode()).decode()}
            with patch('safe_runner.Path', return_value=target):
                sync_private_supplemental_watchlist(store)
                self.assertEqual(set(json.loads(target.read_text())['candidates']), {'OLD', 'NEW'})
                store.request.assert_called_once_with('/contents/config/manual_recovery_triggers_supplemental.json')
                before = target.read_text()
                store.request.return_value = {'encoding': 'base64', 'content': 'invalid!'}
                with self.assertRaises(RuntimeError):
                    sync_private_supplemental_watchlist(store)
                self.assertEqual(target.read_text(), before)
