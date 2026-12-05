"""Isolated public historical assessment; never sends alerts or orders."""
import json, math, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from research_cooperative_reader import URL, validate, stamp
from us_momentum_recovery_discovery import get_json, CHART, chart, intraday_structure
from us_recovery_map import recovery_map
from zoneinfo import ZoneInfo
NY=ZoneInfo('America/New_York')
def daily(symbol):
    d=get_json(CHART+symbol,{'range':'6mo','interval':'1d'})['chart']['result'][0]
    q=d['indicators']['quote'][0]
    rows=[]
    for i,t in enumerate(d['timestamp']):
        vals={k:q[k][i] for k in ('open','high','low','close','volume')}
        if all(type(v) in (float,int) and math.isfinite(v) and v>0 for v in vals.values()):
            rows.append(dict(date=datetime.fromtimestamp(t,NY).date().isoformat(),**vals))
    return d['meta'],rows
def evaluate(x,fx_rows):
    symbol=x['instrument']['symbol']
    out=dict(symbol=symbol,status='BLOCKED',trade_ready=False,broker_verified=False,quantity=None,cost_eur=None,net_gain_eur=None,net_rr=None)
    meta,rows=daily(symbol)
    if meta.get('symbol')!=symbol or meta.get('currency')!=x['currency'] or meta.get('exchangeName') not in ('NMS','NGM','NCM') or x['instrument']['venue']!='XNAS':
        return dict(out,reason='IDENTITY_UNVERIFIED')
    day=stamp(x['observed_at']).astimezone(NY).date().isoformat()
    rows=[r for r in rows if r['date']<=day]
    if len(rows)<65 or rows[-1]['date']!=day: return dict(out,reason='MISSING_SESSION_HISTORY')
    price=rows[-1]['close']
    m=recovery_map(rows,six_month_high=max(r['high'] for r in rows))
    levels=[v for v in [m['first_friction_reference_usd'],*[z['low_usd'] for z in m['historical_overhead_pivot_zones']]] if v is not None and v>price]
    target=min(levels,default=None)
    invalid=m['recent_10d_low_invalidation_reference_usd']
    # Use FX bar from previous UTC day or earlier, never later than equity reference.
    fx=[r for r in fx_rows if datetime.fromtimestamp(r['ts'],timezone.utc).date().isoformat()<day]
    out.update(session=day,price_usd=price,target_usd=target,invalidation_usd=invalid,bottom_signals=m['bottom_signal_count'],source='Yahoo public daily bars + existing recovery_map',mode='HISTORICAL_ONLY')
    try:
        intra=[r for r in chart(symbol,'5d','1m') if datetime.fromtimestamp(r['ts'],NY).date().isoformat()==day and r['ts']+60<=stamp(x['observed_at']).timestamp()]
        out['intraday_structure']=intraday_structure(intra) if len(intra)>=18 else {'quality':False,'reason':'NO_SESSION_BARS'}
    except Exception as e: out['intraday_structure']={'quality':False,'reason':type(e).__name__}
    if not fx or not target or not 0<invalid<price: return dict(out,reason='MISSING_VALID_LEVELS_OR_FX')
    f=fx[-1]
    if (stamp(x['observed_at'])-datetime.fromtimestamp(f['ts'],timezone.utc)).total_seconds()>4*86400: return dict(out,reason='STALE_HISTORICAL_FX')
    rate=1/f['close']
    # Explicit conservative research assumptions, not broker quotes.
    fee=10; slip=.001; spread=.001; fx_buffer=.0025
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
    reasons+=['HISTORICAL_NOT_LIVE','BROKER_AND_EVENT_CLEARANCE_REQUIRED']
    return dict(out,quantity=qty,cost_eur=round(cost,2),net_gain_eur=round(gain,2),net_risk_eur=round(risk,2),net_rr=round(rr,4),financial_pass=passed,reason=reasons,fx_usd_per_eur=f['close'],fx_bar_utc=datetime.fromtimestamp(f['ts'],timezone.utc).isoformat(),assumptions=dict(fee_eur_each=fee,slippage_each=slip,spread_each=spread,fx_buffer_each=fx_buffer))
def main():
    with urllib.request.urlopen(URL,timeout=15) as f: rows=json.loads(f.read(262144))
    rows=[validate(x) for x in rows]
    fx=chart('EURUSD=X','1mo','1d')
    results=[]
    for x in rows:
        try: results.append(evaluate(x,fx))
        except Exception as e: results.append(dict(symbol=x['instrument']['symbol'],status='DATA_ERROR',reason=type(e).__name__,trade_ready=False))
    report=dict(generated_at=datetime.now(timezone.utc).isoformat(),mode='HISTORICAL_ONLY',results=results)
    p=Path('research/cooperative/report.json');p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False))
    assert {x['symbol'] for x in results}=={'NVDA','MSFT','AMZN'}
    assert all(x.get('quantity') is not None for x in results), 'Incomplete market assessment'
if __name__=='__main__': main()
