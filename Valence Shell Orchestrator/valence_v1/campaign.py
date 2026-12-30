"""Operator CLI and bounded controller. Never executes target code or installs changes."""
import argparse,json,time,sqlite3,uuid
from pathlib import Path
from contextlib import closing
import engineering as e
from engineering import f,graph,HERE,BASE
from goal_engine import digest,sha

ROOT=HERE/"var/autonomy"
def coordinator(root):
    """Expose the existing reviewed capability registry with typed recipe arguments."""
    s=e.scheduler(root)
    s.scoped=True
    import table_steps
    table_steps.register(f.reg)
    schemas={"review.table_steps":{"table":list,"steps":list},
             "reasoning.exact":{"contract":str,"values":dict},
             "reasoning.trace":{"initial":list,"matrices":list},
             "experimenter.fresh_transfer":{"seed":int,"count":int},
             "experimenter.allocate":{"budget":int,"tasks":list},
             "researcher.discovery":{"completed":list}}
    for key in ("experimenter.buffer_reuse","coding.buffer_report","experimenter.reachability","coding.reachability_report"):
        schemas[key]={"source_id":str,"source_sha":str}
    def bind(adapter,params):
        def files(p):
            return [*adapter.pins(p),Path(__file__)]
        def execute(p,ctx):
            return {"receipt":f.reg.make_receipt(adapter,p,ctx["job"],ctx["step"],1,adapter.pins(p))}
        def verify(p,r,ctx):
            return f.reg.verify_receipt(adapter,p,r["receipt"],ctx["job"],ctx["step"],1,adapter.pins(p))
        return f.Action(params,{"receipt":dict},files,execute,verify)
    for name,params in schemas.items():
        if name in f.reg.REGISTRY:s.actions[name]=bind(f.reg.REGISTRY[name],params)
    import repository_flow
    repository_flow.register(s)
    import deliverables
    deliverables.register(s)
    import mission_actions,work_compiler
    mission_actions.register(s)
    import api_flow
    api_flow.register(s)
    import timing_review
    timing_review.register(s)
    with closing(s.connect()) as db:db.executescript(work_compiler.SCHEMA)
    import operations_actions
    operations_actions.register(s)
    # Public registry is deliberately restricted to source-only deterministic operations.
    available={"analysis.measure.v1","report.markdown.v1","reasoning.trace","experimenter.allocate","review.table_steps"}
    s.actions={name:action for name,action in s.actions.items() if name in available}
    return s

def publish(s,db,j):
    row,runs=s.read(db,j)
    plan=json.loads(row["plan"])
    pins=json.loads(row["pins"])
    trusted=False
    if row["state"] in ("review","approved_for_review_copy") and row["reason"] in ("release",""):
        try:
            _,out,_,_=s.audit(row,runs,True)
            trusted=len(out)==len(plan["tasks"]) and not any(r.get("accepted") is False for r in out.values())
        except Exception:pass
    files=f.boundary.destination(s.root,s.root/"artifacts"/j)
    if trusted:
        for item in files.iterdir() if files.exists() else ():
            f.boundary.destination(s.root,item)
            if item.is_file():pins[str(item)]=sha(item)
    with db:
        root=graph.record(db,"goal",plan["name"],dict(objective=plan["objective"],priority=row["priority"],job=j),
                          "requested",pins)
        chain={}
        for task in plan["tasks"]:
            k=task["id"]
            detail=task["params"]
            kind=task["capability"]
            parents=[root]+[chain[x] for x in task["depends"] if x in chain]
            if "revision" in detail and "name" in detail:
                parents.append(graph.record(db,"source",detail["name"],dict(revision=detail["revision"],sha=detail["sha"]),"pinned",pins))
            for r in runs:
                if r["step"]!=k:continue
                result=json.loads(r["output"] or "{}")
                if trusted and kind=="coding.api.v1" and r["state"]=="verified":
                    import api_flow
                    api_flow.retain(db,detail,result,j,pins)
                for note in result.get("notes",[]):
                    path=BASE/"Knowledge"/note["note"]
                    parents.append(graph.record(db,"finding",note["note"],note,"historical",{str(path):note["sha"]}))
                if "proposal" in result:
                    parents.append(graph.record(db,"hypothesis",kind,result["proposal"],"hypothesis",pins,parents))
                for a in result.get("attempts",[]):
                    if not a["report"]["accepted"]:
                        parents.append(graph.record(db,"failed approach",kind,a,"regressed",pins,parents))
                evidence=dict(job=j,seal=r["seal"],outcome=result.get("accepted"),reason=r["error"],
                              seconds=r["ended"]-r["started"] if r["ended"] else None)
                if "index" in result:
                    for path,names in result["index"]["symbols"].items():
                        parents.append(graph.record(db,"module",path,dict(symbols=names,revision=detail["revision"],
                            imports=[b for a,b in result["index"]["edges"] if a==path]),"indexed",pins,[root]))
                if "protocol" in result:
                    parents.append(graph.record(db,"hypothesis",kind,result["protocol"],"hypothesis",pins,parents))
                if "document" in result:evidence["document"]=digest(result["document"])
                if "calls" in result:evidence.update(calls=result["calls"],tokens=result["tokens"])
                if "times" in result:evidence.update(times=result["times"],reads=result["reads"])
                if "question" in result:evidence["question"]=result["question"]
                if "receipt" in result:evidence["artifact"]=result["receipt"]["result_hash"]
                status="verified" if trusted and r["state"]=="verified" else "regressed" if result.get("accepted") is False else "unverified"
                chain[k]=graph.record(db,"capability",kind,evidence,status,pins,parents)
        graph.record(db,"experiment",plan["name"],dict(job=j,state=row["state"],reason=row["reason"]),
                     "verified" if trusted else "unverified",pins,[root,*chain.values()])
    if plan.get('mission'):
        import work_compiler
        work_compiler.retain(s,db,j,trusted)
    return trusted

def shift(s,seconds=120,steps=40,idle=0):
    if not (0<seconds<=28800 and 1<=steps<=1000 and 0<=idle<=seconds):raise ValueError("Shift bounds")
    start=time.monotonic()
    waiting=0
    events=[]
    failures=0
    with closing(s.connect()) as db:
        graph.index(db)
        for _ in range(steps):
            if time.monotonic()-start>=seconds:break
            head=db.execute("select id from jobs where state='queued' and json_extract(plan,'$.operation_session') is null order by priority desc,created,id limit 1").fetchone()
            if not head:
                if not idle:break
                t=time.monotonic()
                time.sleep(max(0,min(idle,seconds-(t-start))))
                waiting+=time.monotonic()-t
                if not db.execute("select 1 from jobs where state='queued' and json_extract(plan,'$.operation_session') is null").fetchone():break
                continue
            j=head[0]
            action=s.tick(time.time()+seconds-(time.monotonic()-start))
            row,runs=s.read(db,j)
            events.append(dict(job=j,action=action,state=row["state"],at=time.time()))
            if row["state"] in ("held","review"):
                publish(s,db,j)
                failures=failures+1 if row["state"]=="held" else 0
            if action=="pressure" or failures>=2:break
        cost=db.execute("""select coalesce(sum(json_extract(output,'$.tokens')),0),
            coalesce(sum(json_array_length(output,'$.calls')),0) from runs where ended>=?""",
            (time.time()-(time.monotonic()-start),)).fetchone()
    report=dict(seconds=time.monotonic()-start,idle=waiting,events=events,tokens=cost[0],model_calls=cost[1],paid_calls=0)
    with (s.root/"shifts.jsonl").open("a") as file:file.write(json.dumps(report)+"\n")
    return report

def options(s,repo):
    items=e.discover(repo)
    with closing(s.connect()) as db:
        history={json.loads(p)["tasks"][1]["params"]["sha"] for p, in db.execute(
            "select plan from jobs where json_extract(plan,'$.name')='compiler-repair'")}
    return [(score,p) for score,p in items if p["sha"] not in history]

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=["research","performance","reuse","scan","shift","status"])
    ap.add_argument("--repo",type=Path)
    ap.add_argument("--seconds",type=int,default=120)
    ap.add_argument("--jobs",type=int,default=3,choices=range(1,21))
    args=ap.parse_args()
    s=coordinator(ROOT)
    if args.mode=="status":
        with closing(s.connect()) as db:
            for row in db.execute("select id,state,reason from jobs"):print(*row)
        return
    if args.mode=="scan":
        if not args.repo:ap.error("Specify an approved --repo")
        if not 1<=args.seconds<=28800:ap.error("Use a 1–28800 second budget")
        repo=args.repo.resolve(strict=True)
        if str(repo).startswith("\\\\"):ap.error("Local repository required")
        # A CLI argument grants this invocation only. A later operator needs
        # a current launcher grant to resume or stage the same evidence.
        ticket=None
        if str(repo) not in f.boundary.spaces(s.root).values():
            token=uuid.uuid4().hex
            ticket=f.boundary.destination(s.root,s.root/("scan-"+token+".json"))
            with ticket.open("x") as file:json.dump(dict(repo=str(repo),expires=time.time()+args.seconds),file)
        try:
            for score,p in options(s,repo)[:args.jobs]:
                plan=e.plan(p)
                if ticket:plan["scan_ticket"]=token
                print(p["name"],s.submit(plan,args.seconds,min(49,int(score)+1)))
            print(json.dumps(shift(s,args.seconds),indent=2))
        finally:
            if ticket:ticket.unlink(missing_ok=True)
        return
    elif args.mode!="shift":
        builder={"research":f.research,"performance":e.performance,"reuse":lambda:e.consume(s)}[args.mode]
        print(s.submit(builder(),args.seconds))
    print(json.dumps(shift(s,args.seconds),indent=2))

if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")
