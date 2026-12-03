"""Isolated paper portfolio core. No broker or order interfaces."""
import math,json
from pathlib import Path
from datetime import datetime
ROOT=Path("research/integrated-prospective")
def initial():
    return {"version":1,"portfolios":{k:{"cash":50000.,"positions":{},"closed":[],"decisions":[]} for k in ("A","B","C")},"D":[],"processed":[]}
def timestamp(s):
    t=datetime.fromisoformat(s)
    if t.tzinfo is None:raise ValueError("Timezone required")
    return t
def enter(state,policy,row):
    p=state["portfolios"][policy];s=row["symbol"]
    key=policy+":"+row["id"]
    if key in state["processed"]:return
    if not timestamp(row["signal_at"])<timestamp(row["review_at"])<timestamp(row["fill_at"]):raise ValueError("Noncausal quote sequence")
    if timestamp(row["signal_at"]).date().isoformat()<"2026-12-04":raise ValueError("Pretrial signal")
    entry,fx,target,invalid=map(float,(row["fill"],row["fx"],row["target"],row["invalid"]))
    review=float(row["review"])
    if not all(math.isfinite(x) and x>0 for x in (entry,fx,target,invalid,review)):raise ValueError("Invalid quote")
    review_fx=float(row.get('review_fx',fx))
    if not math.isfinite(review_fx) or review_fx<=0:raise ValueError('Invalid review FX')
    def economics(px,rate):
        px*=1.001
        q=math.floor(3490*rate/px)
        return q, q*(target*.999-px)/rate-20,q*(px-invalid*.999)/rate+20
    q,g,r=economics(entry,fx);qr,gr,rr=economics(review,review_fx)
    cost=q*entry*1.001/fx+10
    reason="ENTER"
    if min(q,qr)<1 or min(g,gr)<150 or min(r,rr)<=0 or g/r<2 or gr/rr<2 or min(entry,review)<=invalid:reason="FINANCIAL"
    elif s in p["positions"] or len(p["positions"])>=6 or cost>p["cash"]:reason="CAPACITY"
    horizon=15;dynamic=policy=="B"
    trained=row.get("training_cases",0)>=60 and row.get("analogues",0)==30
    if policy=="C" and trained:
        horizon=row["horizon"];dynamic=row["dynamic"]
        if horizon not in (5,10,15) or not isinstance(dynamic,bool):raise ValueError("Invalid model")
    p["decisions"].append({"id":row["id"],"symbol":s,"reason":reason,"horizon":horizon,"dynamic":dynamic,"fallback":policy=="C" and not trained})
    if reason=="ENTER":
        p["cash"]-=cost;p["positions"][s]={"id":row["id"],"qty":q,"cost":cost,"entry_at":row["fill_at"],"horizon":horizon,"dynamic":dynamic,"target":target,"invalid":invalid,"entry_price":entry,"entry_fx":fx,"entry_fee_eur":10,"exit_fee_eur":10,"slippage_fraction":0.001,"sector":row.get("sector"),"review_at":row["review_at"],"review_price":review,"signal_at":row["signal_at"]}
    if policy=="A" and reason=="FINANCIAL":state["D"].append({"id":row["id"],"symbol":s,"signal_at":row["signal_at"],"status":"WATCH_PENDING","target":target,"invalid":invalid,"sector":row.get("sector"),"rejected_at":row["fill_at"]})
    state["processed"].append(key)
def close(state,policy,s,quote):
    p=state["portfolios"][policy];pos=p["positions"][s]
    if timestamp(quote["at"])<=timestamp(pos["entry_at"]):raise ValueError("Noncausal exit")
    px,fx=float(quote["price"]),float(quote["fx"])
    if not all(math.isfinite(x) and x>0 for x in (px,fx)):raise ValueError("Invalid exit")
    value=pos["qty"]*px*.999/fx-10
    p["cash"]+=value;p["closed"].append(dict(pos,symbol=s,exit_at=quote["at"],net=value-pos["cost"]));del p["positions"][s]
def validate(state):
    for p in state["portfolios"].values():
        expected=50000+sum(x["net"] for x in p["closed"])-sum(x["cost"] for x in p["positions"].values())
        assert abs(expected-p["cash"])<1e-6 and p["cash"]>=0 and len(p["positions"])<=6
    assert len(state["processed"])==len(set(state["processed"]))
def selftest():
    s=initial()
    row=dict(id="test",symbol="TEST",signal_at="2026-12-04T16:00:00-05:00",review_at="2026-12-07T09:35:00-05:00",fill_at="2026-12-07T09:40:00-05:00",review=100,fill=100,fx=1,target=110,invalid=98)
    for k in ("A","B","C"):
        enter(s,k,row);enter(s,k,row)
        assert len(s["portfolios"][k]["positions"])==1
    validate(s);s=json.loads(json.dumps(s));validate(s)
    for k in ("A","B","C"):close(s,k,"TEST",dict(at="2026-12-08T16:00:00-05:00",price=105,fx=1))
    validate(s)
    assert all(len(p["closed"])==1 for p in s["portfolios"].values())
    print("SYNTHETIC_ACCOUNTING_PASS; LIVE_ACTIVATION_DISABLED")
if __name__=="__main__":selftest()
