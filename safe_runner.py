"""Run inherited scanner silently; keep personal configuration/reports off public surfaces."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from private_runtime import hydrate, PrivateStore
from private_notifications import confirmed_ledger_record, notify, notify_eu_research
from eu_entry_net import EVIDENCE_STATE_KEY, REVIEWER_PIN_ENV, assess_report


def run(script, *, timeout=1500, on_checkpoint=None, **extra):
    env = dict(os.environ, **{k: str(v) for k, v in extra.items()})
    # Suppress stdout, stderr and tracebacks containing holdings, API URLs or contact data.
    if script == "europe_ohlcv_pilot.py":
        # Capture internally but publish only a fixed allowlisted aggregate line.
        # Stream only exact allowlisted diagnostics; never publish raw child output.
        with subprocess.Popen([sys.executable, "-u", script], env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, bufsize=1) as process:
            for line in process.stdout:
                line = line.rstrip("\r\n")
                if (re.fullmatch(r"EU_OHLCV_QUALITY: attempted=\d+ passed=\d+ fresh_verified=\d+ coverage_gate=90pct", line)
                    or re.fullmatch(r"EU_OHLCV_PROGRESS: completed=\d+", line)
                    or re.fullmatch(r"EU_OHLCV_DATE_COUNT: date=\d{4}-\d{2}-\d{2} count=\d+", line)
                    or re.fullmatch(r"EU_OHLCV_FRESHNESS: stale=\d+ recent_unverified=\d+ overlap=\d+", line)
                    or re.fullmatch(r"EU_OHLCV_RECENT_ERRORS: HTTPError=\d+ URLError=\d+ TimeoutError=\d+ ValueError=\d+ KeyError=\d+ Other=\d+", line)
                    or line in ("EU_OHLCV_STAGE: started", "EU_OHLCV_STAGE: fetching_complete")):
                    print(line, flush=True)
            returncode = process.wait(timeout=timeout)
        if returncode:
            raise RuntimeError('SCANNER_STEP_FAILED: ' + script)
        return
    elif on_checkpoint is not None:
        import time
        deadline = time.monotonic() + timeout
        with subprocess.Popen([sys.executable, script], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                while process.poll() is None:
                    on_checkpoint()
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(script, timeout)
                    time.sleep(1)
                on_checkpoint()
                if process.returncode:
                    raise RuntimeError('SCANNER_STEP_FAILED: ' + script)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        return
    else:
        result = subprocess.run([sys.executable, script], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
    if result.returncode:
        raise RuntimeError('SCANNER_STEP_FAILED: ' + script)


def notification_diagnostics(entries, exits, eu_report, state, active_symbols):
    """Private aggregate-only diagnostics; no symbols, quotes, or personal data."""
    from collections import Counter
    now = datetime.now(timezone.utc)
    reasons = Counter()
    entry_rows = entries.get('rows', [])
    exit_rows = exits.get('rows', [])
    eu_rows = eu_report.get('candidates', []) if isinstance(eu_report, dict) else []
    if not isinstance(eu_rows, list):
        eu_rows = []
    for row in entry_rows:
        if not row.get('prealert_trigger_observed'):
            reasons['entry_no_trigger'] += 1
        elif row.get('watch_type') == 'PORTFOLIO-REENTRY':
            reasons['entry_portfolio_reentry_gate'] += 1
        else:
            reasons['entry_triggered_for_notification_evaluation'] += 1
    for row in exit_rows:
        if row.get('symbol') not in active_symbols:
            reasons['exit_not_active_holding'] += 1
        elif not row.get('profit_alert'):
            reasons['exit_no_profit_alert'] += 1
        else:
            reasons['exit_alert_for_notification_evaluation'] += 1
    eu_evaluation = state.get('latest_eu_entry_evaluation', {})
    fresh = eu_evaluation.get('report_status') == 'FRESH'
    if not fresh:
        reasons['eu_report_missing_or_stale'] = len(eu_rows) or 1
    reasons.update({'eu_' + key: count for key, count in eu_evaluation.get('reason_counts', {}).items()})
    # Aggregate-only US/EU funnel: no ticker, position, quote, or private identifiers.
    market_counts = Counter()
    for row in entry_rows:
        market = 'US' if row.get('market') == 'US' else 'EU' if row.get('market') == 'EU' else 'OTHER'
        market_counts[market + '_examined'] += 1
        if row.get('watch_type') == 'AUTO-US-DISCOVERY':
            market_counts['us_auto_discovery_examined'] += 1
            if not row.get('phone_notification_eligible'):
                market_counts['us_auto_not_phone_eligible'] += 1
            elif not row.get('provider_freshness_pass'):
                market_counts['us_auto_stale_provider'] += 1
            elif not row.get('structure_available'):
                market_counts['us_auto_missing_structure'] += 1
            elif not row.get('early_turn_observed'):
                market_counts['us_auto_no_early_turn'] += 1
            elif row.get('status') == 'EARLY-RECOVERY-WATCH':
                market_counts['us_auto_early_notification_candidate'] += 1
            elif not row.get('prealert_trigger_observed'):
                market_counts['us_auto_no_prealert_trigger'] += 1
            else:
                market_counts['us_auto_prealert_triggered'] += 1
        elif row.get('prealert_trigger_observed'):
            market_counts[market.lower() + '_other_triggered'] += 1
    return {
        'market_funnel_counts': dict(sorted(market_counts.items())),
        'generated_utc': now.isoformat(),
        'entry_rows_examined': len(entry_rows),
        'exit_rows_examined': len(exit_rows),
        'eu_rows_examined': len(eu_rows),
        'eu_report_fresh': fresh,
        'eu_recovery_phase_counts': eu_evaluation.get('phase_counts', {}),
        'reason_counts': dict(sorted(reasons.items())),
        'note': 'Counts reflect phase evaluation and the subsequent private delivery gates.'
    }



def sync_private_notification_gate(store):
    """Load the canonical private notification gate without exposing it publicly.

    The GitHub Secret remains available for initial hydration, but the private
    repository file is authoritative for subsequent reviewed watchlist updates.
    Fail closed if it cannot be read or validated: never silently use a stale gate.
    """
    import base64
    import binascii
    record = store.request('/contents/config/notification_quality_gate.json')
    if not isinstance(record, dict) or record.get('encoding') != 'base64':
        raise RuntimeError('PRIVATE_CONFIG_GATE_INVALID_ENCODING')
    try:
        gate = json.loads(base64.b64decode(''.join(record['content'].split()), validate=True))
    except (KeyError, TypeError, ValueError, UnicodeError, binascii.Error):
        raise RuntimeError('PRIVATE_CONFIG_GATE_INVALID_SOURCE') from None
    if not isinstance(gate, dict) or not isinstance(gate.get('auto_us_notify_watchlist'), list) or not isinstance(gate.get('auto_us_silent_follow'), list):
        raise RuntimeError('PRIVATE_CONFIG_GATE_INVALID_SCHEMA')
    for key in ('auto_us_notify_watchlist', 'auto_us_silent_follow', 'auto_us_revoked'):
        symbols = gate.get(key, [])
        if not isinstance(symbols, list) or any(not isinstance(symbol, str) or not symbol or len(symbol) > 24 for symbol in symbols):
            raise RuntimeError('PRIVATE_CONFIG_GATE_INVALID_SYMBOLS')
    Path('config/notification_quality_gate.json').write_text(json.dumps(gate))


def sync_canonical_positions(store, target):
    """Sync private canonical holdings, with safe stage-only error diagnostics."""
    import base64
    import binascii
    record = store.request('/contents/config/profit_exit_watch.json')
    if not isinstance(record, dict) or record.get('encoding') != 'base64':
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_ENCODING')
    try:
        source = json.loads(base64.b64decode(''.join(record['content'].split()), validate=True))
    except (KeyError, TypeError, ValueError, UnicodeError, binascii.Error):
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_SOURCE') from None
    if not isinstance(source, dict) or not isinstance(source.get('positions'), dict):
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_POSITIONS') 
    positions = source['positions']
    if (not positions and source.get('positions_verified_empty') is not True) or any(
           not isinstance(symbol, str) or not symbol or
           not isinstance(item, dict) or
           not isinstance(item.get('shares'), (int, float)) or
           isinstance(item.get('shares'), bool) or
           not (0 < item['shares'] < float('inf'))
           for symbol, item in positions.items()):
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_HOLDINGS')
    try:
        current = json.loads(target.read_text())
    except (OSError, ValueError, UnicodeError):
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_LOCAL_FILE') from None
    if not isinstance(current, dict) or not isinstance(current.get('positions'), dict):
        raise RuntimeError('PRIVATE_CONFIG_SYNC_INVALID_LOCAL_SCHEMA')
    current['positions'] = positions
    target.write_text(json.dumps(current))


def run_us_recovery(store, state):
    """Publish private discovery evidence within the existing seven-attempt budget."""
    from collections import Counter
    from us_auto_prealert_handoff import build_handoff, read_report
    from us_live_trigger_routes import build_routes

    Path('reports').mkdir(exist_ok=True)
    cursor = int(state.get('us_next_batch', 0)) % 21
    queued = list(dict.fromkeys(batch for batch in state.get('us_retry_batches', [])
                                if type(batch) is int and 0 <= batch < 21))
    retry_symbols = dict(state.get('us_retry_symbols') or {})
    retry_after = dict(state.get('us_retry_after') or {})
    due = [batch for batch in queued if retry_after.get(str(batch), 0) <= datetime.now(timezone.utc).timestamp()][:3]
    attempts, completed, incomplete = Counter(), {}, set()
    completed_reports = []
    previous = state.get('us_routes') or {}
    gate = read_report(Path('config/notification_quality_gate.json'))
    fast = None

    def publish():
        now = datetime.now(timezone.utc)
        handoff = build_handoff(completed_reports, fast or {}, now=now)
        state['us_routes'] = build_routes(handoff, gate, now=now, previous=previous,
                                          fast_failed=fast is None, failed_batches=incomplete)

    def checkpoint(*, in_flight=False):
        # Rotate failed retries to the tail so a permanently broken batch cannot
        # starve other outstanding batches. Keep retries separate from new coverage.
        state['us_retry_batches'] = [batch for batch in queued if batch not in attempts] + sorted(incomplete)
        state['us_retry_symbols'] = retry_symbols
        state['us_retry_after'] = retry_after
        # Preserve full and partial evidence separately; never refresh old timestamps.
        archive = dict(state.get('us_batch_evidence') or {})
        for key, report in completed.items():
            prior = archive.get(key, {})
            observations = dict(prior.get('observations') or {})
            candidates = {item['symbol']: item for item in report.get('candidates', [])
                          if isinstance(item, dict) and isinstance(item.get('symbol'), str)}
            for symbol in report.get('completed_symbols', []):
                observations[symbol] = {
                    'observed_utc': report.get('finished_utc') or report.get('run_utc'),
                    'candidate': candidates.get(symbol),
                    'historical_only': True,
                }
            archive[key] = {'observations': observations}
        state['us_batch_evidence'] = archive
        state['latest_us_reports'] = completed
        successful = [batch for batch in attempts if batch not in incomplete]
        state['us_last_completed_batches'] = successful
        state['us_last_sweep_status'] = {'fast_ok': fast is not None, 'deep_status': 'IN_PROGRESS' if in_flight or sum(attempts.values()) < 7 else 'PARTIAL' if incomplete else 'COMPLETE',
                                         'failed_batches': sorted(incomplete), 'batch_attempts': dict(attempts)}
        state['us_next_batch'] = cursor
        store.save(state)

    with tempfile.TemporaryDirectory(prefix='us-recovery-', dir='reports') as folder:
        fast_path = Path(folder) / 'fast.json'
        try:
            run('us_momentum_recovery_discovery.py', timeout=360, US_FAST_REPORT=fast_path,
                US_FAST_SWEEP=int(state.get('us_fast_sweep', 0)))
            report = read_report(fast_path)
            if isinstance(report.get('candidates'), list):
                fast = report
        except (RuntimeError, subprocess.TimeoutExpired, ValueError, OSError):
            pass
        if fast is not None:
            state['us_fast_sweep'] = int(state.get('us_fast_sweep', 0)) + 1
            publish()
            state['us_last_sweep_status'] = {'fast_ok': True, 'deep_status': 'IN_PROGRESS'}
            store.save(state)

        batch_output = Path('reports/us_recovery_pilot.json')
        for _ in range(7):
            if due:
                batch = due.pop(0)
            else:
                for _skip in range(21):
                    if cursor not in attempts and retry_after.get(str(cursor), 0) <= datetime.now(timezone.utc).timestamp():
                        break
                    cursor = (cursor + 1) % 21
                else:
                    break
                batch, cursor = cursor, (cursor + 1) % 21
            attempts[batch] += 1
            incomplete.add(batch)
            checkpoint(in_flight=True)  # Persist in-flight work before starting the producer.
            batch_output.unlink(missing_ok=True)
            partial_path = Path('reports') / ('us_partial_discovery_%02d.json' % batch)
            partial_path.unlink(missing_ok=True)
            def ingest_partial():
                # Keep partial historical observations separate from canonical alert routes.
                snapshot = read_report(partial_path)
                if (snapshot.get('status') == 'PARTIAL_DISCOVERY_RESEARCH_ONLY'
                        and snapshot.get('batch_index') == batch
                        and snapshot.get('trade_ready') is False
                        and snapshot.get('order_placement_enabled') is False
                        and isinstance(snapshot.get('completed_symbols'), list)
                        and isinstance(snapshot.get('sample_symbols'), list)
                        and isinstance(snapshot.get('candidates'), list)
                        and isinstance(snapshot.get('checkpoint_utc'), str)
                        and all(isinstance(x, str) for x in snapshot['completed_symbols'] + snapshot['sample_symbols'])
                        and set(snapshot['completed_symbols']).issubset(snapshot['sample_symbols'])):
                    registry = dict(state.get('us_partial_discovery_registry') or {})
                    screened = set(snapshot['completed_symbols'])
                    for candidate in snapshot['candidates']:
                        if not isinstance(candidate, dict) or not isinstance(candidate.get('symbol'), str) or candidate['symbol'] not in screened:
                            continue
                        symbol = candidate['symbol']
                        old = registry.get(symbol, {})
                        stamp = snapshot['checkpoint_utc']
                        if stamp <= old.get('last_checkpoint_utc', ''):
                            continue
                        registry[symbol] = {'first_seen_utc': old.get('first_seen_utc', stamp),
                            'last_checkpoint_utc': stamp, 'candidate': candidate,
                            'status': 'WATCH_RESEARCH_ONLY', 'trade_ready': False,
                            'execution_ready': False, 'phone_notification_eligible': False,
                            'order_placement_enabled': False}
                    if registry != state.get('us_partial_discovery_registry'):
                        state['us_partial_discovery_registry'] = registry
                        store.save(state)
            report = {}
            try:
                subset = retry_symbols.get(str(batch))
                options = {'US_RETRY_SYMBOLS': json.dumps(subset)} if subset else {}
                run('us_recovery_pilot.py', timeout=140, on_checkpoint=ingest_partial, US_BATCH=batch, **options)
                report = read_report(batch_output)
            except (RuntimeError, subprocess.TimeoutExpired, ValueError, OSError):
                # A producer can finish enough symbols to report before an
                # error. Accept only a complete, correctly identified report.
                report = read_report(batch_output)
            valid = (type(report.get('batch_index')) is int and report['batch_index'] == batch
                     and isinstance(report.get('deep_dive_queue'), list))
            ingest_partial()
            # Research only: bounded follow-up after each producer, never inside
            # the checkpoint callback or the canonical notification path.
            if os.environ.get('US_PARTIAL_FOLLOWUP') == 'true':
                from us_partial_followup import refresh
                state['us_partial_followup'] = refresh(
                    state.get('us_partial_discovery_registry') or {},
                    state.get('us_partial_followup'), limit=8)
                store.save(state)
            # Opt-in isolated audit: retain every attempt, including missing reports.
            audit_dir = os.environ.get('US_BATCH_AUDIT_DIR')
            if audit_dir:
                audit = Path(audit_dir)
                audit.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                target = audit / f'{stamp}-batch-{batch:02d}.json'
                target.write_text(json.dumps({'batch': batch, 'valid': valid,
                                              'requested_retry_symbols': retry_symbols.get(str(batch)),
                                              'report': report}, default=str))
            if valid:
                completed_reports.append(report)
                completed[f'batch_{batch}.json'] = report
            partial = not valid or bool(report.get('failures')) or (
                'requested_symbols' in report and report.get('actual_symbols_screened') != report['requested_symbols'])
            if partial:
                incomplete.add(batch)
                if not valid:
                    # A stale subset may no longer belong to the current universe.
                    # Retry the full batch next time rather than looping forever.
                    retry_symbols.pop(str(batch), None)
                requested = report.get('sample_symbols')
                screened = report.get('completed_symbols')
                if valid and isinstance(requested, list) and isinstance(screened, list) and all(isinstance(x, str) for x in requested + screened) and set(screened).issubset(requested):
                    missing = sorted(set(requested) - set(screened))
                    if missing:
                        retry_symbols[str(batch)] = missing
                        codes = report.get('failure_details') or {}
                        delays = {'INSUFFICIENT_VALID_DAILY_BARS': 86400,
                                  'PARTIAL_OR_INCONSISTENT_OHLCV': 86400,
                                  'STALE_OR_FUTURE_DAILY_HISTORY': 3600}
                        delay = min(delays.get((codes.get(symbol) or {}).get('reason_code'), 0)
                                    for symbol in missing)
                        retry_after[str(batch)] = datetime.now(timezone.utc).timestamp() + delay
                # Retry in a later sweep; reserve this sweep for new coverage.
            else:
                incomplete.discard(batch)
                retry_symbols.pop(str(batch), None)
                retry_after.pop(str(batch), None)
            publish()
            checkpoint()
        publish()
    checkpoint()
    print(f"US_RECOVERY_SWEEP: fast_ok={int(fast is not None)} deep_completed={len(state['us_last_completed_batches'])} deep_failed={len(incomplete)}", flush=True)
    if fast is None and not completed_reports:
        raise RuntimeError('US_RECOVERY_NO_VALID_LANE')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['prealert', 'eu', 'us'])
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--read-only', action='store_true')
    args = parser.parse_args()
    if args.read_only and (args.live or args.mode != 'prealert'):
        raise RuntimeError('READ_ONLY_MODE_INVALID')
    print('SAFE_STAGE: hydrate', flush=True)
    hydrate()
    print('SAFE_STAGE: private_state', flush=True)
    store = PrivateStore(args.mode); state = store.load()
    if args.mode in ('prealert', 'us') and type(store).__module__ == 'private_runtime':
        print('SAFE_STAGE: notification_gate', flush=True)
        sync_private_notification_gate(store)
    if args.mode == 'prealert' and args.live:
        print('SAFE_STAGE: canonical_positions', flush=True)
        sync_canonical_positions(store, Path('config/profit_exit_watch.json'))

    if args.live:
        if args.mode != 'prealert' or os.environ.get('SCANNER_NOTIFICATIONS_ENABLED') != 'true':
            raise RuntimeError('LIVE_NOTIFICATIONS_NOT_ENABLED')
        print('SAFE_STAGE: exclusive_sender', flush=True)
        store.require_exclusive_sender()
    if args.mode == 'prealert':
        print('SAFE_STAGE: us_routes_state', flush=True)
        Path('config').mkdir(exist_ok=True)
        from us_auto_prealert_handoff import read_report
        from us_live_trigger_routes import route_rows
        from us_recovery_continuity import load_registry
        routes = PrivateStore('us').load().get('us_routes') or {}
        gate = read_report(Path('config/notification_quality_gate.json'))
        now = datetime.now(timezone.utc)
        registry = load_registry(routes, now=now)
        projected = route_rows(registry, gate, now=now, outcomes=routes.get('scan_outcomes'))
        Path('config/us_live_trigger_routes.json').write_text(json.dumps({'rows': projected}))
        Path('config/profit_watch_state.json').write_text(json.dumps(state.get('profit_watch_state', {})))
        prior_us_setups = {symbol: {'lanes': lanes} for symbol, lanes in
                           state.get('us_lane_invalidations', {}).items()}
        signals = state.get('signals', {})
        for key in signals:
            parts = key.split('|')
            if len(parts) == 4 and parts[:2] == ['ENTRY', 'US'] and parts[3] == 'PHASE':
                record = confirmed_ledger_record(signals, key, now)
                prior_us_setups.setdefault(parts[2], {}).update({field: record.get(field) for field in
                                            ('setup_floor', 'setup_floor_ts', 'invalidated_at_ts')})
        Path('config/us_alert_setups.json').write_text(json.dumps(prior_us_setups))
        # Private configuration is present after hydrate in live runs, but not
        # in isolated regression tests. Reconcile only when both exist.
        profit_path = Path('config/profit_exit_watch.json')
        portfolio_path = Path('config/portfolio_reentry_watch.json')
        if profit_path.exists() and portfolio_path.exists():
            profit_cfg = json.loads(profit_path.read_text())
            holdings = {symbol for symbol, item in profit_cfg.get('positions', {}).items()
                        if isinstance(item, dict) and item.get('shares', 0) > 0}
            holdings.update(item.get('provider_symbol') for item in profit_cfg.get('positions', {}).values()
                            if isinstance(item, dict) and item.get('shares', 0) > 0 and item.get('provider_symbol'))
            portfolio_cfg = json.loads(portfolio_path.read_text())
            portfolio_cfg['candidates'] = {
                symbol: item for symbol, item in portfolio_cfg.get('candidates', {}).items()
                if symbol in holdings
            }
            portfolio_path.write_text(json.dumps(portfolio_cfg))
        print('SAFE_STAGE: watch_scripts', flush=True)
        run('profit_exit_watch.py')
        run('manual_recovery_trigger_watch.py', US_MONITOR_ROUND=state.get('us_monitor_round', 0))
        entries = json.loads(Path('reports/manual_recovery_trigger_report.json').read_text())
        exits = json.loads(Path('reports/profit_exit_watch_report.json').read_text())
        state['profit_watch_state'] = exits.pop('dynamic_state', state.get('profit_watch_state', {}))
        state['latest_watch_reports'] = {'entries': entries, 'exits': exits}
        state['us_monitor_round'] = int(state.get('us_monitor_round', 0)) + 1
        from us_live_trigger_routes import persist_lane_breaches
        state['us_lane_invalidations'] = persist_lane_breaches(
            projected, entries.get('rows', []), state.get('us_lane_invalidations', {}))
        before_sent = sum(1 for value in state.get('signals', {}).values()
                          if isinstance(value, dict) and value.get('delivery') == 'sent')
        if args.live:
            active_exit_symbols = set(json.loads(Path('config/profit_exit_watch.json').read_text()).get('positions', {}))
            active_exits = [row for row in exits['rows'] if row.get('symbol') in active_exit_symbols]
            # Evaluate live observations before slower optional research requests.
            notify(store, state, [row for row in entries['rows'] if row.get('market') == 'US'], active_exits)
        # Shadow-only: connect only verified, time-stamped PRE-ALERT evidence.
        # Unconnected research gates remain UNKNOWN; never authorize notifications.
        from dipsaus_unified_research import evaluate as evaluate_unified_research
        from dipsaus_research_evidence import evidence_from_prealert
        research_now = datetime.now(timezone.utc)
        research_rows = [row for row in entries.get('rows', []) if isinstance(row, dict)][:200]
        state['latest_unified_research'] = {
            'generated_utc': research_now.isoformat(),
            'rows': [evaluate_unified_research(
                {'symbol': row.get('symbol')},
                evidence_from_prealert(row, entries.get('generated_utc'), research_now),
                now=research_now) for row in research_rows],
            'mode': 'SHADOW_RESEARCH_ONLY',
        }
        # Independently fetch fresh EUR/USD for private research only.
        # Never convert route breakout levels into verified resistance.
        from dipsaus_fx_source import fetch_fx
        try:
            import yfinance as yf
            fx_evidence = fetch_fx(yf, now=research_now)
        except ImportError:
            fx_evidence = {'status': 'FX_UNAVAILABLE'}
        state['latest_fx_research'] = {
            'generated_utc': research_now.isoformat(),
            'status': fx_evidence['status'],
            'mode': 'PRIVATE_RESEARCH_ONLY',
        }
        # Public logs disclose only an allowlisted provider state, never
        # portfolio contents, exchange rates or private watch levels.
        fx_status = fx_evidence.get('status')
        if fx_status not in ('FX_FRESH', 'FX_STALE_OR_INVALID',
                             'FX_TIMEZONE_UNKNOWN', 'FX_UNAVAILABLE', 'FX_INVALID'):
            fx_status = 'FX_INVALID'
        print('FX_RESEARCH_STATUS: ' + fx_status, flush=True)
        if fx_evidence['status'] == 'FX_FRESH':
            research_rows = [
                {**row, 'eur_per_usd': fx_evidence['eur_per_usd'],
                 'fx_checked_utc': fx_evidence['fx_checked_utc']}
                if row.get('market') == 'US' else row
                for row in research_rows
            ]
        # Keep gross-EUR potential private and research-only. No verified
        # resistance/invalidation/FX in the public PRE-ALERT feed => UNKNOWN.
        from dipsaus_eur_upside import estimate_gross_eur
        state['latest_eur_upside_research'] = {
            'generated_utc': research_now.isoformat(),
            'mode': 'SHADOW_RESEARCH_ONLY',
            'rows': [{'symbol': row.get('symbol'),
                      **estimate_gross_eur(row, now=research_now)}
                     for row in research_rows],
        }
        from dipsaus_eur_upside_audit import audit_rows as audit_eur_upside_rows
        state['latest_eur_upside_evidence_audit'] = {
            'generated_utc': research_now.isoformat(),
            **audit_eur_upside_rows(research_rows, now=research_now),
        }
        if not args.read_only:
            store.save(state)
        if args.live:
            # Silent, private macro headline context: no additional phone messages. 
            from silent_macro_context import update_silent_context 
            update_silent_context(state)
            # Dated company event reminders are research-only and deduplicated privately.
            from company_event_watch import notify_events
            notify_events(store, state)
            # Private EU discovery feeds the staged research alerts.
            eu_state = PrivateStore('eu').load()
            eu_report = eu_state.get('latest_eu_report', {})
            # An old EU discovery report must never produce actionable alerts.
            # Surface the stale dependency privately, without relaxing freshness.
            from dipsaus_eu_freshness import classify_eu_report
            eu_check = classify_eu_report(eu_report)
            # GitHub's EU refresh and PRE-ALERT run independently. If the
            # private handoff is stale, allow a bounded reread for a refresh
            # already in flight; never re-date or trust the old report.
            if args.live and os.environ.get('GITHUB_ACTIONS') == 'true' and not eu_check['fresh']:
                import time
                time.sleep(20)
                newer_eu_state = PrivateStore('eu').load()
                newer_report = newer_eu_state.get('latest_eu_report', {})
                newer_check = classify_eu_report(newer_report)
                if newer_check['fresh']:
                    eu_state, eu_report, eu_check = newer_eu_state, newer_report, newer_check
                    print('EU_HANDOFF_RECOVERED: fresh_report_received_after_retry', flush=True)
                else:
                    print('EU_HANDOFF_RETRY: no_fresh_report; freshness_gate_retained', flush=True)
            eu_fresh = eu_check['fresh']
            # Keep private freshness history bounded for detecting recurring
            # upstream lag without exposing holdings or creating alerts.
            eu_checked_at = datetime.now(timezone.utc)
            eu_age_seconds = None
            if isinstance(eu_report, dict) and isinstance(eu_report.get('generated_utc'), str):
                try:
                    eu_stamp = datetime.fromisoformat(eu_report['generated_utc'].replace('Z', '+00:00'))
                    if eu_stamp.tzinfo is not None:
                        eu_age_seconds = max(0, int((eu_checked_at - eu_stamp).total_seconds()))
                except (TypeError, ValueError, OverflowError):
                    pass
            from dipsaus_eu_session_context import eu_session_context
            eu_session = eu_session_context(eu_checked_at)
            eu_observation = {
                'session_context': eu_session,
                'checked_utc': eu_checked_at.isoformat(),
                'status': eu_check['reason'],
                'age_seconds': eu_age_seconds,
            }
            history = state.get('eu_freshness_history', [])
            if not isinstance(history, list):
                history = []
            state['eu_freshness_history'] = [
                item for item in history[-47:]
                if isinstance(item, dict)
            ] + [eu_observation]
            state['latest_eu_freshness_observation'] = eu_observation
            print('EU_FRESHNESS_STATUS: ' + eu_check['reason'] + ' session=' + eu_session, flush=True)
            if not eu_fresh:
                # Only fixed status strings; no private symbols or holdings.
                eu_reason = eu_check['reason']
                eu_age_minutes = None
                if eu_reason == 'EXPIRED_REPORT':
                    eu_generated = datetime.fromisoformat(eu_report['generated_utc'].replace('Z', '+00:00'))
                    eu_age_minutes = max(0, int((datetime.now(timezone.utc)-eu_generated).total_seconds() // 60))
                print('EU_REPORT_STALE: notification research skipped; EU refresh required. reason=' + eu_reason, flush=True)
                # Diagnostic only: never bypass freshness checks or turn
                # stale EU candidates into actionable notifications.
                state['latest_eu_refresh_required'] = {
                    'checked_utc': datetime.now(timezone.utc).isoformat(),
                    'reason': eu_reason,
                    'refresh_required': True,
                }
                if eu_reason == 'EXPIRED_REPORT':
                    print('EU_REFRESH_LAG: age_minutes=' + str(eu_age_minutes) + ' allowed_minutes=25', flush=True)
            profit_cfg = json.loads(Path('config/profit_exit_watch.json').read_text())
            holdings = set()
            for symbol, item in profit_cfg.get('positions', {}).items():
                if isinstance(item, dict) and item.get('shares', 0) > 0:
                    holdings.add(item.get('provider_symbol') or symbol)
            notify_eu_research(store, state, eu_report, holdings,
                               evidence=eu_state.get(EVIDENCE_STATE_KEY),
                               reviewer_pin=os.environ.get(REVIEWER_PIN_ENV), positions=profit_cfg.get('positions'),
                               capacity_declines=gate.get('eu_capacity_declines', []))
            diagnostics = notification_diagnostics(entries, exits, eu_report, state, active_exit_symbols)
            diagnostics['new_confirmed_sends'] = sum(1 for value in state.get('signals', {}).values() if isinstance(value, dict) and value.get('delivery') == 'sent') - before_sent
            state['latest_notification_diagnostics'] = diagnostics
            store.save(state)
            # Public logs expose only aggregate funnel counts, never symbols or holdings.
            print('NOTIFICATION_MARKET_FUNNEL: ' + json.dumps(diagnostics['market_funnel_counts'], sort_keys=True), flush=True)
            print('NOTIFICATION_DIAGNOSTICS: private_aggregate_saved=true entry_rows=' + str(diagnostics['entry_rows_examined']) + ' exit_rows=' + str(diagnostics['exit_rows_examined']) + ' eu_rows=' + str(diagnostics['eu_rows_examined']), flush=True)
            after_sent = sum(1 for value in state.get('signals', {}).values()
                             if isinstance(value, dict) and value.get('delivery') == 'sent')
            print('NOTIFICATION_AUDIT: live=true new_confirmed_sends='
                  + str(max(0, after_sent - before_sent))
                  + ' (zero means no new qualifying alerts or deduplicated signals).', flush=True)
    elif args.mode == 'eu':
        portfolio_path = Path('config/profit_exit_watch.json')
        from us_auto_prealert_handoff import read_report
        positions = None
        try:
            if type(store).__module__ == 'private_runtime':
                sync_canonical_positions(store, portfolio_path)
            positions = read_report(portfolio_path).get('positions')
        except RuntimeError:
            print('EU_CANONICAL_CAPACITY: UNAVAILABLE', flush=True)
        # Original EU refresh can fail its quality gate while still saving an audited database.
        # Do not continue from an inherited OHLCV artifact when the current
        # provider refresh fails its coverage/freshness gate. A successful
        # downstream report must be based on a successful same-run refresh.
        run('europe_ohlcv_pilot.py')
        for script in ('europe_raw_source_comparison.py', 'europe_independent_supplement.py',
                       'europe_swing_research.py', 'europe_intraday_confirmation.py',
                       'europe_quote_execution_audit.py', 'europe_combined_recovery_report.py'):
            run(script)
        report = json.loads(Path('reports/europe_combined_recovery_report.json').read_text())
        freshness, rows = assess_report(report, state.get(EVIDENCE_STATE_KEY),
                                        now=datetime.now(timezone.utc),
                                        reviewer_pin=os.environ.get(REVIEWER_PIN_ENV), positions=positions)
        if not freshness['fresh']:
            raise RuntimeError('PRIVATE_STATE_EU_HANDOFF_NOT_FRESH')
        state['latest_eu_report'] = {**report, 'candidates': rows}
        store.save(state)
        # Confirm the persisted EU handoff, not merely successful provider data.
        # Only aggregate freshness status is logged; no symbols or private rows.
        from dipsaus_eu_freshness import classify_eu_report
        persisted = PrivateStore('eu').load().get('latest_eu_report', {})
        persisted_check = classify_eu_report(persisted)
        print('EU_HANDOFF_POSTSAVE: ' + persisted_check['reason'], flush=True)
        if not persisted_check['fresh']:
            raise RuntimeError('PRIVATE_STATE_EU_HANDOFF_NOT_FRESH')
    else:
        run_us_recovery(store, state)
    print('Scanner completed. ' + ('Read-only test; ' if args.read_only else 'Runtime details saved privately; ') + 'notifications ' + ('enabled.' if args.live else 'disabled (shadow mode).'))


if __name__ == '__main__':
    try: main()
    except Exception as exc:
        # Only exception class is public. Neither payloads nor authenticated URLs escape.
        reason = str(exc) if isinstance(exc, RuntimeError) else ''
        if not re.fullmatch(r'(?:PRIVATE_(?:CONFIG|STATE)_[A-Z_0-9]+|STATE_[A-Z_]+|LIVE_NOTIFICATIONS_NOT_ENABLED|SCANNER_STEP_FAILED: [a-z_]+\.py)', reason):
            reason = type(exc).__name__
        print('SCANNER_BLOCKED: ' + reason, file=sys.stderr)
        sys.exit(1)

