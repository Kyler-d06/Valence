"""Reward Engine: evidence-driven bounded local coordination, never deployment."""
from __future__ import annotations
import argparse, ast, hashlib, importlib.util, json, math, os, sqlite3, subprocess, sys, time, uuid
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
STATE = HERE / "var"
RESEARCH = HERE / "public-research-not-configured"
GOAL = BASE / "Goal Engine"
VALENCE = BASE / "Valence Shell Orchestrator" / "valence_v1"
sys.path.insert(0, str(VALENCE))
import resources
import differential_experiment as differential
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, started REAL NOT NULL,
 deadline REAL NOT NULL, max_jobs INTEGER NOT NULL, max_calls INTEGER NOT NULL,
 poll INTEGER NOT NULL, state TEXT NOT NULL, heartbeat REAL NOT NULL, message TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, session TEXT NOT NULL,
 route TEXT NOT NULL, title TEXT NOT NULL, candidate TEXT NOT NULL, score REAL NOT NULL,
 state TEXT NOT NULL, started REAL NOT NULL, ended REAL, reserved INTEGER NOT NULL,
 calls INTEGER NOT NULL, tokens INTEGER NOT NULL, proof TEXT, reason TEXT NOT NULL, proof_sha TEXT);
"""
TERMINAL = {"verified", "held", "failed", "interrupted", "stale"}
OBJECTIVE = "Improve the reliability, usefulness and efficiency of Agentic System within my hardware limitations."

def digest(x):
    return hashlib.sha256(json.dumps(x, sort_keys=True, separators=(",",":"), allow_nan=False).encode()).hexdigest()

def sha(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def atomic(p, data):
    p.parent.mkdir(exist_ok=True, parents=True)
    temp = p.with_name(p.name+"."+uuid.uuid4().hex+".tmp")
    temp.write_bytes(data)
    try:
        # Windows sync/indexing may briefly lock the destination. Keep the old
        # value intact and retry atomically; never fall back to partial writes.
        for attempt in range(7):
            try:
                temp.replace(p);break
            except PermissionError:
                if attempt==6:raise
                time.sleep(min(.5,.05*2**attempt))
    finally:
        temp.unlink(missing_ok=True)

def put(p, data):
    atomic(p, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"))

@contextmanager
def database(root):
    root.mkdir(exist_ok=True, parents=True)
    db=sqlite3.connect(root/"reward.sqlite",timeout=5)
    try:
        db.row_factory=sqlite3.Row
        db.execute("pragma journal_mode=WAL")
        db.execute("pragma busy_timeout=5000")
        db.executescript(SCHEMA)
        if "proof_sha" not in {r[1] for r in db.execute("pragma table_info(jobs)")}:
            db.execute("alter table jobs add column proof_sha text")
            db.commit()
        yield db
    finally:db.close()

def active(db):
    return db.execute("select * from sessions order by started desc limit 1").fetchone()

def roster(db, sid):
    return [dict(r) for r in db.execute("select * from jobs where session=? order by started", (sid,))]

def status(db,root):
    s=active(db)
    if not s:
        return dict(session=None,state="not started",deadline=None,heartbeat=None,attempted=0,verified=0,
                    held=0,failed=0,model_calls=0,model_tokens=0,message="No Reward Engine session yet.",
                    recent=[],report=str(root/"Latest Report.txt"))
    rows=roster(db,s["id"])
    recent=[{k:r[k] for k in ("id","route","title","state","reason","calls","tokens","score","proof")} for r in rows[-10:]]
    # Charge reserved calls on uncertainty, even if the process died before usage could be reported.
    return dict(session=s["id"],state=s["state"],deadline=s["deadline"],heartbeat=s["heartbeat"],
                started=s["started"],elapsed_seconds=round(max(0,min(time.time() if s["state"] in ("running","waiting") else s["heartbeat"],s["deadline"])-s["started"]),1),work_seconds=round(sum(max(0,(r["ended"] or time.time())-r["started"]) for r in rows),1),attempted=len(rows),verified=sum(r["state"]=="verified" for r in rows),
                held=sum(r["state"] in ("held","interrupted","stale") for r in rows),
                failed=sum(r["state"]=="failed" for r in rows),
                model_calls=sum(r["calls"] for r in rows),model_tokens=sum(r["tokens"] for r in rows),
                max_calls=s["max_calls"],max_jobs=s["max_jobs"],message=s["message"],recent=recent,
                report=str(root/"Latest Report.txt"),paid_calls=0,
                verified_triage=sum(r["state"]=="verified" and r["route"]=="research" for r in rows),
                verified_engineering=sum(r["state"]=="verified" and r["route"] in ("critical","goal","followup","experiment") for r in rows),
                verified_review_candidates=sum(r["state"]=="verified" and r["reason"].startswith("Review candidate") for r in rows))

def report(db,root):
    s=status(db,root)
    put(root/"status.json",s)
    lines=["REWARD ENGINE", "", "State: "+s["state"], s["message"],
           f"Attempts: {s['attempted']} | Verified outcomes: {s['verified']} | Held: {s['held']} | Failed: {s['failed']}",
           f"Local model calls: {s['model_calls']} | Charged tokens: {s['model_tokens']} | Paid calls: 0",
           f"Verified review candidates: {s.get('verified_review_candidates',0)}",
           f"Metadata triage receipts: {s.get('verified_triage',0)} | Verified engineering investigations: {s.get('verified_engineering',0)}",
           "Verification includes research triage and negative experimental results, not guaranteed real-world gains.",
           "Priority estimates are scheduling heuristics, not measured monetary reward.",""]
    if s["session"]:
        for r in roster(db,s["session"]):
            lines.append(f"{r['state'].upper()} | {r['title']} | {r['reason']}")
            if r["proof"]:lines.append("  Evidence: "+r["proof"])
    try:
        q=json.loads((root/"Capability Readiness.json").read_bytes())
        lines += ["","Capability registry (shift snapshot, no reward credit): "+str(q["proved"])+" scoped proofs / "+str(q["registered"])+" registered; "+str(q["historical_only"])+" historical only."]
    except (OSError,KeyError,ValueError):pass
    atomic(root/"Latest Report.txt","\n".join(lines).encode("utf-8"))
    return s

def state(db,root,sid,name,message):
    with db:
        db.execute("update sessions set state=?,heartbeat=?,message=? where id=?",
                   (name,time.time(),message[:1000],sid))
    return report(db,root)

def validate_budget(hours,jobs,calls,poll):
    if not (math.isfinite(hours) and .01<=hours<=24 and type(jobs)==int and 1<=jobs<=100
            and type(calls)==int and 0<=calls<=24 and type(poll)==int and 5<=poll<=900):
        raise ValueError("Invalid bounded session budget")

def begin(db,root,hours,jobs,calls,poll):
    validate_budget(hours,jobs,calls,poll)
    previous=active(db);now=time.time()
    with db:
        # Only the process holding the crash-released reward lock invokes begin.
        # Interrupted jobs are charged and never silently rerun.
        db.execute("update jobs set state='interrupted',ended=?,reason='Interrupted; no verified receipt and no automatic replay' where state='running'",(now,))
        if previous and previous["state"] in ("running","waiting") and previous["deadline"]>now:
            sid=previous["id"]
            db.execute("update sessions set state='running',heartbeat=?,message=? where id=?",
                       (now,"Recovered original session and budget; uncertain jobs were held",sid))
            return sid
        if previous and previous["state"] in ("running","waiting"):
            db.execute("update sessions set state='expired',heartbeat=?,message='Original session deadline passed' where id=?",(now,previous["id"]))
        sid=uuid.uuid4().hex[:20]
        db.execute("insert into sessions values(?,?,?,?,?,?,?,?,?)",
                   (sid,now,now+hours*3600,jobs,calls,poll,"running",now,"Starting bounded session"))
    return sid

def stopped(root,sid):
    try:return json.loads((root/"stop.json").read_bytes()).get("session")==sid
    except (OSError,ValueError,AttributeError):return False

def stop(root):
    p=root/"status.json"
    if not p.exists():return "No active session"
    s=json.loads(p.read_bytes())
    if not s.get("session") or s.get("state") not in ("running","waiting"):return "No active session"
    put(root/"stop.json",dict(session=s["session"],requested=time.time()))
    return "Stop requested; the active bounded job may finish."

def fixed_goal():
    # Keep registry's existing Capabilities/research_intake.py distinct from our triage adapter.
    for p in (BASE/"Capabilities",GOAL):sys.path.insert(0,str(p))
    import capability_goal as cg
    return cg

def triage():
    path=HERE/"research_intake.py"
    if not path.exists():return None
    spec=importlib.util.spec_from_file_location("reward_research_intake",path)
    mod=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=mod
    spec.loader.exec_module(mod)
    return mod

def critical_options():
    """Identify potentially unstudied observations without claiming they are eligible/effective."""
    inbox=BASE/"Laboratory"/"Orchestrator Tuning"/"Trial observations"
    dbpath=GOAL/"var"/"designer_critical"/"goals.sqlite"
    studies={}
    if dbpath.exists():
        with sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True,timeout=5) as db:
            if db.execute("select 1 from sessions where state in ('running','paused','resource hold')").fetchone():return []
            if db.execute("select 1 from studies where state='open'").fetchone():return []
            studies=dict(db.execute("select family,state from studies"))
    pending=[]
    for p in sorted(inbox.glob("*.json"))[:40]:
        if p.is_symlink() or p.stat().st_size>100000:continue
        try:
            raw=json.loads(p.read_bytes());identity=digest([ast.dump(ast.parse(raw["baseline"])),raw["public"],raw["hidden"]])
            if identity not in studies:
                pending.append((identity,sha(p)))
            elif studies[identity]=="finished" and identity+"-replica" not in studies:
                prior=BASE/"Laboratory"/"Orchestrator Tuning"/"Critical trials"/identity/"evidence.json"
                if prior.is_file() and json.loads(prior.read_bytes())["stages"]["decision"]["decision"]=="reject":
                    pending.append((identity+"-replica",sha(p)))
        except (OSError,ValueError,SyntaxError,KeyError,TypeError):continue
    if not pending:return []
    return [dict(route="critical",id="critical:"+digest(pending),title="Critical research on unseen or rejected observations",
                 score=110.,estimated_seconds=300,source_pending=pending,reserved=3)]

def goal_options():
    cg=fixed_goal()
    with resources.reserve(cg.e.RUNTIME,"goal-engine","Reward prospect scan"),cg.e.database(cg.RUNTIME) as db:
        completed=cg.completed_sources(cg.RUNTIME,db)
        lead=cg.reg.intake.plan(completed)["selected"]
        if lead is None:return []
        bundle=cg.recipe("research-discovery",completed)
        key="goal:"+digest([lead["id"],lead["source_sha"]])
        return [dict(id=key,route="goal",title="Research to verified code: "+lead["title"][:160],
                     score=46.,estimated_seconds=90,source_id=lead["id"],source_hash=lead["source_sha"],
                     completed=completed,bundle=bundle,pins=cg.pins(bundle),reserved=0)]

def followup_options(db):
    items=[]
    for row in db.execute("select id,proof from jobs where route='critical' and state='verified'"):
        try:
            p=Path(row["proof"])
            result=json.loads(p.read_bytes())["result"]
            if not (result["decision"]=="accept for review" or result.get("summary",{}).get("stress_failures")):continue
            key="followup:"+digest([row["id"],result["proofs"]])
            items.append(dict(id=key,route="followup",title="Independent follow-up to critical research "+result["study"][:16],
                              score=85.,estimated_seconds=120,reserved=0,parent=row["id"]))
        except (OSError,ValueError,TypeError,KeyError):continue
    return items

def opportunities(db,model_budget):
    session=active(db)
    triage_count=db.execute("select count(*) from jobs where session=? and route='research'",(session["id"],)).fetchone()[0] if session else 0

    items=[];warnings=[]
    for route,collect in [("goal",goal_options),("followup",lambda:followup_options(db)),("critical",critical_options if model_budget>=3 else lambda:[])]:
        try:items.extend(collect())
        except Exception as exc:warnings.append(route+": "+str(exc)[:200])
    try:
        m=triage()
        if m:
            leads=m.collect(BASE,RESEARCH)
            for lead in leads[:1000]:
                if lead.get("kind")!="research":continue
                experiment=differential.candidate(lead)
                if experiment:items.append(experiment)
                if triage_count<16:items.append(dict(lead,route="research",reserved=0))
            if triage_count>=16:warnings.append("Metadata triage capped at 16 leads per shift; waiting for engineering work")
        else:warnings.append("Research triage adapter not installed")
    except Exception as exc:warnings.append("Research intake: "+str(exc)[:200])
    seen={r[0] for r in db.execute("select id from jobs")}
    seen_methods=set()
    for row in db.execute("select candidate from jobs where route='experiment'"):
        try:seen_methods.add(differential.historical_method(json.loads(row[0])))
        except (TypeError,ValueError,AttributeError):continue
    eligible=[]
    for c in items:
        try:
            if c["route"] not in ("goal","critical","followup","research","experiment") or not isinstance(c["id"],str) or len(c["id"])>128 or c["id"] in seen:continue
            if c["route"]=="experiment" and c.get("method") in seen_methods:continue
            if not isinstance(c["title"],str) or not 1<=len(c["title"])<=500:continue
            if not 0<c["score"]<=200 or not 1<=c["estimated_seconds"]<=900:continue
            if c["reserved"]>model_budget:continue
            # Expected utility density, with an uncertainty/effort penalty; never a reward-credit value.
            c["priority"]=round(float(c["score"])/math.sqrt(float(c["estimated_seconds"])),6)
            eligible.append(c)
        except (KeyError,TypeError,ValueError):continue
    return sorted(eligible,key=lambda c:(c["route"]=="research",-c["priority"],c["id"])),warnings

def admission(c,root):
    r=resources.readings(root)
    if c["route"]=="critical":
        cg=fixed_goal()
        try:cg.e.coder.guard(True)
        except cg.e.coder.models.ResourceWait as exc:return str(exc)
        r["vram"]=cg.e.coder.models.free_vram()
        if resources.gpu_owner(cg.e.coder.ROOT):return "GPU lane busy"
        try:
            with resources.reserve(cg.e.coder.ROOT,"worker","Reward preflight"):pass
        except resources.Occupied:return "Foreground worker busy"
    return resources.shortage(r,dict(ram=4096 if c["reserved"] else 2048,disk=256,vram=3500),bool(c["reserved"]))

def file_proof(paths):
    return {str(Path(p).resolve()):sha(p) for p in paths}

def goal_job(c,out):
    cg=fixed_goal()
    with resources.reserve(cg.e.RUNTIME,"goal-engine","Reward Engine reviewed discovery"),cg.e.database(cg.RUNTIME) as db:
        cg.e.coder.guard(True)
        completed=cg.completed_sources(cg.RUNTIME,db)
        if completed!=c["completed"] or cg.recipe("research-discovery",completed)!=c["bundle"]:raise ValueError("Chosen source changed")
        goal=cg.submit(db,c["bundle"],c["pins"])
        for _ in range(len(c["bundle"]["tasks"])):
            result=cg.work(cg.RUNTIME,db,goal)
            if result=="complete":break
            if not result.startswith("verified:"):return dict(status="held",reason=result,calls=0,tokens=0)
        _,bundle,rows=cg.reconcile(cg.RUNTIME,db,goal)
        if not all(r["state"]=="verified" for r in rows.values()):return dict(status="held",reason="Incomplete Goal Engine proof",calls=0,tokens=0)
        from discovery_export import export
        creation=export(cg.RUNTIME,db,goal)
        if not creation:raise ValueError("Missing review artifact")
        files=[Path(json.loads(r["evidence"])["path"]) for r in rows.values()]
        target=cg.BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"/"creations"/("Research Discovery "+goal)
        files.extend(target.glob("*.py"));files.append(target/"Evidence.json")
        return dict(status="verified",reason="Review candidate: independent discovery, experiment and coding evidence",
                    calls=0,tokens=0,goal=goal,proofs=file_proof(files),creation=creation)

def critical_job(c,out,seconds):
    if not any(x["id"]==c["id"] for x in critical_options()):raise ValueError("Critical observation/history changed")
    import rd_critical as cr
    d=cr.d
    # Use the existing global critical-study ledger; preserve previous identities and
    # independent verification. The designer itself holds the Goal/worker/GPU lanes.
    with d.e.database(cr.ROOT) as db:
        db.executescript(cr.SCHEMA)
        sid=d.begin(db,OBJECTIVE,min(600,int(seconds)),1,c["reserved"],4096*c["reserved"])
        try:
            d.run(cr.ROOT,db,sid)
            view=d.export(cr.ROOT,db,sid)
            calls,tokens=d.usage(db,sid)
            result=[r for r in view["results"] if r["owner"]==sid]
            verified=[r for r in result if r["state"]=="finished" and r.get("summary") and r["done"]==r["total"]]
            if len(verified)==1:
                record=verified[0];study=db.execute("select * from studies where family=?",(record["family"],)).fetchone()
                evidence=d.verify_finished(d.investigation(cr.ROOT,db,sid,study),study)
                decision=evidence["stages"]["decision"]["decision"]
                path=cr.LAB/record["family"]/"evidence.json"
                files=[path,d.note_file(record["family"])]
                files.extend(d.folder_for(record["family"])/n for n in evidence["artifacts"])
                why="Review candidate: independent critical-stress checks passed" if decision=="accept for review" else "Verified experiment: "+decision+"; not a promoted gain"
                return dict(status="verified",reason=why,calls=calls,tokens=tokens,proofs=file_proof(files),decision=decision,study=record["family"],summary=record["summary"])
            return dict(status="held",reason=view["message"],calls=calls,tokens=tokens,study_session=sid)
        finally:
            s=d.rd.session(db,sid)
            if s["state"] in ("running","resource hold","paused"):
                d.rd.control(db,sid,"stop")

def followup_job(c,out):
    cg=fixed_goal()
    import critical_evidence_queue as q
    with resources.reserve(cg.e.RUNTIME,"goal-engine","Reward evidence followup"),resources.reserve(cg.e.coder.ROOT,"worker","Reward evidence followup"):
        cg.e.coder.guard(True)
        results=q.build()
    new=[r for r in results if r["status"] in ("queued","replication held")]
    if not new:return dict(status="held",reason="No new independently confirmed follow-up",calls=0,tokens=0)
    files=[q.RECEIPTS/(r["id"]+".json") for r in new]
    for r in new:
        if r.get("output"):
            files.append(BASE/r["output"])
    return dict(status="verified",reason="Verified evidence follow-up: "+str(len(new))+" new queue/replication decisions",
                calls=0,tokens=0,proofs=file_proof(files),decisions=[{k:r[k] for k in ("id","name","status")} for r in new])

def dispatch(c,out,seconds):
    if c["route"]=="experiment":return differential.run(BASE,RESEARCH,c,out,triage())
    if c["route"]=="research":
        m=triage()
        if not m:raise ValueError("Triage adapter unavailable")
        result=m.run(BASE,RESEARCH,c,out)
        if result.get("status")=="verified" and not m.verify(out):raise ValueError("Research triage independent verification failed")
        result=dict(result,calls=0,tokens=0)
        result.setdefault("reason","Verified source-backed metadata triage; paper claims not validated")
        return result
    if c["route"]=="goal":return goal_job(c,out)
    if c["route"]=="followup":return followup_job(c,out)
    if c["route"]=="critical":
        fixed_goal()
        return critical_job(c,out,seconds)
    raise ValueError("Unregistered route")

def sealed(out,c,r):
    # No self-declared reward: only accept allowed statuses and exact evidence.
    if r.get("status") not in ("verified","held","failed"):raise ValueError("Invalid adapter outcome")
    if type(r.get("calls")) is not int or not 0<=r["calls"]<=c["reserved"]:raise ValueError("Model-call accounting failed")
    if type(r.get("tokens")) is not int or not 0<=r["tokens"]<=4096*c["reserved"]:raise ValueError("Token accounting failed")
    if r["status"]=="verified" and c["route"] not in ("research","experiment") and not r.get("proofs"):raise ValueError("Missing independent evidence")
    for path,h in r.get("proofs",{}).items():
        p=Path(path).resolve()
        if not p.is_relative_to(BASE.resolve()) or sha(p)!=h:raise ValueError("Proof changed")
    files={str(p.relative_to(out)):sha(p) for p in sorted(out.rglob("*")) if p.is_file() and not p.is_symlink() and p.name!="Reward Receipt.json"}
    if r["status"]=="verified" and c["route"] in ("research","experiment") and not files:raise ValueError("Missing triage receipts")
    if r["status"]=="verified" and c["route"]=="experiment" and not differential.verify(out,triage(),c):raise ValueError("Missing verified experiment evidence")
    proof=out/"Reward Receipt.json"
    put(proof,dict(candidate=c,result=r,files=files,engine_sha=sha(Path(__file__))))
    return str(proof)

def verify_receipt(root,r):
    try:
        p=Path(r["proof"]).resolve()
        if not p.is_relative_to((root/"jobs").resolve()) or p.name!="Reward Receipt.json" or sha(p)!=r["proof_sha"]:return False
        doc=json.loads(p.read_bytes())
        if doc["candidate"]["id"]!=r["id"] or digest(doc["candidate"])!=digest(json.loads(r["candidate"])) or doc["result"]["status"]!="verified":return False
        for name,h in doc["files"].items():
            q=(p.parent/name).resolve()
            if not q.is_relative_to(p.parent) or sha(q)!=h:return False
        for name,h in doc["result"].get("proofs",{}).items():
            q=Path(name).resolve()
            if not q.is_relative_to(BASE.resolve()) or sha(q)!=h:return False
        if r["route"]=="research":
            m=triage()
            if not m or not m.verify(p.parent):return False
        if r["route"]=="experiment" and not differential.verify(p.parent,triage(),doc['candidate']):return False
        return doc["engine_sha"]==sha(Path(__file__))
    except (OSError,KeyError,TypeError,ValueError,AttributeError):return False

def attempt(db,root,sid,c,seconds):
    out=root/"jobs"/digest(c["id"])[:24]
    out.mkdir(parents=True,exist_ok=True)
    with db:
        db.execute("insert into jobs(id,session,route,title,candidate,score,state,started,ended,reserved,calls,tokens,proof,reason) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (c["id"],sid,c["route"],c["title"],json.dumps(c,allow_nan=False),c["priority"],"running",time.time(),None,
                    c["reserved"],c["reserved"],4096*c["reserved"],None,"Attempt reserved; unknown usage charged"))
    state(db,root,sid,"running","Running: "+c["title"])
    try:
        r=dispatch(c,out,seconds)
        proof=sealed(out,c,r)
        with db:
            db.execute("update jobs set state=?,ended=?,calls=?,tokens=?,proof=?,reason=?,proof_sha=? where id=?",
                    (r["status"],time.time(),r["calls"],r["tokens"],proof,str(r.get("reason",r["status"]))[:500],sha(proof),c["id"]))
    except Exception as exc:
        with db:
            db.execute("update jobs set state='failed',ended=?,reason=? where id=?",
                       (time.time(),(type(exc).__name__+": "+str(exc))[:500],c["id"]))

def wait(root,sid,seconds,deadline):
    until=min(time.time()+seconds,deadline)
    while time.time()<until and not stopped(root,sid):
        time.sleep(min(2,max(0,until-time.time())))

def readiness(root):
    p=HERE/"capability_catalog.py"
    if not p.exists():return
    try:
        result=subprocess.run([sys.executable,"-B",str(p),"status"],capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode or len(result.stdout)>1000000:return
        d=json.loads(result.stdout)
        put(root/"Capability Readiness.json",{k:d[k] for k in ("fingerprint","registered","proved","historical_only","unverified")})
    except (OSError,ValueError,KeyError,subprocess.TimeoutExpired):pass

def run(root,hours,jobs,calls,poll,once=False):
    root.mkdir(exist_ok=True,parents=True)
    try:
        with resources.reserve(root,"reward","Reward Engine"),database(root) as db:
            sid=begin(db,root,hours,jobs,calls,poll)
            state(db,root,sid,"running","Checking readiness and historical evidence")
            readiness(root)
            # Recheck previous verified artifact bytes only during a new session/resume;
            # keep invalid historical records; never reward or replay stale evidence.
            for r in db.execute("select * from jobs where state='verified'").fetchall():
                if not verify_receipt(root,r):
                    with db:db.execute("update jobs set state='stale',reason='Evidence changed or unavailable; withheld' where id=?",(r["id"],))
            while True:
                s=active(db);left=s["deadline"]-time.time()
                view=status(db,root)
                if stopped(root,sid):return state(db,root,sid,"stopped","Stop requested; no further jobs")
                if left<=0:return state(db,root,sid,"expired","Time budget ended")
                if view["attempted"]>=s["max_jobs"]:return state(db,root,sid,"complete","Attempt budget reached")
                candidates,warnings=opportunities(db,s["max_calls"]-view["model_calls"])
                chosen=None;holds=[]
                for c in candidates:
                    if left<max(5,c["estimated_seconds"]):
                        holds.append("Insufficient time for "+c["route"]);continue
                    try:hold=admission(c,root)
                    except Exception as exc:hold=str(exc)
                    if hold:holds.append(c["route"]+": "+hold);continue
                    chosen=c;break
                if chosen is not None:
                    if stopped(root,sid):return state(db,root,sid,"stopped","Stop requested before dispatch")
                    left=s["deadline"]-time.time()
                    if left<max(5,chosen["estimated_seconds"]):continue
                    attempt(db,root,sid,chosen,left)
                    state(db,root,sid,"running","Completed attempt; reassessing remaining opportunities")
                    if once:return state(db,root,sid,"complete","One bounded attempt finished")
                else:
                    message="No new runnable opportunity. "+("; ".join(dict.fromkeys(warnings+holds)))[:750]
                    if once:return state(db,root,sid,"complete",message)
                    state(db,root,sid,"waiting",message)
                    wait(root,sid,s["poll"],s["deadline"])
    except resources.Occupied:
        return {"state":"busy","message":"An existing Reward Engine session owns the lock; no duplicate run"}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state",type=Path,default=STATE)
    sub=ap.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("run");p.add_argument("--hours",type=float,default=8)
    p.add_argument("--max-jobs",type=int,default=30);p.add_argument("--max-model-calls",type=int,default=0)
    p.add_argument("--poll-seconds",type=int,default=120);p.add_argument("--once",action="store_true")
    for name in ("status","stop","verify"):sub.add_parser(name)
    a=ap.parse_args();root=a.state.resolve()
    if a.cmd=="run":result=run(root,a.hours,a.max_jobs,a.max_model_calls,a.poll_seconds,a.once)
    elif a.cmd=="stop":result={"message":stop(root)}
    elif a.cmd=="status":
        try:result=json.loads((root/"status.json").read_bytes())
        except FileNotFoundError:result={"state":"not started","message":"No Reward Engine run yet"}
    else:
        with database(root) as db:
            verified=db.execute("select * from jobs where state='verified'").fetchall()
            details={r["id"]:verify_receipt(root,r) for r in verified}
            result=dict(verified=sum(details.values()),checked=len(details),details=details)
    print(json.dumps(result,indent=2,ensure_ascii=False),flush=True)

if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")

