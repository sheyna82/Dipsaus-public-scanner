"""Synthetic signed evidence, never actual broker data."""
import unittest, tempfile, subprocess, hashlib, base64
from pathlib import Path
from datetime import datetime, timezone, timedelta
from eu_entry_net import evidence_digest
from research_ed25519_verifier import DOMAIN
from research_net_attestation import FIELDS
from recovery_portfolio_capacity import holdings_digest
from europe_light_followup import review_observations

class SignedRequalification(unittest.TestCase):
    def test_rejected_then_requalified(self):
        now=datetime(2026,12,2,14,0,tzinfo=timezone.utc)
        registry={"TEST.DE":{"status":"WATCH","latest":{"currency":"EUR"}}}
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            subprocess.run(["openssl","genpkey","-algorithm","ED25519","-out",str(p/"key")],check=True)
            public=subprocess.check_output(["openssl","pkey","-in",str(p/"key"),"-pubout"])
            pin=hashlib.sha256(public).hexdigest()
            for ask,expected in [(69,"REJECTED"),(65,"HUMAN_REVIEW_REQUIRED")]:
                stamp=now.isoformat()
                e={"broker_ask":ask,"broker_bid":ask-.01,"invalidation":64,"target":70,
                   "buy_fee_eur":4.9,"sell_fee_eur":4.9,"fx_eur_per_unit":1,
                   "fx_buy_fee_rate":0,"fx_sell_fee_rate":0,"buy_slippage_per_share":0,
                   "sell_slippage_per_share":0,"broker_quote_verified":True,"levels_verified":True,
                   "fees_verified":True,"fx_verified":True,"quote_freshness_verified":True}
                att={name:{"source_id":"DEGIRO" if name=="broker_quote" else "synthetic:"+name,
                      "observed_utc":stamp,"verified":True,"fields":{k:e[k] for k in keys}} for name,keys in FIELDS.items()}
                identity={"symbol":"TEST.DE","isin":"DE0006231004","operating_mic":"XETR","currency":"EUR"}
                payload={"independently_reviewed":True,"instrument":dict(identity,identity_verified=True),
                    "quote":dict(identity,source="DEGIRO",observed_utc=stamp,market_utc=stamp,market_data_mode="REALTIME",bid=e["broker_bid"],ask=ask),
                    "target_kind":"FIRST_MEANINGFUL_RESISTANCE","inputs":e,"attestations":att,
                    "planned_holding_trading_days":10,"portfolio":{"source":"DEGIRO","currency":"EUR","observed_utc":stamp,
                    "holdings_sha256":holdings_digest({}),"open_exposure_eur":0,"pending_buy_eur":0,"available_cash_eur":50000,"pending_new_positions":0}}
                (p/"msg").write_bytes(DOMAIN+bytes.fromhex(evidence_digest(payload)))
                sig=subprocess.check_output(["openssl","pkeyutl","-sign","-inkey",str(p/"key"),"-rawin","-in",str(p/"msg")])
                envelope={"payload":payload,"public_key_pem":public.decode(),"signature_b64":base64.b64encode(sig).decode()}
                obs={"TEST.DE":{"status":"PROVIDER_FRESH_RESEARCH","structure_observation":{"status":"RECOVERY_OBSERVED","bar_utc":(now-timedelta(seconds=90)).isoformat()}}}
                review_observations(registry,obs,{"TEST.DE":envelope},now=now,reviewer_pin=pin,positions={})
                result=registry["TEST.DE"]["light_financial_review"]
                self.assertTrue(result["independent_review_signature_verified"],result)
                if ask==69:
                    self.assertNotEqual(result["status"],"HUMAN_REVIEW_REQUIRED",result)
                    self.assertNotEqual(result["status"],"DATA_BLOCKED",result)
                else:
                    self.assertEqual(result["status"],expected,result)
                    self.assertEqual(result["portfolio_capacity"]["status"],"CAPACITY_VERIFIED")
                self.assertEqual(registry["TEST.DE"]["status"],"WATCH")
                self.assertFalse(registry["TEST.DE"]["trade_ready"])
                now+=timedelta(minutes=5)
