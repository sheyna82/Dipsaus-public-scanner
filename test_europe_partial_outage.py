import unittest, tempfile, json
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone, timedelta
import europe_ohlcv_pilot as pilot

class PartialOutageTest(unittest.TestCase):
    def test_real_producer_preserves_partial_discovery_before_gate(self):
        symbols=["T"+str(i)+".AS" for i in range(10)]
        day=(datetime.now(timezone.utc).date()).isoformat()
        def fetch(symbol,sector):
            if symbol not in symbols[:3]:
                return {"symbol":symbol,"status":"DATA-BLOCKED"},None
            return {"symbol":symbol,"status":"PASS","last_bar_date":day,"recent_merge_status":"PASS"}, {"symbol":symbol,"currency":"EUR"}
        def assess(record,now):
            return dict(symbol=record["symbol"],currency="EUR",discovery_eligible=True)
        with tempfile.TemporaryDirectory() as d, patch.object(pilot,"OUT",Path(d)), patch.object(pilot,"recovery_universe",return_value={"test":symbols}), patch.object(pilot,"fetch",side_effect=fetch), patch.object(pilot.time,"sleep"), patch("europe_swing_research.assess",side_effect=assess):
            with self.assertRaisesRegex(SystemExit,"DATA-BLOCKED"):
                pilot.main()
            report=json.loads((Path(d)/"europe_partial_discovery.json").read_text())
            registry=json.loads((Path(d)/"europe_partial_registry.json").read_text())
            self.assertEqual(report["fresh_symbols"],3)
            self.assertEqual(len(report["excluded_symbols"]),7)
            self.assertEqual(set(registry),set(symbols[:3]))
            self.assertTrue(all(not r["trade_ready"] and not r["phone_notification_eligible"] for r in registry.values()))
