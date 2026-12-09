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
MAX_CLOSED_BAR_AGE_MINUTES={'XAMS':18,'XETR':18,'XNAS':3,'XNYS':3}
def daily(symbol,zone):
    d=get_json(CHART+urllib.parse.quote(symbol),{'range':'6mo','interval':'1d'})['chart']['result'][0]
    q=d['indicators']['quote'][0]
    rows=[]
    for i,t in enumerate(d['timestamp']):
        vals={k:q[k][i] for k in ('open','high','low','close','volume')}
        if all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in vals.values()):
            rows.append(dict(date=datetime.fromtimestamp(t,zone).date().isoformat(),**vals))
    return d['meta'],rows
def event_guard(earnings, dividend, day, venue, source=None):
    from datetime import date
    today=date.fromisoformat(day)
    cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue)
    dates=[]
    for value in (earnings,dividend):
        try:
            d=date.fromisoformat(value)
            dates.append(d if d>=today else None)
        except (ValueError,TypeError): dates.append(None)
    if dates[1] == today: # Same-day event remains a hard block.
        pass
    known=[d for d in dates if d is not None]
    distance=min(((d-today).days for d in known),default=None)
    blocked=any((d-today).days<=2 or len(cal.sessions_in_range(day,d.isoformat()))-int(cal.is_session(day))<=2 for d in known)
    source=source or {}
    dividend_manual=dates[1] is None and dates[0] is not None and source.get('status')=='OK'
    unavailable=dates[0] is None or (dates[1] is None and not dividend_manual) or source.get('status')=='SOURCE_ERROR'
    reasons=(['EVENT_WITHIN_48H'] if blocked else [])+(['EVENT_DATA_UNAVAILABLE'] if unavailable else [])
    return dict(next_earnings_date=dates[0].isoformat() if dates[0] else None,ex_dividend_date=dates[1].isoformat() if dates[1] else None,days_to_next_event=distance,event_clear=not blocked and not unavailable,dividend_status='NOT_ANNOUNCED' if dividend_manual else ('KNOWN_DATE' if dates[1] else 'UNKNOWN'),earnings_status='KNOWN_DATE' if dates[0] else 'UNKNOWN',source=source,warnings=['DIVIDEND_VERIFY_MANUAL'] if dividend_manual else []),reasons

def public_events(ticker,zone):
    import subprocess,sys,time
    started=time.monotonic()
    source=dict(provider='yfinance==0.2.66',queried_at=datetime.now(timezone.utc).isoformat())
    code="""import yfinance as yf, sys, json
from datetime import date
t=yf.Ticker(sys.argv[1])
c=t.calendar
e=c.get('Earnings Date', [])
e=[str(v)[:10] for v in e if str(v)[:10]>=sys.argv[2]]
if not e:
    f=t.get_earnings_dates(limit=8)
    e=[] if f is None else [str(v)[:10] for v in f.index if str(v)[:10]>=sys.argv[2]]
print(json.dumps(dict(earnings=min(e,default=None),dividend=str(c.get('Ex-Dividend Date'))[:10] if c.get('Ex-Dividend Date') else None)))
"""
    try:
        p=subprocess.run([sys.executable,'-c',code,ticker,datetime.now(zone).date().isoformat()],capture_output=True,text=True,timeout=3)
        if p.returncode or p.stderr.strip(): raise RuntimeError((p.stderr or p.stdout)[:500])
        d=json.loads(p.stdout)
        source.update(status='OK',elapsed_seconds=round(time.monotonic()-started,3))
        return d['earnings'],d['dividend'],source
    except Exception as e:
        source.update(status='SOURCE_ERROR',error_type=type(e).__name__,error=str(e)[:500],elapsed_seconds=round(time.monotonic()-started,3))
        return None,None,source

def quote_fresh(x,now):
    try:
        age=(now-stamp(x['quote_at'])).total_seconds()/60
        return 0<=age<=MAX_CLOSED_BAR_AGE_MINUTES[x['venue']]
    except (KeyError,ValueError,TypeError):
        return False

def event_test():
    day='2026-12-07'
    for earnings,dividend,expected,clear in [('2026-12-08','2026-12-21','EVENT_WITHIN_48H',False),('2026-12-21','2026-12-22',None,True),(None,None,'EVENT_DATA_UNAVAILABLE',False),('2026-12-21','2026-12-09','EVENT_WITHIN_48H',False)]:
        g,r=event_guard(earnings,dividend,day,'XNAS')
        assert g['event_clear']==clear and (expected in r if expected else not r)
    g,r=event_guard('2026-12-14',None,'2026-12-11','XNAS')
    assert not g['event_clear'] and 'EVENT_WITHIN_48H' in r
    p=json.loads(Path('research/cooperative/simulated_portfolio.json').read_text())
    row=dict(symbol='MSFT',venue='XNAS',cost_eur=3500,net_gain_eur=200,net_rr=3,financial_pass=True,intraday_structure={'quality':True},event_guard=g,reason=r)
    assert not portfolio_guard([row],p)[0]
    g,r=event_guard('2027-02-24','2026-12-02',day,'XNAS',{'status':'OK'})
    assert g['event_clear'] and g['warnings']==['DIVIDEND_VERIFY_MANUAL']
    assert not event_guard('2026-12-09','2026-09-21',day,'XNAS',{'status':'OK'})[0]['event_clear']
    assert not event_guard('2027-02-24',None,day,'XNAS',{'status':'SOURCE_ERROR'})[0]['event_clear']
    assert not event_guard(None,None,day,'XNAS',{'status':'OK'})[0]['event_clear']
    assert not event_guard('2027-02-24',day,day,'XNAS',{'status':'OK'})[0]['event_clear']
    assert not quote_fresh({'venue':'XNAS','quote_at':'2026-12-07T15:00:00Z'},stamp('2026-12-07T15:03:01Z'))
    print('EVENT_GUARD_TEST_PASS')

def structural_shadow(rows, price, baseline, invalid, currency, fx, out):
    """Research only: never replace baseline or feed portfolio selection."""
    from us_recovery_map import _pivots, _zones
    prior=rows[:-1]
    if len(prior)<65 or not baseline:
        return dict(version='STRUCTURAL_SHADOW_V1',status='INSUFFICIENT_HISTORY',trade_ready=False)
    recent={r['date'] for r in prior[-20:]}
    # Confirm pivots using completed sessions only. All recent daily highs
    # are included, even if not yet confirmed as pivots.
    pivots=_pivots(prior)
    points={p['date']:p['high_usd'] for p in pivots}
    points.update({r['date']:round(r['high'],4) for r in prior[-20:]})
    zones=_zones([dict(date=d,high_usd=h) for d,h in points.items()],price)
    # Distinct dates count conservatively as touches; adjacent days may
    # overcount resistance, but cannot create an artificially higher target.
    for z in zones:
        z['structural']=z['touches']>=2 or any(d not in recent for d in z['dates'])
    zones.sort(key=lambda z:z['low_usd'])
    result=dict(version='STRUCTURAL_SHADOW_V1',trade_ready=False,first_friction=baseline,zones=zones)
    for name,pct in [('B',.02),('C',.03)]:
        skipped=[]; chosen=None; blocker=None
        if baseline>=price*(1+pct):
            chosen=baseline
        else:
            for z in zones:
                if z['high_usd']<baseline: continue
                if z['structural']:
                    if z['low_usd']>=price*(1+pct): chosen=z['low_usd']
                    else: blocker=z
                    break
                skipped.append(z)
        # No invented target: keep original target if no eligible zone.
        target=chosen if chosen is not None else baseline
        a=financial_assessment(dict(out),price,target,invalid,currency,fx,True)
        result[name]=dict(target=target,structural_target=chosen,minimum_room_pct=pct*100,
            intermediate_resistance_cleared=chosen is not None,blocking_zone=blocker,
            skipped_noise=skipped,net_rr=a['net_rr'],net_gain_eur=a['net_gain_eur'],
            financial_pass=a['financial_pass'],trade_ready=False)
    return result

def structural_shadow_v2(rows, price, baseline, invalid, currency, fx, out):
    """Shadow only; no changes to baseline, invalidation or execution."""
    from us_recovery_map import _pivots, _zones
    prior=rows[:-1]
    if len(prior)<65 or not baseline:
        return dict(version='STRUCTURAL_SHADOW_V2',status='INSUFFICIENT_HISTORY',trade_ready=False)
    recent={r['date'] for r in prior[-20:]}
    idx={r['date']:i for i,r in enumerate(prior)}
    points={p['date']:p['high_usd'] for p in _pivots(prior)}
    points.update({r['date']:round(r['high'],4) for r in prior[-20:]})
    zones=_zones([dict(date=d,high_usd=h) for d,h in points.items()],price)
    for z in zones:
        dates=sorted(z['dates'])
        clusters=[]
        for d in dates:
            i=idx[d]
            if clusters:
                last=idx[clusters[-1][-1]]
                # Daily closes are observable proxies; intraday ordering is unknown.
                pullback=min(r['close'] for r in prior[last:i])<=max(points[t] for t in clusters[-1])*.99
                if i==last+1 and not pullback:
                    clusters[-1].append(d)
                    continue
            clusters.append([d])
        z.update(raw_touches=len(dates),independent_touches=len(clusters),touch_clusters=clusters,
                 touch_history=[dict(date=d,high=points[d]) for d in dates],
                 older_swing_high=any(d not in recent for d in dates))
        # A multi-day continuous test is not a loose single-day top.
        z['structural']=len(clusters)>=2 or z['older_swing_high'] or len(dates)>1
    zones.sort(key=lambda z:z['low_usd'])
    skipped=[]; chosen=None; blocker=None
    for z in zones:
        if z['structural']:
            if z['low_usd']>=price*1.02: chosen=z
            else: blocker=z
            break
        skipped.append(z)
    # Never retain a baseline above an identified nearer structural barrier.
    target=chosen['low_usd'] if chosen else min(baseline,blocker['low_usd']) if blocker else baseline
    retained_baseline=baseline>=price*1.02 and target>baseline
    if retained_baseline:
        target=baseline
        chosen=None
        skipped=[]
    a=financial_assessment(dict(out),price,target,invalid,currency,fx,True)
    rate=1/fx['close'] if fx else 1
    fee=a['assumptions']['fee_eur_each']; slip=a['assumptions']['slippage_each']; buf=a['assumptions']['fx_buffer_each']
    q=a['quantity']; cost=q*price*(1+slip)*rate*(1+buf)+fee
    factor=q*(1-slip)*rate*(1-buf)
    gain=factor*target-fee-cost
    required=(cost+fee-gain/2)/factor if factor>0 and gain>=150 else None
    feasible=required is not None and required<price
    return dict(version='STRUCTURAL_SHADOW_V2',trade_ready=False,first_friction=baseline,target=target,
        structural_target=chosen['low_usd'] if chosen else None,selected_zone=chosen,blocking_zone=blocker,retained_baseline=retained_baseline,
        skipped_noise=skipped,zones=zones,intermediate_resistance_cleared=chosen is not None,
        net_rr=a['net_rr'],net_gain_eur=a['net_gain_eur'],financial_pass=a['financial_pass'],
        invalidation=invalid,invalidation_distance_pct=100*(price-invalid)/price,
        max_invalidation_distance_pct=100*(price-required)/price if feasible else None,
        required_invalidation_price=required if feasible else None,
        risk_feasibility='ARITHMETIC_ONLY' if feasible else 'GAIN_BELOW_150' if gain<150 else 'COST_FLOOR_OR_NO_SHARES',
        baseline_zone_audit=[z for z in zones if z['low_usd']<=baseline<=z['high_usd']])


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
        limit=MAX_CLOSED_BAR_AGE_MINUTES[venue]
        age=(now.timestamp()-intra[-1]['ts']-60)/60 if intra else None
        out.update(max_closed_bar_age_minutes=limit,last_closed_bar_age_minutes=age,delayed_research_data=venue in ('XAMS','XETR'))
        if age is None or age>limit: return dict(out,reason='STALE_QUOTE')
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
    result=financial_assessment(out,price,target,invalid,currency,f,live)
    if live:
        try: result['structural_shadow']=structural_shadow_v2(rows,price,target,invalid,currency,f,out)
        except Exception as e: result['structural_shadow']=dict(status='SHADOW_ERROR',error=type(e).__name__,trade_ready=False)
    return result

def financial_assessment(out,price,target,invalid,currency,f,live):
    rate=1/f['close'] if f else 1
    # User-specified fee profile; combined spread/slippage allowance per side.
    fee=2 if currency=='USD' else 3.90
    slip=.001; spread=0; fx_buffer=.0025 if currency!='EUR' else 0
    entry=price*(1+slip+spread)*rate*(1+fx_buffer)
    qty=max(0,math.floor((out.get('position_budget_eur', 3500)-fee)/entry))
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
    reasons+= ([] if live else ['HISTORICAL_NOT_LIVE'])+['MANUAL_BROKER_EXECUTION_REQUIRED']
    return dict(out,quantity=qty,cost_eur=round(cost,2),net_gain_eur=round(gain,2),net_risk_eur=round(risk,2),net_rr=round(rr,4),financial_pass=passed,reason=reasons,fx_usd_per_eur=f['close'] if f else None,fx_bar_utc=datetime.fromtimestamp(f['ts'],timezone.utc).isoformat() if f else None,assumptions=dict(fee_eur_each=fee,slippage_each=slip,spread_each=spread,fx_buffer_each=fx_buffer))
def portfolio_guard(results,p):
    from decimal import Decimal
    def money(v):
        if type(v) not in (int,float) or not math.isfinite(v) or v<0: raise ValueError('invalid portfolio money')
        return Decimal(str(v))
    cash=money(p['available_cash_eur']); total=money(p['total_capital_eur'])
    tranche=money(p['tranche_target_eur']); limit=p['max_positions']; positions=p['open_positions']
    if type(limit) is not int or limit!=6 or tranche!=3500 or not isinstance(positions,list) or p['active_sleeve_pct']!=.2: raise ValueError('invalid simulation limits')
    held=set(); invested=Decimal(0)
    for pos in positions:
        if not isinstance(pos['symbol'],str) or not pos['symbol'].strip() or pos['venue'] not in VENUES or type(pos['shares']) is not int or pos['shares']<=0 or money(pos['entry_price'])<=0 or money(pos['invested_eur'])<=0: raise ValueError('invalid position')
        held.add(pos['symbol'].strip().upper()); invested+=money(pos['invested_eur'])
    if cash+invested>total: raise ValueError('simulation exceeds capital')
    slots=max(0,limit-len(positions)); left=slots; remaining=cash
    eligible=[]; selected=[]
    for x in results:
        blocks=[]
        if slots==0: blocks.append('MAX_POSITIONS_REACHED')
        if x['symbol'].upper() in held: blocks.append('POSITION_ALREADY_OPEN')
        if x.get('cost_eur') is not None and money(x['cost_eur'])>cash: blocks.append('INSUFFICIENT_AVAILABLE_CASH')
        x['portfolio_blocks']=blocks
        if not blocks and x.get('mode')!='HISTORICAL_ONLY' and x.get('financial_pass') and x.get('intraday_structure',{}).get('quality') and x.get('event_guard',{}).get('event_clear',False): eligible.append(x)
    # Deterministic priority: highest net R/R, then gain, then instrument.
    reserved=set(held)
    for x in sorted(eligible,key=lambda x:(-x['net_rr'],-x['net_gain_eur'],x['symbol'],x['venue'])):
        blocks=x['portfolio_blocks']; cost=money(x['cost_eur'])
        if left==0: blocks.append('MAX_POSITIONS_REACHED')
        if x['symbol'].upper() in reserved: blocks.append('POSITION_ALREADY_OPEN')
        if cost>remaining: blocks.append('INSUFFICIENT_AVAILABLE_CASH')
        if not blocks:
            selected.append(x); left-=1; remaining-=cost; reserved.add(x['symbol'].upper())
    for x in results:
        if x['portfolio_blocks']:
            old=x.get('reason',[])
            x['reason']=(old if isinstance(old,list) else [old])+x['portfolio_blocks']
    guard=dict(open_positions=len(positions),max_positions=limit,remaining_slots=slots,available_cash_eur=float(cash),active_sleeve_eur=float(total*Decimal(str(p['active_sleeve_pct']))),budget_mode='EXPLICIT_SIMULATED_CASH',reserved_slots=len(selected),remaining_slots_after_shortlist=left,remaining_cash_after_shortlist_eur=float(remaining),active_blocks=sorted({v for x in results for v in x['portfolio_blocks']}|({'MAX_POSITIONS_REACHED'} if slots==0 else set())))
    return selected,guard
def portfolio_test():
    from copy import deepcopy
    p=json.loads(Path('research/cooperative/simulated_portfolio.json').read_text())
    assert p==dict(total_capital_eur=50000,active_sleeve_pct=.2,max_positions=6,tranche_target_eur=3500,available_cash_eur=21000,open_positions=[])
    def pos(s): return dict(symbol=s,venue='XNAS',shares=10,entry_price=100,invested_eur=1000)
    def rows(): return [dict(symbol=s,venue='XNAS',currency='USD',quantity=10,cost_eur=3500,net_gain_eur=200,net_rr=3,financial_pass=True,intraday_structure={'quality':True},event_guard={'event_clear':True},reason=[]) for s in ('MSFT','NVDA','AMD')]
    for n in (0,1,6):
        q=deepcopy(p); q['open_positions']=[pos(s) for s in ['MSFT','A','B','C','D','E'][:n]]
        rs=rows(); selected,g=portfolio_guard(rs,q)
        assert len(selected)=={0:3,1:2,6:0}[n]
        for x in rs:
            expected=(['MAX_POSITIONS_REACHED'] if n==6 else [])+(['POSITION_ALREADY_OPEN'] if n and x['symbol']=='MSFT' else [])
            assert x['portfolio_blocks']==expected
        print('PORTFOLIO_SCENARIO_PASS',n,json.dumps(g),[(x['symbol'],x['portfolio_blocks']) for x in rs])
    q=deepcopy(p); q['available_cash_eur']=3499
    rs=rows(); selected,g=portfolio_guard(rs,q)
    assert not selected and all('INSUFFICIENT_AVAILABLE_CASH' in x['portfolio_blocks'] for x in rs)
    q['available_cash_eur']=7000; rs=rows(); selected,g=portfolio_guard(rs,q)
    assert len(selected)==2 and g['remaining_cash_after_shortlist_eur']==0 and 'INSUFFICIENT_AVAILABLE_CASH' in rs[1]['portfolio_blocks']
    q=deepcopy(p); q['open_positions']=[pos(s) for s in ['A','B','C','D','E']]
    rs=rows(); selected,g=portfolio_guard(rs,q)
    assert len(selected)==1 and g['remaining_slots_after_shortlist']==0
    print('PORTFOLIO_CASH_AND_SLOTS_PASS')
def order_ticket(x):
    checklist=['1. Controleer actuele bied/laat-spread en koers bij DEGIRO','2. Controleer dat er geen openstaande order of positie is']
    if x['venue'] in ('XAMS','XETR'): checklist.append('Vertraagde EU-onderzoeksdata; geen actuele instapprijs. Verplichte handmatige brokerverificatie bij DEGIRO.')
    if 'EVENT_DATA_UNAVAILABLE' in x.get('reason',[]): checklist.append('3. Verifieer handmatig dat er geen earnings/ex-dividend binnen 48 uur zijn (twee handelsdagen)')
    if 'DIVIDEND_VERIFY_MANUAL' in x.get('warnings',[]): checklist.append('DIVIDEND_VERIFY_MANUAL: controleer toekomstige ex-dividenddatum handmatig bij de onderneming of DEGIRO.')
    checklist += ['Controleer instrument, beurs, valuta, tick size, kosten, AutoFX en beschikbare kas; herbereken bij afwijkingen.','Stop-loss prijs is uitsluitend analytische invalidatie; plaats geen automatische stop-loss of stop-limit order.']
    return dict(trade_ready=False,broker_verified=False,symbol=x['symbol'],provider_symbol=x['provider_symbol'],venue=x['venue'],currency=x['currency'],order_type='LIMIT',quantity=x['quantity'],limit_price=x['price'],estimated_total_eur=x['cost_eur'],stop_loss_price=x['invalidation'],take_profit_price=x['target'],net_risk_eur=x['net_risk_eur'],net_gain_eur=x['net_gain_eur'],net_rr=x['net_rr'],pre_trade_checklist=checklist,EXECUTION_MODE='MANUAL_ONLY_NO_AUTO_ORDERS')

def make_shortlist(selected,live):
    if not live: return []
    result=[]
    for x in selected:
        assert x.get('mode') in ('LIVE_RESEARCH','SYNTHETIC_TEST') and x.get('quote_at')
        x['order_ticket']=order_ticket(x)
        result.append({k:x[k] for k in ('symbol','venue','currency','quantity','cost_eur','net_gain_eur','net_rr','order_ticket')})
    return result

def winner_simulation_test():
    p=json.loads(Path('research/cooperative/simulated_portfolio.json').read_text())
    rows=[]
    for symbol,provider,venue,currency,price,target,invalid,fx in [('MSFT','MSFT','XNAS','USD',400,435,394,{'close':1.10,'ts':1796657400}),('ASML','ASML.AS','XAMS','EUR',1000,1100,985,None)]:
        out=dict(symbol=symbol,provider_symbol=provider,venue=venue,currency=currency,price=price,target=target,invalidation=invalid,mode='SYNTHETIC_TEST',quote_at='2026-12-07T15:30:00+00:00',trade_ready=False,broker_verified=False,intraday_structure={'quality':True})
        x=financial_assessment(out,price,target,invalid,currency,fx,True)
        g,reasons=event_guard('2026-12-21','2026-12-22','2026-12-07',venue)
        x['event_guard']=g; x['reason']+=reasons
        assert g['event_clear'] and not reasons and x['net_rr']>2.5 and x['net_gain_eur']>200 and x['financial_pass']
        rows.append(x)
    selected,guard=portfolio_guard(rows,p)
    shortlist=make_shortlist(selected,True)
    assert len(shortlist)==2 and guard['remaining_slots_after_shortlist']==4
    report=dict(generated_at='2026-12-07T15:30:00+00:00',mode='SYNTHETIC_TEST',results=rows,shortlist=shortlist,portfolio_guard=guard)
    md=summary(report)
    assert 'No active order tickets' not in md and all(x['symbol'] in md for x in shortlist)
    assert all(x['order_ticket']['EXECUTION_MODE']=='MANUAL_ONLY_NO_AUTO_ORDERS' for x in shortlist)
    assert make_shortlist(selected,False)==[]
    unknown=dict(rows[0],reason=['EVENT_DATA_UNAVAILABLE'])
    assert any('earnings/ex-dividend' in v for v in order_ticket(unknown)['pre_trade_checklist'])
    print('SYNTHETIC_TEST_ONLY',json.dumps(shortlist,allow_nan=False))
    print(md)
    assert not event_guard(None,None,'2026-12-07','XAMS')[0]['event_clear']
    assert MAX_CLOSED_BAR_AGE_MINUTES=={'XAMS':18,'XETR':18,'XNAS':3,'XNYS':3}
    assert any('Vertraagde EU' in v for v in shortlist[1 if shortlist[1]['venue']=='XAMS' else 0]['order_ticket']['pre_trade_checklist'])
    print('WINNER_SIMULATION_PASS')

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
    lines += ['## DEGIRO Order Tickets (Manual Execution Only)','']
    if not report['shortlist']: lines += ['No active order tickets','']
    for x in report['shortlist']:
        t=x['order_ticket']
        lines += [f"### {t['symbol']} | {t['provider_symbol']} | {t['venue']} | {t['currency']}",'']
        for k,v in t.items():
            if k=='pre_trade_checklist':
                lines += ['Pre-trade checklist:']+['- [ ] '+item for item in v]
            else: lines.append(f"- {k}: {v}")
        lines.append('')
    lines += ['## Upcoming events (7 calendar days)','','Historical reports do not use current calendar snapshots. Unknown dates require manual review.','']
    for x in report['results']:
        e=x.get('event_guard',{})
        if e.get('days_to_next_event') is not None and e['days_to_next_event']<=7:
            lines.append(f"- {x['symbol']}: earnings {e['next_earnings_date'] or 'unknown'}, ex-dividend {e['ex_dividend_date'] or 'unknown'}; next event in {e['days_to_next_event']} days")
    lines.append('')
    g=report['portfolio_guard']
    lines += ['## portfolio_guard','',f"Open positions: {g['open_positions']} / {g['max_positions']} | Remaining slots: {g['remaining_slots']} | Available cash: EUR {g['available_cash_eur']:.2f}",f"After shortlist: {g['remaining_slots_after_shortlist']} slots | EUR {g['remaining_cash_after_shortlist_eur']:.2f}", 'Active blocks: '+(', '.join(g['active_blocks']) or 'None'),'']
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
    for x in results:
        venue=x.get('venue') or next(r['instrument']['venue'] for r in rows if r['instrument']['symbol']==x['symbol'])
        zone=ZoneInfo(VENUES[venue][3])
        day=datetime.now(timezone.utc).astimezone(zone).date().isoformat()
        # Current calendar snapshots cannot establish historical point-in-time knowledge.
        earnings,dividend,source=public_events(x['provider_symbol'],zone) if live and x.get('financial_pass') and x.get('provider_symbol') else (None,None,{'status':'NOT_QUERIED'})
        g,reasons=event_guard(earnings,dividend,day,venue,source)
        x['event_guard']=g
        x['warnings']=g['warnings']+(['Event-kalender onbekend: handmatig controleren'] if 'EVENT_DATA_UNAVAILABLE' in reasons else [])
        old=x.get('reason',[])
        x['reason']=list(dict.fromkeys((old if isinstance(old,list) else [old])+reasons+['MANUAL_BROKER_EXECUTION_REQUIRED']))
    if live:
        now=datetime.now(timezone.utc)
        for x in results:
            if x.get('financial_pass') and not quote_fresh(x,now):
                x['event_guard']['event_clear']=False
                x['reason'].append('STALE_QUOTE_AFTER_EVENT')
    portfolio=json.loads(Path('research/cooperative/simulated_portfolio.json').read_text())
    selected,guard=portfolio_guard(results,portfolio)
    shortlist=make_shortlist(selected,live)
    report=dict(generated_at=datetime.now(timezone.utc).isoformat(),mode='LIVE_RESEARCH' if live else 'HISTORICAL_ONLY',candidate_source=url,results=results,shortlist=shortlist,shortlist_count=len(shortlist),portfolio_guard=guard,trade_ready=False)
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
    event_test()
    if os.environ.get('COOPERATIVE_TEST_WINNER')=='1' or os.environ.get('COOPERATIVE_TEST_LIVE')=='1':
        winner_simulation_test()
    if os.environ.get('COOPERATIVE_TEST_LIVE')=='1':
        portfolio_test()
        live_test()
    main()
