"""Public-only candidate exchange; no private input or execution."""
import json, math, re
from datetime import datetime, timezone, timedelta
FIELDS={'instrument','currency','source','observed_at','price','reason','levels','expires_at'}
def stamp(s):
    t=datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('timezone required')
    return t
def clean(x):
    if isinstance(x,str): return x.strip()
    if isinstance(x,list): return [clean(v) for v in x]
    if isinstance(x,dict): return {k:clean(v) for k,v in x.items()}
    return x

def validate(x):
    x=clean(x)
    if set(x)!=FIELDS: raise ValueError('unexpected fields')
    if set(x['instrument'])!={'symbol','venue'}: raise ValueError('instrument')
    if not re.fullmatch(r'[A-Z0-9.\-]{1,15}',x['instrument']['symbol']) or x['instrument']['venue'] not in {'XNAS','XNYS','XETR','XAMS'}: raise ValueError('identity')
    if x['currency'] not in {'USD','EUR'}: raise ValueError('currency')
    if not isinstance(x['source'],list) or not x['source'] or any(s not in {'original','research','public_observation','synthetic'} for s in x['source']): raise ValueError('source')
    if not isinstance(x['reason'],str) or not 1<=len(x['reason'])<=300: raise ValueError('reason')
    if set(x['levels'])!={'support','resistance'}: raise ValueError('levels')
    for v in [x['price'],*x['levels'].values()]:
        if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v<=0): raise ValueError('price')
    if x['price'] is None: raise ValueError('missing price')
    if not stamp(x['observed_at'])<stamp(x['expires_at']): raise ValueError('expiry')
    return x
def merge(rows,now):
    out={}
    for x in rows:
        x=validate(x)
        if stamp(x['expires_at'])<=now or stamp(x['observed_at'])>now: continue
        k=(x['instrument']['venue'],x['instrument']['symbol'])
        old=out.get(k)
        if old and old['currency']!=x['currency']: raise ValueError('currency conflict')
        newest=max([old,x] if old else [x],key=lambda y:stamp(y['observed_at']))
        out[k]={**newest,'source':sorted(set(x['source']+(old['source'] if old else [])))}
    return list(out.values())
def selftest():
    now=datetime(2026,12,5,tzinfo=timezone.utc)
    x=dict(instrument=dict(symbol='TEST',venue='XNAS'),currency='USD',source=['synthetic'],observed_at=(now-timedelta(hours=1)).isoformat(),price=50,reason='Synthetic recovery',levels=dict(support=49,resistance=53),expires_at=(now+timedelta(hours=1)).isoformat())
    assert len(merge([x,x],now))==1
    assert merge([x],now+timedelta(hours=2))==[]
    assert merge([x],now-timedelta(hours=2))==[]
    for bad in [{**x,'private_field':'test'},{**x,'price':float('nan')},{**x,'instrument':{'symbol':'TEST','venue':'UNKNOWN'}}]:
        try: validate(bad)
        except ValueError: pass
        else: raise AssertionError('invalid accepted')
    assert set(merge([x,{**x,'source':['research']}],now)[0]['source'])=={'synthetic','research'}
    padded={**x,'currency':' USD ','instrument':{'symbol':' TEST ','venue':' XNAS '},'source':[' synthetic '],'reason':' Synthetic recovery '}
    assert validate(padded)==x
    assert len(merge([padded,x],now))==1
    print('CANDIDATE_EXCHANGE_PASS')
if __name__=='__main__': selftest()


# Isolated read-only consumer. No notification or order integration.
import urllib.request
URL='https://raw.githubusercontent.com/sheyna82/Dipsaus-research/main/research/cooperative/candidates.json'
def fetch_candidates(now):
    with urllib.request.urlopen(URL,timeout=15) as response:
        raw=response.read(262145)
    if len(raw)>262144: raise ValueError('oversize')
    rows=json.loads(raw)
    if not isinstance(rows,list): raise ValueError('expected list')
    return merge(rows,now)

def assess(row,quote,now):
    row=validate(row)
    if not stamp(row['observed_at'])<=now<stamp(row['expires_at']): return {'status':'EXPIRED'}
    if 'synthetic' in row['source']: return {'status':'SYNTHETIC'}
    if not quote: return {'status':'NEEDS_FRESH_QUOTE'}
    if quote['instrument']!=row['instrument'] or quote['currency']!=row['currency']: return {'status':'IDENTITY_MISMATCH'}
    age=(now-stamp(quote['observed_at'])).total_seconds()
    if not 0<=age<=180: return {'status':'STALE_QUOTE'}
    # Independent fresh quote and structural levels, never historical candidate price.
    keys=('ask','target','invalidation','eur_per_currency','entry_fee_eur','exit_fee_eur','slippage','exit_spread_fraction')
    vals=[quote.get(k) for k in keys]
    if any(type(x) not in (int,float) or not math.isfinite(x) for x in vals): return {'status':'MISSING_EVIDENCE'}
    ask,target,invalid,fx,entry_fee,exit_fee,slip,spread=vals
    if row['currency']=='USD':
        if not quote.get('fx_observed_at') or not 0<=(now-stamp(quote['fx_observed_at'])).total_seconds()<=180: return {'status':'STALE_FX'}
    if not (0<invalid<ask<target and fx>0 and entry_fee>=0 and exit_fee>=0 and 0<=slip<1 and 0<=spread<1 and slip+spread<1): return {'status':'INVALID_ECONOMICS'}
    if row['currency']=='EUR' and fx!=1: return {'status':'INVALID_FX'}
    entry=ask*(1+slip)*fx
    qty=math.floor((3500-entry_fee)/entry)
    cost=qty*entry+entry_fee
    gain=qty*target*(1-slip-spread)*fx-exit_fee-cost
    risk=cost-(qty*invalid*(1-slip-spread)*fx-exit_fee)
    rr=gain/risk if risk>0 else 0
    return dict(status='PROVISIONAL' if qty>0 and gain>=150 and rr>=2 else 'FINANCIAL_BLOCK',quantity=qty,cost=cost,net_gain=gain,risk=risk,rr=rr,broker_verified=False)

def reader_test():
    now=datetime(2026,12,5,tzinfo=timezone.utc)
    x=dict(instrument=dict(symbol='TEST',venue='XNAS'),currency='USD',source=['research'],observed_at=(now-timedelta(hours=1)).isoformat(),price=50,reason='Fixture',levels=dict(support=None,resistance=None),expires_at=(now+timedelta(hours=1)).isoformat())
    q=dict(instrument=x['instrument'],currency='USD',observed_at=now.isoformat(),fx_observed_at=now.isoformat(),ask=50,target=54,invalidation=49,eur_per_currency=0.95,entry_fee_eur=10,exit_fee_eur=10,slippage=.001,exit_spread_fraction=.001)
    assert assess(x,q,now)['status']=='PROVISIONAL'
    assert assess(x,{**q,'target':51},now)['status']=='FINANCIAL_BLOCK'
    assert assess(x,{**q,'invalidation':47},now)['status']=='FINANCIAL_BLOCK'
    assert assess(x,{**q,'observed_at':(now-timedelta(minutes=4)).isoformat()},now)['status']=='STALE_QUOTE'
    assert assess(x,{**q,'fx_observed_at':None},now)['status']=='STALE_FX'
    assert assess(x,{**q,'target':None},now)['status']=='MISSING_EVIDENCE'
    assert assess(x,None,now)['status']=='NEEDS_FRESH_QUOTE'
    assert assess(x,q,now+timedelta(hours=2))['status']=='EXPIRED'
    rows=fetch_candidates(datetime.now(timezone.utc))
    assert all(assess(row,None,datetime.now(timezone.utc))['status'] in {'NEEDS_FRESH_QUOTE','EXPIRED','SYNTHETIC'} for row in rows)
    print('COOPERATIVE_READER_PASS',len(rows),'unexpired public candidates; no alerts')
if __name__=='__main__': reader_test()
