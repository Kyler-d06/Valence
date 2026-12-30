"""Trusted CPU experiment. Historical program text is never evaluated."""
from collections import Counter
import json, random, statistics, time
from pathlib import Path
import engineering as e
import residual_design as policy

ARCHIVE=e.BASE/"Laboratory/Small Model Laboratory/Build III independent tracks/Research followup"
PINS={"result.json":"9199f2db6c48bdc1d5e954ae2ec6ceb4b639371b1ee2a05e4a885e3aeac2ec84",
      "proposal.json":"29262c4337603ff926066636abbf7cd03a1259d05a34c1b7b5c644174b399dcd",
      "cycle2-result.json":"6152865f052d4b30df3ffc919fd2ba2474ce75f3ad20cadd055abb86b674c22e"}
SEED=527031
KINDS=("repeat","distinct","skew","mixed","endmatch","four","five")
ARMS=("original","replica","cardinality","sample")


def files(p):
    return [Path(__file__),Path(policy.__file__),*[ARCHIVE/k for k in PINS],source()]


def source():
    if any(e.sha(ARCHIVE/k)!=v for k,v in PINS.items()):raise ValueError("Study evidence changed")
    proposal=json.loads((ARCHIVE/"proposal.json").read_bytes())
    path=e.f.boundary.destination(e.BASE,e.BASE/proposal["source"])
    if e.sha(path)!=proposal["source_sha"]:raise ValueError("Source changed")
    return path


def design(p,c):
    key=e.sha(source())
    first,proposal,second=[json.loads((ARCHIVE/k).read_bytes()) for k in PINS]
    if (not first["source_unchanged"] or not second["source_unchanged"] or
        first["priority"][2]!=key or first["independent"]["new"]["passed"]!=80
        or first["independent"]["wrong-control"]["passed"]):raise ValueError("Insufficient evidence")
    losses=[f"{x['new']['kind']}-{x['new']['size']} runtime regression" for x in first["transfer"]
        if x["new"]["result"]["state"]=="regression"]
    unresolved=[f"{x['kind']}-{x['size']}" for x in second["rows"] if x["results"]["cycle2"]["state"]=="held"]
    history=proposal["history"]|{key+"-replica":dict(decision="reject",stress_failures=losses)}
    rows=[dict(id=key,score=2.0,uncertainty=.25,eligible=True)]
    a=policy.after_replica(rows,history,{key:losses},[],2,unresolved)
    if not a:raise ValueError("No eligible residual")
    b=policy.successor(key,"cliff",unresolved,[a],remaining=1,uncertain=unresolved)
    if not b:raise ValueError("No unresolved boundary")
    return dict(studies=[a,b],protocol=e.digest([PINS,SEED,KINDS,ARMS,128,512,7,48]),
        summary=f"Previous policy stopped. {len(losses)} residual losses and {len(unresolved)} uncertain classes. "+b["question"])


def inputs():
    rng=random.Random(SEED)
    for n in (128,512):
        for kind in KINDS:
            k={"four":4,"five":5,"repeat":1,"mixed":13}.get(kind,n)
            seq=[str(i%k) for i in range(n)]
            if kind=="skew":seq=[seq[0]]*(n-2)+seq[-2:]
            rng.shuffle(seq)
            if kind=="endmatch":seq[-1]=seq[0]
            yield kind+"-"+str(n),seq


def tally(seq,arm):
    if arm=="original":return {k:seq.count(k) for k in set(seq)}
    if arm=="replica" and seq and seq[0]==seq[-1] and seq.count(seq[0])==len(seq):
        return {seq[0]:len(seq)}
    if arm=="cardinality" or (arm=="sample" and len(set(seq[:16]))<=4):
        keys=set(seq)
        if len(keys)<=4:return {k:seq.count(k) for k in keys}
    result={}
    for k in seq:result[k]=result.get(k,0)+1
    return result


def outcomes(rows):
    def state(row,arm):
        ratios=[a/b for a,b in zip(row["original"],row[arm],strict=True)]
        return "gain" if min(ratios)>1.05 else "loss" if max(ratios)<.95 else "uncertain"
    return {arm:{k:state(row,arm) for k,row in rows.items()} for arm in ARMS[1:]}


def summary(states):
    counts=Counter(states["sample"].values())
    return (f"Sampled prefix vs original · {counts['gain']} gains, {counts['loss']} losses, "
            f"{counts['uncertain']} uncertain. All seven paired batches must agree beyond 5%. "
            "Development evidence only. No promotion. Inspect per-class costs and retained uncertainty.")


def measure(p,c):
    rows={}
    rng=random.Random(SEED)
    for key,seq in inputs():
        row=rows[key]={a:[] for a in ARMS}
        for i in range(7):
            c["guard"]()
            x=seq if i%2==0 else seq[::-1]
            for arm in rng.sample(ARMS,len(ARMS)):
                start=time.perf_counter_ns()
                for _ in range(48):actual=tally(x,arm)
                row[arm].append(time.perf_counter_ns()-start)
                if actual!=dict(Counter(x)):raise ValueError("Incorrect tally "+key)
    states=outcomes(rows)
    return dict(rows=rows,states=states,summary=summary(states))


def verify(p,r,c):
    if c["parents"]["residual"]!=design({},c):return False
    rows=r["rows"]
    if set(rows)!={k for k,_ in inputs()}:return False
    for key,seq in inputs():
        if set(rows[key])!=set(ARMS):return False
        for arm,costs in rows[key].items():
            if len(costs)!=7 or any(type(x)!=int or x<=0 for x in costs):return False
            for x in (seq,seq[::-1],[],["β","β","x"],["a"]*17+["b","c","d","e"]):
                if tally(x,arm)!=dict(Counter(x)):return False
    return r["states"]==outcomes(rows) and r["summary"]==summary(r["states"])


def register(s):
    s.actions["designer.residual.v1"]=e.f.Action({},dict(studies=list,protocol=str,summary=str),files,design,
        lambda p,r,c:r==design(p,c))
    s.actions["experimenter.tally.v1"]=e.f.Action({},dict(rows=dict,states=dict,summary=str),files,measure,verify)
