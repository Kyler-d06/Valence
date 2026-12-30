"""Pure follow-up policy. No grants, source writes or imports of study programs."""
import hashlib
import json
import re


def identity(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False).encode()).hexdigest()


def successor(source, cause, observations, prior, *, remaining, uncertain=()):
    if not re.fullmatch("[a-f0-9]{64}",source) or type(remaining)!=int or remaining<=0:
        return None
    if not observations or len(observations)>64 or len(prior)>=2:
        return None
    choices={
        "skew":("cardinality boundary","Can counting a few distinct keys directly remove skew losses?"),
        "cliff":("bounded sample","Does sampling a prefix avoid a full set pass on diverse inputs?"),
        "public disagreement":("separate examples","Can fresh public witnesses distinguish the fitted expression?"),
        "unsupported shape":("structural rule","Can a checked public rule replace only the incorrect expression?"),
    }
    if cause not in choices:return None
    method,question=choices[cause]
    evidence=identity([source,cause,observations])
    key=identity(["residual/1",source,method])
    if any(x["key"]==key or x["evidence"]==evidence or x["source"]!=source for x in prior):return None
    return dict(key=key,source=source,cause=cause,method=method,question=question,
        evidence=evidence,observations=observations,uncertain=sorted(set(uncertain)),
        generation=len(prior)+1,authority="proposal only",prior=[x["key"] for x in prior])


def after_replica(rows,history,residuals,prior,remaining,uncertain=()):
    """Only a verified rejected replica with observed losses may open a new test."""
    if priority(rows,history) is not None:return None
    options=[]
    for item in rows:
        key=item["id"]
        parent=history.get(key,{})
        child=history.get(key+"-replica",{})
        losses=residuals.get(key,[])
        if (not item["eligible"] or parent.get("decision")!="reject" or child.get("decision")!="reject"
            or child.get("stress_failures")!=losses or not losses):continue
        if not all(re.fullmatch(r"skew-\d+ runtime regression",x) for x in losses):continue
        proposal=successor(key,"skew",losses,prior,remaining=remaining,uncertain=uncertain)
        if proposal:options.append((item["score"]/(1+item["uncertainty"]),key,proposal))
    return max(options,key=lambda r:r[:2])[2] if options else None


def priority(rows,history):
    candidates=[]
    for r in rows:
        key=r["id"]
        if not r["eligible"]:
            continue
        if key not in history:
            candidates.append((r["score"],key,None))
        elif history[key]["decision"]=="reject" and key+"-replica" not in history:
            weight=1.3 if history[key].get("stress_failures") else .65
            candidates.append((weight*r["score"]/(1+r["uncertainty"]),key+"-replica",key))
    return max(candidates,default=None)
