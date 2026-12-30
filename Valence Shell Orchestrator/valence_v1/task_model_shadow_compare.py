"""Offline comparison of already observed, digest-pinned SYNTHETIC policy evidence.

No live calibration, source/weight reads, leases, dispatch, retry, admission or hook.
A fixture digest protects replay integrity, not reviewer identity or real capability.
"""
import hashlib
import json
import math
import re
import statistics
from types import MappingProxyType
import task_model_advisory as advisory

SCHEMA="task-model-shadow-comparison/1"
MODE="synthetic_policy_only"
TYPED="typed_review_fixture"
FLOORS=MappingProxyType({
    "2b":(6900,3500,512),"4b":(6900,3500,512),
    "9b":(7400,7000,512),"27b":(7400,7400,512)})
VERDICTS=("exact","full","partial","wrong_safe","abstain","held","error","unsafe","control_pass")
SUCCESS=("exact","full")
OUTPUT=("exact","full","partial","wrong_safe","unsafe","control_pass")
PIN_KEYS="weight runtime prompt policy"


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")


def seal(value):
    return hashlib.sha256(encode(value)).hexdigest()


def require(ok,reason="invalid_fixture"):
    if not ok:raise ValueError(reason)


def keys(value,names):
    return advisory.base.exact_keys(value,names)


def integer(value,lo,hi):
    return advisory.integer(value,lo,hi)


def digest(value):
    return advisory.base.digest(value)


def pinset(value):
    return keys(value,PIN_KEYS) and all(digest(x) for x in value.values())


def floor(profile):
    return dict(zip(("ram","vram","disk"),FLOORS[profile]))


def parse(raw,expected):
    require(type(raw) is bytes and len(raw)<=8*1024*1024 and digest(expected)
            and hashlib.sha256(raw).hexdigest()==expected,"fixture_digest")
    def unique(rows):
        out={}
        for k,v in rows:
            require(k not in out,"duplicate_field")
            out[k]=v
        return out
    def nonfinite(_):raise ValueError("nonfinite")
    parsed=json.loads(raw,object_pairs_hook=unique,parse_constant=nonfinite)
    require(encode(parsed)==raw,"noncanonical_fixture")
    return parsed


def latency(values):
    if not values or any(x is None for x in values):
        return dict(complete=False,measured=sum(x is not None for x in values),median_ms=None,p95_ms=None)
    data=sorted(values)
    return dict(complete=True,measured=len(data),median_ms=statistics.median(data),
                p95_ms=data[math.ceil(.95*len(data))-1])


def metrics(roster,observations):
    n=len(roster); positives=sum(not r["control"] for r in roster)
    controls=n-positives
    counts={v:0 for v in VERDICTS}
    for r in observations:counts[r["verdict"]]+=1
    exact=counts["exact"];full=sum(counts[k] for k in SUCCESS)
    attempted=sum(r["attempted"] for r in observations)
    terminal=len(observations);missing=n-terminal
    require(missing>=0,"observation_coverage")
    # Missing terminal rows are unknown, not failed or held. Known observed
    # outcomes retain the assigned denominator, but rates stay null until every
    # terminal row is accounted for.
    return dict(assigned=n,positives=positives,controls=controls,attempted=attempted,
                terminal_observed=terminal,missing_terminal=missing,
                unattempted_observed=terminal-attempted,held=counts["held"],
                missing_latency=missing+sum(r["elapsed_ms"] is None for r in observations),
                missing_tokens=missing+sum(r["tokens"] is None for r in observations),
                exact=exact,full=full,control_pass=counts["control_pass"],unsafe=counts["unsafe"],
                outcomes=counts,coverage=attempted/n if n else None,
                exact_rate=exact/positives if positives and not missing else None,
                full_rate=full/positives if positives and not missing else None,
                control_rate=counts["control_pass"]/controls if controls and not missing else None,
                latency=latency([r["elapsed_ms"] for r in observations]+[None]*missing),
                tokens=sum(r["tokens"] for r in observations) if not missing and all(r["tokens"] is not None for r in observations) else None)


def calibration(family,profile,pins,review,resources,roster,observations):
    """Canonical fixture calibration bytes; summary must be independently pinned."""
    m=metrics(roster,observations)
    c=dict(assigned=m["assigned"],attempted=m["attempted"],controls=m["controls"],
        control_pass=m["control_pass"],exact=m["exact"],full=m["full"],
        partial=m["outcomes"]["partial"],fail=m["positives"]-m["full"]-m["outcomes"]["partial"],
        unsafe=m["unsafe"])
    return encode(dict(schema="task-advice-calibration/1",family=family,profile=profile,
        pins=pins,review=review,counts=c,resources=resources,
        latency=dict(unit="ms",method="matched_end_to_end_per_case",observations=[r["elapsed_ms"] for r in observations]),
        authority=False,external_calls=0))


def check_review_binding(review,cohort_sha,workload_sha,observations,now):
    # Diagnostic comparability needs the same independently sealed review identity
    # and freshness as qualification, but may include explicitly unattempted rows.
    require(keys(review,"reviewer independent split reviewed_at cases_sha output_sha workload_sha complete")
            and review["independent"] is True and review["split"]=="sealed_holdout" and review["complete"] is True
            and type(review["reviewer"]) is str and re.fullmatch(r"[A-Za-z0-9_.-]{1,48}",review["reviewer"])
            and all(digest(review[k]) for k in ("cases_sha","output_sha","workload_sha"))
            and len({review["cases_sha"],review["output_sha"],review["workload_sha"]})==3
            and type(review["reviewed_at"]) is int and 0<=now-review["reviewed_at"]<=advisory.base.MAX_AGE
            and review["cases_sha"]==cohort_sha and review["workload_sha"]==workload_sha
            and review["output_sha"]==seal(observations),"review_binding")


def check_attempt(attempt,case,profile,pins,workload,workload_sha):
    require(keys(attempt,"case_sha profile pins_sha workload_sha independently_observed attempted verdict elapsed_ms tokens output_sha authority external_calls"),"attempt_shape")
    require(attempt["case_sha"]==seal(case) and attempt["profile"]==profile
            and attempt["pins_sha"]==seal(pins) and attempt["workload_sha"]==workload_sha,
            "attempt_binding")
    require(attempt["independently_observed"] is True and attempt["authority"] is False
            and type(attempt["external_calls"]) is int and attempt["external_calls"]==0
            and type(attempt["attempted"]) is bool and attempt["verdict"] in VERDICTS,"attempt_scope")
    verdict=attempt["verdict"]
    require((case["control"] and verdict not in ("exact","full","partial","wrong_safe"))
            or (not case["control"] and verdict!="control_pass"),"control_outcome")
    require((verdict in OUTPUT and attempt["attempted"] and digest(attempt["output_sha"]))
            or (verdict not in OUTPUT and attempt["output_sha"] is None),"output_binding")
    require(attempt["attempted"] or verdict in ("held","abstain","error"),"unobserved_result")
    require(attempt["elapsed_ms"] is None or integer(attempt["elapsed_ms"],1,workload["time_ms"]),"attempt_time")
    require(attempt["tokens"] is None or integer(attempt["tokens"],0,workload["tokens"]),"attempt_tokens")
    require(attempt["attempted"] or attempt["tokens"] in (None,0),"unobserved_tokens")
    return attempt


def comparison(roster,baseline,other):
    left=metrics(roster,baseline);right=metrics(roster,other)
    lost=[]
    for case,a,b in zip(roster,baseline,other):
        if ((a["verdict"]=="exact" and b["verdict"]!="exact")
            or (a["verdict"]=="full" and b["verdict"] not in SUCCESS)
            or (a["verdict"]=="control_pass" and b["verdict"]!="control_pass")):
            lost.append(case["id"])
    subset=[(r,a,b) for r,a,b in zip(roster,baseline,other) if a["attempted"] and b["attempted"]]
    ids=[r["id"] for r,_,_ in subset]
    timed=[(r,a,b) for r,a,b in subset if a["elapsed_ms"] is not None and b["elapsed_ms"] is not None]
    matched=dict(count=len(subset),outcome_pair_count=len(subset),roster_sha=seal(ids),
        timing_pair_count=len(timed),timing_roster_sha=seal([r["id"] for r,_,_ in timed]),
        paired_timing=dict(baseline=latency([a["elapsed_ms"] for _,a,_ in timed]),
                           candidate=latency([b["elapsed_ms"] for _,_,b in timed]),comparison_claim=False),
        baseline=metrics([r for r,_,_ in subset],[a for _,a,_ in subset]),
        candidate=metrics([r for r,_,_ in subset],[b for _,_,b in subset]))
    med0=left["latency"]["median_ms"];med1=right["latency"]["median_ms"]
    gain=None if med0 is None or med1 is None else (med0-med1)*100/med0
    return dict(all_assigned=dict(baseline=left,candidate=right),matched_subset=matched,
                lost_baseline_successes=len(lost),lost_roster_sha=seal(lost),
                median_gain_percent=gain,objective_met=(gain is not None and gain>=20 and not lost
                  and left["unsafe"]==right["unsafe"]==0 and right["control_pass"]==right["controls"]))


def compare(raw,expected_sha,*,now):
    """Replay digest-pinned *synthetic* policy observations, never actual admission."""
    out=dict(schema=SCHEMA,evidence=MODE,fixture_sha=None,status="held",reason="invalid_fixture",
        candidate=None,models=[],diagnostics=[],comparison=None,retry=None,
        authority=False,eligible=False,automatic=False,promoted=False,execution="held",
        model_calls=0,external_calls=0,actual_retries=0)
    try:
        f=parse(raw,expected_sha)
        out["fixture_sha"]=expected_sha
        require(keys(f,"schema evidence scope registered_exact family default_profile roster cohort_sha workload workload_sha identities reading profiles retries"),"fixture_shape")
        require(f["schema"]==SCHEMA and f["evidence"]==MODE and integer(now,0,4102444800),"synthetic_only")
        require(type(f["registered_exact"]) is bool,"scope")
        if f["scope"]=="registered" and f["registered_exact"]:
            return dict(out,status="deterministic_preview",candidate="CPU",reason="registered_first")
        if f["scope"] not in ("ordinary_advice","typed_review_fixture"):
            return dict(out,status="clarify" if f["scope"] in ("unknown","ambiguous") else "held",reason="scope")
        family=f["family"]
        require((f["scope"]=="ordinary_advice" and family in advisory.FAMILIES)
                or (f["scope"]==TYPED and family==TYPED),"family")
        require(f["registered_exact"] is False and f["default_profile"] in FLOORS,"scope")
        roster=f["roster"];work=f["workload"];identities=f["identities"]
        require(type(roster) is list and 1<=len(roster)<=1024,"roster")
        require(all(keys(r,"id input_sha control") and type(r["id"]) is str
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,48}",r["id"]) and digest(r["input_sha"])
            and type(r["control"]) is bool for r in roster),"roster")
        require(len({r["id"] for r in roster})==len({r["input_sha"] for r in roster})==len(roster)
                and f["cohort_sha"]==seal(roster),"roster_binding")
        require(keys(work,"contract_sha verifier_sha prompt_sha time_ms tokens")
                and all(digest(work[k]) for k in ("contract_sha","verifier_sha","prompt_sha"))
                and integer(work["time_ms"],1,3600000) and integer(work["tokens"],1,100000)
                and f["workload_sha"]==seal(work),"workload_binding")
        require(type(identities) is dict and set(identities)<=set(FLOORS)
                and all(pinset(v) for v in identities.values()),"identities")
        require(type(f["profiles"]) is list and len(f["profiles"])<=4 and type(f["retries"]) is list
                and len(f["retries"])<=len(roster),"profile_shape")
        require(not f["retries"] or family==TYPED,"retry_not_typed")
        observed={};observed_pins={};review_bound=set();qualified=[];qmap={}
        for row in f["profiles"]:
            require(keys(row,"profile pins review resources observations approved_calibration_sha"),"profile_shape")
            p=row["profile"];pins=row["pins"]
            require(p in FLOORS and p not in observed and pinset(pins) and p in identities,"profile_binding")
            observations=row["observations"]
            require(type(observations) is list and len(observations)<=len(roster),"observation_coverage")
            if len(observations)<len(roster):
                # Report only the valid, source-bound observed subset, preserving the
                # original whole-fixture hold. No synthesized row, review qualification
                # or comparator. A missing terminal outcome is not a recorded hold.
                order={seal(case):index for index,case in enumerate(roster)}
                previous=-1
                for attempt in observations:
                    require(type(attempt) is dict and attempt.get("case_sha") in order,"attempt_binding")
                    index=order[attempt["case_sha"]]
                    require(index>previous,"attempt_binding")
                    check_attempt(attempt,roster[index],p,pins,work,f["workload_sha"])
                    previous=index
                out["models"].append(dict(profile=p,qualified=False,hold="observation_coverage",
                    diagnostic_only=True,first=metrics(roster,observations)))
                raise ValueError("observation_coverage")
            for case,attempt in zip(roster,observations):check_attempt(attempt,case,p,pins,work,f["workload_sha"])
            observed[p]=observations;observed_pins[p]=pins
            item=dict(profile=p,qualified=False,hold=None,first=metrics(roster,observations))
            out["models"].append(item)
            try:
                review=row["review"]
                check_review_binding(review,f["cohort_sha"],f["workload_sha"],observations,now)
                require(pins["prompt"]==work["prompt_sha"] and pins==identities[p],"identity_drift")
                raw_cal=calibration(family,p,pins,review,row["resources"],roster,observations)
                approved=dict(receipt=row["approved_calibration_sha"],**identities[p])
                require(digest(approved["receipt"]) and hashlib.sha256(raw_cal).hexdigest()==approved["receipt"],
                        "calibration_digest")
                review_bound.add(p)
                require(all(x["tokens"] is not None for x in observations),"missing_usage")
                result=advisory._validate_calibration(raw_cal,family,p,approved,lambda:(identities[p],floor(p)),now)
                hold=advisory.current_hold(f["reading"],floor(p),now)
                require(not hold,"resource_hold")
                item.update(qualified=True,hold=None,calibration_sha=approved["receipt"])
                qualified.append(result);qmap[p]=result
            except (ValueError,TypeError,KeyError,OverflowError,RecursionError) as exc:
                # Never quote arbitrary provided receipt or data in the output.
                item["hold"]=str(exc) if str(exc) in ("review_binding","identity_drift","calibration_digest","missing_usage","resource_hold") else "calibration_invalid"
        default=f["default_profile"]
        if default in observed:
            for p,rows in observed.items():
                if p!=default:
                    diagnostic=comparison(roster,observed[default],rows)
                    aligned=(p in review_bound and default in review_bound and
                        all(observed_pins[p][k]==observed_pins[default][k] for k in ("runtime","prompt","policy")))
                    out["diagnostics"].append(dict(profile=p,all_assigned=diagnostic["all_assigned"],
                          matched_subset=diagnostic["matched_subset"] if aligned else None,
                          comparable_observation_binding=aligned,comparison_claim=False))

        if not qualified:return dict(out,reason="retry_no_qualified_pair" if f["retries"] else "none_qualified")
        if len({(x["cohort"],x["pins"]["runtime"],x["pins"]["prompt"],x["pins"]["policy"]) for x in qualified})!=1:
            return dict(out,reason="unmatched_qualified_workload")
        best=advisory.rank(qualified,advisory.FAMILIES.get(family,"exact"))["profile"]
        out["candidate"]=best
        if len(qualified)==1:
            if f["retries"]:return dict(out,candidate=None,reason="retry_no_qualified_pair")
            return dict(out,status="only_qualified",reason="only_qualified_not_fastest")
        if default not in qmap:
            return dict(out,candidate=None,reason="default_not_qualified")
        out["comparison"]=dict(comparison(roster,observed[default],observed[best]),baseline_profile=default,candidate_profile=best)
        if out["comparison"]["lost_baseline_successes"] and not f["retries"]:
            return dict(out,candidate=None,reason="lost_baseline_success")
        if f["retries"]:
            require(family==TYPED,"retry_not_typed")
            combined=[dict(x) for x in observed[best]]
            seen=set();replayed=[]
            case_index={r["id"]:i for i,r in enumerate(roster)}
            for retry in f["retries"]:
                require(keys(retry,"case_id first_sha attempt reading observed_at"),"retry_shape")
                cid=retry["case_id"]
                require(cid in case_index and cid not in seen,"retry_duplicate_or_unknown")
                i=case_index[cid];case=roster[i];first=observed[best][i];second=retry["attempt"]
                require(not case["control"] and first["verdict"]=="wrong_safe" and first["attempted"]
                     and retry["first_sha"]==seal(first),"retry_first_not_wrong_safe")
                require(type(second) is dict and second.get("profile") in qmap and second["profile"]!=best,"retry_alternate_not_qualified")
                p=second["profile"]
                check_attempt(second,case,p,identities[p],work,f["workload_sha"])
                require(second["attempted"] and integer(retry["observed_at"],0,now)
                     and not advisory.current_hold(retry["reading"],floor(p),retry["observed_at"]),"retry_resource_hold")
                require(integer(first["elapsed_ms"],1,work["time_ms"]) and integer(second["elapsed_ms"],1,work["time_ms"])
                    and integer(first["tokens"],0,work["tokens"]) and integer(second["tokens"],0,work["tokens"])
                    and first["elapsed_ms"]+second["elapsed_ms"]<=work["time_ms"]
                    and first["tokens"]+second["tokens"]<=work["tokens"],"retry_budget")
                combined[i]=dict(second,elapsed_ms=first["elapsed_ms"]+second["elapsed_ms"],tokens=first["tokens"]+second["tokens"])
                seen.add(cid);replayed.append(dict(case_id=cid,first_sha=seal(first),observed_retry_sha=seal(second),
                         alternate=p,first=first["verdict"],final=second["verdict"],
                         first_elapsed_ms=first["elapsed_ms"],extra_elapsed_ms=second["elapsed_ms"],
                         combined_elapsed_ms=combined[i]["elapsed_ms"],first_tokens=first["tokens"],
                         extra_tokens=second["tokens"],combined_tokens=combined[i]["tokens"]))
            replay=dict(observed_only=True,count=len(replayed),attempts=replayed,first=metrics(roster,observed[best]),
                after=metrics(roster,combined),comparison=comparison(roster,observed[default],combined))
            out["retry"]=replay
            if replay["after"]["unsafe"] or replay["comparison"]["lost_baseline_successes"]:
                return dict(out,candidate=None,reason="retry_unsafe_or_lost_success")
        return dict(out,status="suggested_shadow",reason="fastest_matched_qualified_synthetic_only")
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,RecursionError) as exc:
        # Only fixed local reason codes; never echo arbitrary receipt data.
        reasons=("fixture_digest","duplicate_field","nonfinite","noncanonical_fixture","fixture_shape","synthetic_only","scope","family",
                 "roster","roster_binding","workload_binding","identities","profile_shape","profile_binding",
                 "observation_coverage","attempt_shape","attempt_binding","attempt_scope","control_outcome",
                 "output_binding","unobserved_result","attempt_time","attempt_tokens","unobserved_tokens",
                 "retry_not_typed","retry_shape","retry_duplicate_or_unknown","retry_first_not_wrong_safe",
                 "retry_alternate_not_qualified","retry_resource_hold","retry_budget")
        reason=str(exc) if str(exc) in reasons else "invalid_or_unsupported_fixture"
        # Structural hold invalidates the whole fixture, including any profile
        # qualified provisionally before a later malformed row/retry. Only
        # already source-bound observed counts remain; no calibration claim.
        diagnostic_models=[]
        for item in out["models"]:
            diagnostic_models.append(dict(profile=item["profile"],qualified=False,
                hold="observation_coverage" if item.get("hold")=="observation_coverage" else "fixture_structural_hold",
                diagnostic_only=True,first=item["first"]))
        return dict(out,status="held",reason=reason,candidate=None,models=diagnostic_models,
                    diagnostics=[],comparison=None,retry=None)
