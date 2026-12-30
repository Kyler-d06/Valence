"""Goal Engine: bounded dependency-driven local work; no deployment authority."""
from __future__ import annotations
import argparse, hashlib, json, pathlib, sqlite3, subprocess, sys, time, uuid
from contextlib import contextmanager
HERE=pathlib.Path(__file__).resolve().parent
BASE=HERE.parent
C=BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"
V=BASE/"Valence Shell Orchestrator"/"valence_v1"
L=BASE/"Laboratory"/"Small Model Laboratory"/"Research to Code"
sys.path[:0]=[str(C),str(V)]
import resources
import record_tool_v2 as coder
from coding import record_tools_v2 as typed
PORTFOLIO=L/"Verified Portfolio Release.json"
RUNTIME=HERE/"var"
CAP=4096
TERMINAL={"verified","failed","stale","interrupted"}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def digest(o):return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def atomic(p,o):
    tmp=p.with_name(p.name+"."+uuid.uuid4().hex+".tmp")
    tmp.write_text(json.dumps(o,indent=2,allow_nan=False),encoding="utf8");tmp.replace(p)
def inside(path,root):
    p=path.resolve()
    if not p.is_relative_to(root.resolve()):raise ValueError("Evidence outside allowed folder")
    return p
def portfolio_path(item):
    """Resolve legacy absolute release paths only against mirrored, hash-pinned local bytes."""
    parts=pathlib.Path(item["path"]).parts
    prefix=("Laboratory","Small Model Laboratory","Research to Code","results")
    offsets=[i for i in range(len(parts)) if parts[i:i+4]==prefix]
    if len(offsets)!=1 or ".." in parts:
        raise ValueError("Unrecognized portfolio path")
    path=inside(L.joinpath(*parts[offsets[0]+3:]),L/"results")
    if sha(path)!=item["sha"]:
        raise ValueError("Portfolio changed")
    return path

def check_bundle(b):
    if type(b)!=dict or set(b)!={"name","objective","max_calls","max_steps","tasks"}:raise ValueError("Invalid goal")
    if not all(type(b[k])==str and 1<=len(b[k])<=500 for k in ("name","objective")):raise ValueError("Goal needs name and objective")
    if type(b["max_calls"])!=int or not 0<=b["max_calls"]<=12 or type(b["max_steps"])!=int or not 1<=b["max_steps"]<=24:raise ValueError("Invalid budget")
    ts=b["tasks"]
    if type(ts)!=list or not 1<=len(ts)<=24 or len(ts)>b["max_steps"]:raise ValueError("Invalid task count")
    ids=set();contracts=set()
    for t in ts:
        if type(t)!=dict or set(t)!={"id","title","priority","depends","kind","contract"}:raise ValueError("Invalid milestone")
        i=t["id"]
        if type(i)!=str or not i.isascii() or not i.isidentifier() or i.startswith("_") or len(i)>50 or i in ids:raise ValueError("Duplicate or invalid milestone")
        ids.add(i)
        if type(t["title"])!=str or not 1<=len(t["title"])<=160 or type(t["priority"])!=int or not 1<=t["priority"]<=10:raise ValueError("Invalid title/priority")
        if type(t["depends"])!=list or any(type(x)!=str for x in t["depends"]) or len(set(t["depends"]))!=len(t["depends"]):raise ValueError("Invalid dependencies")
        if t["kind"]=="portfolio_audit":
            if t["contract"] is not None:raise ValueError("Audit takes no parameters")
            k="portfolio_audit"
        elif t["kind"]=="record_tool":
            typed.field_types(t["contract"]);k=digest({k:v for k,v in t["contract"].items() if k!="symbol"})
        else:raise ValueError("Unregistered capability")
        if k in contracts:raise ValueError("Duplicate work")
        contracts.add(k)
    if sum(t["kind"]=="record_tool" for t in ts)>b["max_calls"]:raise ValueError("Goal exceeds model-call budget")
    left={t["id"]:set(t["depends"]) for t in ts}
    if any(not v<=ids for v in left.values()):raise ValueError("Unknown dependency")
    done=set()
    while left:
        ready={k for k,v in left.items() if v<=done}
        if not ready:raise ValueError("Dependency cycle")
        for k in ready:del left[k]
        done|=ready
    return b
def audit_portfolio(expected):
    if sha(PORTFOLIO)!=expected:raise ValueError("Portfolio changed")
    data=read(PORTFOLIO)
    if not data:raise ValueError("Empty portfolio")
    for name,r in data.items():
        p=portfolio_path(r)
        if sha(p)!=r["sha"]:raise ValueError("Changed artifact: "+name)
    if sha(PORTFOLIO)!=expected:raise ValueError("Portfolio changed during audit")
    return {"count":len(data),"portfolio_sha":expected}
def pins():
    return {"engine":sha(HERE/"goal_engine.py"),"release":sha(C/"record-tools-release.json"),"portfolio":sha(PORTFOLIO)}
@contextmanager
def database(root):
    root.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(root/"goals.sqlite",timeout=5)
    db.row_factory=sqlite3.Row
    try:
        db.execute("pragma journal_mode=WAL");db.execute("pragma busy_timeout=5000")
        db.executescript("""create table if not exists goals(id text primary key, bundle text not null, pins text not null, created real not null, paused integer not null default 0);
        create table if not exists tasks(goal text, id text, state text not null, attempts integer not null default 0, calls integer not null default 0, tokens integer not null default 0, evidence text, reason text, primary key(goal,id));
        create table if not exists events(goal text, task text, at real, state text, reason text);""")
        yield db
    finally:db.close()
def set_state(db,g,i,state,reason="",evidence=None):
    db.execute("update tasks set state=?,reason=?,evidence=? where goal=? and id=?",(state,reason,json.dumps(evidence) if evidence else None,g,i))
    db.execute("insert into events values(?,?,?,?,?)",(g,i,time.time(),state,reason))
def submit(db,b):
    check_bundle(b);g=digest(b)[:20];p=pins()
    with db:
        old=db.execute("select bundle from goals where id=?",(g,)).fetchone()
        if old:
            if json.loads(old[0])!=b:raise ValueError("Goal collision")
            return g
        db.execute("insert into goals(id,bundle,pins,created) values(?,?,?,?)",(g,json.dumps(b),json.dumps(p),time.time()))
        db.executemany("insert into tasks(goal,id,state) values(?,?,'queued')",[(g,t["id"]) for t in b["tasks"]])
    return g
def inspect(db,g):
    x=db.execute("select * from goals where id=?",(g,)).fetchone()
    if x is None:raise ValueError("Unknown goal")
    return x,json.loads(x["bundle"]),{r["id"]:dict(r) for r in db.execute("select * from tasks where goal=?",(g,))}
def accepted(row,task,p):
    e=json.loads(row["evidence"])
    if task["kind"]=="portfolio_audit":
        return audit_portfolio(p["portfolio"])==e
    folder=inside(pathlib.Path(e["folder"]),C/"var")
    receipt=folder/"receipt.json"
    if sha(receipt)!=e["receipt_sha"]:return False
    r=read(receipt);artifact=inside(folder/r["artifact"],folder)
    return (r["state"]=="verified_review_only" and r["promoted"] is False
            and r["checks"]==r["passed"]==len(task["contract"]["public"]+task["contract"]["hidden"])
            and r["contract_sha"]==e["contract_sha"]==sha(folder/"contract.json")
            and read(folder/"contract.json")==task["contract"] and sha(artifact)==r["artifact_sha"]
            and r["model_calls"]==1 and all(sha(pathlib.Path(path))==h for path,h in r["source_hashes"].items()))
def reconcile(db,g):
    x,b,rows=inspect(db,g);p=json.loads(x["pins"]);mapping={t["id"]:t for t in b["tasks"]}
    with db:
        for i,r in rows.items():
            if r["state"]=="running":set_state(db,g,i,"interrupted","Previous run interrupted; no automatic replay")
            elif r["state"]=="verified":
                try:ok=p==pins() and accepted(r,mapping[i],p)
                except (OSError,ValueError,KeyError,TypeError):ok=False
                if not ok:set_state(db,g,i,"stale","Evidence or source changed")
        # Revoke verified descendants until all dependencies remain valid.
        while True:
            _,_,rows=inspect(db,g);bad=[i for i,r in rows.items() if r["state"]=="verified" and any(rows[d]["state"]!="verified" for d in mapping[i]["depends"])]
            if not bad:break
            for i in bad:set_state(db,g,i,"stale","Dependency evidence invalid")
    return inspect(db,g)
def pick(b,rows):
    ready=[t for t in b["tasks"] if rows[t["id"]]["state"]=="queued" and all(rows[d]["state"]=="verified" for d in t["depends"])]
    return min(ready,key=lambda t:(-t["priority"],t["id"])) if ready else None
def work(root,db,g):
    x,b,rows=reconcile(db,g);p=json.loads(x["pins"])
    if x["paused"]:return "paused"
    if p!=pins():return "held: goal sources changed; submit a reviewed new goal version"
    t=pick(b,rows)
    if not t:return "complete" if all(r["state"]=="verified" for r in rows.values()) else "held: no eligible milestones"
    i=t["id"];model=t["kind"]=="record_tool"
    if sum(r["attempts"] for r in rows.values())>=b["max_steps"] or (model and sum(r["calls"] for r in rows.values())>=b["max_calls"]):return "held: budget exhausted"
    if model:
        try:coder.release_gate();coder.guard()
        except (OSError,ValueError,sqlite3.Error,resources.Occupied,coder.models.ResourceWait) as exc:return "waiting: "+str(exc)
    with db:
        db.execute("update tasks set attempts=attempts+1,calls=calls+?,tokens=tokens+? where goal=? and id=?",(int(model),CAP if model else 0,g,i))
        set_state(db,g,i,"running")
    try:
        if not model:e=audit_portfolio(p["portfolio"])
        else:
            folder=root/"inputs";folder.mkdir(exist_ok=True)
            contract=folder/(g+"-"+i+".json")
            atomic(contract,t["contract"]);h=sha(contract)
            result=subprocess.run([sys.executable,"-B",str(C/"record_tool_v2.py"),str(contract),"--run"],cwd=C,capture_output=True,text=True,encoding="utf8",errors="replace",timeout=240)
            log=root/"logs";log.mkdir(exist_ok=True)
            (log/(g+"-"+i+".txt")).write_text(result.stdout+"\n"+result.stderr,encoding="utf8")
            lines=[line.removeprefix("Review files: ") for line in result.stdout.splitlines() if line.startswith("Review files: ")]
            if len(lines)!=1:raise ValueError("No unique runner receipt")
            run=inside(pathlib.Path(lines[0]),C/"var");r=read(run/"receipt.json")
            if r.get("contract_sha")!=h:raise ValueError("Wrong contract receipt")
            if type(r.get("tokens"))==int and 0<r["tokens"]<=CAP:
                with db:db.execute("update tasks set tokens=? where goal=? and id=?",(r["tokens"],g,i))
            if result.returncode or r.get("state")!="verified_review_only":raise ValueError(r.get("reason","Coding did not verify"))
            e={"folder":str(run),"receipt_sha":sha(run/"receipt.json"),"contract_sha":h}
        if p!=pins() or not accepted({"evidence":json.dumps(e)},t,p):raise ValueError("Evidence recheck failed")
        with db:set_state(db,g,i,"verified","All independent checks passed",e)
        return "verified: "+i
    except Exception as exc:
        with db:set_state(db,g,i,"failed",f"{type(exc).__name__}: {exc}")
        return "failed: "+i+": "+str(exc)
def report(root,db,g):
    x,b,rows=inspect(db,g)
    lines=[b["name"],b["objective"],"",f"Verified milestones: {sum(r['state']=='verified' for r in rows.values())}/{len(rows)}",f"Model calls reserved: {sum(r['calls'] for r in rows.values())}/{b['max_calls']}",f"Tokens charged (unknown usage reserved conservatively): {sum(r['tokens'] for r in rows.values())}", "Paused" if x["paused"] else "Ready for next pass",""]
    for t in b["tasks"]:
        r=rows[t["id"]];lines.append(f"{r['state'].upper()}: {t['title']}"+(f" ({r['reason']})" if r["reason"] else ""))
    nxt=pick(b,rows)
    lines+=["","Next: "+(nxt["title"] if nxt else "No eligible work"),"All output is review-only. No installation or promotion."]
    text="\n".join(lines);(root/"Latest Result.txt").write_text(text,encoding="utf8");return text
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state",type=pathlib.Path,default=RUNTIME)
    sub=ap.add_subparsers(dest="cmd",required=True)
    s=sub.add_parser("submit");s.add_argument("bundle",type=pathlib.Path)
    sub.add_parser("list")
    for cmd in ("status","run","pause","resume"):
        s=sub.add_parser(cmd);s.add_argument("id")
        if cmd=="run":s.add_argument("--steps",type=int,default=1,choices=range(1,25))
    args=ap.parse_args();root=args.state.resolve()
    try:
        root.mkdir(parents=True,exist_ok=True)
        with resources.reserve(root,"goal-engine","Goal Engine"),database(root) as db:
            if args.cmd=="submit":print(submit(db,read(args.bundle)))
            elif args.cmd=="list":
                for r in db.execute("select id,bundle from goals order by created"):print(r["id"],json.loads(r["bundle"])["name"])
            else:
                reconcile(db,args.id)
                if args.cmd in ("pause","resume"):
                    with db:db.execute("update goals set paused=? where id=?",(int(args.cmd=="pause"),args.id))
                if args.cmd=="run":
                    for _ in range(args.steps):
                        outcome=work(root,db,args.id);print(outcome,flush=True)
                        if not outcome.startswith("verified:"):break
                print(report(root,db,args.id))
    except resources.Occupied:print("Goal Engine busy; no duplicate run.")
if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")

