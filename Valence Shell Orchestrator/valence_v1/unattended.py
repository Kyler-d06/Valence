"""Opt-in goal chain. All execution stays inside the existing Valence scheduler."""
import argparse,json,time,re,uuid
from pathlib import Path
from contextlib import closing
import campaign as c
import experimental_design as design,outcome_policy as policy

SCHEMA="""
create table if not exists study_grants(session primary key,manifest,priority);
create table if not exists sessions(id primary key,started,deadline,status,reason);
create table if not exists objectives(session,family,job,parent,weight,state,observation,reward,successor,
    primary key(session,family),unique(job));
"""
def ledger(s):
    db=s.connect()
    db.executescript(SCHEMA)
    return db

def begin(s,hours):
    if hours not in (8,24,72):raise ValueError("Preset")
    if s.inspection:raise ValueError("Inspection only")
    k=uuid.uuid4().hex[:12]
    with closing(ledger(s)) as db,db:
        db.execute("insert into sessions values(?,?,?,'ready','')",(k,time.time(),time.time()+hours*3600))
        db.execute("insert into study_grants values(?,?,10)",(k,json.dumps(manifest(s))))
    return k

def choose(done):
    leads=design.reg.intake.collect()
    seen=[x["id"] for x in leads if x["family"] in done]
    available=[x for x in leads if x["runnable"] and x["id"] not in seen]
    return policy.rank(done,available),seen

def proposal(done):
    ranking,seen=choose(done)
    if not ranking:return None
    family,weight=ranking[0]
    plan=design.plan(c.f,family,seen)
    plan.update(policy=c.sha(Path(policy.__file__)),weight=weight)
    return plan

def manifest(s):
    # Enumerate both branches before authorization. No data-dependent tool additions.
    options={}
    for losses in (0,1):
        done={}
        while (plan:=proposal(done)):
            family=plan["family"]
            key=c.digest([plan,s.pins(plan)])
            options[key]=family
            done[family]={"losses":losses}
    return dict(allowed=options,controller=c.sha(Path(__file__)),policy=c.sha(Path(policy.__file__)))

def authorize(s,grant,seconds,priority):
    if s.inspection:raise ValueError("Inspection only")
    if manifest(s)!=grant:raise ValueError("Study sources changed. Preview again.")
    key=c.digest(grant)[:12]
    with closing(ledger(s)) as db,db:
        db.execute("begin immediate")
        db.execute("insert or ignore into sessions values(?,?,?,'ready','')",(key,time.time(),time.time()+seconds))
        db.execute("insert or ignore into study_grants values(?,?,?)",(key,json.dumps(grant),priority))
        if db.execute("select deadline from sessions where id=?",(key,)).fetchone()[0]<time.time():
            raise ValueError("Study expired. Existing results remain available.")
    return key

def unpack(out):
    def value(k):
        x=out[k]
        return x["receipt"]["result"] if "receipt" in x else x
    return value("experiment"),value("creation")

def retain(s,db,j,parent,plan,output,folder):
    family=plan["family"]
    exp,helper=unpack(output)
    m=design.measure(family,exp)
    protocol=output["protocol"]["protocol"]
    if protocol!=plan["acceptance"]:raise ValueError("Criteria drift")
    pending=folder/(family+"-"+j[:12]+".md")
    status="Reduced total with no observed case regression" if m["eligible"] else "Withhold optimization due to regressions or no gain"
    note=(f"# {family} • local analogy\n\n{protocol['source']['question']}\n\n"
        f"[Archived source]({protocol['source']['url']}) · {protocol['source']['identity']}\n\n"
        f"{status}. Across 27 cases, {protocol['unit']} changed from {m['baseline']} to {m['candidate']}. "
        f"{m['improved']} improved and {m['losses']} regressed. The generated helper passed {helper['checks']} checks. "
        f"These are local CPU measurements. No GPU gain or deployment is implied.\n\n"
        f"Evidence job {j} in {s.root.name}/work.sqlite. Experiment digest {c.digest(exp)}.\n")
    blob=helper["code"].encode()
    artifact=c.f.boundary.destination(s.root,s.root/"artifacts"/j/"helper.py.txt")
    c.e.write_once(artifact,blob)
    allowed=(s.root/"findings",c.BASE/"Knowledge/Autonomy")
    if folder not in allowed or pending.resolve()!=pending.absolute():raise ValueError("Invalid findings destination")
    c.e.write_once(pending,note.encode())
    pins=json.loads(s.read(db,j)[0]["pins"])
    pins.update({str(artifact):c.sha(artifact),str(pending):c.sha(pending)})
    with db:
        experiment=c.graph.record(db,"experiment",family,dict(measurement=m,source=protocol["source"],job=j),
            "verified" if m["eligible"] else "regressed",pins)
        c.graph.record(db,"helper",family+".v1",dict(job=j,checks=helper["checks"],review_only=True),
            "verified",pins,[experiment])
        if parent:
            db.execute("insert or ignore into edges values(?,?,?)",(j,"follows",parent))
    return m

def resume(s,key,seconds=300,folder=None):
    if s.inspection:raise ValueError("Inspection only")
    start=time.monotonic()
    folder=folder or s.root/"findings"
    events=[]
    with c.f.resources.reserve(s.root,"chain","Research"),closing(ledger(s)) as db:
        session=db.execute("select * from sessions where id=?",(key,)).fetchone()
        if not session:raise ValueError("Unknown session")
        scope=db.execute("select * from study_grants where session=?",(key,)).fetchone()
        grant=json.loads(scope["manifest"]) if scope else None
        if not grant or grant!=manifest(s):raise ValueError("Missing or stale study grant")
        end=min(session["deadline"],time.time()+seconds)
        reason="Time slice ended"
        while time.time()<end and time.monotonic()-start<seconds:
            if time.time()<session["started"]:reason="Clock moved before session";break
            rows=list(db.execute("select * from objectives where session=? order by rowid",(key,)))
            done={r["family"]:json.loads(r["observation"]) for r in rows if r["state"]=="verified"}
            parent=None
            if done:
                stale=False
                for r in rows:
                    if r["state"]=="verified":
                        parent=r["job"]
                        if not c.publish(s,db,parent):
                            reason="Stale evidence for "+r["family"]
                            stale=True
                            break
                if stale:break
            if rows and rows[-1]["state"]!="verified":
                item=rows[-1]
                j=item["job"]
                plan=json.loads(s.read(db,j)[0]["plan"])
            else:
                plan=proposal(done)
                if not plan:
                    reason="No further authorized hypothesis"
                    break
                left=int(end-time.time())
                if left<12:break
                if grant and grant["allowed"].get(c.digest([plan,s.pins(plan)]))!=plan["family"]:
                    reason="Outside approved study manifest"
                    break
                j=s.submit(plan,min(28800,left if grant else max(300,left)),scope["priority"] if scope else 10)
                with db:
                    db.execute("insert or ignore into objectives values(?,?,?,?,?,'scheduled','{}',0,null)",
                        (key,plan["family"],j,parent,plan["weight"]))
                    if db.execute("select session from objectives where job=?",(j,)).fetchone()[0]!=key:
                        reason="Duplicate experiment. Resume the original session."
                        break
            if grant and grant["allowed"].get(j)!=plan["family"]:raise ValueError("Study scope changed")
            if plan["policy"]!=c.sha(Path(policy.__file__)):raise ValueError("Policy changed")
            row,runs=s.read(db,j)
            if row["state"]=="queued":
                if db.execute("select 1 from jobs where state='queued' and id!=?",(j,)).fetchone():
                    reason="Other work in queue"
                    break
                if end-time.time()<5:break
                shift=c.shift(s,min(28800,end-time.time()),steps=12)
                events.extend(shift["events"])
                row,runs=s.read(db,j)
            if row["state"] not in ("review","approved_for_review_copy") or not c.publish(s,db,j):
                reason=row["state"]+" "+row["reason"]
                break
            if time.time()>=end:break
            _,out,_,_=s.audit(row,runs)
            m=retain(s,db,j,parent,plan,out,folder)
            done[plan["family"]]=m
            ranking,_=choose(done)
            successor=ranking[0][0] if ranking else "stop"
            with db:
                db.execute("update objectives set state='verified',observation=?,reward=?,successor=? where job=?",
                    (json.dumps(m),policy.reward(m,True),successor,j))
            print(plan["family"],m["baseline"],m["candidate"],m["losses"],successor,flush=True)
        with db:
            db.execute("update sessions set status=?,reason=? where id=?",
                ("complete" if reason.startswith("No further") else "stopped",reason,key))
        report=dict(id=key,elapsed=time.monotonic()-start,stop=reason,events=events,
            objectives=[dict(r) for r in db.execute("select * from objectives where session=?",(key,))])
        with (s.root/"sessions.jsonl").open("a") as out:out.write(json.dumps(report)+"\n")
        return report

if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")
