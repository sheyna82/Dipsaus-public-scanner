"""Stock-level proxy screening; no institutional flow or execution claims."""
from research_sector_flow_proxy import compare, valid_series

def screen_stock(rows, sector, market, expected_session):
    relative_sector=compare(rows,sector,expected_session)
    relative_market=compare(rows,market,expected_session)
    if any(r["status"]!="PROXY_ONLY" for r in (relative_sector,relative_market)):
        return {"status":"DATA_BLOCKED","trade_ready":False}
    recent=rows[-20:]
    low=min(r["close"] for r in recent)
    high=max(r["close"] for r in recent)
    close=recent[-1]["close"]
    rebound=100*(close/low-1)
    drawdown=100*(low/high-1)
    turnover=sum(r["close"]*r["volume"] for r in recent)/20
    pressure=relative_sector["signed_volume_proxy"]
    flags={"early_rebound":0<rebound<=8,"prior_pullback":drawdown<=-5,
           "positive_pressure":pressure is not None and pressure>0,
           "sector_acceleration":relative_sector["acceleration_proxy_pp"]>0,
           "market_acceleration":relative_market["acceleration_proxy_pp"]>0,
           "liquid":turnover>=50_000_000}
    return {"status":"ACCUMULATION_PROXY_WATCH" if all(flags.values()) else "RESEARCH_REJECTED",
            "flags":flags,"rebound_pct":rebound,"range_drawdown_pct":drawdown,
            "avg_dollar_turnover":turnover,"relative_sector":relative_sector,
            "relative_market":relative_market,"thresholds_calibrated":False,
            "trade_ready":False,"institutional_flow_verified":False}
