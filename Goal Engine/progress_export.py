"""Export the completed pinned development chain, never deploy its creation."""
import json
from pathlib import Path

def write_once(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        with path.open("xb") as f:f.write(data)
    except FileExistsError:
        if path.read_bytes()!=data:raise ValueError("Existing review file differs; no overwrite")

def export(root,db,goal):
    import capability_goal as c
    x,b,rows=c.reconcile(root,db,goal)
    if b["name"]!="research-progress" or not all(r["state"]=="verified" for r in rows.values()):return None
    receipt=lambda i:c.e.read(c.e.inside(Path(json.loads(rows[i]["evidence"])["path"]),root/"receipts"))
    p,t,h=[receipt(i) for i in ("proposal","experiment","creation")]
    if p["result"]["pack_sha"]!=c.reg.sha(c.reg.progress.PACK) or h["result"]["experiment_hash"]!=c.reg.digest(t["result"]):raise ValueError("Cross-stage evidence does not match")
    result=h["result"];summary={r[0]:r[1:] for r in result["summary"]}
    a,z=summary["baseline"],summary["candidate"]
    cases=t["result"]["cases"];completion=sum(r["candidate"]["outcome"]=="complete" for r in cases)
    held=len(cases)-completion;wrong=sum(r["baseline"]["outcome"]!=r["candidate"]["outcome"] for r in cases)
    if wrong or result["checks"]!=result["passed"]:raise ValueError("Export veto")
    target=c.BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"/"creations"/("Research Progress "+goal)
    code=target/"read_progress_summary.py"
    if c.reg.progress.digest(result["code"].encode())!=result["artifact_hash"]:raise ValueError("Artifact mismatch")
    evidence=target/"Evidence.json"
    write_once(code,result["code"].encode())
    write_once(evidence,json.dumps({"goal":goal,"receipts":{r["task_id"]:r for r in (p,t,h)},"artifact_sha":result["artifact_hash"]},sort_keys=True,indent=2).encode())
    note=c.BASE/"Knowledge"/("Research Progress "+goal+".md")
    md=f"""# Researcher to Experimenter to Coding: bounded progress monitor

Source: {p['result']['source_version']}, archived and version/hash checked. {p['result']['author_claim_scope']}
Question: {p['result']['question']}

## Measured outcome
27 frozen scripts reading six actual workspace source files. Same fixed read plans, input pins and final outcome oracle.
- Baseline: {a[0]} reads ({a[1]} repeated), {a[2]} bytes.
- Candidate: {z[0]} reads ({z[1]} repeated), {z[2]} bytes.
- {completion}/18 reachable scripts completed; {held}/9 unreachable scripts held; {wrong} outcome regressions; no false-ready in this scoped trial.
- Reads reduced by {(a[0]-z[0])/a[0]*100:.1f}%; repeated reads reduced by {(a[1]-z[1])/a[1]*100:.1f}%; bytes reduced by {(a[2]-z[2])/a[2]*100:.1f}%.
- New typed reporting helper: {result['passed']}/{result['checks']} independent tests, including actual experiment records and fresh generated cases; SHA-256 {result['artifact_hash']}.
- Zero model calls, tokens, GPU use or paid services for execution.

## Limits and negative evidence
This is a predeclared immutable batch, not an unrestricted adaptive agent. It cannot predict future actions, and changing inputs invalidate the proof. Delayed recovery controls must continue. Do not apply to live dynamic reads or claim an LLM reasoning gain. The proposal tests a narrower hypothesis than the paper. No measured latency claim or live promotion.

Review-only creation: {code.relative_to(c.BASE)}
Evidence: {evidence.relative_to(c.BASE)}
Goal ID: {goal}. Source and result pins are recorded in the three receipts. The report is content-addressed by goal and repeated exports cannot overwrite different contents.
"""
    write_once(note,md.encode())
    return "Review-only creation: "+str(code)+"\nKnowledge record: "+str(note)
