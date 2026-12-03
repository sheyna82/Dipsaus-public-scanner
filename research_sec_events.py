import os,json,time
from pathlib import Path
import requests
from research_sector_stock_observation import SAMPLE

def main():
    agent=os.environ.get("SEC_USER_AGENT","").strip()
    if not agent or "@" not in agent:
        raise RuntimeError("SEC_USER_AGENT must identify an actual contact")
    session=requests.Session()
    session.headers["User-Agent"]=agent
    def get(url):
        time.sleep(.25)
        r=session.get(url,timeout=30)
        r.raise_for_status()
        return r.json()
    mapping=get("https://www.sec.gov/files/company_tickers.json")
    ciks={x["ticker"]:str(x["cik_str"]).zfill(10) for x in mapping.values()}
    events=[]; errors=[]; coverage=[]
    for ticker in sorted(set(s for g in SAMPLE.values() for s in g)):
        cik=ciks.get(ticker)
        if not cik:
            errors.append([ticker,"no current ticker mapping"]);continue
        try:
            data=get("https://data.sec.gov/submissions/CIK"+cik+".json")
            recent=data["filings"]["recent"]
            batches=[recent]
            for f in data["filings"].get("files",[]):
                if f["filingTo"]>="2024-01-01" and f["filingFrom"]<"2026-12-03":
                    batches.append(get("https://data.sec.gov/submissions/"+f["name"]))
            count=0
            for b in batches:
                for i,form in enumerate(b["form"]):
                    date=b["filingDate"][i]
                    if not ("2024-01-01"<=date<"2026-12-03") or form!="8-K":continue
                    items=[x.strip() for x in b["items"][i].split(",")]
                    if not set(items)&{"1.01","2.02"}:continue
                    ts=b["acceptanceDateTime"][i]
                    if not ts:continue
                    events.append(dict(ticker=ticker,cik=cik,accepted=ts,filing_date=date,items=items,accession=b["accessionNumber"][i]))
                    count+=1
            coverage.append([ticker,count])
        except Exception as e:
            errors.append([ticker,str(e)])
            if isinstance(e,requests.HTTPError) and e.response.status_code in (403,429):break
    report=dict(events=events,coverage=coverage,errors=errors,scope="Current ticker mapping, SEC acceptance timestamp not first public release, 8-K items 1.01 and 2.02 only; no sentiment or surprise classification.")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/sec_events.json").write_text(json.dumps(report))
    print(json.dumps(dict(events=len(events),coverage=coverage,errors=errors)))
    if not events:raise RuntimeError("No SEC events retrieved")
if __name__=="__main__":main()
