import json
from pathlib import Path
ROOT=Path("research/sector-flow")
def summarize(p):
    marks=p["equity_marks"]; closed=p["closed"]
    equity=marks[-1]["equity"] if marks else 50000
    peak=50000; dd=0
    for m in marks:
        peak=max(peak,m["equity"]); dd=max(dd,1-m["equity"]/peak)
    capital_days=sum(m["capital"] for m in marks)
    realized=sum(a["net_pnl"] for a in closed)
    shadow=p.get("correlation_counterfactuals",[])
    outcomes=[a["net_pnl"] for a in shadow if a["status"]=="CLOSED"]
    counterfactual=dict(completed=len(outcomes),pending=sum(a["status"]=="OPEN" for a in shadow),missed_gains_eur=sum(max(0,x) for x in outcomes),avoided_losses_eur=sum(max(0,-x) for x in outcomes),positive=sum(x>0 for x in outcomes),negative=sum(x<0 for x in outcomes),flat=sum(x==0 for x in outcomes),independent_not_portfolio=True)
    return dict(correlation_counterfactual=counterfactual,equity_eur=equity,total_pnl_eur=equity-50000,realized_pnl_eur=realized,unrealized_pnl_eur=equity-50000-realized,max_drawdown_pct=100*dd,completed_trades=len(closed),open_positions=len(p["positions"]),win_rate=sum(a["net_pnl"]>0 for a in closed)/len(closed) if closed else None,capital_days_eur=capital_days,pnl_per_1000_eur_day=1000*(equity-50000)/capital_days if capital_days else None,correlation_rejections=sum(d["decision"]=="CORRELATION" for d in p["decisions"]),missing_correlation=sum(d["decision"]=="CORRELATION_UNAVAILABLE" for d in p["decisions"]),sessions=len(marks),missing_signal_sessions=sum(not m["signal_available"] for m in marks))
def main():
    ledger=json.loads((ROOT/"prospective-ledger.json").read_text())
    report=dict(last_processed_session=ledger["last_processed_session"],portfolios={k:summarize(v) for k,v in ledger["portfolios"].items()})
    (ROOT/"prospective-metrics.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report))
if __name__=="__main__": main()
