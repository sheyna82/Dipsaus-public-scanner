"""Manual watch research only; provider prices are not broker execution quotes."""
import math

def evaluate(symbol, item, h, now):
    row = dict(symbol=symbol, watch_type="MANUAL-RECOVERY", market="US" if item.get("currency")=="USD" else "EU", status="WATCH", execution_ready=False, prealert_trigger_observed=False)
    if len(h)<20 or h[["Low","High","Close"]].tail(20).isna().any().any():
        return dict(row,status="DATA-BLOCKED")
    idx=h.index[-1]
    if idx.tzinfo is None:
        return dict(row,status="DATA-BLOCKED")
    ts=idx.to_pydatetime()
    age=(now-ts).total_seconds()
    p=float(h.Close.iloc[-1])
    recent=h.tail(12)
    a=float(recent.Low.iloc[:6].min())
    b=float(recent.Low.iloc[6:].min())
    resistance=float(h.High.iloc[:-12].max())
    fresh=-30<=age<=120
    structural=b>a and p>float(recent.Close.iloc[:-1].max()) and p>b
    row.update(provider_quote=p,provider_quote_utc=ts.isoformat(),provider_freshness_pass=fresh,higher_low_observed=b>a,recent_reclaim_observed=structural,structural_low=b,observed_session_high=resistance)
    # This is only a technical heads-up. No financial or broker confirmation.
    if fresh and structural and all(math.isfinite(x) for x in (p,a,b,resistance)) and p>0 and b>0:
        row.update(status="EARLY-RECOVERY-WATCH",manual_recovery_evidence=True)
    return row
