"""Research-only assessment history, separate from immutable discovery records."""
from copy import deepcopy
from datetime import datetime, timezone
from us_execution_gate import evaluate_trade

def record_assessment(history, discoveries, *, symbol, group, evidence_id,
                      evidence, now, budget_eur=3500, max_risk_eur=None):
    if group not in ('A','B','C','D') or group not in discoveries.get(symbol, {}):
        raise ValueError('DISCOVERY_REQUIRED')
    if not isinstance(evidence_id, str) or not evidence_id.strip():
        raise ValueError('EVIDENCE_ID_REQUIRED')
    if now.utcoffset() is None or now > datetime.now(timezone.utc):
        raise ValueError('INVALID_ASSESSMENT_TIME')
    discovered = datetime.fromisoformat(discoveries[symbol][group]['discovered_utc'])
    if now < discovered or evidence.get('symbol') != symbol:
        raise ValueError('ASSESSMENT_IDENTITY_OR_TIME_MISMATCH')
    result = evaluate_trade(evidence, now=now, budget_eur=budget_eur,
                            max_risk_eur=max_risk_eur)
    row = dict(symbol=symbol, group=group, evidence_id=evidence_id,
               checked_utc=now.astimezone(timezone.utc).isoformat(),
               budget_eur=budget_eur, max_risk_eur=max_risk_eur,
               result=result)
    updated = deepcopy(history)
    rows = updated.setdefault(symbol, {}).setdefault(group, {})
    if evidence_id in rows and rows[evidence_id] != row:
        raise ValueError('ASSESSMENT_CONFLICT')
    rows[evidence_id] = row
    return updated
