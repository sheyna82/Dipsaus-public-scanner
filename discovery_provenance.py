"""Research provenance only; no order or notification eligibility changes."""
from datetime import datetime, timezone
from math import isfinite

def register(ledger, *, symbol, group, discovered_utc, quote, evidence_id, independent=False):
    if group not in ('A','B','C','D') or not isinstance(symbol,str) or not symbol.strip():
        raise ValueError('INVALID_DISCOVERY_IDENTITY')
    stamp = datetime.fromisoformat(discovered_utc.replace('Z','+00:00'))
    if stamp.tzinfo is None or stamp > datetime.now(timezone.utc):
        raise ValueError('INVALID_DISCOVERY_TIME')
    if not isinstance(quote,(float,int)) or isinstance(quote,bool) or not isfinite(quote) or quote <= 0 or not evidence_id:
        raise ValueError('MISSING_DISCOVERY_EVIDENCE')
    row = dict(symbol=symbol, group=group, discovered_utc=stamp.astimezone(timezone.utc).isoformat(),
               quote=quote, evidence_id=evidence_id, independent=independent is True)
    key = (symbol,group)
    old = ledger.setdefault(symbol, {}).get(group)
    if old is None:
        ledger[symbol][group] = row
    elif old != row:
        raise ValueError('DISCOVERY_ALREADY_REGISTERED')
    return ledger[symbol][group]

def label(ledger, symbol, route):
    rows = ledger.get(symbol,{})
    chat = rows.get('C',{})
    auto = any(rows.get(g,{}).get('independent') is True for g in ('A','B'))
    if chat.get('independent') is True and auto:
        return 'DUBBELE ONTDEKKING'
    if route == 'MANUAL-RECOVERY' and chat.get('evidence_id') and rows.get('D', {}).get('evidence_id'):
        return 'CHATGPT + DIPSAUS'
    return {'MANUAL-RECOVERY':'HANDMATIGE VOLGLIJST','AUTO-US-DISCOVERY':'DIPSAUS AUTO'}.get(route,'HERKOMST ONBEKEND')


def merge_ledgers(destination, source):
    """Merge immutable discovery records without modifying either input."""
    from copy import deepcopy
    merged = deepcopy(destination)
    for symbol, groups in source.items():
        for group, row in groups.items():
            if row.get('symbol') != symbol or row.get('group') != group:
                raise ValueError('INVALID_DISCOVERY_IDENTITY')
            register(merged, **row)
    return merged


def register_chatgpt_candidate(ledger, *, symbol, discovered_utc, quote,
                               evidence_id, accepted_utc, acceptance_evidence_id):
    """Explicit C discovery and D watch acceptance; never infer from a ticker."""
    from copy import deepcopy
    updated = deepcopy(ledger)
    register(updated, symbol=symbol, group='C', discovered_utc=discovered_utc,
             quote=quote, evidence_id=evidence_id, independent=False)
    if datetime.fromisoformat(accepted_utc.replace('Z','+00:00')) < datetime.fromisoformat(discovered_utc.replace('Z','+00:00')):
        raise ValueError('ACCEPTANCE_BEFORE_DISCOVERY')
    register(updated, symbol=symbol, group='D', discovered_utc=accepted_utc,
             quote=quote, evidence_id=acceptance_evidence_id, independent=False)
    return updated
