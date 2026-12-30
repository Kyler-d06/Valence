"""Compile a typed report for the actual memory trade-off experiment, review-only."""
from pathlib import Path
import hashlib,json
import research_progress as old
import buffer_reuse_trial as trial
from coding import record_tools_v2 as compiler,workshop
def digest(o):return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def inputs():
    return [Path(__file__),Path(trial.__file__),*old.coding_inputs()]
def data(r):
    return [[str(x["axes"]),x["baseline_bytes"],x["candidate_bytes"],x["candidate_bytes"]>x["baseline_bytes"]] for x in r["rows"]]
def oracle(rows):
    keys=sorted(set(r[0] for r in rows))
    return [[k,sum(1 for r in rows if r[0]==k),sum(r[1] for r in rows if r[0]==k),sum(r[2] for r in rows if r[0]==k),sum(r[3] for r in rows if r[0]==k)] for k in keys]
def contract(r):
    public=[[],[["a",30,20,False],["a",10,30,True]]]
    hidden=[data(r)]
    for i in range(13):
        hidden.append([[str(j%3),i*j+5,j*7+2,j*7+2>i*j+5] for j in range(1,i+3)])
    def cases(rows):return [[[x],oracle(x)] for x in rows]
    return {"symbol":"memory_tradeoff_summary","goal":"For each layout return counts, baseline bytes, candidate bytes, number of higher-memory outcomes.","mode":"group","fields":["layout","baseline","candidate","regression"],"public":cases(public),"hidden":cases(hidden)}
PLAN={"group":"layout","metrics":[{"operation":"count","field":"*","where":"True"},{"operation":"sum","field":"baseline","where":"True"},{"operation":"sum","field":"candidate","where":"True"},{"operation":"count","field":"*","where":"regression"}]}
def run():
    old.gate.release_gate()
    r=trial.trial()
    if not trial.verify(r):raise ValueError("Experiment failed")
    t=contract(r);code=compiler.compile_tool(t,PLAN);item=workshop.locate(code,t["symbol"],"python");checks=t["public"]+t["hidden"]
    if item["source"]!=code or item["args"]!=["rows"] or sum(workshop.assess(item,"python",t["symbol"],checks))!=len(checks):raise ValueError("Coding verifier failed")
    return {"code":code+"\n","artifact_hash":hashlib.sha256((code+"\n").encode()).hexdigest(),"passed":len(checks),"checks":len(checks),"summary":oracle(data(r)),"experiment_hash":digest(r)}
def verify(v):
    old.gate.release_gate()
    r=trial.trial()
    if not trial.verify(r):return False
    t=contract(r);code=compiler.compile_tool(t,PLAN);checks=t["public"]+t["hidden"]
    if v!={"code":code+"\n","artifact_hash":hashlib.sha256((code+"\n").encode()).hexdigest(),"passed":len(checks),"checks":len(checks),"summary":oracle(data(r)),"experiment_hash":digest(r)}:return False
    item=workshop.locate(code,t["symbol"],"python")
    return item["source"]==code and item["args"]==["rows"] and sum(workshop.assess(item,"python",t["symbol"],checks))==len(checks)
