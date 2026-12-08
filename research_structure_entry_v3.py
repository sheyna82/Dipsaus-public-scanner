"""Isolated retrospective financial diagnostics, never execution."""
import math,json
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from collections import Counter
import exchange_calendars as xc
import research_cooperative_market_report as m
from us_recovery_map import recovery_map
from pathlib import Path
import urllib.request
GROUPS={'XNAS':'NVDA MSFT AMZN AMD AAPL META AVGO','XNYS':'IBM JPM CAT DIS XOM CRM','XAMS':'ASML ASM ADYEN INGA PHIA','XETR':'SAP SIE ALV DTE BAS IFX'}
def load(ref):
    with urllib.request.urlopen('https://raw.githubusercontent.com/sheyna82/Dipsaus-public-scanner/'+ref+'/research/cooperative/report.json',timeout=20) as f: return json.load(f)['results']
def atr(r):
    t=[max(b['high']-b['low'],abs(b['high']-a['close']),abs(b['low']-a['close'])) for a,b in zip(r,r[1:])]
    return sum(t[-14:])/14 if len(t)>=14 else None
def aggregate(raw,cal,zone,cutoff,hours):
    groups={}; expected={}; audit=Counter()
    for b in raw:
        t=b['ts']; day=datetime.fromtimestamp(t,zone).date().isoformat()
        if not cal.is_session(day): continue
        op=cal.session_open(day).timestamp(); cl=cal.session_close(day).timestamp()
        if not op<=t<cl or (t-op)%1800: continue
        start=op+int((t-op)//(hours*3600))*hours*3600
        end=min(start+hours*3600,cl)
        if end>cutoff: continue
        groups.setdefault(start,[]).append(b); expected[start]=end
    out=[]
    for start,g in sorted(groups.items()):
        end=expected[start]; g.sort(key=lambda b:b['ts'])
        if [b['ts'] for b in g]!=list(range(int(start),int(end),1800)):
            audit['incomplete_blocks']+=1; continue
        audit['minutes']+=int((end-start)/60)
        out.append(dict(date=datetime.fromtimestamp(start,timezone.utc).isoformat(),end=end,high=max(b['high'] for b in g),low=min(b['low'] for b in g),close=g[-1]['close']))
    return out,dict(audit)
def pivots(r,key):
    return [i for i in range(2,len(r)-2) if all((r[i][key]<r[j][key] if key=='low' else r[i][key]>r[j][key]) for j in (i-2,i-1,i+1,i+2))]
def zones(r,price,lookback=80):
    a=atr(r)
    if not a: return []
    p=pivots(r,'low'); p=[i for i in p if i>=len(r)-lookback]
    out=[]
    def add(kind,lo,hi,i,confirmed,touches):
        stop=lo-.25*a
        if not 0<lo<=hi<price or stop<=0 or any(b['low']<lo for b in r[i+1:]): return
        out.append(dict(kind=kind,support_low=lo,support_high=hi,stop=stop,atr=a,pivot_date=r[i]['date'],confirmed=r[confirmed]['date'],touches=touches))
    for i in p:
        add('SWING_LOW',r[i]['low'],r[i]['low'],i,i+2,1)
    for k,i in enumerate(p):
        for j in p[:k]:
            lo=r[j]['low']; hi=r[i]['low']
            if lo<=hi<=lo*1.01 and min(b['low'] for b in r[j+1:i+1])>=lo:
                add('MULTI_TOUCH',lo,hi,i,i+2,2)
    for j in pivots(r,'high'):
        if j<len(r)-lookback: continue
        h=r[j]['high']
        cross=next((k for k in range(j+3,len(r)) if r[k]['close']>h),None)
        if cross is None: continue
        for i in p:
            if i>cross and h<=r[i]['low']<=h*1.01 and min(b['low'] for b in r[cross+1:i+1])>=h:
                add('BREAKOUT_RETEST',h,r[i]['low'],i,i+2,2)
    return sorted(out,key=lambda z:(z['confirmed'],z['touches'],z['support_high']),reverse=True)
def financial(x,e,t,s,fx):
    a=m.financial_assessment(dict(x,intraday_structure={'quality':False}),e,t,s,x['currency'],fx,False)
    return {k:a[k] for k in ('net_rr','net_gain_eur','financial_pass','quantity')}
def variant(x,z,t,fx,da):
    p=x['price']; s=z['stop']; out=dict(z)
    out['direct']=financial(x,p,t,s,fx) if 0<s<p and (p-s)/p>=.015 else None
    lo=max(s/.985,z['support_low'],p-da); hi=min(p,z['support_high']+.25*z['atr'],t)
    out.update(entry_band=[lo,hi],limit=None)
    # Highest feasible cent entry, with exact sizing. No synthetic stop.
    for c in range(math.floor(hi*100),math.ceil(lo*100)-1,-1):
        e=c/100
        if e<=z['support_low'] or e>=p or (e-s)/e<.015-1e-10: continue
        f=financial(x,e,t,s,fx)
        if f['financial_pass']:
            out['limit']=dict(entry=e,distance_atr=(p-e)/da,**f); break
    out['status']='VALID' if out['direct'] else 'STOP_TOO_CLOSE'
    out['limit_status']='FINANCIAL_PASS' if out['limit'] else 'NO_FEASIBLE_SUPPORT_ENTRY'
    return out
def compare(x,d,one,two,fx,pinned=False):
    p=x['price']; old=x['invalidation']; da=atr(d)
    if not da or not 0<old<p or not x['target']: return None
    v=m.structural_shadow_v2(d+[dict(date=x['session'],high=x['day_high'],low=x['day_low'],close=p)],p,x['target'],old,x['currency'],fx,dict(x,intraday_structure={'quality':False}))
    t=v['target']
    A=dict(status='BASELINE',stop=old,direct=financial(x,p,t,old,fx),limit=None)
    # Baseline limit uses its own support reference, not a fabricated stop.
    if old<p:
        A['limit_diagnostic']=variant(x,dict(kind='BASELINE',support_low=old,support_high=old,stop=old,atr=da),t,fx,da)
    result={'A':A}
    for k,r,n in [('B',d,20),('C',two,100),('D',one,180)]:
        zz=zones(r,p,n)
        # Reject any zone already breached by subsequent observed bars, including finer bars.
        if k=='B' and pinned: zz=[z for z in zz if x['day_low']>=z['support_low']]
        if k=='C': zz=[z for z in zz if all(b['low']>=z['support_low'] for b in one if b['date']>z['confirmed'])]
        result[k]=variant(x,zz[0],t,fx,da) if zz else dict(status='NO_INTACT_SUPPORT',direct=None,limit=None)
        result[k]['zone_count']=len(zz)
    return dict(symbol=x['symbol'],session=x['session'],price=p,target=t,variants=result,trade_ready=False,broker_verified=False)
def main():
    pinned=load('5f936868')+[x for x in load('ba8bda9174efdf9e41ad01dda71bdafe73f151fe') if x['symbol']=='NVDA']
    assert len(pinned)==9
    fxrows=m.chart('EURUSD=X','6mo','1d')
    records=[]; errors=[]; coverage=[]; pin=[]
    for venue,syms in GROUPS.items():
        suffix,exchanges,currency,tz,*_=m.VENUES[venue]; zone=ZoneInfo(tz); cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue)
        for symbol in syms.split():
            ticker=symbol+suffix
            try:
                meta,d=m.daily(ticker,zone)
                assert meta['symbol']==ticker and meta['currency']==currency and meta['exchangeName'] in exchanges
                raw=m.chart(ticker,'60d','30m')
                now=datetime.now(timezone.utc).timestamp()
                one,a1=aggregate(raw,cal,zone,now,1); two,a2=aggregate(raw,cal,zone,now,2)
                coverage.append(dict(symbol=symbol,one=a1,two=a2))
                for j,x in enumerate(pinned):
                    if x['symbol']!=symbol or x['venue']!=venue: continue
                    cut=m.stamp(x['quote_at']).timestamp()
                    f=dict(close=x['fx_usd_per_eur'],ts=m.stamp(x['fx_bar_utc']).timestamp()) if x['fx_usd_per_eur'] else None
                    y=compare(x,[b for b in d if b['date']<x['session']],[b for b in one if b['end']<=cut],[b for b in two if b['end']<=cut],f,True)
                    assert y is not None
                    y['snapshot']='regression' if j==8 else 'run25'; pin.append(y)
                    print('V3_PINNED',json.dumps(y),flush=True)
                    if j==8:
                        assert y['target']==141.18 and y['variants']['A']['direct']['financial_pass']
                        print('NVDA_V2_REGRESSION_PASS')
                complete=[b for b in d if cal.is_session(b['date']) and cal.session_close(b['date']).timestamp()<=now]
                for i in range(max(65,len(complete)-30),len(complete)):
                    b=complete[i]; prior=complete[:i]; cut=cal.session_close(b['date']).timestamp()
                    r=recovery_map(complete[:i+1])
                    levels=[v for v in [r['first_friction_reference_usd'],*[z['low_usd'] for z in r['historical_overhead_pivot_zones']]] if v is not None and v>b['close']]
                    f=next((v for v in reversed(fxrows) if datetime.fromtimestamp(v['ts'],timezone.utc).date().isoformat()<b['date']),None) if currency=='USD' else None
                    if currency=='USD' and (not f or cut-f['ts']>5*86400): continue
                    x=dict(symbol=symbol,venue=venue,currency=currency,session=b['date'],price=b['close'],target=min(levels,default=None),invalidation=r['recent_10d_low_invalidation_reference_usd'],day_high=b['high'],day_low=b['low'],intraday_structure={'quality':False})
                    y=compare(x,prior,[v for v in one if v['end']<=cut],[v for v in two if v['end']<=cut],f)
                    records.append(y or dict(symbol=symbol,session=b['date'],status='NO_BASELINE_LEVELS',trade_ready=False))
            except Exception as e:
                errors.append(dict(symbol=symbol,error=str(e))); print('V3_ERROR',symbol,str(e),flush=True)
    counts={}
    for k in 'ABCD':
        counts[k]=dict(direct=sum(bool((r.get('variants',{}).get(k,{}).get('direct') or {}).get('financial_pass')) for r in records),limit=sum(bool((r.get('variants',{}).get(k,{}).get('limit') or {}).get('financial_pass')) for r in records))
    report=dict(pinned=pin,historical=records,coverage=coverage,errors=errors,counts=counts,trade_ready=False,broker_verified=False)
    Path('v3-report.json').write_text(json.dumps(report,indent=2,allow_nan=False))
    print('V3_SUMMARY',json.dumps(dict(counts=counts,rows=len(records),pinned=len(pin),coverage=coverage,errors=errors)),flush=True)
    assert len(pin)==9 and len(coverage)==24 and not errors and len(records)==720
    print('STRUCTURE_AND_ENTRY_SHADOW_V3_AUDIT_PASS')
if __name__=='__main__': main()
