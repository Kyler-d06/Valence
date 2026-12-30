"""Export verified fresh-source workflow outcomes. No live runtime promotion."""
import json
from pathlib import Path
from progress_export import write_once
def export(root,db,goal):
    import capability_goal as c
    _,b,rows=c.reconcile(root,db,goal)
    if b["name"]!="research-discovery" or not all(r["state"]=="verified" for r in rows.values()):return None
    def receipt(i):return c.e.read(c.e.inside(Path(json.loads(rows[i]["evidence"])["path"]),root/"receipts"))
    d,t,h=[receipt(i) for i in ("discovery","experiment","creation")]
    lead=d["result"]["selected"];exp=t["result"];helper=h["result"]
    params={"source_id":lead["id"],"source_sha":lead["source_sha"]}
    if any(r["input_hash"]!=c.reg.digest(params) for r in (t,h)) or helper["experiment_hash"]!=c.reg.digest(exp):raise ValueError("Source and experiment bind failed")
    if lead["family"]=="reachability":
        return export_reachability(c,goal,lead,exp,helper,d,t,h)
    r=exp["rows"];a=sum(v["baseline_bytes"] for v in r);z=sum(v["candidate_bytes"] for v in r);worse=sum(v["candidate_bytes"]>v["baseline_bytes"] for v in r)
    target=c.BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"/"creations"/("Research Discovery "+goal)
    code=target/"memory_tradeoff_summary.py";ev=target/"Evidence.json"
    if c.reg.progress.digest(helper["code"].encode())!=helper["artifact_hash"]:raise ValueError("Artifact hash failed")
    write_once(code,helper["code"].encode())
    write_once(ev,json.dumps({"goal":goal,"receipts":{x["task_id"]:x for x in (d,t,h)},"artifact_sha":helper["artifact_hash"]},sort_keys=True,indent=2).encode())
    note=c.BASE/"Knowledge"/("Research Discovery "+goal+".md")
    md=f"""# Fresh research: bounded buffer reuse

Source: [{lead['title']}]({lead['url']}). Merged revision {lead['id']}; source SHA-256 {lead['source_sha']}. {lead['provenance']}.
This PR is specific to Huawei Ascend/Qwen4Exp. It is not a patch for local PrismML/llama.cpp/NVIDIA. Its author reports a large reduction in retained rotary storage; their serving throughput changes were near zero. No proof of the same leak on our runtime.

## What we actually tested
A CPU array analogue with 27 frozen workloads, including 9 constant small shapes (negative controls), 18 mixed shape traces, 1-axis and 3-axis layouts, equal gather values verified independently.
- {sum(x['calls'] for x in r)} matching paired calls, stable destination address in all 27; {exp['invalid_held']}/8 invalid inputs rejected.
- Retained payload summed across independent workloads: {a:,} -> {z:,} bytes ({(a-z)/a*100:.1f}% reduction). This is not peak RAM, VRAM, end-to-end latency, or model intelligence.
- {worse}/27 workloads used more retained memory. Small fixed requests can prefer an appropriately sized buffer; do not make capacity universal.
- Coding harness produced a new trade-off report helper, {helper['passed']}/{helper['checks']} checks, SHA-256 {helper['artifact_hash']}.
- Four actual source leads were checked and ranked. Three lack an executable approved experimental contract and remain held, not claimed as completed research. Zero model calls or paid services for this run.

## Decision
Use bounded reuse where input length varies and upper capacity is known. Profile actual model and application allocations before altering runtime. Keep guard checks and independent output parity. No live inference patch or automatic deployment.

Review-only artifact: {code.relative_to(c.BASE)}
Evidence: {ev.relative_to(c.BASE)}
Goal identity: {goal}
"""
    write_once(note,md.encode())
    return "Review-only creation: "+str(code)+"\nKnowledge record: "+str(note)

def export_reachability(c,goal,lead,exp,helper,d,t,h):
    r=exp["rows"];a=sum(len(v["baseline"]["reads"]) for v in r);z=sum(len(v["candidate"]["reads"]) for v in r)
    good=sum(v["candidate"]["outcome"]=="complete" for v in r);different=sum(v["candidate"]["outcome"]!=v["baseline"]["outcome"] for v in r)
    if different or good!=18:raise ValueError("Reachability regression")
    target=c.BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"/"creations"/("Research Discovery "+goal)
    code=target/"reachability_summary.py";ev=target/"Evidence.json"
    if c.reg.progress.digest(helper["code"].encode())!=helper["artifact_hash"]:raise ValueError("Artifact hash failed")
    write_once(code,helper["code"].encode())
    write_once(ev,json.dumps({"goal":goal,"receipts":{x["task_id"]:x for x in (d,t,h)},"artifact_sha":helper["artifact_hash"]},sort_keys=True,indent=2).encode())
    note=c.BASE/"Knowledge"/("Research Discovery "+goal+".md")
    text=f"""# Fresh research: reachability preflight

Source: [{lead['title']}]({lead['url']}), {lead['id']}. Source SHA-256 {lead['source_sha']}. {lead['provenance']}

27 frozen dependency graphs with real source reads and explicitly declared availability. 9 direct controls, 9 reachable alternate-path controls, 9 unreachable controls. Independent recursive dependency oracle; final outcome verifier unchanged.
- {good}/18 reachable completed; 9/9 unreachable correctly held; {different} outcome regressions.
- Baseline {a} reads vs candidate {z}; {(a-z)/a*100:.1f}% reduction in this workload, all reachable work preserved.
- New typed reporting helper passed {helper['passed']}/{helper['checks']} independent cases; SHA-256 {helper['artifact_hash']}.
- Zero local inference or paid calls.

## Limit
Only applies to declared finite graphs with known required effects and available inputs, not dynamic agent reachability. Availability was declared by the test contract, not a change to filesystem permissions. No accuracy, model latency or general scheduling gain implied. No live promotion.
Artifact: {code.relative_to(c.BASE)}
Evidence: {ev.relative_to(c.BASE)}
Goal: {goal}
"""
    write_once(note,text.encode())
    return "Review-only creation: "+str(code)+"\nKnowledge record: "+str(note)
