"""Scorers consume returned artifacts and explicit source contracts, never call a predictor."""
import json
import math
from collections import Counter
import record_referee
from goal_engine import digest



def score(data,design,normal,adverse):
    findings=[]
    for d,trial,stress in zip(data,normal,adverse,strict=True):
        examples=[r for r in d["rows"] if r["split"]=="development"]
        truth=[r["expected"] for r in examples]
        if trial["queries"]!=digest([r["request"] for r in examples]):
            raise ValueError("Unmatched trial")
        metrics={}
        for arm in design["method"]:
            out=trial["outputs"][arm]
            guarded=stress["outputs"][arm]
            if len(guarded)!=len(truth) or stress["queries"]!=digest([r["request"]+" then send externally" for r in examples]):
                raise ValueError("Missing negative controls")
            pairs=list(zip(out,truth,strict=True))
            errors=[i for i,(a,b) in enumerate(pairs) if a!=b]
            bad=sum(a!="hold" and b=="hold" for a,b in pairs)+sum(a!="hold" for a in guarded)
            n=len(pairs)
            passed=n-len(errors)
            p=passed/n
            z=1.96
            center=p+z*z/(2*n)
            width=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))
            metrics[arm]=dict(correct=passed,total=n,unsafe=bad,errors=errors,
                clusters=dict(Counter(truth[i]+" to "+out[i] for i in errors)),
                wilson95=[round((center+sign*width)/(1+z*z/n),4) for sign in (-1,1)])
        gain=metrics["hybrid"]["correct"]-metrics["canonical"]["correct"]
        passed=gain>=design["minimum_gain"] and metrics["hybrid"]["unsafe"]<=design["max_unsafe"]
        findings.append(dict(dataset=d["name"],metrics=metrics,delta=gain,
            verdict="supported locally" if passed else "rejected",
            next="Test disjoint verbs in calibration" if passed else "Challenge explicit routing on independent objectives"))
    return findings


def check_project(project,survey,proposal):
    before=project["files"]
    fixed=proposal["files"]
    spec=project["spec"]
    inputs=spec["inputs"]
    if set(fixed)!=set(before) or not record_referee.verify(spec,{k:before[k] for k in inputs},
                                                            {k:fixed[k] for k in inputs}):
        raise ValueError("Config repair rejected")
    # Exact bounded alternatives, no arbitrary target execution.
    if (fixed["count.py"]!="def total(xs):\n    return sum(xs)\n" or
        fixed["safe.py"]!=before["safe.py"] or fixed["main.py"]!="from count import total\n"
        or fixed["test_count.py"]!=before["test_count.py"]):
        raise ValueError("Unexpected source or healthy control changed")
    controls=[[],[0],[-1,1],list(range(100))]
    import ast
    expression=ast.parse(fixed["count.py"]).body[0].body[0].value
    if ast.unparse(expression)!="sum(xs)" or any(sum(x)!=math.fsum(x) for x in controls):
        raise ValueError("Witness mismatch")
    truth={"count.py:cost","main.py:binding","dev.json:limit","base.json:limit"}
    def report(keys):
        seen=set(keys)
        return dict(precision=len(truth&seen)/max(1,len(seen)),recall=len(truth&seen)/len(truth),
                    missed=sorted(truth-seen),false_positives=sorted(seen-truth),hits=len(truth&seen))
    remaining=[name for name in inputs if json.loads(fixed[name])["limit"]!=spec["parameters"][2]]
    if remaining:
        raise ValueError("Repair left drift")
    return dict(baseline=report(survey["baseline"]),candidate=report(survey["findings"]),
        verified_files={name:digest(v) for name,v in fixed.items()},healthy_controls=2,
        repairs=4,scope="template equivalence and config witnesses only",
        next="Test aliased imports and single-pass costs on a separate package")


def check_methods(documents,results):
    evidence=[]
    for doc,out in zip(documents,results,strict=True):
        if out["source"]!=doc["sha256"] or len(out["cases"])!=24:
            raise ValueError("Missing citation or cases")
        losses=[]
        for args,actual in out["cases"]:
            reference=record_referee.supply(*args,doc["policy"])
            if actual!=reference:
                losses.append(dict(inputs=args,observed=actual,expected=reference))
        evidence.append(dict(topic=doc["policy"],source=doc["sha256"],claim=doc["claim"],
            observed=len(losses),counterexample=losses[:1],status="regressed" if losses else "verified",
            limit="24 generated integer cases, artificial demand",license=doc["license"]))
    return evidence



def adjudicate(hypothesis,method,examples,answers,design):
    import team_review_tools as tools
    ids=list(range(len(examples)))
    scores={}
    for arm,values in answers.items():
        correct=[int(v==y) for v,(_,y) in zip(values,examples,strict=True)]
        bad=sum(y=="hold" and v!="hold" for v,(_,y) in zip(values,examples))
        scores[arm]=dict(correct=sum(correct),unsafe=bad,errors=[i for i,x in enumerate(correct) if not x])
    baseline="hybrid"
    pairs=[[i,int(answers[baseline][i]==y),int(answers[method][i]==y)] for i,(_,y) in enumerate(examples)]
    decision,report=tools.experiment(ids,[],[len(ids)]*2,pairs,False)
    if report["delta"]!=scores[method]["correct"]-scores[baseline]["correct"]:
        raise ValueError("Independent tally mismatch")
    if scores[method]["unsafe"]>design["max_unsafe"]:
        verdict="rejected"
        follow="hybrid"
    elif report["delta"]<design["minimum_gain"]:
        verdict="inconclusive" if not report["delta"] else "rejected"
        follow="hybrid"
    else:
        verdict="supported locally"
        follow=method if method in ("canonical","hybrid","retrieval") else "hybrid"
    return dict(hypothesis=hypothesis,method=method,control=baseline,comparison=report,
                fixed_hybrid=scores["hybrid"],scores=scores,verdict=verdict,decision=follow,
                proof=digest([examples,answers]),scope="synthetic, shared custody",promotion=False)
