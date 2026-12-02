import unittest, tempfile
from pathlib import Path
from europe_partial_registry import persist
class PartialRegistryTest(unittest.TestCase):
    def test_restart_and_missing_data(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"registry.json"
            def report(stamp, rows, excluded=()):
                return dict(generated_utc=stamp,candidates=rows,excluded_symbols=list(excluded))
            a=dict(symbol="ASM.AS",discovery_eligible=True)
            b=dict(symbol="PUM.DE",discovery_eligible=False)
            first=persist(report("2026-12-02T08:10:00+00:00",[a,b]),p)
            self.assertEqual(set(first),{"ASM.AS"})
            blocked=persist(report("2026-12-02T08:15:00+00:00",[],["ASM.AS"]),p)
            self.assertEqual(blocked["ASM.AS"]["status"],"DATA_BLOCKED_RETRY")
            final=persist(report("2026-12-02T08:20:00+00:00",[a]),p)
            self.assertEqual(final["ASM.AS"]["observation_count"],2)
            self.assertEqual(final["ASM.AS"]["first_seen_utc"],first["ASM.AS"]["first_seen_utc"])
            for key in ("trade_ready","execution_ready","phone_notification_eligible","order_placement_enabled"):
                self.assertFalse(final["ASM.AS"][key])
            self.assertEqual(persist(report("2026-12-02T08:20:00+00:00",[a]),p),final)

    def test_financial_recheck_without_broker_and_out_of_order(self):
        from datetime import datetime, timezone
        from europe_partial_registry import reconcile, recheck_financial
        row=dict(symbol="ASM.AS",currency="EUR",discovery_eligible=True)
        def report(stamp, rows, excluded=()):
            return dict(generated_utc=stamp,candidates=rows,excluded_symbols=list(excluded))
        first=reconcile({},report("2026-12-02T08:10:00+00:00",[row]))
        now=datetime(2026,12,2,8,11,tzinfo=timezone.utc)
        recheck_financial(first,{},now=now)
        self.assertEqual(first["ASM.AS"]["financial_entry"]["reason"],"NO_INDEPENDENT_BROKER_EVIDENCE")
        blocked=reconcile(first,report("2026-12-02T08:15:00+00:00",[],["ASM.AS"]))
        late=reconcile(blocked,report("2026-12-02T08:12:00+00:00",[row]))
        self.assertEqual(late["ASM.AS"]["status"],"DATA_BLOCKED_RETRY")
        recheck_financial(late,{},now=datetime(2026,12,2,8,16,tzinfo=timezone.utc))
        self.assertEqual(late["ASM.AS"]["financial_entry"]["reason"],"CURRENT_DISCOVERY_UNVERIFIED")
        self.assertFalse(late["ASM.AS"]["phone_notification_eligible"])
