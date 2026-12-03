"""Isolated research: price/volume proxies, NOT observed institutional flows."""
import math
from datetime import date

US = dict(technology="XLK", financials="XLF", energy="XLE", health="XLV",
          industrials="XLI", materials="XLB", staples="XLP", discretionary="XLY",
          utilities="XLU", real_estate="XLRE", communications="XLC")
WINDOWS = (1, 5, 10, 20)

def valid_series(rows):
    if not isinstance(rows, list) or len(rows) < 21:
        return False
    try:
        dates = [date.fromisoformat(r["date"]) for r in rows]
        return dates == sorted(set(dates)) and all(
            type(r[k]) in (int, float) and math.isfinite(r[k]) and r[k] > 0
            for r in rows for k in ("close", "volume"))
    except (ValueError, KeyError, TypeError):
        return False

def compare(rows, benchmark, expected_session):
    if not valid_series(rows) or not valid_series(benchmark):
        return {"status": "DATA_BLOCKED"}
    if [r["date"] for r in rows[-21:]] != [r["date"] for r in benchmark[-21:]] or rows[-1]["date"] != expected_session:
        return {"status": "SESSION_MISMATCH"}
    def ret(series, n):
        return 100 * (series[-1]["close"] / series[-1-n]["close"] - 1)
    relative = {n: ret(rows,n)-ret(benchmark,n) for n in WINDOWS}
    acceleration = relative[5] - (relative[10]-relative[5])
    baseline = sum(r["volume"] for r in rows[-21:-1])/20
    rvol = rows[-1]["volume"]/baseline
    up_volume = down_volume = 0
    for a,b in zip(rows[-11:-1], rows[-10:]):
        if b["close"] > a["close"]: up_volume += b["volume"]
        elif b["close"] < a["close"]: down_volume += b["volume"]
    pressure = (up_volume-down_volume)/(up_volume+down_volume) if up_volume+down_volume else None
    return {"status":"PROXY_ONLY", "session":expected_session,
            "relative_returns_pp":relative, "acceleration_proxy_pp":acceleration,
            "relative_volume":rvol, "signed_volume_proxy":pressure,
            "emerging_strength":relative[5]>0 and acceleration>0 and pressure is not None and pressure>0,
            "institutional_flow_verified":False, "trade_ready":False}

def sector_report(series, benchmark, expected_session):
    results = {name:compare(series.get(symbol),benchmark,expected_session) for name,symbol in US.items()}
    return {"sectors":results,"coverage":sum(r["status"]=="PROXY_ONLY" for r in results.values()),
            "expected":len(US),"trade_ready":False,"notify":False,
            "institutional_flow_verified":False}
