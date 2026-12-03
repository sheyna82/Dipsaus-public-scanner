"""Isolated append-only snapshots. Git persistence is handled by the runner."""
import hashlib,json,os,tempfile
from pathlib import Path
from research_integrated_prospective_ledger import initial,validate
ROOT=Path("research/integrated-prospective/state")
def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def load(root=ROOT):
    prev=None; state=initial(); state.update(pending={},observations={},sessions={})
    for i,p in enumerate(sorted(root.glob("*.json")),1):
        row=json.loads(p.read_text())
        if p.name!=f"{i:09d}.json" or row["seq"]!=i or row["prev"]!=prev:raise ValueError("Broken snapshot chain")
        h=row.pop("hash")
        if digest(row)!=h:raise ValueError("Snapshot checksum mismatch")
        state=row["state"];validate(state);prev=h
    return state,prev
def save(state,root=ROOT,expected_prev=None):
    validate(state)
    old,prev=load(root)
    if prev!=expected_prev:raise ValueError("Concurrent state change")
    if canonical(old)==canonical(state):return prev
    root.mkdir(parents=True,exist_ok=True)
    seq=len(list(root.glob("*.json")))+1
    row=dict(seq=seq,prev=prev,state=state)
    row["hash"]=digest(row)
    fd,tmp=tempfile.mkstemp(dir=root,suffix=".tmp")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(canonical(row));f.flush();os.fsync(f.fileno())
        os.link(tmp,root/f"{seq:09d}.json")
    finally:os.unlink(tmp)
    return row["hash"]
def selftest():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);s,h=load(root)
        s["pending"]["x"]={"symbol":"TEST"}
        h=save(s,root,h)
        restored,head=load(root)
        assert restored==s and head==h
        assert save(s,root,h)==h and len(list(root.glob("*.json")))==1
        try:save(s,root,None)
        except ValueError:pass
        else:raise AssertionError("Stale writer accepted")
        p=next(root.glob("*.json"));p.write_text(p.read_text().replace("TEST","FAKE"))
        try:load(root)
        except ValueError:pass
        else:raise AssertionError("Tampering not detected")
    print("PERSISTENCE_RESTART_PASS")
if __name__=="__main__":selftest()
