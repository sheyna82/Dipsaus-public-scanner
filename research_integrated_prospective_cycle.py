"""Lifecycle orchestration primitives; activation remains disabled."""
from datetime import datetime,timedelta
from research_integrated_prospective_ledger import enter,close,validate
from research_integrated_prospective_feed import pair
from research_integrated_prospective_store import load,save
from research_integrated_prospective_model import select
def register(state,candidate):
    key=candidate["id"]
    if key in state["pending"] or key in state["observations"]:return False
    if datetime.fromisoformat(candidate["signal_at"]).date().isoformat()<"2026-12-04":raise ValueError("Pretrial candidate")
    state["pending"][key]=dict(candidate,review_quote=None)
    return True
def observe(state,key,quote,fx,labels):
    c=state["pending"][key]
    if quote["symbol"]!=c["symbol"]:raise ValueError("Symbol mismatch")
    if datetime.fromisoformat(quote["bar_start"])<=datetime.fromisoformat(c["signal_at"]):raise ValueError("Pre-signal bar")
    if c["review_quote"] is None:
        c["review_quote"]=quote
        c["review_fx"]=fx
        return "REVIEW_CAPTURED"
    try: quotes=pair(c["review_quote"],quote)
    except ValueError:
        if datetime.fromisoformat(quote["observed_at"])-datetime.fromisoformat(c["review_quote"]["observed_at"])>timedelta(minutes=15):
            c["review_quote"]=quote;c["review_fx"]=fx
            return "REVIEW_REFRESHED"
        return "PAIR_BLOCKED"
    model=select(c["features"],labels,c["signal_at"])
    row=dict(c,**quotes,fx=fx,**model)
    for policy in ("A","B","C"):enter(state,policy,row)
    state["observations"][key]=row
    del state["pending"][key]
    validate(state)
    return "DECIDED"
def exit_signal(state,policy,symbol,at,reason):
    p=state["portfolios"][policy]["positions"][symbol]
    if datetime.fromisoformat(at)<=datetime.fromisoformat(p["entry_at"]):raise ValueError("Pre-entry exit signal")
    if "exit_signal" not in p:p["exit_signal"]=dict(at=at,reason=reason)
def execute_exit(state,policy,symbol,quote,fx):
    p=state["portfolios"][policy]["positions"][symbol]
    if quote["symbol"]!=symbol or datetime.fromisoformat(quote["bar_start"])<=datetime.fromisoformat(p["exit_signal"]["at"]):raise ValueError("Noncausal exit quote")
    close(state,policy,symbol,dict(at=quote["observed_at"],price=quote["price"],fx=fx))
    state["portfolios"][policy]["closed"][-1]["exit_quote"]=quote
    validate(state)
def selftest():
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);s,h=load(root)
        c=dict(id="x",symbol="TEST",signal_at="2026-12-04T16:30:00-05:00",target=110,invalid=98,features=[0]*6)
        assert register(s,c) and not register(s,c)
        a=dict(symbol="TEST",price=100,bar_start="2026-12-07T09:35:00-05:00",bar_end="2026-12-07T09:36:00-05:00",observed_at="2026-12-07T09:36:10-05:00")
        assert observe(s,"x",a,1,[])=="REVIEW_CAPTURED"
        h=save(s,root,h);s,h=load(root)
        b=dict(a,bar_start="2026-12-07T09:37:00-05:00",bar_end="2026-12-07T09:38:00-05:00",observed_at="2026-12-07T09:38:10-05:00")
        assert observe(s,"x",b,1,[])=="DECIDED"
        assert not register(s,c)
        for k in ("A","B","C"):
            exit_signal(s,k,"TEST","2026-12-08T16:30:00-05:00","TEST")
            q=dict(b,price=105,bar_start="2026-12-09T09:35:00-05:00",observed_at="2026-12-09T09:36:10-05:00")
            execute_exit(s,k,"TEST",q,1)
        h=save(s,root,h);assert load(root)[0]==s
    print("INTEGRATED_LIFECYCLE_SYNTHETIC_PASS")
if __name__=="__main__":selftest()
