import json,math
from pathlib import Path
from collections import Counter,defaultdict
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
import exchange_calendars as xc
import research_cooperative_market_report as m
from research_structure_entry_v3 import GROUPS,financial
from us_recovery_map import recovery_map
SECTORS=dict.fromkeys('NVDA AMD AVGO ASML ASM IFX'.split(),'semiconductors')
for sector,names in {'software':'MSFT CRM SAP IBM','consumer':'AMZN AAPL DIS','communication':'META DTE','finance':'JPM ADYEN INGA ALV','industrial':'CAT SIE','energy':'XOM','health':'PHIA','materials':'BAS'}.items():
    SECTORS.update(dict.fromkeys(names.split(),sector))
def portfolio(records,priority,cap):
    cash=21000.; active=[]; accepted=[]; skipped=Counter()
    for r in sorted(records,key=lambda r:(r.get('fill_ts') or float('inf'),not r['generator'] if priority else False,-(r.get('recheck',{}).get('net_rr') or 0),r['symbol'])):
        if not r.get('fill_day'): skipped[r['outcome']]+=1; continue
        t=r['fill_ts']
        for a in active[:]:
            if a.get('exit_ts',float('inf'))<=t:
                cash+=3500+(a['net'] or 0); active.remove(a)
        if any(a['symbol']==r['symbol'] for a in active): skipped['duplicate']+=1; continue
        if cap and sum(SECTORS[a['symbol']]==SECTORS[r['symbol']] for a in active)>=2: skipped['sector_cap']+=1; continue
        if len(active)>=6 or cash<3500: skipped['capacity']+=1; continue
        cash-=3500; active.append(r); accepted.append(r)
    closed=[r for r in accepted if r['net'] is not None]
    net=sum(r['net'] for r in closed)
    return dict(signals=len(records),winrate=sum(r['net']>0 for r in closed)/len(closed) if closed else None,expectancy=net/len(closed) if closed else None,net_per_signal=net/len(records) if records else None,accepted=len(accepted),closed=sum(r['net'] is not None for r in accepted),net=sum(r['net'] or 0 for r in accepted),skipped=dict(skipped),trades=accepted)
def matrix(rr):
    return {f'P{i+1}':portfolio(rr,p,c) for i,(p,c) in enumerate([(False,False),(True,False),(False,True),(True,True)])}
def main():
    old=json.loads(Path('v4_1-input/v4_1-report.json').read_text())
    src=json.loads(Path('v3-input/v3-report.json').read_text())
    pinned=[r for r in old['records'] if r['variant']=='A-direct']
    assert len(pinned)==28
    result=dict(pinned=matrix(pinned),trade_ready=False,broker_verified=False)
    print('V5_PINNED',json.dumps({k:{a:b for a,b in v.items() if a!='trades'} for k,v in result['pinned'].items()}),flush=True)
    fx=m.chart('EURUSD=X','6mo','1d')
    now=datetime.now(timezone.utc).timestamp()
    records=[]; coverage=[]
    def fxd(day,c):
        return next((v for v in reversed(fx) if datetime.fromtimestamp(v['ts'],timezone.utc).date().isoformat()<day),None) if c=='USD' else None
    for venue,syms in GROUPS.items():
        suffix,exchanges,c,tz,*_=m.VENUES[venue]; zone=ZoneInfo(tz); cal=xc.get_calendar('XNYS' if venue=='XNAS' else venue)
        for symbol in syms.split():
            try:
                boundary=min(x['session'] for x in src['historical'] if x['symbol']==symbol)
                meta,d=m.daily(symbol+suffix,zone)
                assert meta['symbol']==symbol+suffix and meta['currency']==c
                daily={b['date']:b for b in d if cal.is_session(b['date']) and cal.session_close(b['date']).timestamp()<=now}
                res=m.get_json(m.CHART+m.urllib.parse.quote(symbol+suffix),{'range':'60d','interval':'30m','includePrePost':'false'})['chart']['result'][0]
                assert res['meta']['symbol']==symbol+suffix and res['meta']['currency']==c
                q=res['indicators']['quote'][0]; groups=defaultdict(list)
                for i,t in enumerate(res['timestamp']):
                    day=datetime.fromtimestamp(t,zone).date().isoformat()
                    v={k:q[k][i] for k in ('open','high','low','close','volume')}
                    if day in daily and all(isinstance(z,(int,float)) and math.isfinite(z) and z>=0 for z in v.values()) and v['low']<=min(v['open'],v['close'])<=max(v['open'],v['close'])<=v['high'] and cal.session_open(day).timestamp()<=t<cal.session_close(day).timestamp(): groups[day].append(dict(ts=t,day=day,**v))
                complete={day:sorted(g,key=lambda b:b['ts']) for day,g in groups.items() if sorted(b['ts'] for b in g)==list(range(int(cal.session_open(day).timestamp()),int(cal.session_close(day).timestamp()),1800))}
                wanted=[str(x.date()) for x in cal.sessions_in_range(min(daily),boundary) if str(x.date())<boundary][-30:]
                available=[day for day in wanted if day in complete]
                coverage.append(dict(symbol=symbol,venue=venue,wanted=len(wanted),available=len(available),missing=sorted(set(wanted)-set(available))))
                days=sorted(daily)
                for day in available:
                    i=days.index(day); prior=[daily[k] for k in days[:i]]
                    if len(prior)<65: continue
                    g=complete[day]; lo=float('inf'); hi=0; chosen=set()
                    for j,b in enumerate(g):
                        lo=min(lo,b['low']); hi=max(hi,b['high'])
                        p=b['close']; partial=dict(date=day,open=g[0]['open'],high=hi,low=lo,close=p,volume=sum(z['volume'] for z in g[:j+1]))
                        rm=recovery_map(prior+[partial])
                        levels=[v for v in [rm['first_friction_reference_usd'],*[z['low_usd'] for z in rm['historical_overhead_pivot_zones']]] if v is not None and v>p]
                        stop=rm['recent_10d_low_invalidation_reference_usd']
                        if not levels or not 0<stop<p: continue
                        f=fxd(day,c)
                        if c=='USD' and not f: continue
                        x=dict(symbol=symbol,venue=venue,currency=c,session=day,price=p,day_high=hi,day_low=lo,intraday_structure={'quality':False})
                        target=m.structural_shadow_v2(prior+[partial],p,min(levels),stop,c,f,x)['target']
                        a=financial(x,p,target,stop,f)
                        if not a['financial_pass']: continue
                        for mode in (['intraday','EOD'] if j==len(g)-1 else ['intraday']):
                            if mode in chosen: continue
                            chosen.add(mode)
                            s=dict(symbol=symbol,session=day,mode=mode,signal_ts=b['ts']+1800,entry=p,stop=stop,target=target,generator=lo/prior[-1]['close']-1<=-.01 and p/lo-1>=.008,trade_ready=False,broker_verified=False,fill_day=None,net=None,outcome='PENDING')
                            future=[]
                            if j+1<len(g): future+=g[j+1:]
                            for k in days[i+1:i+16]:
                                if k not in complete: break
                                future+=complete[k]
                            if future:
                                e=future[0]; ef=fxd(e['day'],c); ep=e['open']
                                a=financial(x,ep,target,stop,ef) if stop<ep<target and (c!='USD' or ef) else dict(financial_pass=False)
                                s['recheck']=a
                                if not a['financial_pass']: s['outcome']='SKIPPED_RECHECK_FAIL'
                                else:
                                    s.update(fill_day=e['day'],fill_ts=e['ts'],outcome='OPEN_CENSORED')
                                    qty=a['quantity']; fee=2 if c=='USD' else 3.9
                                    def cash(p,day,buy):
                                        sign=1 if buy else -1
                                        rate=1/fxd(day,c)['close'] if c=='USD' else 1
                                        return qty*p*rate*(1+sign*.001)*(1+sign*(.0025 if c=='USD' else 0))+sign*fee
                                    cost=cash(ep,e['day'],True)
                                    for z in future:
                                        age=days.index(z['day'])-days.index(e['day'])
                                        if age>=15: break
                                        loss=z['low']<=stop; win=z['high']>=target
                                        if z['open']<=stop or z['open']>=target:
                                            loss=z['open']<=stop; win=not loss
                                        timeout=age==14 and z['ts']==complete[z['day']][-1]['ts']
                                        if loss or win or timeout:
                                            exitp=min(z['open'],stop) if loss else max(z['open'],target) if win else z['close']
                                            s.update(outcome='LOSS' if loss else 'WIN' if win else 'TIMEOUT',exit_ts=z['ts']+1800,net=cash(exitp,z['day'],False)-cost); break
                            records.append(s)
            except Exception as exc:
                import traceback
                traceback.print_exc()
                coverage.append(dict(symbol=symbol,venue=venue,available=0,error=str(exc)))
    result.update(coverage=coverage,records=records,independent={mode:matrix([r for r in records if r['mode']==mode]) for mode in ('EOD','intraday')})
    Path('v5-report.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print('V5_COVERAGE',json.dumps(coverage),flush=True)
    print('V5_INDEPENDENT',json.dumps({mode:{k:{a:b for a,b in v.items() if a!='trades'} for k,v in z.items()} for mode,z in result['independent'].items()}),flush=True)
    assert len({c['symbol'] for c in coverage})==24 and all(not r['trade_ready'] for r in records)
    if all(c['available']==30 and 'error' not in c for c in coverage): print('A_DIRECT_V5_AUDIT_PASS')
    else: print('A_DIRECT_V5_PARTIAL_HISTORY_NOT_VALIDATED')
if __name__=='__main__': main()
