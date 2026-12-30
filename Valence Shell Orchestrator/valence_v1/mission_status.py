"""Project the work ledger into a review queue. Nothing here grants execution or approval."""
import json
from pathlib import Path
import work_compiler as compiler
from engineering import digest,sha,BASE

def validity(s,db,m,row,runs):
    if m["state"] not in ("review","approved_for_review_copy") or row["reason"] not in ("release",""):
        return "No release"
    if not m["verified"]:return "No current proof"
    if digest([r["seal"] for r in runs])!=m["evidence"]:return "Receipts changed"
    try:
        plan,out,_,_=s.audit(row,runs)
        if len(out)!=len(plan["tasks"]):return "Incomplete evidence"
        # The graph is append-only. Bind to the original verified observation, never
        # a later failed replay over modified files.
        proof=db.execute("""select pins from facts where kind='mission' and status='verified'
          and json_extract(body,'$.job')=? and json_extract(body,'$.proof')=? order by rowid limit 1""",
          (m["job"],m["evidence"])).fetchone()
        if not proof:return "Missing observation"
        stored=json.loads(proof[0])
        artifacts=s.root/"artifacts"/m["job"]
        expected={str(p):sha(p) for p in artifacts.glob("*") if p.is_file() and p.resolve()==p}
        if stored!=json.loads(row["pins"])|expected:return "Artifacts changed"
        for step in out.values():
            for note in step.get("notes",[]):
                path=BASE/"Knowledge"/note["note"]
                if path.resolve()!=path or not path.is_relative_to(BASE/"Knowledge") or sha(path)!=note["sha"]:
                    return "Evidence changed"
        return "Inputs unchanged"
    except Exception:return "Recheck required"

def investigate(reason):
    text=reason.lower()
    if "caller" in text or "binding" in text:
        return ("An alias or qualified call was missed",
            "Trace each forwarding call to its provider and test old and new names on one unseen input.")
    if any(k in text for k in ("arithmetic","behavior","output","regression")):
        return ("Underconstrained examples or incorrect branch semantics",
            "Replay the first failing input against both callers and compare the intermediate result.")
    if any(k in text for k in ("budget","search","progress")):
        return ("No public fit within the grammar or exhausted search",
            "Check the operation set and example consistency before spending another search budget.")
    if any(k in text for k in ("drift","grant","revision","snapshot")):
        return ("Inputs changed or the workspace grant expired",
            "Compare the pinned revision and current grant. Request a new preview after review.")
    if any(k in text for k in ("deadline","pressure","interrupt","time")):
        return ("Deadline expired or resources became unavailable",
            "Compare scheduler readings and interruption times with the deadline before resuming.")
    return ("Missing prerequisite or non-reproducible evidence",
        "Compare the sealed step output to a clean replay and inspect the earliest disagreement.")

def view(s,db):
    # Display a frozen historical comparison only. This file is never a routing policy.
    archive=BASE/"Laboratory/Orchestrator Tuning/Build V/study.json"
    study=None
    if archive.is_file() and archive.stat().st_size<250000:
        from hashlib import sha256
        raw=archive.read_bytes()
        if sha256(raw).hexdigest()=="ae8fb80530456b8a72aa85ea5cdddd59acd19f1392b1abd721e55dc415398ff3":
            study=json.loads(raw)["summary"]
    catalog=compiler.capability_manifest(s)
    for entry in catalog.values():
        entry["observations"]=dict(verified=0,failed=0,interrupted=0,skipped=0,semantic_rejects=0)
    missions=[]
    for x in db.execute("""select p.*,j.state,j.priority,j.deadline,j.reason,o.reward,o.next_goal,o.evidence,o.verified
        from portfolio p join jobs j on j.id=p.job left join outcomes o on o.job=p.job order by p.created desc limit 60"""):
        m=dict(x)
        row,runs=s.read(db,m["job"])
        plan=json.loads(row["plan"])
        m["proof_status"]=validity(s,db,m,row,runs)
        prior=db.execute("""select max(json_extract(body,'$.proxy_credit')) from facts
            where kind='mission' and status='verified' and json_extract(body,'$.job')=?""",(m["job"],)).fetchone()[0]
        m["historical_reward"]=prior if prior is not None else m["reward"]
        m["user_accepted"]=None
        m["review_copy_approved"]=m["state"]=="approved_for_review_copy"
        if m["proof_status"]!="Inputs unchanged":
            m["reward"]=0
            if m["verified"]:
                m["next_goal"]="Previous evidence is historical. Review the inputs and preview a new job."
        m["attempts"]=len(runs)
        m["active_step_seconds"]=round(sum(r["ended"]-r["started"] for r in runs if r["ended"]),3)
        tasks={t["id"]:t["capability"] for t in plan["tasks"]}
        for r in runs:
            key=tasks[r["step"]]
            if key not in catalog or plan["mission"]["bindings"][key]["source"]!=catalog[key]["source"]:continue
            obs=catalog[key]["observations"]
            if r["state"] in obs:obs[r["state"]]+=1
            if json.loads(r["output"] or "{}").get("accepted") is False:obs["semantic_rejects"]+=1
        missions.append(m)
    failures=[]
    for item in db.execute("select * from diagnoses order by rowid desc limit 40"):
        record=dict(item)
        record["hypotheses"],record["experiment"]=investigate(record["error"])
        failures.append(record)
    import time,outcome_policy,record_experience
    return dict(catalog=catalog,recipes=compiler.RECIPES,missions=missions,failures=failures,
        candidates=record_experience.packages(s,db),study=study,
        decisions=outcome_policy.decisions(missions,failures,time.time()),
        saved=[dict(x) for x in db.execute("select * from workflow_library order by updated desc limit 40")])
