"""Frozen integrated trial model; no order interfaces."""
import numpy as np
import pandas as pd

def levels(bars):
    """Completed daily OHLC bars only, ending at signal session."""
    c=bars.Close
    tr=pd.concat([bars.High-bars.Low,(bars.High-c.shift()).abs(),(bars.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=float(tr.rolling(20).mean().shift(1).iloc[-1])
    target=float(c.iloc[-1]*(1+c.tail(253).pct_change(15,fill_method=None).dropna().quantile(.8)))
    invalid=float(c.iloc[-1]-atr)
    if len(c)<253 or not np.isfinite([target,invalid]).all() or not 0<invalid<c.iloc[-1]<target:
        raise ValueError("Insufficient or invalid historical levels")
    return target,invalid

def select(features, labels, signal_at):
    """Labels carry explicit common maturity timestamp and six net outcomes."""
    now=pd.Timestamp(signal_at)
    if now.tzinfo is None: raise ValueError("Timezone required")
    train=[x for x in labels if pd.Timestamp(x["matured_at"])<now]
    fallback=dict(training_cases=len(train),analogues=0,horizon=15,dynamic=False)
    if len(train)<60:return fallback
    X=np.asarray([x["features"] for x in train],float)
    Y=np.asarray([x["outcomes"] for x in train],float)
    f=np.asarray(features,float)
    if X.shape!=(len(train),6) or Y.shape!=(len(train),6) or f.shape!=(6,) or not np.isfinite(X).all() or not np.isfinite(Y).all() or not np.isfinite(f).all():return fallback
    sd=X.std(axis=0);sd[sd<1e-8]=1
    near=np.argsort(np.sum(((X-f)/sd)**2,axis=1),kind="stable")[:30]
    pred=(Y[near].sum(axis=0)+20*Y.mean(axis=0))/50
    choice=int(np.argmax(pred))
    return dict(training_cases=len(train),analogues=30,horizon=(5,10,15)[choice//2],dynamic=bool(choice%2),predicted_net=pred.tolist(),analogue_ids=[train[i]["id"] for i in near])

def relative_structure(stock, peers):
    """Aligned completed daily bars; peer close columns exclude stock."""
    if len(stock)<8 or peers.empty or not stock.index.equals(peers.index):raise ValueError("Missing aligned peer history")
    rel=stock.Close.pct_change(5,fill_method=None)-peers.pct_change(5,fill_method=None).median(axis=1)
    if not np.isfinite(rel.iloc[-2:]).all():raise ValueError("Missing relative data")
    return bool((rel.iloc[-2:]<-.01).all() and stock.Close.iloc[-1]<stock.Low.iloc[-6:-1].min() and stock.Close.iloc[-2]<stock.Close.iloc[-3])

def selftest():
    rows=[dict(id=str(i),matured_at="2026-12-01T21:00:00Z",features=[i]*6,outcomes=[0,1,2,3,4,5]) for i in range(60)]
    assert select([0]*6,rows[:59],"2026-12-03T21:00:00Z")["analogues"]==0
    assert select([0]*6,rows,"2026-12-03T21:00:00Z")["dynamic"]
    assert select([0]*6,rows,"2026-12-01T21:00:00Z")["training_cases"]==0
    print("MODEL_PRIMITIVES_PASS")
if __name__=="__main__":selftest()
