"""Research-only EUR scenario; broker quotes are required only for final review."""
import math
def preview(entry, resistance, invalidation, usd_per_eur, cost_eur, budget_eur=3500):
    values=(entry,resistance,invalidation,usd_per_eur,cost_eur,budget_eur)
    if not all(math.isfinite(x) for x in values) or not (0<invalidation<entry<resistance and usd_per_eur>0 and cost_eur>=0 and budget_eur>cost_eur):
        return {"status":"INVALID_SCENARIO","trade_ready":False}
    shares=math.floor((budget_eur-cost_eur)*usd_per_eur/entry)
    profit=shares*(resistance-entry)/usd_per_eur-cost_eur
    risk=shares*(entry-invalidation)/usd_per_eur+cost_eur
    rr=profit/risk if risk>0 else 0
    passed=shares>0 and profit>=150 and rr>=2
    return {"status":"PRELIMINARY_BROKER_CHECK_REQUIRED" if passed else "FINANCIAL_REJECTED",
            "shares":shares,"net_profit_eur":profit,"net_risk_eur":risk,"net_rr":rr,
            "assumed_roundtrip_cost_eur":cost_eur,"broker_verified":False,
            "trade_ready":False,"notify":False}
