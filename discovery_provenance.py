"""Research provenance only; no order or notification eligibility changes."""
from datetime import datetime, timezone
from math import isfinite

def register(ledger, *, symbol, group, discovered_utc, quote, evidence_id, independent=False,
             first_exposure_utc=None, independence_audit_evidence_id=None,
             quote_kind=None):
    if group not in ('A','B','C','D') or not isinstance(symbol,str) or not symbol.strip():
        raise ValueError('INVALID_DISCOVERY_IDENTITY')
    stamp = datetime.fromisoformat(discovered_utc.replace('Z','+00:00'))
    if stamp.tzinfo is None or stamp > datetime.now(timezone.utc):
        raise ValueError('INVALID_DISCOVERY_TIME')
    if not isinstance(quote,(float,int)) or isinstance(quote,bool) or not isfinite(quote) or quote <= 0 or not evidence_id:
        raise ValueError('MISSING_DISCOVERY_EVIDENCE')
    row = dict(symbol=symbol, group=group, discovered_utc=stamp.astimezone(timezone.utc).isoformat(),
               quote=quote, evidence_id=evidence_id, independent=independent is True)
    if quote_kind is not None:
        if quote_kind not in ('historical_close', 'unverified_reference'):
            raise ValueError('INVALID_QUOTE_KIND')
        row['quote_kind'] = quote_kind
    if first_exposure_utc is not None or independence_audit_evidence_id is not None:
        if group != 'D' or not isinstance(first_exposure_utc, str) or not isinstance(independence_audit_evidence_id, str) or not independence_audit_evidence_id.strip():
            raise ValueError('INVALID_EXPOSURE_EVIDENCE')
        exposure = datetime.fromisoformat(first_exposure_utc.replace('Z', '+00:00'))
        if exposure.tzinfo is None or exposure > stamp:
            raise ValueError('INVALID_EXPOSURE_TIME')
        row['first_exposure_utc'] = exposure.astimezone(timezone.utc).isoformat()
        row['independence_audit_evidence_id'] = independence_audit_evidence_id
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
    # A flag alone is not evidence. Require an audited exposure boundary.
    proof = rows.get('D', {})
    auto = any(independent_pair(chat, rows.get(g, {}), proof) for g in ('A','B'))
    if auto:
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
             quote=quote, evidence_id=evidence_id, independent=False,
             quote_kind='unverified_reference')
    if datetime.fromisoformat(accepted_utc.replace('Z','+00:00')) < datetime.fromisoformat(discovered_utc.replace('Z','+00:00')):
        raise ValueError('ACCEPTANCE_BEFORE_DISCOVERY')
    register(updated, symbol=symbol, group='D', discovered_utc=accepted_utc,
             quote=quote, evidence_id=acceptance_evidence_id, independent=False,
             quote_kind='unverified_reference')
    return updated


def independent_pair(chat, auto, acceptance):
    """Conservative overlap gate: both discoveries precede documented exposure."""
    try:
        if not (chat.get('independent') is True and auto.get('independent') is True):
            return False
        ids = [row['evidence_id'] for row in (chat, auto, acceptance)]
        if not all(isinstance(x, str) and x.strip() for x in ids) or len(set(ids)) != 3:
            return False
        # Acceptance alone is not proof of first exposure. Require explicit
        # audited first-exposure evidence, supplied by a future verified intake.
        boundary = acceptance['first_exposure_utc']
        audit = acceptance['independence_audit_evidence_id']
        if not isinstance(audit, str) or not audit.strip() or audit in ids:
            return False
        parse = lambda value: datetime.fromisoformat(value.replace('Z', '+00:00'))
        c, a, d, e = map(parse, (chat['discovered_utc'], auto['discovered_utc'],
                                acceptance['discovered_utc'], boundary))
        return c < e and a < e and e <= d
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
