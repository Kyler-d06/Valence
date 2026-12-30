"""Additional contracts in the Valence work ledger. No external connector or worker grants."""
import json
import time
from contextlib import closing

import flows as f
from goal_engine import digest, sha

SCHEMA = """
create table if not exists ops_profiles(worker primary key,role,available,slots,authority);
create table if not exists ops_tools(name primary key,pin,state,checked);
create table if not exists ops_claims(job,step,number,worker,decision,heartbeat,expires,
 primary key(job,step,number));
create table if not exists ops_events(id integer primary key,job,at,kind,body);
create table if not exists ops_sessions(id primary key,config,started,deadline,heartbeat,ticks,state);
create table if not exists ops_members(session,job unique,primary key(session,job));
"""
SCOPE="isolated review"
LEASE=dict(ram_free_mib=2560,worker_mib=1024,vram_mib=0,workers=2,seconds=30,
           model_calls=0,tokens=0,disk_free_mib=512,output_bytes=524288,network_bytes=0)
ROLES={
    "inspector":"reliability", "indexer":"integration", "designer":"scientific design",
    "coder":"software engineering", "maintainer":"integration", "analyst":"data analysis",
    "referee":"verification", "researcher":"research", "curator":"knowledge",
    "modeler":"model research", "operator":"operations"}
# Primary and secondary implement the same bounded contract. No delegation by a worker.
OFFERS={
    "survey":("inspector","indexer"), "reproduce":("operator","researcher"),
    "remedy":("coder","maintainer"), "confirm":("referee",),
    "dataset":("analyst","indexer"), "design":("designer","researcher"),
    "compare":("modeler","analyst"), "stress":("operator","researcher"),
    "score":("referee",), "sources":("researcher","curator"), "challenge":("referee",),
    "retain":("curator","researcher")}
LIFECYCLE={"candidate":{"validated","quarantined"},"validated":{"approved","quarantined"},
           "approved":{"deprecated","quarantined"},"deprecated":{"quarantined"},"quarantined":set()}
RECIPES={"observatory":"Audit the sample project","discovery":"Study local routing",
         "methods":"Check stock methods"}
GRAPHS={
    "observatory":{"survey":[],"reproduce":["survey"],"remedy":["survey","reproduce"],
                   "confirm":["survey","reproduce","remedy"],"retain":["confirm"]},
    "discovery":{"dataset":[],"design":["dataset"],"compare":["dataset","design"],
                 "stress":["dataset","design"],"score":["dataset","design","compare","stress"],"retain":["score"]},
    "methods":{"sources":[],"challenge":["sources"],"retain":["challenge"]}}
INPUTS=dict(seed=int,policy=str)
OUTPUTS=dict(payload=dict,summary=str)


def event(db,job,kind,**body):
    db.execute("insert into ops_events(job,at,kind,body) values(?,?,?,?)",
               (job,time.time(),kind,json.dumps(body)))


def transition(db,name,state):
    row=db.execute("select state from ops_tools where name=?",(name,)).fetchone()
    if not row or state not in LIFECYCLE[row[0]]:
        raise ValueError("Invalid adapter transition")
    db.execute("update ops_tools set state=?,checked=? where name=?",(state,time.time(),name))


def manifest(key):
    if key not in OFFERS:
        raise ValueError("No reviewed adapter")
    return dict(version="operations/1",capability="ops."+key+".v1",workers=OFFERS[key],
                authority=SCOPE,inputs={k:t.__name__ for k,t in INPUTS.items()},
                outputs={k:t.__name__ for k,t in OUTPUTS.items()},lease=LEASE,
                permissions=["read pinned fixtures","emit JSON receipt"],credentials=False,
                limitation="Only bundled contracts and bounded generated examples",environment="local Python 3.14")


def initialize(s,files):
    version=digest({str(p):sha(p) for p in files})
    with closing(s.connect()) as db,db:
        db.executescript(SCHEMA)
        # Deep replay can run inside an approval transaction held by the parent.
        # A current registry must be read-only even when INSERT OR IGNORE would be a no-op.
        profiles={r[0] for r in db.execute("select worker from ops_profiles")}
        tools={r[0]:tuple(r)[1:] for r in db.execute("select name,pin,state from ops_tools")}
        for name,role in ROLES.items():
            if name not in profiles:
                db.execute("insert or ignore into ops_profiles values(?,?,1,1,?)",(name,role,SCOPE))
        for key in OFFERS:
            pin=digest([version,manifest(key)])
            if key not in tools:
                db.execute("insert or ignore into ops_tools values(?,?,'approved',?)",(key,pin,time.time()))
            elif tools[key][0]!=pin and tools[key][1]!="quarantined":
                db.execute("update ops_tools set state='quarantined' where name=? and pin!=?",(key,pin))


def steps(recipe,arg):
    import re
    match=re.fullmatch(r"(?:(exchange|static) )?([1-9][0-9]{0,5})",arg or "41")
    if not match:
        raise ValueError("Choose an optional routing policy and seed 1–999999")
    policy,seed=match.groups()
    tasks=[f.step(k,"ops."+k+".v1",deps,dict(seed=int(seed),policy=policy or "exchange"),retry=1)
           for k,deps in GRAPHS[recipe].items()]
    return tasks,"Reproduce "+RECIPES[recipe].lower()+" in isolation, check controls, retain evidence only"


def validate_plan(plan):
    ops=[t for t in plan["tasks"] if t["capability"].startswith("ops.")]
    if not ops:
        return
    nodes=plan.get("mission",{}).get("nodes",[])
    if len(nodes)!=1 or nodes[0]["recipe"] not in GRAPHS or nodes[0]["gate"]!="always":
        raise PermissionError("Single review mission required")
    expected=steps(nodes[0]["recipe"],nodes[0]["input"])[0]
    if nodes[0]["review"]:
        expected[0]["review"]=True
    expected.append(f.step("delivery","knowledge.export.v1",[t["id"] for t in expected],
                           {"title":RECIPES[nodes[0]["recipe"]]}))
    if expected!=plan["tasks"] or plan.get("model","CPU")!="CPU":
        raise PermissionError("Unexpected operation, dependency, authority or model")


def claim(db,j,t,n,deadline):
    key=t["id"]
    policy=t["params"]["policy"]
    if db.execute("select state from ops_tools where name=?",(key,)).fetchone()[0]!="approved":
        raise PermissionError("Adapter held for version or contract review")
    bids=[]
    prior={r[0] for r in db.execute("select worker from ops_claims where job=? and step=?",(j,key))}
    for order,worker in enumerate(OFFERS[key]):
        profile=db.execute("select * from ops_profiles where worker=?",(worker,)).fetchone()
        busy=db.execute("""select 1 from ops_claims c join runs r using(job,step,number)
                         where c.worker=? and r.state='running'""",(worker,)).fetchone()
        if not profile["available"] or profile["authority"]!=SCOPE or busy:
            continue
        wins,total,cost=db.execute("""select sum(state='verified'),count(*),avg(ended-started)
          from ops_claims join runs using(job,step,number) where worker=? and step=? and state in
          ('verified','failed','interrupted')""",(worker,key)).fetchone()
        reliability=((wins or 0)+1)/(total+2)
        bids.append(dict(worker=worker,samples=total,reliability=reliability,
                         expected_seconds=cost or 1,score=reliability/(1+(cost or 1)/30),
                         prior=worker in prior,order=order))
    if not bids:
        raise f.resources.Occupied("No available specialist for "+key)
    chosen=(min(bids,key=lambda b:(b["prior"],-b["score"],b["order"])) if policy=="exchange"
            else min(bids,key=lambda b:b["order"]))
    decision=dict(policy=policy,bids=bids,selected=chosen["worker"],authority=SCOPE,budget=LEASE,
                  acceptance="typed output and independent action replay",reason=("fresh eligible first, then smoothed success per cost"
                  if policy=="exchange" else "fixed order"))
    now=time.time()
    db.execute("insert into ops_claims values(?,?,?,?,?,?,?)",
               (j,key,n,chosen["worker"],json.dumps(decision),now,min(deadline,now+LEASE["seconds"])))
    event(db,j,"assignment",step=key,number=n,worker=chosen["worker"])


def owner(ctx,key):
    import sqlite3
    with closing(sqlite3.connect(ctx["root"]/"work.sqlite")) as db:
        claim=db.execute("""select worker,expires,available,authority from ops_claims
            join runs using(job,step,number) join ops_profiles using(worker)
            where job=? and step=? and state='running'""",(ctx["job"],key)).fetchone()
        tool=db.execute("select state from ops_tools where name=?",(key,)).fetchone()
    if not claim or claim[0] not in OFFERS[key] or claim[1]<=time.time() or claim[2:]!=(1,SCOPE) or tool!=("approved",):
        raise PermissionError("Expired or unavailable specialist")
    return claim[0]


def failure(reason):
    text=reason.lower()
    for kind,words in (("resources",("resource_wait","memory","budget","deadline","late ")),
                       ("capability",("specialist","adapter","unavailable")),
                       ("verification",("check failed","replay","seal","evidence")),
                       ("input",("drift","invalid","mismatch","changed")),
                       ("infrastructure",("interrupted","worker exit","timeout"))):
        if any(word in text for word in words):
            return kind
    return "implementation"
