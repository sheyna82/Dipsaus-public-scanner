"""Prospective shadow research. No broker, orders, or alerts."""
import json, math, hashlib, os
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict
from zoneinfo import ZoneInfo
import exchange_calendars as xc
import research_cooperative_market_report as m
from research_structure_entry_v3 import GROUPS, financial
from research_a_direct_v5 import SECTORS
from us_recovery_map import recovery_map
BOOKS={'RAW-1':(False,False,False),'RAW-2':(False,False,True),'GEN-1':(True,False,False),'GEN-2':(True,False,True),'MIX-1':(False,True,False),'MIX-2':(False,True,True)}
ROOT=Path('research/prospective-v5')
ROOT.mkdir(parents=True,exist_ok=True)
LOG=ROOT/'validation.jsonl'
def digest(x): return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
events=[]
for line in LOG.read_text().splitlines() if LOG.exists() else []:
    e=json.loads(line); h=e.pop('hash')
    assert e['prev']==(events[-1]['hash'] if events else 'GENESIS') and digest(e)==h
    e['hash']=h; events.append(e)
ids={e['id'] for e in events}
def append(kind,key,**data):
    if key in ids:return
    e=dict(id=key,kind=kind,prev=events[-1]['hash'] if events else 'GENESIS',recorded_at=datetime.now(timezone.utc).isoformat(),trade_ready=False,broker_verified=False,**data)
    e['hash']=digest(e)
    with LOG.open('a') as f:f.write(json.dumps(e,allow_nan=False)+'\n')
    events.append(e);ids.add(key)
SMOKE=os.getenv('PROSPECTIVE_SMOKE')=='1'
now=datetime.now(timezone.utc).timestamp()
fx=m.chart('EURUSD=X','6mo','1d')
def fxd(day,c):
    return next((v for v in reversed(fx) if datetime.fromtimestamp(v['ts'],timezone.utc).date().isoformat()<day),None) if c=='USD' else None
def amount(p,q,c,day,buy):
    sign=1 if buy else -1
    rate=1/fxd(day,c)['close'] if c=='USD' else 1
    return q*p*rate*(1+sign*.001)*(1+sign*(.0025 if c=='USD' else 0))+sign*(2 if c=='USD' else 3.9)
feeds={}; candidates=[]; coverage=[]
for venue,syms in GROUPS.items():
    suffix,exchanges,c,tz,*_=m.VENUES[venue]; zone=ZoneInfo(tz); cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue)
    day=datetime.fromtimestamp(now,zone).date().isoformat()
    for symbol in syms.split():
        meta,d=m.daily(symbol+suffix,zone)
        assert meta['symbol']==symbol+suffix and meta['currency']==c and meta['exchangeName'] in exchanges
        res=m.get_json(m.CHART+m.urllib.parse.quote(symbol+suffix),{'range':'60d','interval':'30m','includePrePost':'false'})['chart']['result'][0]
        assert res['meta']['symbol']==symbol+suffix and res['meta']['currency']==c
        q=res['indicators']['quote'][0]; groups=defaultdict(list)
        for i,t in enumerate(res['timestamp']):
            dd=datetime.fromtimestamp(t,zone).date().isoformat()
            if not cal.is_session(dd):continue
            op=int(cal.session_open(dd).timestamp());cl=int(cal.session_close(dd).timestamp())
            if not op<=t<cl or (t-op)%1800 or t+1800>now:continue
            v={k:q[k][i] for k in ('open','high','low','close','volume')}
            if all(isinstance(z,(int,float)) and math.isfinite(z) and z>=0 for z in v.values()) and v['low']<=min(v['open'],v['close'])<=max(v['open'],v['close'])<=v['high']:groups[dd].append(dict(ts=t,day=dd,**v))
        good=[]
        for dd,g in sorted(groups.items()):
            g.sort(key=lambda b:b['ts']);op=int(cal.session_open(dd).timestamp());cl=int(cal.session_close(dd).timestamp())
            expected=list(range(op,min(cl,op+max(0,int((now-op)//1800))*1800),1800))
            if [b['ts'] for b in g]==expected:good+=g
        feeds[symbol]=(good,cal,c)
        coverage.append(dict(symbol=symbol,bars=len(good)))
        g=[b for b in good if b['day']==day]
        if SMOKE and not g and good:
            day=good[-1]['day'];g=[b for b in good if b['day']==day]
        if not g or (not SMOKE and now-(g[-1]['ts']+1800)>900):continue
        prior=[b for b in d if b['date']<day]
        if len(prior)<65:continue
        b=g[-1];p=b['close'];lo=min(z['low'] for z in g);hi=max(z['high'] for z in g)
        partial=dict(date=day,open=g[0]['open'],high=hi,low=lo,close=p,volume=sum(z['volume'] for z in g))
        rm=recovery_map(prior+[partial]);stop=rm['recent_10d_low_invalidation_reference_usd']
        levels=[v for v in [rm['first_friction_reference_usd'],*[z['low_usd'] for z in rm['historical_overhead_pivot_zones']]] if v is not None and v>p]
        f=fxd(day,c)
        if not levels or not 0<stop<p or (c=='USD' and not f):continue
        x=dict(symbol=symbol,venue=venue,currency=c,session=day,price=p,day_high=hi,day_low=lo,intraday_structure={'quality':False})
        target=m.structural_shadow_v2(prior+[partial],p,min(levels),stop,c,f,x)['target']
        a=financial(x,p,target,stop,f)
        if not a['financial_pass']:continue
        drop=lo/prior[-1]['close']-1;rebound=p/lo-1
        key=f'{symbol}:{b["ts"]+1800}'
        candidates.append(dict(key=key,symbol=symbol,session=day,signal_ts=b['ts']+1800,price=p,target=target,stop=stop,drop=drop,rebound=rebound,generator=drop<=-.01 and rebound>=.008,financial=a))
if SMOKE:
    assert len(feeds)==24 and all(v[0] for v in feeds.values()) and len(BOOKS)==6
    append('SMOKE_TEST','smoke-test',synthetic=True)
for s in candidates:append('SIGNAL',s['key'],signal=s)
signals=[e['signal'] for e in events if e['kind']=='SIGNAL']
for book,(required,priority,cap) in BOOKS.items():
    def bookevents():return [e for e in events if e.get('book')==book]
    entries={e['signal_key']:e for e in bookevents() if e['kind']=='ENTRY'}
    exits={e['signal_key']:e for e in bookevents() if e['kind']=='EXIT'}
    decided={e['signal_key'] for e in bookevents() if e['kind'] in ('ENTRY','REJECT')}
    def close_until(t):
        for key,e in list(entries.items()):
            if key in exits:continue
            s=e['signal'];bars,cal,c=feeds[s['symbol']]
            for b in bars:
                if b['ts']<e['fill_ts'] or b['ts']+1800>t:continue
                age=len(cal.sessions_in_range(e['fill_day'],b['day']))
                loss=b['low']<=s['stop'];win=b['high']>=s['target']
                if b['open']<=s['stop'] or b['open']>=s['target']:loss=b['open']<=s['stop'];win=not loss
                timeout=age>=15 and b['ts']+1800==cal.session_close(b['day']).timestamp()
                if not(loss or win or timeout):continue
                p=min(b['open'],s['stop']) if loss else max(b['open'],s['target']) if win else b['close']
                net=amount(p,e['quantity'],c,b['day'],False)-e['cost']
                append('EXIT',book+':exit:'+key,book=book,signal_key=key,exit_ts=b['ts']+1800,net=net,outcome='LOSS' if loss else 'WIN' if win else 'TIMEOUT')
                exits[key]=events[-1];break
    pending=[]
    for s in signals:
        if s['key'] in decided or (required and not s['generator']):continue
        bars,cal,c=feeds[s['symbol']]
        b=next((z for z in bars if z['ts']>=s['signal_ts']),None)
        if b:pending.append((b['ts'],s,b,c))
    for t,s,b,c in sorted(pending,key=lambda x:(x[0],not x[1]['generator'] if priority else False,-x[1]['financial']['net_rr'],x[1]['symbol'])):
        close_until(t)
        key=s['key'];p=b['open'];f=fxd(b['day'],c)
        x=dict(currency=c,intraday_structure={'quality':False})
        a=financial(x,p,s['target'],s['stop'],f) if s['stop']<p<s['target'] and (c!='USD' or f) else dict(financial_pass=False)
        active=[e for k,e in entries.items() if k not in exits]
        cash=21000+sum(e['net'] for e in exits.values())-sum(e['cost'] for e in active)
        reason=None
        if not a['financial_pass']:reason='SKIPPED_RECHECK_FAIL'
        elif any(e['signal']['symbol']==s['symbol'] for e in active):reason='DUPLICATE'
        elif cap and sum(SECTORS[e['signal']['symbol']]==SECTORS[s['symbol']] for e in active)>=2:reason='SECTOR_CAP'
        elif len(active)>=6 or cash<3500:reason='CAPACITY'
        if reason:append('REJECT',book+':reject:'+key,book=book,signal_key=key,reason=reason);continue
        qty=a['quantity'];cost=amount(p,qty,c,b['day'],True)
        append('ENTRY',book+':entry:'+key,book=book,signal_key=key,signal=s,fill_ts=t,fill_day=b['day'],quantity=qty,cost=cost,entry=p,recheck=a)
        entries[key]=events[-1]
    close_until(now)
summary={}
for book in BOOKS:
    rr=[e for e in events if e.get('book')==book and e['kind']=='EXIT'];net=sum(e['net'] for e in rr)
    summary[book]=dict(closed=len(rr),net=net,winrate=sum(e['net']>0 for e in rr)/len(rr) if rr else None,expectancy=net/len(rr) if rr else None)
prev='GENESIS'
for line in LOG.read_text().splitlines() if LOG.exists() else []:
    e=json.loads(line);h=e.pop('hash');assert e['prev']==prev and digest(e)==h;prev=h
assert all(not e['trade_ready'] and not e['broker_verified'] for e in events)
assert all(e['signal']['generator'] for e in events if e['kind']=='ENTRY' and e['book'].startswith('GEN'))
Path('prospective-summary.json').write_text(json.dumps(dict(summary=summary,coverage=coverage,events=len(events),trade_ready=False,broker_verified=False),indent=2))
print('PROSPECTIVE_MANUAL_SHADOW_REPORT',json.dumps(summary))
