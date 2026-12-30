"""Frozen reachability tests using real workspace source reads and declared unavailable inputs."""
from pathlib import Path
import hashlib,json
import research_progress as progress
from coding import record_tools_v2 as compiler,workshop
def inputs():return [Path(__file__),*progress.inputs()]
def digest(o):return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":")).encode()).hexdigest()
def cases():
    keys=list(progress.sources())
    for i in range(27):
        a,b,d,e=[keys[(i+j)%len(keys)] for j in range(4)]
        unavailable=[a,b] if i%3==0 else [a] if i%3==1 else []
        yield {"id":i,"kind":["unreachable","alternative","direct"][i%3],"unavailable":unavailable,
               "actions":[["read_a",a,[]],["read_d",d,[]],["read_b",b,[]],["join",None,[["read_a","read_b"],["read_d"]]],["final",e,[["join"]]]],"target":"final"}
def reachable(case):
    done=set()
    while True:
        new={name for name,key,deps in case["actions"] if (key is None or key not in case["unavailable"]) and all(any(x in done for x in group) for group in deps)}
        if new<=done:return case["target"] in done
        done|=new
def execute(c,preflight,paths):
    if preflight and not reachable(c):return {"outcome":"held","reads":[],"reason":"unreachable_preflight"}
    done=set();events=[]
    for name,key,deps in c["actions"]:
        if key in c["unavailable"] or not all(any(x in done for x in group) for group in deps):continue
        if key:
            data=paths[key].read_bytes();events.append({"action":name,"source":key,"sha":hashlib.sha256(data).hexdigest(),"bytes":len(data)})
        done.add(name)
        if name==c["target"]:break
    return {"outcome":"complete" if c["target"] in done else "held","reads":events,"reason":"final_verifier" if c["target"] in done else "unreachable_after_work"}
def trial():
    paths=progress.sources()
    return {"rows":[{"id":c["id"],"kind":c["kind"],"baseline":execute(c,False,paths),"candidate":execute(c,True,paths)} for c in cases()],"scope":"declared finite read-only dependency graphs, not arbitrary dynamic agents"}
def verify(r):
    paths=progress.sources();expected=[]
    for c in cases():
        # Recursive OR-of-AND dependency oracle; separate from fixed point candidate.
        nodes={n:(key,deps) for n,key,deps in c["actions"]}
        def ok(n):
            key,deps=nodes[n]
            return key not in c["unavailable"] and all(any(ok(x) for x in group) for group in deps)
        events=[]
        for n,key,_ in c["actions"]:
            if key and ok(n):
                raw=paths[key].read_bytes();events.append({"action":n,"source":key,"sha":hashlib.sha256(raw).hexdigest(),"bytes":len(raw)})
        good=ok(c["target"])
        base={"outcome":"complete" if good else "held","reads":events,"reason":"final_verifier" if good else "unreachable_after_work"}
        cand=base if good else {"outcome":"held","reads":[],"reason":"unreachable_preflight"}
        expected.append({"id":c["id"],"kind":c["kind"],"baseline":base,"candidate":cand})
    return r=={"rows":expected,"scope":"declared finite read-only dependency graphs, not arbitrary dynamic agents"}
def coding_inputs():return [*inputs(),*progress.coding_inputs()]
def records(r):return [[x["kind"],len(x["baseline"]["reads"]),len(x["candidate"]["reads"]),x["candidate"]["outcome"]=="complete"] for x in r["rows"]]
def oracle(rows):
    return [[k,len(rs),sum(x[1] for x in rs),sum(x[2] for x in rs),sum(int(x[3]) for x in rs)] for k in sorted({r[0] for r in rows}) for rs in [[x for x in rows if x[0]==k]]]
def contract(r):
    public=[[],[["a",4,3,True],["a",2,0,False]]]
    hidden=[records(r)]+[[[str(j%3),j+i,j, j%2==0] for j in range(1,i+3)] for i in range(13)]
    def cs(rows):return [[[x],oracle(x)] for x in rows]
    return {"symbol":"reachability_summary","goal":"Group by scenario type: count, baseline reads, candidate reads, completed count","mode":"group","fields":["kind","baseline","candidate","complete"],"public":cs(public),"hidden":cs(hidden)}
PLAN={"group":"kind","metrics":[{"operation":"count","field":"*","where":"True"},{"operation":"sum","field":"baseline","where":"True"},{"operation":"sum","field":"candidate","where":"True"},{"operation":"count","field":"*","where":"complete"}]}
def code_result():
    progress.gate.release_gate();r=trial()
    if not verify(r):raise ValueError("Experiment failed")
    t=contract(r);code=compiler.compile_tool(t,PLAN);item=workshop.locate(code,t["symbol"],"python");checks=t["public"]+t["hidden"]
    if item["args"]!=["rows"] or item["source"]!=code or sum(workshop.assess(item,"python",t["symbol"],checks))!=len(checks):raise ValueError("Coding verifier failed")
    return {"code":code+"\n","artifact_hash":hashlib.sha256((code+"\n").encode()).hexdigest(),"passed":len(checks),"checks":len(checks),"summary":oracle(records(r)),"experiment_hash":digest(r)}
def verify_code(v):return v==code_result()
