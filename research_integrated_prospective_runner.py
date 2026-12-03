"""Paper runner. Explicit enable gate; never sends orders."""
import json,os,time
from datetime import datetime
from pathlib import Path
import yfinance as yf
from research_integrated_prospective_feed import session,quote,fx_quote,NY
from research_integrated_prospective_store import load,save
from research_integrated_prospective_cycle import register,observe,execute_exit
from research_integrated_prospective_discovery import discover
from research_integrated_prospective_monitor import monitor,held_sessions
from research_integrated_prospective_recovery import review,revalidate
from research_integrated_prospective_metrics import report
from research_sector_stock_observation import SAMPLE
TRAIN=Path("research/integrated-prospective/training/frozen-20261202.json")
def daily(symbol,sector,day):
    ss=[s for s in SAMPLE[sector] if s!=symbol]
    raw=yf.download([symbol]+ss+["EURUSD=X"],period="3mo",auto_adjust=False,progress=False)
    raw=raw.loc[raw.index.date<=day]
    stock=raw.xs(symbol,axis=1,level=1).dropna(subset=["Close","High","Low"])
    peers=raw.Close[ss].reindex(stock.index)
    fx=float(raw.Close["EURUSD=X"].iloc[-1])
    if stock.index[-1].date()!=day or raw.index[-1].date()!=day:raise ValueError("Stale daily data")
    return stock,peers,fx
def main():
    if os.environ.get("INTEGRATED_PAPER_ENABLED")!="1":
        now=datetime.now(NY);bounds=session(now)
        if bounds and bounds[0]<=now<bounds[1]:
            for symbol in ("SPY","MSFT"):
                print(json.dumps(dict(stock=quote(symbol),fx=fx_quote()),allow_nan=False))
        print("ACTIVATION_DISABLED");return
    now=datetime.now(NY);bounds=session(now)
    if str(now.date())<"2026-12-04" or not bounds:return
    state,head=load();labels=json.loads(TRAIN.read_text())["labels"]
    if len(labels)<60:raise ValueError("Training gate")
    errors=[]
    def attempt(tag,fn):
        try:return fn()
        except (ValueError,KeyError,IndexError) as e:errors.append(dict(tag=tag,error=str(e)))
    if bounds[0]<=now<bounds[1]:
        for key,c in list(state["pending"].items()):
            if held_sessions(c["signal_at"],now.isoformat())>2:
                state["observations"][key]=dict(c,status="EXPIRED");del state["pending"][key];continue
            def entry():
                q=quote(c["symbol"]);fx=fx_quote()
                observe(state,key,q,fx["rate"],labels)
            attempt(key,entry)
        if any(c.get("review_quote") for c in state["pending"].values()):
            save(state,expected_prev=head)
            state,head=load()
            time.sleep(180)
            for key,c in list(state["pending"].items()):
                if not c.get("review_quote"):continue
                def fill():
                    q=quote(c["symbol"]);fx=fx_quote()
                    observe(state,key,q,fx["rate"],labels)
                attempt(key+":fill",fill)
        for policy,p in state["portfolios"].items():
            for s,pos in list(p["positions"].items()):
                if "exit_signal" in pos:
                    attempt(policy+":"+s,lambda:execute_exit(state,policy,s,quote(s),fx_quote()["rate"]))
        for row in state["D"]:
            if row["status"]!="RECOVERY_WATCH":continue
            def recover():
                q=quote(row["symbol"])
                old=row.get("recovery_review")
                if old is None or (datetime.fromisoformat(q["observed_at"])-datetime.fromisoformat(old["observed_at"])).total_seconds()>900:
                    row["recovery_review"]=q;return
                revalidate(row,old,q,fx_quote()["rate"])
            attempt(row["id"],recover)
    elif now>=bounds[1]:
        day=str(now.date())
        if day not in state["sessions"]:
            d=discover()
            for c in d["candidates"]:register(state,c)
            state["sessions"][day]=dict(captured_at=d["captured_at"],candidates=len(d["candidates"]),blocked=d["blocked"])
        for policy,p in state["portfolios"].items():
            for s,pos in list(p["positions"].items()):
                def mark():
                    stock,peers,fx=daily(s,pos["sector"],now.date())
                    monitor(state,policy,s,stock,peers,datetime.now(NY).isoformat(),fx)
                attempt(policy+":"+s,mark)
        for row in state["D"]:
            if row["status"] in ("WATCH_PENDING","RECOVERY_WATCH"):
                attempt(row["id"],lambda:review(row,daily(row["symbol"],row["sector"],now.date())[0],datetime.now(NY).isoformat()))
    save(state,expected_prev=head)
    print(json.dumps(dict(metrics=report(state),errors=errors),allow_nan=False))
if __name__=="__main__":main()
