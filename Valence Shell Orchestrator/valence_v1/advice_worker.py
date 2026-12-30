"""One bounded local conversation turn. No tool or grant interface."""
import json,sys,time,re,hashlib,math
from pathlib import Path
import boundary
import ordinary_advice_prompt, ordinary_advice_output, advice_claim_guard

# Only the parent may append the two fallback fields. A child cannot claim
# verification, authorization, a plan, or arbitrary metadata.
RESPONSE_FIELDS=frozenset(("text","model","pin","prompt","prompt_transport_sha","prompt_content_sha",
    "prompt_schema","advice_status","finish_reason","reply_sha","tokens","cost","seconds"))
PUBLIC_FIELDS=RESPONSE_FIELDS|{"requested_model","resource_fallback"}

def _unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("Malformed local advice worker response")
        result[k]=v
    return result

def _no_constant(value):
    raise ValueError("Malformed local advice worker response")

def _sha(value):
    return type(value) is str and bool(re.fullmatch(r"[a-f0-9]{64}",value))

def select_profile(profile, *, allow_resource_fallback=False):
    """Only pre-dispatch measurable startup RAM/VRAM pressure permits fallback."""
    import capacity
    if profile not in capacity.PROFILES:
        raise ValueError("Unsupported local advice profile")
    try:
        capacity.admit(capacity.SHARED,True,profile=profile)
        return profile,None
    except capacity.resources.Occupied as exc:
        reason=str(exc)
        if not allow_resource_fallback or not isinstance(exc,capacity.AdmissionPressure):
            raise ValueError(reason) from exc
    # Only a genuine resource hold is eligible. Validate requested identity,
    # runtime and selected candidate under owned temporary worker/GPU leases.
    # No smaller model may hide missing/corrupt/drifted requested or candidate data.
    from advice_resources import verify_fallback_checkpoint, verify_fallback_runtime
    candidates={"27b":("4b","2b"),"9b":("4b","2b"),"4b":("2b",),"2b":()}[profile]
    if not candidates:
        raise ValueError(reason)
    try:
        with capacity.resources.reserve(capacity.SHARED,"worker","advice preflight"),capacity.resources.reserve(capacity.SHARED,"gpu","advice preflight"):
            with capacity.resources.reserve(capacity.SHARED,"foreground","advice preflight"):
                pass
            # Existing queue, foreground and emergency resource guard. No GPU probe.
            capacity.record_tool_v2.guard(True)
            verify_fallback_runtime(capacity.models)
            verify_fallback_checkpoint(profile,capacity.models)
            capacity.record_tool_v2.guard(True)
            try:
                capacity.admit(capacity.SHARED,True,profile=profile)
            except capacity.AdmissionPressure as exc:
                reason=str(exc)
            else:
                # Original profile now fits; no unnecessary fallback.
                return profile,None
            for smaller in candidates:
                try:
                    capacity.admit(capacity.SHARED,True,profile=smaller)
                except capacity.AdmissionPressure:
                    continue
                # Integrity/calibration errors are never converted into fallback.
                verify_fallback_checkpoint(smaller,capacity.models)
                capacity.record_tool_v2.guard(True)
                try:
                    capacity.admit(capacity.SHARED,True,profile=smaller)
                except capacity.AdmissionPressure:
                    continue
                return smaller,reason
    except (capacity.resources.Occupied,capacity.models.ResourceWait) as exc:
        raise ValueError(str(exc)) from exc
    raise ValueError(reason)


def reply(profile,mode,question,history,seconds,*,allow_resource_fallback=False):
    recent=ordinary_advice_prompt.bounded_history(history)
    system,text=ordinary_advice_prompt.prompt(mode,question,recent)
    expected_content=ordinary_advice_prompt.content_sha(system,text)
    import capacity
    requested=profile
    profile, fallback=select_profile(profile,allow_resource_fallback=allow_resource_fallback)
    data=json.dumps([profile,mode,question,recent]).encode()
    def watch():
        reason=capacity.resources.shortage(capacity.meters(capacity.SHARED,False),
                                           dict(ram=2048,disk=512),False)
        if reason:raise ValueError(reason)
    response=json.loads(boundary.supervise([sys.executable,"-B",str(Path(__file__).resolve())],data,
                                        time.time()+seconds,watch=watch,gpu=True),object_pairs_hook=_unique,parse_constant=_no_constant)
    if type(response) is not dict:raise ValueError("Malformed local advice worker response")
    if "held" in response:
        if (set(response)!={"held"} or type(response["held"]) is not str or not 1<=len(response["held"])<=1000):
            raise ValueError("Malformed local advice worker hold")
        raise ValueError(ordinary_advice_output.visible(response["held"]))
    if set(response)!=RESPONSE_FIELDS:
        raise ValueError("Unexpected local advice worker response fields")
    if (type(response["model"]) is not str or response["model"]!=profile
            or not _sha(response["pin"]) or response["pin"]!=capacity.models.PINS[capacity.models.PROFILES[profile][0]]):
        raise ValueError("Local advice identity mismatch")
    if (type(response["cost"]) is not int or response["cost"]!=0
            or type(response["seconds"]) not in (int,float) or not 0<=response["seconds"]<=seconds
            or not math.isfinite(response["seconds"])):
        raise ValueError("Invalid local advice worker accounting")
    if (response.get("prompt_schema")!=ordinary_advice_prompt.SCHEMA
            or response.get("prompt_content_sha")!=expected_content
            or response.get("prompt_transport_sha")!=response.get("prompt")
            or not all(_sha(response[k]) for k in ("prompt","prompt_transport_sha","prompt_content_sha"))):
        raise ValueError("Local advice prompt evidence mismatch")
    output=ordinary_advice_output.visible(response.get("text"))
    if (response.get("advice_status")!=ordinary_advice_output.classify(output)
            or response.get("finish_reason")!="stop"
            or not _sha(response["reply_sha"])
            or response.get("reply_sha")!=hashlib.sha256(output.encode()).hexdigest()
            or type(response.get("tokens")) is not int or not 1<=response["tokens"]<=4096):
        raise ValueError("Local advice response evidence mismatch")
    advice_claim_guard.check(output)
    response["text"]=output
    if fallback:
        response.update(requested_model=requested,resource_fallback=fallback)
    return response

if __name__=="__main__":
    profile,mode,q,history=json.load(sys.stdin)
    import capacity
    try:
        with capacity.inference(profile,4096) as ask:result=ask(mode,q,history)
    except (capacity.models.ResourceWait,capacity.resources.Occupied,ValueError,TimeoutError) as exc:
        result=dict(held=str(exc))
    print(json.dumps(result))
