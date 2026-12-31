"""Opt-in A-headroom shadow shortlist. Research only; never writes orders or live state.

Reuse A's financial and structure functions, but compute scenario feasibility
before filling the intraday shortlist. No scenario is a live signal.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory

from us_recovery_map import recovery_map

# Deliberately fixed before the experiment, not optimised against 31 Dec.
PRICE_STEPS_ATR = (0., .25, .50, .75, 1.)
NEAR_RATIO = .80  # research prioritisation only; not a financial pass
QUALITY = {"POTENTIAL": 0, "PRICE_SCENARIO": 1, "NEAR_THRESHOLD": 2}


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def comparable_rs(bars, benchmark):
    """Two preceding nonoverlapping 5-session windows, exactly matched dates."""
    if len(bars) < 11:
        return None
    bmap = {x["date"]: x["close"] for x in benchmark}
    points = [bars[i] for i in (-11, -6, -1)]
    if not all(x["date"] in bmap for x in points):
        return None
    return tuple(
        b["close"] / a["close"] - bmap[b["date"]] / bmap[a["date"]]
        for a, b in zip(points, points[1:])
    )


def early_recovery(bars, benchmark):
    rs = comparable_rs(bars, benchmark)
    if rs is None or min(rs) <= 0:
        return False
    # Completed daily bars only. No assertion of accumulation, current volume
    # confirmation, intraday entry or institutional flows.
    prev, recent = bars[-10:-5], bars[-5:]
    return (min(b["low"] for b in recent) > min(b["low"] for b in prev)
            and bars[-1]["close"] > sum(b["close"] for b in recent) / 5
            and bars[-1]["close"] > bars[-6]["close"])


def valid_history(bars):
    dates = [b.get("date") for b in bars]
    if any(not isinstance(d, str) for d in dates) or dates != sorted(set(dates)):
        return False
    for b in bars:
        try:
            o, h, l, c, v = (b[k] for k in ("open", "high", "low", "close", "volume"))
            if not all(math.isfinite(x) and x > 0 for x in (o, h, l, c)) or not math.isfinite(v) or v < 0:
                return False
            if l > min(o, c) or h < max(o, c):
                return False
        except (KeyError, TypeError, ValueError):
            return False
    return True


def model_functions():
    from research_cooperative_market_report import financial_assessment, structural_shadow_v2
    from a_direct_hourly import adverse_gap
    return structural_shadow_v2, financial_assessment, adverse_gap


def a_rules(regime):
    from research_prospective_a_direct import POSITION_BUDGET
    from a_direct_hourly import RISK_BUDGET, MIN_RR
    return POSITION_BUDGET, RISK_BUDGET[regime], MIN_RR[regime]


def price_scenario(key, row, prior, session, fx, price, rules, functions):
    """Same A structural/financial gates, projected at a synthetic next-session bar.

    Not an actual opening price or candle. The hypothetical opening is the last
    completed daily close. Never move an invalidation to meet the math.
    """
    target_fn, financial_fn, adverse_fn = functions
    if not math.isfinite(price) or price <= 0:
        return {"price": price, "status": "INVALID_PRICE"}
    opening = prior[-1]["close"]
    low, high = min(opening, price), max(opening, price)
    partial = dict(date=session, open=opening, high=high, low=low, close=price, volume=0)
    history = prior + [partial]
    adverse = adverse_fn(opening, low, prior, row["atr"])
    gap_atr = (prior[-1]["close"] - opening) / row["atr"]
    retreat_atr = (max(b["high"] for b in prior[-20:]) - low) / row["atr"]
    rec = recovery_map(history)
    stop = rec["recent_10d_low_invalidation_reference_usd"]
    refs = [rec["first_friction_reference_usd"],
            *(z["low_usd"] for z in rec["historical_overhead_pivot_zones"])]
    levels = [v for v in refs if v is not None and v > price]
    result = dict(price=price, stop=stop, gap_atr=gap_atr, retreat_atr=retreat_atr,
                  adverse_gap=adverse, financial_pass=False)
    if not levels or stop is None or not 0 < stop < price:
        return dict(result, status="STRUCTURAL_LEVELS_MISSING")
    baseline = min(levels)
    # This first friction is reported separately from the scanner's structural target.
    context = dict(symbol=key, venue=row["exchange"], currency=row["currency"],
                   session=session, price=price, day_high=high, day_low=low,
                   intraday_structure={"quality": False})
    structure = target_fn(history, price, baseline, stop, row["currency"], fx, context)
    target = structure.get("target")
    if target is None or not math.isfinite(target) or target <= price:
        return dict(result, status="STRUCTURAL_LEVELS_MISSING", first_friction=baseline)
    initial, book, min_rr = rules
    def assess(budget, required):
        a = financial_fn(dict(context, position_budget_eur=budget), price, target, stop,
                         row["currency"], fx, False)
        gain, rr = a["net_gain_eur"], a["net_rr"]
        passed = bool(a["financial_pass"] and rr >= required)
        return dict(budget_eur=budget, minimum_rr=required, quantity=a["quantity"],
                    cost_eur=a["cost_eur"], net_gain_eur=gain, net_risk_eur=a["net_risk_eur"],
                    net_rr=rr, gain_shortfall_eur=round(max(0., 150-gain), 2),
                    rr_shortfall=round(max(0., required-rr), 4), passed=passed)
    first, second = assess(initial, 2.), assess(book, min_rr)
    score = min(first["net_gain_eur"]/150, first["net_rr"]/2,
                second["net_gain_eur"]/150, second["net_rr"]/min_rr)
    passed = first["passed"] and second["passed"] and not adverse
    return dict(result, status="ADVERSE_GAP" if adverse else
                "POTENTIAL" if passed else "FINANCIAL_BLOCK",
                first_friction=baseline, target=target,
                target_distance_pct=100*(target/price-1),
                stop_distance_pct=100*(1-stop/price),
                financial_pass=passed, closeness=score, initial=first, regime_book=second)


def evaluate(key, row, prior, session, rates, rules, functions, *, fx_cutoff=None):
    prior = [b for b in prior if b["date"] < session]
    common = dict(instrument=key, market=row["market"], sector=row["sector"],
                  currency=row["currency"], exchange=row["exchange"], session=session,
                  data_status="DAILY_SCENARIO_ONLY", trade_ready=False,
                  broker_verified=False, entry_signal=False)
    if len(prior) < 65 or not valid_history(prior):
        return dict(common, status="DAILY_HISTORY_INVALID")
    if not isinstance(row.get("atr"), (float, int)) or not math.isfinite(row["atr"]) or row["atr"] <= 0:
        return dict(common, status="ATR_INVALID")
    currency = row["currency"]
    fx = None
    if currency != "EUR":
        # Strictly prior FX bar, same rule as A; do not use a partial/current bar.
        from research_prospective_a_direct import prior_fx
        fx = prior_fx(rates, min(session, fx_cutoff or session), currency)
        if not fx or not math.isfinite(fx["close"]) or fx["close"] <= 0:
            return dict(common, status="FX_MISSING")
    p = prior[-1]["close"]
    scenarios = [dict(price_scenario(key, row, prior, session, fx, p-step*row["atr"],
                                    rules, functions), step_atr=step)
                 for step in PRICE_STEPS_ATR]
    current = scenarios[0]
    eligible = [s for s in scenarios[1:] if s.get("financial_pass")]
    near = current.get("status") == "FINANCIAL_BLOCK" and current.get("closeness", -math.inf) >= NEAR_RATIO
    if current.get("financial_pass"):
        status, trigger = "POTENTIAL", current
    elif eligible:
        status, trigger = "PRICE_SCENARIO", eligible[0]
    elif near:
        status, trigger = "NEAR_THRESHOLD", current
    else:
        status, trigger = "WATCH", None
    return dict(common, status=status, daily_bar_date=prior[-1]["date"],
                fx_bar_utc=iso(fx["ts"]) if fx else None, reference_price=p,
                current=current, trigger=trigger, scenarios=scenarios)


def select_research(results, now, metadata, check_earnings, known_events=None):
    """At most two per market/sector; no forced filler or fabricated setup."""
    buckets = defaultdict(list)
    for k, item in results.items():
        if item["status"] in QUALITY:
            buckets[(item["market"], item["sector"])].append(k)
    selected, events = [], {}
    known_events = known_events or {}
    for bucket in sorted(buckets):
        def sort_key(k):
            item = results[k]
            scenario = item["trigger"]
            return (QUALITY[item["status"]], scenario["step_atr"],
                    -scenario.get("closeness", -math.inf),
                    -item.get("relative_strength", 0), k)
        # Same cap on event lookups as A: four candidates per sector.
        accepted = 0
        for k in sorted(buckets[bucket], key=sort_key)[:4]:
            state = known_events[k] if k in known_events else check_earnings(metadata[k], now)
            events[k] = state
            if state == "blackout":
                continue
            selected.append(k)
            accepted += 1
            if accepted == 2:
                break
    return selected, events


def calendar_evidence(row, now, bars):
    import exchange_calendars as xc
    from a_direct_universe import EXCHANGES
    from a_direct_run_support import daily_history_evidence
    calendar = xc.get_calendar(EXCHANGES[row["exchange"]][2])
    day = datetime.fromtimestamp(now, calendar.tz).date().isoformat()
    session = calendar.date_to_session(day, direction="next").date().isoformat()
    ok = daily_history_evidence(row["exchange"], now, bars)["status"] == "OK"
    return session, ok


def full_comparison(snapshot, instruments, histories, ranked, selected, now, check_earnings,
                    *, evidence=calendar_evidence, functions=None, rules=None):
    """Called only by the explicit research observer during a FULL daily refresh."""
    from a_direct_universe import BENCHMARKS, atr14, returns
    functions = functions or model_functions()
    rules = rules or a_rules(snapshot["regime"])
    rank_map = {key: row for bucket in ranked.values() for key, row in bucket}
    results, omitted, meta = {}, {}, {}
    for key, raw in sorted(instruments.items()):
        cutoff = iso(now)[:10]
        bars = [b for b in histories.get(raw["yahoo_ticker"], []) if b.get("date", "") < cutoff]
        bench = [b for b in histories.get(BENCHMARKS.get(raw["market"]), []) if b.get("date", "") < cutoff]
        if len(bars) < 210 or len(bench) < 61 or not valid_history(bars) or not valid_history(bench):
            omitted[key] = "MISSING_OR_INVALID_HISTORY"
            continue
        try:
            session, ok = evidence(raw, now, bars)
        except (ValueError, KeyError, TypeError, IndexError):
            omitted[key] = "CALENDAR_UNVERIFIED"
            continue
        if not ok or bars[-1]["date"] != bench[-1]["date"]:
            omitted[key] = "PRIOR_SESSION_OR_BENCHMARK_MISMATCH"
            continue
        # A-quality pool plus a separate early-recovery sleeve. It does not
        # bypass A's ATR/liquidity limits or the downstream A financial gates.
        row = rank_map.get(key)
        lane = "A_TREND"
        if row is None:
            currency = raw["currency"]
            if currency == "EUR":
                rate = 1.
            else:
                from research_prospective_a_direct import prior_fx
                fx = prior_fx(snapshot["fx"], min(session, iso(now)[:10]), currency)
                rate = fx["close"] if fx else None
            if (not rate or rate <= 0 or raw["sector"] == "UNKNOWN"
                    or median(b["close"]*b["volume"]/rate for b in bars[-20:]) < 5_000_000):
                omitted[key] = "LIQUIDITY_OR_IDENTITY"
                continue
            atr = atr14(bars)
            if not .008 <= atr/bars[-1]["close"] <= .06 or not early_recovery(bars, bench):
                omitted[key] = "TREND_OR_EARLY_RECOVERY_NOT_PRESENT"
                continue
            rs = sum(returns(bars, d)-returns(bench, d) for d in (20, 60))/2
            row = dict(raw, atr=atr, relative_strength=rs, bars=bars[-70:])
            lane = "EARLY_RECOVERY"
        item = evaluate(key, row, bars[-70:], session, snapshot["fx"], rules, functions, fx_cutoff=iso(now)[:10])
        item.update(lane=lane, relative_strength=row["relative_strength"],
                    rs_two_5d_windows=comparable_rs(bars, bench))
        results[key], meta[key] = item, row
    events_known = {k: v["earnings_status"] for k, v in selected.items()}
    new, events = select_research(results, now, meta, check_earnings, events_known)
    return report(snapshot, results, omitted, list(selected), new, events, len(instruments),
                  "FULL_DAILY_COMPARISON", rules)


def report(snapshot, results, omitted, baseline, selected, events, universe_count, scope, rules):
    return dict(
        version=1, scope=scope, generated_at=iso(snapshot["generated_at"]),
        regime=snapshot["regime"], rules=dict(initial_budget_eur=rules[0], book_budget_eur=rules[1],
                                             initial_minimum_gain_eur=150, book_minimum_rr=rules[2],
                                             price_steps_atr=PRICE_STEPS_ATR, near_ratio=NEAR_RATIO),
        universe_count=universe_count, evaluated_count=len(results), unknown_or_excluded_count=len(omitted),
        status_counts=dict(Counter(v["status"] for v in results.values())),
        excluded_counts=dict(Counter(omitted.values())), baseline_shortlist=baseline,
        research_shortlist=selected, research_events=events,
        candidates=results, excluded=omitted, live_signal=False, trade_ready=False,
        note="Daily hypothetical scenarios; no actual intraday entry, no validated event/broker data. "
             "A's target/stop/budgets unchanged. No portfolio, notifications or orders.")


def cached_comparison(snapshot, *, evidence=calendar_evidence, functions=None, rules=None):
    """Only existing saved shortlist bars; never claim coverage of the full universe."""
    functions = functions or model_functions()
    rules = rules or a_rules(snapshot["regime"])
    now = snapshot["generated_at"]
    results, omitted, meta = {}, {}, {}
    for key, row in sorted(snapshot["instruments"].items()):
        if key not in snapshot["shortlist"]:
            omitted[key] = "NOT_IN_PREEXISTING_SHORTLIST"
            continue
        bars = row.get("bars", [])
        if not bars or not valid_history(bars):
            omitted[key] = "MISSING_OR_INVALID_HISTORY"
            continue
        try:
            session, ok = evidence(row, now, bars)
        except (ValueError, KeyError, TypeError, IndexError):
            omitted[key] = "CALENDAR_UNVERIFIED"
            continue
        if not ok:
            omitted[key] = "PRIOR_SESSION_MISMATCH"
            continue
        item = evaluate(key, row, bars, session, snapshot["fx"], rules, functions, fx_cutoff=iso(now)[:10])
        item.update(lane="A_CACHED_SHORTLIST", relative_strength=row["relative_strength"])
        results[key], meta[key] = item, row
    selected, events = select_research(results, now, meta, lambda row, now: row["earnings_status"])
    return report(snapshot, results, omitted, snapshot["shortlist"], selected, events,
                  len(snapshot["instruments"]), "CACHED_SHORTLIST_ONLY", rules)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--cached", type=Path, help="Read one saved daily snapshot (partial coverage).")
    mode.add_argument("--full", action="store_true", help="Explicitly run current full daily comparison.")
    parser.add_argument("--directory", type=Path, default=Path("state/a-direct-market-data"),
                        help="READ-ONLY source for the validated weekly universe.")
    args = parser.parse_args()
    if args.cached:
        result = cached_comparison(json.loads(args.cached.read_text()))
    else:
        from a_direct_universe import load_snapshot, refresh_daily, save_snapshot
        now = datetime.now(timezone.utc).timestamp()
        universe = load_snapshot(args.directory, "universe", now)
        if universe is None:
            parser.error("No valid read-only weekly universe. Do not initialize production state.")
        reports = []
        def observer(snapshot, instruments, histories, ranked, selected, now, check_earnings):
            reports.append(full_comparison(snapshot, instruments, histories, ranked, selected, now,
                                           check_earnings))
        # Never pass live state_dir or use the real market-data directory for writes.
        with TemporaryDirectory(prefix="a-headroom-") as directory, redirect_stdout(sys.stderr):
            private = Path(directory)
            save_snapshot(private, universe)
            refresh_daily(private, now=now, state_dir=None, catch_up=False, research_observer=observer)
        if len(reports) != 1:
            raise RuntimeError("No complete comparison produced")
        result = reports[0]
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
