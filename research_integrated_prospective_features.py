"""Common candidate features, computed solely from completed signal history."""
import math
import numpy as np
from research_integrated_prospective_model import levels

def features(stock,peers,market,fx):
    if not stock.index.equals(peers.index) or not stock.index.equals(market.index):raise ValueError("Unaligned inputs")
    if len(stock)<253 or peers.empty or not math.isfinite(fx) or fx<=0:raise ValueError("Insufficient history")
    c=stock.Close
    target,invalid=levels(stock)
    price=float(c.iloc[-1]);entry=price*1.001
    qty=math.floor(3490*fx/entry)
    gain=qty*(target*.999-entry)/fx-20
    risk=qty*(entry-invalid*.999)/fx+20
    if qty<1 or risk<=0:raise ValueError("Invalid economics")
    outcomes=[];terminal=[]
    for k in range(len(c)-16,max(-1,len(c)-253),-15):
        base=float(c.iloc[k]);path=c.iloc[k+1:k+16]
        if len(path)!=15 or base<=0 or not np.isfinite(path).all():continue
        ret=path.to_numpy()/base-1
        up=np.flatnonzero(ret>=target/price-1)
        down=np.flatnonzero(ret<=invalid/price-1)
        outcomes.append(int(len(up)>0 and (len(down)==0 or up[0]<down[0])))
        terminal.append(float(ret[-1]))
    if len(outcomes)<8:raise ValueError("Insufficient completed paths")
    peer5=float(peers.pct_change(5,fill_method=None).iloc[-1].median())
    relative=float(c.pct_change(5,fill_method=None).iloc[-1])-peer5
    sector=peer5-float(market.pct_change(5,fill_method=None).iloc[-1])
    probability=(sum(outcomes)+2)/(len(outcomes)+4)
    ev=qty*price*float(np.mean(terminal))/fx-20
    f=[gain/risk,probability,ev/3500,target/price-1,relative,sector]
    if not np.isfinite(f).all():raise ValueError("Nonfinite features")
    return dict(target=target,invalid=invalid,features=f,signal_gain=gain,signal_risk=risk,history_paths=len(outcomes))

def selftest():
    import pandas as pd
    idx=pd.date_range("2024-01-01",periods=300,freq="B")
    c=pd.Series(np.linspace(80,140,300),index=idx)
    stock=pd.DataFrame(dict(Close=c,High=c+1,Low=c-1))
    peers=pd.DataFrame(dict(P=c))
    a=features(stock,peers,c,1.)
    assert len(a["features"])==6 and a["history_paths"]>=8
    assert a["features"][-2:]==[0.,0.]
    print("COMMON_FEATURES_PASS")
if __name__=="__main__":selftest()
