"""Goal Engine: opt-in cross-subsystem capability coordinator.
Uses existing SQLite/task state and shared goal lock. Does not modify the existing goal engine or schedule.
"""
from __future__ import annotations
import argparse,json,hashlib,re,sys,time,uuid
from pathlib import Path
import goal_engine as e
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
CAP=BASE/"Capabilities"
sys.path.insert(0,str(CAP))
import registry as reg
RUNTIME=HERE/"var"/"capability_goals"
SCHEMA_VERSION=1
RECIPES={"reasoning-review":"Verify supplied matrix state transitions.","budget-review":"Verify bounded workload allocation.","system-review":"Review source-only deterministic reasoning and allocation."}
ALIASES={"reasoning review":"reasoning-review","budget review":"budget-review","system review":"system-review"}

def task(i,c,p=None,depends=(),priority=5):
    return {"id":i,"capability":c,"params":p or {},"depends":list(depends),"priority":priority}
def recipe(key,completed=()):
    if key not in RECIPES:raise ValueError("This recipe needs evidence or a runtime not distributed")
    trace=task("trace","reasoning.trace",{"initial":[2,0],"matrices":[[[1,0],[0,1]]]},priority=8)
    allocation=task("allocation","experimenter.allocate",{"budget":12,"tasks":[{"id":"source_audit","cost":3,"value":5},{"id":"artifact_audit","cost":4,"value":7}]},priority=5)
    return {"name":key,"objective":RECIPES[key],"tasks": [trace] if key=="reasoning-review" else [allocation] if key=="budget-review" else [trace,allocation]}
def check_bundle(b):
    if type(b)!=dict or set(b)!={"name","objective","tasks"} or type(b["name"])!=str or not 1<=len(b["name"])<=80 or type(b["objective"])!=str or not 1<=len(b["objective"])<=500 or type(b["tasks"])!=list or not 1<=len(b["tasks"])<=24:raise ValueError("Invalid capability goal")
    ids=set();unique=set()
    for t in b["tasks"]:
        if type(t)!=dict or set(t)!={"id","capability","params","depends","priority"}:raise ValueError("Invalid task")
        i=t["id"]
        if type(i)!=str or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,49}",i) or i in ids or t["capability"] not in reg.REGISTRY or type(t["priority"])!=int or not 1<=t["priority"]<=10 or type(t["depends"])!=list or any(type(v)!=str for v in t["depends"]) or len(set(t["depends"]))!=len(t["depends"]):raise ValueError("Unknown or duplicate milestone/capability")
        ids.add(i);reg.REGISTRY[t["capability"]].validate(t["params"])
        key=e.digest([t["capability"],t["params"]])
        if key in unique:raise ValueError("Duplicate work")
        unique.add(key)
    left={t["id"]:set(t["depends"]) for t in b["tasks"]};seen=set()
    if any(not ds<=ids for ds in left.values()):raise ValueError("Unknown dependency")
    while left:
        ready={i for i,ds in left.items() if ds<=seen}
        if not ready:raise ValueError("Dependency cycle")
        for i in ready:del left[i]
        seen|=ready
    return b
def pins(b):
    return {"coordinator":e.sha(Path(__file__)),"goal_engine":e.sha(HERE/"goal_engine.py"),"tasks":{t["id"]:reg.REGISTRY[t["capability"]].pins(t["params"]) for t in b["tasks"]}}
def submit(db,b,expected=None):
    check_bundle(b);now=pins(b)
    if expected is not None and expected!=now:raise ValueError("Draft or source changed")
    g=e.digest({"bundle":b,"pins":now})[:20]
    with db:
        old=db.execute("select bundle,pins from goals where id=?",(g,)).fetchone()
        if old:
            if json.loads(old["bundle"])!=b or json.loads(old["pins"])!=now:raise ValueError("Goal identity collision")
            return g
        db.execute("insert into goals(id,bundle,pins,created) values(?,?,?,?)",(g,json.dumps(b),json.dumps(now),time.time()))
        db.executemany("insert into tasks(goal,id,state) values(?,?,'queued')",[(g,t["id"]) for t in b["tasks"]])
    return g
def accepted(root,g,t,row,p):
    try:
        z=json.loads(row["evidence"]);path=e.inside(Path(z["path"]),root/"receipts")
        if e.sha(path)!=z["sha"]:return False
        return reg.verify_receipt(reg.REGISTRY[t["capability"]],t["params"],e.read(path),g,t["id"],str(row["attempts"]),p["tasks"][t["id"]])
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return False
def reconcile(root,db,g):
    x,b,rows=e.inspect(db,g);p=json.loads(x["pins"]);mapping={t["id"]:t for t in b["tasks"]}
    current={"coordinator":e.sha(Path(__file__)),"goal_engine":e.sha(HERE/"goal_engine.py"),"tasks":{}}
    for t in b["tasks"]:
        try:current["tasks"][t["id"]]=reg.REGISTRY[t["capability"]].pins(t["params"])
        except (OSError,ValueError,KeyError,TypeError):current["tasks"][t["id"]]=None
    with db:
        for i,row in rows.items():
            if row["state"]=="running":e.set_state(db,g,i,"interrupted","Previous attempt interrupted; never replay automatically")
            elif row["state"] in ("queued","verified"):
                same=current is not None and current["coordinator"]==p["coordinator"] and current["goal_engine"]==p["goal_engine"] and current["tasks"][i]==p["tasks"][i]
                if not same or row["state"]=="verified" and not accepted(root,g,mapping[i],row,p):e.set_state(db,g,i,"stale","Source or independent evidence changed")
        while True:
            _,_,rows=e.inspect(db,g)
            bad=[i for i,row in rows.items() if row["state"]=="verified" and any(rows[d]["state"]!="verified" for d in mapping[i]["depends"])]
            if not bad:break
            for i in bad:e.set_state(db,g,i,"stale","Dependency proof invalid")
    return e.inspect(db,g)
def work(root,db,g):
    x,b,rows=reconcile(root,db,g);p=json.loads(x["pins"])
    if x["paused"]:return "paused"
    t=e.pick(b,rows)
    if t is None:return "complete" if all(r["state"]=="verified" for r in rows.values()) else "held: no eligible milestones"
    i=t["id"];attempt=str(rows[i]["attempts"]+1)
    with db:
        db.execute("update tasks set attempts=attempts+1 where goal=? and id=?",(g,i));e.set_state(db,g,i,"running")
    try:
        c=reg.REGISTRY[t["capability"]];receipt=reg.make_receipt(c,t["params"],g,i,attempt,p["tasks"][i])
        dest=root/"receipts";dest.mkdir(exist_ok=True);path=dest/(g+"-"+i+"-"+attempt+".json")
        if path.exists():raise ValueError("Existing attempt receipt; no duplicate")
        e.atomic(path,receipt);evidence={"path":str(path),"sha":e.sha(path)}
        if e.sha(Path(__file__))!=p["coordinator"] or e.sha(HERE/"goal_engine.py")!=p["goal_engine"] or not accepted(root,g,t,{"evidence":json.dumps(evidence),"attempts":int(attempt)},p):raise ValueError("Receipt recheck failed")
        with db:e.set_state(db,g,i,"verified","Independent checks passed; review-only",evidence)
        return "verified: "+i
    except Exception as ex:
        with db:e.set_state(db,g,i,"failed",type(ex).__name__+": "+str(ex))
        return "failed: "+i+": "+str(ex)
def report(root,db,g):
    _,b,rows=reconcile(root,db,g);lines=[b["name"],b["objective"],"",f"Verified: {sum(r['state']=='verified' for r in rows.values())}/{len(rows)}","Local CPU capabilities; zero model calls during execution. No deployment authority.",""]
    for t in b["tasks"]:
        r=rows[t["id"]];lines.append(r["state"].upper()+": "+reg.REGISTRY[t["capability"]].title+" | "+str(r["reason"] or ""))
        if r["state"]=="verified":
            z=e.read(Path(json.loads(r["evidence"])["path"]));v=z["result"]
            if isinstance(v.get("checks"),list):lines.append(f"  {len(v['checks'])} independent checks")
            elif "artifacts" in v:lines.append(f"  {len(v['artifacts'])} pinned code artifacts")
            elif "states" in v:lines.append(f"  Final state {v['states'][-1]}")
            elif "cases" in v and isinstance(v["cases"],list):
                lines.append("  "+str(len(v["cases"]))+" real-file scenarios; "+str(reg.progress.aggregate(reg.progress.event_rows(v))))
            elif "artifact_hash" in v:lines.append(f"  New helper: {v['passed']}/{v['checks']} independent tests; SHA-256 {v['artifact_hash']}")
            elif "leads" in v:lines.append(f"  {len(v['leads'])} verified source leads; selected "+str(v["selected"]["title"] if v["selected"] else "none"))
            elif "rows" in v and "invalid_held" in v:
                a=sum(r["baseline_bytes"] for r in v["rows"]);z=sum(r["candidate_bytes"] for r in v["rows"]);lines.append(f"  CPU payload {a} -> {z} bytes; {sum(r['candidate_bytes']>r['baseline_bytes'] for r in v['rows'])} memory regressions; {v['invalid_held']} invalid requests held")
            elif "rows" in v and v.get("scope","").startswith("declared finite"):
                lines.append("  "+str(reg.reachability.oracle(reg.reachability.records(v))))
            else:lines.append("  "+json.dumps(v,ensure_ascii=False)[:500])
    text="\n".join(lines);(root/"Latest Capability Result.txt").write_text(text,encoding="utf8");return text
def completed_sources(root,db):
    done=set()
    for row in db.execute("select id,bundle from goals").fetchall():
        if json.loads(row["bundle"])["name"]!="research-discovery":continue
        # Historical exports are a dedup marker, not current promotion proof. A new
        # verifier version invalidates old live receipts, but should not repeat an idea.
        g=row["id"];target=BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"/"creations"/("Research Discovery "+g)
        f=target/"Evidence.json"
        if f.is_file():
            try:
                saved=e.read(f);rs=saved["receipts"];lead=rs["discovery"]["result"]["selected"]
                code=next(target.glob("*.py"))
                if saved["goal"]==g and set(rs)=={"discovery","experiment","creation"} and all(r["goal_id"]==g and r["task_id"]==i and r["status"]=="verified_review_only" and r["promoted"] is False and r["result_hash"]==reg.digest(r["result"]) for i,r in rs.items()) and e.sha(code)==saved["artifact_sha"]==rs["creation"]["result"]["artifact_hash"] and any(r["id"]==lead["id"] and r["source_sha"]==lead["source_sha"] for r in reg.intake.collect()):done.add(lead["id"])
            except (OSError,ValueError,KeyError,TypeError,StopIteration):pass
        else:
            _,_,tasks=reconcile(root,db,g)
            if all(t["state"]=="verified" for t in tasks.values()):
                r=e.read(Path(json.loads(tasks["discovery"]["evidence"])["path"]))
                if r["result"]["selected"]:done.add(r["result"]["selected"]["id"])
    return sorted(done)
def draft(objective,completed=()):
    if not isinstance(objective,str) or not 1<=len(objective.strip())<=300:raise ValueError("Goal required")
    normalized=" ".join(objective.casefold().split()).strip(".!?")
    key=ALIASES.get(normalized);method="deterministic";usage=0;calls=0
    if not key:
        # This route can interpret only approved recipe IDs and never queues automatically.
        if re.search(r"\b(delete|deploy|install|send|purchase|pay|trade|hack|disable|bypass|schedule|rewrite|modify|execute|upload|download)\b",objective,re.I):raise ValueError("Unsupported goal; no plan submitted")
        model=e.coder.models;from coding import workshop
        p=model.MODELS/"Ternary-Bonsai-2-4B-PTQ1_0.gguf";model.PINS[p]="56711263ec9a9ffeaa74a3a0e58dece8127cf9268404746c721113ca76994d60";model.PROFILES["4b"]=(p,None)
        from contextlib import closing
        with e.resources.reserve(e.coder.ROOT,"worker","Capability goal interpretation"),e.resources.reserve(e.coder.ROOT,"gpu","Capability goal interpretation"),closing(model.Lane()) as lane:
            e.coder.guard(True)
            if (e.resources.readings(e.coder.ROOT).get("ram") or 0)<4096 or (model.free_vram() or 0)<3500:raise model.ResourceWait("Small model resource wait")
            schema={"type":"object","properties":{"recipe":{"type":"string","enum":list(RECIPES)+["HOLD"]}},"required":["recipe"],"additionalProperties":False}
            raw,event=workshop.answer(lane,"4b","Select one reviewed capability recipe only if it covers the requested goal. Otherwise HOLD. Never add tools, permissions or tasks. Return JSON.",json.dumps({"objective":objective,"recipes":RECIPES},ensure_ascii=False),limit=64,schema=schema)
            e.coder.guard(True)
            method="4b advisory";calls=1;usage=event.get("usage",{}).get("total_tokens",0)
            try:key=json.loads(raw).get("recipe") if event.get("result")=="proposed" else None
            except ValueError:key=None
    if key not in RECIPES:raise ValueError("No supported recipe; nothing queued")
    used=list(completed) if key=="research-discovery" else []
    bundle=recipe(key,used);return {"objective":objective,"method":method,"planning_calls":calls,"planning_tokens":usage,"recipe":key,"bundle":bundle,"pins":pins(bundle),"completed":used}
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument("--state",type=Path,default=RUNTIME);sub=ap.add_subparsers(dest="cmd",required=True)
    d=sub.add_parser("draft");d.add_argument("objective")
    a=sub.add_parser("approve");a.add_argument("draft_id")
    sub.add_parser("list")
    sub.add_parser("refresh-sources")
    for name in ("run","status","pause","resume"):
        a=sub.add_parser(name);a.add_argument("id")
    args=ap.parse_args();root=args.state.resolve();root.mkdir(parents=True,exist_ok=True)
    # Same Goal Engine lock as its existing CLI/overnight passes, not a parallel coordinator.
    with e.resources.reserve(e.RUNTIME,"goal-engine","Capability goals"),e.database(root) as db:
        if args.cmd=="draft":
            try:plan=draft(args.objective,completed_sources(root,db))
            except ValueError as ex:
                print("Held: "+str(ex));return
            ident=e.digest(plan)[:24];folder=root/"drafts";folder.mkdir(exist_ok=True);e.atomic(folder/(ident+".json"),plan)
            print("Draft:",ident);print("Planning:",plan["method"],"| tokens:",plan["planning_tokens"]);print(plan["bundle"]["objective"])
            for t in plan["bundle"]["tasks"]:print("-",reg.REGISTRY[t["capability"]].title)
            print("Review this plan before approving. No work queued.")
        elif args.cmd=="approve":
            if not re.fullmatch("[a-f0-9]{24}",args.draft_id):raise ValueError("Invalid draft ID")
            d=e.read(root/"drafts"/(args.draft_id+".json"))
            current=completed_sources(root,db) if d["recipe"]=="research-discovery" else []
            if e.digest(d)[:24]!=args.draft_id or d.get("completed",[])!=current or d["bundle"]!=recipe(d["recipe"],current):raise ValueError("Changed draft or completed sources")
            print("Goal:",submit(db,d["bundle"],d["pins"]))
        elif args.cmd=="refresh-sources":
            print(json.dumps(reg.intake.refresh_archives(),indent=2))
        elif args.cmd=="list":
            for r in db.execute("select id,bundle from goals order by created"):print(r["id"],json.loads(r["bundle"])["name"])
        else:
            if args.cmd in ("pause","resume"):
                with db:db.execute("update goals set paused=? where id=?",(int(args.cmd=="pause"),args.id))
            elif args.cmd=="run":
                for _ in range(24):
                    outcome=work(root,db,args.id);print(outcome,flush=True)
                    if not outcome.startswith(("verified:","failed:")):break
            print(report(root,db,args.id))
            if args.cmd=="run":
                from progress_export import export
                result=export(root,db,args.id)
                if result:print(result)
                from discovery_export import export as export_discovery
                result=export_discovery(root,db,args.id)
                if result:print(result)
if __name__=="__main__":main()
