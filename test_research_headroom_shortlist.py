"""Offline regression tests; no market downloads, GitHub writes or live state."""
from copy import deepcopy
from datetime import date, timedelta, datetime, timezone
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

import research_headroom_shortlist as h

DAY = "2026-12-31"
NOW = datetime(2026, 12, 31, 14, 30, tzinfo=timezone.utc).timestamp()
RULES = (3500, 2625, 2.15)


def metadata(key, sector="Industrials", currency="EUR"):
    return dict(instrument_key=key, yahoo_ticker=key, market="EU", sector=sector,
                exchange="XAMS", currency=currency, atr=2., relative_strength=.1,
                earnings_status="clear")


def bars(n=70, price=100):
    end = date(2026, 12, 30)
    return [dict(date=(end-timedelta(days=n-1-i)).isoformat(),
                 open=price, high=price+1, low=price-1, close=price,
                 volume=100_000) for i in range(n)]


def evidence(row, now, rows):
    return DAY, bool(rows) and rows[-1]["date"] == "2026-12-30"


def finance(out, price, target, stop, currency, fx, live):
    budget = out["position_budget_eur"]
    q = int((budget-2)//price)
    gain = q*(target-price)-4
    risk = q*(price-stop)+4
    rr = gain/risk
    return dict(quantity=q, cost_eur=q*price+2, net_gain_eur=gain, net_risk_eur=risk,
                net_rr=rr, financial_pass=q>0 and gain>=150 and rr>=2)


def target(rows, price, baseline, stop, currency, fx, out):
    return {"target": 108.}


FUNCTIONS = (target, finance, lambda *args: False)


class HeadroomTests(unittest.TestCase):
    def test_passes_both_gates_does_not_make_trade_ready(self):
        rows = bars()
        before = deepcopy(rows)
        x = h.evaluate("A", metadata("A"), rows, DAY, {}, RULES, FUNCTIONS)
        self.assertEqual(x["status"], "POTENTIAL")
        self.assertTrue(x["current"]["financial_pass"])
        self.assertFalse(x["trade_ready"])
        self.assertFalse(x["entry_signal"])
        self.assertEqual(rows, before)
        self.assertEqual(x["current"]["stop"], 99)

    def test_initial_pass_is_not_regime_pass(self):
        narrow = (lambda *args: {"target": 105.5}, finance, lambda *args: False)
        x = h.evaluate("A", metadata("A"), bars(), DAY, {}, RULES, narrow)
        self.assertTrue(x["current"]["initial"]["passed"])
        self.assertFalse(x["current"]["regime_book"]["passed"])
        self.assertFalse(x["current"]["financial_pass"])
        self.assertNotEqual(x["status"], "POTENTIAL")

    def test_lower_price_scenario_not_an_entry(self):
        narrow = (lambda *args: {"target": 105.8}, finance, lambda *args: False)
        x = h.evaluate("A", metadata("A"), bars(), DAY, {}, RULES, narrow)
        self.assertEqual(x["status"], "PRICE_SCENARIO")
        self.assertEqual(x["trigger"]["price"], 99.5)
        self.assertEqual(x["trigger"]["stop"], 99)
        self.assertFalse(x["entry_signal"])
        # Projected price at/below support cannot invent a tighter stop.
        self.assertEqual(x["scenarios"][2]["status"], "STRUCTURAL_LEVELS_MISSING")

    def test_adverse_gap_still_blocks_finance(self):
        x = h.evaluate("A", metadata("A"), bars(), DAY, {}, RULES,
                       (target, finance, lambda *args: True))
        self.assertEqual(x["status"], "WATCH")
        self.assertEqual(x["current"]["status"], "ADVERSE_GAP")
        self.assertFalse(x["current"]["financial_pass"])

    def test_missing_fx_and_future_bar_not_used(self):
        r = metadata("A", currency="USD")
        out = h.evaluate("A",r,bars(),DAY,{},RULES,FUNCTIONS)
        self.assertEqual(out["status"], "FX_MISSING")
        today = NOW
        output = h.evaluate("A",r,bars(),DAY,{"USD":[dict(ts=today,close=1.1)]},RULES,FUNCTIONS)
        self.assertEqual(output["status"], "FX_MISSING")
        with_future = bars()+[dict(date=DAY,open=5,high=200,low=1,close=50,volume=100)]
        out = h.evaluate("A",metadata("A"),with_future,DAY,{},RULES,FUNCTIONS)
        self.assertEqual(out["reference_price"], 100)
        self.assertEqual(out["current"]["stop"], 99)

    def test_sector_cap_and_quality_before_rs(self):
        metas = {k:metadata(k) for k in ("TOP_RS","A","B","C","BLACKOUT")}
        results = {k: h.evaluate(k,r,bars(),DAY,{},RULES,FUNCTIONS)
                   for k,r in metas.items()}
        results["TOP_RS"].update(status="WATCH", relative_strength=9.)
        results["BLACKOUT"]["trigger"]["closeness"] = 99
        winners, events = h.select_research(results,NOW,metas,
                                             lambda r,n:"blackout" if r["instrument_key"]=="BLACKOUT" else "clear")
        self.assertEqual(winners, ["A","B"])
        self.assertEqual(events["BLACKOUT"],"blackout")
        self.assertNotIn("TOP_RS",winners)
        self.assertNotIn("C",winners)

    def test_recovery_requires_two_synchronised_windows(self):
        r = bars(70)
        b = deepcopy(r)
        for i in range(-11,0):
            p = 100+(i+11)*.4
            r[i].update(open=p,close=p,high=p+1,low=p-1)
        self.assertTrue(h.early_recovery(r,b))
        missing = [x for x in b if x["date"]!=r[-6]["date"]]
        self.assertFalse(h.early_recovery(r,missing))
        r[-1].update(open=99,close=99,high=100,low=98)
        self.assertFalse(h.early_recovery(r,b))

    def test_cached_is_explicitly_partial_and_immutable(self):
        r=metadata("A"); r["bars"]=bars()
        snapshot=dict(regime="CAUTION",generated_at=NOW,fx={},shortlist=["A"],
                      instruments={"A":r,"B":metadata("B")})
        before=deepcopy(snapshot)
        x=h.cached_comparison(snapshot,evidence=evidence,functions=FUNCTIONS,rules=RULES)
        self.assertEqual(x["scope"],"CACHED_SHORTLIST_ONLY")
        self.assertEqual((x["universe_count"],x["evaluated_count"]),(2,1))
        self.assertEqual(x["excluded"]["B"],"NOT_IN_PREEXISTING_SHORTLIST")
        self.assertEqual(snapshot,before)
        self.assertFalse(x["live_signal"])

    def test_full_wider_pool_beats_rs_only_and_does_not_replace_baseline(self):
        a, b = metadata("A"), metadata("B")
        a["relative_strength"]=.9
        b["relative_strength"]=.1
        series=bars(210)
        instruments={"A":a,"B":b}
        histories={"A":series,"B":series,"IMEU.AS":series}
        selected={"A":a}
        ranked={("EU","Industrials"):[("A",a),("B",b)]}
        def structural(rows, price, baseline, stop, currency, fx, out):
            return {"target": 101. if out["symbol"]=="A" else 108.}
        snapshot=dict(regime="CAUTION",generated_at=NOW,fx={})
        x=h.full_comparison(snapshot,instruments,histories,ranked,selected,NOW,lambda r,n:"clear",
                            evidence=evidence,functions=(structural,finance,lambda *a:False),rules=RULES)
        self.assertEqual(x["baseline_shortlist"],["A"])
        self.assertEqual(x["research_shortlist"],["B"])
        self.assertEqual(x["evaluated_count"],2)


    def test_exact_model_viable_old_pivot(self):
        try:
            functions=h.model_functions()
        except ModuleNotFoundError as e:
            self.skipTest(f"Full model dependency absent: {e.name}")
        r=bars()
        for b in r[-20:]:
            b.update(open=99.6,close=99.6,high=100,low=99)
        r[-1].update(open=99.6,close=100,high=100,low=99)
        r[-35].update(high=110)
        x=h.evaluate("A",metadata("A"),r,DAY,{},RULES,functions)
        self.assertEqual(x["status"],"POTENTIAL")
        self.assertEqual(x["current"]["target"],110)
        self.assertEqual(x["current"]["stop"],99)

    def test_no_catchup_for_full_experiment(self):
        import a_direct_universe as u
        with self.assertRaisesRegex(ValueError,"full daily universe"):
            u.refresh_daily(catch_up=True,research_observer=lambda *a:None)

    def test_observer_opt_in_does_not_change_default_snapshot(self):
        import a_direct_universe as u
        import a_direct_run_support as support
        a=metadata("A")
        daily=bars(210)
        universe={"instruments":{"A":a}}
        # Supply all histories consumed by the base function; not a download.
        fx=deepcopy(daily)
        for b in fx:
            b.update(open=1.1,high=1.1,low=1.1,close=1.1)
        histories={"A":daily,"SPY":daily,"QQQ":daily,"^VIX":daily,"IMEU.AS":daily,
                   "EURUSD=X":fx}
        ranked={("EU","Industrials"):[("A",dict(a,bars=daily[-70:]))]}
        selection={"A":dict(a,bars=daily[-70:])}
        observes=[]
        def observer(*args):
            observes.append(args)
        with TemporaryDirectory() as td, \
             patch.object(u,"load_snapshot",side_effect=lambda d,k,now=None: universe if k=="universe" else None), \
             patch.object(u,"rank_candidates",return_value=ranked), \
             patch.object(u,"select_shortlist",return_value=selection), \
             patch.object(u,"regime_for",return_value="CAUTION"), \
             patch.object(u,"save_snapshot") as save, \
             patch.object(support,"daily_history_evidence",return_value={"status":"OK"}), \
             patch.object(support,"daily_cache_gaps",return_value={}):
            normal=u.refresh_daily(Path(td),NOW,download=lambda _ : deepcopy(histories),
                                   check_earnings=lambda r,n:"clear")
            self.assertEqual(observes,[])
            experimental=u.refresh_daily(Path(td),NOW,download=lambda _:deepcopy(histories),
                                          check_earnings=lambda r,n:"clear",research_observer=observer)
            self.assertEqual(normal,experimental)
            self.assertEqual(save.call_count,2)
            self.assertEqual(len(observes),1)
            self.assertIn("A",observes[0][2])


if __name__ == "__main__":
    unittest.main()
