"""Valence durable DAG scheduler. Only trusted process code constructs adapters."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from graphlib import TopologicalSorter
from pathlib import Path
from contextlib import closing
import sqlite3, time, json, re
import capacity as compute
import evidence_graph as graph
import boundary
import resources, goal_engine as goals
from goal_engine import sha, digest
from capability_goal import reg, recipe

@dataclass(frozen=True)
class Action:
    inputs: dict
    outputs: dict
    files: object
    execute: object
    verify: object

def typed(values, spec):
    if type(values)!=dict or set(values)!=set(spec) or any(type(values[k])!=v for k,v in spec.items()):
        raise ValueError("Contract mismatch")

def reviewed(c):
    def run(p,ctx):
        return {"receipt":reg.make_receipt(c,{},ctx["job"],ctx["step"],1,c.pins({}))}
    def check(p,r,ctx):
        return reg.verify_receipt(c,{},r["receipt"],ctx["job"],ctx["step"],1,c.pins({}))
    return Action({},{"receipt":dict},lambda p:c.pins({}).keys(),run,check)

def catalog():
    return {}  # Historical no-argument actions are not in this source distribution.

def step(name,action,depends=(),params=None,priority=5,**options):
    return dict(id=name,capability=action,depends=list(depends),params=params or {},priority=priority,**options)

def research():
    return dict(version=1,**recipe("research-progress"))

SCHEMA="""
create table if not exists jobs(id primary key, plan, pins, priority, deadline, state, reason, revision, created);
create table if not exists runs(job, step, number, state, started, ended, input, output, seal, error, meters,
    primary key(job,step,number));
create table if not exists decisions(job, step, seal, decision, at, primary key(job,step));
"""
def enforce(plan,seconds,priority):
    # Legacy internal recipes use the v1 DAG contract. Interactive plans add
    # the sealed intent, execution ceilings and review-only grant.
    adaptive_job=any(t["capability"]=="coding.adaptive.v1" for t in plan["tasks"])
    if adaptive_job:
        import adaptive
        adaptive.enforce(plan)
    if "contract" not in plan:return
    work=plan["contract"]
    budget=work["budget"]
    model=plan.get("model","CPU")
    if (work["version"]!="work/1" or work["intent"]["version"]!="intent/1"
        or work["intent"]["authorization"] is not False or not work["requirements"]
        or work["grant"]!=dict(mode="review_copy",external=False,live_writes=False)
        or budget["seconds"]!=seconds or budget["priority"]!=priority
        or work["request"]["model"]!=model or work["recovery"]["interrupt_limit"]!=2):
        raise ValueError("Execution contract mismatch")
    tasks=[t for t in plan["tasks"] if t["capability"] in ("coding.repository.v1","coding.adaptive.v1")]
    calls=0
    for t in tasks:
        if t["params"]["model"]!=model or t.get("repeat",1)!=1 or t.get("retry",0):
            raise ValueError("Unexpected model or repetition")
        if model!="CPU":calls+=len(t["params"]["specs"])*2
    if adaptive_job:
        pin,ram,vram=adaptive.policy(model)
        if (work["request"]["pin"],budget["ram_free_mib"],budget["vram_free_mib"])!=(pin,ram,vram):
            raise ValueError("Adaptive pin or floor mismatch")
    if (not 0<=calls<=8 or budget["calls"]!=calls or budget["tokens"]!=4096*calls
        or (not adaptive_job and model!="CPU" and (not calls or work["request"]["pin"]!=compute.inventory()[model]["pin"]
            or budget["ram_free_mib"]!=7400 or budget["vram_free_mib"]!=7000))):
        raise ValueError("Invalid inference contract")

def validate(plan,actions):
    if plan["version"]!=1 or not 1<=len(plan["tasks"])<=48:raise ValueError("Graph bounds")
    dag={}
    for t in plan["tasks"]:
        name=t["id"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,64}",name) or name in dag:raise ValueError("Step id")
        dag[name]=t["depends"]
        a=actions[t["capability"]]
        typed(t["params"],a.inputs)
        for k,lo,hi in (("priority",0,100),("repeat",1,8),("retry",0,3)):
            n=t.get(k,lo)
            if type(n)!=int or not lo<=n<=hi:raise ValueError("Bad bounds")
    if set(TopologicalSorter(dag).static_order())!=dag.keys():raise ValueError("Missing dependency")
    for t in plan["tasks"]:
        if "when" in t:
            dep,field,value=t["when"]
            if dep not in t["depends"]:raise ValueError("Unknown condition")
            source=next(x for x in plan["tasks"] if x["id"]==dep)
            if actions[source["capability"]].outputs.get(field)!=type(value):raise ValueError("Condition type")

class Scheduler:
    def __init__(self,root,actions=None):
        self.root=Path(root).resolve()
        self.root.mkdir(exist_ok=True,parents=True)
        self.child=False
        self.scoped=False
        self.managed=actions is None
        self.actions=catalog() if actions is None else actions
        with closing(self.connect()) as db:db.executescript(SCHEMA+graph.SCHEMA)
        with closing(self.connect()) as db:
            self.inspection=bool(db.execute("select 1 from sqlite_master where type='table' and name='inspection_only'").fetchone())

    def connect(self):
        db=sqlite3.connect(self.root/"work.sqlite",timeout=10)
        db.row_factory=sqlite3.Row
        return db

    def pins(self,plan):
        paths={Path(p) for t in plan["tasks"] for p in self.actions[t["capability"]].files(t["params"])}
        paths.update(Path(m.__file__) for m in (compute,goals,resources,graph))
        paths.add(Path(__file__))
        if self.managed:paths.add(Path(boundary.__file__))
        return {str(p.resolve()):sha(p) for p in paths}

    def submit(self,plan,seconds=300,priority=5):
        if self.inspection:raise ValueError("Inspection only")
        if any(t["capability"].endswith(".records.v1") for t in plan["tasks"]) and (
                not self.scoped or "mission" not in plan or "contract" not in plan):
            raise ValueError("Record changes require a scoped mission and reviewed contract")
        if any(t["capability"]=="coding.adaptive.v1" for t in plan["tasks"]) and not self.scoped:
            raise ValueError("Adaptive repair requires a scoped workspace")
        if any(t["capability"].startswith("ops.") for t in plan["tasks"]):
            import operations
            operations.validate_plan(plan)
            if not self.scoped:raise PermissionError("Scoped mission required")
        validate(plan,self.actions)
        enforce(plan,seconds,priority)
        if "mission" in plan:
            import work_compiler
            work_compiler.verify(self,plan)
        if type(seconds)!=int or not 1<=seconds<=28800 or type(priority)!=int or not 0<=priority<=100:
            raise ValueError("Invalid budget")
        if self.scoped:boundary.authorize(self.root,plan)
        pins=self.pins(plan)
        j=digest([plan,pins])
        with closing(self.connect()) as db,db:
            db.execute("begin immediate")
            if db.execute("select count(*) from jobs where state in ('queued','pressure','paused')").fetchone()[0]>=64 and not db.execute("select 1 from jobs where id=?",(j,)).fetchone():
                raise ValueError("Queue full")
            if "mission" in plan:
                m=plan["mission"]
                old=db.execute("select job from portfolio where id=?",(digest(m),)).fetchone()
                if old:return old[0]
                db.execute("insert into portfolio values(?,?,?,?,?,?,?,?,?)",
                    (digest(m),j,plan["objective"],time.time(),len(m["artifacts"]),1,seconds,json.dumps(m["requirements"]),m["scope"]))
            db.execute("insert or ignore into jobs values(?,?,?,?,?,'queued','',1,?)",
                       (j,json.dumps(plan),json.dumps(pins),priority,time.time()+seconds,time.time()))
        return j

    def read(self,db,j):
        row=db.execute("select * from jobs where id=?",(j,)).fetchone()
        if not row:raise ValueError("No job")
        return dict(row),[dict(r) for r in db.execute("select * from runs where job=? order by rowid",(j,))]

    def state(self,db,j,state,reason=""):
        db.execute("update jobs set state=?,reason=?,revision=revision+1 where id=?",(state,reason,j))

    def context(self,j,t,outputs,n):
        return dict(root=self.root,job=j,step=t["id"],round=n,
                    parents={d:outputs[d] for d in t["depends"]})

    def audit(self,row,runs,deep=False,deadline=None):
        plan=json.loads(row["plan"])
        validate(plan,self.actions)
        if "mission" in plan:
            import work_compiler
            work_compiler.verify(self,plan)
        if any(t["capability"]=="coding.adaptive.v1" for t in plan["tasks"]) and (
                not self.scoped or "contract" not in plan):
            raise ValueError("Adaptive repair requires a scoped contract")
        if "contract" in plan:
            enforce(plan,plan["contract"]["budget"]["seconds"],row["priority"])
            if row["deadline"]-row["created"]>plan["contract"]["budget"]["seconds"]+.001:
                raise ValueError("Execution deadline extended")
        if self.scoped:boundary.authorize(self.root,plan)
        if digest([plan,json.loads(row["pins"])])!=row["id"] or digest([plan,self.pins(plan)])!=row["id"]:
            raise ValueError("Source drift")
        if deep and self.managed and not self.child:
            boundary.invoke(self,row["id"],"",deadline or time.time()+60,"audit")
            deep=False
        out={};counts={};seals={}
        for r in runs:
            if r["state"] not in ("verified","skipped"):continue
            name=r["step"]
            t=next(x for x in plan["tasks"] if x["id"]==name)
            ctx=self.context(row["id"],t,out,counts.get(name,0))
            data=json.loads(r["output"])
            expected=digest([row["id"],t,ctx["parents"],ctx["round"]])
            if expected!=r["input"] or digest([expected,r["state"],data])!=r["seal"]:
                raise ValueError("Broken evidence chain")
            skip=self.skip(t,ctx)
            if skip!=(r["state"]=="skipped") or name in out:raise ValueError("Invalid branch")
            if not skip:
                if "contract" in plan and "calls" in data:
                    budget=plan["contract"]["budget"]
                    if len(data["calls"])>budget["calls"] or data.get("tokens",0)>budget["tokens"]:
                        raise ValueError("Inference budget exceeded")
                a=self.actions[t["capability"]]
                typed(data,a.outputs)
                if deep and a.verify(t["params"],data,ctx) is not True:raise ValueError("Replay failed")
            counts[name]=ctx["round"]+1
            if skip or counts[name]==t.get("repeat",1):
                out[name]=data
                seals[name]=r["seal"]
        return plan,out,counts,seals

    @staticmethod
    def skip(t,ctx):
        if "when" not in t:return False
        d,k,v=t["when"]
        return ctx["parents"][d].get(k)!=v

    def control(self,j,command,revision):
        if self.inspection:raise ValueError("Inspection only")
        with closing(self.connect()) as db,db:
            db.execute("begin immediate")
            row,runs=self.read(db,j)
            if row["revision"]!=revision:raise ValueError("Refresh stale view")
            s=row["state"]
            if command=="resume" and self.scoped:boundary.authorize(self.root,json.loads(row["plan"]))
            if command=="pause" and s=="queued":self.state(db,j,"paused")
            elif command=="resume" and s in ("paused","pressure"):self.state(db,j,"queued")
            elif command=="cancel" and s in ("paused","queued","review","pressure"):self.state(db,j,"cancelled")
            elif command in ("approve","reject") and s=="review":
                if command=="approve":
                    plan,out,_,seals=self.audit(row,runs,True)
                    if row["reason"]=="release" and (len(out)!=len(plan["tasks"]) or
                        any(x.get("accepted") is False for x in out.values())):raise ValueError("Incomplete or rejected")
                db.execute("insert into decisions values(?,?,?,?,?)",
                    (j,row["reason"],digest([r["seal"] for r in runs]),command,time.time()))
                self.state(db,j,"rejected" if command=="reject" else
                           "approved_for_review_copy" if row["reason"]=="release" else "queued")
            else:raise ValueError("Invalid transition")

    def run_step(self,t,ctx):
        if self.managed and not self.child:
            return boundary.invoke(self,ctx["job"],t["id"],ctx["deadline"])
        if self.skip(t,ctx):return "skipped",{},""
        a=self.actions[t["capability"]]
        try:
            data=a.execute(t["params"],ctx)
            data=json.loads(json.dumps(data,allow_nan=False))
            typed(data,a.outputs)
            if a.verify(t["params"],data,ctx) is not True:raise ValueError("Independent check failed")
            return "verified",data,""
        except resources.Occupied:raise
        except Exception as exc:return "failed",{},f"{type(exc).__name__} {str(exc)[:240]}"

    def tick(self,until=None,*,only_job=None):
        if self.inspection:raise ValueError("Inspection only")
        with resources.reserve(self.root,"scheduler","Valence"),closing(self.connect()) as db:
            with db:
                db.execute("update runs set state='interrupted',ended=? where state='running'",(time.time(),))
            row=db.execute("select * from jobs where state='queued' and ((? is null and json_extract(plan,'$.operation_session') is null) or id=?) order by priority desc,created,id limit 1",
                           (only_job,only_job)).fetchone()
            if not row:return "idle"
            j=row["id"]
            try:
                row,runs=self.read(db,j)
                deadline=min(row["deadline"],until or float("inf"))
                if time.time()>=deadline:raise TimeoutError("Time budget exhausted")
                plan,out,counts,seals=self.audit(row,runs)
                ready=[]
                tasks=plan["tasks"]
                rows={t["id"]:dict(state="verified" if t["id"] in out else "queued") for t in tasks}
                while len(ready)<2 and (t:=goals.pick(plan,rows)):
                    name=t["id"]
                    if t.get("review") and not db.execute("select 1 from decisions where job=? and step=? and decision='approve'",(j,name)).fetchone():
                        if ready:break
                        with db:
                            db.execute("begin immediate")
                            if self.read(db,j)[0]["revision"]!=row["revision"]:return "stopped"
                            self.state(db,j,"review",name)
                        return "review"
                    if sum(r["state"]=="failed" for r in runs if r["step"]==name)>t.get("retry",0):
                        raise ValueError("Retry limit on "+name)
                    if sum(r["state"]=="interrupted" for r in runs if r["step"]==name)>2:
                        raise ValueError("Interrupt limit")
                    rows[name]["state"]="running"
                    ready.append((t,self.context(j,t,out,counts.get(name,0))))
                if not ready:
                    if len(out)!=len(tasks):raise ValueError("Incomplete")
                    self.audit(row,runs,True,deadline)
                    if time.time()>=deadline:raise TimeoutError("Late audit")
                    for result in out.values():
                        if result.get("accepted") is False:raise ValueError(result.get("report",{}).get("reason","Experiment rejected"))
                    with db:
                        db.execute("begin immediate")
                        if self.read(db,j)[0]["revision"]!=row["revision"]:return "stopped"
                        self.state(db,j,"review","release")
                    return "review"
                readings=compute.admit(self.root,parallel=len(ready),background=row["priority"]<50)
                with db:
                    db.execute("begin immediate")
                    if self.read(db,j)[0]["revision"]!=row["revision"]:return "stopped"
                    for t,ctx in ready:
                        ctx["deadline"]=deadline
                        name=t["id"]
                        number=1+sum(r["step"]==name for r in runs)
                        if t["capability"].startswith("ops."):
                            import operations
                            ctx["deadline"]=min(deadline,time.time()+operations.LEASE["seconds"])
                            operations.claim(db,j,t,number,ctx["deadline"])
                        db.execute("insert into runs values(?,?,?,'running',?,null,?,null,null,null,?)",
                            (j,name,number,time.time(),digest([j,t,ctx["parents"],ctx["round"]]),json.dumps(readings)))
                with ThreadPoolExecutor(len(ready)) as pool:
                    results=list(pool.map(lambda x:self.run_step(*x),ready))
                end_readings=compute.meters(self.root,False)
                readings["end"]=end_readings
                with db:
                    db.execute("begin immediate")
                    if self.read(db,j)[0]["revision"]!=row["revision"]:raise InterruptedError("Control changed")
                    if self.scoped:boundary.authorize(self.root,plan)
                    if time.time()>=deadline:raise TimeoutError("Late result")
                    for (t,ctx),(status,data,err) in zip(ready,results):
                        h=digest([j,t,ctx["parents"],ctx["round"]])
                        if t["capability"].startswith("ops."):
                            import operations
                            operations.event(db,j,status,step=t["id"],failure=operations.failure(err) if err else None)
                        seal=digest([h,status,data])
                        db.execute("""update runs set state=?,ended=?,output=?,seal=?,error=?,meters=?
                            where job=? and step=? and state='running'""",
                            (status,time.time(),json.dumps(data),seal,err,json.dumps(readings),j,t["id"]))
                    db.execute("update jobs set revision=revision+1 where id=?",(j,))
                return "advanced"
            except Exception as exc:
                state="pressure" if isinstance(exc,resources.Occupied) else "held"
                with db:
                    db.execute("update runs set state='interrupted',ended=?,error=? where job=? and state='running'",(time.time(),str(exc)[:250],j))
                    if isinstance(exc,InterruptedError):return "interrupted"
                    if self.read(db,j)[0]["state"]=="queued":self.state(db,j,state,str(exc)[:250])
                return state
