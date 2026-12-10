"""Selective phase upgrades and profit decisions. Reserve before sending; no duplicate retries."""
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import urllib.request

# Provider symbols are not always searchable verbatim in DEGIRO.
# Display verified issuer names and ISINs; never change quote-feed symbols.
BROKER_IDENTIFIERS = {
    'MC.PA': ('LVMH Moet Hennessy Louis Vuitton', 'FR0000121014'),
    'STLAM.MI': ('Stellantis N.V.', 'NL00150001Q9'),
    'KER.PA': ('Kering SA', 'FR0000121485'),
    'FER.MC': ('Ferrovial SE', 'NL0015001FS8'),
}

def broker_search_hint(symbol):
    item = BROKER_IDENTIFIERS.get(symbol)
    if not item:
        return ''
    return 'DEGIRO zoeken: ' + item[0] + ' | ISIN ' + item[1] + '\\n'

RANK = {'BOTTOM-RECOVERY': 1, 'BREAKOUT-SEEN': 2, 'BREAKOUT-HOLD-RETEST': 3, 'EXECUTION-NEAR': 4}


def phase(row):
    text = ' '.join(str(row.get(k, '')) for k in ('status', 'triggered_route', 'trigger_route', 'route', 'setup_phase')).upper()
    yes = lambda *keys: any(bool(row.get(k)) for k in keys)
    breakout = yes('breakout_observed', 'breakout_seen', 'breakout_confirmed') or 'BREAKOUT' in text
    hold = yes('breakout_hold_observed', 'retest_hold_observed', 'hold_observed', 'higher_low_observed', 'recent_reclaim_observed')
    if row.get('market') == 'US':
        hold = hold or yes('reclaim_observed') or ('RETEST' in text and ('HOLD' in text or 'TURN' in text))
    execution = yes('execution_near', 'buy_ready', 'execution_qualified') or any(x in text for x in ('BUY-READY', 'KOOPKLAAR', 'EXECUTION-NEAR', 'VERY-NEAR-BUY-READY'))
    if execution: return 'EXECUTION-NEAR'
    if row.get('watch_type') == 'AUTO-US-DISCOVERY' and row.get('intraday_hold_confirmed'):
        return 'BREAKOUT-HOLD-RETEST' if breakout else 'BREAKOUT-SEEN' if row.get('hold_observed') else 'BOTTOM-RECOVERY'
    if breakout and hold: return 'BREAKOUT-HOLD-RETEST'
    if breakout: return 'BREAKOUT-SEEN'
    return 'BOTTOM-RECOVERY'


def ntfy_topic():
    import re

    topic = os.environ.get('NTFY_TOPIC', '')
    if not topic:
        raise RuntimeError('NOTIFICATION_SECRET_NOT_CONFIGURED')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', topic):
        raise RuntimeError('NOTIFICATION_TOPIC_INVALID')
    return topic


def send_ntfy(topic, symbol, body, *, priority=5):
    """Send one message using the shared DIPSAUS ntfy transport."""
    req = urllib.request.Request(
        'https://ntfy.sh/' + topic, data=body.encode(), method='POST',
        headers={'Title': 'DIPSAUS - ' + symbol, 'Priority': str(priority)})
    with urllib.request.urlopen(req, timeout=15) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError('NOTIFICATION_DELIVERY_UNCERTAIN')


def reserve_send(store, state, key, record, symbol, body, sender=None):
    """Persist delivery outcomes; never silently treat a failed push as sent.

    An ambiguous network outcome is intentionally NOT automatically retried:
    the ntfy server may have accepted it before the connection failed.
    """
    from urllib.error import HTTPError

    topic = ntfy_topic() if sender is None else None

    record['delivery'] = 'reserved'
    state['signals'][key] = record
    store.save(state)
    try:
        if sender:
            sender(symbol, body)
        else:
            send_ntfy(topic, symbol, body)
    except HTTPError as exc:
        # A definite HTTP rejection is not a delivered notification.
        record['delivery'] = 'rejected'
        record['delivery_error'] = 'HTTP_' + str(exc.code)
        store.save(state)
        raise RuntimeError('NOTIFICATION_HTTP_REJECTED_' + str(exc.code)) from None
    except Exception:
        record['delivery'] = 'uncertain'
        record['delivery_error'] = 'NETWORK_OR_SENDER_ERROR'
        store.save(state)
        if sender is not None:
            raise  # Preserve injected sender exceptions for regression tests.
        raise RuntimeError('NOTIFICATION_DELIVERY_UNCERTAIN') from None
    record['delivery'] = 'sent'
    record.pop('delivery_error', None)
    store.save(state)


def notify(store, state, entries, exits, sender=None):
    store.require_exclusive_sender()
    for row in entries:
        if row.get('watch_type') == 'MANUAL-RECOVERY':
            if (row.get('provider_freshness_pass') and row.get('manual_recovery_evidence')
                    and row.get('higher_low_observed') and row.get('recent_reclaim_observed')):
                symbol = row.get('symbol')
                day = datetime.now(timezone.utc).date().isoformat()
                key = f'MANUAL-RECOVERY|{symbol}|{day}'
                if symbol and key not in state.setdefault('signals', {}):
                    record = {'day': day, 'notification_schema_version': 16,
                              'notified_utc': datetime.now(timezone.utc).isoformat()}
                    body = (f'{symbol}: VROEG HERSTEL - GEEN instapbevestiging. '
                            f'Providerkoers: {row.get("provider_quote")}. '
                            'Controleer DEGIRO bied/laat, eerste weerstand, invalidatie, '
                            'netto EUR150 en netto R/R >=2 na alle kosten, nieuws en portefeuille. '
                            'Geen automatische order.')
                    reserve_send(store, state, key, record, symbol, body, sender)
            continue
        # Selective early US recovery heads-up: not a money-qualified buy alert.
        # Daily per-symbol dedupe and global cap avoid notification storms.
        if (row.get('watch_type') == 'AUTO-US-DISCOVERY'
                and row.get('status') == 'EARLY-RECOVERY-WATCH'
                and row.get('provider_freshness_pass')
                and row.get('phone_notification_eligible')
                and row.get('early_turn_observed')
                and row.get('structure_available')):
            symbol = row.get('symbol')
            day = datetime.now(timezone.utc).date().isoformat()
            key = f'US-EARLY|{symbol}|{day}'
            already = sum(1 for k in state.setdefault('signals', {})
                          if k.startswith('US-EARLY|') and k.endswith('|' + day))
            if symbol and key not in state['signals'] and already < 3:
                record = {'day': day, 'notification_schema_version': 14,
                          'notified_utc': datetime.now(timezone.utc).isoformat()}
                body = (f'{symbol}: VROEGE HERSTELKANS (onderzoeksseintje, GEEN koopbevestiging).\n'
                        f'Providerkoers: {row.get("provider_quote")}; '
                        f'dagbodem: {row.get("day_low")}; '
                        f'opleving vanaf bodem: {row.get("rebound_from_day_low_pct")}%.' 
                        ' Controleer NU DEGIRO bied/laat/spread, zelfstandige bodemstructuur, '
                        'actuele invalidatie, eerste echte weerstand en verdere herstelzone, '
                        'R/R >=2 en realistische bruto EUR-winst >=150 bij EUR3500; '
                        'nieuws, earnings en portefeuillerisico. Geen automatische order.')
                reserve_send(store, state, key, record, symbol, body, sender)
        # Research-only early recovery for an existing RENK holding.
        # Never interpret a delayed quote as an executable buy signal.
        if (row.get('watch_type') == 'PORTFOLIO-REENTRY'
                and row.get('symbol') == 'R3NK.DE'
                and row.get('provider_freshness_pass')
                and row.get('recent_reclaim_observed')
                and (row.get('rebound_from_5d_low_pct') or 0) >= 5
                and (row.get('day_change_pct') or 0) >= 2):
            day = datetime.now(timezone.utc).date().isoformat()
            key = 'RESEARCH|R3NK.DE|EARLY|' + day
            if key not in state.setdefault('signals', {}):
                record = {'day': day, 'notification_schema_version': 15,
                          'notified_utc': datetime.now(timezone.utc).isoformat()}
                body = ('RENK: VROEGE HERSTELWAARSCHUWING (GEEN bijkoopbevestiging). '
                        'Sterke opleving vanaf vijfdaagse bodem en positieve dagbeweging. '
                        'Controleer DEGIRO, zelfstandige setup, hogere bodem, volume, '
                        'invalidatie, R/R en bruto EUR-winst. Geen automatische order.')
                reserve_send(store, state, key, record, 'R3NK.DE', body, sender)
        if not row.get('prealert_trigger_observed'): continue
        # Automatic US discoveries must never bypass the selective phone gate,
        # even when a later intraday trigger is observed.
        if (row.get('watch_type') == 'AUTO-US-DISCOVERY'
                and not (row.get('phone_notification_eligible')
                         and row.get('provider_freshness_pass')
                         and row.get('structure_available')
                         and row.get('intraday_hold_confirmed'))):
            continue
        market = row.get('market', 'EU')
        if market == 'US' and not row.get('watch_type'): continue
        route = row.get('triggered_route') or row.get('trigger_route') or 'PRE-ALERT'
        # Portfolio re-entry triggers are early research observations, not independently
        # money-qualified trades. EU holdings use the unified EU research gate below;
        # US holdings remain internally watched until an equivalent quality gate exists.
        if row.get('watch_type') == 'PORTFOLIO-REENTRY':
            # RENK-specific early research: require a fresh quote plus independent
            # multi-day recovery evidence. This is NOT a money-qualified add.
            if (row.get('symbol') == 'R3NK.DE'
                    and row.get('provider_freshness_pass')
                    and row.get('higher_low_observed')
                    and row.get('recent_reclaim_observed')
                    and (row.get('recent_volume_ratio') or 0) >= 1.5
                    and (row.get('rebound_from_5d_low_pct') or 0) >= 1.5):
                day = datetime.now(timezone.utc).date().isoformat()
                key = 'RESEARCH|R3NK.DE|RECOVERY'
                if state['signals'].get(key, {}).get('day') != day:
                    record = {'day': day, 'notification_schema_version': 12,
                              'notified_utc': datetime.now(timezone.utc).isoformat()}
                    body = ('RENK: VROEGE HERSTELWATCH - hogere bodem, reclaim en volume; '
                            'GEEN bijkoopbevestiging. Check actuele DEGIRO bied/laat, '
                            'nieuwe zelfstandige setup, invalidatie, eerste echte weerstand, '
                            'R/R >=2, realistische EUR-winst >=150, nieuws en earnings. '
                            'Geen automatische order.')
                    reserve_send(store, state, key, record, 'R3NK.DE', body, sender)
            continue
        if row.get('watch_type') == 'PORTFOLIO-REENTRY' and route not in (
            'ACTIVE-HOLDING-DIP-TURN', 'ACTIVE-HOLDING-BASE-TEST', 'ACTIVE-HOLDING-MULTIDAY-RECOVERY'):
            continue
        symbol = row.get('symbol', 'UNKNOWN'); ph = phase(row)
        # A new independently identified setup may re-alert at the same phase.
        # Never infer a new setup from price movement, time or a free-text label.
        # Existing candidates without a verified setup identifier retain legacy dedupe.
        setup_id = row.get('verified_setup_id')
        if not (row.get('independent_setup_verified') is True
                and row.get('provider_freshness_pass') is True
                and row.get('structure_available') is True
                and isinstance(setup_id, str) and 1 <= len(setup_id) <= 64
                and all(ch.isalnum() or ch in '-_' for ch in setup_id)):
            setup_id = None
        key = (f'ENTRY|{market}|{symbol}|SETUP|{setup_id}|PHASE'
               if setup_id else f'ENTRY|{market}|{symbol}|PHASE')
        prev = state['signals'].get(key, {})
        # A previously verified setup must not be re-announced as an unverified
        # legacy setup at the same phase. This can happen when upstream loses
        # setup verification between polling runs. Keep higher-phase upgrades.
        if setup_id is None:
            prefix = f'ENTRY|{market}|{symbol}|SETUP|'
            previous_rank = max(
                (RANK.get(v.get('phase'), 0)
                 for k, v in state['signals'].items()
                 if k.startswith(prefix) and k.endswith('|PHASE')),
                default=0,
            )
            if RANK[ph] <= previous_rank:
                continue
        if RANK[ph] <= RANK.get(prev.get('phase'), 0): continue
        record = {'phase': ph, 'notification_schema_version': 9,
                  'notified_utc': datetime.now(timezone.utc).isoformat()}
        if ph == 'BOTTOM-RECOVERY':
            state['signals'][key] = record; store.save(state); continue
        body = f'{symbol}: {ph}\nProvider quote: {row.get("provider_quote")}\nDEGIRO check: bid/ask/spread, current-leg invalidation, R/R>=2, dynamic sizing, realistic EUR recovery profit, news/events and portfolio fit. Research signal only; not a validated buy. Entry zone, invalidation, risk/reward and gross EUR profit still require broker verification. No automatic order.'
        if market == 'US':
            from dipsaus_breakout_distance import message_context
            body += message_context(row)
        reserve_send(store, state, key, record, symbol, body, sender)
    for row in exits:
        symbol = row.get('symbol', 'UNKNOWN'); key = f'EXIT|{symbol}|STATE'
        prev = state['signals'].get(key, {})
        if not row.get('profit_alert'):
            if prev.get('active'):
                # Preserve the last sent state across brief quote/zone fluctuations.
                state['signals'][key] = dict(prev, active=False); store.save(state)
            continue
        reason = row.get('alert_reason') or 'DECISION-ZONE'; decision = row.get('decision') or 'WINSTCHECK'
        sid = f'{reason}|{decision}'
        today = datetime.now(timezone.utc).date().isoformat()
        # One ordinary decision-zone push per symbol/state/day even if the alert
        # temporarily clears. A materially different reason remains actionable.
        if prev.get('state_id') == sid and (
                prev.get('active') or prev.get('day') == today or
                str(prev.get('notified_utc', ''))[:10] == today):
            continue
        record = {'active': True, 'state_id': sid, 'day': today,
                  'notification_schema_version': 13,
                  'notified_utc': datetime.now(timezone.utc).isoformat()}
        # A decision-zone touch does not establish profit versus cost basis.
        # Keep deterioration/crash warnings urgent even when below purchase price.
        protective = reason in (
            'FAST-CRASH-OVERRIDE', 'CONFIRMED-RECOVERY-STRUCTURE-DETERIORATION',
            'MATERIAL-BREAKOUT-GIVEBACK', 'FIRST-FRICTION-REJECTION',
        )
        if protective:
            headline = 'BESCHERMINGSCHECK NU'
        elif reason in ('FIRST-DECISION-ZONE', 'EXIT-REBOUND-BROKER-CHECK'):
            headline = 'KOERSZONECHECK - GEEN WINSTBEVESTIGING'
        else:
            headline = 'WEERSTANDSCHECK - WINST NIET BEVESTIGD'
        body = (f'{symbol}: {headline}\nReason: {reason}\n'
                f'Provider quote: {row.get("provider_quote")}\n'
                'Geen automatische verkoop. Controleer actuele DEGIRO bied/laat, '
                'GAK, herstelstructuur en momentum; providerkoers is geen uitvoeringskoers.')
        reserve_send(store, state, key, record, symbol, body, sender)

def notify_eu_research(store, state, report, holdings, sender=None):
    """One broker-verification prompt per new EU setup; never a buy instruction."""
    from datetime import timedelta
    now = datetime.now(timezone.utc)
    try:
        generated = datetime.fromisoformat(report["generated_utc"].replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError):
        return
    if generated.tzinfo is None or not timedelta(0) <= now - generated <= timedelta(minutes=25):
        return
    # Prioritize existing holdings and the clearest recovery evidence; avoid alert storms.
    eligible = []
    for row in report.get("candidates", []):
        symbol = row.get("symbol")
        if not isinstance(symbol, str) or not symbol:
            continue
        if not row.get("broker_verify_now") or not row.get("broker_check_candidate") or row.get("trade_ready"):
            continue
        if not (row.get("provider_freshness_pass") or row.get("provider_delayed_but_usable_for_attention")):
            continue
        score = row.get("early_recovery_score") or 0
        owned = symbol in holdings
        if score < (2 if owned else 3):
            continue
        if not owned and "BOTTOM-EVIDENCE-INSUFFICIENT" in row.get("historical_flags", []):
            continue
        scenario = row.get("historical_3500_eur_scenarios") or {}
        if (scenario.get("rr_to_meaningful") or 0) < 2 or (scenario.get("meaningful_resistance_gross_eur") or 0) < 150:
            continue
        kind = "BIJKOOPCHECK" if owned else "INSTAPCHECK"
        key = f"EU-RESEARCH|{symbol}|{kind}"
        if state.setdefault("signals", {}).get(key, {}).get("day") == generated.date().isoformat():
            continue
        eligible.append((owned, score, symbol, kind, key))
    # Prioritize two explicitly requested recovery watches, without relaxing any gates.
    priority_watch = {"KER.PA", "FER.MC", "SU.PA", "ANTO.L"}
    eligible.sort(key=lambda x: (-int(x[2] in priority_watch), -int(x[0]), -x[1], x[2]))
    # Keep routine research capped; reserve a small extra lane for held
    # positions and explicit priority watches, without relaxing trade gates.
    day = generated.date().isoformat()
    today = [(k, v) for k, v in state["signals"].items()
             if k.startswith("EU-RESEARCH|") and v.get("day") == day]
    routine_used = sum(1 for _, v in today if not v.get("priority_lane"))
    priority_used = sum(1 for _, v in today if v.get("priority_lane"))
    selected = []
    for item in eligible:
        owned, score, symbol, kind, key = item
        priority = owned or symbol in priority_watch
        if priority and priority_used < 2:
            selected.append((item, True))
            priority_used += 1
        elif routine_used < 5:
            selected.append((item, False))
            routine_used += 1
        if len(selected) >= 3:
            break
    for (owned, score, symbol, kind, key), priority_lane in selected:
        record = {"day": day, "notification_schema_version": 11,
                  "priority_lane": priority_lane,
                  "notified_utc": now.isoformat()}
        body = (f"{symbol}: {kind} - herstelonderzoek (score {score}), GEEN koopbevestiging.\n"
                + broker_search_hint(symbol)
                + "Providerkoers kan vertraagd zijn. Check actuele DEGIRO bied/laat, "
                "nieuwe zelfstandige herstelsetup, weerstand, R/R >=2 en "
                "realistische brutowinst >= EUR150 voor standaardtranche; "
                "controleer nieuws, earnings en portefeuillerisico. Geen automatische order.")
        reserve_send(store, state, key, record, symbol, body, sender)
