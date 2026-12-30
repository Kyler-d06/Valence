"""Read-only evidence inventory for trusted local capabilities.

The registry says what exists; verified ledger receipts say only what was
proved for their pinned inputs, on the reviewed versions. Never execute new
work or grant permissions. Use a separate status process (no inference).
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import importlib
import json
from pathlib import Path
import re
import sqlite3
import sys

HERE=Path(__file__).resolve().parent
BASE=HERE.parent
GOAL=BASE/"Goal Engine"
VAR=GOAL/"var"
CAP=BASE/"Capabilities"
ARCHIVES=("assistant-integration-pilot","capability_goals",
          "capability_canary_final","capability_canary_v2",
          "capability_canary","research_progress_canary_final",
          "research_progress_canary")
MAX_GOALS=32
MAX_TASKS=24
MAX_RECEIPTS=96
MAX_BYTES=8*1024*1024
MAX_VERIFICATIONS=24
IDENT=re.compile(r"[a-f0-9]{20}")
TASK=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,49}")
RECEIPT=re.compile(r"[a-f0-9]{20}-[A-Za-z][A-Za-z0-9_]{0,49}-[0-9]{1,4}\.json")
NEXT={
    "experimenter.allocate":"Use for a new explicit workload, budget, constraints and value estimates.",
    "researcher.source":"Check a new versioned source; original author claim is not a reproduced result.",
    "researcher.discovery":"Choose newly pinned novel leads; hold if no validated experiment mapping.",
    "experimenter.buffer_reuse":"Compare diverse held-out CPU workloads; not a VRAM or model-accuracy claim.",
    "experimenter.reachability":"Compare new finite read-only dependency graphs; retain negative controls.",
    "experimenter.progress_trial":"Compare fresh bounded read-batch scenarios, not an arbitrary dynamic agent.",
    "coding.portfolio":"Audit new or changed artifacts; hashes alone do not prove broad coding ability.",
    "coding.progress_helper":"Verify fresh independent input cases before proposing reuse.",
    "coding.buffer_report":"Verify fresh reporting cases for measured CPU memory trade-offs.",
    "coding.reachability_report":"Verify fresh bounded graph reporting cases before reuse.",
    "reasoning.exact":"Select a reviewed formula for new valid values; check against reference.",
    "reasoning.trace":"Verify every state transition for a new bounded matrix problem.",
    "experimenter.replay":"Treat fixed-suite repeats as replication, not new transfer evidence.",
    "experimenter.fresh_transfer":"Freeze genuinely unseen families before tuning and test independently.",
    "researcher.progress_plan":"Form a measurable source-backed hypothesis; not automatic live deployment.",
    "desktop.evidence":"Review only registered controls; never infer general computer-use autonomy.",
}


def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def sha(p:Path):
    if not p.is_file() or p.stat().st_size>MAX_BYTES:
        raise ValueError("missing or oversized evidence file")
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read_json(p:Path):
    if not p.is_file() or p.stat().st_size>MAX_BYTES:
        raise ValueError("missing or oversized receipt")
    return json.loads(p.read_bytes())


def in_scope(p:Path, root:Path):
    return p.resolve()==p.absolute() and p.resolve().is_relative_to(root.resolve())


def live_wal(path:Path):
    wal=path.with_name(path.name+"-wal")
    return wal.exists() and wal.stat().st_size>0


def snapshot_fingerprint():
    """Bounded content identity, not a claim that historical evidence still works."""
    manifest={}
    for p in (CAP/"registry.py",CAP/"Capability Catalog.json",GOAL/"capability_goal.py",GOAL/"goal_engine.py"):
        manifest[str(p.relative_to(BASE))]=sha(p)
    for name in ARCHIVES:
        root=VAR/name
        db=root/"goals.sqlite"
        if not root.exists():
            continue
        if not in_scope(root,VAR):
            raise ValueError("Archive outside registered scope")
        if live_wal(db):
            # Don't inspect an inconsistent active checkpoint. Report a hold.
            manifest[str(db.relative_to(BASE))]="active-wal-held"
            continue
        if db.is_file():
            manifest[str(db.relative_to(BASE))]=sha(db)
        receiptdir=root/"receipts"
        if receiptdir.is_dir():
            if not in_scope(receiptdir,root):
                raise ValueError("Receipt folder outside archive")
            files=sorted(p for p in receiptdir.iterdir() if RECEIPT.fullmatch(p.name))
            if len(files)>MAX_RECEIPTS:
                raise ValueError("Receipt scan limit exceeded")
            for p in files:
                if not in_scope(p,receiptdir):
                    raise ValueError("Receipt path outside archive")
                manifest[str(p.relative_to(BASE))]=sha(p)
    return digest(manifest)


def trusted_registry():
    # Run in a dedicated process. The Reward Engine also has a research_intake
    # module; prioritize the established Capabilities modules without reusing
    # any conflicting imported module of that name.
    sys.path.insert(0,str(CAP))
    if "research_intake" in sys.modules and Path(sys.modules["research_intake"].__file__).resolve()!=CAP/"research_intake.py":
        raise ValueError("Use the standalone catalog status CLI (module collision)")
    m=importlib.import_module("registry")
    if Path(m.__file__).resolve()!=CAP/"registry.py":
        raise ValueError("Unexpected capability registry")
    return m


def check_receipt(reg,cap,task,row,goal,pins,archive,coordinator,engine,verify_budget):
    """Prove a row without updating the Goal Engine database."""
    outcome={"goal":goal,"task":task["id"],"archive":archive.name}
    try:
        i=task["id"]
        if not IDENT.fullmatch(goal) or not TASK.fullmatch(i):
            raise ValueError("Invalid ledger identity")
        attempt=row["attempts"]
        if type(attempt) is not int or not 1<=attempt<=9999 or row["state"]!="verified":
            raise ValueError("No recorded verified attempt")
        dest=archive/"receipts"/(goal+"-"+i+"-"+str(attempt)+".json")
        evidence=json.loads(row["evidence"])
        if Path(evidence["path"]).resolve()!=dest.resolve() or not in_scope(dest,archive/"receipts"):
            raise ValueError("Receipt path mismatch")
        h=sha(dest)
        if h!=evidence["sha"]:
            raise ValueError("Ledger receipt SHA-256 mismatch")
        r=read_json(dest)
        expected=pins["tasks"][i]
        # Structural/historical integrity, not present-day applicability.
        if not (r["version"]==1 and r["capability"]==cap.key
                and r["sector"]==cap.sector and r["goal_id"]==goal
                and r["task_id"]==i and r["attempt_id"]==str(attempt)
                and r["input_hash"]==digest(task["params"])
                and r["source_pins"]==expected
                and r["result_hash"]==digest(r["result"])
                and r["status"]=="verified_review_only" and r["promoted"] is False
                and r["model_calls"]==r["tokens"]==0
                and r["mode"]==cap.mode):
            raise ValueError("Receipt identity/contents failed")
        outcome.update(receipt=str(dest.relative_to(BASE)) if dest.is_relative_to(BASE) else str(dest),
                       receipt_sha=h,input_sha=r["input_hash"],result_sha=r["result_hash"],
                       source_pin_count=len(expected),scope="Specific reviewed inputs; not general autonomy")
        if (pins["coordinator"]!=coordinator or pins["goal_engine"]!=engine
                or r["verifier_version"]!=cap.verifier_version):
            return outcome|{"status":"historical","reason":"Historical receipt intact; coordinator/verifier pins changed"}
        try:
            current=cap.pins(task["params"])
        except Exception:
            return outcome|{"status":"historical","reason":"Current source pins unavailable"}
        if current!=expected:
            return outcome|{"status":"historical","reason":"Historical receipt intact; source pins changed"}
        if verify_budget[0]<=0:
            return outcome|{"status":"historical","reason":"Current verifier budget exhausted; not revalidated"}
        verify_budget[0]-=1
        if reg.verify_receipt(cap,task["params"],r,goal,i,str(attempt),expected) is not True:
            raise ValueError("Current independent verifier rejected the receipt")
        if sha(dest)!=h:
            raise ValueError("Receipt changed during verification")
        return outcome|{"status":"proved","reason":"Current trusted verifier passed; review-only"}
    except Exception as e:
        return outcome|{"status":"invalid","reason":str(e)}


def goal_rows(dbpath):
    # SQLite immutable read-only is allowed only on a checkpointed copy. Never
    # reconcile or call the Goal Engine's writer API.
    if live_wal(dbpath):
        raise ValueError("active WAL; skipped until checkpoint")
    if not in_scope(dbpath,dbpath.parent) or dbpath.stat().st_size>MAX_BYTES:
        raise ValueError("Evidence database outside scope or oversized")
    with closing(sqlite3.connect(dbpath.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=1)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("SELECT id,bundle,pins,created FROM goals ORDER BY created DESC LIMIT ?",(MAX_GOALS+1,)).fetchall()
        if len(rows)>MAX_GOALS:
            raise ValueError("Goal scan exceeds bounded catalog")
        for g in rows:
            bundle=json.loads(g["bundle"])
            items=bundle.get("tasks",[])
            if not isinstance(items,list) or len(items)>MAX_TASKS:
                raise ValueError("Unexpected task count")
            tasks=db.execute("SELECT id,state,attempts,evidence FROM tasks WHERE goal=? LIMIT ?",(g["id"],MAX_TASKS+1)).fetchall()
            if len(tasks)>MAX_TASKS:
                raise ValueError("Task scan exceeds bound")
            yield (g["id"],bundle,json.loads(g["pins"]),{r["id"]:dict(r) for r in tasks})


def valid_goal(goal,b,pins,rows):
    """The goal ID commits its bundle, pins and dependency graph."""
    if not IDENT.fullmatch(goal) or digest({"bundle":b,"pins":pins})[:20]!=goal:
        return False
    ts={t["id"]:t for t in b["tasks"]}
    if len(ts)!=len(b["tasks"]) or set(ts)!=set(rows) or set(ts)!=set(pins["tasks"]):
        return False
    left={}
    for i,t in ts.items():
        ds=t.get("depends")
        if not TASK.fullmatch(i) or type(ds)!=list or len(ds)!=len(set(ds)) or not set(ds)<=set(ts):
            return False
        left[i]=set(ds)
    seen=set()
    while left:
        ready={i for i,ds in left.items() if ds<=seen}
        if not ready:return False
        for i in ready:del left[i]
        seen|=ready
    return True


def apply_dependencies(checked,tasks):
    # A current child receipt cannot claim an applicable proof when one of the
    # required archived dependency proofs is no longer valid.
    for _ in range(len(tasks)):
        changed=False
        for i,outcome in checked.items():
            if outcome["status"]=="proved" and any(
                checked.get(d,{}).get("status")!="proved" for d in tasks[i].get("depends",[])):
                outcome.update(status="historical",reason="Required dependency not revalidated")
                changed=True
        if not changed:break


def summarize(reg):
    start=snapshot_fingerprint()
    warnings=[]
    coordinator=sha(GOAL/"capability_goal.py");engine=sha(GOAL/"goal_engine.py")
    caps={key:{"id":key,"sector":c.sector,"title":c.title,"mode":c.mode,
               "verifier_version":c.verifier_version,"permission":"review-only",
               "proofs":[],"historical":[],"invalid":[]}
          for key,c in reg.REGISTRY.items()}
    declared=read_json(CAP/"Capability Catalog.json")["capabilities"]
    if set(caps)!={c["id"] for c in declared}:
        warnings.append("The saved catalog and trusted Python registry differ; use live registry names.")
    budget=[MAX_VERIFICATIONS]
    # Prefer the most recent actual examples, then older archives if useful.
    for name in ARCHIVES:
        archive=VAR/name
        p=archive/"goals.sqlite"
        if not p.is_file():
            warnings.append(name+": archive unavailable");continue
        try:
            for goal,b,pins,rows in goal_rows(p):
                if not isinstance(pins,dict) or set(pins)!={"coordinator","goal_engine","tasks"}:
                    continue
                if not all(t.get("capability") in caps for t in b["tasks"]):
                    continue
                ts={t["id"]:t for t in b["tasks"]}
                if not valid_goal(goal,b,pins,rows):
                    warnings.append(name+": goal identity or dependency mismatch");continue
                checked={}
                for i,t in ts.items():
                    if rows[i]["state"]!="verified":
                        continue
                    c=reg.REGISTRY[t["capability"]]
                    checked[i]=check_receipt(reg,c,t,rows[i],goal,pins,archive,coordinator,engine,budget)
                apply_dependencies(checked,ts)
                for i,e in checked.items():
                    caps[ts[i]["capability"]][{"proved":"proofs","historical":"historical","invalid":"invalid"}[e["status"]]].append(e)
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error) as e:
            warnings.append(name+": "+str(e))
    if snapshot_fingerprint()!=start:
        raise ValueError("Evidence changed during inventory; retry after worker checkpoint")
    for c in caps.values():
        c["status"]="proved" if c["proofs"] else "historical" if c["historical"] else "unverified"
        prefix={"proved":"Current scoped proof. ","historical":"Old proof only; revalidate when useful. ",
                "unverified":"No intact proof in scanned archives. "}[c["status"]]
        c["next_action"]=prefix+NEXT.get(c["id"],"Use a reviewed recipe with fresh independent checks.")
    rows=sorted(caps.values(),key=lambda c:c["id"])
    return {"schema":1,"fingerprint":start,"registered":len(rows),
            "proved":sum(c["status"]=="proved" for c in rows),
            "historical_only":sum(c["status"]=="historical" for c in rows),
            "unverified":sum(c["status"]=="unverified" for c in rows),
            "model_calls":0,"tokens":0,"verified_attempts":MAX_VERIFICATIONS-budget[0],
            "scope":"Known Goal Engine capability archives only; evidence is review-only, not permission",
            "capabilities":rows,"warnings":warnings}


def render(s):
    lines=["Capability Catalog | evidence, not promises",
           f"{s['registered']} registered | {s['proved']} current scoped proofs | "
           f"{s['historical_only']} historical only | {s['unverified']} unverified",
           "No model calls. No new work executed. No promotion authority.",""]
    for c in s["capabilities"]:
        lines.append(c["status"].upper()+" | "+c["title"])
        lines.append("  "+c["next_action"])
        for key in ("proofs","historical","invalid"):
            if c[key]:
                p=c[key][0]
                lines.append(f"  {key}: {len(c[key])}. {p['reason']}")
                if "receipt" in p:
                    lines.append("  Receipt: "+p["receipt"]+" | SHA256 "+p["receipt_sha"])
    if s["warnings"]:
        lines+=["","Holds:"]+s["warnings"]
    return "\n".join(lines)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=("fingerprint","status","report"),nargs="?",default="report")
    args=p.parse_args()
    try:
        if args.command=="fingerprint":
            print(snapshot_fingerprint());return 0
        s=summarize(trusted_registry())
        print(json.dumps(s,indent=2,ensure_ascii=True) if args.command=="status" else render(s))
        return 0
    except Exception as e:
        print("Capability catalog held: "+str(e),file=sys.stderr)
        return 2

if __name__=="__main__":
    raise SystemExit(main())
