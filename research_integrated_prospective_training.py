"""Historical labels; daily-open proxies, never prospective fills."""
import math
import numpy as np
import pandas as pd
from research_integrated_prospective_model import relative_structure

def label(candidate,stock,peers,fx,calendar):
    i=int(candidate["index"]);entry_day=i+1
    # All policies share maturity after the latest possible next-open exit.
    maturity=entry_day+15
    if maturity>=len(stock):return None
    if not stock.index.equals(peers.index) or not stock.index.equals(fx.index):raise ValueError("Unaligned history")
    if not stock.index.equals(calendar.index):raise ValueError("Unaligned calendar")
    entry=float(stock.Open.iloc[entry_day])*1.001
    rate=float(fx.iloc[i])
    target=float(candidate["target"]);invalid=float(candidate["invalid"])
    if not np.isfinite([entry,rate,target,invalid]).all() or min(entry,rate,target,invalid)<=0:return None
    qty=math.floor(3490*rate/entry)
    gain=qty*(target*.999-entry)/rate-20
    risk=qty*(entry-invalid*.999)/rate+20
    if qty<1 or entry<=invalid or gain<150 or risk<=0 or gain/risk<2:return None
    vals=[]
    for horizon in (5,10,15):
        for dynamic in (False,True):
            ex=entry_day+horizon
            if dynamic:
                for k in range(entry_day+1,ex-1):
                    if relative_structure(stock.iloc[:k+1],peers.iloc[:k+1]):
                        ex=k+1;break
            px=float(stock.Open.iloc[ex]);fr=float(fx.iloc[ex-1])
            if not np.isfinite([px,fr]).all() or min(px,fr)<=0:return None
            vals.append(qty*(px*.999/fr-entry/rate)-20)
    return dict(id=candidate["id"],features=candidate["features"],outcomes=vals,matured_at=calendar.market_close.iloc[maturity].isoformat(),source="historical daily open proxy; prior close FX; not broker execution")

def selftest():
    idx=pd.date_range("2025-01-01",periods=40,freq="B")
    stock=pd.DataFrame(dict(Open=100.,Close=100.,Low=99.,High=101.),index=idx)
    peers=pd.DataFrame(dict(PEER=100.),index=idx)
    fx=pd.Series(1.,index=idx)
    cal=pd.DataFrame(dict(market_close=idx.tz_localize("UTC")+pd.Timedelta(hours=21)),index=idx)
    c=dict(index=10,id="test",target=110,invalid=98,features=[0]*6)
    row=label(c,stock,peers,fx,cal)
    assert row and len(row["outcomes"])==6 and row["matured_at"]==cal.market_close.iloc[26].isoformat()
    assert label(dict(c,index=30),stock,peers,fx,cal) is None
    assert label(dict(c,target=101),stock,peers,fx,cal) is None
    print("MATURED_TRAINING_LABEL_PASS")
if __name__=="__main__":selftest()
