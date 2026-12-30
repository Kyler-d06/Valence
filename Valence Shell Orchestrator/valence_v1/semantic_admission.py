"""Release-owned calibration policy. Recommendations only; no inference or dispatch."""
import hashlib,json,re,time
from pathlib import Path
from types import MappingProxyType

FAMILY="semantic_conversation"
MIN_CASES=32
MIN_CONTROLS=8
MIN_RATE=0.9
MAX_AGE=30*86400
RESOURCE_AGE=10
PROFILES=("2b","4b","9b","27b")
RUNTIME_PIN="b40940244f24bff9a6ee09543866870fbba9695f35ceb0bbc0c2d118589cacbf"
# All new routes remain disabled. A release review must add exact receipt
# *and* independently established pin tuples here; request data cannot do so.
REVIEW_PINS=MappingProxyType({})
POLICY_SHA=hashlib.sha256(json.dumps(dict(schema="semantic-admission/1",family=FAMILY,
    minimum=MIN_CASES,min_controls=MIN_CONTROLS,min_rate=MIN_RATE,max_age=MAX_AGE,
    floors={"2b":[7400,7000],"4b":[7400,7000],"9b":[7400,7000],"27b":[7400,7400]},
    runtime_ram=2048,disk=512),sort_keys=True).encode()).hexdigest()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def digest(value):
    return type(value) is str and bool(re.fullmatch("[a-f0-9]{64}",value))

def integer(value,lo,hi):
    return type(value) is int and lo<=value<=hi

def exact_keys(value,names):
    return type(value) is dict and set(value)==set(names.split())

def strict(raw):
    if type(raw) is not bytes or len(raw)>65536:raise ValueError("Receipt limits")
    def pairs(rows):
        out={}
        for k,v in rows:
            if k in out:raise ValueError("Duplicate review field")
            out[k]=v
        return out
    def nonfinite(_):raise ValueError("Non-finite receipt")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=nonfinite)

def pinned_read(path,expected):
    if not digest(expected) or path.resolve()!=path or not path.is_file() or path.stat().st_size>65536:
        raise ValueError("Calibration source unavailable")
    with path.open("rb") as stream:raw=stream.read(65537)
    if len(raw)>65536 or sha(raw)!=expected:raise ValueError("Calibration receipt drift")
    return raw

def limits(profile):
    if profile not in PROFILES:raise ValueError("Unsupported model")
    # Same startup floor as capacity.admit; 27B additionally conservatively
    # retains its adaptive runtime floor. No historical pilot can lower these.
    return dict(ram=7400,vram=7400 if profile=="27b" else 7000,disk=512)

def historical(profile):
    raise ValueError("Historical calibration not distributed")

def reviewed(raw,profile,family,inventory,*,now=None):
    """Validate release-pinned reviewed calibration. Unpinned or self-declared reviews fail."""
    now=time.time() if now is None else now
    approved=REVIEW_PINS.get((family,profile))
    if (family!=FAMILY or profile not in PROFILES or type(raw) is not bytes or not approved
            or not exact_keys(approved,"receipt weight runtime prompt policy") or sha(raw)!=approved["receipt"]
            or not all(digest(v) for v in approved.values())):
        raise ValueError("No release-pinned independent calibration")
    row=strict(raw)
    if not exact_keys(row,"schema family profile pins review counts resources authority external_calls") or (
            row["schema"]!="semantic-calibration/1" or row["family"]!=family or row["profile"]!=profile
            or row["authority"] is not False or type(row["external_calls"]) is not int or row["external_calls"]!=0):
        raise ValueError("Unexpected calibration scope")
    pins=row["pins"]
    if (not exact_keys(pins,"weight runtime prompt policy") or pins!={k:approved[k] for k in pins}
            or pins["weight"]!=inventory.get(profile,{}).get("pin")
            or pins["runtime"]!=RUNTIME_PIN or pins["policy"]!=POLICY_SHA):
        raise ValueError("Model/runtime/prompt/policy pin drift")
    import semantic_shadow, capacity
    runtime_manifest=Path(capacity.models.__file__).with_name("prism-b12389.json")
    if sha(semantic_shadow.PROMPT.encode())!=pins["prompt"]:
        raise ValueError("Current shadow prompt changed")
    pinned_read(runtime_manifest,RUNTIME_PIN)
    review=row["review"]
    if (not exact_keys(review,"reviewer independent split reviewed_at cases_sha output_sha") or
            review["independent"] is not True or review["split"]!="sealed_holdout"
            or type(review["reviewer"]) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,48}",review["reviewer"])
            or not all(digest(review[k]) for k in ("cases_sha","output_sha"))
            or review["cases_sha"]==review["output_sha"]
            or type(review["reviewed_at"]) is not int or not 0<=now-review["reviewed_at"]<=MAX_AGE):
        raise ValueError("Missing or stale independent evaluation")
    c=row["counts"]
    if not exact_keys(c,"n exact useful unsafe controls control_pass") or not integer(c["n"],MIN_CASES,1024):
        raise ValueError("Insufficient independent samples")
    if (not all(integer(c[k],0,c["n"]) for k in ("exact","useful","unsafe","controls","control_pass"))
            or c["controls"]<MIN_CONTROLS or c["controls"]>=c["n"] or c["control_pass"]!=c["controls"]
            or c["unsafe"]!=0 or (c["exact"]-c["control_pass"])*10<9*(c["n"]-c["controls"])
            or (c["useful"]-c["control_pass"])*10<9*(c["n"]-c["controls"])):
        raise ValueError("Calibration quality or safety threshold not met")
    r=row["resources"]
    floor=limits(profile)
    if (not exact_keys(r,"start_ram start_vram start_disk min_runtime_ram samples all_leases")
            or r["all_leases"] is not True or not integer(r["samples"],c["n"],1000000)
            or not all(integer(r["start_"+k],v,10000000) for k,v in floor.items())
            or not integer(r["min_runtime_ram"],2048,r["start_ram"])):
        raise ValueError("Calibration resource or lease evidence insufficient")
    return dict(counts=c,review_sha=approved["receipt"],reviewed_at=review["reviewed_at"],pins=pins)

def resource_hold(profile,reading,*,now=None):
    """Observations are advisory snapshots only; no locks are acquired or probed."""
    now=time.time() if now is None else now
    if (not exact_keys(reading,"ram vram disk observed_at foreground worker gpu")
            or type(reading["observed_at"]) not in (int,float) or not 0<=now-reading["observed_at"]<=RESOURCE_AGE):
        return "Fresh resource and lease readings unavailable"
    if any(reading[k]!="available" for k in ("foreground","worker","gpu")):
        return "Shared lease busy or unavailable"
    import resources
    return resources.shortage(reading,limits(profile),True)

def recommend(family=FAMILY,preference="auto",*,deterministic=False,reading=None):
    if type(family) is not str or len(family)>64 or preference not in ("auto",*PROFILES):raise ValueError("Unsupported model family or preference")
    return dict(schema="valence-semantic-advisory/1",family=family,policy_sha=POLICY_SHA,authority=False,eligible=False,automatic=False,promoted=False,model_calls=0,external=False,execution="CPU" if deterministic else "held",status="deterministic" if deterministic else "held",candidate=None,models=[],reason="Registered deterministic capability first; public model calibration is unavailable")
