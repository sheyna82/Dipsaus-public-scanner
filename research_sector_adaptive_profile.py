import math
import statistics as s
def profile(bars):
    if len(bars)<61: return {"status":"DATA_BLOCKED"}
    b=bars[-61:]
    if any(not all(math.isfinite(x[k]) and x[k]>0 for k in ("close","high","low","volume")) or not x["low"]<=x["close"]<=x["high"] for x in b): return {"status":"DATA_BLOCKED"}
    tr=[max(x["high"]-x["low"],abs(x["high"]-p["close"]),abs(x["low"]-p["close"]))/p["close"] for p,x in zip(b,b[1:])]
    ret=[x["close"]/p["close"]-1 for p,x in zip(b,b[1:])]
    pullbacks=[1-b[i]["close"]/max(x["close"] for x in b[i-10:i+1]) for i in range(10,len(b))]
    atr=s.mean(tr[-14:])
    return {"status":"PROFILE_OBSERVED","atr14_pct":100*atr,"median_daily_range_pct":100*s.median(tr),"daily_return_volatility_pct":100*s.stdev(ret),"median_10d_pullback_pct":100*s.median(pullbacks),"upper_quartile_10d_pullback_pct":100*s.quantiles(pullbacks,n=4)[2],"median_daily_volume":s.median(x["volume"] for x in b[:-1]),"latest_volume_ratio":b[-1]["volume"]/s.median(x["volume"] for x in b[:-1]),"research_near_zone_pct":100*atr*.5,"trade_ready":False}
