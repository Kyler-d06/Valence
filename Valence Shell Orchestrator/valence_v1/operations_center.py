"""Local control-plane projections. No request-supplied code, paths, prompts or role definitions."""
import json
import threading

import operations as ops
import operations_shift as shift


def snapshot(s,db):
    workers=[]
    for profile in db.execute("select * from ops_profiles order by role"):
        name=profile["worker"]
        history=dict(db.execute("""select state,count(*) from ops_claims join runs using(job,step,number)
                                where worker=? group by state""",(name,)))
        failed=history.get("failed",0)+history.get("interrupted",0)
        state="running" if history.get("running") else "available" if profile["available"] else "blocked"
        workers.append(dict(profile,state=state,capabilities=[k for k,v in ops.OFFERS.items() if name in v],
                      history=history,recommendation="Review interrupted or failed receipts" if failed else ""))
    claims=[dict(r) for r in db.execute("""select c.*,r.state,r.error,r.started,r.ended,r.meters
             from ops_claims c join runs r using(job,step,number) order by c.rowid desc limit 50""")]
    for c in claims:
        c["decision"]=json.loads(c["decision"])
        c["meters"]=json.loads(c["meters"])
        if c["error"]:
            c["cause"]=ops.failure(c["error"])
    sessions=[shift.report(s,db,r[0]) for r in db.execute("select id from ops_sessions order by started desc limit 4")]
    tools=[dict(row,manifest=ops.manifest(row["name"])) for row in db.execute("select * from ops_tools")]
    return dict(health=health(db),methods=method_cards(s,db),workers=workers,assignments=claims,sessions=sessions,tools=tools,
                events=[dict(r) for r in db.execute("select * from ops_events order by id desc limit 60")])


def command(s,db,d,lock):
    op=d["op"]
    if op=="operations":
        return snapshot(s,db)
    if op=="session-stop":
        return dict(state=shift.stop(s,d["id"]))
    if op=="session-status":
        return shift.report(s,db,d["id"])
    if op=="operation-evidence":
        row,runs=s.read(db,d["job"])
        if not any(t["capability"].startswith("ops.") for t in json.loads(row["plan"])["tasks"]):
            raise ValueError("Choose an operations job")
        return dict(pins=json.loads(row["pins"]),steps=[dict(step=r["step"],number=r["number"],
                 status=r["state"],error=r["error"],input=r["input"],seal=r["seal"],
                 output=json.loads(r["output"] or "{}"),meters=json.loads(r["meters"])) for r in runs])
    if op!="session-start":
        raise ValueError("Unknown operations request")
    if set(d)!={"op","seed","policy"}:
        raise ValueError("Only a bounded pilot can start from Command Center")
    if not lock.acquire(False):
        raise ValueError("A shift is active")
    try:
        key=shift.start(s,seed=d["seed"],policy=d["policy"])
        def run():
            try:
                shift.resume(s,key)
            finally:
                lock.release()
        threading.Thread(target=run,daemon=True).start()
        return dict(id=key)
    except Exception:
        lock.release()
        raise


def method_cards(s,db,term=""):
    """Project only current method evidence. Keep disagreeing observations visible."""
    found=[]
    seen=set()
    for fact in db.execute("""select * from facts where kind='method' and topic like ?
            order by rowid desc limit 48""",("%"+term[:60]+"%",)):
        body=json.loads(fact["body"])
        identity=(fact["topic"],body["source"],fact["status"],body["claim"])
        if identity in seen:
            continue
        current=False
        try:
            row,runs=s.read(db,body["job"])
            proof=db.execute("select * from outcomes where job=?",(body["job"],)).fetchone()
            if proof:
                import mission_status
                receipt=next(r for r in runs if r["step"]=="retain" and r["seal"]==body["proof"])
                methods=json.loads(receipt["output"])["payload"]["methods"]
                current=(any(dict(item,job=row["id"],proof=receipt["seal"],authority="observation only")==body
                             and item["status"]==fact["status"] and item["topic"]==fact["topic"] for item in methods)
                         and mission_status.validity(s,db,dict(proof,state=row["state"]),row,runs)=="Inputs unchanged")
        except (ValueError,KeyError,StopIteration,OSError):
            pass
        if current:
            seen.add(identity)
        found.append(dict(body,status=fact["status"] if current else "stale",authority="observation only"))
    for item in found:
        item["conflict"]=any(x["topic"]==item["topic"] and {x["status"],item["status"]}=={"verified","regressed"}
                             for x in found)
        item["recheck"]=item["status"]!="verified" or item["conflict"]
    return found


def health(db):
    """Rank observed failures and slow work from the shared ledger without opening any source."""
    import team_review_tools as tools
    limits=500
    rows=db.execute("""select r.step,r.state,r.error,r.started,r.ended,r.job from runs r
            where ended is not null order by r.rowid desc limit ?""",(limits,)).fetchall()
    samples=[]
    counts={}
    for step,state,error,start,end,job in rows:
        if end>=start:
            samples.append(f"{step},{end-start},s")
        if state not in ("failed","interrupted"):
            continue
        cause=ops.failure(error or state)
        packet=counts.setdefault((step,cause),dict(step=step,cause=cause,occurrences=0,
                      latest_job=job,confidence="observed state, inferred cause",
                      acceptance="Replay under the same grant. Check completed receipts and unchanged inputs."))
        packet["occurrences"]+=1
    verdict,measurements=tools.data("\n".join(samples))
    return dict(sample=len(rows),latency_state=verdict,mean_ms=measurements["means"],
                issues=sorted(counts.values(),key=lambda r:-r["occurrences"])[:10])
