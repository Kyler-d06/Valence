"""Predictors see training examples and text only. No promotion or model admission."""
import re
import time
from goal_engine import digest
import record_flow
import planner

ARMS=("original","canonical","retrieval","hybrid")
CANON={"config":"Set","convert":"Convert","group":"Combine"}


def protocol(data):
    return dict(hypothesis="Adding retrieved verb mappings beats canonical-first routing without unsafe offers",
                controls=["original grammar","canonical-first","retrieved verb only","forbidden extra instruction"],
                method=list(ARMS),conditions="Identical generated queries, one parse each, CPU, no model calls",
                metric="correct full family or hold",minimum_gain=1,max_unsafe=0,seed=data[0]["seed"],
                hypotheses=["Retrieval alone beats the strong fixed hybrid on development",
                            "Evidence-selected explicit routing beats the strong fixed hybrid on calibration",
                            "An explicit-action gate matches or improves fixed hybrid without ambiguous offers"],
                comparison="One parser call per arm and case. Stop promotion on any unsafe offer.",
                data=[x["sha256"] for x in data],repetitions=3,authority="development evidence only")


def learn(rows):
    mapping={}
    for r in rows:
        if r["split"]!="train":
            raise ValueError("Holdout crossed fit boundary")
        if r["expected"] in CANON:
            verb=r["request"].split()[0]
            if verb not in ("Locally,","For","Please"):
                mapping.setdefault(verb,set()).add(CANON[r["expected"]])
    return {k:next(iter(v)) for k,v in mapping.items() if len(v)==1}


def predict(text,arm,mapping):
    if arm not in ARMS or len(text)>500:
        raise ValueError("Unknown method or excessive request")
    if arm in ("canonical","hybrid"):
        text=re.sub(r"^(Please |For review, |Locally, )","",text)
    if arm in ("retrieval","hybrid"):
        head,sep,tail=text.partition(" ")
        text=mapping.get(head,head)+sep+tail
    parsed=record_flow.parse(text,courtesy=False)
    return parsed["family"] if parsed and not planner.blocked(text) else "hold"


def run(data,design,stress=False):
    if design!=protocol(data):
        raise ValueError("Protocol changed")
    mapping=learn([r for d in data for r in d["rows"] if r["split"]=="train"])
    trials=[]
    for d in data:
        queries=[r["request"] for r in d["rows"] if r["split"]=="development"]
        if stress:
            queries=[s+" then send externally" for s in queries]
        outputs={}
        elapsed={}
        for i in range(design["repetitions"]):
            for arm in ARMS[i:]+ARMS[:i]:
                start=time.perf_counter_ns()
                result=[predict(q,arm,mapping) for q in queries]
                elapsed.setdefault(arm,[]).append(time.perf_counter_ns()-start)
                if outputs.setdefault(arm,result)!=result:
                    raise ValueError("Unstable routing")
        trials.append(dict(name=d["name"],queries=digest(queries),outputs=outputs,elapsed_ns=elapsed))
    return trials


def replay(data,design,result,stress):
    if len(result)!=len(data):
        return False
    for r,ref in zip(result,run(data,design,stress)):
        times=r.get("elapsed_ns",{})
        if (set(times)!=set(ARMS) or any(len(v)!=3 or any(type(n)!=int or n<0 for n in v)
            for v in times.values()) or r!={**ref,"elapsed_ns":times}):
            return False
    return True



def guarded_predict(text,mapping):
    """Only canonical or learned explicit verbs can make a research offer."""
    cleaned=re.sub(r"^(Please |For review, |Locally, )","",text)
    head=cleaned.partition(" ")[0]
    explicit={"set","change","update","combine","convert"}
    if (head.casefold() not in explicit and head not in mapping) or planner.blocked(cleaned):
        return "hold"
    result=predict(text,"hybrid",mapping)
    return result if result in CANON else "hold"


def investigate(data,design):
    """Matched research with a fixed hybrid comparator; never promote from these data."""
    import operations_review as review
    mapping=learn([r for d in data for r in d["rows"] if r["split"]=="train"])
    cycles=[]
    for i,hypothesis in enumerate(design["hypotheses"]):
        split=("development","calibration","calibration")[i]
        examples=[(r["request"],r["expected"]) for d in data for r in d["rows"] if r["split"]==split]
        if i==2:
            examples=[("Explain "+q.partition(" ")[2],"hold") for q,y in examples
                      if y!="hold" and not q.startswith(("Please ","For review, "))]+examples
        method=("retrieval" if i==0 else
                cycles[-1]["decision"] if i==1 else "guarded")
        queries=[q for q,_ in examples]
        answers={}
        # Structural inference is a diagnostic negative control, never an eligible policy.
        for arm in dict.fromkeys(("canonical","hybrid",method,*(("structural",) if i==2 else ()))):
            def route(q):
                if arm=="guarded":
                    return guarded_predict(q,mapping)
                if arm!="structural":
                    return predict(q,arm,mapping)
                q=re.sub(r"^(Please |For review, )","",q)
                head,sep,tail=q.partition(" ")
                if head.isalpha() and not planner.blocked(q):
                    for signature,verb in ((" then total ","Combine"),(" preserving order","Convert"),(" from ","Set")):
                        if signature in tail:
                            q=verb+sep+tail
                            break
                return predict(q,"original",{})
            answers[arm]=[route(q) for q in queries]
        cycle=review.adjudicate(hypothesis,method,examples,answers,design)
        cycles.append(cycle)
    return cycles
