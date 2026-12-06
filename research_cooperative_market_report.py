"""Isolated public historical assessment; never sends alerts or orders."""
import json, math, urllib.request, urllib.parse, os
import exchange_calendars as xc
from datetime import datetime, timezone
from pathlib import Path
from research_cooperative_reader import URL, validate, stamp
from us_momentum_recovery_discovery import get_json, CHART, chart, intraday_structure
from us_recovery_map import recovery_map
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
VENUES={'XNAS':('',('NMS','NGM','NCM'),'USD','America/New_York',16,0),'XNYS':('',('NYQ',),'USD','America/New_York',16,0),'XAMS':('.AS',('AMS',),'EUR','Europe/Amsterdam',17,30),'XETR':('.DE',('GER',),'EUR','Europe/Berlin',17,30)}
def daily(symbol,zone):
    d=get_json(CHART+urllib.parse.quote(symbol),{'range':'6mo','interval':'1d'})['chart']['result'][0]
    q=d['indicators']['quote'][0]
    rows=[]
    for i,t in enumerate(d['timestamp']):
        vals={k:q[k][i] for k in ('open','high','low','close','volume')}
        if all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in vals.values()):
            rows.append(dict(date=datetime.fromtimestamp(t,zone).date().isoformat(),**vals))
    return d['meta'],rows
def evaluate(x,fx_rows,live=False,now=None):
    now=now or datetime.now(timezone.utc)
    symbol=x['instrument']['symbol']
    out=dict(symbol=symbol,status='BLOCKED',trade_ready=False,broker_verified=False,quantity=None,cost_eur=None,net_gain_eur=None,net_rr=None)
    venue=x['instrument']['venue']; suffix,exchanges,currency,tz,hour,minute=VENUES[venue]
    ticker=symbol if not suffix or symbol.endswith(suffix) else symbol+suffix
    zone=ZoneInfo(tz)
    out.update(venue=venue,currency=currency,provider_symbol=ticker)
    meta,rows=daily(ticker,zone)
    if meta.get('symbol')!=ticker or meta.get('currency')!=x['currency'] or x['currency']!=currency or meta.get('exchangeName') not in exchanges:
        return dict(out,reason='IDENTITY_UNVERIFIED')
    observed=stamp(x['observed_at']).astimezone(zone)
    day=observed.date().isoformat()
    if live:
        if 'synthetic' in x['source'] or not stamp(x['observed_at'])<=now<stamp(x['expires_at']): return dict(out,reason='EXPIRED_OR_SYNTHETIC')
        cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue)
        if day!=now.astimezone(zone).date().isoformat() or not cal.is_session(day): return dict(out,reason='WRONG_SESSION')
        op=cal.session_open(day).timestamp(); cl=cal.session_close(day).timestamp()
        if not op<=now.timestamp()<cl: return dict(out,reason='MARKET_CLOSED')
        intra=[r for r in chart(ticker,'5d','1m') if op<=r['ts'] and r['ts']+60<=now.timestamp()]
        if not intra or now.timestamp()-intra[-1]['ts']-60>180: return dict(out,reason='STALE_QUOTE')
        rows=[r for r in rows if r['date']<day]
        rows.append(dict(date=day,open=intra[0]['close'],high=max(r['high'] for r in intra),low=min(r['low'] for r in intra),close=intra[-1]['close'],volume=sum(r['volume'] for r in intra)))
        out.update(quote_at=datetime.fromtimestamp(intra[-1]['ts']+60,timezone.utc).isoformat(),day_high=rows[-1]['high'],day_low=rows[-1]['low'])
    else:
        if (observed.hour,observed.minute)<(hour,minute): return dict(out,reason='SESSION_NOT_COMPLETE')
        rows=[r for r in rows if r['date']<=day]
    if len(rows)<65 or rows[-1]['date']!=day: return dict(out,reason='MISSING_SESSION_HISTORY')
    price=rows[-1]['close']
    m=recovery_map(rows,six_month_high=max(r['high'] for r in rows))
    levels=[v for v in [m['first_friction_reference_usd'],*[z['low_usd'] for z in m['historical_overhead_pivot_zones']]] if v is not None and v>price]
    target=min(levels,default=None)
    invalid=m['recent_10d_low_invalidation_reference_usd']
    # Use FX bar from previous UTC day or earlier, never later than equity reference.
    fx=[r for r in fx_rows if (0<=now.timestamp()-r['ts']-60<=180 if live else datetime.fromtimestamp(r['ts'],timezone.utc).date().isoformat()<day)]
    out.update(session=day,price=price,target=target,invalidation=invalid,bottom_signals=m['bottom_signal_count'],source='Yahoo public daily bars + existing recovery_map',mode='LIVE_RESEARCH' if live else 'HISTORICAL_ONLY')
    try:
        if not live: intra=[r for r in chart(ticker,'5d','1m') if datetime.fromtimestamp(r['ts'],zone).date().isoformat()==day and r['ts']+60<=stamp(x['observed_at']).timestamp()]
        out['intraday_structure']=intraday_structure(intra) if len(intra)>=18 else {'quality':False,'reason':'NO_SESSION_BARS'}
    except Exception as e: out['intraday_structure']={'quality':False,'reason':type(e).__name__}
    if not target or not 0<invalid<price or (currency=='USD' and not fx): return dict(out,reason='MISSING_VALID_LEVELS_OR_FX')
    f=fx[-1] if currency=='USD' else None
    if f and not live and (stamp(x['observed_at'])-datetime.fromtimestamp(f['ts'],timezone.utc)).total_seconds()>4*86400: return dict(out,reason='STALE_HISTORICAL_FX')
    rate=1/f['close'] if f else 1
    # User-specified fee profile; combined spread/slippage allowance per side.
    fee=2 if currency=='USD' else 3.90
    slip=.001; spread=0; fx_buffer=.0025 if currency=='USD' else 0
    entry=price*(1+slip+spread)*rate*(1+fx_buffer)
    qty=max(0,math.floor((3500-fee)/entry))
    cost=qty*entry+fee
    proceeds=lambda p:qty*p*(1-slip-spread)*rate*(1-fx_buffer)-fee
    gain=proceeds(target)-cost
    risk=cost-proceeds(invalid)
    rr=gain/risk if risk>0 else 0
    passed=qty>0 and gain>=150 and rr>=2
    reasons=[]
    if gain<150: reasons.append('NET_GAIN_BELOW_150')
    if rr<2: reasons.append('NET_RR_BELOW_2')
    if qty==0: reasons.append('NO_WHOLE_SHARE')
    if not out['intraday_structure'].get('quality'): reasons.append('RECOVERY_NOT_CONFIRMED')
    reasons+= ([] if live else ['HISTORICAL_NOT_LIVE'])+['BROKER_AND_EVENT_CLEARANCE_REQUIRED']
    return dict(out,quantity=qty,cost_eur=round(cost,2),net_gain_eur=round(gain,2),net_risk_eur=round(risk,2),net_rr=round(rr,4),financial_pass=passed,reason=reasons,fx_usd_per_eur=f['close'] if f else None,fx_bar_utc=datetime.fromtimestamp(f['ts'],timezone.utc).isoformat() if f else None,assumptions=dict(fee_eur_each=fee,slippage_each=slip,spread_each=spread,fx_buffer_each=fx_buffer))
def summary(report):
    near=[x for x in report['results'] if x.get('quantity') is not None and (x['net_rr']>=1.5 or x['net_gain_eur']>=100) and not (x.get('financial_pass') and x.get('intraday_structure',{}).get('quality'))]
    lines=['# DIPSAUS — daily research summary','',f"Generated: {report['generated_at']} | {report['mode']}",'Research only; no broker verification or alerts.','']
    for heading,rows in [('Shortlist',report['shortlist']),('Near candidates',near)]:
        lines += ['## '+heading,'','| Symbol | Venue | Shares | Cost EUR | Net gain EUR | Net R/R | Reason |','|---|---|---:|---:|---:|---:|---|']
        for x in rows:
            reason=x.get('reason','Research only')
            if isinstance(reason,list): reason=', '.join(reason)
            lines.append(f"| {x['symbol']} | {x['venue']} | {x['quantity']} | {x['cost_eur']:.2f} | {x['net_gain_eur']:.2f} | {x['net_rr']:.2f} | {reason} |")
        if not rows: lines.append('| None | | | | | | |')
        lines.append('')
    lines += [f"Evaluated: {len(report['results'])}",'']
    return '\n'.join(lines)
def main():
    live=os.environ.get('COOPERATIVE_MODE')=='live'
    url=os.environ.get('COOPERATIVE_REPLAY_URL',URL)
    if live:
        trigger=json.loads(Path('research/cooperative/live-trigger.json').read_text())
        import re
        sha=trigger['research_commit']
        if not re.fullmatch('[0-9a-f]{40}',sha): raise ValueError('invalid research commit')
        url='https://raw.githubusercontent.com/sheyna82/Dipsaus-research/'+sha+'/research/cooperative/candidates.json'
    if live and url==URL: raise ValueError('isolated source required')
    with urllib.request.urlopen(url,timeout=15) as f: rows=json.loads(f.read(262144))
    rows=[validate(x) for x in rows]
    # Fixed historical test observations, independent of the shared candidate file.
    for symbol,venue,currency,when in ([] if url!=URL else [('IBM','XNYS','USD','2026-12-04T21:00:00Z'),('ASML','XAMS','EUR','2026-12-04T16:30:00Z'),('SAP','XETR','EUR','2026-12-04T16:30:00Z')]):
        rows.append(dict(instrument=dict(symbol=symbol,venue=venue),currency=currency,observed_at=when))
    fx=chart('EURUSD=X','5d','1m') if live and any(x['currency']=='USD' for x in rows) else ([] if live else chart('EURUSD=X','1mo','1d'))
    results=[]
    for x in rows:
        try: results.append(evaluate(x,fx,live))
        except Exception as e: results.append(dict(symbol=x['instrument']['symbol'],status='DATA_ERROR',reason=type(e).__name__,trade_ready=False))
    shortlist=[{k:x[k] for k in ('symbol','venue','currency','quantity','cost_eur','net_gain_eur','net_rr')} for x in results if x.get('financial_pass') and x.get('intraday_structure',{}).get('quality')]
    report=dict(generated_at=datetime.now(timezone.utc).isoformat(),mode='LIVE_RESEARCH' if live else 'HISTORICAL_ONLY',candidate_source=url,results=results,shortlist=shortlist,shortlist_count=len(shortlist),trade_ready=False)
    p=Path('research/cooperative/report.json');p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(report,indent=2,allow_nan=False))
    md=summary(report); p.with_name('daily_summary.md').write_text(md)
    assert '## Shortlist' in md and '## Near candidates' in md
    assert all(x['symbol'] in md for x in shortlist)
    print(md)
    print(json.dumps(report,indent=2,allow_nan=False))
    assert len(results)==len(rows)
    if url==URL: assert {x['symbol'] for x in results}=={'NVDA','MSFT','AMZN','IBM','ASML','SAP'}
    assert all(x.get('status')!='DATA_ERROR' for x in results), 'Market data failure'
    if url==URL: assert all(x.get('quantity') is not None for x in results), 'Incomplete market assessment'
    for x in results:
        if x.get('quantity') is None: continue
        a=x['assumptions']; usd=x['currency']=='USD'
        assert a['fee_eur_each']==(2 if usd else 3.9) and a['fx_buffer_each']==(.0025 if usd else 0)
        assert a['slippage_each']+a['spread_each']==.001 and x['cost_eur']<=3500
        assert (x['fx_usd_per_eur'] is not None)==usd
        assert x['trade_ready'] is False
def live_test():
    from datetime import timedelta
    for symbol,venue,currency,when in [('MSFT','XNAS','USD','2026-12-04T16:30:00+00:00'),('ASML','XAMS','EUR','2026-12-04T10:30:00+00:00')]:
        now=stamp(when)
        x=dict(instrument=dict(symbol=symbol,venue=venue),currency=currency,source=['research'],observed_at=(now-timedelta(minutes=1)).isoformat(),expires_at=(now+timedelta(minutes=10)).isoformat())
        fx=chart('EURUSD=X','5d','1m') if currency=='USD' else []
        result=evaluate(x,fx,True,now)
        assert result.get('quote_at') and result.get('quantity') is not None, result
        assert result['trade_ready'] is False
        assert evaluate(x,fx,True,now+timedelta(minutes=20))['reason']=='EXPIRED_OR_SYNTHETIC'
        print('LIVE_REPLAY_PASS',symbol,result['price'],result['net_gain_eur'],result['net_rr'])
if __name__=='__main__':
    if os.environ.get('COOPERATIVE_TEST_LIVE')=='1': live_test()
    main()

