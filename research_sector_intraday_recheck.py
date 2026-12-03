import math
def assess(bars, ceiling, invalidation):
    if len(bars)<12 or not math.isfinite(ceiling) or not math.isfinite(invalidation) or ceiling<=invalidation:
        return "DATA_BLOCKED"
    b=bars[-12:]
    if any(not all(math.isfinite(x[k]) and x[k]>0 for k in ("close","low","high","volume")) for x in b):
        return "DATA_BLOCKED"
    if any(x["low"]<=invalidation for x in b): return "INVALIDATION_BREACHED"
    last=b[-1]["close"]
    if last>ceiling: return "ABOVE_ZONE"
    # Require a prior local low and two completed rising closes, not just a cheap quote.
    low=min(x["low"] for x in b[:-2])
    if min(x["low"] for x in b[-2:])<=low: return "RECOVERY_UNCONFIRMED"
    if not b[-3]["close"]<b[-2]["close"]<last: return "RECOVERY_UNCONFIRMED"
    if b[-1]["volume"]<sum(x["volume"] for x in b[:-1])/11: return "VOLUME_UNCONFIRMED"
    return "RECOVERY_PROXY_REVIEW_REQUIRED"
