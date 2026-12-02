import unittest
from unittest.mock import Mock
from private_notifications import notify

class ManualNotificationTests(unittest.TestCase):
    def test_delivery_and_dedupe(self):
        store=Mock()
        state={"signals":{}}
        sender=Mock()
        row=dict(symbol="TEST",watch_type="MANUAL-RECOVERY",provider_freshness_pass=True,manual_recovery_evidence=True,higher_low_observed=True,recent_reclaim_observed=True,provider_quote=100)
        for field in ("provider_freshness_pass","manual_recovery_evidence","higher_low_observed","recent_reclaim_observed"):
            notify(store,state,[dict(row,**{field:False})],[],sender)
        sender.assert_not_called()
        notify(store,state,[row,row],[],sender)
        notify(store,state,[row],[],sender)
        sender.assert_called_once()
        self.assertIn("GEEN instapbevestiging",sender.call_args.args[1])
        self.assertEqual(next(iter(state["signals"].values()))["delivery"],"sent")
