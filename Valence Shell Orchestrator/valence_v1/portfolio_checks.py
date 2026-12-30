"""Secondary analyses of local receipts. No desktop controls or model execution."""
from pathlib import Path
import json,itertools,math
import engineering as e
from engineering import f
LAB=e.BASE/"Laboratory/Small Model Laboratory"
SCORE=LAB/"Mission Transfer 30.json"
STRESS=LAB/"Mission Challenge 30.json"
GRADES=LAB/"Mission Grades.json"

def load(p):return json.loads(p.read_bytes())

def synthesis(p,c):
    runs,challenge=load(SCORE),load(STRESS)
    if challenge["score"]!=e.sha(SCORE) or runs["frozen"]!=challenge["freeze"]:raise ValueError("Mismatched trial")
    by={(r["task"],r["arm"]):r for r in challenge["rows"]}
    if len(by)!=len(challenge["rows"]) or set(by)!={(x["task"],x["arm"]) for x in runs["rows"] if x["proposed"]}:
        raise ValueError("Missing or duplicate challenges")
    table={}
    evidence=["# Repair evidence audit","Historical controlled packages. Times exclude secondary review.",
        "| Method | First pass | Contradicted | Supported | Total seconds |","|---|---:|---:|---:|---:|"]
    for name in sorted({r["arm"] for r in runs["rows"]}):
        cases=[r for r in runs["rows"] if r["arm"]==name]
        if sorted(r["task"] for r in cases)!=list(range(30)):raise ValueError("Cohort incomplete")
        passed=[x["task"] for x in cases if x["accepted"]]
        lost=[i for i in passed if by[i,name]["errors"]]
        wall=math.fsum(r["seconds"] for r in cases)
        table[name]=dict(supported=len(passed)-len(lost),lost=lost,seconds=wall)
        evidence.append(f"| {name} | {len(passed)}/30 | {len(lost)} | {len(passed)-len(lost)}/30 | {wall:.3f} |")
    delta=table["repair"]["seconds"]-table["expanded"]["seconds"]
    evidence.extend(["",f"Retry minus expanded • {delta:+.3f} s and {table['repair']['supported']-table['expanded']['supported']:+} supported results.",
        "Do not promote based on initial grades. Compare under measured equal compute on new packages.",
        *[f"- {x.name} · {e.sha(x)}" for x in (SCORE,STRESS,GRADES)]])
    return dict(document="\n".join(evidence),metrics=table)

def audit(p,r,c):
    grades=load(GRADES)["replay"]
    return (r==synthesis(p,c) and set(grades)==set(r["metrics"]) and
        all(v["supported"]==grades[k]["supported"] and len(v["lost"])==grades[k]["contradicted"] and
            abs(v["seconds"]-grades[k]["excluding_challenge_seconds"])<1e-6 for k,v in r["metrics"].items()))

def simulate(p,c):
    cases=load(f.reg.SKY)["tasks"]
    rows=[]
    for idx,t in enumerate(cases):
        history=t["result"]["history"]
        if not t["independent_proof"] or not all(x["invoked"] and x["verified"] for x in history):raise ValueError("Missing witness")
        for lost in range(len(history)):
            completed=0
            for i,step in enumerate(history):
                if i==lost or not step["verified"]:break
                completed+=1
            rows.append([idx,lost,completed,len(history)-completed-1])
    return dict(metrics=dict(cases=rows),document=f"# Offline Desktop interruption study\n\nReplayed {len(cases)} recorded workflows. Withhold one observation at each of {len(rows)} positions. Stop at the first unverified step. {sum(x[-1] for x in rows)} downstream actions would be suppressed. Recheck state before resuming. No live controls or app access.\n\nReceipt · {e.sha(f.reg.SKY)}")

def check_sim(p,r,c):
    history=load(f.reg.SKY)["tasks"]
    expected=[[i,j,j,t["result"]["steps"]-1-j] for i,t in enumerate(history) for j in range(t["result"]["steps"])]
    return (len(history)>0 and r["metrics"]["cases"]==expected and simulate(p,c)==r and
        f.reg.sky_verify({},f.reg.sky({})))

def register(s):
    for name,fn,verify,inputs in [("research.audit.v1",synthesis,audit,[SCORE,STRESS,GRADES]),
                                   ("desktop.interruption.v1",simulate,check_sim,f.reg.sky_sources({}))]:
        s.actions[name]=f.Action({},dict(metrics=dict,document=str),
            lambda p,files=inputs:[Path(__file__),Path(f.reg.__file__),*files],fn,verify)
