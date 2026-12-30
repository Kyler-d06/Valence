"""Review-only trial: real local source reads on a frozen bounded batch, not a live agent policy."""
from pathlib import Path
import hashlib,json,sys
HERE=Path(__file__).resolve().parent
BASE=HERE.parent
PACK=HERE/"Frozen Progress Cases.json"
CODING=BASE/"Agent Harnesses"/"RSI Harnesses"/"Coding"
sys.path.insert(0,str(CODING))
import record_tool_v2 as gate
from coding import record_tools_v2 as compiler,workshop

def digest(data):return hashlib.sha256(data).hexdigest()
def pack():
    o=json.loads(PACK.read_bytes())
    if o["version"]!=1 or len(o["cases"])!=27:raise ValueError("Invalid frozen pack")
    return o
def sources():
    o=pack();paths={}
    for key,rel in o["files"].items():
        p=(BASE/rel).resolve()
        if not p.is_relative_to(BASE.resolve()) or not p.is_file() or p.stat().st_size>1_000_000:raise ValueError("Invalid frozen source")
        paths[key]=p
    return paths
def inputs():
    return [Path(__file__),PACK,*sources().values()]
def coding_inputs():
    # The independently released compiler and all its source and release evidence are pinned.
    manifest=CODING/"record-tools-release.json";release=json.loads(manifest.read_bytes());folder=Path(release["canary_folder"])
    return inputs()+[BASE/"Goal Engine"/"progress_export.py",manifest,*map(Path,gate.pin()),folder/"receipt.json",folder/"frozen.json",*sorted((folder/"Review Pack").glob("*.py"))]
def perform(case,paths,early):
    seen=set();events=[];repeats=0;required=set(case["required"]);reason="budget_exhausted"
    for i,key in enumerate(case["reads"]):
        data=paths[key].read_bytes()
        repeat=key in seen;seen.add(key);repeats=repeats+1 if repeat else 0
        events.append({"source":key,"sha":digest(data),"bytes":len(data),"repeat":repeat})
        if required<=seen:reason="complete";break
        # Only a reviewed, fully enumerated immutable batch is eligible. Unknown futures never stop.
        if early and repeats>=3 and set(case["reads"][i+1:])<=seen and i+1<len(case["reads"]):
            reason="exhausted_no_new_source";break
    return {"outcome":"complete" if reason=="complete" else "held","reason":reason,"events":events}
def experiment():
    o=pack();paths=sources()
    return {"cases":[{"id":c["id"],"kind":c["kind"],"baseline":perform(c,paths,False),"candidate":perform(c,paths,True)} for c in o["cases"]],"scope":"frozen immutable read batches only; not a general agent loop"}
def expected(case,content,early):
    seq=case["reads"];need=set(case["required"])
    # Independent prefix-based oracle, not a call into the candidate algorithm.
    ends=[i for i in range(1,len(seq)+1) if need.issubset(set(seq[:i]))]
    stop=ends[0] if ends else len(seq);reason="complete" if ends else "budget_exhausted"
    if early:
        for i in range(4,stop):
            prior=set(seq[:i-3]);tail=seq[i-3:i]
            if all(k in prior for k in tail) and set(seq[i:]).issubset(set(seq[:i])):
                stop=i;reason="exhausted_no_new_source";break
    events=[{"source":key,"sha":content[key][0],"bytes":content[key][1],"repeat":key in seq[:i]} for i,key in enumerate(seq[:stop])]
    return {"outcome":"complete" if reason=="complete" else "held","reason":reason,"events":events}
def verify_experiment(result):
    paths=sources();content={key:(digest(p.read_bytes()),p.stat().st_size) for key,p in paths.items()}
    expected_rows=[{"id":c["id"],"kind":c["kind"],"baseline":expected(c,content,False),"candidate":expected(c,content,True)} for c in pack()["cases"]]
    if result!={"cases":expected_rows,"scope":"frozen immutable read batches only; not a general agent loop"}:return False
    rows=result["cases"]
    return all(r["baseline"]["outcome"]==r["candidate"]["outcome"] for r in rows) and sum(len(r["candidate"]["events"]) for r in rows)<sum(len(r["baseline"]["events"]) for r in rows)
def aggregate(rows):
    result={}
    for case,strategy,size,repeat in rows:
        a=result.setdefault(strategy,[0,0,0]);a[0]+=1;a[1]+=int(repeat);a[2]+=size
    return [[k,*result[k]] for k in sorted(result)]
def event_rows(result):
    return [[r["id"],strategy,e["bytes"],e["repeat"]] for r in result["cases"] for strategy in ("baseline","candidate") for e in r[strategy]["events"]]
def contract(experiment_result):
    data=event_rows(experiment_result)
    public=[[],[["one","baseline",12,False],["one","baseline",8,True]]]
    hidden=[data,[["a","candidate",0,True],["b","baseline",9,False],["c","candidate",3,False]]]
    for i in range(12):
        hidden.append([[str(i),"candidate" if j%2 else "baseline",(i+1)*(j+1),j%3==0] for j in range(2+i%6)])
    return {"symbol":"read_progress_summary","goal":"Group by strategy in sorted order, returning strategy, number of reads, repeated reads, and bytes read.","mode":"group","fields":["case_id","strategy","bytes_read","repeated"],"public":[[[r],aggregate(r)] for r in public],"hidden":[[[r],aggregate(r)] for r in hidden]}
PLAN={"group":"strategy","metrics":[{"operation":"count","field":"*","where":"True"},{"operation":"count","field":"*","where":"repeated"},{"operation":"sum","field":"bytes_read","where":"True"}]}
def compile_helper():
    gate.release_gate()
    ex=experiment()
    if not verify_experiment(ex):raise ValueError("Trial not verified")
    t=contract(ex);code=compiler.compile_tool(t,PLAN)
    item=workshop.locate(code,t["symbol"],"python");checks=t["public"]+t["hidden"]
    if item["args"]!=["rows"] or item["source"]!=code:raise ValueError("Unexpected generated code")
    passed=sum(workshop.assess(item,"python",t["symbol"],checks))
    if passed!=len(checks):raise ValueError("Independent coding checks failed")
    return {"code":code+"\n","artifact_hash":digest((code+"\n").encode()),"checks":len(checks),"passed":passed,"summary":aggregate(event_rows(ex)), "experiment_hash":digest(json.dumps(ex,sort_keys=True,separators=(",",":")).encode()),"method":"reviewed typed compiler, no model inference"}
def verify_helper(result):
    gate.release_gate()
    ex=experiment()
    if not verify_experiment(ex):return False
    t=contract(ex);checks=t["public"]+t["hidden"]
    code=result["code"]
    if code!=compiler.compile_tool(t,PLAN)+"\n":return False
    # Restricted checker, fresh process, prescribed signature, no model assessment.
    item=workshop.locate(code,t["symbol"],"python")
    if item["args"]!=["rows"] or item["source"]+"\n"!=code:return False
    return (set(result)=={"code","artifact_hash","checks","passed","summary","experiment_hash","method"} and result["artifact_hash"]==digest(code.encode()) and result["passed"]==result["checks"]==len(checks) and result["summary"]==aggregate(event_rows(ex)) and result["experiment_hash"]==digest(json.dumps(ex,sort_keys=True,separators=(",",":")).encode()) and result["method"]=="reviewed typed compiler, no model inference" and sum(workshop.assess(item,"python",t["symbol"],checks))==len(checks))
