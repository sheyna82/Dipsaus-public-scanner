import json,math
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from collections import defaultdict
import exchange_calendars as xc
import research_cooperative_market_report as m
from research_structure_entry_v3 import GROUPS
src=json.loads(Path('v3-input/v3-report.json').read_text())
assert len(src['historical'])==720
now=datetime.now(timezone.utc).timestamp()
fx=m.chart('EURUSD=X','6mo','1d')
def rate(day,c):
    if c=='EUR': return 1
    f=[b for b in fx if datetime.fromtimestamp(b['ts'],timezone.utc).date().isoformat()<day]
    if not f: raise ValueError('FX missing')
    return 1/f[-1]['close']
def cost(p,q,day,c,buy):
    fee=2 if c=='USD' else 3.9
    sign=1 if buy else -1
    return q*p*rate(day,c)*(1+sign*.001)*(1+sign*(.0025 if c=='USD' else 0))+sign*fee
def simulate(s,days,bars,cal,c):
    signal=s['session']; future=[d for d in days if d>signal]
    entry=None; filled=None; q=0; mae=0; mfe=0; ambiguous=False
    out=dict(s,trade_ready=False,broker_verified=False,fill_day=None,fill_ts=None,fill_delay=None,outcome='PENDING_FILL',net=None)
    for n,day in enumerate(future):
        if entry is None and n>=5: out['outcome']='UNFILLED'; break
        if entry is not None and n-filled>=15: break
        bb=bars[day]
        for b in bb:
            if entry is None:
                if s['mode']=='limit' and b['low']>s['entry']: continue
                entry=b['open'] if s['mode']=='direct' else min(b['open'],s['entry'])
                filled=n; q=max(0,math.floor((3500-(2 if c=='USD' else 3.9))/cost(entry,1,day,c,True)*1)) if False else 0
                unit=cost(entry,1,day,c,True)-(2 if c=='USD' else 3.9)
                q=math.floor((3500-(2 if c=='USD' else 3.9))/unit)
                out.update(fill_day=day,fill_ts=b['ts'],fill_delay=n+1,actual_entry=entry,quantity=q,cost=cost(entry,q,day,c,True),outcome='OPEN_CENSORED')
                if q<=0: out['outcome']='NO_SHARES'; return out
                # A limit fill bar cannot prove a subsequent target hit.
                just_limit=s['mode']=='limit'
            else: just_limit=False
            mae=min(mae,b['low']/entry-1); mfe=max(mfe,b['high']/entry-1)
            loss=b['low']<=s['stop']; win=b['high']>=s['target']
            if loss or (win and not just_limit):
                outcome='LOSS' if loss else 'WIN'
                exitp=min(b['open'],s['stop']) if loss else max(b['open'],s['target'])
                ambiguous=loss and win
                out.update(outcome=outcome,exit_day=day,exit_ts=b['ts'],exit_price=exitp,net=cost(exitp,q,day,c,False)-out['cost'],ambiguous=ambiguous)
                break
        if out['net'] is not None: break
        if entry is not None and n-filled==14:
            b=bb[-1]; out.update(outcome='TIMEOUT',exit_day=day,exit_ts=b['ts'],exit_price=b['close'],net=cost(b['close'],q,day,c,False)-out['cost']); break
    if entry is None and len(future)>=5: out['outcome']='UNFILLED'
    out.update(mae=mae if entry is not None else None,mfe=mfe if entry is not None else None)
    return out
def stats(rr):
    lim=[r for r in rr if r['mode']=='limit']; closed=[r for r in rr if r['net'] is not None]; filled=[r for r in rr if r['fill_day']]
    avg=lambda a:sum(a)/len(a) if a else None
    return dict(signals=len(rr),filled=len(filled),closed=len(closed),censored=sum(r['outcome'] in ('OPEN_CENSORED','PENDING_FILL') for r in rr),fill={str(n):dict(hit=sum(r['fill_delay'] is not None and r['fill_delay']<=n for r in lim),eligible=sum(r['observed_days']>=n or (r['fill_delay'] is not None and r['fill_delay']<=n) for r in lim)) for n in (1,3,5)},mean_fill_days=avg([r['fill_delay'] for r in lim if r['fill_delay']]),winrate=avg([r['net']>0 for r in closed]),target_winrate=avg([r['outcome']=='WIN' for r in closed]),avg_win=avg([r['net'] for r in closed if r['net']>0]),avg_loss=avg([r['net'] for r in closed if r['net']<0]),expectancy=avg([r['net'] for r in closed]),net=sum(r['net'] for r in closed),mae=avg([r['mae'] for r in closed]),mfe=avg([r['mfe'] for r in closed]))
def portfolio(rr):
    cash=10000.; active=[]; accepted=[]; skipped=defaultdict(int)
    for r in sorted(rr,key=lambda r:(r['signal_ts'],r['symbol'],r['mode'])):
        t=r['signal_ts']
        for a in active[:]:
            if a['release_ts']<t:
                cash+=a['reserve']+(a['net'] or 0); active.remove(a)
        if any(a['symbol']==r['symbol'] for a in active): skipped['duplicate']+=1; continue
        if len(active)>=6 or cash<3500: skipped['capacity']+=1; continue
        reserve=3500.
        a=dict(r,reserve=reserve,release_ts=r.get('exit_ts',r['expiry_ts'] if r['outcome']=='UNFILLED' else float('inf')))
        cash-=reserve; active.append(a); accepted.append(a)
    return dict(accepted=len(accepted),skipped=dict(skipped),closed=sum(a['net'] is not None for a in accepted),realized_net=sum(a['net'] or 0 for a in accepted),open_or_pending=sum(a['outcome'] in ('OPEN_CENSORED','PENDING_FILL') for a in accepted),trades=[{k:v for k,v in a.items() if k!='release_ts'} for a in accepted])
records=[]; filters=[]; coverage=[]
for venue,syms in GROUPS.items():
    suffix,exchanges,c,tz,*_=m.VENUES[venue]; cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue); zone=ZoneInfo(tz)
    for symbol in syms.split():
        meta,d=m.daily(symbol+suffix,zone)
        assert meta['symbol']==symbol+suffix and meta['currency']==c
        daily={b['date']:b for b in d if cal.is_session(b['date']) and cal.session_close(b['date']).timestamp()<=now}
        raw=m.chart(symbol+suffix,'60d','30m')
        grouped=defaultdict(list)
        for b in raw:
            day=datetime.fromtimestamp(b['ts'],zone).date().isoformat()
            if day in daily and cal.session_open(day).timestamp()<=b['ts']<cal.session_close(day).timestamp(): grouped[day].append(b)
        bars={}; fallback=0
        for day,b in daily.items():
            g=sorted(grouped[day],key=lambda x:x['ts']); op=int(cal.session_open(day).timestamp()); cl=int(cal.session_close(day).timestamp())
            if [x['ts'] for x in g]==list(range(op,cl,1800)) and all('open' in x for x in g): bars[day]=g
            else: bars[day]=[dict(b,ts=op)]; fallback+=1
        days=sorted(daily); coverage.append(dict(symbol=symbol,daily_fallback=fallback))
        for x in src['historical']:
            if x['symbol']!=symbol: continue
            day=x['session']; i=days.index(day); assert i>0
            b=daily[day]; drop=b['low']/daily[days[i-1]]['close']-1; rebound=b['close']/b['low']-1
            dip=drop<=-.01 and rebound>=.008
            filters.append(dict(symbol=symbol,session=day,drop=drop,rebound=rebound,generator=dip))
            for k,v in x.get('variants',{}).items():
                for mode,a in [('direct',v.get('direct')),('limit',v.get('limit_diagnostic',{}).get('limit') if k=='A' else v.get('limit'))]:
                    if not a or not a['financial_pass']: continue
                    s=dict(symbol=symbol,session=day,variant=k+('-'+mode if k=='A' else ''),mode=mode,entry=a.get('entry',x['price']),stop=v['stop'],target=x['target'],generator=dip,signal_ts=cal.session_close(day).timestamp(),observed_days=len(days)-i-1,expiry_ts=cal.session_close(days[min(i+5,len(days)-1)]).timestamp())
                    records.append(simulate(s,days,bars,cal,c))
assert len(filters)==720
summary={}
for subset in ('all','generator'):
    rr=[r for r in records if subset=='all' or r['generator']]
    summary[subset]={k:dict(stats=stats([r for r in rr if r['variant']==k]),portfolio=portfolio([r for r in rr if r['variant']==k])) for k in ('A-direct','A-limit','B','C','D')}
report=dict(filters=filters,coverage=coverage,records=records,summary=summary,trade_ready=False,broker_verified=False)
Path('v4-report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
print('V4_SUMMARY',json.dumps({s:{k:{'stats':v['stats'],'portfolio':{a:b for a,b in v['portfolio'].items() if a!='trades'}} for k,v in z.items()} for s,z in summary.items()}),flush=True)
print('V4_COVERAGE',json.dumps(coverage),flush=True)
assert len(coverage)==24 and all(not r['trade_ready'] for r in records)
print('FILL_AND_OUTCOME_SHADOW_V4_AUDIT_PASS')
