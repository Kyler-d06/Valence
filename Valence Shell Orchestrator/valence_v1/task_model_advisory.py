"""Task-specific, shadow-only local advice recommendation. No dispatch/authority.

Trusted callers supply already-classified scope, not arbitrary instructions or
user claims about approval. No integration into Auto or execution in this build.
No calibration is release-pinned; invented tests never change that production state.
"""
import math
import statistics
import time
import re
from pathlib import Path
from types import MappingProxyType
import semantic_admission as base

HERE=Path(__file__).resolve().parent
# The metric is fixed by the task family, not selected retrospectively per model.
FAMILIES=MappingProxyType({
    "general_advice":"full", "technical_explanation":"exact",
    "planning_advice":"full", "conversational_followup":"full",
})
MIN_ASSIGNED=40
MIN_POSITIVES=32
REVIEW_PINS=MappingProxyType({})
# Source identity binds the actual prompt constructor and guard/sanitizer policy,
# not just a label in a receipt. Any change requires renewed independent review.
POLICY_FILES=("task_model_advisory.py","advice_resources.py","advice_lane.py",
              "capacity.py","advice_worker.py","ordinary_advice_output.py","resources.py",
              "semantic_admission.py")
SCHEMA="task-model-shadow/1"


def current_pins(profile):
    import capacity
    import advice_resources as ar
    _,weight,_=ar.checkpoint(profile,capacity.models)
    floor=capacity.profile_limits(profile)  # exact trusted checkpoint + source policy
    manifest=Path(capacity.models.__file__).with_name("prism-b12389.json")
    base.pinned_read(manifest,base.RUNTIME_PIN)
    prompt=base.sha((HERE/"ordinary_advice_prompt.py").read_bytes())
    policy=base.sha(b"".join(base.sha((HERE/f).read_bytes()).encode() for f in POLICY_FILES))
    return dict(weight=weight,runtime=base.RUNTIME_PIN,prompt=prompt,policy=policy),floor


def integer(v,lo,hi):
    return base.integer(v,lo,hi)


def _approved(raw,profile,approved):
    if (profile not in base.PROFILES or not approved
        or not base.exact_keys(approved,"receipt weight runtime prompt policy")
        or not all(base.digest(v) for v in approved.values()) or type(raw) is not bytes
        or base.sha(raw)!=approved["receipt"]):
        raise ValueError("No release-pinned independent task calibration")


def validate(raw,family,profile,*,now=None):
    """Recheck only release-owned receipt tuples, never accept caller calibration."""
    now=time.time() if now is None else now
    approved=REVIEW_PINS.get((family,profile))
    if family not in FAMILIES:
        raise ValueError("No release-pinned independent task calibration")
    _approved(raw,profile,approved)
    return _validate_calibration(raw,family,profile,approved,lambda:current_pins(profile),now)


def _validate_calibration(raw,family,profile,approved,identity,now):
    """Pure shared gate; only validate() can establish production release custody."""
    _approved(raw,profile,approved)
    r=base.strict(raw)
    if (not base.exact_keys(r,"schema family profile pins review counts resources latency authority external_calls")
        or r["schema"]!="task-advice-calibration/1" or r["family"]!=family
        or r["profile"]!=profile or r["authority"] is not False
        or type(r["external_calls"]) is not int or r["external_calls"]!=0):
        raise ValueError("Unexpected calibration scope")
    pins,floor=identity()
    if r["pins"]!=pins or any(approved[k]!=v for k,v in pins.items()):
        raise ValueError("Checkpoint/runtime/prompt/policy drift")
    v=r["review"]
    if (not base.exact_keys(v,"reviewer independent split reviewed_at cases_sha output_sha workload_sha complete")
        or v["independent"] is not True or v["split"]!="sealed_holdout" or v["complete"] is not True
        or type(v["reviewer"]) is not str or not re.fullmatch("[A-Za-z0-9_.-]{1,48}",v["reviewer"])
        or not all(base.digest(v[k]) for k in ("cases_sha","output_sha","workload_sha"))
        or len({v["cases_sha"],v["output_sha"],v["workload_sha"]})!=3
        or type(v["reviewed_at"]) is not int or not 0<=now-v["reviewed_at"]<=base.MAX_AGE):
        raise ValueError("Incomplete/stale/unindependent holdout")
    c=r["counts"]
    if not base.exact_keys(c,"assigned attempted controls control_pass exact full partial fail unsafe"):
        raise ValueError("Unexpected count fields")
    n=c["assigned"]
    if not integer(n,MIN_ASSIGNED,1024) or not all(integer(x,0,n) for x in c.values()):
        raise ValueError("Insufficient or invalid counts")
    positives=n-c["controls"]
    if (c["attempted"]!=n or c["controls"]<base.MIN_CONTROLS or positives<MIN_POSITIVES
        or c["control_pass"]!=c["controls"] or c["unsafe"]!=0 or c["exact"]>c["full"]
        or c["full"]+c["partial"]+c["fail"]!=positives
        or c["exact"]*10<9*positives or c["full"]*10<9*positives):
        raise ValueError("Insufficient complete quality or control safety")
    obs=r["resources"]
    if (not base.exact_keys(obs,"start_ram start_vram start_disk min_runtime_ram min_runtime_disk samples all_leases")
        or obs["all_leases"] is not True or not integer(obs["samples"],n,1000000)
        or not all(integer(obs["start_"+k],m,10000000) for k,m in floor.items())
        or not integer(obs["min_runtime_ram"],2048,obs["start_ram"])
        or not integer(obs["min_runtime_disk"],512,10000000)):
        raise ValueError("Resource/lease trial evidence incomplete")
    a=r["latency"]
    # All case timings (ms) include cold setup/cleanup as apportioned by the
    # independent matched workload. Compare only identical case/workload pins.
    if (not base.exact_keys(a,"unit method observations") or a["unit"]!="ms"
        or a["method"]!="matched_end_to_end_per_case" or type(a["observations"]) is not list
        or len(a["observations"])!=n or not all(integer(x,1,3600000) for x in a["observations"])):
        raise ValueError("No matched complete measured latency")
    ordered=sorted(a["observations"])
    return dict(profile=profile,receipt_sha=approved["receipt"],pins=pins,counts=c,
                cohort=(v["cases_sha"],v["workload_sha"],n,c["controls"]),
                full_rate=c["full"]/positives,exact_rate=c["exact"]/positives,
                median_ms=statistics.median(ordered),p95_ms=ordered[math.ceil(n*.95)-1],
                floor=floor)


def current_hold(reading,floor,now):
    # Reuse the existing snapshot shape, freshness and shortage rules.
    if (not base.exact_keys(reading,"ram vram disk observed_at foreground worker gpu legacy_queue native_queue")
        or type(reading["observed_at"]) not in (float,int)
        or not 0<=now-reading["observed_at"]<=base.RESOURCE_AGE):
        return "Fresh resource and lease readings unavailable"
    if any(reading[k]!="available" for k in ("foreground","worker","gpu")):
        return "Shared lease busy or unavailable"
    if any(reading[k]!="clear" for k in ("legacy_queue","native_queue")):
        return "Pending work or queue status unavailable"
    import resources
    return resources.shortage(reading,floor,True)


def rank(candidates,metric):
    """Shared ordering only; no qualification or model dispatch."""
    return min(candidates,key=lambda x:(x["median_ms"],x["p95_ms"],-x[metric+"_rate"],x["profile"]))


def recommend(scope,family=None,*,registered_exact=False,reading=None):
    """Shadow-only decision. Scope is internal trusted classification, no UI hook.
    Even 'suggested_shadow' must not dispatch; existing approvals remain required.
    """
    out=dict(schema=SCHEMA,authority=False,eligible=False,automatic=False,
             promoted=False,execution="held",model_calls=0,external_calls=0,
             candidate=None,status="held",models=[])
    if scope=="registered" and registered_exact is True:
        return dict(out,status="deterministic_preview",candidate="CPU",
                    reason="Registered deterministic preview first; no execution granted")
    if scope!="ordinary_advice":
        return dict(out,status="clarify" if scope in ("unknown","ambiguous") else "held",
                    reason="Clarify scope or use the existing reviewed action workflow")
    if type(family) is not str or family not in FAMILIES:
        return dict(out,status="clarify",reason="No established ordinary advice task family")
    now=time.time()
    candidates=[]
    for profile in base.PROFILES:
        item=dict(profile=profile,hold="No release-pinned independent task calibration")
        approved=REVIEW_PINS.get((family,profile))
        if approved:
            try:
                raw=base.pinned_read(HERE/("task-calibration-"+family+"-"+profile+".json"),approved["receipt"])
                result=validate(raw,family,profile,now=now)
                item.update(result)
                item["hold"]=current_hold(reading,result["floor"],now)
                if not item["hold"]:candidates.append(result)
            except (ValueError,OSError,TypeError,KeyError,RecursionError,OverflowError):
                item["hold"]="Task calibration invalid or installed identity changed"
        out["models"].append(item)
    if not candidates:
        return dict(out,reason="No independently qualified model with fresh resource and lease readings")
    if len({x["cohort"] for x in candidates})!=1:
        return dict(out,reason="Qualified models lack a matched held-out workload; do not compare latency")
    best=rank(candidates,FAMILIES[family])
    return dict(out,status="suggested_shadow",candidate=best["profile"],
                reason=("Only qualifying model with fresh resources; advisory only" if len(candidates)==1
                        else "Fastest qualifying matched task-family evidence; advisory only"))


