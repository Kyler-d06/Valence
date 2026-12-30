"""Durable, finite CPU sessions. Uses the normal compiler, work ledger and process boundary."""
from contextlib import closing
import json
import threading
import time

import campaign
import operations as ops
import work_compiler
import planner
from goal_engine import digest
import resources

ACTIVE=("queued","pressure")
TERMINAL=("complete","cancelled","exhausted","blocked","failed")
# Poll is one second; a larger observation gap is not evidence of continuous uptime.
GAP_SECONDS=4.0


def config(seed=41,seconds=180,policy="exchange",missions=None,interval=0,ticks=40):
    selected=list(ops.RECIPES) if missions is None else missions
    if (type(selected)!=list or not 1<=len(selected)<=72 or any(k not in ops.RECIPES for k in selected)
        or any(type(x)!=int for x in (seed,seconds,interval,ticks)) or not 1<=seed<=999900
        or policy not in ("exchange","static") or not 15<=seconds<=259200
        or not 0<=interval<=3600 or not 1<=ticks<=1000):
        raise ValueError("Invalid workload or budget")
    return dict(seed=seed,seconds=seconds,policy=policy,missions=selected,interval=interval,ticks=ticks)


def start(s,**kw):
    if s.inspection:
        raise PermissionError("Inspection only")
    cfg=config(**kw)
    key=digest(["session/1",cfg])
    now=time.time()
    with closing(s.connect()) as db,db:
        db.execute("insert or ignore into ops_sessions values(?,?,?,?,?,0,'running')",
                   (key,json.dumps(cfg),now,now+cfg["seconds"],now))
    return key


def load(db,key):
    r=db.execute("select * from ops_sessions where id=?",(key,)).fetchone()
    if not r:
        raise ValueError("Unknown session")
    cfg=config(**json.loads(r["config"]))
    if digest(["session/1",cfg])!=key or r["deadline"]!=r["started"]+cfg["seconds"]:
        raise ValueError("Session drift")
    return dict(r),cfg


def members(db,key):
    return [dict(r) for r in db.execute("""select j.*,o.verified from ops_members m join jobs j on m.job=j.id
        left join outcomes o on o.job=m.job where session=? order by m.rowid""",(key,))]


def heartbeat(db,key,now):
    """Caller holds the ledger write transaction. Observe gaps, never infer uptime."""
    row=db.execute("select heartbeat,state from ops_sessions where id=?",(key,)).fetchone()
    if not row or row["state"]!="running":
        return False
    prior=row["heartbeat"]
    if now-prior>GAP_SECONDS:
        ops.event(db,key,"heartbeat-gap",previous=prior,observed=now,seconds=now-prior,
                  cause="unclassified; possible sleep, interruption or contention")
    db.execute("update ops_sessions set heartbeat=? where id=? and state='running'",(now,key))
    return True


def stop(s,key,reason="cancelled"):
    with closing(s.connect()) as db,db:
        db.execute("begin immediate")
        row,_=load(db,key)
        if row["state"] in TERMINAL:
            return row["state"]
        now=time.time()
        heartbeat(db,key,now)
        db.execute("update ops_sessions set state=?,heartbeat=? where id=?",(reason,now,key))
        for j in members(db,key):
            if j["state"] in (*ACTIVE,"paused"):
                s.state(db,j["id"],"cancelled","Session "+reason)
        ops.event(db,key,reason)
    return reason


def enqueue(s,key,cfg,i,remaining):
    recipe=cfg["missions"][i]
    node=work_compiler.node(recipe,cfg["policy"]+" "+str(cfg["seed"]+i))
    plan=work_compiler.compose(s,[node],None)
    seconds=min(300,int(remaining))
    if seconds<1:
        return
    plan["contract"]=planner.envelope(plan,plan["objective"],seconds,10)
    plan["operation_session"]=key
    job=s.submit(plan,seconds,10)
    with closing(s.connect()) as db,db:
        db.execute("begin immediate")
        row,_=s.read(db,job)
        if json.loads(row["plan"]).get("operation_session")!=key:
            raise ValueError("Existing objective belongs to another grant. Select a fresh seed.")
        db.execute("insert or ignore into ops_members values(?,?)",(key,job))
        if load(db,key)[0]["state"]!="running":
            s.state(db,job,"cancelled","Session stopped during intake")
        ops.event(db,key,"member",job_id=job,recipe=recipe)


def pulse(s,key,done):
    with closing(s.connect()) as db:
        while not done.wait(1):
            with db:
                db.execute("begin immediate")
                changed=heartbeat(db,key,time.time())
            if not changed:
                break


def resume(s,key):
    if s.inspection:
        raise PermissionError("Inspection only")
    with resources.reserve(s.root,"operations","Valence"),closing(s.connect()) as db:
        done=threading.Event()
        monitor=threading.Thread(target=pulse,args=(s,key,done),daemon=True)
        monitor.start()
        try:
            with db:
                db.execute("begin immediate")
                heartbeat(db,key,time.time())
            session,cfg=load(db,key)
            end=time.monotonic()+max(0,min(cfg["seconds"],session["deadline"]-time.time()))
            while True:
                session,cfg=load(db,key)
                if session["state"]!="running":
                    return session["state"]
                left=min(end-time.monotonic(),session["deadline"]-time.time())
                if left<=0:
                    return stop(s,key,"exhausted")
                jobs=members(db,key)
                for row in jobs:
                    if row["state"] in ("review","held") and row["verified"] is None:
                        campaign.publish(s,db,row["id"])
                jobs=members(db,key)
                ready=[r for r in jobs if r["state"] in ACTIVE]
                if any(r["state"]=="paused" for r in jobs):
                    return stop(s,key,"blocked")
                if len(jobs)==len(cfg["missions"]) and not ready:
                    return stop(s,key,"complete" if all(r["verified"] for r in jobs) else "blocked")
                if session["ticks"]>=cfg["ticks"]:
                    return stop(s,key,"exhausted")
                if left<1:
                    return stop(s,key,"exhausted")
                if len(jobs)<len(cfg["missions"]) and time.time()>=session["started"]+len(jobs)*cfg["interval"] and len(ready)<3:
                    enqueue(s,key,cfg,len(jobs),left)
                    continue
                if not ready:
                    time.sleep(min(.4,left))
                    continue
                row=min(ready,key=lambda r:(r["state"]=="pressure",r["created"]))
                job=row["id"]
                if row["state"]=="pressure":
                    count=db.execute("select count(*) from ops_events where job=? and kind='pressure'",(job,)).fetchone()[0]
                    if count>=3:
                        with db:
                            db.execute("update jobs set state='held',revision=revision+1 where id=? and state='pressure'",(job,))
                        continue
                    time.sleep(.3)
                    if load(db,key)[0]["state"]!="running":
                        continue
                    s.control(job,"resume",row["revision"])
                with db:
                    db.execute("begin immediate")
                    now=time.time()
                    if not db.execute("""update ops_sessions set ticks=ticks+1
                        where id=? and state='running' and ticks<? and deadline>?""",
                        (key,cfg["ticks"],now)).rowcount:
                        continue
                    heartbeat(db,key,now)
                try:
                    action=s.tick(min(session["deadline"],time.time()+max(0,end-time.monotonic())),only_job=job)
                except resources.Occupied:
                    action="scheduler occupied"
                    time.sleep(.2)
                with db:
                    ops.event(db,job,action,session=key)
        except Exception as exc:
            with db:
                ops.event(db,key,"exception",error=type(exc).__name__)
            stop(s,key,"failed")
            raise
        finally:
            done.set()
            monitor.join()


def report(s,db,key):
    import mission_status
    row,cfg=load(db,key)
    jobs=members(db,key)
    results=[]
    intervals=[]
    for job in jobs:
        j=job["id"]
        current,runs=s.read(db,j)
        proof=db.execute("select *,? as state from outcomes where job=?",(current["state"],j)).fetchone()
        ok=bool(proof and mission_status.validity(s,db,dict(proof),current,runs)=="Inputs unchanged")
        for r in runs:
            if ok and r["state"]=="verified":
                intervals.append((r["started"],r["ended"]))
        results.append(dict(id=j,state="verified" if ok else current["state"],reason=current["reason"],
                            steps=len(runs),verified=ok,attempt_failures=sum(r["state"] in ("failed","interrupted") for r in runs)))
    seconds=max(.001,(time.time() if row["state"]=="running" else row["heartbeat"])-row["started"])
    active=end=0
    for a,b in sorted(intervals):
        active+=max(0,b-max(a,end))
        end=max(end,b)
    verified=sum(r["verified"] for r in results)
    gaps=[json.loads(r[0]) for r in db.execute(
        "select body from ops_events where job=? and kind='heartbeat-gap' order by id",(key,))]
    open_gap=max(0,time.time()-row["heartbeat"]) if row["state"]=="running" else 0
    return dict(id=key,config=cfg,state=row["state"],heartbeat=row["heartbeat"],deadline=row["deadline"],
                scheduled=len(cfg["missions"]),admitted=len(jobs),unstarted=len(cfg["missions"])-len(jobs),
                heartbeat_gaps=gaps,open_heartbeat_gap_seconds=open_gap if open_gap>GAP_SECONDS else 0,
                uninterrupted_uptime_proven=False,
                ticks=row["ticks"],wall_seconds=seconds,verified_step_seconds=active,other_seconds=seconds-active,
                jobs=results,verified=verified,local_verified_per_hour=verified*3600/seconds,
                calls=0,tokens=0,external=False,independent_score=None)
